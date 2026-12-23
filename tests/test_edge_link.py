import json
from types import SimpleNamespace

from zenlo.app.context import initialize_project
from zenlo.app.services import query_callees, query_callers, query_impact, scan_project
from zenlo.core.export.viewer_template import HTML_TEMPLATE as VIEWER_TEMPLATE
from zenlo.interfaces.mcp import _edge_brief

MOD_PY = (
    "from helper import util\n"
    "\n"
    "class A:\n"
    "    def run(self):\n"
    "        pass\n"
    "\n"
    "    def go(self):\n"
    "        self.run()\n"
    "\n"
    "\n"
    "def start():\n"
    "    util()\n"
)

HELPER_PY = "def util():\n    pass\n"

APP_JS = (
    "function run() {}\n"
    "function bare() { run(); }\n"
    "function lost() { missing(); }\n"
)


def _scan_project(tmp_path):
    (tmp_path / "mod.py").write_text(MOD_PY, encoding="utf-8")
    (tmp_path / "helper.py").write_text(HELPER_PY, encoding="utf-8")
    (tmp_path / "app.js").write_text(APP_JS, encoding="utf-8")
    context = initialize_project(tmp_path, name="t")
    scan_project(context, full=True)
    return context


def _call_links(context):
    rows = context.database.query(
        "SELECT s.public_id AS source, t.public_id AS target, e.metadata_json "
        "FROM graph_edges e "
        "JOIN graph_nodes s ON s.id = e.source_node_id "
        "JOIN graph_nodes t ON t.id = e.target_node_id "
        "WHERE e.kind = 'calls'"
    )
    links = {}
    for row in rows:
        metadata = json.loads(row["metadata_json"] or "{}")
        links[(row["source"], row["target"])] = metadata.get("link")
    return links


def test_every_call_edge_has_a_link(tmp_path):
    context = _scan_project(tmp_path)
    try:
        links = _call_links(context)
        assert links, "expected call edges from the sample project"
        assert all(link is not None for link in links.values()), links
        assert links[("sym:mod.py#A.go", "sym:mod.py#A.run")] == "same-file"
        assert links[("sym:mod.py#start", "sym:helper.py#util")] == "import-matched"
        assert links[("sym:app.js#bare", "sym:app.js#run")] == "name-matched"
        unresolved = [
            (source, target)
            for (source, target), link in links.items()
            if "missing" in target
        ]
        assert unresolved and all(links[key] == "unresolved" for key in unresolved)
    finally:
        context.close()


def test_callers_and_callees_return_link_not_confidence(tmp_path):
    context = _scan_project(tmp_path)
    try:
        callers = query_callers(context, "run")
        assert callers
        assert all("confidence" not in row for row in callers)
        assert all(row.get("link") for row in callers)
        assert {row["link"] for row in callers} == {"same-file", "name-matched"}

        callees = query_callees(context, "go")
        assert callees
        assert all("confidence" not in row for row in callees)
        assert callees[0]["link"] == "same-file"
    finally:
        context.close()


def test_query_impact_returns_link_not_confidence(tmp_path):
    context = _scan_project(tmp_path)
    try:
        impact = query_impact(context, "sym:mod.py#A.run")
        call_rows = [row for row in impact["affected"] if row["via"] == "calls"]
        assert call_rows
        assert all("confidence" not in row for row in call_rows)
        assert all(row.get("link") == "same-file" for row in call_rows)
    finally:
        context.close()


def test_mcp_edge_brief_returns_link_not_confidence():
    edge = SimpleNamespace(
        source_public_id="sym:app.js#bare",
        target_public_id="sym:app.js#run",
        kind="calls",
        start_line=2,
        metadata={"link": "name-matched", "resolution": "resolved"},
        confidence=0.8,
    )
    brief = _edge_brief(edge)
    assert brief["link"] == "name-matched"
    assert "confidence" not in brief


def test_mcp_edge_brief_derives_link_for_legacy_metadata():
    legacy_import = SimpleNamespace(
        source_public_id="sym:mod.py#start",
        target_public_id="sym:helper.py#util",
        kind="calls",
        start_line=3,
        metadata={"resolution": "resolved", "resolved_via": "import"},
        confidence=0.95,
    )
    assert _edge_brief(legacy_import)["link"] == "import-matched"

    legacy_unresolved = SimpleNamespace(
        source_public_id="sym:app.js#lost",
        target_public_id="module:missing",
        kind="calls",
        start_line=3,
        metadata={"resolution": "unresolved"},
        confidence=0.8,
    )
    assert _edge_brief(legacy_unresolved)["link"] == "unresolved"


def test_viewer_draws_weak_links_dashed_with_legend():
    assert 'edge.metadata.link === "name-matched"' in VIEWER_TEMPLATE
    assert 'edge.metadata.link === "unresolved"' in VIEWER_TEMPLATE
    assert "setLineDash" in VIEWER_TEMPLATE
    assert "dashed: name-matched or unresolved" in VIEWER_TEMPLATE
