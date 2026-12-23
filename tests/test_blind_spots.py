import json

from zenlo.app.context import initialize_project
from zenlo.app.services import (
    blind_spots,
    plan_edit,
    query_impact,
    scan_project,
    verify_edit,
    what_changed,
)
from zenlo.cli.main import main
from zenlo.interfaces.mcp import _bounded_result

PARTIAL_JSON = json.dumps({f"k{i}": 1 for i in range(1000)})


def _project(tmp_path):
    (tmp_path / "mod.py").write_text(
        "def caller():\n"
        "    lonely()\n"
        "\n"
        "\n"
        "def lonely():\n"
        "    pass\n"
        "\n"
        "\n"
        "import not_a_project_module\n"
        "from .. import thing\n",
        encoding="utf-8",
    )
    (tmp_path / "big.json").write_text(PARTIAL_JSON, encoding="utf-8")
    context = initialize_project(tmp_path, name="t")
    scan_project(context, full=True)
    return context


def test_blind_spots_reports_incomplete_files_and_unresolved_imports(tmp_path):
    context = _project(tmp_path)
    try:
        spots = blind_spots(context)
        assert spots["map_stale"] is False
        assert "big.json" in spots["incomplete_files"]
        assert spots["unresolved_imports"] >= 1
        assert "dynamic imports and reflection" in spots["never_analyzed"]
    finally:
        context.close()


def test_query_impact_includes_blind_spots_and_can_skip_them(tmp_path):
    context = _project(tmp_path)
    try:
        with_spots = query_impact(context, "sym:mod.py#lonely")
        assert with_spots["blind_spots"]["unresolved_imports"] >= 1
        without = query_impact(context, "sym:mod.py#lonely", with_blind_spots=False)
        assert "blind_spots" not in without
    finally:
        context.close()


def test_plan_and_verify_and_what_changed_include_blind_spots(tmp_path):
    context = _project(tmp_path)
    try:
        assert "blind_spots" in plan_edit(context, "sym:mod.py#lonely")
        assert "blind_spots" in verify_edit(context)
        assert "blind_spots" in what_changed(context)
    finally:
        context.close()


def test_mcp_bounded_result_keeps_blind_spots():
    spots = {"map_stale": True, "incomplete_files": ["a.json"], "unresolved_imports": 3}
    value = {
        "affected": [{"id": f"n{i}", "label": "x" * 40} for i in range(200)],
        "blind_spots": spots,
    }
    out = _bounded_result(value, {"max_tokens": 150})
    assert isinstance(out, dict)
    assert out["blind_spots"] == spots


def test_cli_plan_shows_blind_spots_and_never_says_safe(tmp_path, capsys):
    context = _project(tmp_path)
    project = str(tmp_path)
    context.close()
    assert main(["query", "plan", "sym:mod.py#caller", "--project", project]) == 0
    out = capsys.readouterr().out
    assert "blind spots:" in out
    assert "no dependents found in the map" in out
    assert "safe" not in out.lower()
