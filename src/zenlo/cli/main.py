"""ZENLO command-line interface.

The CLI is a thin adapter over ``zenlo.app``. It contains no parsing, storage,
or graph logic, so a desktop client can call the same services.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from zenlo import __version__
from zenlo.app.context import initialize_project, open_project
from zenlo.app.memory_services import (
    memory_add,
    memory_approve,
    memory_archive,
    memory_constraints,
    memory_decisions,
    memory_hierarchy,
    memory_history,
    memory_idea_links,
    memory_ingest,
    memory_link,
    memory_linked_code,
    memory_linked_memory,
    memory_list,
    memory_reject,
    memory_requirements,
    memory_review,
    memory_show,
    memory_stats,
    memory_suggest,
    memory_supersede,
    memory_tasks,
    memory_unlink,
    memory_unresolved,
    memory_update,
    memory_verifications,
)
from zenlo.app.memory_services import (
    memory_linked_memory as memory_links_for_code,
)
from zenlo.app.services import (
    architecture_checks,
    architecture_markdown,
    architecture_overview,
    branch_guidance,
    export_visualization,
    onboard,
    plan_edit,
    project_status,
    query_callees,
    query_callers,
    query_classes,
    query_connected,
    query_files,
    query_files_by_language,
    query_functions,
    query_importers,
    query_imports,
    query_neighbors,
    query_node,
    query_path,
    query_relations,
    query_search,
    query_subclasses,
    query_superclasses,
    query_symbols,
    query_tests,
    query_unresolved_imports,
    scan_project,
    session_handoff,
    trace_entry,
    watch_project,
)
from zenlo.foundation.config import PRODUCT_LIMIT_BYTES
from zenlo.foundation.errors import StorageBudgetExceeded, ZenloError


def _format_bytes(value: int) -> str:
    if value < 1024:
        return f"{value} B"
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} KiB"
    return f"{value / (1024 * 1024):.2f} MiB"


def _print_json(value: Any) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False, default=str))


def _as_dict(value: Any) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    return value


def _add_project_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--project",
        default=".",
        metavar="PATH",
        help="project root or a directory inside it (default: current directory)",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zenlo",
        description="ZENLO - local-first project intelligence for Python code.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"ZENLO {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="create .zenlo and the project database")
    init_parser.add_argument("path", nargs="?", default=".", help="project directory")
    init_parser.add_argument("--name", default=None, help="project display name")
    init_parser.add_argument(
        "--limit-bytes",
        type=int,
        default=PRODUCT_LIMIT_BYTES,
        help="lower storage cap in bytes (cannot exceed 100 MiB)",
    )
    init_parser.add_argument("--json", action="store_true", help="machine-readable output")

    scan_parser = subparsers.add_parser("scan", help="parse Python source and rebuild the graph")
    scan_parser.add_argument("path", nargs="?", default=".", help="project directory")
    scan_parser.add_argument("--full", action="store_true", help="force a clean full scan")
    scan_parser.add_argument("--json", action="store_true", help="machine-readable output")

    hook_parser = subparsers.add_parser(
        "hook", help="manage git hooks that refresh the map after commits/checkouts"
    )
    hook_sub = hook_parser.add_subparsers(dest="hook_command", required=True)
    for hook_name, hook_help in (
        ("install", "install post-commit/post-checkout hooks"),
        ("remove", "remove the ZENLO hook blocks"),
        ("status", "show whether the hooks are installed and current"),
    ):
        hook_cmd = hook_sub.add_parser(hook_name, help=hook_help)
        _add_project_argument(hook_cmd)
        hook_cmd.add_argument("--json", action="store_true")

    watch_parser = subparsers.add_parser(
        "watch", help="watch for file changes and rescan incrementally (Ctrl+C to stop)"
    )
    watch_parser.add_argument("path", nargs="?", default=".", help="project directory")
    watch_parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="poll interval in seconds (default 2.0)",
    )

    status_parser = subparsers.add_parser("status", help="show project and storage status")
    status_parser.add_argument("path", nargs="?", default=".", help="project directory")
    status_parser.add_argument("--json", action="store_true", help="machine-readable output")

    export_parser = subparsers.add_parser("export", help="write the standalone offline HTML map")
    export_parser.add_argument("path", nargs="?", default=".", help="project directory")
    export_parser.add_argument(
        "--output",
        default=None,
        help="filename or path inside .zenlo/exports (default: config export filename)",
    )
    export_parser.add_argument(
        "--focus",
        default=None,
        help="export only the neighbourhood of this node (exact id or plain name)",
    )
    export_parser.add_argument(
        "--depth",
        type=int,
        default=2,
        help="neighbourhood depth for --focus (default 2)",
    )
    export_parser.add_argument("--json", action="store_true", help="machine-readable output")

    memory_parser = subparsers.add_parser(
        "memory", help="manage requirements, decisions, constraints, tasks, verification"
    )
    memory_sub = memory_parser.add_subparsers(dest="memory_command", required=True)

    mem_list = memory_sub.add_parser("list", help="list memory records")
    _add_project_argument(mem_list)
    mem_list.add_argument("--kind")
    mem_list.add_argument("--status")
    mem_list.add_argument("--approval", help="filter by approval (e.g. unapproved drafts)")
    mem_list.add_argument("--include-archived", action="store_true")
    mem_list.add_argument("--limit", type=int, default=200)
    mem_list.add_argument("--json", action="store_true")

    mem_review = memory_sub.add_parser("review", help="list unapproved drafts to decide on")
    _add_project_argument(mem_review)
    mem_review.add_argument("--kind")
    mem_review.add_argument("--limit", type=int, default=50)
    mem_review.add_argument("--json", action="store_true")

    mem_reject = memory_sub.add_parser("reject", help="reject a draft (explicit, audited)")
    _add_project_argument(mem_reject)
    mem_reject.add_argument("id")
    mem_reject.add_argument("--reason")
    mem_reject.add_argument("--json", action="store_true")

    mem_idea = memory_sub.add_parser("idea", help="which code an idea/requirement touches")
    _add_project_argument(mem_idea)
    mem_idea.add_argument("id")
    mem_idea.add_argument("--link", action="store_true", help="link the top candidate (INFERRED)")
    mem_idea.add_argument("--limit", type=int, default=20)
    mem_idea.add_argument("--json", action="store_true")

    mem_ingest = memory_sub.add_parser(
        "ingest", help="draft decisions from ADR files and WHY/NOTE comments"
    )
    _add_project_argument(mem_ingest)
    mem_ingest.add_argument("source", nargs="?", default="all", choices=("adr", "why", "all"))
    mem_ingest.add_argument("--add", action="store_true", help="store the drafts")
    mem_ingest.add_argument("--limit", type=int, default=50)
    mem_ingest.add_argument("--json", action="store_true")

    mem_show = memory_sub.add_parser("show", help="show one record with links and history")
    _add_project_argument(mem_show)
    mem_show.add_argument("id")
    mem_show.add_argument("--json", action="store_true")

    mem_add = memory_sub.add_parser("add", help="add a memory record (explicit, audited)")
    _add_project_argument(mem_add)
    mem_add.add_argument("kind")
    mem_add.add_argument("title")
    mem_add.add_argument("--description", default="")
    mem_add.add_argument("--status")
    mem_add.add_argument("--priority")
    mem_add.add_argument("--parent")
    mem_add.add_argument("--result")
    mem_add.add_argument("--origin", default="USER_SUPPLIED")
    mem_add.add_argument("--source")
    mem_add.add_argument("--evidence")
    mem_add.add_argument("--actor", default="user")
    mem_add.add_argument("--data", help="JSON object or @path to a JSON file")
    mem_add.add_argument("--json", action="store_true")

    mem_update = memory_sub.add_parser("update", help="update a memory record")
    _add_project_argument(mem_update)
    mem_update.add_argument("id")
    mem_update.add_argument("--title")
    mem_update.add_argument("--description")
    mem_update.add_argument("--status")
    mem_update.add_argument("--priority")
    mem_update.add_argument("--result")
    mem_update.add_argument("--source")
    mem_update.add_argument("--evidence")
    mem_update.add_argument("--origin")
    mem_update.add_argument("--parent")
    mem_update.add_argument("--reason")
    mem_update.add_argument("--actor", default="user")
    mem_update.add_argument("--data", help="JSON object or @path to a JSON file")
    mem_update.add_argument("--json", action="store_true")

    mem_approve = memory_sub.add_parser("approve", help="explicitly approve a memory record")
    _add_project_argument(mem_approve)
    mem_approve.add_argument("id")
    mem_approve.add_argument("--reason")
    mem_approve.add_argument("--actor", default="user")
    mem_approve.add_argument("--json", action="store_true")

    mem_link = memory_sub.add_parser("link", help="link memory to memory or code")
    _add_project_argument(mem_link)
    mem_link.add_argument("source")
    mem_link.add_argument("target")
    mem_link.add_argument("kind")
    mem_link.add_argument("--origin", default="USER_SUPPLIED")
    mem_link.add_argument("--verification", default="unverified")
    mem_link.add_argument("--confidence", type=float)
    mem_link.add_argument("--metadata")
    mem_link.add_argument("--json", action="store_true")

    mem_unlink = memory_sub.add_parser("unlink", help="remove a memory relationship")
    _add_project_argument(mem_unlink)
    mem_unlink.add_argument("source")
    mem_unlink.add_argument("target")
    mem_unlink.add_argument("kind")
    mem_unlink.add_argument("--json", action="store_true")

    mem_history = memory_sub.add_parser("history", help="show the audit trail for a record")
    _add_project_argument(mem_history)
    mem_history.add_argument("id")
    mem_history.add_argument("--json", action="store_true")

    mem_tree = memory_sub.add_parser("hierarchy", help="show requirement/task hierarchy")
    _add_project_argument(mem_tree)
    mem_tree.add_argument("id")
    mem_tree.add_argument("--depth", type=int, default=5)
    mem_tree.add_argument("--json", action="store_true")

    mem_archive = memory_sub.add_parser("archive", help="archive (or hard-delete) a record")
    _add_project_argument(mem_archive)
    mem_archive.add_argument("id")
    mem_archive.add_argument("--hard", action="store_true")
    mem_archive.add_argument("--reason")
    mem_archive.add_argument("--json", action="store_true")

    mem_supersede = memory_sub.add_parser("supersede", help="supersede a decision, keeping history")
    _add_project_argument(mem_supersede)
    mem_supersede.add_argument("old")
    mem_supersede.add_argument("new")
    mem_supersede.add_argument("--reason")
    mem_supersede.add_argument("--json", action="store_true")

    mem_stats = memory_sub.add_parser("stats", help="memory counts and unresolved links")
    _add_project_argument(mem_stats)
    mem_stats.add_argument("--json", action="store_true")

    mem_links = memory_sub.add_parser(
        "links", help="list relations, or links for one item/code node"
    )
    _add_project_argument(mem_links)
    mem_links.add_argument("--item")
    mem_links.add_argument("--code")
    mem_links.add_argument("--json", action="store_true")

    mem_suggest = memory_sub.add_parser(
        "suggest", help="find memory candidates (TODO/FIXME markers); --add stores drafts"
    )
    _add_project_argument(mem_suggest)
    mem_suggest.add_argument("--limit", type=int, default=40)
    mem_suggest.add_argument(
        "--add", action="store_true", help="store candidates as INFERRED, unapproved tasks"
    )
    mem_suggest.add_argument("--json", action="store_true")

    query_parser = subparsers.add_parser(
        "query", help="query files, symbols, imports, and graph edges"
    )
    query_sub = query_parser.add_subparsers(dest="query_command", required=True)

    files_parser = query_sub.add_parser("files", help="list indexed files")
    _add_project_argument(files_parser)
    files_parser.add_argument("pattern", nargs="?", default=None, help="substring match on path")
    files_parser.add_argument("--json", action="store_true", help="machine-readable output")

    classes_parser = query_sub.add_parser("classes", help="list classes")
    _add_project_argument(classes_parser)
    classes_parser.add_argument("pattern", nargs="?", default=None, help="substring match")
    classes_parser.add_argument("--file", default=None, dest="file_path", help="exact file path")
    classes_parser.add_argument("--json", action="store_true", help="machine-readable output")

    functions_parser = query_sub.add_parser("functions", help="list functions and methods")
    _add_project_argument(functions_parser)
    functions_parser.add_argument("pattern", nargs="?", default=None, help="substring match")
    functions_parser.add_argument("--file", default=None, dest="file_path", help="exact file path")
    functions_parser.add_argument("--json", action="store_true", help="machine-readable output")

    imports_parser = query_sub.add_parser("imports", help="list import statements")
    _add_project_argument(imports_parser)
    imports_parser.add_argument("module", nargs="?", default=None, help="substring match on module")
    imports_parser.add_argument("--file", default=None, dest="file_path", help="exact file path")
    imports_parser.add_argument("--json", action="store_true", help="machine-readable output")

    rel_parser = query_sub.add_parser("relationships", help="list graph relationships")
    _add_project_argument(rel_parser)
    rel_parser.add_argument("kind", nargs="?", default=None, help="edge kind")
    rel_parser.add_argument("--node", default=None, dest="node_id", help="public node ID")
    rel_parser.add_argument("--limit", type=int, default=None, help="maximum rows")
    rel_parser.add_argument("--json", action="store_true", help="machine-readable output")

    node_parser = query_sub.add_parser("node", help="show one node and its edges")
    _add_project_argument(node_parser)
    node_parser.add_argument("node_id", help="public node ID")
    node_parser.add_argument("--json", action="store_true", help="machine-readable output")

    neighbors_parser = query_sub.add_parser("neighbors", help="traverse around one node")
    _add_project_argument(neighbors_parser)
    neighbors_parser.add_argument("node_id", help="public node ID")
    neighbors_parser.add_argument("--depth", type=int, default=1, help="traversal depth (0-10)")
    neighbors_parser.add_argument(
        "--kind",
        action="append",
        default=None,
        dest="edge_kinds",
        help="restrict to an edge kind; repeat for more",
    )
    neighbors_parser.add_argument("--json", action="store_true", help="machine-readable output")

    callers_parser = query_sub.add_parser("callers", help="functions calling a symbol")
    _add_project_argument(callers_parser)
    callers_parser.add_argument("name")
    callers_parser.add_argument("--limit", type=int, default=100)
    callers_parser.add_argument("--json", action="store_true")

    callees_parser = query_sub.add_parser("callees", help="functions called by a symbol")
    _add_project_argument(callees_parser)
    callees_parser.add_argument("name")
    callees_parser.add_argument("--limit", type=int, default=100)
    callees_parser.add_argument("--json", action="store_true")

    subclasses_parser = query_sub.add_parser("subclasses", help="classes inheriting from a class")
    _add_project_argument(subclasses_parser)
    subclasses_parser.add_argument("name")
    subclasses_parser.add_argument("--limit", type=int, default=100)
    subclasses_parser.add_argument("--json", action="store_true")

    superclasses_parser = query_sub.add_parser("superclasses", help="parent classes of a class")
    _add_project_argument(superclasses_parser)
    superclasses_parser.add_argument("name")
    superclasses_parser.add_argument("--limit", type=int, default=100)
    superclasses_parser.add_argument("--json", action="store_true")

    tests_parser = query_sub.add_parser("tests", help="list discovered test files")
    _add_project_argument(tests_parser)
    tests_parser.add_argument("--limit", type=int, default=200)
    tests_parser.add_argument("--json", action="store_true")

    search_parser = query_sub.add_parser("search", help="full-text project search")
    _add_project_argument(search_parser)
    search_parser.add_argument("text", help="search text")
    search_parser.add_argument("--limit", type=int, default=50)
    search_parser.add_argument("--offset", type=int, default=0)
    search_parser.add_argument("--json", action="store_true")

    symbols_parser = query_sub.add_parser("symbols", help="find symbols by name")
    _add_project_argument(symbols_parser)
    symbols_parser.add_argument("name", nargs="?", default=None)
    symbols_parser.add_argument("--kind")
    symbols_parser.add_argument("--language")
    symbols_parser.add_argument("--limit", type=int, default=50)
    symbols_parser.add_argument("--offset", type=int, default=0)
    symbols_parser.add_argument("--json", action="store_true")

    lang_parser = query_sub.add_parser(
        "files-by-language", help="list files by language or extension"
    )
    _add_project_argument(lang_parser)
    lang_parser.add_argument("--language")
    lang_parser.add_argument("--extension")
    lang_parser.add_argument("--limit", type=int, default=100)
    lang_parser.add_argument("--offset", type=int, default=0)
    lang_parser.add_argument("--json", action="store_true")

    importers_parser = query_sub.add_parser("importers", help="files importing a project file")
    _add_project_argument(importers_parser)
    importers_parser.add_argument("path")
    importers_parser.add_argument("--limit", type=int, default=100)
    importers_parser.add_argument("--json", action="store_true")

    unresolved_parser = query_sub.add_parser("unresolved-imports", help="list unresolved imports")
    _add_project_argument(unresolved_parser)
    unresolved_parser.add_argument("--limit", type=int, default=100)
    unresolved_parser.add_argument("--offset", type=int, default=0)
    unresolved_parser.add_argument("--json", action="store_true")

    relations_parser = query_sub.add_parser(
        "relations-of", help="calls/inherits/implements/references"
    )
    _add_project_argument(relations_parser)
    relations_parser.add_argument(
        "kind",
        choices=[
            "calls",
            "inherits",
            "implements",
            "references_type",
            "references_symbol",
            "exports",
        ],
    )
    relations_parser.add_argument("--name")
    relations_parser.add_argument("--limit", type=int, default=100)
    relations_parser.add_argument("--offset", type=int, default=0)
    relations_parser.add_argument("--json", action="store_true")

    connected_parser = query_sub.add_parser("connected", help="all edges connected to a node")
    _add_project_argument(connected_parser)
    connected_parser.add_argument("node_id")
    connected_parser.add_argument("--limit", type=int, default=100)
    connected_parser.add_argument("--json", action="store_true")

    req_parser = query_sub.add_parser("requirements", help="list requirements by status")
    _add_project_argument(req_parser)
    req_parser.add_argument("--status")
    req_parser.add_argument("--json", action="store_true")

    dec_parser = query_sub.add_parser("decisions", help="list decisions (or superseded only)")
    _add_project_argument(dec_parser)
    dec_parser.add_argument("--superseded", action="store_true")
    dec_parser.add_argument("--json", action="store_true")

    con_parser = query_sub.add_parser("constraints", help="list constraints (or active only)")
    _add_project_argument(con_parser)
    con_parser.add_argument("--active", action="store_true")
    con_parser.add_argument("--json", action="store_true")

    task_parser = query_sub.add_parser("tasks", help="list tasks by status")
    _add_project_argument(task_parser)
    task_parser.add_argument("--status")
    task_parser.add_argument("--json", action="store_true")

    ver_parser = query_sub.add_parser("verifications", help="list verification records")
    _add_project_argument(ver_parser)
    ver_parser.add_argument("--json", action="store_true")

    memcode_parser = query_sub.add_parser("linked-code", help="code linked from a memory record")
    _add_project_argument(memcode_parser)
    memcode_parser.add_argument("id")
    memcode_parser.add_argument("--json", action="store_true")

    codemem_parser = query_sub.add_parser(
        "linked-memory", help="memory records linked to a code node"
    )
    _add_project_argument(codemem_parser)
    codemem_parser.add_argument("node_id")
    codemem_parser.add_argument("--json", action="store_true")

    tree_parser = query_sub.add_parser("memory-hierarchy", help="requirement hierarchy")
    _add_project_argument(tree_parser)
    tree_parser.add_argument("id")
    tree_parser.add_argument("--depth", type=int, default=5)
    tree_parser.add_argument("--json", action="store_true")

    path_parser = query_sub.add_parser("path", help="shortest dependency path between two nodes")
    _add_project_argument(path_parser)
    path_parser.add_argument("source", help="exact node id or plain name")
    path_parser.add_argument("target", help="exact node id or plain name")
    path_parser.add_argument("--depth", type=int, default=8, help="maximum hops (1-20)")
    path_parser.add_argument("--direction", choices=("forward", "reverse"), default="forward")
    path_parser.add_argument("--kind", action="append", dest="kinds", help="edge kind filter")
    path_parser.add_argument("--json", action="store_true")

    trace_parser = query_sub.add_parser("trace", help="bounded outgoing tree from an entry point")
    _add_project_argument(trace_parser)
    trace_parser.add_argument("entry", help="exact node id or plain name")
    trace_parser.add_argument("--depth", type=int, default=3, help="tree depth (1-6)")
    trace_parser.add_argument("--limit", type=int, default=200, help="maximum rows")
    trace_parser.add_argument("--kind", action="append", dest="kinds", help="edge kind filter")
    trace_parser.add_argument("--json", action="store_true")

    plan_parser = query_sub.add_parser(
        "plan", help="what to check before editing a symbol (callers, tests, facts, order)"
    )
    _add_project_argument(plan_parser)
    plan_parser.add_argument("symbol", help="exact node id or plain name")
    plan_parser.add_argument("--depth", type=int, default=2)
    plan_parser.add_argument("--json", action="store_true")

    mcp_parser = subparsers.add_parser(
        "mcp", help="run the MCP server for AI assistants (stdio; refreshes stale maps by default)"
    )
    _add_project_argument(mcp_parser)
    mcp_parser.add_argument(
        "--no-refresh",
        action="store_true",
        help="do not rescan changed files before answering (the map may be stale)",
    )
    mcp_parser.add_argument(
        "--all-tools",
        action="store_true",
        help="list every registered MCP tool (default: the eight entry tools)",
    )
    mcp_parser.add_argument(
        "--print-config",
        nargs="?",
        const="all",
        default=None,
        choices=(
            "opencode",
            "claude",
            "claude-desktop",
            "cursor",
            "gemini",
            "copilot",
            "all",
        ),
        help="print ready-to-paste MCP configuration instead of serving",
    )
    mcp_parser.add_argument("--json", action="store_true")

    doctor_parser = subparsers.add_parser(
        "doctor", help="check one project's health (database, storage, freshness, links)"
    )
    _add_project_argument(doctor_parser)
    doctor_parser.add_argument("--json", action="store_true")

    controls_parser = subparsers.add_parser(
        "controls", help="control center: list every manual ZENLO action"
    )
    _add_project_argument(controls_parser)
    controls_parser.add_argument("--json", action="store_true")
    controls_parser.add_argument(
        "--verbose", action="store_true", help="include why each control exists"
    )

    architecture_parser = subparsers.add_parser(
        "architecture", help="architecture overview and Markdown project report"
    )
    _add_project_argument(architecture_parser)
    architecture_parser.add_argument("--json", action="store_true")
    architecture_parser.add_argument(
        "--write",
        action="store_true",
        help="store PROJECT_REPORT.md in .zenlo/exports/ (never in the repo root)",
    )

    onboard_parser = subparsers.add_parser(
        "onboard", help="first-day gist: architecture, where to start, tests"
    )
    _add_project_argument(onboard_parser)
    onboard_parser.add_argument("--max-tokens", type=int, default=1500)
    onboard_parser.add_argument("--json", action="store_true")

    handoff_parser = subparsers.add_parser(
        "handoff", help="what the next session needs: map state, open work, drafts, next steps"
    )
    _add_project_argument(handoff_parser)
    handoff_parser.add_argument("--max-tokens", type=int, default=1500)
    handoff_parser.add_argument("--json", action="store_true")

    guide_parser = subparsers.add_parser(
        "guide", help="proposals for working with the map (never executes anything)"
    )
    guide_sub = guide_parser.add_subparsers(dest="guide_command", required=True)
    branch_parser = guide_sub.add_parser(
        "branch", help="propose branch/commit groupings from the change set"
    )
    _add_project_argument(branch_parser)
    branch_parser.add_argument("paths", nargs="*", help="explicit project-relative paths")
    branch_parser.add_argument("--json", action="store_true")

    check_parser = subparsers.add_parser(
        "check", help="architecture checks: cycles, bidirectional pairs, layers"
    )
    _add_project_argument(check_parser)
    check_parser.add_argument(
        "--layers",
        default=None,
        help="comma-separated layer order, lowest first (e.g. foundation,core,app,interfaces)",
    )
    check_parser.add_argument("--json", action="store_true")

    integrate_parser = subparsers.add_parser(
        "integrate",
        help="install/remove the managed ZENLO skill in a project (for AI assistants)",
    )
    integrate_sub = integrate_parser.add_subparsers(dest="integrate_command", required=True)
    for name, text in (
        ("install", "write or refresh .opencode/skills/zenlo/SKILL.md"),
        ("remove", "remove the managed skill (never touches foreign files)"),
        ("status", "report whether the managed skill is present and current"),
    ):
        integrate_sub.add_parser(name, help=text, description=text)
        integrate_sub.choices[name].add_argument("--project", default=".", metavar="PATH")
        integrate_sub.choices[name].add_argument("--json", action="store_true")
        integrate_sub.choices[name].add_argument(
            "--engine",
            default=None,
            metavar="COMMAND",
            help="command used to run ZENLO (default: this installation)",
        )
        if name == "install":
            integrate_sub.choices[name].add_argument(
                "--only",
                action="append",
                default=None,
                metavar="NAME",
                help="install only this target (repeatable): opencode, cursor, "
                "opencode-commands, claude-commands, claude, agents, gemini, copilot",
            )

    return parser


def _command_init(args: argparse.Namespace) -> int:
    context = initialize_project(args.path, name=args.name, limit_bytes=args.limit_bytes)
    try:
        summary = context.storage.summary()
        project = context.database.get_project()
        payload = {
            "project": project,
            "root": str(context.root),
            "zenlo_dir": str(context.zenlo_dir),
            "database": str(context.zenlo_dir / "zenlo.db"),
            "storage": summary,
        }
        if args.json:
            _print_json(payload)
        else:
            print(f"Initialized ZENLO project '{context.config.name}'")
            print(f"  root:     {context.root}")
            print(f"  data:     {context.zenlo_dir}")
            print(f"  database: {context.zenlo_dir / 'zenlo.db'}")
            print(
                f"  storage:  {_format_bytes(int(summary['used_bytes']))} / "
                f"{_format_bytes(int(summary['limit_bytes']))}"
            )
            print("  next:     zenlo scan")
    finally:
        context.close()
    return 0


def _command_scan(args: argparse.Namespace) -> int:
    with open_project(args.path) as context:
        summary = scan_project(context, full=getattr(args, "full", False))
        if args.json:
            _print_json(_as_dict(summary))
        else:
            print(
                f"Scan complete: {summary.files} files, {summary.entities} entities, "
                f"{summary.imports} imports, {summary.nodes} nodes, {summary.edges} edges "
                f"({summary.duration_ms} ms)"
            )
            print(
                f"Storage: {_format_bytes(summary.storage_used_bytes)} / "
                f"{_format_bytes(summary.storage_limit_bytes)}"
            )
            if getattr(summary, "incremental", False):
                changes = getattr(summary, "changes", {})
                print(
                    "Mode: incremental (new {new}, modified {modified}, deleted {deleted}, "
                    "renamed {renamed}, unchanged {unchanged})".format(**changes)
                )
            else:
                print("Mode: full scan")
            for warning in summary.warnings:
                print(f"warning: {warning}", file=sys.stderr)
    return 0


def _command_architecture(args: argparse.Namespace) -> int:
    with open_project(args.project) as context:
        overview = architecture_overview(context)
        if args.json:
            _print_json(overview)
            return 0
        markdown = architecture_markdown(overview)
        print(markdown)
        if args.write:
            path = context.storage.write_bytes(
                "exports/PROJECT_REPORT.md",
                markdown.encode("utf-8"),
                purpose="architecture report",
            )
            print(f"written: {path}")
    return 0


def _command_check(args: argparse.Namespace) -> int:
    layers = tuple(part.strip() for part in (args.layers or "").split(",") if part.strip())
    with open_project(args.project, read_only=True) as context:
        result = architecture_checks(context, layers=layers or None)
    if args.json:
        _print_json(result)
        return 0
    summary = result["summary"]
    layers_note = (
        f"{summary['layer_violations']} layer violation(s)"
        if summary["layer_violations"] is not None
        else "layers not checked (pass --layers)"
    )
    print(
        f"Architecture: {summary['cycles']} cycle(s), "
        f"{summary['bidirectional']} bidirectional pair(s), {layers_note}"
    )
    for cycle in result["cycles"][:10]:
        print(f"  cycle: {', '.join(cycle['files'])}")
    for pair in result["bidirectional"][:10]:
        print(f"  both ways: {pair['a']} <-> {pair['b']}")
    for violation in result["layers"].get("violations", [])[:10]:
        print(
            f"  layer: {violation['from_layer']} -> {violation['to_layer']} "
            f"({violation['edges']} edge(s), e.g. {violation['example']})"
        )
    print(result["note"])
    return 0


def _command_controls(args: argparse.Namespace) -> int:
    from zenlo.app.integration import (
        controls_payload,
        controls_text,
        default_engine_command,
    )

    root = Path(args.project).resolve()
    try:
        # Works inside a project (real root) and anywhere else (given path).
        with open_project(root, read_only=True) as context:
            project = str(context.root)
    except ZenloError:
        project = str(root)
    engine = default_engine_command()
    if args.json:
        _print_json(controls_payload(project, engine))
    else:
        print(controls_text(project, engine, verbose=args.verbose).rstrip())
    return 0


def _command_watch(args: argparse.Namespace) -> int:
    with open_project(args.path) as context:
        print(f"Watching {context.root} (Ctrl+C to stop)...", flush=True)

        def _announce(summary) -> None:
            print(
                f"rescanned: {summary.files} files, {summary.nodes} nodes, "
                f"{summary.edges} edges ({summary.duration_ms} ms)",
                flush=True,
            )
            for warning in summary.warnings:
                print(f"warning: {warning}", file=sys.stderr, flush=True)

        try:
            watch_project(context, interval_seconds=args.interval, on_scan=_announce)
        except KeyboardInterrupt:
            print("\nWatch stopped.")
    return 0


def _json_option(value: str | None) -> dict:
    """Read a JSON object from an inline string or a ``@path`` file."""
    if not value:
        return {}
    if value.startswith("@"):
        value = Path(value[1:]).read_text(encoding="utf-8")
    data = json.loads(value)
    if not isinstance(data, dict):
        raise ValueError("--data/--evidence/--metadata must be a JSON object")
    return data


def _print_memory_records(records) -> None:
    for record in records:
        status = record["status"]
        approval = record["approval"]
        extra = f"  [{status}, {approval}]" if record["kind"] != "verification" else f"  [{status}]"
        print(f"{record['public_id']}\t{record['kind']}\t{record['title']}{extra}")
    print(f"{len(records)} record(s)")


def _command_memory(args: argparse.Namespace) -> int:
    command = args.memory_command
    with open_project(args.project) as context:
        if command == "list":
            items = memory_list(
                context,
                kind=args.kind,
                status=args.status,
                approval=args.approval,
                include_archived=args.include_archived,
                limit=args.limit,
            )
            if args.json:
                _print_json([_as_dict(item) for item in items])
            else:
                _print_memory_records(items)
            return 0

        if command == "show":
            result = memory_show(context, args.id)
            if args.json:
                _print_json(result)
            else:
                item = result["item"]
                print(
                    f"{item['public_id']}  {item['kind']}  {item['status']}  "
                    f"{item['approval']}  {item['origin']}"
                )
                print(f"  title:       {item['title']}")
                print(f"  description: {item['description'] or '-'}")
                print(f"  parent:      {item['parent_public_id'] or '-'}")
                print(f"  source:      {item['source'] or '-'}")
                print(f"  evidence:    {json.dumps(item['evidence'], sort_keys=True)}")
                print(
                    f"  links:       {len(result['relations'])}  code: {len(result['linked_code'])}"
                )
                print(f"  history:     {len(result['history'])} event(s)")
            return 0

        if command in ("add", "update"):
            data = dict(_json_option(getattr(args, "data", None)))
            flag_keys = {
                "title",
                "description",
                "status",
                "priority",
                "parent",
                "origin",
                "source",
                "reason",
                "actor",
                "result",
            }
            overrides = {
                key: value
                for key, value in vars(args).items()
                if key in flag_keys and value is not None
            }
            # Explicit flags win over --data values.
            if command == "add":
                data["title"] = args.title
                data["description"] = args.description
                overrides.pop("title", None)
            for key, value in overrides.items():
                data[key] = value
            for key in ("evidence", "metadata"):
                raw = getattr(args, key, None)
                if raw is not None:
                    data[key] = _json_option(raw)
            if command == "add":
                kind = data.pop("kind", args.kind)
                title = data.pop("title")
                description = data.pop("description", "")
                if "kind" in data:
                    del data["kind"]
                result = memory_add(context, kind, title, description, **data)
            else:
                data.pop("kind", None)
                result = memory_update(context, args.id, **data)
            if args.json:
                _print_json(_as_dict(result))
            else:
                print(
                    f"{result['public_id']} {result['kind']} '{result['title']}' "
                    f"[{result['status']}, {result['approval']}]"
                )
            return 0

        if command == "approve":
            result = memory_approve(context, args.id, actor=args.actor, reason=args.reason)
            if args.json:
                _print_json(_as_dict(result))
            else:
                print(f"approved {result['public_id']} ({result['status']}, {result['origin']})")
            return 0

        if command == "reject":
            result = memory_reject(context, args.id, reason=args.reason)
            if args.json:
                _print_json(_as_dict(result))
            else:
                print(f"rejected {result['public_id']} (approval: {result['approval']})")
            return 0

        if command == "review":
            result = memory_review(context, kind=args.kind, limit=args.limit)
            if args.json:
                _print_json(result)
            else:
                for draft in result["drafts"]:
                    print(
                        f"{draft['public_id']}\t{draft['kind']}\t{draft['title']}  "
                        f"[{draft['status']}, {draft['approval']}]  source={draft['source'] or '-'}"
                    )
                print(f"{result['count']} draft(s). {result['hint']}")
            return 0

        if command == "idea":
            result = memory_idea_links(context, args.id, link=args.link, limit=args.limit)
            if args.json:
                _print_json(result)
            else:
                idea = result["idea"]
                print(f"{idea['public_id']}  {idea['title']}")
                print(f"  linked: {', '.join(result['linked']) or '-'}")
                for candidate in result["candidates"]:
                    print(
                        f"  candidate: {candidate['id']}  score {candidate['score']}  "
                        f"{candidate['file']}:{candidate['lines']}"
                    )
                if result["linked_now"]:
                    print(f"  linked now (INFERRED): {result['linked_now']['id']}")
                print(result["note"])
            return 0

        if command == "ingest":
            sources = ("adr", "why") if args.source == "all" else (args.source,)
            result = memory_ingest(context, sources=sources, add=args.add, limit=args.limit)
            if args.json:
                _print_json(result)
            else:
                for candidate in result["candidates"]:
                    print(
                        f"{candidate['source']}\t{candidate['file']}:{candidate['line']}\t"
                        f"{candidate['title']}"
                    )
                print(
                    f"{result['count']} candidate(s), {len(result['created'])} created, "
                    f"{result['skipped_existing']} already stored. {result['note']}"
                )
            return 0

        if command == "link":
            metadata = _json_option(args.metadata)
            result = memory_link(
                context,
                args.source,
                args.target,
                args.kind,
                origin=args.origin,
                verification=args.verification,
                confidence=args.confidence,
                metadata=metadata,
            )
            _print_json(result) if args.json else print(
                f"link {'created' if result else 'already present'}: "
                f"{args.source} -[{args.kind}]-> {args.target}"
            )
            return 0

        if command == "unlink":
            result = memory_unlink(context, args.source, args.target, args.kind)
            _print_json(result) if args.json else print(
                f"link {'removed' if result else 'not found'}"
            )
            return 0

        if command == "history":
            entries = memory_history(context, args.id)
            if args.json:
                _print_json([_as_dict(entry) for entry in entries])
            else:
                for entry in entries:
                    print(
                        f"{entry['at']}  {entry['action']:14s} {entry['field'] or '-'} "
                        f"{entry['old_value'] or '-'} -> {entry['new_value'] or '-'} "
                        f"by {entry['actor']}"
                        + (f"  ({entry['reason']})" if entry["reason"] else "")
                    )
                print(f"{len(entries)} event(s)")
            return 0

        if command == "hierarchy":
            result = memory_hierarchy(context, args.id, depth=args.depth)
            _print_json(result) if args.json else print(json.dumps(result, indent=2))
            return 0

        if command == "archive":
            result = memory_archive(context, args.id, hard=args.hard, reason=args.reason)
            _print_json(result) if args.json else print(
                f"{'deleted' if args.hard else 'archived'} {args.id}"
            )
            return 0

        if command == "supersede":
            result = memory_supersede(context, args.old, args.new, reason=args.reason)
            if args.json:
                _print_json(_as_dict(result))
            else:
                print(f"{args.old} superseded by {args.new}; status {result['status']}")
            return 0

        if command == "stats":
            result = {"counts": memory_stats(context), "unresolved": memory_unresolved(context)}
            _print_json(result) if args.json else print(json.dumps(result, indent=2))
            return 0

        if command == "links":
            if args.item:
                result = memory_show(context, args.item)["relations"]
            elif args.code:
                result = memory_links_for_code(context, args.code)
            else:
                result = memory_unresolved(context)["unresolved_endpoints"]
            _print_json([_as_dict(row) for row in result]) if args.json else print(
                json.dumps(result, indent=2, default=str)
            )
            return 0

        if command == "suggest":
            result = memory_suggest(context, limit=args.limit, add=args.add)
            if args.json:
                _print_json(result)
            else:
                for candidate in result["candidates"]:
                    print(
                        f"{candidate['marker']}\t{candidate['file']}:{candidate['line']}\t{candidate['text']}"
                    )
                print(f"{result['count']} candidate(s). {result['note']}")
            return 0

    return 2


def _command_status(args: argparse.Namespace) -> int:
    with open_project(args.path) as context:
        status = project_status(context)
        if args.json:
            _print_json(status)
            return 0
        project = status["project"] or {}
        storage = status["storage"]
        stats = status["stats"]
        schema = status["schema"]
        print(f"Project: {project.get('name', context.config.name)}")
        print(f"Root:    {context.root}")
        print(f"Data:    {context.zenlo_dir}")
        print(
            f"Storage: {_format_bytes(int(storage['used_bytes']))} / "
            f"{_format_bytes(int(storage['limit_bytes']))} "
            f"({int(storage['used_bytes']) / int(storage['limit_bytes']) * 100:.2f}%)"
        )
        print(
            f"Files:   database {_format_bytes(int(status['database_file_bytes']))}, "
            f"WAL {_format_bytes(int(status['wal_bytes']))}, "
            f"exports/other {_format_bytes(int(storage['used_bytes']) - int(status['database_file_bytes']) - int(status['wal_bytes']) - int(status['shm_bytes']))}"
        )
        print(f"Schema:  v{schema['version']} (required v{schema['required_version']})")
        print(
            f"Graph:   {stats['files']} files, {stats['entities']} entities, "
            f"{stats['imports']} imports, {stats['nodes']} nodes, {stats['edges']} edges"
        )
        print(f"Nodes:   {stats['node_kinds']}")
        print(f"Edges:   {stats['edge_kinds']}")
        last_run = status["last_run"]
        if last_run:
            print(
                f"Last:    run {last_run['id']} {last_run['status']} at "
                f"{last_run['finished_at'] or last_run['started_at']} "
                f"({last_run['files_seen']} files, {last_run['entities_found']} entities)"
            )
        else:
            print("Last:    no scan yet")
        integrity = status["integrity"]
        print(f"Integrity: {', '.join(integrity) if integrity else 'ok'}")
    return 0


def _command_export(args: argparse.Namespace) -> int:
    with open_project(args.path) as context:
        result = export_visualization(context, args.output, focus=args.focus, depth=args.depth)
        if args.json:
            _print_json(
                {
                    "path": str(result.path),
                    "relative_path": result.relative_path,
                    "size_bytes": result.size_bytes,
                    "nodes": result.nodes,
                    "edges": result.edges,
                    "project": result.project_name,
                }
            )
        else:
            print(f"Exported {result.nodes} nodes and {result.edges} edges")
            print(f"  file:  {result.path}")
            print(f"  size:  {_format_bytes(result.size_bytes)}")
            print("  open:  double-click the file; no server or network is required")
    return 0


def _command_query(args: argparse.Namespace) -> int:
    with open_project(args.project) as context:
        if args.query_command == "files":
            records = query_files(context, pattern=args.pattern)
            if args.json:
                _print_json([_as_dict(record) for record in records])
            else:
                for record in records:
                    print(
                        f"{record.path}\t{record.parse_status}\t"
                        f"{record.entity_count} entities\t{_format_bytes(record.size_bytes)}"
                    )
                print(f"{len(records)} file(s)")
            return 0

        if args.query_command == "classes":
            records = query_classes(context, pattern=args.pattern, file_path=args.file_path)
            if args.json:
                _print_json([_as_dict(record) for record in records])
            else:
                for record in records:
                    print(f"{record.qualified_name}\t{record.file_path}:{record.start_line}")
                print(f"{len(records)} class(es)")
            return 0

        if args.query_command == "functions":
            records = query_functions(context, pattern=args.pattern, file_path=args.file_path)
            if args.json:
                _print_json([_as_dict(record) for record in records])
            else:
                for record in records:
                    print(
                        f"{record.qualified_name}\t{record.kind}\t"
                        f"{record.file_path}:{record.start_line}"
                    )
                print(f"{len(records)} function(s)/method(s)")
            return 0

        if args.query_command == "imports":
            records = query_imports(context, file_path=args.file_path, module=args.module)
            if args.json:
                _print_json([_as_dict(record) for record in records])
            else:
                for record in records:
                    if record.is_from:
                        statement = f"from {'.' * record.level}{record.module} import {record.imported_name or '*'}"
                    else:
                        statement = f"import {record.module}"
                    target = record.target_public_id or "-"
                    print(
                        f"{record.file_path}:{record.start_line}\t{statement}\t"
                        f"{target}\t[{record.resolution}]"
                    )
                print(f"{len(records)} import(s)")
            return 0

        if args.query_command == "relationships":
            records = context.reader.relationships(
                kind=args.kind, node_public_id=args.node_id, limit=args.limit
            )
            if args.json:
                _print_json([_as_dict(record) for record in records])
            else:
                for record in records:
                    print(
                        f"{record.source_public_id}\t-[{record.kind}]->\t"
                        f"{record.target_public_id}\tline {record.start_line}"
                    )
                print(f"{len(records)} relationship(s)")
            return 0

        if args.query_command == "node":
            details = query_node(context, args.node_id)
            if args.json:
                _print_json(_as_dict(details))
            else:
                node = details.node
                print(f"{node.public_id}")
                print(f"  kind:       {node.kind}")
                print(f"  label:      {node.label}")
                print(f"  file:       {node.file_path or '-'}")
                print(f"  module:     {node.module_name or '-'}")
                if node.start_line is not None:
                    print(
                        f"  lines:      {node.start_line}-{node.end_line}"
                        if node.end_line is not None
                        else f"  line:       {node.start_line}"
                    )
                print(f"  provenance: {node.origin} / {node.verification} / {node.confidence}")
                if node.metadata:
                    print(
                        f"  metadata:   {json.dumps(node.metadata, ensure_ascii=False, sort_keys=True)}"
                    )
                print(f"  outgoing:   {len(details.outgoing)}")
                for edge in details.outgoing:
                    print(f"    -[{edge.kind}]-> {edge.target_public_id} (line {edge.start_line})")
                print(f"  incoming:   {len(details.incoming)}")
                for edge in details.incoming:
                    print(f"    <-[{edge.kind}]- {edge.source_public_id} (line {edge.start_line})")
            return 0

        if args.query_command == "neighbors":
            neighborhood = query_neighbors(
                context,
                args.node_id,
                depth=args.depth,
                edge_kinds=tuple(args.edge_kinds) if args.edge_kinds else None,
            )
            if args.json:
                _print_json(_as_dict(neighborhood))
            else:
                print(f"Start: {neighborhood.start.public_id}")
                for node in neighborhood.nodes:
                    print(f"  node: {node.public_id} [{node.kind}] {node.label}")
                for edge in neighborhood.edges:
                    print(
                        f"  edge: {edge.source_public_id} -[{edge.kind}]-> "
                        f"{edge.target_public_id} (line {edge.start_line}, {edge.direction})"
                    )
                print(
                    f"{len(neighborhood.nodes)} neighbor node(s), "
                    f"{len(neighborhood.edges)} edge(s) within depth {args.depth}"
                )
            return 0

        if args.query_command == "callers":
            rows = query_callers(context, args.name, limit=args.limit)
            if args.json:
                _print_json([dict(r) for r in rows])
            else:
                for r in rows:
                    print(f"{r['source']} -[{r['kind']}]-> {r['target']}")
                print(f"{len(rows)} relation(s)")
            return 0

        if args.query_command == "callees":
            rows = query_callees(context, args.name, limit=args.limit)
            if args.json:
                _print_json([dict(r) for r in rows])
            else:
                for r in rows:
                    print(f"{r['source']} -[{r['kind']}]-> {r['target']}")
                print(f"{len(rows)} relation(s)")
            return 0

        if args.query_command == "subclasses":
            rows = query_subclasses(context, args.name, limit=args.limit)
            if args.json:
                _print_json([dict(r) for r in rows])
            else:
                for r in rows:
                    print(f"{r['source']} -[{r['kind']}]-> {r['target']}")
                print(f"{len(rows)} relation(s)")
            return 0

        if args.query_command == "superclasses":
            rows = query_superclasses(context, args.name, limit=args.limit)
            if args.json:
                _print_json([dict(r) for r in rows])
            else:
                for r in rows:
                    print(f"{r['source']} -[{r['kind']}]-> {r['target']}")
                print(f"{len(rows)} relation(s)")
            return 0

        if args.query_command == "tests":
            rows = query_tests(context)
            if args.json:
                _print_json([dict(r) for r in rows])
            else:
                for r in rows:
                    print(f"{r['path']}\t{r['language']}")
                print(f"{len(rows)} test file(s)")
            return 0

        if args.query_command == "search":
            rows = query_search(context, args.text, limit=args.limit, offset=args.offset)
            if args.json:
                _print_json([dict(r) for r in rows])
            else:
                for r in rows:
                    print(f"{r['public_id']}\t{r['title']}")
                print(f"{len(rows)} result(s)")
            return 0

        if args.query_command == "symbols":
            rows = query_symbols(
                context,
                args.name,
                kind=args.kind,
                language=args.language,
                limit=args.limit,
                offset=args.offset,
            )
            if args.json:
                _print_json([dict(r) for r in rows])
            else:
                for r in rows:
                    print(f"{r['kind']}\t{r['name']}\t{r['path'] or '-'}:{r['start_line']}")
                print(f"{len(rows)} symbol(s)")
            return 0

        if args.query_command == "files-by-language":
            rows = query_files_by_language(
                context,
                language=args.language,
                extension=args.extension,
                limit=args.limit,
                offset=args.offset,
            )
            if args.json:
                _print_json([dict(r) for r in rows])
            else:
                for r in rows:
                    print(f"{r['path']}\t{r['language']}")
                print(f"{len(rows)} file(s)")
            return 0

        if args.query_command == "importers":
            rows = query_importers(context, args.path, limit=args.limit)
            if args.json:
                _print_json([dict(r) for r in rows])
            else:
                for r in rows:
                    print(f"{r['path']}\t{r['module']}")
                print(f"{len(rows)} importer(s)")
            return 0

        if args.query_command == "unresolved-imports":
            rows = query_unresolved_imports(context, limit=args.limit, offset=args.offset)
            if args.json:
                _print_json([dict(r) for r in rows])
            else:
                for r in rows:
                    print(f"{r['path']}:{r['start_line']}\t{r['module']}")
                print(f"{len(rows)} unresolved import(s)")
            return 0

        if args.query_command == "relations-of":
            rows = query_relations(
                context, args.kind, name=args.name, limit=args.limit, offset=args.offset
            )
            if args.json:
                _print_json([dict(r) for r in rows])
            else:
                for r in rows:
                    print(f"{r['source']} -[{r['kind']}]-> {r['target']}")
                print(f"{len(rows)} relation(s)")
            return 0

        if args.query_command == "connected":
            rows = query_connected(context, args.node_id, limit=args.limit)
            if args.json:
                _print_json([dict(r) for r in rows])
            else:
                for r in rows:
                    print(f"{r['source']} -[{r['kind']}]-> {r['target']}")
                print(f"{len(rows)} connection(s)")
            return 0

        if args.query_command == "requirements":
            rows = memory_requirements(context, status=args.status)
            if args.json:
                _print_json([_as_dict(row) for row in rows])
            else:
                _print_memory_records(rows)
            return 0

        if args.query_command == "decisions":
            rows = memory_decisions(context, superseded=args.superseded)
            if args.json:
                _print_json([_as_dict(row) for row in rows])
            else:
                _print_memory_records(rows)
            return 0

        if args.query_command == "constraints":
            rows = memory_constraints(context, active=args.active)
            if args.json:
                _print_json([_as_dict(row) for row in rows])
            else:
                _print_memory_records(rows)
            return 0

        if args.query_command == "tasks":
            rows = memory_tasks(context, status=args.status)
            if args.json:
                _print_json([_as_dict(row) for row in rows])
            else:
                _print_memory_records(rows)
            return 0

        if args.query_command == "verifications":
            rows = memory_verifications(context)
            if args.json:
                _print_json([_as_dict(row) for row in rows])
            else:
                _print_memory_records(rows)
            return 0

        if args.query_command == "linked-code":
            rows = memory_linked_code(context, args.id)
            _print_json([_as_dict(row) for row in rows]) if args.json else print(
                json.dumps(rows, indent=2)
            )
            return 0

        if args.query_command == "linked-memory":
            rows = memory_linked_memory(context, args.node_id)
            _print_json([_as_dict(row) for row in rows]) if args.json else print(
                json.dumps(rows, indent=2)
            )
            return 0

        if args.query_command == "memory-hierarchy":
            tree = memory_hierarchy(context, args.id, depth=args.depth)
            _print_json(tree) if args.json else print(json.dumps(tree, indent=2))
            return 0

        if args.query_command == "path":
            result = query_path(
                context,
                args.source,
                args.target,
                max_depth=args.depth,
                edge_kinds=tuple(args.kinds) if args.kinds else None,
                direction=args.direction,
            )
            if args.json:
                _print_json(result)
            else:
                state = "found" if result["found"] else "no path"
                print(f"{result['from']} -> {result['to']}: {state} ({result['hops']} hop(s))")
                for step in result["steps"]:
                    print(
                        f"  {step['from']} -[{step['kind']}]-> {step['to']}  "
                        f"line {step['line']}  ({step['confidence']})"
                    )
            return 0

        if args.query_command == "plan":
            result = plan_edit(context, args.symbol, depth=args.depth)
            if args.json:
                _print_json(result)
            else:
                node, facts = result["node"], result["facts"]
                print(f"{node['id']}  {node['signature']}")
                print(
                    f"  facts: {facts['direct_callers']} direct caller(s), "
                    f"{facts['transitive_dependents']} transitive dependent(s), "
                    f"{facts['dependent_files']} dependent file(s), "
                    f"{facts['detected_test_files']} detected test file(s)"
                )
                if result["callers"]:
                    print(f"  callers: {len(result['callers'])}")
                    for caller in result["callers"][:10]:
                        print(
                            f"    {caller['id']}  {caller['file']}:{caller['line']}  "
                            f"hop {caller['hop']}  link {caller.get('link')}"
                        )
                else:
                    print("  callers: no dependents found in the map")
                print(f"  tests: {', '.join(result['tests']['files']) or '-'}")
                spots = result["blind_spots"]
                print(
                    "  blind spots: "
                    f"map {'may be stale' if spots['map_stale'] else 'current'}; "
                    f"{len(spots['incomplete_files'])} incomplete file(s); "
                    f"{spots['unresolved_imports']} unresolved import(s); "
                    f"not analyzed: {', '.join(spots['never_analyzed'])}"
                )
                for step in result["order"]:
                    print(f"  step: {step}")
            return 0

        if args.query_command == "trace":
            result = trace_entry(
                context,
                args.entry,
                depth=args.depth,
                limit=args.limit,
                edge_kinds=tuple(args.kinds) if args.kinds else None,
            )
            if args.json:
                _print_json(result)
            else:
                print(f"trace from {result['entry']} ({len(result['rows'])} row(s))")
                for row in result["rows"]:
                    indent = "  " * int(row["depth"])
                    print(
                        f"{indent}{row['label'] or row['id']}  "
                        f"[{row['kind']}]  {row['file'] or '-'}:{row['line']}"
                    )
                if result["cycle_edges"]:
                    print(f"  ({len(result['cycle_edges'])} already-seen edge(s) not expanded)")
            return 0

    return 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            return _command_init(args)
        if args.command == "scan":
            return _command_scan(args)
        if args.command == "watch":
            return _command_watch(args)
        if args.command == "controls":
            return _command_controls(args)
        if args.command == "architecture":
            return _command_architecture(args)
        if args.command == "check":
            return _command_check(args)
        if args.command == "onboard":
            with open_project(args.project) as context:
                result = onboard(context, max_tokens=args.max_tokens)
            if args.json:
                _print_json(result)
            else:
                print(f"Onboarding - {result['project']}")
                print(
                    f"  map: {result['map']['files']} files, {result['map']['nodes']} nodes"
                    f"{' (stale)' if result['map']['stale'] else ''}"
                )
                for subsystem in result["architecture"]["subsystems"]:
                    print(f"  subsystem: {subsystem['name']} ({subsystem['files']} files)")
                for entry in result["start_here"]:
                    print(f"  start here: {entry['file']}")
                for item in result["key_files"]:
                    print(f"  key file: {item['id']}")
                tests = result["tests"]
                print(f"  tests: {tests['command'] or 'no test runner detected'}")
                print(f"  read in order: {', '.join(result['reading_order'])}")
                if result.get("truncated"):
                    print(f"  (truncated {result.get('truncated_rows', 0)} row(s) to fit)")
            return 0
        if args.command == "handoff":
            with open_project(args.project) as context:
                result = session_handoff(context, max_tokens=args.max_tokens)
            if args.json:
                _print_json(result)
            else:
                print(f"Handoff - {result['project']}")
                print(
                    f"  map: {'stale' if result['map']['stale'] else 'current'} "
                    f"({result['map']['changes']})"
                )
                for step in result["next"]:
                    print(f"  next: {step}")
                if result.get("truncated"):
                    print(f"  (truncated {result.get('truncated_rows', 0)} row(s) to fit)")
            return 0
        if args.command == "guide":
            with open_project(args.project) as context:
                result = branch_guidance(context, paths=args.paths or None)
            if args.json:
                _print_json(result)
            else:
                for group in result["groups"]:
                    print(f"{group['title']}")
                    print(f"  branch:  {group['proposed_branch']}")
                    print(f"  also:    {', '.join(group['alternatives'])}")
                    print(f"  files:   {len(group['files'])}")
                    print(f"  tests:   {', '.join(group['tests']) or '-'}")
                    print(f"  memory:  {', '.join(group['memory']) or '-'}")
                    print(f"  commit:  {group['suggested_commits'][0]}")
                print(result["note"])
            return 0
        if args.command == "hook":
            from zenlo.app.hooks import hooks_status, install_hooks, remove_hooks

            with open_project(args.project, read_only=args.hook_command == "status") as context:
                if args.hook_command == "install":
                    result = install_hooks(context.root)
                elif args.hook_command == "remove":
                    result = remove_hooks(context.root)
                else:
                    result = hooks_status(context.root)
            if args.json:
                _print_json(result)
            else:
                print(json.dumps(result, indent=2, sort_keys=True))
            return 0
        if args.command == "memory":
            return _command_memory(args)
        if args.command == "status":
            return _command_status(args)
        if args.command == "export":
            return _command_export(args)
        if args.command == "query":
            return _command_query(args)
        if args.command == "mcp":
            if args.print_config:
                from zenlo.app.integration import MCP_CLIENTS, mcp_config_entry

                clients = MCP_CLIENTS if args.print_config == "all" else (args.print_config,)
                entries = {
                    client: mcp_config_entry(client, Path(args.project).resolve())
                    for client in clients
                }
                if args.json:
                    _print_json(entries)
                else:
                    for client, entry in entries.items():
                        print(f"# {client}")
                        print(json.dumps(entry, indent=2))
                        print()
                return 0
            from zenlo.interfaces.mcp import serve_stdio

            return serve_stdio(
                args.project, refresh_on_call=not args.no_refresh, all_tools=args.all_tools
            )
        if args.command == "doctor":
            from zenlo.app.services import project_doctor

            with open_project(args.project, read_only=True) as context:
                report = project_doctor(context)
            if args.json:
                _print_json(report)
            else:
                print(f"ZENLO doctor: {report['project']} ({report['root']})")
                for check in report["checks"]:
                    mark = {"ok": "ok   ", "warning": "warn ", "error": "ERROR"}[check["status"]]
                    print(f"  [{mark}] {check['name']:<16} {check['detail']}")
                summary = report["summary"]
                print(
                    f"  {summary['ok']} ok, {summary['warning']} warning(s), "
                    f"{summary['error']} error(s)"
                )
            return 0 if report["ok"] else 1
        if args.command == "integrate":
            from zenlo.app.integration import (
                install_skill,
                remove_skill,
                skill_status,
            )

            if args.integrate_command == "install":
                result = install_skill(
                    args.project,
                    engine=args.engine,
                    only=set(args.only) if args.only else None,
                )
            elif args.integrate_command == "remove":
                result = remove_skill(args.project)
            else:
                result = skill_status(args.project, engine=args.engine)
            if args.json:
                _print_json(result)
            else:
                print(json.dumps(result, indent=2))
            return 0
    except StorageBudgetExceeded as exc:
        print(f"zenlo: error: {exc}", file=sys.stderr)
        print(
            "hint: this folder holds more data than the 100 MiB project cap allows. "
            "Exclude build/cache folders (e.g. target, .venv*, node_modules, .opencode) "
            "in .zenlo/zenlo.toml under [scanner] exclude_dirs, or scan a smaller folder.",
            file=sys.stderr,
        )
        return 1
    except ZenloError as exc:
        print(f"zenlo: error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("zenlo: interrupted", file=sys.stderr)
        return 130
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
