"""Deterministic architecture analysis over the stored graph (pure functions).

Everything here is derived from stored nodes/edges: subsystems, dependency
direction, entry points, god nodes, cycles, bidirectional pairs and optional
layer violations. Nothing is guessed; unknown stays unknown.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from pathlib import PurePosixPath
from typing import Any

from zenlo.core.graph.models import EdgeRecord, NodeRecord

MEMORY_NODE_KINDS = frozenset({"requirement", "decision", "constraint", "task", "verification"})

# Edges that carry a real dependency between code (same set as impact).
DEPENDENCY_EDGE_KINDS = frozenset(
    {
        "calls",
        "imports",
        "imports_symbol",
        "re_exports",
        "inherits",
        "implements",
        "references_type",
        "references_symbol",
        "uses_component",
        "references_config",
    }
)

_TEST_PARTS = frozenset({"tests", "test", "__tests__", "spec"})


def is_test_path(path: str | None) -> bool:
    if not path:
        return False
    parts = path.replace("\\", "/").lower().split("/")
    name = parts[-1]
    return (
        any(part in _TEST_PARTS for part in parts[:-1])
        or name.startswith("test_")
        or name.endswith(("_test.py", ".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx"))
    )


def is_code_node(node: NodeRecord) -> bool:
    return node.file_path is not None and node.kind not in MEMORY_NODE_KINDS


def file_dependencies(
    nodes: Sequence[NodeRecord], edges: Sequence[EdgeRecord]
) -> tuple[dict[str, Any], ...]:
    """Collapse node-level dependency edges into sorted file -> file rows."""
    by_id = {node.public_id: node for node in nodes}
    pairs: dict[tuple[str, str], dict[str, Any]] = {}
    for edge in edges:
        if edge.kind not in DEPENDENCY_EDGE_KINDS:
            continue
        source = by_id.get(edge.source_public_id)
        target = by_id.get(edge.target_public_id)
        if source is None or target is None or not is_code_node(source) or not is_code_node(target):
            continue
        source_file, target_file = source.file_path, target.file_path
        if not source_file or not target_file or source_file == target_file:
            continue
        entry = pairs.setdefault(
            (source_file, target_file),
            {
                "source": source_file,
                "target": target_file,
                "edges": 0,
                "kinds": set(),
                "example": f"{source.public_id} -> {target.public_id}",
            },
        )
        entry["edges"] += 1
        entry["kinds"].add(edge.kind)
    return tuple(
        {
            **entry,
            "kinds": tuple(sorted(entry["kinds"])),
        }
        for _key, entry in sorted(pairs.items())
    )


def common_directory(paths: Iterable[str]) -> str:
    """Longest directory prefix shared by every path ('' when none)."""
    dirs = [PurePosixPath(path.replace("\\", "/")).parts[:-1] for path in paths]
    dirs = [parts for parts in dirs if parts]
    if not dirs:
        return ""
    shared: list[str] = []
    for column in zip(*dirs, strict=False):
        if len(set(column)) == 1:
            shared.append(column[0])
        else:
            break
    return "/".join(shared)


def subsystem_of(path: str, prefix: str = "") -> str:
    """Next meaningful path segment after the shared prefix ('' -> '(root)')."""
    parts = PurePosixPath(path.replace("\\", "/")).parts
    if prefix:
        prefix_parts = tuple(prefix.split("/"))
        if parts[: len(prefix_parts)] == prefix_parts:
            parts = parts[len(prefix_parts) :]
    if len(parts) <= 1:
        return "(root)"
    return parts[0]


def _file_graph(
    dependencies: Sequence[dict[str, Any]],
) -> tuple[list[str], dict[str, set[str]], dict[str, set[str]]]:
    nodes: set[str] = set()
    adjacency: dict[str, set[str]] = defaultdict(set)
    reverse: dict[str, set[str]] = defaultdict(set)
    for row in dependencies:
        source, target = str(row["source"]), str(row["target"])
        nodes.update((source, target))
        adjacency[source].add(target)
        reverse[target].add(source)
    return sorted(nodes), adjacency, reverse


def strongly_connected(dependencies: Sequence[dict[str, Any]]) -> tuple[tuple[str, ...], ...]:
    """File groups that form cycles (iterative Kosaraju; deterministic)."""
    nodes, adjacency, reverse = _file_graph(dependencies)
    visited: set[str] = set()
    order: list[str] = []
    for start in nodes:
        if start in visited:
            continue
        stack: list[tuple[str, Any]] = [(start, iter(sorted(adjacency[start])))]
        visited.add(start)
        while stack:
            node, children = stack[-1]
            advanced = False
            for child in children:
                if child not in visited:
                    visited.add(child)
                    stack.append((child, iter(sorted(adjacency[child]))))
                    advanced = True
                    break
            if not advanced:
                stack.pop()
                order.append(node)
    components: list[tuple[str, ...]] = []
    assigned: set[str] = set()
    for start in reversed(order):
        if start in assigned:
            continue
        group: list[str] = []
        walk_stack = [start]
        assigned.add(start)
        while walk_stack:
            node = walk_stack.pop()
            group.append(node)
            for parent in sorted(reverse[node], reverse=True):
                if parent not in assigned:
                    assigned.add(parent)
                    walk_stack.append(parent)
        if len(group) > 1:
            components.append(tuple(sorted(group)))
    return tuple(sorted(components, key=lambda group: (-len(group), group)))


def bidirectional_pairs(dependencies: Sequence[dict[str, Any]]) -> tuple[tuple[str, str], ...]:
    pairs = {(str(row["source"]), str(row["target"])) for row in dependencies}
    found = {(a, b) for a, b in pairs if a < b and (b, a) in pairs}
    return tuple(sorted(found))


def entry_points(
    dependencies: Sequence[dict[str, Any]], *, limit: int = 10
) -> tuple[dict[str, Any], ...]:
    """Files nothing imports (in-degree 0) that do import something, ranked."""
    out_degree: dict[str, int] = defaultdict(int)
    in_degree: dict[str, int] = defaultdict(int)
    for row in dependencies:
        out_degree[str(row["source"])] += int(row["edges"])
        in_degree[str(row["target"])] += int(row["edges"])

    def rank(path: str) -> tuple[int, int, str]:
        name = PurePosixPath(path).name.lower()
        preferred = name in (
            "__main__.py",
            "main.py",
            "index.ts",
            "index.tsx",
            "index.js",
            "lib.rs",
            "main.rs",
            "main.go",
            "app.py",
        )
        return (0 if preferred else 1, -out_degree[path], path)

    candidates = [
        path
        for path in out_degree
        if in_degree[path] == 0 and not is_test_path(path) and out_degree[path] > 0
    ]
    return tuple(
        {"file": path, "outgoing": out_degree[path]}
        for path in sorted(candidates, key=rank)[: max(1, limit)]
    )


def god_nodes(
    nodes: Sequence[NodeRecord],
    edges: Sequence[EdgeRecord],
    *,
    limit: int = 15,
    floor: int = 10,
) -> tuple[dict[str, Any], ...]:
    """Most connected code nodes (degree >= max(floor, 99th percentile))."""
    by_id = {node.public_id: node for node in nodes}
    degree: dict[str, int] = defaultdict(int)
    for edge in edges:
        if edge.kind not in DEPENDENCY_EDGE_KINDS:
            continue
        source = by_id.get(edge.source_public_id)
        target = by_id.get(edge.target_public_id)
        if source is None or target is None or not is_code_node(source) or not is_code_node(target):
            continue
        degree[source.public_id] += 1
        degree[target.public_id] += 1
    values = sorted(degree.values())
    if not values:
        return ()
    percentile = values[min(len(values) - 1, int(len(values) * 0.99))]
    threshold = max(floor, percentile)
    rows = [
        {
            "id": public_id,
            "kind": by_id[public_id].kind,
            "label": by_id[public_id].label,
            "file": by_id[public_id].file_path,
            "degree": value,
        }
        for public_id, value in degree.items()
        if value >= threshold
    ]
    rows.sort(key=lambda row: (-int(row["degree"]), str(row["id"])))
    return tuple(rows[: max(1, limit)])


def layer_violations(
    dependencies: Sequence[dict[str, Any]],
    layers: Sequence[str],
    file_subsystems: dict[str, str],
) -> tuple[dict[str, Any], ...]:
    """Edges from a lower layer to a higher one (higher may import lower)."""
    order = {name: index for index, name in enumerate(layers)}
    violations: dict[tuple[str, str], dict[str, Any]] = {}
    for row in dependencies:
        source_layer = order.get(file_subsystems.get(str(row["source"]), ""))
        target_layer = order.get(file_subsystems.get(str(row["target"]), ""))
        if source_layer is None or target_layer is None or source_layer >= target_layer:
            continue
        key = (layers[source_layer], layers[target_layer])
        entry = violations.setdefault(
            key,
            {
                "from_layer": key[0],
                "to_layer": key[1],
                "edges": 0,
                "example": row["example"],
            },
        )
        entry["edges"] += int(row["edges"])
    return tuple(
        sorted(violations.values(), key=lambda item: (-int(item["edges"]), item["from_layer"]))
    )


def analyze(
    nodes: Sequence[NodeRecord],
    edges: Sequence[EdgeRecord],
    *,
    layers: Sequence[str] | None = None,
    hub_limit: int = 15,
) -> dict[str, Any]:
    """One deterministic architecture pass over a graph snapshot."""
    dependencies = file_dependencies(nodes, edges)
    files = sorted(
        {str(row["source"]) for row in dependencies} | {str(row["target"]) for row in dependencies}
    )
    prefix = common_directory(files)
    file_subsystems = {path: subsystem_of(path, prefix) for path in files}
    cycles = strongly_connected(dependencies)
    bidirectional = bidirectional_pairs(dependencies)
    hubs = god_nodes(nodes, edges, limit=hub_limit)
    layer_order = [str(name) for name in (layers or ())]
    layer_result: dict[str, Any] = {"checked": False, "reason": "no layer order supplied"}
    if layer_order:
        layer_result = {
            "checked": True,
            "order": layer_order,
            "violations": layer_violations(dependencies, layer_order, file_subsystems),
        }
    return {
        "files": len(files),
        "dependency_edges": sum(int(row["edges"]) for row in dependencies),
        "dependencies": dependencies,
        "subsystem_prefix": prefix,
        "file_subsystems": file_subsystems,
        "cycles": cycles,
        "bidirectional": bidirectional,
        "entry_points": entry_points(dependencies),
        "god_nodes": hubs,
        "layers": layer_result,
    }
