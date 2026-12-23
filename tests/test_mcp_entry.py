import io

from zenlo.app.context import initialize_project
from zenlo.app.integration import _body
from zenlo.app.services import scan_project
from zenlo.cli.main import _build_parser
from zenlo.interfaces.mcp import DEFAULT_TOOL_NAMES, TOOL_SPECS, Server, Tools

EXPECTED_DEFAULT = (
    "brief",
    "read_symbol",
    "impact",
    "verify_edit",
    "search",
    "propose_memory",
    "update_memory",
    "dispute_memory",
)


def _server(tmp_path, *, all_tools=False):
    context = initialize_project(tmp_path, name="t")
    (tmp_path / "mod.py").write_text("def a():\n    pass\n", encoding="utf-8")
    scan_project(context, full=True)
    tools = Tools(context, refresh_on_call=False, all_tools=all_tools)
    return context, Server(tools, io.StringIO())


def _listed_names(server):
    reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    return [spec["name"] for spec in reply["result"]["tools"]]


def test_tools_list_default_is_the_eight_entry_tools():
    names = TOOL_SPECS and tuple(spec["name"] for spec in TOOL_SPECS)
    assert DEFAULT_TOOL_NAMES == EXPECTED_DEFAULT
    assert set(EXPECTED_DEFAULT) <= set(names)


def test_server_default_lists_only_entry_tools(tmp_path):
    context, server = _server(tmp_path)
    try:
        assert _listed_names(server) == list(EXPECTED_DEFAULT)
    finally:
        context.close()


def test_server_all_tools_lists_everything(tmp_path):
    context, server = _server(tmp_path, all_tools=True)
    try:
        listed = _listed_names(server)
        assert listed == [spec["name"] for spec in TOOL_SPECS]
        assert len(listed) > len(EXPECTED_DEFAULT)
    finally:
        context.close()


def test_hidden_tool_is_still_callable(tmp_path):
    context, server = _server(tmp_path)
    try:
        assert "hotspots" not in _listed_names(server)
        reply = server._call_tool(
            {"jsonrpc": "2.0", "id": 2, "params": {"name": "hotspots", "arguments": {}}}
        )
        text = reply["result"]["content"][0]["text"]
        assert "unknown tool" not in text
        assert "isError" not in reply["result"]
    finally:
        context.close()


def test_every_tool_description_says_when_to_use_it():
    missing = [spec["name"] for spec in TOOL_SPECS if "Use " not in spec["description"]]
    assert missing == []


def test_cli_mcp_accepts_all_tools():
    parser = _build_parser()
    assert parser.parse_args(["mcp"]).all_tools is False
    assert parser.parse_args(["mcp", "--all-tools"]).all_tools is True


def test_body_lists_the_flow_first_with_real_cli_commands():
    body = _body(__import__("pathlib").Path("."), "zenlo")
    flow = body[body.index("## Suggested flow") : body.index("## How to query it")]
    positions = [
        flow.index(step)
        for step in (
            "brief",
            "read_symbol",
            "impact",
            "verify_edit",
            "propose_memory",
        )
    ]
    assert positions == sorted(positions)
    # CLI commands that really exist (checked with zenlo query --help)
    assert "zenlo query search" in flow
    assert "zenlo query node" in flow
    assert "zenlo query plan" in flow
    assert "zenlo doctor" in flow
