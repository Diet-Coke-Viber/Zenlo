from zenlo.app.context import initialize_project
from zenlo.app.services import query_callers, query_importers, scan_project
from zenlo.core.indexing.tsconfig import resolve_alias

PATHS = frozenset({"web/src/lib/m.ts", "web/src/ui/index.tsx"})


def test_alias(tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "web/base.json").write_text('{"compilerOptions":{"paths":{"@/*":["./src/*"]}}}')
    (tmp_path / "web/tsconfig.json").write_text('{ // c\n "extends": "./base.json", /* d */ }')

    def go(module):
        return resolve_alias(tmp_path, "web/src/i.ts", module, PATHS)

    assert go("@/lib/m") == (True, "web/src/lib/m.ts")
    assert go("@/ui") == (True, "web/src/ui/index.tsx")
    assert go("@/missing") == (True, None)
    assert go("react") == (False, None)


ALIASED_APP = 'import { m } from "@/lib/m";\n\nexport function run() {\n  return m();\n}\n'
LIB = "export function m() {\n  return 1;\n}\n"
TSCONFIG = '{\n  // alias\n  "compilerOptions": {\n    "baseUrl": ".",\n    "paths": { "@/*": ["./src/*"] },\n  },\n}\n'


def _write_alias_project(tmp_path):
    (tmp_path / "web" / "src" / "lib").mkdir(parents=True)
    (tmp_path / "web" / "src" / "lib" / "m.ts").write_text(LIB, encoding="utf-8")
    (tmp_path / "web" / "src" / "app.ts").write_text(ALIASED_APP, encoding="utf-8")
    (tmp_path / "web" / "tsconfig.json").write_text(TSCONFIG, encoding="utf-8")


def test_alias_import_resolves_and_callers_find_importer(tmp_path):
    _write_alias_project(tmp_path)
    with initialize_project(tmp_path, name="t") as context:
        scan_project(context, full=True)
        importers = query_importers(context, "web/src/lib/m.ts")
        assert importers, "the aliased import should point at the real file"
        row = context.database.query(
            "SELECT i.resolution, n.public_id AS resolved FROM imports i "
            "LEFT JOIN graph_nodes n ON n.id = i.resolved_module_node_id WHERE i.module = ?",
            ("@/lib/m",),
        )[0]
        assert row["resolution"] == "resolved"
        assert row["resolved"] == "module:web/src/lib/m.ts"
        dumped = str(query_callers(context, "m"))
        assert "web/src/app.ts" in dumped


def test_tsconfig_change_triggers_full_scan(tmp_path, monkeypatch):
    _write_alias_project(tmp_path)
    with initialize_project(tmp_path, name="t") as context:
        scan_project(context, full=True)
        calls = {"full": 0}
        import zenlo.app.services as services

        original = services.scan_source_tree

        def spy(root, options):
            calls["full"] += 1
            return original(root, options)

        monkeypatch.setattr(services, "scan_source_tree", spy)
        # Only the tsconfig changed: an incremental scan alone would miss it.
        (tmp_path / "web" / "tsconfig.json").write_text(
            TSCONFIG.replace("./src/*", "./src/lib/*"), encoding="utf-8"
        )
        summary = scan_project(context, full=False)
        assert calls["full"] == 1
        assert summary.incremental is False
