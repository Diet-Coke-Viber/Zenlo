"""Standalone viewer template.

Self-contained, offline, no remote assets. Restrictive CSP. Labels are inserted
with textContent; embedded JSON escapes angle brackets. ONE inline <script>.

**Fully STATIC — no animation whatsoever.**

Presentation layer only: graph data, node kinds, edge kinds, provenance, and
authoritative store are unchanged. Two visual styles share the same data:

- **Neural Map** (default, ``connectome``): a radial map. The core node sits in the
  exact centre, parent nodes branch out from it in every direction, and each
  parent fans its children out around itself. Nothing overlaps; the four tiers
  (core / parent / sub-parent / child) have clearly separated colours.
- **Classic Graph**: original straight-line circular layout (preserved).

No invented nodes/edges/metrics; cluster anchors are virtual, not graph nodes.
"""

from __future__ import annotations

HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; font-src 'none'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<title>${title} - ZENLO project map</title>
<style>
/* ZENLO Neural Network — static, self-contained, offline, no external assets. */
:root {
  --bg: #010507; --bg-2: #02090d;
  --panel: rgba(3, 14, 20, 0.78); --panel-solid: #030b10; --panel-2: rgba(6, 20, 28, 0.90);
  --border: rgba(53, 224, 255, 0.18); --border-strong: rgba(53, 224, 255, 0.40);
  --text: #dff6ff; --muted: #7fa3b5; --faint: #456b7a;
  --accent: #22d8f5; --accent-2: #ff7b1c; --hi: #ffffff; --focus: #ffb03a;
  --glow-node: rgba(34, 216, 245, 0.45);
  --tier0: #ffc933; --tier1: #19d3ff; --tier2: #b57bff; --tier3: #45f08a;
  --file: #2fd8ff; --class: #b18cff; --function: #2ee6b8; --method: #8dff9e; --module: #ff9a3c;
  --requirement: #ff8f6b; --decision: #ffd479; --constraint: #ff5f9e; --task: #7dd8ff; --verification: #b6f36b;
  --e-contains: rgba(80, 210, 240, 0.50); --e-defines: rgba(95, 224, 170, 0.50);
  --e-imports: rgba(255, 154, 60, 0.70); --e-imports-symbol: rgba(255, 95, 158, 0.70);
  --radius: 10px; --sans: ui-sans-serif, system-ui, "Segoe UI", Roboto, sans-serif; --mono: ui-monospace, SFMono-Regular, Consolas, monospace;
}
* { box-sizing: border-box; }
.details-legend[data-style="connectome"] .kind-key { display: none; }
.details-legend:not([data-style="connectome"]) .tier-key { display: none; }
html, body { margin: 0; height: 100%; background: var(--bg); color: var(--text); font-family: var(--sans); overflow-x: clip; }
body { display: flex; flex-direction: column; height: 100%; }
::selection { background: rgba(111, 180, 255, 0.30); }
* { scrollbar-color: var(--border-strong) transparent; scrollbar-width: thin; }
.topbar { display: flex; align-items: center; gap: 14px; padding: 10px 16px; background: linear-gradient(180deg, #04141c, var(--panel-solid)); border-bottom: 1px solid var(--border-strong); box-shadow: 0 1px 16px rgba(34,216,245,.14), inset 0 -1px 0 rgba(255,123,28,.18); z-index: 3; }
.brand { display: flex; align-items: center; gap: 10px; min-width: 0; }
.logo { width: 30px; height: 30px; flex: 0 0 auto; border-radius: 22%; background: #1E1B4B; box-shadow: 0 0 10px rgba(34,216,245,.35); }
h1 { margin: 0; font-size: 15px; letter-spacing: .28em; text-transform: uppercase; color: var(--accent); text-shadow: 0 0 10px rgba(34,216,245,.45); overflow-wrap: break-word; min-width: 0; }
.brand p { margin: 1px 0 0; color: var(--muted); font-size: 11px; letter-spacing: .03em; }
.search { display: flex; align-items: center; gap: 8px; flex: 1; max-width: 520px; min-width: 0; }
.search label { color: var(--muted); font-size: 12px; }
.search input { width: 100%; min-width: 110px; padding: 8px 11px; color: var(--text); background: var(--bg-2); border: 1px solid var(--border); outline: none; clip-path: polygon(8px 0, 100% 0, 100% calc(100% - 8px), calc(100% - 8px) 100%, 0 100%, 0 8px); }
.search input:focus-visible { border-color: var(--accent); box-shadow: 0 0 0 2px rgba(34, 216, 245, .28), 0 0 14px rgba(34,216,245,.25); }
#search-count { color: var(--muted); font-size: 12px; white-space: nowrap; min-width: 72px; font-variant-numeric: tabular-nums; }
.controls { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.controls button, .controls select { min-width: 34px; height: 34px; padding: 0 10px; color: var(--text); background: var(--panel-2); border: 1px solid var(--border); cursor: pointer; font-size: 11px; font-family: var(--mono); text-transform: uppercase; letter-spacing: .08em; clip-path: polygon(7px 0, 100% 0, calc(100% - 7px) 100%, 0 100%); }
.controls button:hover, .controls select:hover { border-color: var(--accent); background: rgba(8, 34, 46, .95); box-shadow: 0 0 10px rgba(34,216,245,.25); }
.controls button:focus-visible, .controls select:focus-visible { outline: 2px solid var(--focus); outline-offset: 1px; }
.controls select { padding-right: 8px; }
main { position: relative; display: grid; grid-template-columns: 1fr 360px; min-height: 0; flex: 1; }
.canvas-wrap { position: relative; min-height: 0; overflow: hidden; }
canvas { display: block; width: 100%; height: 100%; touch-action: none; cursor: grab; outline: none; position: relative; z-index: 1; }
canvas.dragging { cursor: grabbing; }
canvas:focus-visible { box-shadow: inset 0 0 0 2px var(--accent); }
.canvas-wrap::before { content: ""; position: absolute; inset: 0; pointer-events: none; z-index: 0; background: radial-gradient(ellipse 120% 120% at 50% 50%, transparent 60%, rgba(0,0,0,.30) 100%); }
.canvas-wrap::after { content: ""; position: absolute; inset: 0; pointer-events: none; z-index: 2; background: repeating-linear-gradient(to bottom, rgba(120,230,255,.018) 0, rgba(120,230,255,.018) 1px, transparent 1px, transparent 4px); }
.legend, .clusters { position: absolute; z-index: 2; display: flex; flex-wrap: wrap; gap: 6px 12px; padding: 9px 11px; background: var(--panel); border: 1px solid var(--border-strong); clip-path: polygon(10px 0, 100% 0, 100% calc(100% - 10px), calc(100% - 10px) 100%, 0 100%, 0 10px); box-shadow: 0 0 16px rgba(34,216,245,.12); backdrop-filter: blur(8px); font-size: 11px; color: var(--muted); max-width: calc(100% - 28px); }
.legend { left: 14px; bottom: 14px; }
.clusters { left: 14px; top: 14px; max-height: 40%; overflow: auto; }
.legend span, .clusters button { display: inline-flex; align-items: center; gap: 5px; }
.clusters h3 { margin: 0; width: 100%; font-size: 11px; color: var(--faint); }
.clusters button { color: var(--muted); background: transparent; border: 1px solid var(--border); border-radius: 7px; padding: 3px 8px; cursor: pointer; font-size: 11px; font-family: var(--sans); }
.clusters button:hover { border-color: var(--accent); color: var(--text); }
.clusters button:focus-visible { outline: 2px solid var(--focus); outline-offset: 1px; }
.clusters button[aria-pressed="true"] { border-color: var(--accent-2); color: var(--accent-2); }
.clusters .cl-name { overflow-wrap: anywhere; } .clusters .cl-count { color: var(--faint); font-variant-numeric: tabular-nums; }
.dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex: 0 0 auto; }
.legend h3 { margin: 0; width: 100%; font-size: 11px; color: var(--faint); }
.edge-key { display: inline-block; width: 18px; height: 0; border-top: 2px solid var(--muted); }
.edge-key.imports { border-top-color: var(--e-imports); } .edge-key.contains { border-top-color: var(--e-contains); }
.edge-key.defines { border-top-color: var(--e-defines); } .edge-key.symbol { border-top-color: var(--e-imports-symbol); }
.edge-key.memory { border-top-color: #ffd479; border-top-style: dashed; }
.edge-key.project { border-top-color: #8fb4dd; border-top-style: dashed; }
.edge-key.weak { border-top-style: dashed; }
.dot.memory { border-radius: 2px; transform: rotate(45deg); }
.dot.hub { background: transparent; border: 1px dashed rgba(255,255,255,.7); }
.empty { position: absolute; inset: 0; display: grid; place-items: center; color: var(--muted); font-size: 14px; pointer-events: none; z-index: 2; }
.empty[hidden] { display: none; }
.details { min-height: 0; display: flex; flex-direction: column; overflow: hidden; background: linear-gradient(180deg, rgba(4,20,28,.92), var(--panel)); border-left: 1px solid var(--border-strong); box-shadow: inset 1px 0 0 rgba(255,123,28,.12); backdrop-filter: blur(8px); }
.details-scroll { flex: 0 0 70%; min-height: 0; overflow: auto; padding: 16px; }
.details-legend { flex: 0 0 30%; min-height: 0; overflow: auto; border-top: 1px solid var(--border-strong); padding: 12px 16px; background: rgba(2,10,15,.92); }
.details-legend h3 { margin: 0 0 8px; font-size: 11px; color: var(--accent); font-family: var(--mono); letter-spacing: .14em; text-transform: uppercase; }
.details-legend span { display: inline-flex; align-items: center; gap: 5px; margin: 0 10px 6px 0; font-size: 11px; color: var(--muted); }
.details h2 { margin: 0 0 12px; font-size: 12px; color: var(--muted); } .details h3 { margin: 8px 0 10px; font-size: 16px; overflow-wrap: anywhere; }
.details h4 { margin: 18px 0 8px; font-size: 11px; color: var(--muted); }
.badge { display: inline-block; padding: 2px 8px; background: rgba(34,216,245,.12); border: 1px solid var(--border-strong); color: var(--accent); font-size: 11px; font-family: var(--mono); text-transform: uppercase; letter-spacing: .08em; clip-path: polygon(6px 0, 100% 0, calc(100% - 6px) 100%, 0 100%); }
.muted { color: var(--muted); } .facts { color: var(--faint); font-size: 12px; margin: 6px 0 0; font-variant-numeric: tabular-nums; }
dl { display: grid; grid-template-columns: 96px 1fr; gap: 6px 10px; margin: 0; font-size: 12px; } dt { color: var(--muted); } dd { margin: 0; overflow-wrap: anywhere; }
pre { margin: 0; padding: 10px; max-height: 190px; overflow: auto; background: var(--bg-2); border: 1px solid var(--border); border-radius: 8px; color: #b9c9db; font: 11px/1.45 var(--mono); white-space: pre-wrap; overflow-wrap: anywhere; }
.links { display: flex; flex-direction: column; gap: 6px; }
.link { display: block; width: 100%; padding: 7px 9px; text-align: left; color: var(--text); background: rgba(10,17,25,.9); border: 1px solid var(--border); border-radius: 7px; cursor: pointer; font-size: 12px; overflow-wrap: anywhere; font-family: var(--sans); }
.link:hover { border-color: var(--accent); background: rgba(16,27,40,.95); } .link:focus-visible { outline: 2px solid var(--focus); outline-offset: 1px; }
.link .kind { color: var(--muted); font-size: 10px; margin-right: 5px; }
footer { display: flex; justify-content: space-between; gap: 12px; padding: 7px 14px; border-top: 1px solid var(--border-strong); background: linear-gradient(0deg, #04141c, var(--panel-solid)); color: var(--muted); font-size: 11px; font-family: var(--mono); letter-spacing: .05em; flex-wrap: wrap; }
footer #status { font-variant-numeric: tabular-nums; }
@media (max-width: 820px) { main { grid-template-columns: 1fr; } .details { position: absolute; right: 0; bottom: 0; width: min(360px,100%); max-height: 50%; border-left: 1px solid var(--border); border-top: 1px solid var(--border); box-shadow: 0 -10px 30px rgba(0,0,0,.4); z-index: 4; } .search label { display: none; } #search-count { display: none; } .clusters { display: none; } }
/* static only. */
</style>
</head>
<body>
<header class="topbar">
  <div class="brand"><img class="logo" id="brand-logo" alt="ZENLO logo" src="data:image/png;base64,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"><div><h1>${title}</h1><p>ZENLO project map &middot; neural network</p></div></div>
  <div class="search">
    <label for="search">Search</label>
    <input id="search" type="search" placeholder="Find a file, class, function, or module" autocomplete="off" spellcheck="false" aria-describedby="search-count">
    <span id="search-count" aria-live="polite"></span>
  </div>
  <div class="controls" role="group" aria-label="View controls">
    <label class="muted" for="view-style" style="font-size:11px">Style</label>
    <select id="view-style" aria-label="Visualization style">
      <option value="connectome" selected>Neural Map</option>
      <option value="classic">Classic Graph</option>
    </select>
    <button id="zoom-out" type="button" title="Zoom out" aria-label="Zoom out">-</button>
    <button id="zoom-in" type="button" title="Zoom in" aria-label="Zoom in">+</button>
    <button id="cross-links" type="button" title="Show all cross-file and memory links (imports, calls, memory)" aria-label="Show all cross-file and memory links" aria-pressed="false">Links</button>
    <button id="neighbors-only" type="button" title="Show neighbors only: hide everything except the selected node and its direct neighbors" aria-label="Show neighbors only" aria-pressed="false">Neighbors only</button>
    <button id="fit" type="button" title="Fit graph" aria-label="Fit graph">Fit</button>
    <button id="reset" type="button" title="Reset view" aria-label="Reset view">Reset</button>
  </div>
</header>
<main>
  <section class="canvas-wrap">
    <canvas id="graph" tabindex="0" aria-label="Interactive project graph"></canvas>
    <div class="empty" id="empty-state" hidden>No graph data. Run the scan command first.</div>
    <div class="clusters" id="cluster-panel" aria-label="Clusters" hidden><h3>Regions (click to focus, again to clear)</h3></div>
  </section>
  <aside id="details" class="details">
    <div class="details-scroll">
    <h2 id="detail-title">Details</h2>
    <div id="details-empty" class="muted">Select a node to inspect its source location, relationships, and provenance.<br><span style="font-size:11px">Tip: <b>Links</b> shows cross-file and memory links; hover a node to see only its own.</span></div>
    <div id="details-body" hidden>
      <span id="detail-kind" class="badge"></span><h3 id="detail-label"></h3><p class="facts" id="detail-facts"></p>
      <dl>
        <dt>Public ID</dt><dd id="detail-id"></dd>
        <dt>File</dt><dd id="detail-file"></dd>
        <dt>Module</dt><dd id="detail-module"></dd>
        <dt>Lines</dt><dd id="detail-lines"></dd>
        <dt>Extractor</dt><dd id="detail-extractor"></dd>
        <dt>Provenance</dt><dd id="detail-provenance"></dd>
        <dt>Incoming</dt><dd id="detail-in"></dd>
        <dt>Outgoing</dt><dd id="detail-out"></dd>
      </dl>
      <h4>File state</h4><div id="detail-file-state" class="muted"></div>
      <h4>Uses</h4><div id="detail-uses" class="links"></div>
      <h4>Used by</h4><div id="detail-used-by" class="links"></div>
      <h4>Detected tests</h4><div id="detail-tests" class="links"></div>
      <h4>Notes</h4><div id="detail-notes" class="links"></div>
      <h4>Metadata</h4><pre id="detail-metadata"></pre><h4>Relationships</h4><div id="detail-links" class="links"></div>
    </div>
    </div>
    <div class="details-legend" id="legend" data-style="connectome" aria-label="Legend">
      <h3>Legend</h3>
      <span class="tier-key"><i class="dot" style="background:var(--tier0)"></i>core (centre)</span>
      <span class="tier-key"><i class="dot" style="background:var(--tier1)"></i>parent</span>
      <span class="tier-key"><i class="dot" style="background:var(--tier2)"></i>sub-parent</span>
      <span class="tier-key"><i class="dot" style="background:var(--tier3)"></i>child</span>
      <span class="tier-key"><i class="dot hub"></i>god node (hub)</span>
      <span class="kind-key"><i class="dot" style="background:var(--file)"></i>file</span>
      <span class="kind-key"><i class="dot" style="background:var(--module)"></i>module</span>
      <span class="kind-key"><i class="dot" style="background:var(--class)"></i>class</span>
      <span class="kind-key"><i class="dot" style="background:var(--function)"></i>function</span>
      <span class="kind-key"><i class="dot" style="background:var(--method)"></i>method</span>
      <span><i class="edge-key contains"></i>contains</span>
      <span><i class="edge-key defines"></i>defines_module</span>
      <span><i class="edge-key imports"></i>imports</span>
      <span><i class="edge-key symbol"></i>imports_symbol</span>
      <span><i class="dot memory" style="background:var(--requirement)"></i>requirement</span>
      <span><i class="dot memory" style="background:var(--decision)"></i>decision</span>
      <span><i class="dot memory" style="background:var(--constraint)"></i>constraint</span>
      <span><i class="dot memory" style="background:var(--task)"></i>task</span>
      <span><i class="dot memory" style="background:var(--verification)"></i>verification</span>
      <span><i class="edge-key memory"></i>memory link</span>
      <span><i class="edge-key project"></i>project link</span>
      <span><i class="edge-key weak"></i>dashed: name-matched or unresolved call</span>
    </div>
  </aside>
</main>
<footer><span id="status">Loading graph</span><span>Runs offline. No network access.</span></footer>
<script id="zenlo-data" type="application/json">${data}</script>
<script>
(function () {
  "use strict";
  var payload = JSON.parse(document.getElementById("zenlo-data").textContent);
  var brandLogo = document.getElementById("brand-logo");
  if (brandLogo && payload.project_logo) { brandLogo.src = payload.project_logo; brandLogo.alt = "Project logo"; }
  var canvas = document.getElementById("graph");
  var ctx = canvas.getContext("2d");
  var detailsEmpty = document.getElementById("details-empty");
  var detailsBody = document.getElementById("details-body");
  var detailTitle = document.getElementById("detail-title");
  var detailKind = document.getElementById("detail-kind");
  var detailLabel = document.getElementById("detail-label");
  var detailId = document.getElementById("detail-id");
  var detailFile = document.getElementById("detail-file");
  var detailModule = document.getElementById("detail-module");
  var detailLines = document.getElementById("detail-lines");
  var detailExtractor = document.getElementById("detail-extractor");
  var detailProvenance = document.getElementById("detail-provenance");
  var detailFacts = document.getElementById("detail-facts");
  var detailIn = document.getElementById("detail-in");
  var detailOut = document.getElementById("detail-out");
  var detailMetadata = document.getElementById("detail-metadata");
  var detailLinks = document.getElementById("detail-links");
  var detailFileState = document.getElementById("detail-file-state");
  var detailUses = document.getElementById("detail-uses");
  var detailUsedBy = document.getElementById("detail-used-by");
  var detailTests = document.getElementById("detail-tests");
  var detailNotes = document.getElementById("detail-notes");
  var searchInput = document.getElementById("search");
  var searchCount = document.getElementById("search-count");
  var status = document.getElementById("status");
  var emptyState = document.getElementById("empty-state");
  var viewStyle = document.getElementById("view-style");
  var clusterPanel = document.getElementById("cluster-panel");
  var legendEl = document.getElementById("legend");
  var clusters = payload.clusters || [];

  var MEMORY_KINDS = { requirement: 1, decision: 1, constraint: 1, task: 1, verification: 1 };
  var COLORS = { file: "#2fd8ff", module: "#ff9a3c", "class": "#b18cff", function: "#2ee6b8", method: "#8dff9e", requirement: "#ff8f6b", decision: "#ffd479", constraint: "#ff5f9e", task: "#7dd8ff", verification: "#b6f36b" };
  var EDGE_COLORS = { contains: "rgba(80,210,240,0.55)", defines_module: "rgba(95,198,150,0.55)", imports: "rgba(244,184,96,0.75)", imports_symbol: "rgba(233,116,166,0.75)", requirement_parent: "rgba(255,143,107,0.80)", requirement_related: "rgba(255,143,107,0.60)", requirement_implemented_by: "rgba(255,143,107,0.70)", requirement_verified_by: "rgba(182,243,107,0.80)", decision_affects: "rgba(255,212,121,0.70)", decision_supersedes: "rgba(255,212,121,0.60)", constraint_applies_to: "rgba(255,111,156,0.70)", task_implements: "rgba(141,211,255,0.70)", task_requires: "rgba(141,211,255,0.60)", verification_checks: "rgba(182,243,107,0.75)", verification_evidence: "rgba(182,243,107,0.65)", memory_references_code: "rgba(255,212,121,0.70)", calls: "rgba(150,200,255,0.55)", references: "rgba(150,170,190,0.50)", inherits: "rgba(150,170,190,0.50)" };
  var TIER_COLORS = ["#ffc933", "#19d3ff", "#b57bff", "#45f08a"];
  var TIER_EDGE = ["rgba(255,201,51,0.75)", "rgba(25,211,255,0.62)", "rgba(181,123,255,0.55)", "rgba(69,240,138,0.50)"];
  var KIND_ORDER = { module: 0, file: 1, requirement: 1, decision: 1, constraint: 1, task: 1, verification: 1, "class": 2, function: 3, method: 4 };
  var KIND_WEIGHT = { module: 7, file: 11, requirement: 12, decision: 11, constraint: 11, task: 10, verification: 9, "class": 8, function: 6, method: 5 };
  var LEVEL_MIN = { cluster: 0.28, file: 0.55, symbol: 0.9 };

  var nodes = payload.nodes || [];
  var nodeById = new Map(); nodes.forEach(function (n) { nodeById.set(n.id, n); });
  var edges = (payload.edges || []).map(function (e) { return { source: e.source, target: e.target, kind: e.kind, line: e.line, column: e.column, metadata: e.metadata || {}, s: nodeById.get(e.source), t: nodeById.get(e.target) }; }).filter(function (e) { return e.s && e.t; });
  var adjacency = new Map();
  function addAdjacency(id, edge) { if (!adjacency.has(id)) { adjacency.set(id, []); } adjacency.get(id).push(edge); }
  edges.forEach(function (e) { addAdjacency(e.source, e); addAdjacency(e.target, e); });
  // Visual-only project links between disconnected components (layout
  // connectors, NOT scanned relationships; excluded from adjacency/focus).
  var links = (payload.links || []).map(function (e) { return { source: e.source, target: e.target, s: nodeById.get(e.source), t: nodeById.get(e.target) }; }).filter(function (e) { return e.s && e.t; });

  var view = { x: 0, y: 0, scale: 1 };
  var dpr = window.devicePixelRatio || 1;
  var selectedId = null; var hoveredId = null; var matches = new Set(); var matchIndex = -1; var drag = null; var fitted = false; var userView = false;
  var showCrossLinks = false;
  var style = viewStyle.value === "classic" ? "classic" : "connectome"; var collapsed = new Set(); var focusClusterKey = null;
  var pos = new Map();

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function width() { return canvas.clientWidth; } function height() { return canvas.clientHeight; }
  function screenToWorld(px, py) { return { x: (px - view.x) / view.scale, y: (py - view.y) / view.scale }; }
  function worldToScreen(x, y) { return { x: x * view.scale + view.x, y: y * view.scale + view.y }; }

  function applyLayout() {
    pos.clear();
    var organic = style === "organic";
    var useV4 = style === "v4";
    var conn = style === "connectome";
    nodes.forEach(function (node) {
      var x = conn ? (node.cx == null ? node.x : node.cx) : (organic ? (node.nx == null ? node.x : node.nx) : (useV4 ? (node.v4x == null ? node.x : node.v4x) : node.x));
      var y = conn ? (node.cy == null ? node.y : node.cy) : (organic ? (node.ny == null ? node.y : node.ny) : (useV4 ? (node.v4y == null ? node.y : node.v4y) : node.y));
      var r = (conn || organic || useV4) ? (node.nr == null ? node.r : node.nr) : node.r;
      var hier = conn ? 1.0 : ((organic || useV4) ? 1.0 : (node.kind === "file" ? 1.18 : (node.kind === "method" ? 0.86 : 1.0)));
      pos.set(node.id, { x: x, y: y, r: r * hier, weight: KIND_WEIGHT[node.kind] || 6 });
    });
  }

  function activeBounds() { var b = (style === "connectome" && payload.connectome_bounds) ? payload.connectome_bounds : ((style === "organic" || style === "v4") && payload.organic_bounds ? payload.organic_bounds : (payload.bounds || { min_x: 0, min_y: 0, max_x: 1, max_y: 1 })); return { min_x: b.min_x, min_y: b.min_y, max_x: b.max_x, max_y: b.max_y }; }

  function resize() { dpr = window.devicePixelRatio || 1; var w = Math.max(1, width()); var h = Math.max(1, height()); canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); if (!fitted || !userView) { home(); } else { draw(); } }

  // expansive canvas; fit WHOLE network, not a circle; readable spacing
  function fit() { var b = activeBounds(); var w = width(); var h = height(); var bw = Math.max(1, b.max_x - b.min_x); var bh = Math.max(1, b.max_y - b.min_y); view.scale = clamp(Math.min((w - 64) / bw, (h - 64) / bh), 0.004, 2.0); view.x = w / 2 - ((b.min_x + b.max_x) / 2) * view.scale; view.y = h / 2 - ((b.min_y + b.max_y) / 2) * view.scale; fitted = true; draw(); }

  // vast-world home view: open zoomed into the middle of the map (not squeezed
  // to fit everything); the full network is reached by zooming out / Fit.
  function home() {
    var b = activeBounds(); var w = width(); var h = height();
    var bw = Math.max(1, b.max_x - b.min_x); var bh = Math.max(1, b.max_y - b.min_y);
    var fitScale = clamp(Math.min((w - 64) / bw, (h - 64) / bh), 0.004, 2.0);
    var cx = (b.min_x + b.max_x) / 2; var cy = (b.min_y + b.max_y) / 2; var core = null;
    for (var i = 0; i < nodes.length; i++) { if ((nodes[i].role === "core" || nodeTier(nodes[i]) === 0) && pos.has(nodes[i].id)) { core = nodes[i]; cx = pos.get(core.id).x; cy = pos.get(core.id).y; break; } }
    // Connectome: open on the whole map with the core in the exact middle, so the
    // branching into every direction is visible straight away.
    view.scale = style === "connectome" ? clamp(fitScale * 1.15, fitScale, 0.85) : clamp(fitScale * 3.4, fitScale, 0.85);
    view.x = w / 2 - cx * view.scale; view.y = h / 2 - cy * view.scale; fitted = true; draw();
  }

  function resetView() { selectedId = null; hoveredId = null; focus = null; collapsed.clear(); focusClusterKey = null; matches.clear(); matchIndex = -1; userView = false; renderDetails(); renderClusters(); home(); }

  function minZoom() { if (style !== "connectome") { return 0.004; } var b = activeBounds(); var bw = Math.max(1, b.max_x - b.min_x); var bh = Math.max(1, b.max_y - b.min_y); return clamp(Math.min((width() - 64) / bw, (height() - 64) / bh) * 0.7, 0.004, 0.5); }
  function zoomAt(factor, px, py) { var before = screenToWorld(px, py); var next = clamp(view.scale * factor, minZoom(), 10.0); if (Math.abs(next - view.scale) < 0.00001) { return; } userView = true; view.scale = next; view.x = px - before.x * view.scale; view.y = py - before.y * view.scale; scheduleDraw(); }

  function centerOn(node, targetScale) { if (!node) { return; } var p = pos.get(node.id) || { x: 0, y: 0 }; if (targetScale) { view.scale = clamp(targetScale, 0.004, 10.0); } userView = true; view.x = width() / 2 - p.x * view.scale; view.y = height() / 2 - p.y * view.scale; draw(); }

  // focus a region WITHOUT losing overall structure
  function focusRegion(key) {
    if (!key || focusClusterKey === key) { focusClusterKey = null; renderClusters(); draw(); return; }
    focusClusterKey = key;
    var cl = null; for (var i = 0; i < clusters.length; i++) { if (clusters[i] && clusters[i].id === key) { cl = clusters[i]; break; } }
    renderClusters();
    if (cl) { userView = true; view.scale = clamp(Math.min(view.scale * 1.4, 1.2), 0.004, 10.0); view.x = width() / 2 - (cl.x || 0) * view.scale; view.y = height() / 2 - (cl.y || 0) * view.scale; }
    draw();
  }

  function edgePoint(nodeP, otherP) { var dx = otherP.x - nodeP.x; var dy = otherP.y - nodeP.y; var len = Math.hypot(dx, dy) || 1; var pad = nodeP.r + 2 / view.scale; return { x: nodeP.x + (dx / len) * pad, y: nodeP.y + (dy / len) * pad, dx: dx / len, dy: dy / len }; }

  // smooth curved routing; reduce crossings; NOT through a center; no overlap
  function curvePoints(a, b, bend) { var dx = b.x - a.x; var dy = b.y - a.y; var len = Math.hypot(dx, dy) || 1; var mx = (a.x + b.x) / 2; var my = (a.y + b.y) / 2; var nx = -dy / len; var ny = dx / len; var k = clamp(len * 0.16, 8, 80) * (bend || 1); return { cx: mx + nx * k, cy: my + ny * k }; }

  function drawArrow(from, to, color, size) { var angle = Math.atan2(to.y - from.y, to.x - from.x); ctx.save(); ctx.translate(to.x, to.y); ctx.rotate(angle); ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(-size, -size * 0.55); ctx.lineTo(-size, size * 0.55); ctx.closePath(); ctx.fillStyle = color; ctx.fill(); ctx.restore(); }

  function isStructural(kind) { return kind === "contains" || kind === "defines_module" || kind === "requirement_parent"; }
  function isImport(kind) { return kind === "imports" || kind === "imports_symbol"; }

  function nodeTier(node) { return node.tier == null ? 3 : node.tier; }
  function nodeColor(node) {
    if (style === "connectome" && !isMemory(node)) { return TIER_COLORS[nodeTier(node)] || TIER_COLORS[3]; }
    return COLORS[node.kind] || "#bdc8d6";
  }
  function edgeColor(edge) {
    if (style === "connectome" && (edge.kind === "contains" || edge.kind === "defines_module" || edge.kind === "requirement_parent")) { return TIER_EDGE[nodeTier(edge.t)] || TIER_EDGE[3]; }
    return EDGE_COLORS[edge.kind] || "rgba(150,170,190,0.55)";
  }
  function smooth(z, a, b) { var t = clamp((z - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); }
  // Draw order is computed once per style (not on every frame): small nodes first,
  // so the core and parents always sit on top of their children.
  var orderCache = {};
  function getOrder() {
    if (!orderCache[style]) {
      var conn = style === "connectome";
      orderCache[style] = nodes.slice().sort(function (a, b) {
        var ka = conn ? -nodeTier(a) : (KIND_ORDER[a.kind] == null ? 9 : KIND_ORDER[a.kind]);
        var kb = conn ? -nodeTier(b) : (KIND_ORDER[b.kind] == null ? 9 : KIND_ORDER[b.kind]);
        if (ka !== kb) { return ka - kb; }
        return a.id < b.id ? -1 : (a.id > b.id ? 1 : 0);
      });
    }
    return orderCache[style];
  }
  // Frames are coalesced to one per animation frame while panning / zooming.
  var drawQueued = false;
  function scheduleDraw() { if (drawQueued) { return; } drawQueued = true; window.requestAnimationFrame(function () { drawQueued = false; draw(); }); }

  var neighborsOnly = false;
  function isDirectNeighbor(id) {
    if (id === selectedId) { return true; }
    var found = false;
    (adjacency.get(selectedId) || []).forEach(function (e) { if (e.source === id || e.target === id) { found = true; } });
    return found;
  }
  function nodeHidden(node) {
    if (neighborsOnly && selectedId && !isDirectNeighbor(node.id)) { return true; }
    if (collapsed.size) { var key = node.cluster || "__root__"; if (collapsed.has(key)) { return node.kind !== "file"; } }
    return false;
  }

  function edgeKey(edge) { return edge.source + "->" + edge.target + ":" + edge.kind + ":" + edge.line; }

  // Graph-wide contextual focus. Computed only on selection change, never on
  // every draw, and never by moving nodes or mutating stored colours.
  var focus = null;
  var STRUCTURAL_EDGES = { contains: 1, requirement_parent: 1, defines_module: 1 };
  var MEMORY_EDGES = {
    requirement_related: 1, requirement_implemented_by: 1, requirement_verified_by: 1,
    decision_affects: 1, decision_supersedes: 1, constraint_applies_to: 1,
    task_implements: 1, task_requires: 1, verification_checks: 1,
    verification_evidence: 1, memory_references_code: 1
  };
  function relationClass(kind) {
    if (STRUCTURAL_EDGES[kind]) { return "structural"; }
    if (MEMORY_EDGES[kind]) { return "memory"; }
    if (isImport(kind) || kind === "calls" || kind === "inherits" || kind === "implements" || kind === "tests") { return "dependency"; }
    return "weak";
  }
  function recomputeFocus() {
    if (!selectedId || !nodeById.has(selectedId)) { focus = null; return; }
    var nodeLevels = new Map(); nodeLevels.set(selectedId, 0);
    var edgeLevels = new Map();
    var queue = [{ id: selectedId, level: 0 }];
    var expanded = new Set([selectedId]);
    while (queue.length) {
      var current = queue.shift();
      if (current.level >= 2) { continue; }
      (adjacency.get(current.id) || []).forEach(function (e) {
        var other = e.source === current.id ? e.target : e.source;
        if (other === current.id || !nodeById.has(other)) { return; }
        var cls = relationClass(e.kind);
        // Every DIRECT neighbour lights up at level 1, whatever the edge kind
        // (imports included) - selection must glow like hover does.
        var lvl = current.level === 0 ? 1 : 2;
        var known = nodeLevels.get(other);
        if (known == null || lvl < known) {
          nodeLevels.set(other, lvl);
          if (lvl <= 1 && (cls === "structural" || cls === "memory") && !expanded.has(other)) { expanded.add(other); queue.push({ id: other, level: lvl }); }
        }
        var key = edgeKey(e);
        var prev = edgeLevels.get(key);
        var elvl = Math.min(lvl, nodeLevels.get(other));
        if (prev == null || elvl < prev) { edgeLevels.set(key, elvl); }
      });
    }
    focus = { nodes: nodeLevels, edges: edgeLevels };
  }
  // Read-only hook used by the offline browser harness to verify focus state.
  window.__zenloFocusSnapshot = function () {
    return focus ? { nodes: Array.from(focus.nodes.entries()), edges: Array.from(focus.edges.entries()) } : null;
  };
  function nodeEmphasis(node) {
    if (!focus) { return 1; }
    var lvl = focus.nodes.get(node.id);
    if (lvl === 0) { return 1.0; }
    if (lvl === 1) { return 1.0; }
    if (lvl === 2) { return 0.55; }
    return 0.035;
  }
  function edgeEmphasis(edge) {
    if (!focus) { return 1; }
    var lvl = focus.edges.get(edgeKey(edge));
    if (lvl === 0 || lvl === 1) { return 0.95; }
    if (lvl === 2) { return 0.5; }
    return 0.05;
  }

  function drawEdge(edge, highlighted, emphasis) {
    var sn = pos.get(edge.source); var tn = pos.get(edge.target); if (!sn || !tn) { return; }
    var a = edgePoint(sn, tn); var b = edgePoint(tn, sn); var color = edgeColor(edge);
    var curve = curvePoints(a, b, edge.kind === "contains" ? 0.55 : 1.0);
    ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.quadraticCurveTo(curve.cx, curve.cy, b.x, b.y);
    ctx.strokeStyle = color; ctx.lineWidth = ((highlighted ? 2.6 : (isImport(edge.kind) ? 1.7 : 1.35)) / view.scale);
    ctx.globalAlpha = highlighted ? Math.min(1, 0.95 * emphasis + 0.05) : (emphasis * (edge.kind === "contains" ? 0.9 : 0.75) * (isImport(edge.kind) ? 0.3 * smooth(view.scale, 0.15, 0.4) : 1));
    if (highlighted) { ctx.shadowColor = color; ctx.shadowBlur = 7 / view.scale; } else { ctx.shadowBlur = 0; }
    var weakLink = edge.metadata && (edge.metadata.link === "name-matched" || edge.metadata.link === "unresolved");
    if (weakLink) { ctx.setLineDash([6 / view.scale, 5 / view.scale]); }
    ctx.stroke(); ctx.setLineDash([]); ctx.shadowBlur = 0; ctx.globalAlpha = 1;
    if (isImport(edge.kind) && (highlighted || view.scale > 0.5)) { drawArrow(a, b, color, (highlighted ? 8 : 5) / view.scale); }
  }

  function truncate(s, n) { s = String(s); return s.length > n ? s.slice(0, n - 1) + "..." : s; }
  function labelText(node) { var text = node.label || node.id; if (text.length > 30) { text = text.slice(0, 27) + "..."; } return text; }

  // intelligent label management: zoom levels + priority + no-overlap culling
  function isMemory(node) { return !!(node && MEMORY_KINDS[node.kind]); }
  function isMemoryEdge(edge) { var k = edge.kind || ""; return k.indexOf("requirement") === 0 || k.indexOf("decision") === 0 || k.indexOf("constraint") === 0 || k.indexOf("task") === 0 || k.indexOf("verification") === 0 || k === "memory_references_code"; }
  function labelLevel(node) {
    var z = view.scale;
    if (node.id === selectedId || node.id === hoveredId || matches.has(node.id)) { return true; }
    if (isMemory(node)) { return z >= 0.18; }
    if (style === "organic" && node.peripheral) { return z >= LEVEL_MIN.file; }
    if (node.kind === "module") { return z >= 0.22; }
    if (node.kind === "file") { return z >= 0.22; }
    if (node.kind === "class") { return z >= 0.35; }
    if ((node.degree || 0) >= 6) { return z >= 0.45; }
    return z >= 0.85;
  }
  // Neural Map labels fade in smoothly with zoom (no hard on/off pops).
  function labelOpacity(node) {
    if (node.id === selectedId || node.id === hoveredId || matches.has(node.id)) { return 1; }
    if (style !== "connectome") { return labelLevel(node) ? 1 : 0; }
    var z = view.scale;
    if (isMemory(node)) { return smooth(z, 0.12, 0.26); }
    var t = nodeTier(node);
    if (t === 0) { return 1; }
    if (t === 1) { return smooth(z, 0.14, 0.2); }
    if (t === 2) { return smooth(z, 0.42, 0.7); }
    return smooth(z, 0.8, 1.1);
  }
  function nodePriority(node) { var base = KIND_WEIGHT[node.kind] || 6; var deg = node.degree || 0; return base + Math.min(8, deg * 0.5) + (node.id === selectedId ? 1000 : 0) + (matches.has(node.id) ? 500 : 0); }

  var _labelBoxes = [];
  function drawLabel(node, p, alpha) {
    var conn = style === "connectome";
    var size = conn ? [17, 13.5, 12, 11.5][nodeTier(node)] / view.scale : clamp(18 / view.scale, 10, 160);
    var x = p.x + p.r + 5 / view.scale;
    var y = p.y + 3.5 / view.scale;
    ctx.font = size + "px ui-sans-serif, system-ui, Segoe UI, sans-serif"; ctx.textBaseline = "middle";
    var text = labelText(node); var padding = 2.5 / view.scale; var measured = ctx.measureText(text).width;
    var box = { x: x - padding, y: y - size * 0.68 - padding, w: measured + padding * 2, h: size * 1.36 + padding * 2 };
    for (var i = 0; i < _labelBoxes.length; i++) { var b = _labelBoxes[i]; if (box.x < b.x + b.w && box.x + box.w > b.x && box.y < b.y + b.h && box.y + box.h > b.y) { return; } }
    _labelBoxes.push(box); ctx.globalAlpha = alpha; ctx.fillStyle = "rgba(2,7,11,0.86)"; ctx.fillRect(box.x, box.y, box.w, box.h); ctx.fillStyle = matches.has(node.id) ? "#ffe28a" : nodeColor(node); ctx.fillText(text, x, y); ctx.globalAlpha = 1;
  }

  // STATIC draw.
  function draw() {
    var w = width(); var h = height();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
    var bg = ctx.createLinearGradient(0, 0, 0, h); bg.addColorStop(0, "#07090b"); bg.addColorStop(1, "#030405"); ctx.fillStyle = bg; ctx.fillRect(0, 0, w, h);
    // graph paper (screen-space): fine ruling every 8px, a heavier line
    // every 10th (80px), all neutral and very faint so the map stays on top;
    // crosshair ticks on a coarse lattice plus viewfinder corner brackets.
    ctx.lineWidth = 1;
    var stepMin = 8, stepMaj = 80;
    ctx.strokeStyle = "rgba(215,225,230,0.045)";
    ctx.beginPath();
    for (var gx = 0; gx <= w; gx += stepMin) { if (gx % stepMaj === 0) { continue; } ctx.moveTo(gx + 0.5, 0); ctx.lineTo(gx + 0.5, h); }
    for (var gy = 0; gy <= h; gy += stepMin) { if (gy % stepMaj === 0) { continue; } ctx.moveTo(0, gy + 0.5); ctx.lineTo(w, gy + 0.5); }
    ctx.stroke();
    ctx.strokeStyle = "rgba(220,232,238,0.09)";
    ctx.beginPath();
    for (var gxm = 0; gxm <= w; gxm += stepMaj) { ctx.moveTo(gxm + 0.5, 0); ctx.lineTo(gxm + 0.5, h); }
    for (var gym = 0; gym <= h; gym += stepMaj) { ctx.moveTo(0, gym + 0.5); ctx.lineTo(w, gym + 0.5); }
    ctx.stroke();
    ctx.strokeStyle = "rgba(220,232,238,0.14)";
    ctx.beginPath();
    for (var tx = stepMaj * 5; tx < w; tx += stepMaj * 10) {
      for (var ty = stepMaj * 5; ty < h; ty += stepMaj * 10) {
        ctx.moveTo(tx - 4, ty + 0.5); ctx.lineTo(tx + 4, ty + 0.5);
        ctx.moveTo(tx + 0.5, ty - 4); ctx.lineTo(tx + 0.5, ty + 4);
      }
    }
    ctx.stroke();
    // viewfinder corner brackets
    var inset = 16, arm = 26;
    ctx.strokeStyle = "rgba(200,220,228,0.22)"; ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(inset, inset + arm); ctx.lineTo(inset, inset); ctx.lineTo(inset + arm, inset);
    ctx.moveTo(w - inset - arm, inset); ctx.lineTo(w - inset, inset); ctx.lineTo(w - inset, inset + arm);
    ctx.moveTo(inset, h - inset - arm); ctx.lineTo(inset, h - inset); ctx.lineTo(inset + arm, h - inset);
    ctx.moveTo(w - inset - arm, h - inset); ctx.lineTo(w - inset, h - inset); ctx.lineTo(w - inset, h - inset - arm);
    ctx.stroke();
    if (focus || focusClusterKey) { ctx.fillStyle = "rgba(2,4,8,0.38)"; ctx.fillRect(0, 0, w, h); }
    ctx.save(); ctx.translate(view.x, view.y); ctx.scale(view.scale, view.scale);

    var hoverEdges = new Set();
    if (hoveredId) { (adjacency.get(hoveredId) || []).forEach(function (e) { hoverEdges.add(edgeKey(e)); }); }
    var hasSelection = !!focus || !!focusClusterKey;

    // subtle region fields for clusters (not data; not rings around a center)
    if (style === "organic") {
      clusters.forEach(function (cl) { if (!cl || cl.peripheral) { return; } var dim = focusClusterKey && focusClusterKey !== cl.id; ctx.globalAlpha = dim ? 0.18 : 0.4; ctx.setLineDash([3 / view.scale, 7 / view.scale]); ctx.beginPath(); ctx.arc(cl.x || 0, cl.y || 0, (cl.radius || 120) * 0.9, 0, Math.PI * 2); ctx.strokeStyle = "rgba(111,180,255,0.10)"; ctx.lineWidth = 1 / view.scale; ctx.stroke(); ctx.setLineDash([]); ctx.globalAlpha = 1; });
    }

    // viewport in world coordinates: anything outside is skipped (fast at 10k+ nodes)
    var vm = 60 / view.scale;
    var vx0 = -view.x / view.scale - vm; var vy0 = -view.y / view.scale - vm;
    var vx1 = (w - view.x) / view.scale + vm; var vy1 = (h - view.y) / view.scale + vm;

    // project links: the "axons" that connect the core to every parent node
    if (style === "connectome") {
      links.forEach(function (link) {
        if (nodeHidden(link.s) || nodeHidden(link.t)) { return; }
        var pa = pos.get(link.s.id); var pb = pos.get(link.t.id); if (!pa || !pb) { return; }
        if (Math.max(pa.x, pb.x) < vx0 || Math.min(pa.x, pb.x) > vx1 || Math.max(pa.y, pb.y) < vy0 || Math.min(pa.y, pb.y) > vy1) { return; }
        var a = edgePoint(pa, pb); var b = edgePoint(pb, pa);
        var hot = hoveredId && (link.s.id === hoveredId || link.t.id === hoveredId);
        var dim = hasSelection && !hot && link.s.id !== selectedId && link.t.id !== selectedId;
        var len = Math.hypot(b.x - a.x, b.y - a.y) || 1;
        var bend = len * 0.07;
        ctx.beginPath(); ctx.moveTo(a.x, a.y);
        ctx.quadraticCurveTo((a.x + b.x) / 2 - (b.y - a.y) / len * bend, (a.y + b.y) / 2 + (b.x - a.x) / len * bend, b.x, b.y);
        ctx.strokeStyle = "rgba(25,211,255,0.9)";
        ctx.lineWidth = (hot ? 2.4 : 1.2) / view.scale;
        ctx.globalAlpha = dim ? 0.06 : (hot ? 0.95 : 0.26);
        ctx.stroke(); ctx.globalAlpha = 1;
      });
    }

    // edges; dim unrelated on selection; cross-region still visible
    edges.forEach(function (edge) {
      if (nodeHidden(edge.s) || nodeHidden(edge.t)) { return; }
      var ea = pos.get(edge.source); var eb = pos.get(edge.target);
      if (ea && eb && (Math.max(ea.x, eb.x) < vx0 || Math.min(ea.x, eb.x) > vx1 || Math.max(ea.y, eb.y) < vy0 || Math.min(ea.y, eb.y) > vy1)) { return; }
      // cross-module links are real but hidden at fit until interaction/zoom:
      // keeps the network readable instead of a hairball
      if (isImport(edge.kind) && !selectedId && !hoveredId && view.scale < 0.15) { return; }
      if (isMemoryEdge(edge) && !showCrossLinks && !selectedId && !hoveredId) { return; }
      var hi = hoverEdges.has(edgeKey(edge)) || (focus && focus.edges.get(edgeKey(edge)) === 1);
      // Neural Map: cross-file links (imports, calls, references, memory) are real but would
      // bury the tree in a hairball, so they only show for the hovered / selected node, or
      // via the Links button (memory edges follow the same Links toggle).
      if (style === "connectome" && !showCrossLinks && !hi && !isStructural(edge.kind)) { return; }
      var clusterOK = !focusClusterKey || (edge.s.cluster === focusClusterKey) || (edge.t.cluster === focusClusterKey);
      var emphasis = edgeEmphasis(edge) * (clusterOK ? 1 : 0.12);
      drawEdge(edge, hi, emphasis);
    });

    var ordered = getOrder(); var conn = style === "connectome";
    _labelBoxes = []; var labelCandidates = [];

    ordered.forEach(function (node) {
      if (nodeHidden(node)) { return; }
      var p = pos.get(node.id) || { x: 0, y: 0, r: 6 };
      if (p.x < vx0 || p.x > vx1 || p.y < vy0 || p.y > vy1) { return; }
      var color = nodeColor(node); var tier = nodeTier(node);
      var clusterDim = focusClusterKey && (node.cluster !== focusClusterKey) && !node.peripheral;
      var alpha = (clusterDim ? 0.18 : 0.96) * nodeEmphasis(node);
      var rad;
      if (conn) {
        // Every tier keeps a minimum on-screen size that does NOT shrink when you
        // zoom out, so children never vanish; they just get packed closer together.
        var floorPx = isMemory(node) ? 5 : [9, 5.4, 3.4, 2.1][tier];
        rad = Math.max(p.r, floorPx / view.scale);
        if (hoveredId === node.id || selectedId === node.id) { alpha = Math.max(alpha, 1); }
      } else {
        var zoomSoft = clamp(view.scale / 0.18, 0.45, 1.0);
        var floorOld = (node.role === "core" ? 12 : (node.kind === "file" || isMemory(node) ? 6.5 : (node.kind === "module" ? 6 : (node.kind === "class" ? 5 : (node.kind === "function" ? 4 : 3.5))))) * zoomSoft;
        var roleBoost = node.role === "core" ? 1.35 : ((node.role === "branch" || node.role === "major_parent") ? 1.18 : 1.0);
        rad = Math.max(p.r, floorOld / view.scale) * roleBoost;
        if (style === "organic" && node.peripheral && !selectedId) { rad = rad * 0.78; alpha = alpha * 0.72; }
      }
      var screenR = rad * view.scale;
      if (conn && tier === 0) { ctx.shadowColor = color; ctx.shadowBlur = 26; ctx.globalAlpha = alpha; }
      else if (conn && tier === 1 && screenR >= 4) { ctx.shadowColor = color; ctx.shadowBlur = 9; ctx.globalAlpha = alpha; }
      else if (style === "organic" && (node.kind === "file" || node.id === selectedId) && view.scale > 0.2) { ctx.shadowColor = color; ctx.shadowBlur = 8 / view.scale; ctx.globalAlpha = alpha * 0.9; }
      else { ctx.shadowBlur = 0; ctx.globalAlpha = alpha; }
      ctx.beginPath();
      if (isMemory(node)) {
        var s = rad * 1.25;
        ctx.moveTo(p.x, p.y - s); ctx.lineTo(p.x + s, p.y); ctx.lineTo(p.x, p.y + s); ctx.lineTo(p.x - s, p.y); ctx.closePath();
      } else {
        ctx.arc(p.x, p.y, rad, 0, Math.PI * 2);
      }
      ctx.fillStyle = color; ctx.fill(); ctx.shadowBlur = 0; ctx.globalAlpha = 1;
      // a dark outline only when the dot is big enough to afford one; on tiny dots it
      // used to eat the whole fill and make the node look like it had disappeared
      if (screenR >= 4) { ctx.lineWidth = 1.1 / view.scale; ctx.strokeStyle = "rgba(2,6,10,0.92)"; ctx.stroke(); }
      if (node.hub && !nodeHidden(node)) {
        // god node: a faint dashed halo, no position change
        ctx.beginPath(); ctx.arc(p.x, p.y, rad + 3.5 / view.scale, 0, Math.PI * 2);
        ctx.setLineDash([2 / view.scale, 2.5 / view.scale]);
        ctx.strokeStyle = "rgba(255,255,255,0.55)"; ctx.lineWidth = 1 / view.scale; ctx.stroke();
        ctx.setLineDash([]);
      }
      if (conn && tier <= 1) {
        ctx.beginPath(); ctx.arc(p.x, p.y, rad + (tier === 0 ? 7 : 5) / view.scale, 0, Math.PI * 2);
        ctx.strokeStyle = color; ctx.globalAlpha = tier === 0 ? 0.85 : 0.5; ctx.lineWidth = (tier === 0 ? 1.8 : 1.1) / view.scale;
        if (tier === 1) { ctx.setLineDash([4 / view.scale, 3.5 / view.scale]); }
        ctx.stroke(); ctx.setLineDash([]); ctx.globalAlpha = 1;
        if (tier === 0) { ctx.beginPath(); ctx.arc(p.x, p.y, rad + 15 / view.scale, 0, Math.PI * 2); ctx.globalAlpha = 0.3; ctx.lineWidth = 1 / view.scale; ctx.stroke(); ctx.globalAlpha = 1; }
      }
      if (node.id === selectedId) {
        ctx.shadowColor = color; ctx.shadowBlur = 18 / view.scale;
        ctx.beginPath(); ctx.arc(p.x, p.y, rad * 1.05, 0, Math.PI * 2); ctx.fillStyle = color; ctx.globalAlpha = 0.95; ctx.fill();
        ctx.shadowBlur = 0; ctx.globalAlpha = 1;
        ctx.beginPath(); ctx.arc(p.x, p.y, rad + 6 / view.scale, 0, Math.PI * 2); ctx.strokeStyle = "#ffffff"; ctx.lineWidth = 2.6 / view.scale; ctx.stroke();
        ctx.beginPath(); ctx.arc(p.x, p.y, rad + 11 / view.scale, 0, Math.PI * 2); ctx.strokeStyle = "rgba(255,255,255,0.35)"; ctx.lineWidth = 1 / view.scale; ctx.stroke();
      }
      else if (focus && focus.nodes.get(node.id) === 1) { ctx.shadowColor = color; ctx.shadowBlur = 10 / view.scale; ctx.beginPath(); ctx.arc(p.x, p.y, rad + 4 / view.scale, 0, Math.PI * 2); ctx.strokeStyle = color; ctx.lineWidth = 2.0 / view.scale; ctx.stroke(); ctx.shadowBlur = 0; }
      else if (matches.has(node.id)) { ctx.beginPath(); ctx.arc(p.x, p.y, rad + 3.5 / view.scale, 0, Math.PI * 2); ctx.strokeStyle = "#ffe28a"; ctx.lineWidth = 1.8 / view.scale; ctx.stroke(); }
      else if (node.id === hoveredId) { ctx.beginPath(); ctx.arc(p.x, p.y, rad + 3 / view.scale, 0, Math.PI * 2); ctx.strokeStyle = "rgba(255,255,255,.55)"; ctx.lineWidth = 1.3 / view.scale; ctx.stroke(); }
      var lo = clusterDim ? 0 : labelOpacity(node);
      if (lo > 0.03) { labelCandidates.push({ node: node, p: { x: p.x, y: p.y, r: rad }, prio: nodePriority(node) + (conn ? (3 - tier) * 100 : 0), alpha: lo }); }
    });

    labelCandidates.sort(function (a, b) { return b.prio - a.prio; }); labelCandidates.forEach(function (c) { drawLabel(c.node, c.p, c.alpha); });
    ctx.restore();

    var zoomText = Math.round(view.scale * 100) + "%"; var styleText = "  |  " + (style === "connectome" ? "Neural Map" : (style === "organic" ? "Neural Network" : (style === "v4" ? "V4 Neural Network" : "Classic Graph")));
    status.textContent = nodes.length + " nodes  |  " + edges.length + " relationships  |  Zoom " + zoomText + styleText; emptyState.hidden = nodes.length !== 0;
  }

  function hitTest(px, py) {
    var point = screenToWorld(px, py); var ordered = getOrder();
    for (var i = ordered.length - 1; i >= 0; i -= 1) { var node = ordered[i]; if (nodeHidden(node)) { continue; } var p = pos.get(node.id) || { x: 0, y: 0, r: 6 }; var radius = Math.max(p.r + 4 / view.scale, 9 / view.scale); if (Math.hypot(point.x - p.x, point.y - p.y) <= radius) { return node; } }
    return null;
  }

  function hitCluster(px, py) {
    if (style !== "organic") { return null; } var point = screenToWorld(px, py);
    for (var i = 0; i < clusters.length; i++) { var cl = clusters[i]; if (!cl || cl.peripheral) { continue; } if (Math.hypot(point.x - (cl.x || 0), point.y - (cl.y || 0)) <= (cl.radius || 120)) { return cl.id; } }
    return null;
  }

  var MEMORY_NODE_KINDS = { requirement: 1, decision: 1, constraint: 1, task: 1, verification: 1 };
  // Same rules as the engine's _looks_like_test, kept local: the viewer is offline.
  var TEST_DIRS = { tests: 1, test: 1, __tests__: 1 };
  var TEST_NAME = /^test_.+\\.py$$|_test\\.(py|go)$$|\\.(test|spec)\\.(js|jsx|ts|tsx|mjs|cjs)$$|(Test|Tests|IT)\\.java$$/;
  function isTestPath(path) {
    if (!path) { return false; }
    var parts = String(path).replace(/\\\\/g, "/").split("/");
    for (var i = 0; i < parts.length - 1; i += 1) { if (TEST_DIRS[parts[i].toLowerCase()]) { return true; } }
    return TEST_NAME.test(parts[parts.length - 1]);
  }
  function noteLabel(meta) {
    if (!meta) { return "unconfirmed"; }
    if (meta.approval === "approved") { return "confirmed by user"; }
    if (meta.approval === "rejected") { return "rejected"; }
    if (meta.origin === "INFERRED") { return "AI finding"; }
    return "unconfirmed";
  }
  // All project text goes in as text nodes (never innerHTML), so labels can
  // never become markup.
  function addLine(container, text, tagText) {
    var row = document.createElement("div");
    if (tagText) { var tag = document.createElement("span"); tag.className = "kind"; tag.textContent = tagText + " "; row.appendChild(tag); }
    row.appendChild(document.createTextNode(text));
    container.appendChild(row);
  }
  function addLink(container, id, text) {
    var button = document.createElement("button"); button.type = "button"; button.className = "link";
    button.appendChild(document.createTextNode(text));
    button.addEventListener("click", function () { selectNode(id, true); });
    container.appendChild(button);
  }

  function renderDetails() {
    detailLinks.replaceChildren();
    detailUses.replaceChildren(); detailUsedBy.replaceChildren();
    detailTests.replaceChildren(); detailNotes.replaceChildren();
    detailFileState.textContent = "-";
    // Selection wins; with nothing selected, hovering previews that node.
    var shownId = selectedId || hoveredId;
    if (!shownId || !nodeById.has(shownId)) { detailsEmpty.hidden = false; detailsBody.hidden = true; detailTitle.textContent = "Details"; return; }
    var node = nodeById.get(shownId); detailsEmpty.hidden = true; detailsBody.hidden = false;
    detailTitle.textContent = selectedId ? "Details" : "Hover preview";
    detailKind.textContent = node.kind; detailLabel.textContent = node.label; detailId.textContent = node.id; detailFile.textContent = node.file || "-"; detailModule.textContent = node.module || "-";
    var lines = node.start_line ? (node.start_line + (node.end_line && node.end_line !== node.start_line ? "-" + node.end_line : "")) : "-"; detailLines.textContent = lines;
    detailExtractor.textContent = node.extractor ? (node.extractor + " " + (node.extractor_version || "")) : "-";
    detailProvenance.textContent = (node.origin || "extracted") + " / " + (node.verification || "unverified") + " / " + (node.confidence == null ? "1.0" : node.confidence);
    var linked = (adjacency.get(node.id) || []); var incoming = 0; var outgoing = 0; linked.forEach(function (e) { if (e.source === node.id) { outgoing += 1; } else { incoming += 1; } });
    detailIn.textContent = String(incoming); detailOut.textContent = String(outgoing); detailFacts.textContent = (node.cluster ? "region " + node.cluster + "  |  " : "") + "degree " + (node.degree || 0) + "  |  in " + incoming + " / out " + outgoing;
    if (node.metadata && node.metadata.memory) {
      var mem = "STATUS " + (node.metadata.status || "-") + "  |  " + (node.metadata.approval || "-") + "  |  " + (node.metadata.origin || "-");
      detailFacts.textContent = mem + "  |  degree " + (node.degree || 0) + "  |  in " + incoming + " / out " + outgoing;
    }
    detailMetadata.textContent = JSON.stringify(node.metadata || {}, null, 2);
    // Node view: file state, what it uses / is used by, detected tests and notes.
    var fileNode = node.file ? nodeById.get("file:" + node.file) : null;
    if (fileNode && fileNode.metadata) {
      var parseStatus = fileNode.metadata.parse_status || "ok";
      detailFileState.textContent = parseStatus === "ok" ? "file parsed completely" : "file is partial (" + parseStatus + ")";
    } else if (node.file) { detailFileState.textContent = "file not in the map"; }
    var seenTests = {};
    linked.forEach(function (edge) {
      var outgoing = edge.source === node.id;
      var otherId = outgoing ? edge.target : edge.source;
      var other = nodeById.get(otherId);
      if (!other) { return; }
      if (outgoing) { addLink(detailUses, otherId, edge.kind + " -> " + other.label); }
      else {
        addLink(detailUsedBy, otherId, edge.kind + " <- " + other.label);
        if (isTestPath(other.file) && !seenTests[other.file]) { seenTests[other.file] = 1; addLine(detailTests, other.file); }
      }
      if (MEMORY_NODE_KINDS[other.kind] && other.metadata) {
        var noteMeta = other.metadata;
        addLine(detailNotes, (noteMeta.status || "-") + " | " + noteLabel(noteMeta) + (noteMeta.outdated ? " | OUTDATED: linked code changed" : ""), other.kind);
      }
    });
    if (isTestPath(node.file) && !seenTests[node.file]) { addLine(detailTests, node.file); }
    if (!detailUses.childNodes.length) { addLine(detailUses, "nothing in the map"); }
    if (!detailUsedBy.childNodes.length) { addLine(detailUsedBy, "nothing in the map"); }
    if (!detailTests.childNodes.length) { addLine(detailTests, "no test file detected"); }
    if (!detailNotes.childNodes.length) { addLine(detailNotes, "no notes linked"); }
    if (!linked.length) { var empty = document.createElement("div"); empty.className = "muted"; empty.textContent = "No relationships."; detailLinks.appendChild(empty); return; }
    linked.slice().sort(function (a, b) { return (a.kind + a.source + a.target).localeCompare(b.kind + b.source + b.target); }).forEach(function (edge) { var otherId = edge.source === node.id ? edge.target : edge.source; var other = nodeById.get(otherId); if (!other) { return; } var button = document.createElement("button"); button.type = "button"; button.className = "link"; var kind = document.createElement("span"); kind.className = "kind"; kind.textContent = edge.kind + (edge.source === node.id ? " ->" : " <-"); button.appendChild(kind); button.appendChild(document.createTextNode(other.label)); button.addEventListener("click", function () { selectNode(otherId, true); }); detailLinks.appendChild(button); });
  }

  function selectNode(id, center) { selectedId = id; hoveredId = null; recomputeFocus(); renderDetails(); if (center && id && nodeById.has(id)) { centerOn(nodeById.get(id), Math.max(view.scale, 0.8)); } draw(); }

  function renderClusters() {
    clusterPanel.replaceChildren(); var regions = clusters.filter(function (c) { return c && !c.peripheral; });
    if (style !== "organic" || !regions.length) { clusterPanel.hidden = true; return; }
    clusterPanel.hidden = false; var title = document.createElement("h3"); title.textContent = "Regions (click to focus, again to clear)"; clusterPanel.appendChild(title);
    regions.forEach(function (cl) { var btn = document.createElement("button"); btn.type = "button"; btn.setAttribute("aria-pressed", focusClusterKey === cl.id ? "true" : "false"); var name = document.createElement("span"); name.className = "cl-name"; name.textContent = cl.label || cl.id; var count = document.createElement("span"); count.className = "cl-count"; count.textContent = String(cl.count || 0); btn.appendChild(name); btn.appendChild(count); btn.addEventListener("click", function () { focusRegion(cl.id); }); clusterPanel.appendChild(btn); });
  }

  function runSearch() { var query = searchInput.value.trim().toLowerCase(); matches.clear(); matchIndex = -1; if (query) { nodes.forEach(function (node) { var hay = (node.label + " " + node.id + " " + (node.file || "") + " " + (node.module || "") + " " + (node.cluster || "")).toLowerCase(); if (hay.indexOf(query) !== -1) { matches.add(node.id); } }); } searchCount.textContent = query ? (matches.size + (matches.size === 1 ? " match" : " matches")) : ""; draw(); }

  function focusNextMatch() { if (!matches.size) { return; } var ids = Array.from(matches).sort(); matchIndex = (matchIndex + 1) % ids.length; var node = nodeById.get(ids[matchIndex]); centerOn(node, Math.max(view.scale, 0.9)); selectNode(node.id, false); }

  canvas.addEventListener("pointerdown", function (event) { if (event.button !== 0) { return; } userView = true; drag = { x: event.clientX, y: event.clientY, startX: event.clientX, startY: event.clientY, moved: false }; canvas.setPointerCapture(event.pointerId); canvas.classList.add("dragging"); });
  canvas.addEventListener("pointermove", function (event) { if (drag) { var dx = event.clientX - drag.x; var dy = event.clientY - drag.y; if (Math.abs(event.clientX - drag.startX) + Math.abs(event.clientY - drag.startY) > 4) { drag.moved = true; } drag.x = event.clientX; drag.y = event.clientY; view.x += dx; view.y += dy; scheduleDraw(); return; } var rect = canvas.getBoundingClientRect(); var node = hitTest(event.clientX - rect.left, event.clientY - rect.top); canvas.style.cursor = node ? "pointer" : "grab"; // while something is selected, hover is ignored entirely
    var nextId = selectedId ? null : (node ? node.id : null); if (nextId !== hoveredId) { hoveredId = nextId; if (!selectedId) { renderDetails(); } scheduleDraw(); } });
  canvas.addEventListener("pointerleave", function () { if (hoveredId) { hoveredId = null; if (!selectedId) { renderDetails(); } draw(); } });
  canvas.addEventListener("pointerup", function (event) { if (!drag) { return; } var wasDrag = drag.moved; drag = null; canvas.classList.remove("dragging"); if (!wasDrag) { var rect = canvas.getBoundingClientRect(); var node = hitTest(event.clientX - rect.left, event.clientY - rect.top); selectNode(node ? node.id : null, false); } });
  canvas.addEventListener("pointercancel", function () { drag = null; canvas.classList.remove("dragging"); });
  canvas.addEventListener("wheel", function (event) { event.preventDefault(); var rect = canvas.getBoundingClientRect(); zoomAt(Math.exp(-event.deltaY * 0.0014), event.clientX - rect.left, event.clientY - rect.top); }, { passive: false });
  canvas.addEventListener("keydown", function (event) { if (event.key === "Escape") { selectedId = null; focus = null; focusClusterKey = null; renderDetails(); renderClusters(); draw(); } else if (event.key === "+" || event.key === "=") { zoomAt(1.2, width() / 2, height() / 2); } else if (event.key === "-") { zoomAt(1 / 1.2, width() / 2, height() / 2); } else if (event.key === "f" || event.key === "F") { fit(); } else if (event.key === "r" || event.key === "R") { resetView(); } });

  document.getElementById("zoom-in").addEventListener("click", function () { zoomAt(1.25, width() / 2, height() / 2); });
  document.getElementById("zoom-out").addEventListener("click", function () { zoomAt(1 / 1.25, width() / 2, height() / 2); });
  document.getElementById("fit").addEventListener("click", fit);
  document.getElementById("reset").addEventListener("click", resetView);
  viewStyle.addEventListener("change", function () { style = viewStyle.value === "classic" ? "classic" : (viewStyle.value === "v4" ? "v4" : (viewStyle.value === "organic" ? "organic" : "connectome")); applyLayout(); legendEl.setAttribute("data-style", style); renderClusters(); home(); });
  document.getElementById("cross-links").addEventListener("click", function () { showCrossLinks = !showCrossLinks; this.setAttribute("aria-pressed", showCrossLinks ? "true" : "false"); draw(); });
  document.getElementById("neighbors-only").addEventListener("click", function () { neighborsOnly = !neighborsOnly; this.setAttribute("aria-pressed", neighborsOnly ? "true" : "false"); draw(); });
  searchInput.addEventListener("input", runSearch);
  searchInput.addEventListener("keydown", function (event) { if (event.key === "Enter") { event.preventDefault(); focusNextMatch(); } if (event.key === "Escape") { searchInput.value = ""; runSearch(); } });

  window.addEventListener("resize", resize);
  applyLayout(); renderClusters(); resize(); renderDetails(); draw();
})();
</script>
</body>
</html>
"""
