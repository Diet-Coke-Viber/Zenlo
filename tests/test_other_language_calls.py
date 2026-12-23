import json

from zenlo.app.context import initialize_project
from zenlo.app.services import query_callers, scan_project
from zenlo.core.indexing.languages.javascript_parser import JSExtractor
from zenlo.core.indexing.languages.tree_languages import TreeLanguageExtractor


def resolved_calls(parsed):
    return {
        (
            parsed.entities[r.source_index].qualified_name,
            parsed.entities[r.resolved_index].qualified_name,
        )
        for r in parsed.relations
        if r.kind == "calls" and r.resolved_index is not None
    }


# --- JavaScript (parser flags member calls; writer must not guess) ---

JS_SOURCE = (
    "function run() {}\n"
    "function other(x) { x.run(); }\n"
    "function bare() { run(); }\n"
    "class C { go() { this.run(); } }\n"
)


def test_js_member_call_is_flagged_via_attribute():
    parsed = JSExtractor().extract("m.js", JS_SOURCE.encode())
    by_caller = {
        parsed.entities[r.source_index].qualified_name: r
        for r in parsed.relations
        if r.kind == "calls" and r.target_name == "run"
    }
    assert by_caller["bare"].via_attribute is False
    assert by_caller["other"].via_attribute is True
    assert by_caller["C.go"].via_attribute is False  # this.run() is not a guess


def test_js_unknown_receiver_creates_no_edge(tmp_path):
    (tmp_path / "app.js").write_text(JS_SOURCE, encoding="utf-8")
    with initialize_project(tmp_path, name="t") as context:
        scan_project(context, full=True)
        dumped = json.dumps(query_callers(context, "run"), default=str)
        assert "#bare" in dumped
        assert "#C.go" in dumped or "C.go" in dumped
        assert "#other" not in dumped


# --- Go ---

GO_SOURCE = (
    "package sample\n"
    "type T struct{}\n"
    "func run() {}\n"
    "func other(x T) { x.run() }\n"
    "func bare() { run() }\n"
)


def test_go_unknown_receiver_does_not_link():
    parsed = TreeLanguageExtractor("go").extract("m.go", GO_SOURCE.encode())
    found = resolved_calls(parsed)
    assert ("bare", "run") in found
    assert ("other", "run") not in found


# --- Java ---

JAVA_SOURCE = (
    "class A {\n"
    "    void run() {}\n"
    "    void other(Object x) { x.run(); }\n"
    "    void bare() { run(); }\n"
    "    void viaThis() { this.run(); }\n"
    "}\n"
)


def test_java_unknown_receiver_does_not_link():
    parsed = TreeLanguageExtractor("java").extract("A.java", JAVA_SOURCE.encode())
    found = resolved_calls(parsed)
    assert ("A.bare", "A.run") in found
    assert ("A.viaThis", "A.run") in found
    assert ("A.other", "A.run") not in found


# --- Rust ---

RUST_SOURCE = (
    "fn run() {}\n"
    "fn other(x: i32) { x.run(); }\n"
    "fn bare() { run(); }\n"
)

RUST_SELF_SOURCE = (
    "struct S;\n"
    "impl S {\n"
    "    fn run(&self) {}\n"
    "    fn go(&self) { self.run(); }\n"
    "}\n"
)


def test_rust_unknown_receiver_does_not_link():
    parsed = TreeLanguageExtractor("rust").extract("m.rs", RUST_SOURCE.encode())
    found = resolved_calls(parsed)
    assert ("bare", "run") in found
    assert ("other", "run") not in found


def test_rust_self_call_still_links():
    parsed = TreeLanguageExtractor("rust").extract("m.rs", RUST_SELF_SOURCE.encode())
    found = resolved_calls(parsed)
    assert ("S.go", "S.run") in found
