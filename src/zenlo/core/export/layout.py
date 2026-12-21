"""Deterministic graph layouts for the offline viewer.

Two layouts, seeded (no randomness), same input -> same output, no nodes
added/dropped/merged, no edges invented, layout not stored in DB.

- ``compute_layout`` — **Classic Graph**: original straight-line circular
  layout (preserved, unchanged).
- ``compute_organic_layout`` — **Neural Network V3**: large continuous
  expansive organic neural network. **GLOBAL density-aware distribution.** NOT
  circular/radial/grid/symmetric; NO central concentration; NO isolated dense
  islands; NO large poorly-positioned empty gaps. Real nodes distributed across
  the ENTIRE canvas (horizontal + vertical + diagonal), adaptive spacing,
  collision + label-aware, cluster-aware but NOT cluster-confining, NOT
  cluster-separated-apart, NOT attracted to cluster centres. Relationships
  preserved. See `layout_distribution_metrics` (10x10 spatial diagnostic).
"""

from __future__ import annotations

import hashlib
import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from zenlo.core.export.hierarchy import compute_hierarchy
from zenlo.core.graph.models import EdgeRecord, NodeRecord


@dataclass(frozen=True, slots=True)
class PositionedNode:
    node: NodeRecord
    x: float
    y: float
    radius: float
    degree: int


@dataclass(frozen=True, slots=True)
class LayoutBounds:
    min_x: float
    min_y: float
    max_x: float
    max_y: float


@dataclass(frozen=True, slots=True)
class Layout:
    positions: dict[str, tuple[float, float]]
    radii: dict[str, float]
    degrees: dict[str, int]
    bounds: LayoutBounds
    cluster_of: dict[str, str] | None = None
    clusters: tuple[dict, ...] = ()
    peripheral: frozenset[str] = frozenset()
    core_radius: float = 0.0
    # Visual-only project links between disconnected components (layout
    # connectors, NOT scanned relationships; never persisted as edges).
    links: tuple[tuple[str, str], ...] = ()
    # Display tier per node (0 core, 1 parent, 2 sub-parent, 3 child) and the
    # core node id. Only the radial layout fills these in.
    tiers: dict[str, int] | None = None
    core_id: str | None = None


_BASE_RADIUS = {"file": 11.0, "class": 8.0, "function": 6.0, "method": 5.0, "module": 7.0}

_EDGE_LEN = 150.0
_NODE_GAP = 34.0
_LABEL_PAD = 26.0
_GLOBAL_GRID_LIMIT = 6000  # global O(N) spatial binning always; pairwise cap for tiny N


def _hash01(value: str, salt: str) -> float:
    digest = hashlib.sha256((value + "|" + salt).encode("utf-8")).hexdigest()
    return (int(digest[:8], 16) % 1_000_000) / 1_000_000.0


# ---------------------------------------------------------------------------
# Classic Graph (unchanged)
# ---------------------------------------------------------------------------


def compute_layout(nodes: Iterable[NodeRecord], edges: Iterable[EdgeRecord]) -> Layout:
    node_list = sorted(nodes, key=lambda node: node.public_id)
    edge_list = sorted(
        edges,
        key=lambda edge: (
            edge.kind,
            edge.source_public_id,
            edge.target_public_id,
            edge.start_line,
            edge.start_column,
        ),
    )
    by_id = {node.public_id: node for node in node_list}
    degree: dict[str, int] = defaultdict(int)
    children: dict[str, list[str]] = defaultdict(list)
    for edge in edge_list:
        degree[edge.source_public_id] += 1
        degree[edge.target_public_id] += 1
        if edge.kind == "contains":
            children[edge.source_public_id].append(edge.target_public_id)

    positions: dict[str, tuple[float, float]] = {}
    radii: dict[str, float] = {}
    for node in node_list:
        base = _BASE_RADIUS.get(node.kind, 6.0)
        radii[node.public_id] = base + min(7.0, math.log2(1 + degree[node.public_id]) * 1.6)

    file_nodes = [node for node in node_list if node.kind == "file"]
    module_nodes = [node for node in node_list if node.kind == "module"]

    def place_children(parent_id: str, base_angle: float, *, top_level: bool) -> None:
        child_ids = sorted(
            children.get(parent_id, []),
            key=lambda child_id: (
                by_id[child_id].kind if child_id in by_id else "",
                by_id[child_id].label if child_id in by_id else child_id,
            ),
        )
        if not child_ids:
            return
        parent_x, parent_y = positions[parent_id]
        count = len(child_ids)
        ring = (82.0 if top_level else 48.0) + 14.0 * math.sqrt(count)
        for index, child_id in enumerate(child_ids):
            angle = base_angle + (2.0 * math.pi * index / count if count > 1 else 0.0)
            positions[child_id] = (
                parent_x + math.cos(angle) * ring,
                parent_y + math.sin(angle) * ring,
            )
            place_children(child_id, angle, top_level=False)

    if file_nodes:
        file_radius = max(540.0, 175.0 * math.sqrt(len(file_nodes)))
        for index, node in enumerate(file_nodes):
            angle = -math.pi / 2.0 + 2.0 * math.pi * index / len(file_nodes)
            positions[node.public_id] = (
                math.cos(angle) * file_radius,
                math.sin(angle) * file_radius,
            )
            place_children(node.public_id, angle, top_level=True)

    if module_nodes:
        outer_radius = (
            max(540.0, 175.0 * math.sqrt(len(file_nodes))) if file_nodes else 380.0
        ) + 300.0
        outer_radius += 10.0 * math.sqrt(len(module_nodes))
        for index, node in enumerate(module_nodes):
            angle = -math.pi / 2.0 + 2.0 * math.pi * index / len(module_nodes)
            positions[node.public_id] = (
                math.cos(angle) * outer_radius,
                math.sin(angle) * outer_radius,
            )

    missing = [node for node in node_list if node.public_id not in positions]
    if missing:
        fallback_radius = 260.0 + 20.0 * math.sqrt(len(missing))
        for index, node in enumerate(missing):
            angle = -math.pi / 2.0 + 2.0 * math.pi * index / len(missing)
            positions[node.public_id] = (
                math.cos(angle) * fallback_radius,
                math.sin(angle) * fallback_radius,
            )

    if positions:
        padding = 60.0
        xs = [x for x, _ in positions.values()]
        ys = [y for _, y in positions.values()]
        bounds = LayoutBounds(
            min(xs) - padding, min(ys) - padding, max(xs) + padding, max(ys) + padding
        )
    else:
        bounds = LayoutBounds(0.0, 0.0, 1.0, 1.0)

    return Layout(positions=positions, radii=radii, degrees=dict(degree), bounds=bounds)


# ---------------------------------------------------------------------------
# Neural Network V3 — expansive organic, GLOBAL density-aware, NOT dense islands
# ---------------------------------------------------------------------------


def _cluster_key(node: NodeRecord) -> str:
    file_path = (node.file_path or "").replace("\\", "/")
    if node.kind == "module":
        return "__modules__"
    if not file_path:
        return "__root__"
    parts = [seg for seg in file_path.split("/") if seg]
    if len(parts) <= 1:
        return "__root__"
    return parts[0]


def _kind_rank(kind: str) -> int:
    return {"file": 0, "class": 1, "function": 2, "method": 3, "module": 4}.get(kind, 5)


def _bin_key(x: float, y: float, cell: float) -> tuple[int, int]:
    return (int(math.floor(x / cell)), int(math.floor(y / cell)))


def _compute_organic_layout_v3(nodes: Iterable[NodeRecord], edges: Iterable[EdgeRecord]) -> Layout:
    """V3 baseline (preserved): deterministic expansive organic GLOBAL density-aware layout.

    NO cluster confinement; NO cluster-separation-apart; NO cluster-centre
    attraction; NO center gravity; NOT circular/radial/grid/symmetric; NOT
    isolated dense islands; NOT huge poorly-positioned gaps. Cluster membership
    is a SOFT hint only. All real nodes distributed across the whole canvas.
    """
    node_list = sorted(nodes, key=lambda node: node.public_id)
    edge_list = sorted(
        edges,
        key=lambda edge: (
            edge.kind,
            edge.source_public_id,
            edge.target_public_id,
            edge.start_line,
            edge.start_column,
        ),
    )
    by_id = {node.public_id: node for node in node_list}
    n = len(node_list)
    degree: dict[str, int] = defaultdict(int)
    springs: list[tuple[str, str, float]] = []
    for edge in edge_list:
        a = edge.source_public_id
        b = edge.target_public_id
        degree[a] += 1
        degree[b] += 1
        if a == b or a not in by_id or b not in by_id:
            continue
        # adaptive edge length: containment short; cross-module longer; hubs longer
        kind_w = {
            "contains": 0.9,
            "defines_module": 1.05,
            "imports": 1.25,
            "imports_symbol": 1.2,
        }.get(edge.kind, 1.0)
        springs.append((a, b, kind_w))

    radii: dict[str, float] = {}
    for node in node_list:
        base = _BASE_RADIUS.get(node.kind, 6.0)
        radii[node.public_id] = base + min(7.0, math.log2(1 + degree[node.public_id]) * 1.6)

    cluster_of: dict[str, str] = {}
    members: dict[str, list[str]] = defaultdict(list)
    for node in node_list:
        key = _cluster_key(node)
        cluster_of[node.public_id] = key
        members[key].append(node.public_id)

    if n == 0:
        return Layout(
            {}, {}, {}, LayoutBounds(-600.0, -600.0, 600.0, 600.0), {}, (), frozenset(), 0.0
        )

    ids = sorted(by_id)

    # per-node minimum separation includes label room (readability + adaptive spacing)
    sep: dict[str, float] = {}
    for pid in ids:
        node = by_id[pid]
        label_len = len(node.label or pid)
        label_w = min(180.0, 8.0 + label_len * 6.5)
        sep[pid] = radii[pid] * 2.0 + _NODE_GAP + min(_LABEL_PAD, label_w * 0.18)

    # ---- target canvas: broad, rectangular, expandable; NOT a circle; fills space
    area_per_node = _EDGE_LEN * _EDGE_LEN * 0.62
    canvas_w = max(1200.0, math.sqrt(n * area_per_node * 1.55))
    canvas_h = max(900.0, canvas_w * 0.62)
    # ---- seed ALL nodes across the ENTIRE canvas organically (NOT per-cluster cells, NOT a ring, NOT center)
    pos: dict[str, list[float]] = {}
    ordered = sorted(ids, key=lambda pid: (_kind_rank(by_id[pid].kind), by_id[pid].label, pid))
    # deterministic organic low-discrepancy seeding across full rect (not uniform grid; not circle; not cluster-locked)
    golden = 0.6180339887498949
    for i, pid in enumerate(ordered):
        fx = _hash01(pid, "sx")
        fy = _hash01(pid, "sy")
        # organic spread across full canvas + irregular jitter + diagonal; NOT cluster cells
        x = (fx * canvas_w + (i * golden % 1.0) * canvas_w * 0.15) % canvas_w
        y = (fy * canvas_h + (i * golden * 1.3 % 1.0) * canvas_h * 0.15) % canvas_h
        x += (_hash01(pid, "jx") - 0.5) * _EDGE_LEN
        y += (_hash01(pid, "jy") - 0.5) * _EDGE_LEN
        # SOFT cluster hint only: tiny nudge toward cluster region (NOT confining, NOT strong, NOT cluster-grid)
        key = cluster_of[pid]
        klist = members[key]
        sorted(klist).index(pid)
        max(1, len(klist))
        cluster_cx = canvas_w * (0.15 + 0.7 * (_hash01(key, "kcx")))
        cluster_cy = canvas_h * (0.15 + 0.7 * (_hash01(key, "kcy")))
        soft = 0.12  # weak; global density overrides
        x = x * (1 - soft) + cluster_cx * soft
        y = y * (1 - soft) + cluster_cy * soft
        pos[pid] = [x, y]

    # ---- GLOBAL deterministic force-directed relaxation with SPATIAL BINNING (no O(N^2); no center; no cluster-lock)
    cell = _EDGE_LEN * 1.1
    iters = 90 if n <= _GLOBAL_GRID_LIMIT else 45
    area = canvas_w * canvas_h
    k = math.sqrt(area / max(1, n))

    for it in range(iters):
        force: dict[str, list[float]] = {pid: [0.0, 0.0] for pid in ids}
        # spatial grid for global repulsion + density-aware
        grid: dict[tuple[int, int], list[str]] = defaultdict(list)
        for pid in ids:
            grid[_bin_key(pos[pid][0], pos[pid][1], cell)].append(pid)
        local_counts = {key: len(vals) for key, vals in grid.items()}
        # ---- GLOBAL node-node repulsion via spatial binning (not just within clusters)
        for pid in ids:
            cx, cy = _bin_key(pos[pid][0], pos[pid][1], cell)
            px, py = pos[pid]
            for gx in range(cx - 1, cx + 2):
                for gy in range(cy - 1, cy + 2):
                    cell_ids = grid.get((gx, gy))
                    if not cell_ids:
                        continue
                    # density-aware: crowded cells push harder
                    crowd = min(3.0, 1.0 + local_counts.get((gx, gy), 1) * 0.04)
                    for other in cell_ids:
                        if other == pid:
                            continue
                        ox, oy = pos[other]
                        dx = px - ox
                        dy = py - oy
                        dist = math.hypot(dx, dy) or 1e-6
                        need = max(sep[pid], sep[other])
                        # adaptive repulsion strength; anti-congestion in dense cells
                        mag = (k * k) / (dist * dist + 1.0) * crowd * 0.5
                        if dist < need:
                            mag += (need - dist) * 1.4
                        if dist > 1e-6:
                            force[pid][0] += (dx / dist) * mag
                            force[pid][1] += (dy / dist) * mag
        # ---- edge springs (real edges; adaptive length; NOT overriding global density; NOT confining)
        for a, b, kind_w in springs:
            ax, ay = pos[a]
            bx, by = pos[b]
            dx = bx - ax
            dy = by - ay
            dist = math.hypot(dx, dy) or 1e-6
            target_len = _EDGE_LEN * kind_w + (sep[a] + sep[b]) * 0.25
            f = (dist - target_len) / max(1.0, target_len) * k * 0.35
            ux, uy = dx / dist, dy / dist
            force[a][0] += ux * f * 0.5
            force[a][1] += uy * f * 0.5
            force[b][0] -= ux * f * 0.5
            force[b][1] -= uy * f * 0.5
        # ---- SOFT cluster cohesion (weak; NOT attraction to a center; NOT confining; global density wins)
        for _key, klist in members.items():
            if len(klist) <= 1 or _key == "__modules__":
                continue
            mx = sum(pos[p][0] for p in klist) / len(klist)
            my = sum(pos[p][1] for p in klist) / len(klist)
            pull = 0.012
            for pid in klist:
                force[pid][0] += (mx - pos[pid][0]) * pull
                force[pid][1] += (my - pos[pid][1]) * pull
        # ---- NO global center force. canvas spread weakly (not a ring; keep inside broad rect; not circle)
        temp = max(2.0, (canvas_w + canvas_h) * 0.5 * (1.0 - it / iters) * 0.12)
        for pid in ids:
            fx, fy = force[pid]
            disp = math.hypot(fx, fy) or 1e-6
            dx = fx / disp * min(disp, temp)
            dy = fy / disp * min(disp, temp)
            pos[pid][0] += dx
            pos[pid][1] += dy

    # ---- GLOBAL anti-congestion + collision finalization (no center pull; spread dense cells; not random; related preserved)
    for _ in range(10):
        moved = False
        grid = defaultdict(list)
        for pid in ids:
            grid[_bin_key(pos[pid][0], pos[pid][1], cell)].append(pid)
        for pid in ids:
            cx, cy = _bin_key(pos[pid][0], pos[pid][1], cell)
            px, py = pos[pid]
            for gx in range(cx - 1, cx + 2):
                for gy in range(cy - 1, cy + 2):
                    for other in grid.get((gx, gy), []):
                        if other == pid:
                            continue
                        ox, oy = pos[other]
                        dx = px - ox
                        dy = py - oy
                        dist = math.hypot(dx, dy)
                        need = max(sep[pid], sep[other]) * 0.92
                        if dist < need and dist > 1e-6:
                            push = (need - dist) / 2.0
                            pos[pid][0] += (dx / dist) * push
                            pos[pid][1] += (dy / dist) * push
                            pos[other][0] -= (dx / dist) * push
                            pos[other][1] -= (dy / dist) * push
                            moved = True
        if not moved:
            break

    positions = {pid: (pos[pid][0], pos[pid][1]) for pid in ids}
    # ---- recenter bbox (translate only; irregular shape kept; no circle; no center cluster)
    xs = [x for x, _ in positions.values()]
    ys = [y for _, y in positions.values()]
    tx = -(min(xs) + max(xs)) / 2.0
    ty = -(min(ys) + max(ys)) / 2.0
    positions = {pid: (x + tx, y + ty) for pid, (x, y) in positions.items()}

    pad = 90.0
    xs = [x for x, _ in positions.values()]
    ys = [y for _, y in positions.values()]
    bounds = LayoutBounds(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

    # virtual cluster info (NOT confining; NOT separated apart; NOT central; not a data node)
    cluster_meta = []
    for key in sorted(members):
        klist = members[key]
        pxs = [positions[p][0] for p in klist]
        pys = [positions[p][1] for p in klist]
        cluster_meta.append(
            {
                "id": key,
                "label": key if key != "__root__" else "(root)",
                "x": round(sum(pxs) / len(pxs), 2),
                "y": round(sum(pys) / len(pys), 2),
                "count": len(klist),
                "peripheral": key == "__modules__",
            }
        )

    return Layout(
        positions=positions,
        radii=radii,
        degrees=dict(degree),
        bounds=bounds,
        cluster_of=cluster_of,
        clusters=tuple(cluster_meta),
        peripheral=frozenset(members.get("__modules__", [])),
    )


# ---------------------------------------------------------------------------
# V4 refinement — controlled spatial expansion + local density correction.
# NOT a new layout. Baseline V3 positions are kept; only redistribution.
# ---------------------------------------------------------------------------


def _refine_spatial_distribution(
    baseline: Layout,
    nodes: Iterable[NodeRecord],
    edges: Iterable[EdgeRecord],
) -> Layout:
    """Refine V3 by moving neurons from crowded cells into nearby spare cells.

    Keeps the architecture, topology, relationships, hierarchy and organic
    character of V3. No uniform coordinate scaling, no new layout, no randomness.
    """
    node_list = sorted(nodes, key=lambda node: node.public_id)
    edge_list = sorted(
        edges, key=lambda edge: (edge.kind, edge.source_public_id, edge.target_public_id)
    )
    by_id = {node.public_id: node for node in node_list}
    ids = sorted(baseline.positions)
    n = len(ids)
    if n == 0:
        return baseline

    pos = {pid: list(baseline.positions[pid]) for pid in ids}
    sep: dict[str, float] = {}
    for pid in ids:
        label_len = len(by_id[pid].label or pid)
        label_w = min(180.0, 8.0 + label_len * 6.5)
        sep[pid] = baseline.radii[pid] * 2.0 + _NODE_GAP + min(_LABEL_PAD, label_w * 0.18)

    springs: list[tuple[str, str, float]] = []
    for edge in edge_list:
        a = edge.source_public_id
        b = edge.target_public_id
        if a == b or a not in by_id or b not in by_id:
            continue
        kind_w = {
            "contains": 0.9,
            "defines_module": 1.05,
            "imports": 1.25,
            "imports_symbol": 1.2,
        }.get(edge.kind, 1.0)
        springs.append((a, b, kind_w))

    cell = _EDGE_LEN * 0.85
    b = baseline.bounds
    nx = max(4, int((b.max_x - b.min_x) / cell))
    ny = max(4, int((b.max_y - b.min_y) / cell))
    target = max(2.0, n / (nx * ny) * 0.92)
    iters = 18 if n <= 6000 else 8
    k = math.sqrt(max(1.0, (b.max_x - b.min_x) * (b.max_y - b.min_y)) / n)

    for _ in range(iters):
        grid: dict[tuple[int, int], list[str]] = defaultdict(list)
        for pid in ids:
            grid[_bin_key(pos[pid][0], pos[pid][1], cell)].append(pid)
        counts = {key: len(vals) for key, vals in grid.items()}

        # move only nodes in over-crowded cells toward nearby under-used cells
        for pid in ids:
            x, y = pos[pid]
            gx, gy = _bin_key(x, y, cell)
            current = counts.get((gx, gy), 0)
            if current <= target:
                continue
            dir_x = 0.0
            dir_y = 0.0
            weight_sum = 0.0
            for ox in range(gx - 2, gx + 3):
                for oy in range(gy - 2, gy + 3):
                    if ox == gx and oy == gy:
                        continue
                    spare = max(0.0, target - counts.get((ox, oy), 0))
                    if spare <= 0.0:
                        continue
                    vx = (ox + 0.5) * cell - x
                    vy = (oy + 0.5) * cell - y
                    dist = math.hypot(vx, vy) or 1.0
                    w = spare / (dist * dist)
                    dir_x += (vx / dist) * w
                    dir_y += (vy / dist) * w
                    weight_sum += w
            if weight_sum <= 0.0:
                continue
            step = min(26.0, (current - target) * 3.2)
            # slight horizontal bias: use the wider viewing area without a rectangle stretch
            pos[pid][0] += (dir_x / weight_sum) * step * 1.32
            pos[pid][1] += (dir_y / weight_sum) * step

        # weak spring restore keeps real relationships meaningful
        for a, b_id, kind_w in springs:
            ax, ay = pos[a]
            bx, by = pos[b_id]
            dx = bx - ax
            dy = by - ay
            dist = math.hypot(dx, dy) or 1e-6
            want = _EDGE_LEN * kind_w + (sep[a] + sep[b_id]) * 0.25
            f = (dist - want) / max(1.0, want) * k * 0.07
            ux, uy = dx / dist, dy / dist
            pos[a][0] += ux * f * 0.5
            pos[a][1] += uy * f * 0.5
            pos[b_id][0] -= ux * f * 0.5
            pos[b_id][1] -= uy * f * 0.5

        # local collision + label room (grid-binned, no O(N^2))
        grid = defaultdict(list)
        for pid in ids:
            grid[_bin_key(pos[pid][0], pos[pid][1], cell)].append(pid)
        for pid in ids:
            cx, cy = _bin_key(pos[pid][0], pos[pid][1], cell)
            px, py = pos[pid]
            for gx in range(cx - 1, cx + 2):
                for gy in range(cy - 1, cy + 2):
                    for other in grid.get((gx, gy), []):
                        if other == pid:
                            continue
                        ox, oy = pos[other]
                        dx = px - ox
                        dy = py - oy
                        dist = math.hypot(dx, dy)
                        need = max(sep[pid], sep[other]) * 0.95
                        if 0.0 < dist < need:
                            push = (need - dist) / 2.0
                            pos[pid][0] += (dx / dist) * push
                            pos[pid][1] += (dy / dist) * push
                            pos[other][0] -= (dx / dist) * push
                            pos[other][1] -= (dy / dist) * push

    positions = {pid: (pos[pid][0], pos[pid][1]) for pid in ids}
    xs = [x for x, _ in positions.values()]
    ys = [y for _, y in positions.values()]
    tx = -(min(xs) + max(xs)) / 2.0
    ty = -(min(ys) + max(ys)) / 2.0
    positions = {pid: (x + tx, y + ty) for pid, (x, y) in positions.items()}

    # slightly smaller margin so the expanded network uses more of the view
    pad = 44.0
    xs = [x for x, _ in positions.values()]
    ys = [y for _, y in positions.values()]
    bounds = LayoutBounds(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

    cluster_meta = []
    for key in sorted(baseline.cluster_of or {}):
        klist = [pid for pid in ids if (baseline.cluster_of or {}).get(pid) == key]
        if not klist:
            continue
        pxs = [positions[p][0] for p in klist]
        pys = [positions[p][1] for p in klist]
        cluster_meta.append(
            {
                "id": key,
                "label": key if key != "__root__" else "(root)",
                "x": round(sum(pxs) / len(pxs), 2),
                "y": round(sum(pys) / len(pys), 2),
                "count": len(klist),
                "peripheral": key == "__modules__",
            }
        )

    return Layout(
        positions=positions,
        radii=baseline.radii,
        degrees=baseline.degrees,
        bounds=bounds,
        cluster_of=baseline.cluster_of,
        clusters=tuple(cluster_meta),
        peripheral=baseline.peripheral,
    )


def compute_organic_layout(nodes: Iterable[NodeRecord], edges: Iterable[EdgeRecord]) -> Layout:
    """V4: V3 baseline + controlled density-balancing refinement (same algorithm)."""
    baseline = _compute_organic_layout_v3(nodes, edges)
    return _refine_spatial_distribution(baseline, nodes, edges)


# ---------------------------------------------------------------------------
# Distribution measurement system (temporary diagnostics; read-only; no data change)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# V5 refinement — targeted CENTRAL-region expansion on top of V4.
# Outer well-spaced regions are not moved. Not a redesign. Not a new algorithm.
# ---------------------------------------------------------------------------


def _expand_central(
    layout: Layout, nodes: Iterable[NodeRecord], edges: Iterable[EdgeRecord]
) -> Layout:
    """Targeted expansion of the over-crowded central region of a V4 layout.

    Keeps V4 everywhere; only re-spreads central neurons into nearby spare
    space. Meaningful subgroups are NOT collapsed; high-degree nodes are not
    used as compression anchors; the outer silhouette is preserved.
    """
    ids = sorted(layout.positions)
    n = len(ids)
    if n < 8:
        return layout
    by_id = {node.public_id: node for node in nodes}
    pos = {pid: list(layout.positions[pid]) for pid in ids}
    cluster_of = layout.cluster_of or {}

    degree: Counter = Counter()
    springs: list[tuple[str, str]] = []
    for edge in edges:
        a = edge.source_public_id
        b = edge.target_public_id
        if a == b or a not in by_id or b not in by_id:
            continue
        degree[a] += 1
        degree[b] += 1
        springs.append((a, b))

    sep: dict[str, float] = {}
    for pid in ids:
        label_len = len(by_id[pid].label or pid)
        sep[pid] = (
            layout.radii[pid] * 2.0
            + _NODE_GAP
            + min(_LABEL_PAD, min(180.0, 8.0 + label_len * 6.5) * 0.18)
        )

    xs = [p[0] for p in pos.values()]
    ys = [p[1] for p in pos.values()]
    cx = (min(xs) + max(xs)) / 2.0
    cy = (min(ys) + max(ys)) / 2.0
    extent = max(max(xs) - min(xs), max(ys) - min(ys)) / 2.0 or 1.0
    central_radius = extent * 0.42
    high_degree_threshold = max(
        8, sorted(degree.values(), reverse=True)[max(0, n // 10)] if degree else 8
    )

    # only act on central nodes; preserve outer placement
    central = [
        pid for pid in ids if math.hypot(pos[pid][0] - cx, pos[pid][1] - cy) <= central_radius
    ]
    central_set = set(central)
    if len(central) < 6:
        return layout

    cell = _EDGE_LEN * 0.6  # finer grid inside the centre
    target = max(1.5, len(central) / 16.0 * 0.8)

    # deterministic subgrouping inside the centre (NOT one group): real cluster + kind + high-degree + modules
    def subgroup(pid: str) -> tuple[str, str, int]:
        kind = by_id[pid].kind
        cl = cluster_of.get(pid, "__root__")
        if kind == "module":
            cl = "__modules__"
        return (cl, kind, 1 if degree.get(pid, 0) >= high_degree_threshold else 0)

    for _ in range(24):
        grid: dict[tuple[int, int], list[str]] = defaultdict(list)
        for pid in ids:
            grid[_bin_key(pos[pid][0], pos[pid][1], cell)].append(pid)
        counts = {key: len(vals) for key, vals in grid.items()}

        # central over-crowded cells: push toward nearby spare (including inward-edge of central + sparse cells), expand horiz+vert
        for pid in central:
            x, y = pos[pid]
            gx, gy = _bin_key(x, y, cell)
            current = counts.get((gx, gy), 0)
            if current <= target:
                continue
            dir_x = 0.0
            dir_y = 0.0
            weight_sum = 0.0
            for ox in range(gx - 2, gx + 3):
                for oy in range(gy - 2, gy + 3):
                    if ox == gx and oy == gy:
                        continue
                    spare = max(0.0, target - counts.get((ox, oy), 0))
                    if spare <= 0.0:
                        continue
                    vx = (ox + 0.5) * cell - x
                    vy = (oy + 0.5) * cell - y
                    dist = math.hypot(vx, vy) or 1.0
                    w = spare / (dist * dist)
                    dir_x += (vx / dist) * w
                    dir_y += (vy / dist) * w
                    weight_sum += w
            if weight_sum <= 0.0:
                # no adjacent spare cell: expand locally outward from the centre AND in 2 directions
                rx, ry = x - cx, y - cy
                rl = math.hypot(rx, ry) or 1.0
                dir_x, dir_y = rx / rl, ry / rl
                weight_sum = 1.0
            step = min(22.0, (current - target) * 3.0)
            # high-degree nodes are important; spread their neighbours more, don't compress them
            hd = degree.get(pid, 0) >= high_degree_threshold
            move_self = 0.65 if hd else 1.0
            # horizontal + vertical expansion (no radial-only push; no global scale)
            pos[pid][0] += (dir_x / weight_sum) * step * move_self * 1.10
            pos[pid][1] += (dir_y / weight_sum) * step * move_self
            if hd:
                # also nudge central high-degree anchor slightly outward to make room; edges preserved
                rx, ry = x - cx, y - cy
                rl = math.hypot(rx, ry) or 1.0
                pos[pid][0] += (rx / rl) * step * 0.25
                pos[pid][1] += (ry / rl) * step * 0.25

        # weak spring restore restricted to central-central real edges; CAPPED + degree-aware; not compression
        for a, b in springs:
            if a not in central_set and b not in central_set:
                continue
            ax, ay = pos[a]
            bx, by = pos[b]
            dx = bx - ax
            dy = by - ay
            dist = math.hypot(dx, dy) or 1e-6
            want = _EDGE_LEN + (sep[a] + sep[b]) * 0.25
            f = max(-3.0, min(3.0, (dist - want) / max(1.0, want) * 0.06))
            # don't pull high-degree inward harder
            ux, uy = dx / dist, dy / dist
            if a in central_set:
                pos[a][0] += ux * f * 0.5
                pos[a][1] += uy * f * 0.5
            if b in central_set:
                pos[b][0] -= ux * f * 0.5
                pos[b][1] -= uy * f * 0.5

        # local collision + label room within centre (grid-binned; recomputed)
        grid = defaultdict(list)
        for pid in ids:
            grid[_bin_key(pos[pid][0], pos[pid][1], cell)].append(pid)
        for pid in central:
            ccx, ccy = _bin_key(pos[pid][0], pos[pid][1], cell)
            px, py = pos[pid]
            for gx in range(ccx - 1, ccx + 2):
                for gy in range(ccy - 1, ccy + 2):
                    for other in grid.get((gx, gy), []):
                        if other == pid:
                            continue
                        ox, oy = pos[other]
                        dx = px - ox
                        dy = py - oy
                        dist = math.hypot(dx, dy)
                        need = max(sep[pid], sep[other]) * 1.0
                        if 0.0 < dist < need:
                            push = (need - dist) / 2.0
                            pos[pid][0] += (dx / dist) * push
                            pos[pid][1] += (dy / dist) * push
                            if other in central_set:
                                pos[other][0] -= (dx / dist) * push
                                pos[other][1] -= (dy / dist) * push

    new_positions = {pid: (pos[pid][0], pos[pid][1]) for pid in ids}
    pad = 44.0
    xs = [x for x, _ in new_positions.values()]
    ys = [y for _, y in new_positions.values()]
    bounds = LayoutBounds(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

    cluster_meta = []
    keys = sorted(set(cluster_of.values()))
    for key in keys:
        klist = [pid for pid in ids if cluster_of.get(pid) == key]
        if not klist:
            continue
        pxs = [new_positions[p][0] for p in klist]
        pys = [new_positions[p][1] for p in klist]
        cluster_meta.append(
            {
                "id": key,
                "label": key if key != "__root__" else "(root)",
                "x": round(sum(pxs) / len(pxs), 2),
                "y": round(sum(pys) / len(pys), 2),
                "count": len(klist),
                "peripheral": key == "__modules__",
            }
        )

    return Layout(
        positions=new_positions,
        radii=layout.radii,
        degrees=layout.degrees,
        bounds=bounds,
        cluster_of=cluster_of,
        clusters=tuple(cluster_meta),
        peripheral=layout.peripheral,
    )


def compute_organic_layout_v5(nodes: Iterable[NodeRecord], edges: Iterable[EdgeRecord]) -> Layout:
    """V5: V4 + targeted central-region expansion. V4 preserved as fallback."""
    return _expand_central(compute_organic_layout(nodes, edges), nodes, edges)


def layout_central_diagnostics(
    layout: Layout,
    nodes: Iterable[NodeRecord],
    edges: Iterable[EdgeRecord],
    *,
    central_frac: float = 0.4,
    grid: int = 6,
) -> dict:
    """Central-region-specific diagnostics (read-only). Compare V4 vs V5."""
    ids = sorted(layout.positions)
    n = len(ids)
    by_id = {node.public_id: node for node in nodes}
    pos = layout.positions
    cluster_of = layout.cluster_of or {}
    degree: Counter = Counter()
    for edge in edges:
        degree[edge.source_public_id] += 1
        degree[edge.target_public_id] += 1
    if n == 0:
        return {"n_nodes": 0}

    xs = [p[0] for p in pos.values()]
    ys = [p[1] for p in pos.values()]
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    cx = (minx + maxx) / 2.0
    cy = (miny + maxy) / 2.0
    extent = max(maxx - minx, maxy - miny) / 2.0 or 1.0
    r = extent * central_frac
    inner = [
        (pid, pos[pid][0], pos[pid][1])
        for pid in ids
        if math.hypot(pos[pid][0] - cx, pos[pid][1] - cy) <= r
    ]
    outer = [
        (pid, pos[pid][0], pos[pid][1])
        for pid in ids
        if math.hypot(pos[pid][0] - cx, pos[pid][1] - cy) > r
    ]

    def cell_stats(pts: list[tuple[str, float, float]], g: int) -> tuple[int, int, float, float]:
        if not pts:
            return 0, 0, 0.0, 0.0
        pxs = [p[1] for p in pts]
        pys = [p[2] for p in pts]
        pw = max(1e-9, max(pxs) - min(pxs))
        ph = max(1e-9, max(pys) - min(pys))
        cells = [0] * (g * g)
        mx = min(pxs)
        my = min(pys)
        for _, x, y in pts:
            a = min(g - 1, max(0, int((x - mx) / pw * g)))
            b = min(g - 1, max(0, int((y - my) / ph * g)))
            cells[b * g + a] += 1
        occ = sum(1 for c in cells if c > 0)
        return occ, max(cells), sum(c for c in cells if c > 0) / max(1, occ), pw * ph

    def nn(pts: list[tuple[str, float, float]]) -> tuple[float, float]:
        sample = pts if len(pts) <= 1500 else pts[:1500]
        len(sample)
        vals = []
        for i, (_pid, x, y) in enumerate(sample):
            best = float("inf")
            for j, (_qid, ox, oy) in enumerate(sample):
                if i == j:
                    continue
                d = math.hypot(x - ox, y - oy)
                if d < best:
                    best = d
            vals.append(best)
        vals.sort()
        return (round(vals[0], 2) if vals else 0.0, round(vals[len(vals) // 2], 2) if vals else 0.0)

    def collisions(pts: list[tuple[str, float, float]], thr: float = 26.0) -> int:
        sample = pts if len(pts) <= 1500 else pts[:1500]
        m = len(sample)
        o = 0
        for i in range(m):
            for j in range(i + 1, m):
                if math.hypot(sample[i][1] - sample[j][1], sample[i][2] - sample[j][2]) < thr:
                    o += 1
        return o

    occ, maxd, avgd, footprint = cell_stats(inner, grid)
    occ_o, maxd_o, avgd_o, foot_o = cell_stats(outer, grid)
    inner_ids = [p[0] for p in inner]
    set(inner_ids)
    modules = [pid for pid in ids if cluster_of.get(pid) == "__modules__"]
    modules_inner = [pid for pid in inner_ids if cluster_of.get(pid) == "__modules__"]
    high_degree = sorted(degree.values(), reverse=True)
    hd_threshold = max(8, high_degree[max(0, n // 10)] if high_degree else 8)
    modules_density = 0.0
    if modules:
        mxs = [pos[p][0] for p in modules]
        mys = [pos[p][1] for p in modules]
        modules_density = round(
            len(modules) / (max(1e-9, max(mxs) - min(mxs)) * max(1e-9, max(mys) - min(mys))) * 1e6,
            4,
        )

    return {
        "n_nodes": n,
        "n_edges": None,  # edges counted by caller if needed
        "central_nodes": len(inner),
        "outer_nodes": len(outer),
        "central_footprint": round(footprint, 1),
        "outer_footprint": round(foot_o, 1),
        "central_occupied": occ,
        "central_max_cell": maxd,
        "central_avg_cell": round(avgd, 3),
        "central_min_nn": nn(inner)[0],
        "central_median_nn": nn(inner)[1],
        "central_overlaps": collisions(inner, 12.0),
        "central_label_collision_proxy": collisions(inner, 26.0),
        "outer_max_cell": maxd_o,
        "outer_avg_cell": round(avgd_o, 3),
        "outer_overlaps": collisions(outer, 12.0),
        "high_degree_nodes": sum(1 for pid in ids if degree.get(pid, 0) >= hd_threshold),
        "high_degree_inner": sum(1 for pid in inner_ids if degree.get(pid, 0) >= hd_threshold),
        "modules_cluster_members": len(modules),
        "modules_inner": len(modules_inner),
        "modules_density_per_1e6": modules_density,
        "central_kinds": dict(Counter(by_id[p].kind for p in inner_ids)),
        "central_clusters": dict(Counter(cluster_of.get(p, "?") for p in inner_ids)),
    }


def compute_amoebic_layout(nodes: Iterable[NodeRecord], edges: Iterable[EdgeRecord]) -> Layout:
    """Deterministic organic AMOEBIC non-circular neural network, READABLE.

    NOT circular / NOT grid / NOT symmetric / NOT centered / NO shape constraint.
    Global readable minimum separation + global density cap + collision; weak
    real-edge springs + weakened `contains` (kind 0.45); NO cluster attraction;
    NO center pull; NO high-degree compression; containment children branch
    outward; `__modules__` not merged. Every real node + edge preserved; no
    invented data; no random; no new dep; no schema. V4/V5/Classic preserved.
    """
    node_list = sorted(nodes, key=lambda node: node.public_id)
    edge_list = sorted(edges, key=lambda e: (e.kind, e.source_public_id, e.target_public_id))
    by_id = {node.public_id: node for node in node_list}
    ids = sorted(by_id)
    n = len(ids)
    if n == 0:
        return Layout(
            {}, {}, {}, LayoutBounds(-600.0, -600.0, 600.0, 600.0), {}, (), frozenset(), 0.0
        )

    degree: Counter = Counter()
    children: dict[str, list[str]] = defaultdict(list)
    springs: list[tuple[str, str, float]] = []
    cluster_of: dict[str, str] = {}
    for node in node_list:
        cluster_of[node.public_id] = _cluster_key(node)
    for edge in edge_list:
        a = edge.source_public_id
        b = edge.target_public_id
        if a == b or a not in by_id or b not in by_id:
            continue
        degree[a] += 1
        degree[b] += 1
        if edge.kind == "contains":
            children[a].append(b)
        kind_w = {
            "contains": 0.45,
            "defines_module": 0.9,
            "imports": 0.8,
            "imports_symbol": 0.75,
        }.get(edge.kind, 0.8)
        springs.append((a, b, kind_w))

    radii: dict[str, float] = {}
    for node in node_list:
        base = _BASE_RADIUS.get(node.kind, 6.0)
        radii[node.public_id] = base + min(7.0, math.log2(1 + degree[node.public_id]) * 1.6)

    sep: dict[str, float] = {}
    for pid in ids:
        label_len = len(by_id[pid].label or pid)
        label_w = min(180.0, 8.0 + label_len * 6.5)
        sep[pid] = radii[pid] * 2.0 + _NODE_GAP + min(_LABEL_PAD, label_w * 0.18) + 6.0

    # ---- organic amoebic seeding; NO center; NO circle; NO grid silhouette; NO cluster; NO shape constraint
    G = max(8, int(math.ceil(math.sqrt(n))))
    cell_w = _EDGE_LEN * 1.25
    canvas_w = max(1600.0, cell_w * G)
    canvas_h = max(1200.0, canvas_w * 0.7)
    pos: dict[str, list[float]] = {}
    ordered = sorted(ids, key=lambda pid: (_kind_rank(by_id[pid].kind), by_id[pid].label, pid))
    golden = 0.6180339887498949
    for i, pid in enumerate(ordered):
        x = ((_hash01(pid, "ax")) * canvas_w + (i * golden % 1.0) * canvas_w * 0.2) % canvas_w
        y = (
            (_hash01(pid, "ay")) * canvas_h + (i * golden * 1.27 % 1.0) * canvas_h * 0.2
        ) % canvas_h
        x += (_hash01(pid, "ajx") - 0.5) * _EDGE_LEN * 1.3
        y += (_hash01(pid, "ajy") - 0.5) * _EDGE_LEN * 1.3
        pos[pid] = [x, y]

    cell = _EDGE_LEN * 1.0
    k = math.sqrt(canvas_w * canvas_h / max(1, n))
    iters = 120 if n <= 2500 else 70

    def spatial_grid() -> dict[tuple[int, int], list[str]]:
        grid: dict[tuple[int, int], list[str]] = defaultdict(list)
        for pid in ids:
            grid[_bin_key(pos[pid][0], pos[pid][1], cell)].append(pid)
        return grid

    for it in range(iters):
        grid = spatial_grid()
        counts = {key: len(vals) for key, vals in grid.items()}
        force: dict[str, list[float]] = {pid: [0.0, 0.0] for pid in ids}
        # GLOBAL repulsion via spatial binning; min separation PRIMARY; no center; no cluster; degree-insensitive
        for pid in ids:
            cx, cy = _bin_key(pos[pid][0], pos[pid][1], cell)
            px, py = pos[pid]
            for gx in range(cx - 1, cx + 2):
                for gy in range(cy - 1, cy + 2):
                    for other in grid.get((gx, gy), []):
                        if other == pid:
                            continue
                        ox, oy = pos[other]
                        dx = px - ox
                        dy = py - oy
                        dist = math.hypot(dx, dy) or 1e-6
                        need = max(sep[pid], sep[other])
                        mag = (k * k) / (dist * dist + 1.0) * 0.35
                        if dist < need:
                            mag += (need - dist) * 1.8
                        if dist > 1e-6:
                            force[pid][0] += (dx / dist) * mag
                            force[pid][1] += (dy / dist) * mag
        # density anti-congestion: over-crowded cells push toward spare neighbours
        cell_cap = max(1.0, n / max(1, len(counts)) * 0.85)
        for pid in ids:
            x, y = pos[pid]
            gx, gy = _bin_key(x, y, cell)
            current = counts.get((gx, gy), 0)
            if current <= cell_cap:
                continue
            spare_x = spare_y = wsum = 0.0
            for ox in range(gx - 2, gx + 3):
                for oy in range(gy - 2, gy + 3):
                    if ox == gx and oy == gy:
                        continue
                    spare = max(0.0, cell_cap - counts.get((ox, oy), 0))
                    if spare <= 0.0:
                        continue
                    vx = (ox + 0.5) * cell - x
                    vy = (oy + 0.5) * cell - y
                    dist = math.hypot(vx, vy) or 1.0
                    w = spare / (dist * dist)
                    spare_x += (vx / dist) * w
                    spare_y += (vy / dist) * w
                    wsum += w
            if wsum > 0.0:
                push = min(20.0, (current - cell_cap) * 2.5)
                force[pid][0] += (spare_x / wsum) * push
                force[pid][1] += (spare_y / wsum) * push
        # WEAK capped springs on REAL edges; `contains` weakened; NOT high-degree amplified; no center
        for a, b, kind_w in springs:
            ax, ay = pos[a]
            bx, by = pos[b]
            dx = bx - ax
            dy = by - ay
            dist = math.hypot(dx, dy) or 1e-6
            want = _EDGE_LEN * kind_w + (sep[a] + sep[b]) * 0.5
            f = max(-3.0, min(3.0, (dist - want) / max(1.0, want) * k * 0.10))
            ux, uy = dx / dist, dy / dist
            force[a][0] += ux * f * 0.5
            force[a][1] += uy * f * 0.5
            force[b][0] -= ux * f * 0.5
            force[b][1] -= uy * f * 0.5
        # NO global center force; NO cluster attraction. cooling.
        temp = max(2.0, cell * (1.0 - it / iters) * 0.5)
        for pid in ids:
            fx, fy = force[pid]
            disp = math.hypot(fx, fy) or 1e-6
            pos[pid][0] += fx / disp * min(disp, temp)
            pos[pid][1] += fy / disp * min(disp, temp)

    # ---- collision to ~zero overlap + min_sep (readable; no overlap; no center pull)
    for _ in range(16):
        grid = spatial_grid()
        moved = False
        for pid in ids:
            cx, cy = _bin_key(pos[pid][0], pos[pid][1], cell)
            px, py = pos[pid]
            for gx in range(cx - 1, cx + 2):
                for gy in range(cy - 1, cy + 2):
                    for other in grid.get((gx, gy), []):
                        if other == pid:
                            continue
                        ox, oy = pos[other]
                        dx = px - ox
                        dy = py - oy
                        dist = math.hypot(dx, dy)
                        need = max(sep[pid], sep[other])
                        if 0.0 < dist < need:
                            push = (need - dist) / 2.0
                            pos[pid][0] += (dx / dist) * push
                            pos[pid][1] += (dy / dist) * push
                            pos[other][0] -= (dx / dist) * push
                            pos[other][1] -= (dy / dist) * push
                            moved = True
        if not moved:
            break

    positions = {pid: (pos[pid][0], pos[pid][1]) for pid in ids}
    xs = [x for x, _ in positions.values()]
    ys = [y for _, y in positions.values()]
    tx = -(min(xs) + max(xs)) / 2.0
    ty = -(min(ys) + max(ys)) / 2.0
    positions = {pid: (x + tx, y + ty) for pid, (x, y) in positions.items()}
    pad = 44.0
    xs = [x for x, _ in positions.values()]
    ys = [y for _, y in positions.values()]
    bounds = LayoutBounds(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

    cluster_meta = []
    keys = sorted(set(cluster_of.values()))
    for key in keys:
        klist = [pid for pid in ids if cluster_of.get(pid) == key]
        if not klist:
            continue
        pxs = [positions[p][0] for p in klist]
        pys = [positions[p][1] for p in klist]
        cluster_meta.append(
            {
                "id": key,
                "label": key if key != "__root__" else "(root)",
                "x": round(sum(pxs) / len(pxs), 2),
                "y": round(sum(pys) / len(pys), 2),
                "count": len(klist),
                "peripheral": key == "__modules__",
            }
        )

    return Layout(
        positions=positions,
        radii=radii,
        degrees=dict(degree),
        bounds=bounds,
        cluster_of=cluster_of,
        clusters=tuple(cluster_meta),
        peripheral=frozenset(),
    )


def compute_connectome_layout(nodes: Iterable[NodeRecord], edges: Iterable[EdgeRecord]) -> Layout:
    """Unified Connectome: compact amoebic connected knowledge map.

    Hierarchy-aware sizes (``contains`` / ``requirement_parent``) drive node
    radii. Placement is a wandering DFS seed (children stay beside parents,
    branches meander instead of radiating in sectors) followed by force
    relaxation: real-edge springs to short rest lengths pull linked nodes
    into connected hub neighbourhoods, and collision-only repulsion
    guarantees no node circles overlap. No rings, no circle, no symmetry,
    no centre pull. Deterministic: same input -> same output.
    """
    node_list = sorted(nodes, key=lambda node: node.public_id)
    edge_list = sorted(
        edges,
        key=lambda edge: (edge.kind, edge.source_public_id, edge.target_public_id),
    )
    by_id = {node.public_id: node for node in node_list}
    ids = sorted(by_id)
    n = len(ids)
    if n == 0:
        return Layout(
            {}, {}, {}, LayoutBounds(-600.0, -600.0, 600.0, 600.0), {}, (), frozenset(), 0.0
        )

    hierarchy = compute_hierarchy(node_list, edge_list)
    degree: Counter = Counter(hierarchy.degree)
    radii = {pid: hierarchy.radius_of(pid) for pid in ids}
    sep: dict[str, float] = {}
    for pid in ids:
        label_len = len(by_id[pid].label or pid)
        label_w = min(200.0, 9.0 + label_len * 7.0)
        sep[pid] = radii[pid] + 42.0 + min(8.0, label_w * 0.03)

    cluster_of: dict[str, str] = {}
    for node in node_list:
        cluster_of[node.public_id] = _cluster_key(node)

    roots = [pid for pid in ids if pid not in hierarchy.parent]
    # Order by subtree only: the semantic core is marked by hierarchy.py, but
    # root placement stays subtree-driven so distribution is stable.
    roots.sort(key=lambda pid: (-hierarchy.subtree.get(pid, 1), pid))

    # Amoebic layout (reference-style): compact, connected, irregular sprawl.
    # NOT rings / NOT radial sectors / NOT symmetric. Nodes are seeded by a
    # wandering DFS walk so every subtree stays next to its parent, then a
    # force relaxation (real-edge springs to short rest lengths + collision
    # repulsion only) pulls linked nodes together into hub-and-neighbour
    # clusters while guaranteeing no node circles overlap.
    pos: dict[str, list[float]] = {}
    core_id = hierarchy.root if hierarchy.root in by_id else ids[0]

    def _rest(a: str, b: str, kind_factor: float = 1.0) -> float:
        # Short neighbourhood distance: just enough that node circles and
        # their labels stay clear. Connected nodes sit close, like the
        # reference network, instead of being flung far apart.
        # Short neighbourhood distance: just enough that node circles and
        # their labels stay clear. Connected nodes sit close, like the
        # reference network, instead of being flung far apart.
        return (sep[a] + sep[b] + 110.0) * kind_factor

    kind_factor = {
        "contains": 1.0,
        "requirement_parent": 1.0,
        "defines_module": 1.1,
        "imports": 1.18,
        "imports_symbol": 1.15,
        "calls": 1.12,
    }
    adjacency: dict[str, list[str]] = {pid: [] for pid in ids}
    pair_rest: dict[tuple[str, str], float] = {}
    for edge in edge_list:
        a, b = edge.source_public_id, edge.target_public_id
        if a in by_id and b in by_id and a != b:
            adjacency[a].append(b)
            adjacency[b].append(a)
            key = (a, b) if a < b else (b, a)
            r = _rest(a, b, kind_factor.get(edge.kind, 1.08))
            if key not in pair_rest or r < pair_rest[key]:
                pair_rest[key] = r
    for pid in adjacency:
        adjacency[pid] = sorted(
            set(adjacency[pid]),
            key=lambda q: (-degree.get(q, 0), by_id[q].label or q, q),
        )
    springs: list[tuple[str, str, float]] = [(a, b, r) for (a, b), r in sorted(pair_rest.items())]

    # --- connected components, largest first ---------------------------------
    seen_comp: set[str] = set()
    components: list[list[str]] = []
    for pid in sorted(ids, key=lambda q: (-degree.get(q, 0), q)):
        if pid in seen_comp:
            continue
        comp: list[str] = []
        stack = [pid]
        seen_comp.add(pid)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for nb in adjacency[cur]:
                if nb not in seen_comp:
                    seen_comp.add(nb)
                    stack.append(nb)
        components.append(sorted(comp))
    components.sort(key=lambda c: (-len(c), c[0] if c else ""))

    def _component_root(comp: list[str]) -> str:
        return min(
            comp,
            key=lambda q: (-degree.get(q, 0), -hierarchy.subtree.get(q, 1), by_id[q].label or q, q),
        )

    # --- wandering DFS seed per component -------------------------------------
    # Each child continues its parent's incoming direction, fanned by sibling
    # order and turned by a hashed jitter. Branches therefore meander and fold
    # back near their cousins (amoebic), instead of radiating in sectors.
    def _dfs_order(comp: list[str], root: str) -> list[str]:
        # DFS preorder over real edges, structural (contains) children first:
        # a subtree occupies one contiguous run of indices.
        def _nb_key(cur_id: str, q: str):
            structural = 0 if hierarchy.parent.get(q) == cur_id else 1
            return (structural, -degree.get(q, 0), by_id[q].label or q, q)

        order_s: list[str] = []
        visited_s = {root}
        stack_s = [root]
        comp_set_s = set(comp)
        while stack_s:
            cur_s = stack_s.pop()
            order_s.append(cur_s)
            nbrs_s = sorted(
                (q for q in adjacency[cur_s] if q not in visited_s and q in comp_set_s),
                key=lambda q: _nb_key(cur_s, q),
            )
            for nb_s in reversed(nbrs_s):
                if nb_s not in visited_s:
                    visited_s.add(nb_s)
                    stack_s.append(nb_s)
        for pid_s in sorted(comp):
            if pid_s not in visited_s:
                order_s.append(pid_s)
        return order_s

    # ONE global Hilbert curve over the forest DFS order (components in
    # size order, contiguous segments): the whole project is a single
    # packed amoeba mass with no gaps between components - segment borders
    # are invisible because nodes from neighbouring segments sit shoulder
    # to shoulder along the same curve.
    global_order: list[str] = []
    # Stride-permute component segments along the curve (components are
    # size-sorted; a coprime stride spreads every size through the whole
    # curve) so small/medium components (README, tsconfig, ...) are
    # interspersed between large ones instead of collecting into a zone.
    ncomp_s = len(components)
    stride_s = 5
    while math.gcd(stride_s, max(1, ncomp_s)) != 1:
        stride_s += 1
    ordered_comps = (
        [components[(i * stride_s) % ncomp_s] for i in range(ncomp_s)] if ncomp_s else []
    )
    for comp in ordered_comps:
        global_order.extend(_dfs_order(comp, _component_root(comp)))
    seen_global = set(global_order)
    for pid in ids:
        if pid not in seen_global:
            global_order.append(pid)
    side_s = 1
    while side_s * side_s < len(global_order):
        side_s *= 2
    c_s = 115.0
    transpose_s = _hash01(core_id, "hilbert-transpose") < 0.5
    for idx_s, node_s in enumerate(global_order):
        x_s = 0
        y_s = 0
        t_s = idx_s
        step_s = 1
        while step_s < side_s:
            rx_s = 1 & (t_s // 2)
            ry_s = 1 & (t_s ^ rx_s)
            if ry_s == 0:
                if rx_s == 1:
                    x_s = step_s - 1 - x_s
                    y_s = step_s - 1 - y_s
                x_s, y_s = y_s, x_s
            x_s += step_s * rx_s
            y_s += step_s * ry_s
            t_s //= 4
            step_s *= 2
        px_s = x_s * c_s + (_hash01(node_s, "hilbert-jx") - 0.5) * 30.0
        py_s = y_s * c_s + (_hash01(node_s, "hilbert-jy") - 0.5) * 30.0
        if transpose_s:
            px_s, py_s = py_s, px_s
        pos[node_s] = [px_s, py_s]

    for pid in ids:
        if pid not in pos:
            pos[pid] = [(_hash01(pid, "ux") - 0.5) * 600.0, (_hash01(pid, "uy") - 0.5) * 600.0]

    comp_index_of: dict[str, int] = {}
    for _ci, _comp in enumerate(components):
        for _pid in _comp:
            comp_index_of[_pid] = _ci
    boundary_pairs = {
        (a_b, b_b)
        for a_b, b_b in zip(global_order, global_order[1:], strict=False)
        if comp_index_of.get(a_b) != comp_index_of.get(b_b)
    }

    # Project links: minimum spanning tree over component hubs (seed
    # distances). These are layout connectors only - the scanned graph may
    # genuinely contain disconnected components (config/data files with no
    # extracted relationships to code), and the viewer draws them dashed
    # and excludes them from relationship counts. Springs along them pull
    # every lobe into the one connected-looking mass.
    link_pairs: list[tuple[str, str]] = []
    if len(components) > 1:
        hubs_s = [_component_root(comp_s) for comp_s in components]
        in_tree_s = {hubs_s[0]}
        while len(in_tree_s) < len(hubs_s):
            best_s: tuple[float, str, str] | None = None
            for ha_s in sorted(in_tree_s):
                ax_s, ay_s = pos.get(ha_s, [0.0, 0.0])
                for hb_s in hubs_s:
                    if hb_s in in_tree_s:
                        continue
                    bx_s, by_s = pos.get(hb_s, [0.0, 0.0])
                    d_s = math.hypot(ax_s - bx_s, ay_s - by_s)
                    cand_s = (d_s, ha_s, hb_s)
                    if best_s is None or cand_s < best_s:
                        best_s = cand_s
            if best_s is None:
                break
            _, ha_s, hb_s = best_s
            in_tree_s.add(hb_s)
            pair_s = (ha_s, hb_s) if ha_s < hb_s else (hb_s, ha_s)
            link_pairs.append(pair_s)
            dist_s = math.hypot(pos[ha_s][0] - pos[hb_s][0], pos[ha_s][1] - pos[hb_s][1])
            rest_s = min(980.0, max(520.0, dist_s * 0.72))
            springs.append((pair_s[0], pair_s[1], rest_s))
    link_pairs_sorted = tuple(sorted(set(link_pairs)))

    # --- force relaxation: short springs + collision-only repulsion ----------
    # No centre pull, no rings, no density spreading to spare cells: linked
    # nodes are pulled to their short rest length and only unlinked nodes
    # that would overlap are pushed apart. This is what makes clusters form.
    cell_r = 175.0
    if n <= 400:
        relax_iters = 260
    elif n <= 1500:
        relax_iters = 220
    elif n <= 2500:
        relax_iters = 180
    elif n <= 6000:
        # Large graphs get the same kind of relaxation as smaller ones so the
        # seed lattice dissolves into connected branches (runtime is measured
        # by the layout test, which allows up to 8 s for ~5k nodes).
        relax_iters = 90
    else:
        relax_iters = 60

    for it in range(relax_iters):
        force: dict[str, list[float]] = {pid: [0.0, 0.0] for pid in ids}
        # springs on real edges -> short, connected neighbourhoods
        for a, b, rest in springs:
            ax, ay = pos[a]
            bx, by = pos[b]
            dx = bx - ax
            dy = by - ay
            dist = math.hypot(dx, dy)
            if dist < 1e-6:
                ang = _hash01(a + b, "spring-zero") * math.pi * 2.0
                dx, dy, dist = math.cos(ang), math.sin(ang), 1.0
            mag = (dist - rest) * (0.10 if n <= 2500 else 0.075)
            cap_s = 50.0 if n <= 2500 else 40.0
            if mag > cap_s:
                mag = cap_s
            elif mag < -cap_s:
                mag = -cap_s
            ux, uy = dx / dist, dy / dist
            force[a][0] += ux * mag
            force[a][1] += uy * mag
            force[b][0] -= ux * mag
            force[b][1] -= uy * mag
        # weak seed-neighbour cohesion (layout only, never drawn): consecutive
        # nodes on the global Hilbert curve stay near each other so separate
        # components remain one packed mass instead of drifting into lobes.
        for a_c, b_c in zip(global_order, global_order[1:], strict=False):
            ax_c, ay_c = pos[a_c]
            bx_c, by_c = pos[b_c]
            dx_c = bx_c - ax_c
            dy_c = by_c - ay_c
            dist_c = math.hypot(dx_c, dy_c)
            if dist_c < 1e-6:
                continue
            is_boundary = (a_c, b_c) in boundary_pairs
            mag_c = (dist_c - c_s) * (0.055 if is_boundary else 0.012)
            cap_c = 12.0 if is_boundary else 5.0
            if mag_c > cap_c:
                mag_c = cap_c
            elif mag_c < -cap_c:
                mag_c = -cap_c
            ux_c, uy_c = dx_c / dist_c, dy_c / dist_c
            force[a_c][0] += ux_c * mag_c
            force[a_c][1] += uy_c * mag_c
            force[b_c][0] -= ux_c * mag_c
            force[b_c][1] -= uy_c * mag_c
        # collision repulsion via spatial grid (only when too close);
        # on large graphs run it every 3rd iteration (+ the final stretch)
        # to keep the relaxation fast - springs dominate in between.
        do_collide = (n <= 2500) or (it % 3 == 0) or (it >= relax_iters - 8)
        grid_r: dict[tuple[int, int], list[str]] = defaultdict(list)
        for pid in ids if do_collide else []:
            grid_r[_bin_key(pos[pid][0], pos[pid][1], cell_r)].append(pid)
        for pid in ids if do_collide else []:
            cx_r, cy_r = _bin_key(pos[pid][0], pos[pid][1], cell_r)
            px_r, py_r = pos[pid]
            for gx in range(cx_r - 1, cx_r + 2):
                for gy in range(cy_r - 1, cy_r + 2):
                    for other in grid_r.get((gx, gy), []):
                        if other <= pid:
                            continue
                        ox_r, oy_r = pos[other]
                        dx = px_r - ox_r
                        dy = py_r - oy_r
                        need = sep[pid] + sep[other]
                        lim = need * 2.4
                        d2 = dx * dx + dy * dy
                        if d2 >= lim * lim:
                            continue
                        dist = math.sqrt(d2)
                        if dist < 1e-6:
                            ang = _hash01(pid + other, "collide-zero") * math.pi * 2.0
                            dx, dy, dist = math.cos(ang), math.sin(ang), 1.0
                        ux, uy = dx / dist, dy / dist
                        if dist < need:
                            mag_r = (need - dist) * 0.45 + 2.0
                        else:
                            # breathing room: gentle long-range repulsion so
                            # clusters keep empty space between them (reference)
                            mag_r = (need * 2.4 - dist) * 0.05
                        force[pid][0] += ux * mag_r
                        force[pid][1] += uy * mag_r
                        force[other][0] -= ux * mag_r
                        force[other][1] -= uy * mag_r
        temp = max(1.5, 20.0 * (1.0 - it / max(1, relax_iters)))
        for pid in ids:
            fx, fy = force[pid]
            disp = math.hypot(fx, fy)
            if disp < 1e-9:
                continue
            step_r = min(disp, temp)
            pos[pid][0] += fx / disp * step_r
            pos[pid][1] += fy / disp * step_r

    # --- final collision guarantee: no overlapping node circles --------------
    final_iters = 100 if n <= 2500 else 70
    for _ in range(final_iters):
        grid_f: dict[tuple[int, int], list[str]] = defaultdict(list)
        for pid in ids:
            grid_f[_bin_key(pos[pid][0], pos[pid][1], cell_r)].append(pid)
        moved_f = False
        for pid in ids:
            cx_f, cy_f = _bin_key(pos[pid][0], pos[pid][1], cell_r)
            px_f, py_f = pos[pid]
            for gx in range(cx_f - 1, cx_f + 2):
                for gy in range(cy_f - 1, cy_f + 2):
                    for other in grid_f.get((gx, gy), []):
                        if other <= pid:
                            continue
                        ox_f, oy_f = pos[other]
                        dx = px_f - ox_f
                        dy = py_f - oy_f
                        need = sep[pid] + sep[other]
                        d2 = dx * dx + dy * dy
                        if d2 >= need * need:
                            continue
                        dist = math.sqrt(d2)
                        if dist < 1e-6:
                            ang = _hash01(pid + other, "final-zero") * math.pi * 2.0
                            dx, dy, dist = math.cos(ang), math.sin(ang), 1.0
                        push_f = (need - dist) / 2.0 + 0.6
                        ux, uy = dx / dist, dy / dist
                        pos[pid][0] = px_f + ux * push_f
                        pos[pid][1] = py_f + uy * push_f
                        pos[other][0] = ox_f - ux * push_f
                        pos[other][1] = oy_f - uy * push_f
                        px_f, py_f = pos[pid]
                        moved_f = True
        if not moved_f:
            break

    positions = {pid: (pos[pid][0], pos[pid][1]) for pid in ids}
    xs = [x for x, _ in positions.values()]
    ys = [y for _, y in positions.values()]
    tx = -(min(xs) + max(xs)) / 2.0
    ty = -(min(ys) + max(ys)) / 2.0
    positions = {pid: (x + tx, y + ty) for pid, (x, y) in positions.items()}
    pad = 52.0
    xs = [x for x, _ in positions.values()]
    ys = [y for _, y in positions.values()]
    bounds = LayoutBounds(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

    cluster_meta = []
    for key in sorted(set(cluster_of.values())):
        klist = [pid for pid in ids if cluster_of.get(pid) == key]
        if not klist:
            continue
        pxs = [positions[p][0] for p in klist]
        pys = [positions[p][1] for p in klist]
        cluster_meta.append(
            {
                "id": key,
                "label": key if key != "__root__" else "(root)",
                "x": round(sum(pxs) / len(pxs), 2),
                "y": round(sum(pys) / len(pys), 2),
                "count": len(klist),
                "peripheral": key == "__modules__",
            }
        )

    return Layout(
        positions=positions,
        radii=radii,
        degrees=dict(degree),
        bounds=bounds,
        cluster_of=cluster_of,
        clusters=tuple(cluster_meta),
        peripheral=frozenset(),
        links=link_pairs_sorted,
    )


def layout_distribution_metrics(
    layout: Layout, *, grid: int = 10, label_scale: float = 1.0
) -> dict:
    """Measure spatial distribution on a `grid`x`grid` canvas. NOT a perfection target.

    canvas + occupied-cells + max/avg density + density variation + nearest-
    neighbour min/median + node overlaps + label collisions + node/edge counts.
    Honest: not requiring 100% grid occupancy; not perfectly uniform.
    """
    pos = list(layout.positions.values())
    n = len(pos)
    if n == 0:
        return {"n_nodes": 0}
    xs = [p[0] for p in pos]
    ys = [p[1] for p in pos]
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    b = layout.bounds
    canvas_w = max(1.0, b.max_x - b.min_x)
    canvas_h = max(1.0, b.max_y - b.min_y)
    footprint_w = maxx - minx
    footprint_h = maxy - miny
    usable_w = canvas_w
    usable_h = canvas_h

    cells = [0] * (grid * grid)
    occ_min_x = minx
    occ_min_y = miny
    occ_w = max(1.0, footprint_w)
    occ_h = max(1.0, footprint_h)
    for x, y in pos:
        cx = min(grid - 1, max(0, int((x - occ_min_x) / occ_w * grid)))
        cy = min(grid - 1, max(0, int((y - occ_min_y) / occ_h * grid)))
        cells[cy * grid + cx] += 1
    occupied = sum(1 for c in cells if c > 0)
    densities = cells
    max_density = max(densities)
    avg_density = n / (grid * grid)
    occupied_avg = (sum(c for c in cells if c > 0) / occupied) if occupied else 0.0
    var = sum((c - avg_density) ** 2 for c in cells) / (grid * grid)
    # horizontal + vertical distribution
    hx = [0] * grid
    hy = [0] * grid
    for x, y in pos:
        hx[min(grid - 1, max(0, int((x - occ_min_x) / occ_w * grid)))] += 1
        hy[min(grid - 1, max(0, int((y - occ_min_y) / occ_h * grid)))] += 1

    # nearest neighbour (O(N^2) cap; honest sampling for huge N)
    nearest = []
    sample = pos if n <= 2000 else pos[:2000]
    for i, (x, y) in enumerate(sample):
        best = float("inf")
        for j, (ox, oy) in enumerate(sample):
            if i == j:
                continue
            d = math.hypot(x - ox, y - oy)
            if d < best:
                best = d
        if best != float("inf"):
            nearest.append(best)
    nearest.sort()
    min_nn = nearest[0] if nearest else 0.0
    median_nn = nearest[len(nearest) // 2] if nearest else 0.0

    # node overlaps (pairwise on sample; honest)
    overlaps = 0
    m = len(sample)
    for i in range(m):
        for j in range(i + 1, m):
            if math.hypot(sample[i][0] - sample[j][0], sample[i][1] - sample[j][1]) < 12.0:
                overlaps += 1
    # label-collision proxy: pairs closer than ~label room on sample
    label_collisions = 0
    for i in range(m):
        for j in range(i + 1, m):
            if math.hypot(sample[i][0] - sample[j][0], sample[i][1] - sample[j][1]) < (
                26.0 * label_scale
            ):
                label_collisions += 1

    cx = (minx + maxx) / 2
    cy = (miny + maxy) / 2
    rads = [math.hypot(x - cx, y - cy) for x, y in pos]
    mean_r = sum(rads) / n
    rvar = sum((r - mean_r) ** 2 for r in rads) / n
    radial_cv = (math.sqrt(rvar) / mean_r) if mean_r else 0.0
    on_ring = sum(1 for r in rads if abs(r - mean_r) < mean_r * 0.1) / n if mean_r else 0.0

    return {
        "n_nodes": n,
        "canvas_w": round(canvas_w, 1),
        "canvas_h": round(canvas_h, 1),
        "usable_w": round(usable_w, 1),
        "usable_h": round(usable_h, 1),
        "footprint_w": round(footprint_w, 1),
        "footprint_h": round(footprint_h, 1),
        "footprint_frac_of_canvas": round(
            min(1.0, (footprint_w * footprint_h) / (usable_w * usable_h)), 3
        ),
        "grid": grid,
        "occupied_cells": occupied,
        "occupied_frac": round(occupied / (grid * grid), 3),
        "max_cell_density": max_density,
        "avg_cell_density": round(avg_density, 3),
        "avg_density_occupied": round(occupied_avg, 3),
        "density_variation": round(math.sqrt(var), 3),
        "max_over_avg_density": round(max_density / avg_density, 3) if avg_density else None,
        "hx_minmax": [min(hx), max(hx)],
        "hy_minmax": [min(hy), max(hy)],
        "min_nearest_neighbour": round(min_nn, 2),
        "median_nearest_neighbour": round(median_nn, 2),
        "node_overlaps": overlaps,
        "label_collision_proxy": label_collisions,
        "aspect_wh": round(footprint_w / footprint_h, 3) if footprint_h else None,
        "radial_CV": round(radial_cv, 3),
        "frac_on_ring": round(on_ring, 3),
    }
