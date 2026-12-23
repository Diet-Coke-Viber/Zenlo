import json

from zenlo.app.context import initialize_project
from zenlo.app.memory_services import memory_add, memory_link
from zenlo.app.services import scan_project
from zenlo.core.export.html_exporter import MAX_EXPORT_BYTES, MAX_EXPORT_NODES
from zenlo.core.export.viewer_template import HTML_TEMPLATE

CODE = "def target():\n    return 1\n"


def _project(tmp_path):
    (tmp_path / "mod.py").write_text(CODE, encoding="utf-8")
    context = initialize_project(tmp_path, name="t")
    scan_project(context, full=True)
    note = memory_add(context, "decision", "constant choice", "target returns 1")
    memory_link(context, note["public_id"], "sym:mod.py#target", "memory_references_code")
    scan_project(context, full=True)
    return context, note["public_id"]


def _memory_metadata(context, note_id):
    row = context.database.query(
        "SELECT metadata_json FROM graph_nodes WHERE public_id = ?", (note_id,)
    )[0]
    return json.loads(row["metadata_json"])


def test_memory_node_metadata_has_label_and_outdated_flag(tmp_path):
    context, note_id = _project(tmp_path)
    try:
        metadata = _memory_metadata(context, note_id)
        assert metadata["label"] == "AI finding" or metadata["label"] == "unconfirmed"
        assert metadata["outdated"] is False
        (tmp_path / "mod.py").write_text(CODE + "\ndef added():\n    pass\n", encoding="utf-8")
        scan_project(context, full=True)
        assert _memory_metadata(context, note_id)["outdated"] is True
    finally:
        context.close()


def test_export_has_node_view_sections_and_stays_offline(tmp_path):
    context, _note_id = _project(tmp_path)
    try:
        from zenlo.app.services import export_visualization

        result = export_visualization(context)
        html = result.path.read_text(encoding="utf-8")
    finally:
        context.close()
    for marker in (
        'id="detail-uses"',
        'id="detail-used-by"',
        'id="detail-tests"',
        'id="detail-notes"',
        'id="detail-file-state"',
        'id="neighbors-only"',
        "Neighbors only",
    ):
        assert marker in html, marker
    # Offline: no external resources and no network APIs.
    assert 'src="http' not in html and 'href="http' not in html
    assert "fetch(" not in html and "XMLHttpRequest" not in html
    assert len(html.encode("utf-8")) <= MAX_EXPORT_BYTES
    assert result.nodes <= MAX_EXPORT_NODES


def test_viewer_inserts_project_text_with_textContent_only():
    assert ".innerHTML" not in HTML_TEMPLATE
    assert "insertAdjacentHTML" not in HTML_TEMPLATE
    # The new node-view sections are filled through text nodes.
    assert "document.createTextNode" in HTML_TEMPLATE
    assert "addLine(detailNotes" in HTML_TEMPLATE
    assert "addLine(detailTests" in HTML_TEMPLATE


def test_viewer_has_test_detection_and_neighbor_toggle():
    assert "function isTestPath(" in HTML_TEMPLATE
    assert "neighborsOnly" in HTML_TEMPLATE
    assert 'getElementById("neighbors-only")' in HTML_TEMPLATE


def test_rendered_js_keeps_backslash_regex():
    # A Python template string once ate one level of escapes: the path
    # separator regex must match a backslash and the test-name regex must
    # keep its \. escapes in the rendered document.
    from zenlo.core.export.html_exporter import render_html

    html = render_html({"nodes": [], "edges": []}, "x")
    assert r'replace(/\\/g, "/")' in html
    assert r"/^test_.+\.py$" in html
