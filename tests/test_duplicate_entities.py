from zenlo.app.context import initialize_project
from zenlo.core.graph.writer import GraphWriter
from zenlo.core.indexing.languages.base import ParsedEntity, ParsedFile, SourceSpan
from zenlo.core.indexing.languages.structured import StructuredExtractor
from zenlo.core.indexing.scanner import ScannedFile, ScanResult
from zenlo.foundation.hashing import sha256_bytes, utc_now_iso


def test_markdown_repeated_headings_get_unique_names():
    text = "# Title\n\n## Notes\n\na\n\n## Notes\n\nb\n\n## Notes\n"
    parsed = StructuredExtractor("markdown").extract("doc.md", text.encode())
    names = [entity.qualified_name for entity in parsed.entities]
    assert names[0] == "Title"
    assert len(names) == len(set(names)), names
    assert [n for n in names if n.startswith("Title::Notes")] == [
        "Title::Notes",
        "Title::Notes#2",
        "Title::Notes#3",
    ]


def _scanned_with_duplicates() -> ScannedFile:
    span = SourceSpan(1, 1, 1, 1)
    parsed = ParsedFile(
        relative_path="dup.py",
        module_name="dup",
        entities=(
            ParsedEntity("function", "run", "run", None, span, False),
            ParsedEntity("function", "run", "run", None, span, False),
            ParsedEntity("function", "other", "other", None, span, False),
        ),
        imports=(),
        parse_status="ok",
        parse_error=None,
    )
    source = b"def run(): pass\n"
    return ScannedFile(
        relative_path="dup.py",
        size_bytes=len(source),
        content_hash=sha256_bytes(source),
        mtime_ns=0,
        parse_status="ok",
        parse_error=None,
        parsed=parsed,
    )


def test_writer_skips_duplicate_entities_instead_of_failing(tmp_path):
    context = initialize_project(tmp_path, name="t")
    try:
        scan = ScanResult(
            files=(_scanned_with_duplicates(),), warnings=(), started_at=utc_now_iso()
        )
        result = GraphWriter(context.database, root=context.root).replace_snapshot(scan)
        assert result.entities == 2  # the second 'run' is skipped, not fatal
        assert any("duplicate entity" in warning for warning in result.warnings)
        rows = context.database.query(
            "SELECT qualified_name FROM entities WHERE file_id = "
            "(SELECT id FROM files WHERE path = 'dup.py') ORDER BY qualified_name"
        )
        assert [row["qualified_name"] for row in rows] == ["other", "run"]
        nodes = context.database.query(
            "SELECT COUNT(*) AS n FROM graph_nodes WHERE public_id = 'sym:dup.py#run'"
        )
        assert nodes[0]["n"] == 1
    finally:
        context.close()
