import json

from zenlo.app.context import initialize_project
from zenlo.app.memory_services import memory_add, memory_update
from zenlo.app.services import query_search, read_symbol, scan_project

SECRET = "Sup3rSecret"


def test_scan_todo_secret_not_stored_or_returned(tmp_path):
    (tmp_path / "app.py").write_text(
        "# TODO: password is Sup3rSecret! rotate it\n"
        "def authenticate_user(password):\n"
        '    """password is Sup3rSecret!"""\n'
        "    return bool(password)\n",
        encoding="utf-8",
    )
    with initialize_project(tmp_path, name="t") as context:
        scan_project(context, full=True)
        rows = context.database.query(
            "SELECT title, description, evidence_json FROM memory_items"
        )
        assert rows, "the TODO marker should have created a draft task"
        for row in rows:
            stored = f"{row['title']}\n{row['description']}\n{row['evidence_json']}"
            assert SECRET not in stored
        assert "[REDACTED]" in "\n".join(str(row["title"]) for row in rows)

        hits = query_search(context, "authenticate_user")
        assert hits
        result = read_symbol(context, str(hits[0]["public_id"]))
        dumped = json.dumps(result, default=str)
        assert SECRET not in dumped
        assert result["redacted"] is True
        assert "[REDACTED]" in dumped


def test_memory_add_and_update_redact(tmp_path):
    with initialize_project(tmp_path, name="t") as context:
        item = memory_add(
            context,
            "task",
            f"password is {SECRET}",
            'api_key: "abc123def456"',
            evidence={
                "note": "token sk-abcdefghijklmnopqrst",
                "nested": [{"x": f"password is {SECRET}"}],
            },
        )
        dumped = json.dumps(item, default=str)
        assert SECRET not in dumped
        assert "abc123def456" not in dumped
        assert "sk-abcdefghijklmnopqrst" not in dumped
        assert "[REDACTED]" in dumped

        updated = memory_update(
            context,
            item["public_id"],
            description=f"password is {SECRET}",
            evidence={"note": f"password is {SECRET}"},
        )
        dumped = json.dumps(updated, default=str)
        assert SECRET not in dumped
        assert "[REDACTED]" in dumped
