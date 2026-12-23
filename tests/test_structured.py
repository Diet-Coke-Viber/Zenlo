import json

from zenlo.app.context import initialize_project
from zenlo.app.services import project_doctor, scan_project
from zenlo.core.indexing.languages.project_info import ProjectInfoExtractor
from zenlo.core.indexing.languages.structured import StructuredExtractor


def run(fmt, text):
    return StructuredExtractor(fmt).extract("f", text.encode())


def names(result):
    return [e.qualified_name for e in result.entities]


def test_truncation_is_reported():
    result = run("json", json.dumps({f"k{i}": 1 for i in range(1000)}))
    assert len(result.entities) == 300
    assert result.parse_status == "warning"
    assert "partial" in result.parse_error


def test_exact_limit_is_not_partial():
    assert run("json", json.dumps({f"k{i}": 1 for i in range(300)})).parse_status == "ok"


def test_yaml_steps_ports_and_documents():
    steps = run("yaml", "steps:\n  - uses: a\n  - run: b\nports:\n  - 80:80\n")
    assert "steps[0].uses" in names(steps)
    assert not any(n.startswith("ports.80") or "- " in n for n in names(steps))
    multi = run("yaml", "x: &a\n  k: 1\ny: *a\n---\nz: 2\n")
    assert {"doc0.y.k", "doc1.z"} <= set(names(multi))


def test_bad_yaml_warns_instead_of_crashing():
    assert run("yaml", "a: [1,\n").parse_status == "warning"


def test_recursive_alias_terminates():
    assert run("yaml", "a: &x\n  b: *x\n").parse_status == "warning"


# --- Step 6: partial files surface in scan warnings and project_doctor ---


def test_scan_warns_about_partial_json_and_doctor_shows_it(tmp_path):
    (tmp_path / "big.json").write_text(
        json.dumps({f"k{i}": 1 for i in range(1000)}), encoding="utf-8"
    )
    with initialize_project(tmp_path, name="t") as context:
        summary = scan_project(context, full=True)
        assert any("big.json" in w and "partial" in w for w in summary.warnings)
        checks = {c["name"]: c for c in project_doctor(context)["checks"]}
        assert checks["partial-files"]["status"] == "warning"
        assert "big.json" in checks["partial-files"]["detail"]


def test_project_info_truncation_is_partial():
    text = "\n".join(f"K{i}=v" for i in range(600))
    result = ProjectInfoExtractor("env-example").extract(".env.example", text.encode())
    assert len(result.entities) == 500
    assert result.parse_status == "warning"
    assert "partial" in result.parse_error


def test_relation_limit_warns(tmp_path, monkeypatch):
    monkeypatch.setattr("zenlo.core.graph.writer.RELATION_LIMIT", 2)
    (tmp_path / "mod.py").write_text(
        "def a():\n    pass\n\n"
        "def b():\n    a()\n\n"
        "def c():\n    a()\n\n"
        "def d():\n    a()\n",
        encoding="utf-8",
    )
    with initialize_project(tmp_path, name="t") as context:
        summary = scan_project(context, full=True)
        assert any("relations truncated" in w for w in summary.warnings)


def test_search_docs_limit_warns(tmp_path, monkeypatch):
    monkeypatch.setattr("zenlo.core.graph.writer.SEARCH_DOCS_LIMIT", 2)
    (tmp_path / "mod.py").write_text(
        "def a():\n    pass\n\n\ndef b():\n    a()\n", encoding="utf-8"
    )
    with initialize_project(tmp_path, name="t") as context:
        summary = scan_project(context, full=True)
        assert any("search index truncated" in w for w in summary.warnings)
