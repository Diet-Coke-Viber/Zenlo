from zenlo.app.context import initialize_project
from zenlo.app.services import _disk_entities, scan_project
from zenlo.core.indexing.scanner import MAX_SOURCE_BYTES

BIG = "def huge():\n    pass\n# " + "a" * (MAX_SOURCE_BYTES + 500_000) + "\n"


def _project(tmp_path):
    (tmp_path / "big.py").write_text(BIG, encoding="utf-8")
    (tmp_path / "small.py").write_text("def small():\n    pass\n", encoding="utf-8")
    return initialize_project(tmp_path, name="t")


def _file_row(context, path):
    rows = context.database.query(
        "SELECT size_bytes, content_hash, parse_status, parse_error FROM files WHERE path = ?",
        (path,),
    )
    return dict(rows[0]) if rows else None


def test_large_source_is_skipped_with_warning_and_hash_stored(tmp_path):
    context = _project(tmp_path)
    try:
        summary = scan_project(context, full=True)
        assert any("big.py" in w and "skipped: larger than 2 MB" in w for w in summary.warnings)
        row = _file_row(context, "big.py")
        assert row is not None
        assert row["parse_status"] == "warning"
        assert row["parse_error"] == "skipped: larger than 2 MB"
        assert row["content_hash"], "the hash must be stored or the file looks changed forever"
        assert row["size_bytes"] > MAX_SOURCE_BYTES
        huge = context.database.query(
            "SELECT 1 FROM graph_nodes WHERE label LIKE 'huge%'"
        )
        assert not huge, "the oversized file must not be parsed"
        assert _file_row(context, "small.py")["parse_status"] == "ok"
    finally:
        context.close()


def test_second_scan_reports_large_file_unchanged(tmp_path):
    context = _project(tmp_path)
    try:
        scan_project(context, full=True)
        summary = scan_project(context, full=False)
        changes = summary.changes
        assert changes["unchanged"] == 2
        assert changes["modified"] == 0 and changes["new"] == 0
        assert not any("big.py" in w and "without a usable snapshot" in w for w in summary.warnings)
        assert _file_row(context, "big.py")["parse_error"] == "skipped: larger than 2 MB"
        assert not context.database.query("SELECT 1 FROM graph_nodes WHERE label LIKE 'huge%'")
    finally:
        context.close()


def test_disk_entities_skips_large_file(tmp_path):
    context = _project(tmp_path)
    try:
        scan_project(context, full=True)
        found, error = _disk_entities(context, "big.py")
        assert found == {}
        assert error == "skipped: larger than 2 MB"
    finally:
        context.close()
