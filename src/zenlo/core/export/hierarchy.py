"""Structural hierarchy and role-aware node sizes shared by layout and export.

Only genuine structural edges define hierarchy: ``contains`` for code and
``requirement_parent`` for project memory. Cross-connections never change a
node's depth or size. Sizes are derived once and used both for rendering and
for collision spacing, so large parents cannot be drawn into their children.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from zenlo.core.graph.models import EdgeRecord, NodeRecord

STRUCTURAL_KINDS = frozenset({"contains", "requirement_parent"})
MEMORY_KINDS = frozenset({"requirement", "decision", "constraint", "task", "verification"})

_KIND_SIZE = {
    "file": 11.0,
    "module": 9.0,
    "class": 8.5,
    "interface": 7.5,
    "enum": 7.0,
    "type": 7.0,
    "function": 6.0,
    "method": 5.0,
    "heading": 5.0,
    "key": 4.5,
    "value": 4.5,
    "array": 4.2,
    "namespace": 7.0,
    "dependency": 5.5,
    "requirement": 15.0,
    "decision": 12.5,
    "constraint": 12.0,
    "task": 11.0,
    "verification": 10.0,
}


@dataclass(frozen=True, slots=True)
class Hierarchy:
    parent: dict[str, str]
    children: dict[str, tuple[str, ...]]
    depth: dict[str, int]
    subtree: dict[str, int]
    level: dict[str, int]
    role: dict[str, str]
    radius: dict[str, float]
    root: str | None
    degree: dict[str, int]

    def level_of(self, public_id: str) -> int:
        return self.level.get(public_id, 3)

    def radius_of(self, public_id: str) -> float:
        return self.radius.get(public_id, 5.0)


def compute_hierarchy(nodes: Iterable[NodeRecord], edges: Iterable[EdgeRecord]) -> Hierarchy:
    node_list = tuple(nodes)
    edge_list = tuple(edges)
    by_id = {node.public_id: node for node in node_list}
    parent: dict[str, str] = {}
    children: dict[str, list[str]] = {node.public_id: [] for node in node_list}
    degree: dict[str, int] = {node.public_id: 0 for node in node_list}
    for edge in edge_list:
        source, target = edge.source_public_id, edge.target_public_id
        if source not in by_id or target not in by_id or source == target:
            continue
        degree[source] += 1
        degree[target] += 1
        if edge.kind not in STRUCTURAL_KINDS or target in parent:
            continue
        # A node has one structural parent; never create a cycle.
        cursor: str | None = source
        seen: set[str] = set()
        while cursor is not None and cursor not in seen:
            if cursor == target:
                break
            seen.add(cursor)
            cursor = parent.get(cursor)
        else:
            parent[target] = source
            children.setdefault(source, []).append(target)
    for key in children:
        children[key] = sorted(set(children[key]))

    roots = sorted(node.public_id for node in node_list if node.public_id not in parent)
    depth: dict[str, int] = {}
    subtree: dict[str, int] = {}
    for pid in roots:
        stack = [(pid, 0)]
        seen: set[str] = set()
        while stack:
            current, node_depth = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            depth[current] = node_depth
            subtree[current] = 1
            stack.extend((child, node_depth + 1) for child in children.get(current, ()))
    # Defensive: a malformed cycle must not lose nodes from size/depth maps.
    for node in node_list:
        if node.public_id not in depth:
            depth[node.public_id] = 0
            subtree[node.public_id] = 1

    # Subtree totals, deepest-first. Parent maps are acyclic by construction.
    order = sorted(depth, key=lambda pid: (-depth[pid], pid))
    for pid in order:
        par = parent.get(pid)
        if par is not None and par in subtree:
            subtree[par] = subtree.get(par, 1) + subtree[pid]

    core = None
    if roots:

        def core_score(pid: str) -> tuple[int, int, int, int]:
            node = by_id[pid]
            from pathlib import PurePosixPath

            name = PurePosixPath((node.label or "").replace("\\", "/")).name.casefold()
            preferred = 1 if name in {"main.py", "index.js", "index.ts", "app.js", "app.ts"} else 0
            code_file = 1 if name.endswith((".py", ".js", ".ts", ".go", ".java", ".rs")) else 0
            return (preferred, code_file, subtree.get(pid, 1), degree.get(pid, 0))

        core = max(roots, key=core_score)

    level: dict[str, int] = {}
    role: dict[str, str] = {}
    radius: dict[str, float] = {}
    for node in node_list:
        pid = node.public_id
        d = depth.get(pid, 0)
        kids = len(children.get(pid, ()))
        size = subtree.get(pid, 1)
        if pid == core and d == 0:
            role[pid] = "core"
            level[pid] = 0
            factor = 2.35
        elif d == 0:
            role[pid] = "branch" if kids else "root"
            level[pid] = 0 if kids else 1
            factor = 1.55 if kids >= 4 else (1.40 if kids else 1.25)
        elif kids:
            role[pid] = "major_parent"
            level[pid] = min(2, 1 + d // 2)
            factor = 1.30 if size >= 8 else 1.18
        else:
            role[pid] = "child" if d == 1 else "descendant"
            level[pid] = min(4, d)
            factor = {1: 1.0, 2: 0.86, 3: 0.72}.get(d, 0.64)
        if node.kind in MEMORY_KINDS and d == 0:
            factor = max(factor, 1.2)
        base = _KIND_SIZE.get(node.kind, 5.0)
        value = base * factor + min(3.0, math.log2(1 + degree.get(pid, 0)) * 0.55)
        if kids and size >= 16:
            value += min(3.0, math.log2(size) * 0.45)
        radius[pid] = round(max(3.2, min(26.0, value)), 2)

    return Hierarchy(
        parent=parent,
        children={key: tuple(value) for key, value in children.items()},
        depth=depth,
        subtree=subtree,
        level=level,
        role=role,
        radius=radius,
        root=core,
        degree=degree,
    )
