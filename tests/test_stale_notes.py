from zenlo.app.context import initialize_project
from zenlo.app.memory_services import (
    memory_add,
    memory_link,
    memory_show,
    memory_update,
)
from zenlo.app.services import scan_project

CODE = "def target():\n    return 1\n"


def _setup(tmp_path):
    (tmp_path / "mod.py").write_text(CODE, encoding="utf-8")
    context = initialize_project(tmp_path, name="t")
    scan_project(context, full=True)
    note = memory_add(
        context,
        "decision",
        "target returns 1",
        "why the constant matters",
        origin="USER_SUPPLIED",
    )
    memory_link(context, note["public_id"], "sym:mod.py#target", "memory_references_code")
    return context, note["public_id"]


def _stored_hash(context):
    return context.database.query("SELECT content_hash FROM files WHERE path = 'mod.py'")[0][
        "content_hash"
    ]


def test_link_stores_code_hashes(tmp_path):
    context, note_id = _setup(tmp_path)
    try:
        item = memory_show(context, note_id)["item"]
        assert item["evidence"]["code_hashes"] == {"mod.py": _stored_hash(context)}
        assert "outdated" not in item
    finally:
        context.close()


def test_edited_file_marks_note_outdated_without_rewriting_it(tmp_path):
    context, note_id = _setup(tmp_path)
    try:
        (tmp_path / "mod.py").write_text(CODE + "\ndef added():\n    pass\n", encoding="utf-8")
        scan_project(context, full=True)
        shown = memory_show(context, note_id)
        item = shown["item"]
        assert item.get("outdated") is True
        # Never deleted or rewritten: the note and its text are still there.
        assert item["title"] == "target returns 1"
        assert item["description"] == "why the constant matters"
        # The stored hash is the old one; the flag is computed on read.
        assert item["evidence"]["code_hashes"]["mod.py"] != _stored_hash(context)
        listed = context.database.query(
            "SELECT COUNT(*) AS n FROM memory_items WHERE public_id = ?", (note_id,)
        )[0]["n"]
        assert listed == 1
    finally:
        context.close()


def test_updating_a_note_refreshes_hashes(tmp_path):
    context, note_id = _setup(tmp_path)
    try:
        (tmp_path / "mod.py").write_text(CODE + "\ndef added():\n    pass\n", encoding="utf-8")
        scan_project(context, full=True)
        assert memory_show(context, note_id)["item"].get("outdated") is True
        memory_update(context, note_id, description="re-checked after the edit")
        item = memory_show(context, note_id)["item"]
        assert item["evidence"]["code_hashes"] == {"mod.py": _stored_hash(context)}
        assert "outdated" not in item
    finally:
        context.close()


def test_deleted_file_marks_note_outdated(tmp_path):
    context, note_id = _setup(tmp_path)
    try:
        (tmp_path / "mod.py").unlink()
        scan_project(context, full=True)
        assert memory_show(context, note_id)["item"].get("outdated") is True
    finally:
        context.close()
