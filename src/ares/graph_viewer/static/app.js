"use strict";

const elements = {
  main: document.querySelector("main"),
  status: document.querySelector("#status"),
  refreshed: document.querySelector("#refreshed"),
  runs: document.querySelector("#run-select"),
  pause: document.querySelector("#pause"),
  pauseLabel: document.querySelector("#pause-label"),
  assets: document.querySelector("#asset-list"),
  scroll: document.querySelector("#graph-scroll"),
  empty: document.querySelector("#graph-empty"),
  board: document.querySelector("#graph-board"),
  canvas: document.querySelector("#edges"),
  nodes: document.querySelector("#graph-nodes"),
  details: document.querySelector("#record-details"),
  counts: Object.fromEntries(["assets", "tested", "nodes", "anchors"].map(
    key => [key, document.querySelector("#count-" + key)]
  )),
};

const state = {
  data: null,
  signature: "",
  run: null,
  selection: null,
  paused: false,
  timer: 0,
  request: null,
  layouts: new Map(),
};

const typeLabels = {
  root_domain: "Root domain",
  ip: "IP address",
  subdomain: "Subdomain",
  app: "Application",
  service: "Service",
  endpoint: "Endpoint",
};

const nodeLabels = {
  begin: "Start", goal: "Goal", intent: "Intent", fact: "Fact", finding: "Finding", hint: "Hint",
};

const edgeLabels = {
  spawns: "spawns", derived_from: "derived from", yields: "yields",
  proves: "proves", produces: "produces",
};

const card = { width: 158, height: 64, column: 262, row: 86, margin: 22 };

function html(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function readable(value) {
  return value ? value.replaceAll("_", " ").replace(/^./, c => c.toUpperCase()) : "";
}

function nodeStatus(node) {
  return [...new Set([node.state, node.confidence, node.verdict].filter(Boolean))]
    .map(readable).join(" · ");
}

function recordName(panel, record) {
  const label = panel === "asset" ? typeLabels[record.type] : nodeLabels[record.kind];
  return label + " " + record.id;
}

function key(panel, id) {
  return panel + ":" + id;
}

function pill(text) {
  return html("span", "pill", text);
}

function buttonFor(panel, record, className) {
  const button = html("button", className);
  button.type = "button";
  button.dataset.record = key(panel, record.id);
  return button;
}

function currentLayout(data) {
  if (!state.layouts.has(data.run)) state.layouts.set(data.run, new Map());
  return state.layouts.get(data.run);
}

function positionRecords(data) {
  const positions = currentLayout(data);
  const incoming = new Map(data.nodes.map(node => [node.id, []]));
  const children = new Map(data.nodes.map(node => [node.id, []]));
  for (const edge of data.edges) {
    incoming.get(edge.target)?.push(edge.source);
    children.get(edge.source)?.push(edge.target);
  }

  const usedRows = new Map();
  for (const { column, row } of positions.values()) {
    usedRows.set(column, Math.max(usedRows.get(column) || 0, row + 1));
  }

  const remaining = data.nodes.filter(node => !positions.has(node.id));
  const unmet = new Map(remaining.map(node => [
    node.id, incoming.get(node.id).filter(parent => !positions.has(parent)).length,
  ]));
  const queue = remaining.filter(node => unmet.get(node.id) === 0).map(node => node.id);
  function place(id) {
    const column = incoming.get(id).reduce((largest, parent) => {
      return Math.max(largest, (positions.get(parent)?.column ?? -1) + 1);
    }, 0);
    const row = usedRows.get(column) || 0;
    usedRows.set(column, row + 1);
    positions.set(id, { column, row, x: card.margin + column * card.column,
      y: card.margin + row * card.row });
  }

  for (let i = 0; i < queue.length; i += 1) {
    const id = queue[i];
    place(id);
    for (const child of children.get(id)) {
      if (!unmet.has(child)) continue;
      const count = unmet.get(child) - 1;
      unmet.set(child, count);
      if (count === 0) queue.push(child);
    }
  }
  // Historical data may contain a cycle. Every record should remain selectable.
  for (const node of remaining) {
    if (!positions.has(node.id)) place(node.id);
  }
  return positions;
}

function renderAssets(data) {
  const scroll = elements.assets.scrollTop;
  const groups = new Map(Object.keys(typeLabels).map(type => [type, []]));
  for (const asset of data.assets) groups.get(asset.type)?.push(asset);
  const content = document.createDocumentFragment();
  for (const [type, assets] of groups) {
    if (!assets.length) continue;
    const group = html("section", "asset-group");
    const heading = html("h3", null, typeLabels[type]);
    heading.append(html("span", null, String(assets.length)));
    group.append(heading);
    for (const asset of assets) {
      const button = buttonFor("asset", asset, "record asset-record");
      const badge = pill(asset.tested ? "Tested" : "Referenced");
      badge.dataset.tested = String(asset.tested);
      button.append(html("span", "record-label", recordName("asset", asset)), badge);
      group.append(button);
    }
    content.append(group);
  }
  if (!data.assets.length) content.append(html("p", "empty", "No assets recorded for this run."));
  elements.assets.replaceChildren(content);
  elements.assets.scrollTop = scroll;
}

function renderNodes(data) {
  elements.empty.hidden = !!data.nodes.length;
  elements.board.hidden = !data.nodes.length;
  elements.empty.textContent = data.run ? "No exploration records in this run." : "Waiting for records.";
  if (!data.nodes.length) {
    elements.nodes.replaceChildren();
    return;
  }

  const positions = positionRecords(data);
  const content = document.createDocumentFragment();
  let width = 0;
  let height = 0;
  for (const node of data.nodes) {
    const { x, y } = positions.get(node.id);
    width = Math.max(width, x + card.width + card.margin + 22);
    height = Math.max(height, y + card.height + card.margin);
    const button = buttonFor("node", node, "record graph-record");
    button.dataset.kind = node.kind;
    button.style.left = x + "px";
    button.style.top = y + "px";
    const status = nodeStatus(node);
    button.append(html("span", "record-label", recordName("node", node)));
    if (status) button.append(pill(status));
    content.append(button);
  }
  elements.board.style.width = width + "px";
  elements.board.style.height = height + "px";
  elements.nodes.replaceChildren(content);
}

function describeSelection(data) {
  const selection = state.selection;
  if (!selection) return null;
  const [panel, idText] = selection.split(":");
  const id = Number(idText);
  const record = (panel === "node" ? data.nodes : data.assets).find(item => item.id === id);
  if (!record) return null;
  const links = data.anchors.flatMap(anchor => {
    if (panel === "asset" && anchor.asset === id) return [key("node", anchor.node)];
    if (panel === "node" && anchor.node === id) return [key("asset", anchor.asset)];
    return [];
  });
  const incoming = panel === "node" ? data.edges.filter(edge => edge.target === id) : [];
  const outgoing = panel === "node" ? data.edges.filter(edge => edge.source === id) : [];
  return { panel, record, links, incoming, outgoing };
}

function addLinkGroup(container, title, links, emptyMessage) {
  const section = html("section", "detail-group");
  section.append(html("h3", null, title));
  if (links.length) {
    const list = html("ul", "detail-links");
    for (const link of links) {
      const item = html("li");
      const button = html("button", "record detail-link", link.label);
      button.type = "button";
      button.dataset.record = link.key;
      item.append(button);
      list.append(item);
    }
    section.append(list);
  } else {
    section.append(html("p", null, emptyMessage));
  }
  container.append(section);
}

function renderSelection() {
  const data = state.data;
  const selection = data && describeSelection(data);
  if (!selection) state.selection = null;
  const emphasized = new Set(selection?.links);
  if (selection) {
    for (const edge of selection.incoming) emphasized.add(key("node", edge.source));
    for (const edge of selection.outgoing) emphasized.add(key("node", edge.target));
  }
  for (const button of document.querySelectorAll(".record[data-record]")) {
    button.setAttribute("aria-pressed", String(button.dataset.record === state.selection));
    button.dataset.related = String(emphasized.has(button.dataset.record));
  }

  if (!selection) {
    elements.details.replaceChildren(html("p", "empty",
      "Select an asset or exploration record to follow its stored links."));
    scheduleDrawing();
    return;
  }

  const { panel, record, links, incoming, outgoing } = selection;
  const content = html("div", "details-content");
  const summary = html("div", "detail-group");
  const summaryText = panel === "asset" ? (record.tested ? "Tested" : "Referenced") :
    nodeStatus(record);
  summary.append(html("h3", "record-title", recordName(panel, record)),
    html("p", null, summaryText || "State unavailable"));
  content.append(summary);

  function nameOf(recordKey) {
    const [kind, id] = recordKey.split(":");
    const entries = kind === "node" ? data.nodes : data.assets;
    return recordName(kind, entries.find(entry => entry.id === Number(id)));
  }
  if (panel === "node") {
    addLinkGroup(content, "Incoming", incoming.map(edge => {
      const target = key("node", edge.source);
      return { key: target, label: nameOf(target) + " → " + edgeLabels[edge.relation] };
    }), "No incoming relations.");
    addLinkGroup(content, "Outgoing", outgoing.map(edge => {
      const target = key("node", edge.target);
      return { key: target, label: edgeLabels[edge.relation] + " → " + nameOf(target) };
    }), "No outgoing relations.");
  }
  addLinkGroup(content, "Cross-graph links", links.map(target => ({
    key: target, label: nameOf(target),
  })), "No stored links.");
  elements.details.replaceChildren(content);
  scheduleDrawing();
}

function draw() {
  const data = state.data;
  const width = elements.scroll.clientWidth;
  const height = elements.scroll.clientHeight;
  if (!data?.nodes.length || !width || !height) return;

  const canvas = elements.canvas;
  const scale = Math.min(window.devicePixelRatio || 1, 2);
  const left = elements.scroll.scrollLeft;
  const top = elements.scroll.scrollTop;
  canvas.style.left = left + "px";
  canvas.style.top = top + "px";
  canvas.style.width = width + "px";
  canvas.style.height = height + "px";
  canvas.width = Math.ceil(width * scale);
  canvas.height = Math.ceil(height * scale);
  const context = canvas.getContext("2d");
  if (!context) return;
  context.scale(scale, scale);
  context.translate(-left, -top);
  context.font = '11px "Segoe UI", system-ui, sans-serif';
  context.textAlign = "center";
  context.textBaseline = "middle";

  const positions = currentLayout(data);
  for (const edge of data.edges) {
    const from = positions.get(edge.source);
    const to = positions.get(edge.target);
    if (!from || !to) continue;

    const forward = from.x < to.x;
    const sameColumn = from.x === to.x;
    const sourceX = from.x + (forward || sameColumn ? card.width : 0);
    const targetX = to.x + (forward ? 0 : card.width);
    const y1 = from.y + card.height / 2;
    const y2 = to.y + card.height / 2;
    const middleX = sameColumn ? sourceX + 36 : (sourceX + targetX) / 2;
    const active = state.selection === key("node", edge.source)
      || state.selection === key("node", edge.target);
    const color = active ? "#126e64" : "#637f8c";

    context.strokeStyle = color;
    context.fillStyle = color;
    context.lineWidth = active ? 2 : 1.3;
    context.beginPath();
    context.moveTo(sourceX, y1);
    context.bezierCurveTo(middleX, y1, middleX, y2, targetX, y2);
    context.stroke();
    const arrow = middleX > targetX ? 1 : -1;
    context.beginPath();
    context.moveTo(targetX, y2);
    context.lineTo(targetX + arrow * 7, y2 - 4);
    context.lineTo(targetX + arrow * 7, y2 + 4);
    context.fill();

    const label = edgeLabels[edge.relation];
    const labelWidth = context.measureText(label).width + 8;
    const labelX = sameColumn ? middleX : (sourceX + targetX) / 2;
    const labelY = (y1 + y2) / 2 - (y1 === y2 ? 9 : 0);
    context.fillStyle = "#f8fafb";
    context.fillRect(labelX - labelWidth / 2, labelY - 7, labelWidth, 14);
    context.fillStyle = active ? "#105a52" : "#455f6b";
    context.fillText(label, labelX, labelY);
  }
}

let scheduledDraw = 0;
function scheduleDrawing() {
  if (scheduledDraw) return;
  scheduledDraw = requestAnimationFrame(() => {
    scheduledDraw = 0;
    draw();
  });
}

function render(data) {
  const focused = document.activeElement?.dataset.record;
  const wasDetailLink = document.activeElement?.classList.contains("detail-link");
  state.data = data;
  const signature = data.runs.map(run => run.id).join(",");
  if (elements.runs.dataset.runs !== signature) {
    elements.runs.dataset.runs = signature;
    const options = data.runs.map(run => new Option("Run " + run.id, run.id));
    elements.runs.replaceChildren(...(options.length ? options : [new Option("Waiting for records", "")]));
  }
  elements.runs.disabled = !data.runs.length || state.paused;
  elements.runs.value = data.run ?? "";
  elements.counts.assets.textContent = data.assets.length;
  elements.counts.tested.textContent = data.assets.filter(asset => asset.tested).length;
  elements.counts.nodes.textContent = data.nodes.length;
  elements.counts.anchors.textContent = data.anchors.length;
  renderAssets(data);
  renderNodes(data);
  renderSelection();
  if (focused) {
    const area = wasDetailLink ? elements.details : elements.main;
    area.querySelector('[data-record="' + focused + '"]')?.focus({ preventScroll: true });
  }
}

function setStatus(label, kind) {
  if (elements.status.textContent !== label) elements.status.textContent = label;
  elements.status.dataset.state = kind;
}

async function refresh() {
  clearTimeout(state.timer);
  if (state.paused) return;
  state.request?.abort();
  const controller = new AbortController();
  state.request = controller;
  const query = state.run === null ? "" : "?run=" + state.run;
  try {
    const response = await fetch("/snapshot" + query, {
      signal: controller.signal,
      cache: "no-store",
    });
    if (!response.ok) throw new Error("Snapshot request failed");
    const data = await response.json();
    if (state.paused || state.request !== controller) return;

    if (data.status === "ready") {
      const signature = JSON.stringify(data);
      if (state.data?.run !== data.run) state.selection = null;
      state.run = data.run;
      if (state.signature !== signature) {
        state.signature = signature;
        render(data);
      }
      const now = new Date();
      elements.refreshed.dateTime = now.toISOString();
      elements.refreshed.textContent = now.toLocaleTimeString();
      setStatus(data.run === null ? "Waiting" : "Live", data.run === null ? "waiting" : "live");
    } else if (data.status === "error") {
      setStatus("Read error", "error");
      if (!state.data) elements.empty.textContent = "Could not read the selected graph.";
    } else if (data.status === "busy" || state.data?.run != null) {
      setStatus("Stale", "waiting");
      if (!state.data) elements.empty.textContent = "Waiting for the graph to become readable.";
    } else {
      setStatus("Waiting", "waiting");
      elements.empty.textContent = "Waiting for a file-backed graph.";
    }
  } catch (error) {
    if (error.name !== "AbortError" && !state.paused && state.request === controller) {
      setStatus("Disconnected", "error");
    }
  } finally {
    if (state.request === controller) {
      state.request = null;
      if (!state.paused) state.timer = setTimeout(refresh, 950);
    }
  }
}

elements.main.addEventListener("click", event => {
  const button = event.target.closest("button[data-record]");
  if (!button || !state.data) return;
  state.selection = button.dataset.record;
  renderSelection();
  if (button.classList.contains("detail-link")) {
    const next = document.querySelector('.record[data-record="' + state.selection + '"]');
    next?.focus();
  }
});
elements.runs.addEventListener("change", () => {
  state.run = Number(elements.runs.value);
  refresh();
});
elements.pause.addEventListener("click", () => {
  state.paused = !state.paused;
  elements.pause.setAttribute("aria-pressed", String(state.paused));
  elements.pauseLabel.textContent = state.paused ? "Resume" : "Pause";
  elements.runs.disabled = state.paused || !state.data?.runs.length;
  if (state.paused) {
    clearTimeout(state.timer);
    state.request?.abort();
    setStatus("Paused", "paused");
  } else {
    refresh();
  }
});

elements.scroll.addEventListener("scroll", scheduleDrawing, { passive: true });
new ResizeObserver(scheduleDrawing).observe(elements.scroll);
refresh();
