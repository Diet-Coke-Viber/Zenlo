from zenlo.app.context import initialize_project
from zenlo.app.integration import CONTROLS
from zenlo.app.services import plan_edit, query_hotspots, scan_project
from zenlo.cli.main import main
from zenlo.interfaces.mcp import TOOL_SPECS

MOD_PY = (
    "class A:\n"
    "    def run(self):\n"
    "        pass\n"
    "\n"
    "    def go(self):\n"
    "        self.run()\n"
)


def _scanned_context(tmp_path):
    (tmp_path / "mod.py").write_text(MOD_PY, encoding="utf-8")
    context = initialize_project(tmp_path, name="t")
    scan_project(context, full=True)
    return context


def test_plan_edit_returns_facts_not_risk(tmp_path):
    context = _scanned_context(tmp_path)
    try:
        result = plan_edit(context, "sym:mod.py#A.run")
        assert "risk" not in result
        assert "hint" not in result
        assert result["facts"] == {
            "direct_callers": 1,
            "transitive_dependents": 0,
            "dependent_files": 1,
            "detected_test_files": 0,
        }
        assert "commands" not in result["tests"]
        assert result["order"] == [
            "Review the callers listed.",
            "Check the listed test files.",
            "Rescan the map after editing.",
        ]
    finally:
        context.close()


def test_cli_plan_text_prints_facts(tmp_path, capsys):
    context = _scanned_context(tmp_path)
    project = str(tmp_path)
    context.close()
    assert main(["query", "plan", "sym:mod.py#A.run", "--project", project]) == 0
    out = capsys.readouterr().out
    assert "facts:" in out
    assert "risk" not in out
    assert "link same-file" in out


def test_hotspots_no_test_value_is_renamed(tmp_path):
    context = _scanned_context(tmp_path)
    try:
        rows = {row["id"]: row for row in query_hotspots(context)}
        assert rows["sym:mod.py#A.run"]["risk"] == "no test detected"
    finally:
        context.close()


def test_descriptions_do_not_advertise_risk_score():
    spec = next(s for s in TOOL_SPECS if s["name"] == "plan_edit")
    assert "risk score" not in spec["description"]
    assert "facts" in spec["description"]
    control = next(c for c in CONTROLS if c.key == "plan-edit")
    assert "risk" not in control.why
