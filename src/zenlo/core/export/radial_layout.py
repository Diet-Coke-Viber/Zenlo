"""Radial "neural map" layout.

One node sits at the very centre (the *core*). Every other top-level node (a
*parent*) branches out from it in its own direction, and every parent fans its
own *children* out around itself, recursively. The result is a neuron-like map
that grows in all directions instead of staying in one confined blob.

Placement is a bottom-up circle packing, so **no two nodes can overlap by
construction**:

1. Every subtree is packed on its own (children placed around their parent on
   the nearest free spot of an outward-facing fan) and gets an *enclosing
   circle*.
2. A parent's children are those enclosing circles, so sibling subtrees can
   never collide, however large the project is.
3. The finished subtrees are then rotated so that each one fans away from the
   node it hangs from, and translated into world coordinates.

Only real data is positioned: no nodes are added or dropped. The links from the
core to the other top-level nodes are *visual* connectors (``Layout.links``),
never persisted as scanned relationships. Deterministic: same input, same
output (hash based jitter only, no randomness).
"""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from collections.abc import Iterable

from zenlo.core.export.hierarchy import MEMORY_KINDS, compute_hierarchy
from zenlo.core.export.layout import Layout, LayoutBounds, _cluster_key
from zenlo.core.graph.models import EdgeRecord, NodeRecord

# Display tiers (also used by the viewer for colour).
TIER_CORE = 0
TIER_PARENT = 1
TIER_SUBPARENT = 2
TIER_CHILD = 3

_GAP = 12.0  # free space kept between neighbouring subtrees / nodes
_PAD = 5.0  # halo around every node circle (outline + glow)
_LINK = 22.0  # minimum visible edge length between a node and its child
_FAN_HALF_ANGLE = math.radians(150.0)  # children fan around the node, minus an entry gap


def _jitter(key: str) -> float:
    """Stable value in [-1, 1) derived from ``key``."""
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=4).digest()
    return int.from_bytes(digest, "big") / 2**31 - 1.0


def _wrap(angle: float) -> float:
    return (angle + math.pi) % (2.0 * math.pi) - math.pi


class _Grid:
    """Spatial hash of inflated circles; a point query returns collision candidates."""

    def __init__(self, cell: float, inflate: float) -> None:
        self.cell = max(8.0, cell)
        self.inflate = inflate
        self.cells: dict[tuple[int, int], list[tuple[float, float, float]]] = defaultdict(list)

    def add(self, x: float, y: float, r: float) -> None:
        reach = r + self.inflate
        c = self.cell
        item = (x, y, r)
        for ix in range(int((x - reach) // c), int((x + reach) // c) + 1):
            for iy in range(int((y - reach) // c), int((y + reach) // c) + 1):
                self.cells[(ix, iy)].append(item)

    def free(self, x: float, y: float, r: float) -> bool:
        for px, py, pr in self.cells.get((int(x // self.cell), int(y // self.cell)), ()):
            limit = pr + r + _GAP
            dx, dy = px - x, py - y
            if dx * dx + dy * dy < limit * limit:
                return False
        return True


def _pack_fan(
    key: str,
    own_radius: float,
    child_radii: list[tuple[str, float]],
    half_angle: float,
) -> tuple[dict[str, tuple[float, float]], float]:
    """Pack ``child_radii`` (enclosing circles, biggest first) around an origin node.

    Works in a canonical frame: the node sits at the origin and its fan is
    centred on the +x axis. Returns relative child positions and the radius of
    the circle enclosing the node and every child.
    """
    own = own_radius + _PAD
    biggest = child_radii[0][1]
    grid = _Grid(cell=biggest * 1.5, inflate=biggest)
    grid.add(0.0, 0.0, own)
    full_circle = half_angle >= math.pi - 1e-6
    placed: dict[str, tuple[float, float]] = {}
    enclosing = own
    last_rho = 0.0
    for child_id, radius in child_radii:
        d_rho = max(3.0, radius * 0.3)
        arc = max(4.0, radius * 0.45)
        rho = max(own + radius + _LINK, last_rho - 2.0 * d_rho)
        start = _jitter(f"{key}/{child_id}") * (math.pi if full_circle else half_angle * 0.5)
        found: tuple[float, float, float] | None = None
        while found is None:
            count = max(
                1, int((2.0 * half_angle if not full_circle else 2.0 * math.pi) * rho / arc)
            )
            step = (2.0 * math.pi if full_circle else 2.0 * half_angle) / count
            for k in range(count):
                offset = ((k + 1) // 2) * (1 if k % 2 else -1)
                theta = start + offset * step
                theta = _wrap(theta)
                if not full_circle and abs(theta) > half_angle:
                    continue
                x, y = rho * math.cos(theta), rho * math.sin(theta)
                if grid.free(x, y, radius):
                    found = (x, y, rho)
                    break
            else:
                rho += d_rho
        x, y, last_rho = found
        placed[child_id] = (x, y)
        grid.add(x, y, radius)
        enclosing = max(enclosing, math.hypot(x, y) + radius)
    return placed, enclosing


def compute_radial_layout(
    nodes: Iterable[NodeRecord],
    edges: Iterable[EdgeRecord],
    *,
    communities: dict[str, str] | None = None,
) -> Layout:
    node_list = sorted(nodes, key=lambda node: node.public_id)
    edge_list = sorted(
        edges, key=lambda edge: (edge.kind, edge.source_public_id, edge.target_public_id)
    )
    by_id = {node.public_id: node for node in node_list}
    ids = sorted(by_id)
    if not ids:
        return Layout(
            {}, {}, {}, LayoutBounds(-600.0, -600.0, 600.0, 600.0), {}, (), frozenset(), 0.0
        )

    hierarchy = compute_hierarchy(node_list, edge_list)
    degree = dict(hierarchy.degree)
    core = hierarchy.root if hierarchy.root in by_id else ids[0]

    # ---- layout tree ---------------------------------------------------------
    children: dict[str, list[str]] = {pid: list(hierarchy.children.get(pid, ())) for pid in ids}
    roots = [pid for pid in ids if pid not in hierarchy.parent]

    # A childless top-level node (e.g. a module) is drawn inside the fan of the
    # node it is defined by, instead of floating on its own near the centre.
    attached: dict[str, str] = {}
    for edge in edge_list:
        if edge.kind != "defines_module":
            continue
        for leaf, owner in (
            (edge.target_public_id, edge.source_public_id),
            (edge.source_public_id, edge.target_public_id),
        ):
            if (
                leaf in by_id
                and owner in by_id
                and leaf != core
                and leaf != owner
                and leaf in roots
                and not children[leaf]
                and leaf not in attached
                and by_id[owner].kind != by_id[leaf].kind
            ):
                attached[leaf] = owner
    for leaf, owner in sorted(attached.items()):
        children[owner].append(leaf)

    top_level = [pid for pid in roots if pid != core and pid not in attached]
    children[core] = children[core] + top_level
    links = tuple((core, pid) for pid in top_level)

    # ---- tiers & radii -------------------------------------------------------
    tier: dict[str, int] = {}
    radii: dict[str, float] = {}
    for pid in ids:
        kids = len(children[pid])
        is_memory = by_id[pid].kind in MEMORY_KINDS
        if pid == core:
            tier[pid] = TIER_CORE
            radii[pid] = 30.0
        elif pid in top_level and kids:
            tier[pid] = TIER_PARENT
            radii[pid] = min(24.0, 13.0 + 2.0 * math.log2(1 + kids))
        elif kids:
            tier[pid] = TIER_SUBPARENT
            radii[pid] = min(15.0, 8.5 + 1.2 * math.log2(1 + kids))
        else:
            tier[pid] = TIER_CHILD
            radii[pid] = min(8.0, 5.5 + 0.6 * math.log2(1 + degree.get(pid, 0)))
        if is_memory and tier[pid] == TIER_CHILD:
            radii[pid] = max(radii[pid], 7.0)

    # ---- bottom-up packing ---------------------------------------------------
    depth: dict[str, int] = {core: 0}
    order = [core]
    for pid in order:  # breadth-first over the layout tree
        for child in children[pid]:
            if child not in depth:
                depth[child] = depth[pid] + 1
                order.append(child)
    for pid in ids:  # defensive: anything unreachable hangs off the core
        if pid not in depth:
            depth[pid] = 1
            children[core].append(pid)
            order.append(pid)

    enclosing: dict[str, float] = {}
    relative: dict[str, dict[str, tuple[float, float]]] = {}
    for pid in reversed(order):
        kids = [c for c in children[pid] if depth.get(c, 0) == depth[pid] + 1]
        if not kids:
            enclosing[pid] = radii[pid] + _PAD
            relative[pid] = {}
            continue
        sized = sorted(((c, enclosing[c]) for c in kids), key=lambda item: (-item[1], item[0]))
        half = math.pi if pid == core else _FAN_HALF_ANGLE
        relative[pid], enclosing[pid] = _pack_fan(pid, radii[pid], sized, half)

    # ---- top-down placement --------------------------------------------------
    positions: dict[str, tuple[float, float]] = {core: (0.0, 0.0)}
    axis: dict[str, float] = {core: 0.0}
    for pid in order:
        px, py = positions[pid]
        cos_a, sin_a = math.cos(axis[pid]), math.sin(axis[pid])
        for child, (rx, ry) in relative.get(pid, {}).items():
            cx = px + rx * cos_a - ry * sin_a
            cy = py + rx * sin_a + ry * cos_a
            positions[child] = (cx, cy)
            axis[child] = math.atan2(cy - py, cx - px)

    xs = [x for x, _ in positions.values()]
    ys = [y for _, y in positions.values()]
    pad = 120.0
    extent = max(max(abs(v) for v in xs), max(abs(v) for v in ys)) + pad
    # Keep the core exactly at the middle of the canvas bounds.
    bounds = LayoutBounds(-extent, -extent, extent, extent)

    # Region metadata only (computed after placement): density communities
    # name the clusters, with the folder key as fallback. Positions/radii are
    # untouched, so the locked layout (D-048) is preserved.
    community_of = communities or {}
    cluster_of: dict[str, str] = {}
    for pid in ids:
        file_path = by_id[pid].file_path
        hint = community_of.get(file_path) if file_path else None
        cluster_of[pid] = hint or _cluster_key(by_id[pid])
    cluster_meta = []
    for key in sorted(set(cluster_of.values())):
        members = [pid for pid in ids if cluster_of[pid] == key]
        cluster_meta.append(
            {
                "id": key,
                "label": key if key != "__root__" else "(root)",
                "x": round(sum(positions[p][0] for p in members) / len(members), 2),
                "y": round(sum(positions[p][1] for p in members) / len(members), 2),
                "count": len(members),
                "peripheral": False,
            }
        )

    return Layout(
        positions=positions,
        radii=radii,
        degrees=degree,
        bounds=bounds,
        cluster_of=cluster_of,
        clusters=tuple(cluster_meta),
        peripheral=frozenset(),
        core_radius=radii[core],
        links=links,
        tiers=tier,
        core_id=core,
    )
