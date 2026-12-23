import pytest

from zenlo.app.context import initialize_project
from zenlo.app.memory_services import memory_approve, memory_reject
from zenlo.app.services import _memory_brief
from zenlo.interfaces.mcp import TOOL_SPECS, WRITE_TOOLS, Tools


def _tools(tmp_path):
    context = initialize_project(tmp_path, name="t")
    return context, Tools(context, refresh_on_call=False)


def _finding(tools):
    return tools.propose_memory(
        {"kind": "task", "title": "Fix the flaky test", "description": "seen twice"}
    )


def test_inferred_finding_is_visible_with_ai_label_at_once(tmp_path):
    context, tools = _tools(tmp_path)
    try:
        created = _finding(tools)
        assert created["approval"] == "unapproved"
        assert created["origin"] == "INFERRED"
        from zenlo.core.memory.store import MemoryStore

        row = MemoryStore(context.database.connection).require(created["public_id"])
        assert row["label"] == "AI finding"
        assert _memory_brief(row)["label"] == "AI finding"
    finally:
        context.close()


def test_labels_cover_every_state(tmp_path):
    context, _tools_ = _tools(tmp_path)
    try:
        from zenlo.core.memory.store import MemoryStore

        store = MemoryStore(context.database.connection)
        with context.database.transaction():
            inferred = store.add("task", "inferred one", origin="INFERRED")
        with context.database.transaction():
            supplied = store.add("task", "user one", origin="USER_SUPPLIED")
        approved = memory_approve(context, inferred["public_id"])
        rejected = memory_reject(context, supplied["public_id"])
        assert approved["label"] == "confirmed by user"
        assert rejected["label"] == "rejected"
        with context.database.transaction():
            plain = store.add("task", "plain one")
        assert plain["label"] == "unconfirmed"
    finally:
        context.close()


def test_propose_memory_is_authored_by_ai(tmp_path):
    context, tools = _tools(tmp_path)
    try:
        created = _finding(tools)
        row = context.database.query(
            "SELECT created_by, updated_by FROM memory_items WHERE public_id = ?",
            (created["public_id"],),
        )[0]
        assert row["created_by"] == "ai"
        assert row["updated_by"] == "ai"
    finally:
        context.close()


def test_ai_can_update_a_finding_with_a_reason(tmp_path):
    context, tools = _tools(tmp_path)
    try:
        created = _finding(tools)
        updated = tools.update_memory(
            {
                "id": created["public_id"],
                "reason": "narrowed after reading the test",
                "description": "fails only on Windows",
            }
        )
        assert updated["description"] == "fails only on Windows"
        history = context.database.query(
            "SELECT actor, reason FROM memory_history WHERE item_public_id = ? "
            "ORDER BY id DESC LIMIT 1",
            (created["public_id"],),
        )[0]
        assert history["actor"] == "ai"
        assert history["reason"] == "narrowed after reading the test"
    finally:
        context.close()


def test_update_requires_a_change_and_refuses_confirmed_items(tmp_path):
    context, tools = _tools(tmp_path)
    try:
        created = _finding(tools)
        with pytest.raises(ValueError):
            tools.update_memory({"id": created["public_id"], "reason": "nothing"})
        memory_approve(context, created["public_id"])
        with pytest.raises(ValueError, match="dispute_memory"):
            tools.update_memory(
                {"id": created["public_id"], "reason": "try", "title": "changed"}
            )
        disputed = tools.dispute_memory(
            {"id": created["public_id"], "reason": "the evidence is gone"}
        )
        disputes = disputed["evidence"]["disputes"]
        assert disputes[-1] == {"by": "ai", "reason": "the evidence is gone"}
    finally:
        context.close()


def test_write_tools_are_registered_and_annotated():
    assert WRITE_TOOLS == ("propose_memory", "update_memory", "dispute_memory")
    specs = {spec["name"]: spec for spec in TOOL_SPECS}
    for name in WRITE_TOOLS:
        assert name in specs, name
        assert specs[name]["annotations"]["readOnlyHint"] is False
    for name in ("update_memory", "dispute_memory"):
        assert set(specs[name]["inputSchema"]["required"]) >= {"id", "reason"}
    assert "approve" not in specs and "delete" not in specs


def test_wording_no_longer_blocks_on_human_approval(tmp_path):
    context, tools = _tools(tmp_path)
    try:
        assert "draft" not in TOOL_SPECS[0]["name"]
        by_name = {spec["name"]: spec for spec in TOOL_SPECS}
        description = by_name["propose_memory"]["description"].lower()
        assert "draft" not in description
        assert "until a human approves" not in description
        assert "AI finding" in by_name["propose_memory"]["description"]
        assert set(tools.handlers) >= set(WRITE_TOOLS)
    finally:
        context.close()
