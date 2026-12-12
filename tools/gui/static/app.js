"use strict";
const TOK = document.querySelector("meta[name=tok]").content;
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props);
  kids.forEach((k) => e.append(k));
  return e;
};

async function api(path, body) {
  const r = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: { "X-GUI-Token": TOK, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.status);
  return j;
}
function status(msg, cls = "") { const s = $("status"); s.textContent = msg; s.className = cls; }
async function guard(fn) { try { return await fn(); } catch (e) { status(e.message, "err"); alert(e.message); } }

// ------------------------------------------------------------------------------------------------ state
let cur = null;            // payload of the open map
let ctls = {};             // option name -> {get, set, orig, row}
let pendingWindow = null;  // window drawn for the open map (not saved yet)
let proposal = null, proposalPoints = [];
let job = null, tab = "log";

// ------------------------------------------------------------------------------------------------- map
const map = L.map("map").setView([40.4, -3.7], 6);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, attribution: "© OpenStreetMap contributors" }).addTo(map);
let curPoly = null, propPoly = null, drawRect = null, routeLine = null, markers = [];
let tool = null, dragStart = null;

function setTool(t) {
  tool = tool === t ? null : t;
  $("toolRect").style.fontWeight = tool === "rect" ? "bold" : "";
  $("toolRoute").style.fontWeight = tool === "route" ? "bold" : "";
  $("rtAdd").style.fontWeight = tool === "rtadd" ? "bold" : "";
  map.getContainer().style.cursor = tool ? "crosshair" : "";
  if (tool === "route") { clearProposal(); }
}
$("toolRect").onclick = () => setTool("rect");
$("toolRoute").onclick = () => setTool("route");
$("toolClear").onclick = () => { setTool(null); clearProposal(); };
$("margin").onchange = () => { if (proposalPoints.length > 1) proposeRoute(); };
$("goto").onchange = (e) => {
  const m = e.target.value.match(/(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)/);
  if (m) map.setView([+m[1], +m[2]], 11);
};

function clearProposal() {
  proposal = null; proposalPoints = [];
  [propPoly, drawRect, routeLine].forEach((l) => l && map.removeLayer(l));
  markers.forEach((m) => map.removeLayer(m));
  propPoly = drawRect = routeLine = null; markers = [];
  $("winInfo").textContent = ""; $("newbar").hidden = true;
}
map.on("mousedown", (e) => {
  if (tool !== "rect") return;
  clearProposal(); map.dragging.disable(); dragStart = e.latlng;
  drawRect = L.rectangle([dragStart, dragStart], { color: "#e80", weight: 1, dashArray: "4" }).addTo(map);
});
map.on("mousemove", (e) => { if (dragStart) drawRect.setBounds([dragStart, e.latlng]); });
map.on("mouseup", () => {
  if (!dragStart) return;
  map.dragging.enable(); dragStart = null;
  const b = drawRect.getBounds();
  if (b.getEast() === b.getWest()) return;
  guard(() => propose({ mode: "area", west: b.getWest(), south: b.getSouth(), east: b.getEast(), north: b.getNorth() }));
});
map.on("click", (e) => {
  if (tool === "lystart" || tool === "lyfinish") {
    const w = tool === "lystart" ? "start" : "finish";
    lyPick[w] = [e.latlng.lat, e.latlng.lng]; setTool(null); drawLayouts(); refreshLayoutUI(); return;
  }
  if (tool === "rtadd") { rtPts.push([e.latlng.lat, e.latlng.lng]); rtSel = rtPts.length - 1; rtDirty = true; drawRoute(); return; }
  if (tool !== "route") return;
  proposalPoints.push([e.latlng.lat, e.latlng.lng]);
  markers.push(L.marker(e.latlng).addTo(map));
  if (routeLine) map.removeLayer(routeLine);
  routeLine = L.polyline(proposalPoints, { color: "#e80" }).addTo(map);
  if (proposalPoints.length > 1) guard(proposeRoute);
});
const proposeRoute = () => propose({ mode: "route", points: proposalPoints, margin: +$("margin").value });

async function propose(body) {
  proposal = await api("/api/window", body);
  if (propPoly) map.removeLayer(propPoly);
  propPoly = L.polygon(proposal.polygon, { color: "#e80", fillOpacity: 0.08 }).addTo(map);
  $("winInfo").textContent = proposal.note;
  $("newbar").hidden = false;
  $("btnUseWin").hidden = !(cur && proposal.mode === "area");
  status("");
}
function showCurrent() {
  if (curPoly) map.removeLayer(curPoly);
  curPoly = null;
  if (cur && cur.polygon) {
    curPoly = L.polygon(cur.polygon, { color: "#27a", fillOpacity: 0.05 }).addTo(map);
    map.fitBounds(curPoly.getBounds().pad(0.2));
  }
}

$("btnNew").onclick = () => guard(async () => {
  if (!proposal) throw new Error("draw a rectangle or mark A and B first");
  const r = await api("/api/new", { id: $("newId").value.trim(), name: $("newName").value.trim(), window: proposal, points: proposalPoints });
  clearProposal(); setTool(null);
  await loadMaps(r.id); await openMap(r.id);
  status("created " + r.id, "ok");
});
$("btnUseWin").onclick = () => {
  if (!cur || !proposal) return;
  if (!confirm("Changing the window of an existing map: the downloads (data/) belong to the old one. " +
      "Delete data/ and download again after saving. Use it?")) return;
  pendingWindow = { x0: proposal.x0, y0: proposal.y0, w: proposal.w, h: proposal.h, crs: proposal.crs };
  ctls.WINDOW && ctls.WINDOW.show({ x0: proposal.x0, y0: proposal.y0, w: proposal.w, h: proposal.h });
  ctls.CRS && ctls.CRS.show(proposal.crs);
  status("window changed in the form: Save to write it", "ok");
};

// ------------------------------------------------------------------------------------------------- form
const norm = (v) => JSON.stringify(v);
function numOrStr(s) { const t = String(s).trim().replace(",", "."); return t !== "" && !isNaN(+t) ? +t : t; }

function control(o) {
  const dis = !o.editable;
  const v = o.value;
  const kind = o.kind;
  if (kind === "bool") {
    const i = el("input", { type: "checkbox", checked: !!v, disabled: dis });
    return { node: i, get: () => i.checked, show: (x) => (i.checked = x) };
  }
  if (kind === "int" || kind === "num" || kind === "str") {
    const i = el("input", { type: "text", value: v ?? "", disabled: dis });
    return { node: i, get: () => (kind === "str" ? i.value : i.value.trim() === "" ? null : numOrStr(i.value)), show: (x) => (i.value = x) };
  }
  if (kind === "choice") {
    const s = el("select", { disabled: dis });
    o.choices.forEach((c) => s.append(el("option", { value: c ?? "", textContent: c ?? "(none)" })));
    s.value = v ?? "";
    return { node: s, get: () => s.value || null, show: (x) => (s.value = x ?? "") };
  }
  if (kind === "strlist") {
    const i = el("input", { type: "text", value: (v || []).join(", "), disabled: dis });
    return { node: i, get: () => i.value.split(",").map((x) => x.trim()).filter(Boolean), show: (x) => (i.value = x.join(", ")) };
  }
  if (kind === "literal") {
    const t = el("textarea", { value: v ?? "", disabled: dis, spellcheck: false });
    t.rows = Math.min(10, Math.max(1, (v || "").split("\n").length));
    return { node: t, get: () => t.value, show: (x) => (t.value = x) };
  }
  if (kind === "dict") return dictControl(o, dis);
  return { node: el("span", { textContent: "?" }), get: () => v, show() {} };
}

function dictControl(o, dis) {
  const box = el("div");
  let mode = el("select", { disabled: dis });
  const v = o.value;
  if (o.auto) { [["auto", "Auto"], ["off", "No"], ["manual", "Manual"]].forEach(([k, t]) => mode.append(el("option", { value: k, textContent: t }))); }
  else if (o.nullable) { [["off", "Off"], ["manual", "On"]].forEach(([k, t]) => mode.append(el("option", { value: k, textContent: t }))); }
  mode.value = v === "auto" ? "auto" : v === null ? "off" : "manual";
  const grid = el("div", { className: "fields" });
  const ins = {};
  o.fields.forEach((f) => {
    let i;
    if (f.type === "bool") {
      i = el("select", { disabled: dis });
      [["", `(default ${f.default})`], ["true", "yes"], ["false", "no"]].forEach(([k, t]) => i.append(el("option", { value: k, textContent: t })));
      const x = v && typeof v === "object" ? v[f.key] : undefined;
      i.value = x === undefined ? "" : String(x);
    } else if (f.type === "choice") {
      i = el("select", { disabled: dis });
      i.append(el("option", { value: "", textContent: `(default ${f.default})` }));
      f.choices.forEach((c) => i.append(el("option", { value: c, textContent: c })));
      i.value = (v && typeof v === "object" && v[f.key]) || "";
    } else {
      const x = v && typeof v === "object" ? v[f.key] : undefined;
      i = el("input", { type: "text", disabled: dis, value: x ?? "", placeholder: f.default == null ? "" : String(f.default) });
    }
    ins[f.key] = i;
    grid.append(el("label", { textContent: f.key }), i);
  });
  const sync = () => (grid.hidden = mode.value !== "manual" && !(!o.nullable && !o.auto));
  // Off/Auto -> On: fill the fields with the real defaults (what the mapper uses), so the saved dict is complete and valid.
  // Fields the user already typed in (also before switching off) are kept.
  const fillDefaults = () => o.fields.forEach((f) => {
    const i = ins[f.key];
    if (f.default == null || i.dataset.touched || i.value !== "") return;
    i.value = f.type === "bool" ? String(f.default) : f.default;
  });
  mode.onchange = () => { if (mode.value === "manual") fillDefaults(); sync(); };
  grid.addEventListener("input", (e) => (e.target.dataset.touched = "1"));
  grid.addEventListener("change", (e) => (e.target.dataset.touched = "1"));
  if (o.nullable || o.auto) box.append(mode);
  box.append(grid); sync();
  const read = () => {
    if (o.nullable || o.auto) {
      if (mode.value === "auto") return "auto";
      if (mode.value === "off") return null;
    }
    const d = {};
    o.fields.forEach((f) => {
      const i = ins[f.key]; const s = i.value;
      if (s === "") return;
      d[f.key] = f.type === "bool" ? s === "true" : f.type === "num" || f.type === "int" ? numOrStr(s) : s;
    });
    return d;
  };
  const show = (x) => { mode.value = "manual"; o.fields.forEach((f) => { if (x && x[f.key] !== undefined) ins[f.key].value = x[f.key]; }); sync(); };
  if (o.preview) {
    const holder = el("div");
    if (cur.images.includes(o.preview)) holder.append(el("img", { className: "pv", src: imgUrl(o.preview) }));
    else holder.append(el("div", { className: "dim", textContent: `Preview ${o.preview}: not generated yet (run vineyards.py; shown here when it exists).` }));
    box.append(holder);
  }
  return { node: box, get: read, show };
}

function renderForm() {
  const f = $("form"); f.textContent = ""; ctls = {};
  const by = {};
  cur.options.forEach((o) => (by[o.group] = by[o.group] || []).push(o));
  if (cur.functions.length) f.append(el("p", { className: "dim", textContent: "Code in config.py, not editable here: " + cur.functions.join(", ") + "()" }));
  cur.groups.forEach((g, gi) => {
    if (!by[g]) return;
    const d = el("details", { open: gi < 2 }); d.append(el("summary", { textContent: g }));
    by[g].forEach((o) => {
      const c = control(o);
      const row = el("div", { className: "opt" });
      row.append(el("label", { className: "n", textContent: o.name + (o.in_file ? "" : " ·") }));
      if (o.kind === "bool") row.append(" ");
      row.append(c.node);
      if (o.help) row.append(el("div", { className: "help", textContent: o.help }));
      if (!o.editable) row.append(el("div", { className: "ro", textContent: o.reason }));
      const orig = o.editable ? norm(c.get()) : null;
      ctls[o.name] = { ...c, orig, row, o };
      const mark = () => row.classList.toggle("changed", o.editable && norm(c.get()) !== orig);
      row.addEventListener("input", mark); row.addEventListener("change", mark);
      d.append(row);
    });
    f.append(d);
  });
  const s = el("p", { className: "dim", textContent: "A dot after a name = not in config.py yet (default shown). Only changed options (yellow) are written." });
  f.append(s);
  if (pendingWindow) { ctls.WINDOW.show(pendingWindow); ctls.CRS.show(pendingWindow.crs); }
}

function collectChanges() {
  const ch = {};
  Object.entries(ctls).forEach(([n, c]) => { if (c.o.editable && norm(c.get()) !== c.orig) ch[n] = c.get(); });
  if (pendingWindow) { ch.WINDOW = { x0: pendingWindow.x0, y0: pendingWindow.y0, w: pendingWindow.w, h: pendingWindow.h }; ch.CRS = pendingWindow.crs; }
  return ch;
}

$("btnSave").onclick = () => guard(async () => {
  if (!cur) return;
  const ch = collectChanges();
  if (!Object.keys(ch).length) { status("nothing changed"); return; }
  const r = await api(`/api/map/${cur.id}/save`, { changes: ch });
  pendingWindow = null;
  await openMap(cur.id);
  status(r.saved.length ? `saved ${r.saved.join(", ")} (previous file: ${r.backup})` : "no value differs from the file", "ok");
});

// ---------------------------------------------------------------------------------------------- maps, runs
async function loadMaps(select) {
  const r = await api("/api/maps");
  $("ws").textContent = "workspace: " + r.workspace;
  const s = $("mapSel"); s.textContent = "";
  r.maps.forEach((m) => s.append(el("option", { value: m.id, textContent: m.id + (m.built ? " ✓" : m.network ? " ·net" : m.osm ? " ·osm" : "") })));
  if (select) s.value = select;
}
async function openMap(id) {
  cur = await api("/api/map/" + id);
  $("btnSave").disabled = false;
  renderForm(); showCurrent(); renderTabs(); lyPick = { start: null, finish: null }; loadRoute(); showNetwork(true);
  status("opened " + id);
}
$("btnOpen").onclick = () => guard(() => { pendingWindow = null; return openMap($("mapSel").value); });

function imgUrl(n) { return `/api/map/${cur.id}/img/${n}?tok=${encodeURIComponent(TOK)}&t=${Date.now()}`; }
function renderTabs() {
  const t = $("tabs"); t.textContent = "";
  ["log", ...(cur ? cur.images : [])].forEach((n) => {
    const b = el("button", { textContent: n === "log" ? "Log" : n.replace(".png", ""), className: n === tab ? "on" : "" });
    b.onclick = () => { tab = n; renderTabs(); };
    t.append(b);
  });
  $("log").hidden = tab !== "log"; $("imgbox").hidden = tab === "log";
  if (tab !== "log" && cur) $("img").src = imgUrl(tab);
}

const FROMS = ["osm", "dem", "horizon", "network", "ortho", "buildings", "widths", "terrain", "trees", "vines", "build", "refmap"];
FROMS.forEach((f) => $("fromSel").append(el("option", { value: f, textContent: "from " + f })));

async function runAction(act) {
  if (!cur) throw new Error("open a map first");
  if (Object.keys(collectChanges()).length && !confirm("There are unsaved changes in the form: commands read config.py from disk. Run anyway?")) return;
  const body = { action: act, from: $("fromSel").value || undefined, no_install: $("noInstall").checked };
  if (act === "generate" && !confirm(`Generate ${cur.id}: this compiles the track and installs it in AC (10–30 min, loads the PC). Continue?`)) return;
  const r = await api(`/api/map/${cur.id}/run`, body);
  job = r.job; tab = "log"; renderTabs(); $("log").textContent = ""; poll(0);
}
document.querySelectorAll("#runbar [data-act]").forEach((b) => (b.onclick = () => guard(() => runAction(b.dataset.act))));
$("btnStop").onclick = () => job && api(`/api/job/${job}/stop`, {});

async function poll(since) {
  let r;
  try { r = await api(`/api/job/${job}?since=${since}`); } catch (e) { status(e.message, "err"); return; }
  const log = $("log");
  const stick = log.scrollTop + log.clientHeight >= log.scrollHeight - 30;
  if (r.lines.length) log.append(r.lines.join("\n") + "\n");
  if (stick) log.scrollTop = log.scrollHeight;
  status(r.running ? `running: ${r.title}` : `finished: ${r.title} (exit ${r.code})`, r.running ? "" : r.code ? "err" : "ok");
  if (r.running) setTimeout(() => poll(r.next), 700);
  else if (cur) {
    const p = await api("/api/map/" + cur.id); cur.images = p.images; cur.has_network = p.has_network; renderTabs(); loadMaps($("mapSel").value);
    if (r.title.startsWith("network ") && r.code === 0) {
      cur.has_network = true;
      if (cur.layouts.items.length === 0 && cur.layouts.editable && rtPts.length > 1 && !rtDirty) {   // first start: A → B of the route
        try { const a = await api(`/api/map/${cur.id}/layout`, { auto: true }); await openMap(cur.id); status(`start "a_to_b" added automatically (first to last point of ROUTE, road ${a.layout.road})`, "ok"); return; }
        catch (e) { status(e.message, "err"); }
      }
      showNetwork(false);
    }
  }
}

// ------------------------------------------------------------------------------------- ROUTE editor
let rtPts = [], rtSel = -1, rtDirty = false, rtLayer = [], netLayer = [];
const pip = (pt, poly) => {          // point (lat, lng) inside polygon [[lat, lng]…]
  let c = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [yi, xi] = poly[i], [yj, xj] = poly[j];
    if ((yi > pt[0]) !== (yj > pt[0]) && pt[1] < ((xj - xi) * (pt[0] - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
};
function loadRoute() {
  const rt = cur.route;
  rtPts = rt.points.map((p) => p.slice()); rtSel = -1; rtDirty = false;
  $("routebar").hidden = !(cur.corridor || rtPts.length);
  ["rtAdd", "rtDel", "rtClear"].forEach((i) => ($(i).disabled = !rt.editable));
  drawRoute(true);
  $("layoutbar").hidden = false;
}
function drawRoute(fit) {
  rtLayer.forEach((l) => map.removeLayer(l)); rtLayer = [];
  const poly = cur && cur.polygon;
  let out = 0;
  if (rtPts.length > 1) {
    const line = L.polyline(rtPts, { color: "#e80", weight: 3, dashArray: "6 4" }).addTo(map);
    line.on("click", (e) => {
      if (tool !== "rtadd") return;
      L.DomEvent.stopPropagation(e);
      const q = map.latLngToLayerPoint(e.latlng); let best = 0, bd = 1e9;
      for (let i = 0; i < rtPts.length - 1; i++) {
        const d = L.LineUtil.pointToSegmentDistance(q, map.latLngToLayerPoint(rtPts[i]), map.latLngToLayerPoint(rtPts[i + 1]));
        if (d < bd) { bd = d; best = i; }
      }
      rtPts.splice(best + 1, 0, [e.latlng.lat, e.latlng.lng]); rtSel = best + 1; rtDirty = true; drawRoute();
    });
    rtLayer.push(line);
  }
  rtPts.forEach((p, i) => {
    const o = poly && !pip(p, poly); if (o) out++;
    const m = L.marker(p, { draggable: cur.route.editable, icon: L.divIcon({ className: "", iconSize: [22, 22],
      html: `<div class="pt${o ? " out" : ""}${i === rtSel ? " sel" : ""}">${i + 1}</div>` }) }).addTo(map);
    m.on("click", () => { rtSel = i; drawRoute(); });
    m.on("drag", (e) => { rtPts[i] = [e.latlng.lat, e.latlng.lng]; rtLayer[0] && rtPts.length > 1 && rtLayer[0].setLatLngs(rtPts); });
    m.on("dragend", () => { rtDirty = true; rtSel = i; drawRoute(); });
    rtLayer.push(m);
  });
  if (fit && rtPts.length && !(cur && cur.polygon)) map.fitBounds(L.latLngBounds(rtPts).pad(0.3));
  const msgs = [];
  if (!cur.route.editable) msgs.push(cur.route.reason);
  else if (!rtPts.length) msgs.push("no points: ROUTE is empty. Use Add point and click on the road: first A, then B (and points between to force the way).");
  else msgs.push(`${rtPts.length} point(s)` + (rtDirty ? " — not saved" : ""));
  if (out) msgs.push(`${out} point(s) (red) outside the window: the road beyond it is cut. Recalculate the window or move them.`);
  $("rtInfo").textContent = msgs.join(" · "); $("rtInfo").className = out ? "warn" : "dim";
  $("rtWin").hidden = !(out || (cur.corridor && rtPts.length > 1 && rtDirty));
  $("rtSave").disabled = !(rtDirty && cur.route.editable);
  refreshLayoutUI(); drawLayouts();
  if (cur.layouts_empty && cur.corridor) msgs.push("LAYOUTS is empty: the build needs a start");
  $("rtInfo").textContent = msgs.join(" · ");
}
// ------------------------------------------------------------------------------------- LAYOUTS (starts)
let lyPick = { start: null, finish: null }, lyLayer = [];
function fillSel(sel, first) {
  const keep = sel.value; sel.textContent = "";
  first.forEach(([v, t]) => sel.append(el("option", { value: v, textContent: t })));
  rtPts.forEach((_, i) => sel.append(el("option", { value: "p" + i, textContent: `route point ${i + 1}` })));
  sel.append(el("option", { value: "map", textContent: lyPick[sel === $("lyStartSel") ? "start" : "finish"] ? "picked on the map" : "click on the map…" }));
  if ([...sel.options].some((o) => o.value === keep)) sel.value = keep;
}
function refreshLayoutUI() {
  if (!cur) return;
  fillSel($("lyStartSel"), []);
  fillSel($("lyFinishSel"), [["none", "none (free start)"]]);
  const L = cur.layouts, ed = L.editable;
  const list = $("lyList"); list.textContent = "";
  if (!L.items.length) list.append(el("span", { className: "warn", textContent: "none — the build needs at least one " }));
  L.items.forEach((x) => {
    const chip = el("span", { className: "chip", textContent: `${x.default ? "★ " : ""}${x.name} (${x.road}${x.finish ? ", timed" : ""}) ` });
    if (ed) chip.append(el("a", { textContent: "×", href: "#", title: "delete", onclick: (ev) => { ev.preventDefault(); delLayout(x.id); } }));
    list.append(chip);
  });
  $("lyAdd").disabled = !ed;
  $("lyInfo").textContent = ed ? "" : "LAYOUTS is code or has comments: edit it in config.py";
}
$("lyStartSel").onchange = () => { if ($("lyStartSel").value === "map") { setTool(null); setTool("lystart"); } };
$("lyFinishSel").onchange = () => { if ($("lyFinishSel").value === "map") { setTool(null); setTool("lyfinish"); } };
function lyPoint(w) {
  const v = $(w === "start" ? "lyStartSel" : "lyFinishSel").value;
  if (v === "none") return null;
  if (v === "map") { if (!lyPick[w]) throw new Error(`click the ${w} on the map first`); return lyPick[w]; }
  return rtPts[+v.slice(1)];
}
function drawLayouts() {
  lyLayer.forEach((l) => map.removeLayer(l)); lyLayer = [];
  if (!cur) return;
  cur.layouts.items.forEach((x) => {
    lyLayer.push(L.circleMarker(x.start, { radius: 7, color: "#080", fillOpacity: 0.9 }).bindTooltip(`start: ${x.name} (${x.road})`).addTo(map));
    if (x.finish) lyLayer.push(L.circleMarker(x.finish, { radius: 7, color: "#c00", fillOpacity: 0.9 }).bindTooltip(`finish: ${x.name}`).addTo(map));
  });
  [["start", "#4a4"], ["finish", "#d66"]].forEach(([w, c]) => lyPick[w] && lyLayer.push(L.circleMarker(lyPick[w], { radius: 5, color: c, dashArray: "3", fillOpacity: 0.3 }).addTo(map)));
}
$("lyAdd").onclick = () => guard(async () => {
  if (rtDirty) throw new Error("save the route first (Save route)");
  const a = lyPoint("start"); if (!a) throw new Error("choose the start");
  const r = await api(`/api/map/${cur.id}/layout`, { start: a, finish: lyPoint("finish"), name: $("lyName").value });
  $("lyName").value = "";
  await openMap(cur.id);
  status(`start "${r.id}" added on ${r.layout.road}` + (r.far > 100 ? ` (${r.far} m from the road: check the point)` : ""), "ok");
});
const delLayout = (id) => guard(async () => {
  if (!confirm(`Delete the start "${id}"?`)) return;
  await api(`/api/map/${cur.id}/layout_del`, { id });
  await openMap(cur.id);
});

$("rtAdd").onclick = () => setTool("rtadd");
$("rtDel").onclick = () => {
  if (!rtPts.length) return;
  rtPts.splice(rtSel >= 0 ? rtSel : rtPts.length - 1, 1); rtSel = -1; rtDirty = true; drawRoute();
};
$("rtClear").onclick = () => { if (rtPts.length && confirm("Delete all the points of ROUTE?")) { rtPts = []; rtSel = -1; rtDirty = true; drawRoute(); } };
$("rtSave").onclick = () => guard(async () => {
  const r = await api(`/api/map/${cur.id}/route`, { points: rtPts });
  setTool(null);
  await openMap(cur.id);
  status(r.saved.length ? `ROUTE saved (previous file: ${r.backup})` : "ROUTE unchanged", "ok");
});
$("rtWin").onclick = () => guard(async () => {
  if (rtPts.length < 2) throw new Error("mark at least two points");
  const p = await api("/api/window", { mode: "route", points: rtPts, margin: +$("margin").value });
  if (!confirm(`New window ${p.note} (margin ${p.margin} km).\nThe downloads (data/) belong to the old window: delete data/ and download again after saving. Use it?`)) return;
  pendingWindow = { x0: p.x0, y0: p.y0, w: p.w, h: p.h, crs: p.crs };
  ctls.WINDOW && ctls.WINDOW.show({ x0: p.x0, y0: p.y0, w: p.w, h: p.h });
  ctls.CRS && ctls.CRS.show(p.crs);
  status("window changed in the form: Save to write it (then Save route if the points changed)", "ok");
});
$("rtView").onclick = () => guard(async () => {
  if (rtDirty) throw new Error("save the route first (Save route)");
  if (!rtPts.length) throw new Error("ROUTE has no points");
  await runAction("network");
});
async function showNetwork(quiet) {
  netLayer.forEach((l) => map.removeLayer(l)); netLayer = [];
  if (!cur || !cur.has_network) return;
  try {
    const n = await api(`/api/map/${cur.id}/network`);
    n.lines.forEach((l) => netLayer.push(L.polyline(l.pts, { color: "#06c", weight: 5, opacity: 0.8 }).bindTooltip(`${l.ref || "?"} · ${l.km} km`).addTo(map)));
    if (!quiet || n.stale) status(`network.json: ${n.lines.length} stroke(s), ${n.km} km` + (n.stale ? " — OLDER than config.py: run network.py again" : ""), n.stale ? "err" : "ok");
  } catch (e) { if (!quiet) status(e.message, "err"); }
}

guard(() => loadMaps());
