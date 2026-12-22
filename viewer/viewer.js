// Silk Chasm viewer: browse the item graph built by silkchasm/build_graph.py.
//
// The board is laid out in columns, read left to right:
//   ... ingredients -> ways to get the item -> ITEM -> what uses it -> products ...
// Double-clicking a node adds its own links in the neighbouring columns.

"use strict";

// The full graph if it has been built, else the fish graph. ?data=<url> picks one.
const DATA_URLS = new URLSearchParams(location.search).has("data")
  ? [new URLSearchParams(location.search).get("data")]
  : ["../data/all_graph.json", "../data/fish_graph.json"];
// An item with more links than this on one side shows only the first ones,
// so an item such as Coins (700 sources) does not flood the board.
const MAX_PER_SIDE = 120;
const WIKI = "https://oldschool.runescape.wiki";
const COL_W = 270;
const ROW_H = 64;
const MAX_ROWS = 14;

// The order here is also the order sources are listed in, and kept in when
// an item has more than MAX_PER_SIDE.
const KINDS = {
  recipe:         { label: "Recipe",     color: "#2f855a" },
  gathering:      { label: "Gathering",  color: "#0f766e" },
  farming:        { label: "Farming",    color: "#65a30d" },
  hunter:         { label: "Hunter",     color: "#8b5e34" },
  thieving:       { label: "Thieving",   color: "#6b46c1" },
  training:       { label: "Training",   color: "#64748b" },
  shop:           { label: "Shop",       color: "#2b6cb0" },
  "drop table":   { label: "Drop table", color: "#be185d" },
  reward:         { label: "Reward",     color: "#b7791f" },
  monster:        { label: "Monster",    color: "#c53030" },
  sailing:        { label: "Sailing",    color: "#1e3a8a" },
  construction:   { label: "Construction", color: "#92400e" },
  crafting:       { label: "Crafting",   color: "#a16207" },
  firemaking:     { label: "Firemaking", color: "#ea580c" },
  smithing:       { label: "Smithing",   color: "#475569" },
  agility:        { label: "Agility",    color: "#0e7490" },
};
const KIND_ORDER = Object.keys(KINDS);
const OTHER_KIND = { label: "Other", color: "#4a5568" };
const kindInfo = (kind) => KINDS[kind] || { ...OTHER_KIND, label: kind };

const data = {
  items: new Map(),      // name -> item
  sources: new Map(),    // id -> source
  producers: new Map(),  // item name -> source ids that output it
  consumers: new Map(),  // item name -> source ids that take it as input
  rolls: new Map(),      // source id -> [{ table, rarity, ... }]: drop tables it rolls
  search: new Map(),     // lower-case search text -> { type, key }
};

const view = {
  rank: new Map(),       // node id -> column
  addedBy: new Map(),    // node id -> ids of the elements its expansion added
  notes: [],             // messages from the last change, such as capped lists
  hiddenKinds: new Set(),
  focusId: null,
};

let cy;

// --- Helpers ---------------------------------------------------------------

const itemNode = (name) => "i:" + name;
const sourceNode = (id) => "s:" + id;

function escapeHtml(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
}

function wikiUrl(page) {
  const [title, anchor] = page.split("#");
  const path = encodeURIComponent(title.replace(/ /g, "_")).replace(/%2F/g, "/");
  return `${WIKI}/w/${path}${anchor ? "#" + encodeURIComponent(anchor.replace(/ /g, "_")) : ""}`;
}

// A wiki image. Pass a width to get a scaled thumbnail: monster renders are
// large, item icons are already small.
function imageUrl(file, width) {
  if (!file) return null;
  const name = encodeURIComponent(file.replace(/ /g, "_"));
  return width ? `${WIKI}/images/thumb/${name}/${width}px-${name}` : `${WIKI}/images/${name}`;
}

function pushTo(map, key, value) {
  if (!map.has(key)) map.set(key, []);
  if (!map.get(key).includes(value)) map.get(key).push(value);
}

function quantityText(min, max) {
  if (min == null && max == null) return "";
  if (min === max || max == null) return min === 1 ? "" : `×${min}`;
  return `×${min}–${max}`;
}

function sourceTitle(source) {
  return source.table ? `${source.name} (${source.table})` : source.name;
}

function sourceSubtitle(source) {
  const skills = (source.skills || []).map((s) => `${s.skill} ${s.level ?? "?"}`);
  if (skills.length) return skills.join(", ");
  if (source.combat_level != null) return `${kindInfo(source.kind).label} · level ${source.combat_level}`;
  return kindInfo(source.kind).label;
}

// The label on the edge from a source to an item it produces.
function outputLabel(output) {
  const parts = [];
  if (output.rarity) parts.push(output.rarity);
  if (output.price != null) parts.push(`${output.price} ${output.currency || ""}`.trim());
  const qty = quantityText(output.quantity_min, output.quantity_max);
  if (qty) parts.push(qty);
  return parts.join(" · ");
}

// --- Loading ---------------------------------------------------------------

async function loadData() {
  let response, url;
  for (url of DATA_URLS) {
    try {
      response = await fetch(url);
    } catch (error) {
      throw new Error(
        `Could not load ${url}. Open this page through a local server ` +
        `(run "py -m http.server" in the repo, then visit http://localhost:8000/viewer/).`
      );
    }
    if (response.ok) break;
  }
  if (!response.ok) throw new Error(`Could not load ${DATA_URLS.join(" or ")}: HTTP ${response.status}`);
  setStatus(`Reading ${url}…`);
  const graph = await response.json();
  data.scope = graph.scope;

  for (const item of graph.items) data.items.set(item.name, item);
  for (const source of graph.sources) {
    data.sources.set(source.id, source);
    for (const output of source.outputs) pushTo(data.producers, output.item, source.id);
    for (const input of source.inputs) pushTo(data.consumers, input.item, source.id);
    for (const link of source.rolled_by || []) {
      if (!data.rolls.has(link.source)) data.rolls.set(link.source, []);
      data.rolls.get(link.source).push({ ...link, table: source.id });
    }
  }
  // List each item's sources in KINDS order, so capping keeps the most useful.
  const order = (id) => {
    const index = KIND_ORDER.indexOf(data.sources.get(id).kind);
    return index < 0 ? KIND_ORDER.length : index;
  };
  for (const list of [...data.producers.values(), ...data.consumers.values()]) {
    list.sort((a, b) => order(a) - order(b) || a.localeCompare(b));
  }

  // Search: items first, then sources that are not recipes (a recipe shares
  // its name with the item it makes).
  const options = [];
  for (const name of data.items.keys()) {
    data.search.set(name.toLowerCase(), { type: "item", key: name });
    options.push([name, "item"]);
  }
  for (const source of data.sources.values()) {
    if (source.kind === "recipe" || source.kind === "gathering") continue;
    const text = source.table ? `${source.name}#${source.table}` : source.name;
    if (data.search.has(text.toLowerCase())) continue;
    data.search.set(text.toLowerCase(), { type: "source", key: source.id });
    options.push([text, kindInfo(source.kind).label.toLowerCase()]);
  }
  options.sort((a, b) => a[0].localeCompare(b[0]));
  document.getElementById("search-options").innerHTML = options
    .map(([value, label]) => `<option value="${escapeHtml(value)}" label="${escapeHtml(label)}"></option>`)
    .join("");

  return graph;
}

// --- Building the board ----------------------------------------------------

function addItem(name, rank) {
  const id = itemNode(name);
  if (cy.getElementById(id).nonempty()) return id;
  const item = data.items.get(name) || { name, stub: true };
  const image = imageUrl(item.image);
  cy.add({
    group: "nodes",
    data: { id, type: "item", name, label: name, ...(image ? { image } : {}) },
    classes: [item.stub ? "stub" : "", image ? "has-image" : ""].join(" ").trim(),
  });
  view.rank.set(id, rank);
  return id;
}

function addSource(sourceId, rank) {
  const id = sourceNode(sourceId);
  if (cy.getElementById(id).nonempty()) return id;
  const source = data.sources.get(sourceId);
  const image = imageUrl(source.image, 64);
  cy.add({
    group: "nodes",
    data: {
      id, type: "source", sourceId, kind: source.kind,
      label: `${sourceTitle(source)}\n${sourceSubtitle(source)}`,
      color: kindInfo(source.kind).color,
      ...(image ? { image } : {}),
    },
    classes: image ? "has-image" : "",
  });
  view.rank.set(id, rank);
  return id;
}

// One edge per (from, to) pair. A source that lists an item twice (say, two
// drop quantities) gets both labels on the one edge.
function addEdge(from, to, label, role) {
  const id = `${from}->${to}`;
  const existing = cy.getElementById(id);
  if (existing.nonempty()) {
    if (label && !existing.data("label").split(" / ").includes(label)) {
      existing.data("label", existing.data("label") ? `${existing.data("label")} / ${label}` : label);
    }
    return;
  }
  cy.add({ group: "edges", data: { id, source: from, target: to, label: label || "", role } });
}

function linkInputs(source, node, rank) {
  for (const input of source.inputs) {
    const itemId = addItem(input.item, rank);
    addEdge(itemId, node, input.quantity > 1 ? `×${input.quantity}` : "", "input");
  }
}

function linkOutputs(source, node, rank, onlyItem) {
  for (const output of source.outputs) {
    if (onlyItem && output.item !== onlyItem) continue;
    const itemId = addItem(output.item, rank);
    addEdge(node, itemId, outputLabel(output), "output");
  }
}

// Up to MAX_PER_SIDE of an item's sources, noting how many were left out.
function capped(list, name, side) {
  if (list.length <= MAX_PER_SIDE) return list;
  view.notes.push(`${name}: showing ${MAX_PER_SIDE} of ${list.length} ${side}`);
  return list.slice(0, MAX_PER_SIDE);
}

// Add how an item is obtained (left) and what it is used in (right).
function expandItem(name) {
  const id = addItem(name, 0);
  const rank = view.rank.get(id);
  for (const sourceId of capped(data.producers.get(name) || [], name, "sources")) {
    const source = data.sources.get(sourceId);
    const node = addSource(sourceId, rank - 1);
    const nodeRank = view.rank.get(node);
    linkOutputs(source, node, nodeRank + 1, name);
    linkInputs(source, node, nodeRank - 1);
  }
  for (const sourceId of capped(data.consumers.get(name) || [], name, "uses")) {
    const source = data.sources.get(sourceId);
    const node = addSource(sourceId, rank + 1);
    const nodeRank = view.rank.get(node);
    linkInputs(source, node, nodeRank - 1);
    linkOutputs(source, node, nodeRank + 1);
  }
  cy.getElementById(id).addClass("expanded");
}

// Add all of a source's inputs and outputs, and its drop table links: the
// monsters that roll a table (left), and the tables a monster rolls (right).
function expandSource(sourceId) {
  const node = addSource(sourceId, 0);
  const rank = view.rank.get(node);
  const source = data.sources.get(sourceId);
  linkInputs(source, node, rank - 1);
  linkOutputs(source, node, rank + 1);
  const rollers = source.rolled_by || [];
  if (rollers.length > MAX_PER_SIDE) {
    view.notes.push(`${source.name}: showing ${MAX_PER_SIDE} of ${rollers.length} monsters that roll it`);
  }
  for (const link of rollers.slice(0, MAX_PER_SIDE)) {
    const roller = addSource(link.source, rank - 1);
    addEdge(roller, node, rollLabel(link), "roll");
  }
  for (const link of data.rolls.get(sourceId) || []) {
    const table = addSource(link.table, rank + 1);
    addEdge(node, table, rollLabel(link), "roll");
  }
  cy.getElementById(node).addClass("expanded");
}

function rollLabel(link) {
  return [link.rarity, link.rolls > 1 ? `${link.rolls} rolls` : ""].filter(Boolean).join(" · ");
}

// Expand a node on the board, remembering what the expansion added so that
// collapsing it can take exactly that away again.
function expand(node) {
  view.notes = [];
  const before = new Set(cy.elements().map((e) => e.id()));
  if (node.data("type") === "item") expandItem(node.data("name"));
  else expandSource(node.data("sourceId"));
  const added = cy.elements().filter((e) => !before.has(e.id())).map((e) => e.id());
  view.addedBy.set(node.id(), new Set([...(view.addedBy.get(node.id()) || []), ...added]));
}

// Undo an expansion: remove what it added, and what expanding those nodes
// added in turn. A node stays if it is still linked to the rest of the board
// by a link that this expansion did not make.
function collapse(node) {
  const id = node.id();
  const nodes = new Set();
  const edges = new Set();
  const queue = [id];
  while (queue.length) {
    for (const added of view.addedBy.get(queue.pop()) || []) {
      const element = cy.getElementById(added);
      if (element.empty()) continue;
      if (element.isEdge()) edges.add(added);
      else if (added !== id && added !== view.focusId && !nodes.has(added)) {
        nodes.add(added);
        queue.push(added);
      }
    }
  }

  // Keeping one node can keep the nodes linked to it, so repeat until settled.
  let changed = true;
  while (changed) {
    changed = false;
    for (const nodeId of nodes) {
      const stillLinked = cy.getElementById(nodeId).connectedEdges().some((edge) => {
        const other = edge.source().id() === nodeId ? edge.target().id() : edge.source().id();
        return !edges.has(edge.id()) && !nodes.has(other);
      });
      if (stillLinked) {
        nodes.delete(nodeId);
        changed = true;
      }
    }
  }

  cy.elements().filter((e) => nodes.has(e.id()) || edges.has(e.id())).remove();
  for (const nodeId of nodes) forget(nodeId);
  view.addedBy.delete(id);
  node.removeClass("expanded");
}

// Remove one node, and any node it leaves with no links.
function removeNode(node) {
  if (node.id() === view.focusId) {
    setStatus("The centre node can't be removed. Search for another item to start again.");
    return false;
  }
  const neighbours = node.neighborhood("node");
  forget(node.id());
  node.remove();
  neighbours
    .filter((n) => n.id() !== view.focusId && n.connectedEdges().empty())
    .forEach((n) => { forget(n.id()); n.remove(); });
  return true;
}

// Drop a removed node from the records, so a later expansion that adds it
// again is not undone by an older collapse.
function forget(nodeId) {
  view.rank.delete(nodeId);
  view.addedBy.delete(nodeId);
  for (const added of view.addedBy.values()) added.delete(nodeId);
}

function toggle(node) {
  if (node.hasClass("expanded")) collapse(node); else expand(node);
  refresh();
  if (node.selected()) select(node);
}

function removeNodes(nodes) {
  const removed = nodes.filter((node) => removeNode(node)).length;
  if (!removed) return;
  refresh();
  if (cy.$("node:selected").empty()) {
    document.getElementById("details").innerHTML =
      `<p class="hint">Removed ${removed === 1 ? "1 node" : `${removed} nodes`}. Click a node for its details.</p>`;
  }
}

function focusOn(target) {
  cy.elements().remove();
  view.rank.clear();
  view.addedBy.clear();
  view.focusId = target.type === "item" ? addItem(target.key, 0) : addSource(target.key, 0);
  expand(cy.getElementById(view.focusId));
  cy.getElementById(view.focusId).addClass("focus");
  refresh({ fit: true });
  select(cy.getElementById(view.focusId));
}

// --- Filters and layout ----------------------------------------------------

function applyFilters() {
  cy.nodes('[type = "source"]').forEach((node) => {
    node.toggleClass("hidden", view.hiddenKinds.has(node.data("kind")));
  });
  // Hide items left with no visible link, except the focus.
  cy.nodes('[type = "item"]').forEach((node) => {
    if (node.id() === view.focusId) return;
    const neighbours = node.neighborhood("node");
    const orphaned = neighbours.nonempty() && neighbours.every((n) => n.hasClass("hidden"));
    node.toggleClass("hidden", orphaned);
  });
}

// Columns come from each node's rank. Within a column, nodes are sorted by
// the average height of their neighbours, working outwards from the centre,
// which keeps edges short and reduces crossings.
function layout({ fit = false } = {}) {
  const visible = cy.nodes().not(".hidden");
  const columns = new Map();
  visible.forEach((node) => {
    const rank = view.rank.get(node.id()) ?? 0;
    if (!columns.has(rank)) columns.set(rank, []);
    columns.get(rank).push(node);
  });

  // A long column wraps into sub-columns of MAX_ROWS. Sub-column 0 sits
  // nearest the centre, so the rest spread outwards.
  const subColumnX = new Map();
  let x = 0;
  for (const rank of [...columns.keys()].sort((a, b) => a - b)) {
    const count = Math.ceil(columns.get(rank).length / MAX_ROWS);
    const xs = Array.from({ length: count }, (_, i) => x + i * COL_W);
    x += count * COL_W;
    subColumnX.set(rank, rank < 0 ? xs.reverse() : xs);
  }
  const centreXs = subColumnX.get(0) || [0];
  const shift = centreXs.reduce((a, b) => a + b, 0) / centreXs.length;

  const pos = new Map();
  const place = (rank, nodes) => nodes.forEach((node, i) => {
    const sub = Math.floor(i / MAX_ROWS);
    const rows = Math.min(MAX_ROWS, nodes.length - sub * MAX_ROWS);
    const row = i % MAX_ROWS;
    pos.set(node.id(), { x: subColumnX.get(rank)[sub] - shift, y: (row - (rows - 1) / 2) * ROW_H });
  });
  const ranks = [...columns.keys()].sort((a, b) => Math.abs(a) - Math.abs(b) || a - b);
  for (const rank of ranks) place(rank, columns.get(rank));

  for (let pass = 0; pass < 3; pass++) {
    for (const rank of ranks) {
      const nodes = columns.get(rank);
      const centre = new Map(nodes.map((node) => {
        const ys = node.neighborhood("node").not(".hidden")
          .filter((n) => (view.rank.get(n.id()) ?? 0) !== rank && pos.has(n.id()))
          .map((n) => pos.get(n.id()).y);
        return [node.id(), ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : pos.get(node.id()).y];
      }));
      nodes.sort((a, b) => centre.get(a.id()) - centre.get(b.id()));
      place(rank, nodes);
    }
  }

  visible.layout({
    name: "preset",
    positions: (node) => pos.get(node.id()),
    animate: !fit,  // a fresh board appears in place; later changes glide
    animationDuration: 250,
    fit,
    padding: 40,
  }).run();
}

function refresh(options) {
  applyFilters();
  layout(options);
  updateFilterCounts();
  const items = cy.nodes('[type = "item"]').not(".hidden").length;
  const sources = cy.nodes('[type = "source"]').not(".hidden").length;
  const notes = view.notes.length ? ` · ${view.notes.join(" · ")}` : "";
  setStatus(`${items} items · ${sources} sources on the board · ${data.items.size} items and ${data.sources.size} sources loaded${notes}`);
  view.notes = [];
}

function buildFilters() {
  const kinds = new Set([...data.sources.values()].map((s) => s.kind));
  const ordered = [...Object.keys(KINDS).filter((k) => kinds.has(k)), ...[...kinds].filter((k) => !KINDS[k]).sort()];
  const box = document.getElementById("filters");
  box.innerHTML = ordered.map((kind) => `
    <label class="chip" data-kind="${escapeHtml(kind)}">
      <input type="checkbox" checked>
      <span class="swatch" style="background:${kindInfo(kind).color}"></span>
      ${escapeHtml(kindInfo(kind).label)}
      <span class="count"></span>
    </label>`).join("");
  box.addEventListener("change", (event) => {
    const chip = event.target.closest(".chip");
    const kind = chip.dataset.kind;
    if (event.target.checked) view.hiddenKinds.delete(kind); else view.hiddenKinds.add(kind);
    chip.classList.toggle("off", !event.target.checked);
    refresh();
  });
}

function updateFilterCounts() {
  for (const chip of document.querySelectorAll("#filters .chip")) {
    const count = cy.nodes(`[type = "source"][kind = "${chip.dataset.kind}"]`).length;
    chip.querySelector(".count").textContent = count || "";
  }
}

// --- Details panel ---------------------------------------------------------

function itemLink(name) {
  const stub = !data.items.has(name) || data.items.get(name).stub;
  return `<button class="link" data-item="${escapeHtml(name)}">${escapeHtml(name)}</button>${stub ? ' <span class="hint">(outside scope)</span>' : ""}`;
}

// The buttons under a node's details: expand or collapse, focus, remove.
function nodeActions(nodeId, focusAttribute) {
  const node = cy.getElementById(nodeId);
  const expanded = node.hasClass("expanded");
  const isFocus = nodeId === view.focusId;
  return `
    <div class="actions">
      <button type="button" data-toggle="${escapeHtml(nodeId)}">${expanded ? "Collapse" : "Expand here"}</button>
      ${isFocus ? "" : `<button type="button" ${focusAttribute}>Focus on this</button>`}
      ${isFocus ? "" : `<button type="button" data-remove="${escapeHtml(nodeId)}" title="Remove from the board (D or Delete)">Remove</button>`}
    </div>`;
}

function renderItem(name) {
  const item = data.items.get(name) || { name, stub: true };
  const producers = data.producers.get(name) || [];
  const consumers = data.consumers.get(name) || [];
  const image = imageUrl(item.image);
  const byKind = {};
  for (const id of producers) {
    const kind = data.sources.get(id).kind;
    byKind[kind] = (byKind[kind] || 0) + 1;
  }
  return `
    ${image ? `<img class="icon" src="${escapeHtml(image)}" alt="">` : ""}
    <h2>${escapeHtml(name)}</h2>
    <p class="kind">Item${item.stub ? ' · <span class="warn">outside the fetched scope: no wiki item data</span>' : ""}</p>
    <dl>
      ${item.item_ids ? `<dt>Item IDs</dt><dd>${escapeHtml(item.item_ids.join(", "))}</dd>` : ""}
      ${item.examine ? `<dt>Examine</dt><dd>${escapeHtml(item.examine)}</dd>` : ""}
      ${item.pages ? `<dt>Wiki</dt><dd>${item.pages.map((p) => `<a href="${escapeHtml(wikiUrl(p))}" target="_blank" rel="noopener">${escapeHtml(p)}</a>`).join("<br>")}</dd>` : ""}
      <dt>Obtained from</dt><dd>${producers.length} source${producers.length === 1 ? "" : "s"}${
        producers.length ? ` (${Object.entries(byKind).map(([k, n]) => `${n} ${kindInfo(k).label.toLowerCase()}`).join(", ")})` : ""}</dd>
      <dt>Used in</dt><dd>${consumers.length} source${consumers.length === 1 ? "" : "s"}</dd>
    </dl>
    ${nodeActions(itemNode(name), `data-item="${escapeHtml(name)}"`)}
    <details><summary>Raw data</summary><pre>${escapeHtml(JSON.stringify(item, null, 1))}</pre></details>`;
}

function sourceLink(sourceId) {
  const source = data.sources.get(sourceId);
  return `<button class="link" data-source="${escapeHtml(sourceId)}">${escapeHtml(source ? sourceTitle(source) : sourceId)}</button>`;
}

// For a shared drop table: the monsters that roll it. For a monster: the
// shared tables it rolls.
function rollTables(source, sourceId) {
  const row = (link, id) => `<tr><td>${sourceLink(id)}</td><td>${escapeHtml(link.rarity || "")}</td><td>${escapeHtml(link.rolls ?? "")}</td></tr>`;
  let out = "";
  const rollers = source.rolled_by || [];
  if (rollers.length) {
    out += `<h3>Rolled by ${rollers.length}</h3><table><tr><th>Source</th><th>Rarity</th><th>Rolls</th></tr>
      ${rollers.map((link) => row(link, link.source)).join("")}</table>`;
  }
  const rolls = data.rolls.get(sourceId) || [];
  if (rolls.length) {
    out += `<h3>Also rolls</h3><table><tr><th>Drop table</th><th>Rarity</th><th>Rolls</th></tr>
      ${rolls.map((link) => row(link, link.table)).join("")}</table>`;
  }
  return out;
}

function renderSource(sourceId) {
  const source = data.sources.get(sourceId);
  const info = kindInfo(source.kind);
  const rows = (list, cells) => list.map((entry) => `<tr>${cells(entry).map((c) => `<td>${c}</td>`).join("")}</tr>`).join("");
  const isShop = source.kind === "shop";
  const hasRates = source.outputs.some((o) => o.rarity);
  const image = imageUrl(source.image, 64);
  return `
    ${image ? `<img class="icon" src="${escapeHtml(image)}" alt="">` : ""}
    <h2>${escapeHtml(sourceTitle(source))}</h2>
    <p class="kind"><span style="color:${info.color}">■</span> ${escapeHtml(info.label)}${
      source.drop_type ? ` · wiki drop type: ${escapeHtml(source.drop_type)}` : ""}</p>
    <dl>
      <dt>Wiki</dt><dd><a href="${escapeHtml(wikiUrl(source.table ? `${source.name}#${source.table}` : source.page))}" target="_blank" rel="noopener">${escapeHtml(source.page)}</a></dd>
      ${source.combat_level != null ? `<dt>Combat level</dt><dd>${escapeHtml(source.combat_level)}</dd>` : ""}
      ${(source.skills || []).length ? `<dt>Skills</dt><dd>${source.skills.map((s) =>
        `${escapeHtml(s.skill)} ${escapeHtml(s.level ?? "?")}${s.xp_text ? ` (${escapeHtml(s.xp_text)} xp)` : ""}`).join("<br>")}</dd>` : ""}
      ${(source.facilities || []).length ? `<dt>Where</dt><dd>${source.facilities.map(escapeHtml).join("<br>")}</dd>` : ""}
      ${source.tools ? `<dt>Tools</dt><dd>${escapeHtml(source.tools)}</dd>` : ""}
      ${source.members != null ? `<dt>Members</dt><dd>${source.members ? "Yes" : "No"}</dd>` : ""}
      ${source.ticks != null ? `<dt>Ticks</dt><dd>${escapeHtml(source.ticks)}</dd>` : ""}
    </dl>
    ${source.inputs.length ? `<h3>Inputs</h3><table>
      <tr><th>Item</th><th>Qty</th></tr>
      ${rows(source.inputs, (i) => [itemLink(i.item), escapeHtml(i.quantity)])}</table>` : ""}
    ${!source.outputs.length ? "" : `<h3>Outputs</h3><table>
      <tr><th>Item</th><th>Qty</th>${hasRates ? "<th>Rarity</th><th>Rate</th>" : ""}${isShop ? "<th>Price</th><th>Stock</th>" : ""}</tr>
      ${rows(source.outputs, (o) => [
        itemLink(o.item),
        escapeHtml(o.quantity_text || quantityText(o.quantity_min, o.quantity_max).replace("×", "") || "1"),
        ...(hasRates ? [
          escapeHtml(o.rarity || ""),
          o.rate != null ? escapeHtml(o.rate.toPrecision(3)) : (o.rarity ? '<span class="warn">no number</span>' : ""),
        ] : []),
        ...(isShop ? [escapeHtml(o.price != null ? `${o.price} ${o.currency || ""}` : (o.currency || "")), escapeHtml(o.stock ?? "")] : []),
      ])}</table>`}
    ${rollTables(source, sourceId)}
    ${nodeActions(sourceNode(sourceId), `data-source="${escapeHtml(sourceId)}"`)}
    <details><summary>Raw data</summary><pre>${escapeHtml(JSON.stringify(source, null, 1))}</pre></details>`;
}

function select(node) {
  cy.nodes().unselect();
  node.select();
  const panel = document.getElementById("details");
  panel.innerHTML = node.data("type") === "item" ? renderItem(node.data("name")) : renderSource(node.data("sourceId"));
  panel.scrollTop = 0;
}

function setStatus(text) {
  document.getElementById("status").textContent = text;
}

// --- Navigation ------------------------------------------------------------

function go(target) {
  const hash = `#${target.type}=${encodeURIComponent(target.key)}`;
  if (location.hash === hash) focusOn(target); else location.hash = hash;
}

function fromHash() {
  const match = location.hash.match(/^#(item|source)=(.+)$/);
  if (!match) return null;
  const key = decodeURIComponent(match[2]);
  const known = match[1] === "item" ? data.items.has(key) || data.producers.has(key) : data.sources.has(key);
  return known ? { type: match[1], key } : null;
}

// --- Start -----------------------------------------------------------------

function createBoard() {
  cy = cytoscape({
    container: document.getElementById("board"),
    wheelSensitivity: 2.25,  // zoom per wheel step; Cytoscape's default is 1
    minZoom: 0.1,
    maxZoom: 3,
    style: [
      {
        selector: "node",
        style: {
          "shape": "round-rectangle",
          "width": 200,
          "height": 48,
          "label": "data(label)",
          "font-size": 12,
          "text-valign": "center",
          "text-halign": "center",
          "text-wrap": "wrap",
          "text-max-width": 184,
          "color": "#1f2328",
          "background-color": "#ffffff",
          "border-width": 1.5,
          "border-color": "#8c959f",
        },
      },
      {
        selector: 'node[type = "item"].has-image',
        style: {
          "background-image": "data(image)",
          "background-image-crossorigin": "null",
          "background-fit": "none",
          "background-width": 32,
          "background-height": 32,
          "background-position-x": 10,
          "background-position-y": "50%",
          "background-clip": "none",
          "text-max-width": 140,
          "text-margin-x": 16,
        },
      },
      { selector: 'node[type = "item"].expanded', style: { "border-color": "#1f2328", "border-width": 2 } },
      { selector: 'node[type = "item"].stub', style: { "border-style": "dashed", "color": "#656d76" } },
      { selector: "node.focus", style: { "border-color": "#b5651d", "border-width": 4, "font-weight": "bold" } },
      {
        selector: 'node[type = "source"]',
        style: {
          "width": 210,
          "height": 52,
          "font-size": 11,
          "text-max-width": 196,
          "background-color": "data(color)",
          "background-opacity": 0.1,
          "border-color": "data(color)",
          "border-width": 2,
        },
      },
      {
        // Monster renders vary in shape, so they are fitted into a box.
        selector: 'node[type = "source"].has-image',
        style: {
          "background-image": "data(image)",
          "background-image-crossorigin": "null",
          "background-image-opacity": 1,
          "background-fit": "contain",
          "background-width": 40,
          "background-height": 40,
          "background-position-x": 8,
          "background-position-y": "50%",
          "background-clip": "none",
          "text-max-width": 150,
          "text-margin-x": 20,
        },
      },
      { selector: 'node[type = "source"].expanded', style: { "background-opacity": 0.22 } },
      { selector: "node:selected", style: { "overlay-color": "#b5651d", "overlay-opacity": 0.15, "overlay-padding": 6 } },
      { selector: ".hidden", style: { "display": "none" } },
      {
        selector: "edge",
        style: {
          "curve-style": "bezier",
          "width": 1.5,
          "line-color": "#a8b1ba",
          "target-arrow-shape": "triangle",
          "target-arrow-color": "#a8b1ba",
          "arrow-scale": 0.9,
          "label": "data(label)",
          "font-size": 10,
          "min-zoomed-font-size": 8,  // labels appear once zoomed in enough to read
          "color": "#3d444d",
          "text-background-color": "#fbfaf7",
          "text-background-opacity": 0.9,
          "text-background-padding": 2,
        },
      },
      { selector: 'edge[role = "input"]', style: { "line-style": "dashed" } },
      {
        // A monster rolling a shared drop table.
        selector: 'edge[role = "roll"]',
        style: { "line-style": "dotted", "line-color": "#be185d", "target-arrow-color": "#be185d", "width": 2 },
      },
    ],
  });

  // Keep the dot grid in step with pan and zoom.
  const board = document.getElementById("board");
  cy.on("viewport", () => {
    const size = 24 * cy.zoom();
    const pan = cy.pan();
    board.style.backgroundSize = `${size}px ${size}px`;
    board.style.backgroundPosition = `${pan.x}px ${pan.y}px`;
  });

  enableButtonPanning(board);

  cy.on("tap", "node", (event) => select(event.target));
  cy.on("dbltap", "node", (event) => toggle(event.target));
}

// Right- or middle-button drag pans the board, even when it starts on a node.
// Listening in the capture phase on window means Cytoscape never sees these
// presses, so a node is not dragged or selected by them.
function enableButtonPanning(board) {
  const PAN_BUTTONS = new Set([1, 2]);  // 1 = middle, 2 = right
  let last = null;

  window.addEventListener("mousedown", (event) => {
    if (!PAN_BUTTONS.has(event.button) || !board.contains(event.target)) return;
    last = { x: event.clientX, y: event.clientY };
    board.style.cursor = "grabbing";
    event.preventDefault();  // stops the middle-button autoscroll icon
    event.stopPropagation();
  }, true);

  window.addEventListener("mousemove", (event) => {
    if (!last) return;
    cy.panBy({ x: event.clientX - last.x, y: event.clientY - last.y });
    last = { x: event.clientX, y: event.clientY };
    event.stopPropagation();
  }, true);

  window.addEventListener("mouseup", (event) => {
    if (!last || !PAN_BUTTONS.has(event.button)) return;
    last = null;
    board.style.cursor = "";
    event.stopPropagation();
  }, true);

  board.addEventListener("contextmenu", (event) => event.preventDefault());
}

function wireControls() {
  document.getElementById("search-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const text = document.getElementById("search").value.trim().toLowerCase();
    const target = data.search.get(text)
      || [...data.search.entries()].find(([key]) => key.includes(text))?.[1];
    if (target) go(target);
    else setStatus(`No item or source matches "${document.getElementById("search").value}".`);
  });

  // Keyboard shortcuts: T = Tidy, F = Fit, D / Delete / Backspace = remove
  // the selected node.
  // Ignored while typing in a box.
  const SHORTCUTS = { t: "tidy", f: "fit" };
  document.addEventListener("keydown", (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.target.closest("input, textarea, select, [contenteditable]")) return;
    if (event.key === "Delete" || event.key === "Backspace" || event.key.toLowerCase() === "d") {
      event.preventDefault();
      removeNodes(cy.$("node:selected"));
      return;
    }
    const button = SHORTCUTS[event.key.toLowerCase()];
    if (!button) return;
    event.preventDefault();
    document.getElementById(button).click();
  });

  document.getElementById("tidy").addEventListener("click", () => layout());
  document.getElementById("fit").addEventListener("click", () => cy.animate({ fit: { eles: cy.nodes().not(".hidden"), padding: 40 } }));

  document.getElementById("details").addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    const d = button.dataset;
    if (d.item) go({ type: "item", key: d.item });
    else if (d.source) go({ type: "source", key: d.source });
    else if (d.toggle) toggle(cy.getElementById(d.toggle));
    else if (d.remove) removeNodes(cy.getElementById(d.remove));
  });

  window.addEventListener("hashchange", () => {
    const target = fromHash();
    if (target) focusOn(target);
  });
}

async function main() {
  createBoard();
  wireControls();
  try {
    await loadData();
  } catch (error) {
    setStatus(error.message);
    document.getElementById("details").innerHTML = `<p class="warn">${escapeHtml(error.message)}</p>`;
    return;
  }
  buildFilters();
  focusOn(fromHash() || { type: "item", key: "Raw shark" });
}

main();
