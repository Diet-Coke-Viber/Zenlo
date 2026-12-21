"""Deterministic dependency-density communities for the map's regions.

Plain label propagation on the undirected file-dependency graph: each file
starts with its own label, then adopts the label with the highest total edge
weight among its neighbours (ties broken lexicographically). Files are visited
in sorted order and the pass repeats until nothing changes, so the result is
reproducible. Communities are named after their dominant subsystem.

This only feeds region metadata (cluster labels); node positions and radii are
untouched, so the locked radial layout is preserved.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from zenlo.core.graph.architecture import (
    common_directory,
    file_dependencies,
    subsystem_of,
)
from zenlo.core.graph.models import EdgeRecord, NodeRecord

MAX_PASSES = 20


def file_communities(nodes: Sequence[NodeRecord], edges: Sequence[EdgeRecord]) -> dict[str, str]:
    """Map every dependent file to a named community ({} when no dependencies)."""
    dependencies = file_dependencies(nodes, edges)
    if not dependencies:
        return {}
    weighted: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    files: set[str] = set()
    for row in dependencies:
        source, target = str(row["source"]), str(row["target"])
        weight = int(row["edges"])
        files.update((source, target))
        weighted[source][target] += weight
        weighted[target][source] += weight
    labels = {path: path for path in files}
    for _ in range(MAX_PASSES):
        changed = False
        for path in sorted(files):
            neighbours = weighted[path]
            if not neighbours:
                continue
            totals: dict[str, int] = defaultdict(int)
            for other, weight in neighbours.items():
                totals[labels[other]] += weight
            best = min(totals, key=lambda label: (-totals[label], label))
            if best != labels[path]:
                labels[path] = best
                changed = True
        if not changed:
            break
    groups: dict[str, list[str]] = defaultdict(list)
    for path, label in labels.items():
        groups[label].append(path)
    prefix = common_directory(files)
    names: dict[str, str] = {}
    used: set[str] = set()
    for label in sorted(groups):
        members = sorted(groups[label])
        counts: dict[str, int] = defaultdict(int)
        for member in members:
            counts[subsystem_of(member, prefix)] += 1
        base = min(counts, key=lambda name: (-counts[name], name))
        name, suffix = base, 2
        while name in used:
            name = f"{base} {suffix}"
            suffix += 1
        used.add(name)
        names[label] = name
    return {path: names[label] for path, label in labels.items()}
