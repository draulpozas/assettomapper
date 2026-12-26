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
function status(msg, cls = "") { const s = $("status"); s.textContent = msg; s.className = cls; }   // under the left view
async function guard(fn) { try { return await fn(); } catch (e) { status(e.message, "err"); alert(e.message); } }

// ------------------------------------------------------------------------------------------------ state
let cur = null;            // payload of the open map
let ctls = {};             // option name -> {get, set, orig, row}
let notices = [];           // what is wrong in the installation (country.json), whatever the map
let redraw = false;        // drawing a new window for the open (area) map
let jobAct = null, logClosed = false;
let proposal = null, proposalPoints = [], proposalBody = null;
let job = null, jobRunning = false, tab = "map";   // tab: view of the left column ("map", "progress" or a picture)
let side = null;                                      // tab of the right panel (null until the first map is opened)

// ------------------------------------------------------------------------------------------------- map
const map = L.map("map").setView([40.4, -3.7], 6);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, attribution: "© OpenStreetMap contributors" }).addTo(map);
// layers and legend sit on the map
const key = L.control({ position: "topright" });
key.onAdd = () => { const d = $("mapkey"); L.DomEvent.disableClickPropagation(d); L.DomEvent.disableScrollPropagation(d); return d; };
key.addTo(map);
let curPoly = null, propPoly = null, drawRect = null, routeLine = null, markers = [];
let tool = null, dragStart = null;

function setTool(t) {
  const was = tool;
  tool = tool === t ? null : t;
  if (was !== tool && (isSeg(was) || isSeg(tool))) segReset();
  $("toolRect").style.fontWeight = tool === "rect" ? "bold" : "";
  $("toolRoute").style.fontWeight = tool === "route" ? "bold" : "";
  $("rtAdd").style.fontWeight = tool === "rtadd" ? "bold" : "";
  $("lkAdd").style.fontWeight = tool === "linkadd" ? "bold" : "";
  $("znAdd").style.fontWeight = tool === "znadd" && znKind === "zone" ? "bold" : "";
  $("czAdd").style.fontWeight = tool === "znadd" && znKind === "crop" ? "bold" : "";
  $("wwPick").style.fontWeight = tool === "wwadd" ? "bold" : "";
  $("wwArea").style.fontWeight = tool === "wwarea" ? "bold" : "";
  $("fencePick").style.fontWeight = tool === "fenceadd" ? "bold" : "";
  $("loopAdd").style.fontWeight = tool === "loopadd" ? "bold" : "";
  if (typeof drawLinks === "function" && cur) { drawLinks(); refreshLayoutUI(); }
  map.getContainer().style.cursor = tool ? "crosshair" : "";
  if (tool === "route") { clearProposal(); }
  renderWarns();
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
  if (tool === "loopadd") { loopPts.push([e.latlng.lat, e.latlng.lng]); guard(loopCalc); return; }
  if (tool === "linkadd") { lkPts.push([e.latlng.lat, e.latlng.lng]); drawLinks(); return; }
  if (tool === "znadd") { znPts.push([e.latlng.lat, e.latlng.lng]); drawZones(); return; }
  if (tool === "rtadd") { rtPts.push([e.latlng.lat, e.latlng.lng]); rtSel = rtPts.length - 1; rtDirty = true; drawRoute(); return; }
  if (tool !== "route") return;
  proposalPoints.push([e.latlng.lat, e.latlng.lng]);
  markers.push(L.marker(e.latlng).addTo(map));
  if (routeLine) map.removeLayer(routeLine);
  routeLine = L.polyline(proposalPoints, { color: "#e80" }).addTo(map);
  if (proposalPoints.length > 1) guard(proposeRoute);
});
const proposeRoute = () => propose({ mode: "route", points: proposalPoints, margin: +$("margin").value });

// a country chosen by hand only counts for the window drawn: a new drawing detects it again
$("newCountry").onchange = () => guard(() => propose({ ...proposalBody, country: $("newCountry").value }));

async function propose(body) {
  proposal = await api("/api/window", cur ? { ...body, map_country: optValue("COUNTRY") } : body);
  proposalBody = body;
  const sel = $("newCountry");
  sel.replaceChildren(...(proposal.detected ? [] : [el("option", { value: "", textContent: "Unknown country" })]),
    ...proposal.countries.map(([code, name]) => el("option", { value: code, textContent: code === proposal.detected ? `${name} (detected)` : name })));
  sel.value = proposal.country || proposal.detected;
  if (propPoly) map.removeLayer(propPoly);
  propPoly = L.polygon(proposal.polygon, { color: "#e80", fillOpacity: 0.08, interactive: false }).addTo(map);
  $("winInfo").textContent = proposal.note;
  $("newbar").hidden = false;
  $("btnUseWin").hidden = !(cur && proposal.mode === "area");
  ["newCountryBox", "newId", "newName", "btnNew"].forEach((i) => ($(i).hidden = !!cur));
  $("newbar").querySelector("b").hidden = !!cur;
  status("");
}
function showCurrent(fit) {
  if (curPoly) map.removeLayer(curPoly);
  curPoly = null;
  if (cur && cur.polygon) {
    curPoly = L.polygon(cur.polygon, { color: "#27a", fillOpacity: 0.05, interactive: false }).addTo(map);
    if (fit) map.fitBounds(curPoly.getBounds().pad(0.2));
  }
}

$("btnNew").onclick = () => guard(async () => {
  if (!proposal) throw new Error("draw a rectangle or mark A and B first");
  const r = await api("/api/new", { id: $("newId").value.trim(), name: $("newName").value.trim(), window: proposal, points: proposalPoints });
  clearProposal(); setTool(null);
  await openMap(r.id); await loadMaps(r.id);
  status("created " + r.id, "ok");
});
$("btnUseWin").onclick = () => guard(async () => {
  if (!cur || !proposal) return;
  const p = proposal;
  if (await saveAll({ window: { x0: p.x0, y0: p.y0, w: p.w, h: p.h, crs: p.crs }, note: p.note })) endRedraw();
});
function startRedraw() {
  redraw = true; tab = "map"; renderTabs(); setTool(null); setTool("rect");
}
function endRedraw() { redraw = false; clearProposal(); setTool(null); renderTabs(); }
$("btnRedrawCancel").onclick = endRedraw;

// ------------------------------------------------------------------------------------- unsaved changes, dialogs
function ask(text, buttons) {          // buttons [[value, label]…], the first is the recommended one; Esc = ""
  return new Promise((res) => {
    const d = el("dialog", { className: "ask" }, el("p", { textContent: text }));
    const end = (v) => { d.close(); d.remove(); res(v); };
    buttons.forEach(([v, t], i) => d.append(el("button", { textContent: t, className: i ? "" : "primary", onclick: () => end(v) })));
    d.addEventListener("cancel", (e) => { e.preventDefault(); end(""); });
    document.body.append(d); d.showModal();
  });
}
const formDirty = () => !!cur && Object.keys(collectChanges()).length > 0;
function unsaved() {                   // what would be lost by leaving the map
  if (!cur) return [];
  const out = [];
  if (formDirty()) out.push("config");
  if (rtDirty) out.push("route");
  if (loopPts.length) out.push("AI loop");
  if (znEdit !== null && znPts.length) out.push(znKind === "crop" ? "crop parcel being drawn" : "zone being drawn");
  if (lkPts.length) out.push("link being drawn");
  if (typeof sg !== "undefined" && sg && sgDirty()) out.push("direction towns");
  return out;
}
function markDirty() {
  const u = unsaved();
  $("dirty").textContent = u.length ? "● not saved: " + u.join(", ") : "";
  $("btnSave").disabled = building() || !(formDirty() || rtDirty);
  $("btnSave").title = building() ? BUILDING_NOTE : "";
  setTitle();
}
// the tab title says what runs and how the last command ended (until the next click or key)
const JOB_NAMES = { fetch_osm: "map data", fetch_dem: "elevation", fetch_ortho: "photo", generate: "build", dryrun: "dry run", trees_preview: "species preview" };
let jobMark = "";
function setTitle() {
  document.title = jobMark + (cur ? (unsaved().length ? "● " : "") + cur.id + " — " : "") + "AssettoMapper";
}
function markJob(title, running, code) {
  const act = title.split(" ")[0], name = JOB_NAMES[act] || act;
  const pct = act === "generate" && pg && pg.pct !== undefined ? ` ${pg.pct} %` : "";
  jobMark = running ? `⏳ ${name}${pct} · ` : code ? `✗ ${name} failed · ` : `✓ ${name} done · `;
  setTitle();
}
["pointerdown", "keydown"].forEach((ev) => window.addEventListener(ev, () => { if (jobMark && !jobRunning) { jobMark = ""; setTitle(); } }, true));
const building = () => jobRunning && jobAct === "generate";
const BUILDING_NOTE = "The map is being built: nothing can be saved until it ends (or you press Stop)";
// while a command runs: no other command, and no other map
function lockUI() {
  markDirty(); $("rtSave").disabled = building() || !(rtDirty && cur && cur.route.editable);
  const busy = jobRunning, why = "A command is running: wait for it or press Stop";
  [$("mapSel"), $("btnNewMap"), $("btnDelete"), $("candDl"), $("pgResume"), ...document.querySelectorAll("[data-act], .run")].forEach((b) => {
    if (b.dataset.title === undefined) b.dataset.title = b.title;
    if (busy) { if (!b.disabled) { b.disabled = true; b.dataset.locked = "1"; } b.title = why; }
    else if (b.dataset.locked) { b.disabled = false; delete b.dataset.locked; b.title = b.dataset.title; }
    else if (b.title === why) b.title = b.dataset.title;
  });
  const no = !cur ? "Open a map first" : busy ? why : !cur.built ? "The map is not built yet: the first build already includes its starts"
    : !cur.layouts.items.length ? "Add at least one start first" : "";
  $("lyUpdate").disabled = !!no; $("lyUpdate").classList.toggle("hot", startsOnly());
  $("lyUpdate").title = no || "Put the starts, the AI loop and the traffic as they are now in the built track and install it in AC, without building the map again";
}
window.addEventListener("beforeunload", (e) => { if (unsaved().length) e.preventDefault(); });
async function mayLeave() {
  const u = unsaved();
  if (!u.length) return true;
  const canSave = formDirty() || rtDirty;
  const v = await ask(`${cur.id} has changes that are not saved: ${u.join(", ")}.`,
    [...(canSave ? [["save", "Save and continue"]] : []), ["drop", "Discard them"], ["", "Cancel"]]);
  if (v === "save") return saveAll({});
  return v === "drop";
}

// ------------------------------------------------------------------------------------------------ save
const optValue = (n) => (cur.options.find((o) => o.name === n) || {}).value;
const outsideWindow = () => (cur && cur.polygon ? rtPts.filter((p) => !pip(p, cur.polygon)).length : 0);
// the window the route needs: the box of the points plus the margin; grown = never smaller than the present one
async function routeWindow(grown) {
  const p = await api("/api/window", { mode: "route", points: rtPts, margin: +$("margin").value });
  const w = optValue("WINDOW");
  if (grown && w && p.crs === optValue("CRS")) {
    const x0 = Math.min(+w.x0, p.x0), y0 = Math.min(+w.y0, p.y0);
    const x1 = Math.max(+w.x0 + +w.w, p.x0 + p.w), y1 = Math.max(+w.y0 + +w.h, p.y0 + p.h);
    Object.assign(p, { x0, y0, w: x1 - x0, h: y1 - y0 });
  }
  return p;
}
const km = (p) => `${Math.round(p.w / 1000)} × ${Math.round(p.h / 1000)} km`;
const DATA_NOTE = "Downloads that still fit are reused: photo blocks and building footprints, and also map data and elevation if the new window is inside the present one. The rest is downloaded again. The old files stay in _old/data_<date>: nothing is deleted.";
// saves the form and the route (and a new window, if asked for or needed). false = cancelled
async function saveAll({ window: win = null, note = "", fit = false }) {
  const ch = collectChanges();
  let route = rtDirty && cur.route.editable;
  if (win) {
    if (!(await ask(`Change the window of ${cur.id} to ${note || km(win)}?\n\n${DATA_NOTE}`, [["yes", "Change and save"], ["", "Cancel"]]))) return false;
  } else if (fit) {
    win = await routeWindow(false);
    if (!(await ask(`Make the window ${km(win)} (the box of the route plus ${win.margin} km) and save?\n\n${DATA_NOTE}`, [["yes", "Change and save"], ["", "Cancel"]]))) return false;
    route = cur.route.editable;
  } else if (route && cur.corridor && rtPts.length > 1 && outsideWindow()) {
    const p = await routeWindow(true);
    const v = await ask(`${outsideWindow()} point(s) of the route are outside the window, so the road would be cut there.\n\nEnlarge the window to ${km(p)}? ${DATA_NOTE}`,
      [["big", "Enlarge and save"], ["keep", "Save without enlarging"], ["", "Cancel"]]);
    if (!v) return false;
    if (v === "big") win = p;
  }
  if (!win && !route && !Object.keys(ch).length) { status("nothing to save"); return true; }
  const done = [];
  if (Object.keys(ch).length) done.push(...(await api(`/api/map/${cur.id}/save`, { changes: ch })).saved);
  let moved = null, kept = [];
  if (win) {
    const r = await api(`/api/map/${cur.id}/window`, { window: win, points: route ? rtPts : null, main_roads: $("rtMain").checked, exact: $("rtExact").checked });
    done.push(...r.saved); moved = r.moved; kept = r.kept || [];
    pgReset();
  } else if (route) done.push(...(await api(`/api/map/${cur.id}/route`, { points: rtPts, main_roads: $("rtMain").checked, exact: $("rtExact").checked })).saved);
  rtDirty = false; setTool(null);
  await openMap(cur.id);
  status(done.length ? `saved ${[...new Set(done)].join(", ")}` + (moved ? (kept.length ? `; reused: ${kept.join(", ")}` : "") + `; the rest of the old downloads is in ${moved}` : " (previous file: config.py.bak)") : "no value differs from the file", "ok");
  return true;
}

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
    o.choices.forEach((c) => s.append(el("option", { value: c ?? "", textContent: (o.labels && o.labels[c]) || (c ?? "(none)") })));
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

// General tab: [option, label, muted description, names of the values of a selector]
const GENERAL = [
  ["TRACK_NAME", "Track name"],
  ["TRACK_NAME_SHORT", "Short name", "Shown in Content Manager and in the game."],
  ["CITY", "Place", "Town or area of the track, shown in Content Manager."],
  ["COUNTRY", "Country"],
  ["UI_LANG", "Description language", "Language of the automatic sentences of the track description.", { en: "English", es: "Español" }],
  ["SEASON", "Season", "Autumn regrades the colours of the photo and of the vegetation. After changing it, generate «from terrain».",
    { summer: "Summer", autumn: "Autumn" }],
  ["BUILDING_STYLE", "House style"],
  ["BUILDINGS_SOURCE", "Buildings from", "The cadastre draws towns more completely but is a long download. Spain only; the Basque " +
    "provinces and Navarre keep their own: Álava and Navarre need CATASTRO_SOURCE in Advanced config, Biscay and Gipuzkoa are not " +
    "supported yet. After changing it, generate «from buildings».", { osm: "OpenStreetMap", catastro: "Cadastre (Spain)" }],
  ["HORIZON", "Distant mountains", "Low-resolution relief and photo up to 15 km around. An extra download: after turning it on, " +
    "generate «from horizon»."],
  ["AI_LINE", "AI opponents", "Only needed to race against the AI, and for the TV cameras (F3)."],
  ["TV_CAMERAS", "TV cameras", "Cameras beside the road that follow the car (F3, and in replays). They need AI opponents on: " +
    "the game changes camera by the position of the car on the AI loop."],
  ["TRAFFIC", "Traffic", "CSP traffic: cars driving along the roads in every start."],
];
const GENERAL_NAMES = new Set(GENERAL.map((g) => g[0]));
const HORIZON_DEFAULT = { km: 15, res: 50, px: 128 };
// on/off over a dict option: the values the config already has are kept
function onOffControl(o, byDefault) {
  const i = el("input", { type: "checkbox", checked: !!o.value, disabled: !o.editable });
  return { node: i, get: () => (i.checked ? o.value || byDefault : null), show: (x) => (i.checked = !!x) };
}

function addOption(parent, o, c, label, help) {
  const row = el("div", { className: "opt" });
  row.append(el("label", { className: GENERAL_NAMES.has(o.name) ? "n plain" : "n", textContent: label }));
  if (o.kind === "bool" || c.node.type === "checkbox") row.append(" ");
  row.append(c.node);
  if (help) row.append(el("div", { className: "help", textContent: help }));
  if (!o.editable) row.append(el("div", { className: "ro", textContent: o.reason }));
  const orig = o.editable ? norm(c.get()) : null;
  ctls[o.name] = { ...c, orig, row, o };
  const mark = () => { row.classList.toggle("changed", o.editable && norm(c.get()) !== orig); markConfig(); };
  row.addEventListener("input", mark); row.addEventListener("change", mark);
  if (o.name === "CORRIDOR" || o.name === "HORIZON") { row.addEventListener("input", scheduleShape); row.addEventListener("change", scheduleShape); }
  parent.append(row);
}

// help text and names of the House style selector: the names of the styles and what Automatic gives here come with the map
function houseStyles() {
  const { names, here } = cur.building;
  const hint = here.length ? ` Here: ${here.map((s) => names[s] || s).join(", ")}.` : "";
  return ["Automatic gives each house the style of the region where it is." + hint +
    " After changing it, generate «from build».", { "": "Plain", auto: "Automatic (by region)", ...names }];
}

function renderGeneral() {
  const box = $("general"); box.textContent = "";
  const opt = (name) => cur.options.find((o) => o.name === name);
  GENERAL.forEach(([name, label, help, names]) => {
    const o = opt(name);
    if (!o) return;
    const c = name === "HORIZON" ? onOffControl(o, HORIZON_DEFAULT) : control(o);
    if (name === "BUILDING_STYLE") [help, names] = houseStyles();
    if (names) c.node.querySelectorAll("option").forEach((x) => (x.textContent = names[x.value] ?? x.textContent));
    if (name === "AI_LINE") {
      help += cur.loop.exists ? " It drives the loop below." : " It needs a loop: mark it below.";
      if (!cur.loop.exists && !c.get()) c.node.disabled = true;
    }
    addOption(box, o, c, label, help);
  });
  box.append(coverRow());
}

// Cover photo (covers/cover.jpg): uploaded at once, not part of the form's Save. The same limits are checked in cover.py.
const COVER_MAX = 25 * 1024 * 1024;
function coverRow() {
  const row = el("div", { className: "opt" });
  const msg = el("div", { className: "help" });
  const holder = el("div");
  const draw = () => {
    holder.textContent = "";
    if (cur.cover) holder.append(el("img", { className: "pv", src: `/api/map/${cur.id}/cover?tok=${encodeURIComponent(TOK)}&t=${Date.now()}` }));
  };
  const input = el("input", { type: "file", accept: "image/jpeg,image/png,image/webp" });
  const del = el("button", { textContent: "Remove", hidden: !cur.cover });
  const fail = (t) => { msg.textContent = t; msg.style.color = "#a33"; };
  input.onchange = async () => {
    const f = input.files[0]; input.value = "";
    if (!f) return;
    if (f.size > COVER_MAX) return fail(`The file is ${(f.size / 2 ** 20).toFixed(0)} MB; the limit is 25 MB.`);
    msg.style.color = ""; msg.textContent = "Uploading…";
    try {
      const data = await new Promise((ok, no) => {
        const r = new FileReader(); r.onload = () => ok(String(r.result).split(",")[1]); r.onerror = no; r.readAsDataURL(f);
      });
      const r = await api(`/api/map/${cur.id}/cover`, { data });
      cur.cover = true; del.hidden = false; draw();
      msg.textContent = `Saved (${r.width} × ${r.height} px${r.cropped ? ", cropped to 16:9 around the centre" : ""}). It reaches Content Manager the next time you press Update starts in AC (Spawns & Layouts) or generate.`;
    } catch (e) { fail(e.message); }
  };
  del.onclick = async () => {
    try { await api(`/api/map/${cur.id}/cover`, { remove: true }); cur.cover = false; del.hidden = true; draw(); msg.style.color = ""; msg.textContent = "Removed."; }
    catch (e) { fail(e.message); }
  };
  row.append(el("label", { className: "n plain", textContent: "Cover photo" }), " ", input, " ", del,
    el("div", { className: "help", textContent: "Shown in Content Manager and on the loading screen, for every start that has no cover of its own " +
      "(covers/<start>.jpg). JPEG, PNG or WebP, up to 25 MB, landscape (4:3 to 21:9) and at least 1280 × 720 px. It is cropped to 16:9 around " +
      "the centre, so keep what matters in the middle." }), msg, holder);
  draw();
  return row;
}

function renderForm() {
  const f = $("form"); f.textContent = ""; ctls = {};
  renderGeneral();
  const by = {};
  cur.options.forEach((o) => GENERAL_NAMES.has(o.name) || (by[o.group] = by[o.group] || []).push(o));
  if (cur.functions.length) f.append(el("p", { className: "dim", textContent: "Code in config.py, not editable here: " + cur.functions.join(", ") + "()" }));
  cur.groups.forEach((g, gi) => {
    if (!by[g]) return;
    const d = el("details", { open: gi < 2 }); d.append(el("summary", { textContent: g }));
    by[g].forEach((o) => addOption(d, o, control(o), o.name + (o.in_file ? "" : " ·"), o.help));
    f.append(d);
  });
  const s = el("p", { className: "dim", textContent: "A dot after a name = not in config.py yet (default shown). Only changed options (yellow) are written." });
  f.append(s);
}

function collectChanges() {
  const ch = {};
  Object.entries(ctls).forEach(([n, c]) => { if (c.o.editable && norm(c.get()) !== c.orig) ch[n] = c.get(); });
  return ch;
}

$("btnSave").onclick = () => guard(async () => { if (cur) await saveAll({}); });

// ---------------------------------------------------------------------------------------------- maps, runs
async function loadMaps(select) {
  const r = await api("/api/maps");
  $("ws").textContent = "workspace: " + r.workspace;
  notices = r.notices; renderWarns();
  const s = $("mapSel"); s.textContent = "";
  s.append(el("option", { value: "", textContent: "— open a map —" }));
  r.maps.forEach((m) => s.append(el("option", { value: m.id, textContent: m.id + (m.built ? " (built)" : "") })));
  s.value = cur ? cur.id : select || "";
}
async function openMap(id) {
  const other = !cur || cur.id !== id, before = JSON.stringify(cur && cur.polygon);
  cur = await api("/api/map/" + id);
  // frame the map only for another map or another window: any other reload leaves centre and zoom as they are
  const fit = other || JSON.stringify(cur.polygon) !== before;
  $("mapSel").value = id;
  if (other) {             // the chain options are of the map that was open: syncFull sets the ones of this one
    $("fromSel").value = ""; $("fullBox").checked = $("fullBox").disabled = false; autoFull = autoFrom = false;
  }
  if (other) { fromByHand = false; redraw = false; clearProposal(); setTool(null); znEdit = null; znPts = []; lkPts = []; loopReset(); }
  else if (loopPts.length) guard(loopCalc);
  if (other && !jobRunning) $("log").textContent = "";     // the output of another map's command would mislead here
  tab = "map"; renderTabs();                               // a hidden map frames nothing
  if (side === null) side = cur.corridor ? "route" : "roads";
  renderForm(); showCurrent(fit); renderTabs(); lyPick = { start: null, finish: null }; $("lyStartSel").value = ""; $("lyFinishSel").value = "none"; loadRoute(fit); showNetwork(true); loadRoads(); loadVeg();
  status("opened " + id);
  if (typeof loadFine === "function") loadFine();
  syncFull(); renderSide(); renderWarns(); renderSteps(); markDirty();
}
// the list shows the open map: choosing another one opens it
$("mapSel").onchange = () => guard(async () => {
  const id = $("mapSel").value;
  if (!(await mayLeave())) { $("mapSel").value = cur ? cur.id : ""; return; }
  if (id) await openMap(id); else closeMap();
});
function closeMap() {              // back to «new map»: nothing of a map left on screen
  map.closePopup(); setTool(null);
  cur = null; ctls = {}; side = null; redraw = false; tab = "map"; rtPts = []; rtSel = -1; rtDirty = false;
  znEdit = null; znPts = []; lkPts = []; lyPick = { start: null, finish: null };
  loopPts = []; loopNew = null;
  [rtLayer, netLayer, lyLayer, lkLayer, shapeLayer, znLayer, loopLayer].forEach((a) => a.splice(0).forEach((l) => map.removeLayer(l)));
  clearTimeout(shapeTimer); shapeSeq++; clearCandidates(); clearProposal(); growPreview(); fenceReset(); wwReset(); sgReset(); reliefClear(); pgReset(); issuesReset();
  if (curPoly) map.removeLayer(curPoly);
  curPoly = null;
  if (!jobRunning) $("log").textContent = "";
  $("legend").hidden = true; $("shapeInfo").textContent = ""; $("reliefInfo").textContent = "";
  $("form").textContent = ""; $("form").append(el("p", { className: "dim", textContent: "Draw the new map on the left, or choose one in the list above." }));
  $("mapSel").value = ""; status(""); renderTabs(); renderSide(); renderWarns(); renderSteps(); markDirty();
}
$("btnNewMap").onclick = () => guard(async () => { if (await mayLeave()) closeMap(); });
$("btnFolder").onclick = () => guard(async () => { await api(`/api/map/${cur.id}/open`, {}); });
$("btnDelete").onclick = () => guard(async () => {
  const id = cur.id;
  if (!(await ask(`Delete the map ${id}?\n\nIts whole folder (config, downloads, builds) goes to the Recycle Bin:\n${cur.path}\n\n` +
    "The track installed in Assetto Corsa is NOT uninstalled: remove it in Content Manager if you do not want it.",
    [["yes", "Delete map"], ["", "Cancel"]]))) return;
  await api(`/api/map/${id}/delete`, { confirm: id });
  closeMap();
  await loadMaps();
  status(`${id} deleted: its folder is in the Recycle Bin`, "ok");
});

function imgUrl(n) { return `/api/map/${cur.id}/img/${n}?tok=${encodeURIComponent(TOK)}&t=${Date.now()}`; }
function renderTabs() {
  const t = $("tabs"); t.textContent = "";
  ["map", ...(cur ? ["progress", ...cur.images] : []), ...(tab.startsWith("file:") ? [tab] : [])].forEach((n) => {
    const b = el("button", { textContent: n === "map" ? "Map" : n === "progress" ? "Build" : n.replace("file:", "").replace(/\.(png|txt)$/, ""), className: n === tab ? "on" : "" });
    b.onclick = () => { tab = n; renderTabs(); if (n === "progress") pgPoll(); };
    t.append(b);
  });
  const view = tab === "map" ? "view-map" : tab === "progress" ? "view-build" : "view-img";
  const cls = view + (cur ? " has-map" : "") + (redraw ? " redraw" : "");
  if ($("left").className !== cls) { $("left").className = cls; if (view === "view-map") map.invalidateSize(); }
  if (cur && tab.startsWith("file:")) guard(() => showFile(tab.slice(5)));
  else if (view === "view-img" && cur) { $("img").hidden = false; $("txtbox").hidden = true; $("img").src = imgUrl(tab); }
  if (tab === "progress") pgRender();
  renderLog();
}
// the map follows the size of its box (notices and log come and go under it)
new ResizeObserver(() => { if ($("map").clientHeight) map.invalidateSize(); }).observe($("map"));

// ------------------------------------------------------------------------------------- right panel: tabs
const SIDE = [["general", "General", null], ["route", "Route", "routebar"], ["roads", "Roads", "roadbar"], ["starts", "Spawns & Layouts", "layoutbar"], ["veg", "Vegetation", "vegbar"], ["fences", "Fences and walls", "fencebar"],
  ["widths", "Widths and bumps", "widthbar"], ["signs", "Signs", "signbar"], ["previews", "Previews", "pvbar"], ["rebuild", "Rebuild", "buildbar"], ["config", "Advanced config", null]];
const MAP_TABS = ["route", "roads", "starts", "veg", "fences", "widths", "signs"];     // their tools work on the map
function renderSide() {
  const has = (box) => !box || !$(box).hidden;                  // a box is hidden when the map has no use for it
  if (cur && !SIDE.some(([k, , box]) => k === side && has(box))) side = "roads";
  const nav = $("sidetabs"); nav.textContent = ""; nav.hidden = !cur;
  SIDE.forEach(([k, label, box]) => {
    if (!cur || !has(box)) return;
    const b = el("button", { textContent: label, className: k === side ? "on" : "", onclick: () => setSide(k) });
    b.dataset.k = k;
    nav.append(b);
  });
  document.querySelectorAll(".panel").forEach((p) => (p.hidden = p.dataset.tab !== (cur ? side : "config")));
  drawLoop();
  if (typeof fenceDraw === "function") fenceDraw();
  $("mapactions").hidden = !cur;
  markConfig();
}
function setSide(k) {
  side = k; renderSide(); $("right").scrollTop = 0;
  if (MAP_TABS.includes(k) && tab !== "map") { tab = "map"; renderTabs(); }
  if (k === "previews") guard(pvLoad);
  if (k === "rebuild") guard(planLoad);
}
function markConfig() {                  // unsaved changes of the form show on its tab, also while another one is open
  if (cur) {
    const changed = Object.keys(collectChanges());
    [["general", "General"], ["config", "Advanced config"]].forEach(([k, label]) => {
      const b = $("sidetabs").querySelector(`[data-k="${k}"]`);
      if (b) b.textContent = changed.some((n) => GENERAL_NAMES.has(n) === (k === "general")) ? label + " •" : label;
    });
  }
  markDirty();
}

// ------------------------------------------------------------------------------------------------ step bar
const outdated = () => (cur && cur.built ? cur.outdated || [] : []);
// only LAYOUTS, the AI loop or the traffic changed: the step «layouts» is enough
const startsOnly = () => outdated().length > 0 && !!cur.starts_only;
// a new network needs the whole chain: the default one keeps the terrain and widths of the old roads
const outdatedNote = () => startsOnly() ? "Only the starts changed (or the AI loop or traffic): press «Update starts in AC» in the Spawns & Layouts tab; no need to build the map again."
  : `${outdated().join(", ")} changed after the last build: generate again` +
  (outdated().includes("network.json") ? " with «full» (ticked below the map)." : ".");
let autoFull = false;
let autoFrom = false, fromByHand = false;        // «from layouts» chosen by syncFull; chain options touched by the user since then
function syncFull() {
  const before = JSON.stringify(buildOpts());
  // a map never built needs the whole chain and its downloads; so does a new network
  const need = !!cur && (!cur.built || outdated().includes("network.json"));
  if (need) { $("fullBox").checked = true; autoFull = true; } else if (autoFull) { $("fullBox").checked = false; autoFull = false; }
  const sel = $("fromSel");
  if (!startsOnly()) {
    if (autoFrom && sel.value === "layouts") sel.value = "";
    autoFrom = fromByHand = false;
  } else if (!fromByHand && !sel.value && !$("fullBox").checked) { sel.value = "layouts"; autoFrom = true; }
  $("fullBox").disabled = !!sel.value;
  if (side === "rebuild" && JSON.stringify(buildOpts()) !== before) guard(planLoad);
}
// what there is to do, in order, and where each thing is done
function stepList() {
  const corr = cur ? cur.corridor : null;
  const tabTo = (k) => () => setSide(k);
  const again = (act) => async () => {
    if (rtDirty) throw new Error("save the route first");
    await runAction(act);
  };
  const has = (k) => !!cur && !!cur[k];
  // a step that runs a command is done only if its files are there AND its last command ended with exit code 0
  const ok = (id, done) => done && !(cur && (cur.failed_acts || []).includes(id));
  const s = [];
  // runs = the step starts a command; a finished one of those cannot be clicked (nothing to do, and no work to undo)
  const add = (id, name, done, hint, go, old = false, runs = false) => s.push({ id, name, done, hint, go, old, runs });
  add("area", corr === false ? "Window" : corr ? "Points" : "Area", !!cur && (corr ? cur.route.points.length > 1 || !cur.route.editable : !!cur.polygon),
    !cur ? "Draw a rectangle, or press A → B and click along a road; then give the map a name."
      : corr ? "Add at least two points on the road (Route tab) and save. Click here to edit them." : "The window of the map. Click here to draw another one.",
    corr ? tabTo("route") : startRedraw);
  add("fetch_osm", "Map data", ok("fetch_osm", has("osm_complete")), "Download the OpenStreetMap data.", again("fetch_osm"), false, true);
  add("fetch_dem", "Elevation", ok("fetch_dem", has("has_dem")), "Download the elevation model.", again("fetch_dem"), false, true);
  if (!corr) add("roads", "Roads", has("roads_chosen"), "Choose the roads: Roads tab → show candidates, and click the ones you want.", tabTo("roads"));
  const net = ok("network", has("has_network") && !cur.stale);
  add("network", "Network", net, has("has_network") && cur.stale ? "The roads changed: make the network again." : "Turn the chosen roads into the network (network.py).",
    again("network"), has("has_network") && !!cur.stale, true);
  add("fetch_ortho", "Photo", ok("fetch_ortho", has("has_ortho")), "Download the aerial photo.", again("fetch_ortho"), false, true);
  add("start", "Spawns & Layouts", !!cur && cur.layouts.items.length > 0, "Add at least one start (Spawns & Layouts tab).", tabTo("starts"));
  const ready = s.every((x) => x.done), out = outdated();
  add("generate", "Build", ok("generate", has("built") && ready && !out.length), out.length ? outdatedNote() : "Generate the track (the Rebuild tab says what it will do).",
    async () => { if (ready && !has("built")) await runAction("generate"); else setSide("rebuild"); }, has("built") && (!ready || out.length > 0), !has("built"));
  return s;
}
function renderSteps() {
  const bar = $("steps"); bar.textContent = "";
  const s = stepList(), now = s.find((x) => !x.done);
  s.forEach((x, i) => {
    if (i) bar.append(el("i"));
    const cls = (x === now ? " now" : x.done ? " done" : x.old ? " old" : "") + (jobRunning && jobAct === x.id ? " running" : "");
    const can = !!cur && !jobRunning && (x === now || (x.done && !x.runs));
    const title = can || !cur ? x.hint : jobRunning ? "A command is running" : x.done ? "Done" : `First: ${now.name}`;
    bar.append(el("button", { className: "st" + cls, disabled: !can, title, onclick: () => guard(x.go) },
      el("span", { className: "n", textContent: x.done && x !== now ? "✓" : x.old && x !== now ? "↻" : i + 1 }), el("span", { textContent: x.name })));
  });
  bar.append(el("span", { id: "stepHint", textContent: jobRunning ? "Working… the output is under the map."
    : now ? `Next: ${now.hint}` : "Built. Change what you like and generate again." }));
  lockUI();
}

// ------------------------------------------------------------------------------------------------ output box
function renderLog() {
  $("logbox").hidden = !$("log").textContent && tab !== "progress";
  $("logbox").classList.toggle("closed", logClosed);
  $("logToggle").textContent = logClosed ? "Show" : "Hide";
}
$("logToggle").onclick = () => { logClosed = !logClosed; renderLog(); };
new MutationObserver(renderLog).observe($("log"), { childList: true });

// ------------------------------------------------------------------------------------- warnings under the map
function renderWarns() {
  const box = $("warns"); box.textContent = "";
  const add = (...kids) => { const d = el("div", {}, ...kids); box.append(d); return d; };
  if (tool) add(`Tool active on the map: ${TOOL_NAMES[tool] || tool}`, el("button", { textContent: "Stop tool", onclick: () => setTool(null) }));
  notices.forEach((n) => add(`${n} (no map can be built until it is corrected)`));
  if (!cur) return;
  if (typeof issueWarns === "function") issueWarns(add);
  if (building()) add(BUILDING_NOTE + ".");
  else if (outdated().length && !cur.stale) add(outdatedNote());
  if (cur.loop.problem) add(`The AI loop does not fit the network: ${cur.loop.problem}. Mark it again in General.`);
  if (cur.stale) add("network.json is older than config.py: run the Network step again.");
  const out = outsideWindow();
  if (out) add(`${out} point(s) of the route outside the window (the dashed red box is how it would grow). Save offers to enlarge it.`);
}

const FROMS = ["osm", "dem", "network", "horizon", "ortho", "buildings", "widths", "profiles", "terrain", "extras", "trees", "vines", "build", "layouts", "refmap"];
FROMS.forEach((f) => $("fromSel").append(el("option", { value: f, textContent: "from " + f })));

// opts: options of the chain for this run only, instead of the ones chosen under the map
async function runAction(act, opts = buildOpts()) {
  if (!cur) throw new Error("open a map first");
  if (jobRunning) throw new Error("a command is still running: wait for it or press Stop");
  if ((formDirty() || rtDirty) && !confirm("There are unsaved changes: commands read config.py from disk. Run anyway?")) return;
  const body = { action: act, ...opts };
  if (act === "generate" && !(await confirmGenerate(opts))) return;
  const r = await api(`/api/map/${cur.id}/run`, body);
  job = r.job; jobRunning = true; jobAct = act; logClosed = false; $("logTitle").textContent = "Output"; renderSteps(); renderWarns(); tab = act === "generate" ? "progress" : "map"; renderTabs(); $("log").textContent = ""; poll(0);
  markJob(`${act} ${cur.id}`, true); pgPoll();
}
document.querySelectorAll("#runbar [data-act]").forEach((b) => (b.onclick = () => guard(() => runAction(b.dataset.act))));
$("btnStop").onclick = () => job && api(`/api/job/${job}/stop`, {});

// output of a command; pos: [[index of the line, lat, lon]] of the lines that name a point, which can be clicked
function logAppend(log, lines, pos) {
  const at = new Map((pos || []).map(([i, lat, lon]) => [i, [lat, lon]]));
  let text = "";
  lines.forEach((line, i) => {
    if (!at.has(i)) { text += line + "\n"; return; }
    log.append(text, el("span", { className: "loc", textContent: line, title: "show on the map", onclick: () => issueGo(at.get(i), line.trim()) }));
    text = "\n";
  });
  log.append(text);
}

async function poll(since) {
  let r;
  try { r = await api(`/api/job/${job}?since=${since}`); } catch (e) { status(e.message, "err"); jobRunning = false; renderSteps(); return; }
  const log = $("log");
  const stick = log.scrollTop + log.clientHeight >= log.scrollHeight - 30;
  if (r.lines.length) logAppend(log, r.lines, r.pos);
  if (stick) log.scrollTop = log.scrollHeight;
  jobRunning = r.running; $("logTitle").textContent = "Output — " + r.title; renderSteps(); markJob(r.title, r.running, r.code); renderWarns();
  status(r.running ? `running: ${r.title}` : `finished: ${r.title} (exit ${r.code})`, r.running ? "" : r.code ? "err" : "ok");
  if (r.running) setTimeout(() => poll(r.next), 700);
  else if (cur) {
    const p = await api("/api/map/" + cur.id); cur.images = p.images;
    if (r.title.startsWith("trees_preview ") && r.code === 0 && cur.images.includes("trees_preview.png")) tab = "trees_preview.png";
    cur.has_network = p.has_network; cur.has_osm = p.has_osm; cur.osm_complete = p.osm_complete; cur.failed_acts = p.failed_acts; cur.has_dem = p.has_dem; cur.has_ortho = p.has_ortho; cur.built = p.built; cur.outdated = p.outdated; cur.starts_only = p.starts_only; cur.roads_chosen = p.roads_chosen; syncFull(); vegMissing(); renderWarns(); renderSteps(); $("candDl").hidden = cur.has_osm; segButtons(); renderTabs(); loadMaps($("mapSel").value);
    await fineAfterJob(r);
    if (r.title.startsWith("network ") && r.code === 0) {
      cur.has_network = true;
      const id = cur.id;
      if (cur.layouts.items.length === 0 && cur.layouts.editable && rtPts.length > 1 && !rtDirty) {   // first start: A → B of the route
        try { const a = await api(`/api/map/${cur.id}/layout`, { auto: true }); await openMap(cur.id); status(`start "a_to_b" added automatically (first to last point of ROUTE, road ${a.layout.road})`, "ok"); guard(() => checkStart(id)); return; }
        catch (e) { status(e.message, "err"); }
      }
      showNetwork(false); scheduleShape(); if ($("candOn").checked) loadCandidates();
      guard(() => checkStart(id));
    }
  }
}

// ------------------------------------------------------------------------------------------------ AI loop
let loopPts = [], loopNew = null, loopError = "", loopLayer = [], loopSeq = 0;
function loopReset() { loopPts = []; loopNew = null; loopError = ""; loopSeq++; }
function drawLoop() {
  loopLayer.splice(0).forEach((l) => map.removeLayer(l));
  if (!cur || side !== "general") return;
  const L_ = cur.loop, ok = L_.editable && cur.has_network;
  const line = loopNew ? loopNew.line : loopPts.length ? [] : L_.line;
  if (line.length) loopLayer.push(L.polyline(line, { color: "#e0218a", weight: 4, opacity: 0.85, interactive: false }).addTo(map));
  loopPts.forEach((p, i) => loopLayer.push(L.marker(p, { interactive: false,
    icon: L.divIcon({ className: "loopPt", html: String(i + 1), iconSize: [18, 18] }) }).addTo(map)));
  ["loopAdd", "loopBoth"].forEach((i) => ($(i).disabled = !ok));
  $("loopBoth").hidden = !cur.corridor;
  $("loopUndo").disabled = $("loopClear").disabled = !loopPts.length;
  $("loopSave").disabled = !loopNew || building();
  $("loopDel").disabled = !(L_.exists && L_.editable) || building();
  const box = $("loopInfo"); box.textContent = "";
  const add = (text, cls) => box.append(el("div", { textContent: text, className: cls || "" }));
  if (!cur.has_network) add("Make the network first.", "dim");
  else if (!L_.editable) add(L_.reason, "dim");
  if (loopNew) {
    add(`New loop, not saved: ${loopNew.km} km · ${loopNew.roads.join(" → ")}`);
    loopNew.warnings.forEach((w) => add(w, "warn"));
  } else if (loopError) add(loopError, "warn");
  else if (loopPts.length) add("Add another point.", "dim");
  else if (L_.problem) add(L_.problem, "warn");
  else add(L_.exists ? `Saved loop: ${L_.km} km.` : "No loop yet.", "dim");
}
async function loopCalc(auto) {
  const seq = ++loopSeq, id = cur.id;
  loopNew = null; loopError = "";
  if (auto || loopPts.length > 1) {
    try {
      const r = await api(`/api/map/${id}/loop`, auto ? { auto: true } : { points: loopPts });
      if (seq !== loopSeq || !mapAlive(id)) return;
      loopNew = r;
      if (auto) loopPts = r.points;
    } catch (e) {
      if (seq !== loopSeq) return;
      loopError = e.message;
    }
  }
  drawLoop(); markDirty();
}
function loopTool() {
  if (tool === "loopadd") { setTool(null); return; }
  if (tab !== "map") { tab = "map"; renderTabs(); }
  setTool("loopadd");
}
$("loopAdd").onclick = loopTool;
$("loopBoth").onclick = () => { setTool(null); guard(() => loopCalc(true)); };
$("loopUndo").onclick = () => { loopPts.pop(); guard(loopCalc); };
$("loopClear").onclick = () => { loopReset(); drawLoop(); markDirty(); };
$("loopSave").onclick = () => guard(async () => {
  if (formDirty() || rtDirty) { alert("Save the other changes first."); return; }
  const r = await api(`/api/map/${cur.id}/loop_save`, { points: loopPts });
  setTool(null); loopReset();
  await openMap(cur.id);
  status(`saved ${r.saved.join(", ")} (previous file: config.py.bak)`, "ok");
});
$("loopDel").onclick = () => guard(async () => {
  if (formDirty() || rtDirty) { alert("Save the other changes first."); return; }
  if (!confirm("Remove the AI loop? The AI line is switched off too.")) return;
  const r = await api(`/api/map/${cur.id}/loop_save`, { remove: true });
  setTool(null); loopReset();
  await openMap(cur.id);
  status(`saved ${r.saved.join(", ")} (previous file: config.py.bak)`, "ok");
});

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
function loadRoute(fit) {
  const rt = cur.route;
  rtPts = rt.points.map((p) => p.slice()); rtSel = -1; rtDirty = false;
  $("routebar").hidden = !(cur.corridor || rtPts.length);
  ["rtAdd", "rtDel", "rtClear", "rtMain", "rtExact"].forEach((i) => ($(i).disabled = !rt.editable));
  $("rtMain").checked = rt.main_roads; $("rtExact").checked = rt.exact;
  drawRoute(fit);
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
  if (out) msgs.push(`${out} point(s) (red) outside the window: saving offers to enlarge it.`);
  $("rtInfo").textContent = msgs.join(" · "); $("rtInfo").className = out ? "warn" : "dim";
  $("rtWin").hidden = !(cur.corridor && cur.route.editable && rtPts.length > 1);
  $("rtSave").disabled = building() || !(rtDirty && cur.route.editable);
  refreshLayoutUI(); drawLayouts();
  if (cur.layouts_empty && cur.corridor) msgs.push("LAYOUTS is empty: the build needs a start");
  $("rtInfo").textContent = msgs.join(" · ");
  renderWarns(); markDirty(); growPreview();
  if (typeof scheduleShape === "function") scheduleShape();
}
// how the window would grow to take the points that are outside
let growLayer = null, growTimer = null;
function growPreview() {
  clearTimeout(growTimer);
  if (growLayer) map.removeLayer(growLayer);
  growLayer = null;
  if (!cur || !cur.corridor || rtPts.length < 2 || !outsideWindow()) return;
  const id = cur.id;
  growTimer = setTimeout(async () => {
    const p = await routeWindow(false).catch(() => null);
    if (!p || !cur || cur.id !== id || !outsideWindow()) return;
    if (growLayer) map.removeLayer(growLayer);
    growLayer = L.rectangle(L.latLngBounds(cur.polygon).extend(L.latLngBounds(p.polygon)), { color: "#d22", weight: 2, dashArray: "8 6", fill: false, interactive: false }).addTo(map);
  }, 350);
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
  fillSel($("lyStartSel"), [["", "— choose —"]]);
  fillSel($("lyFinishSel"), [["none", "none (free start)"]]);
  $("lyPickStart").style.fontWeight = tool === "lystart" ? "bold" : "";
  $("lyPickFinish").style.fontWeight = tool === "lyfinish" ? "bold" : "";
  const L = cur.layouts, ed = L.editable;
  const list = $("lyList"); list.textContent = "";
  if (!L.items.length) list.append(el("span", { className: "warn", textContent: "none — the build needs at least one " }));
  L.items.forEach((x) => {
    const chip = el("span", { className: "chip", textContent: `${x.default ? "★ " : ""}${x.name} (${x.road}${x.finish ? ", timed" : ""}) ` });
    if (!x.default) chip.append(el("a", { textContent: "☆", href: "#", className: "plain", title: "make it the default start", style: "margin-right:4px", onclick: (ev) => { ev.preventDefault(); guard(() => setDefaultLayout(x.id)); } }));
    if (ed && x.toward) chip.append(el("a", { textContent: "⇄", href: "#", title: "reverse the direction (free start: look the other way; timed stretch: swap start and finish)", style: "margin-right:4px", onclick: (ev) => { ev.preventDefault(); guard(() => flipLayout(x.id)); } }));
    if (ed) chip.append(el("a", { textContent: "×", href: "#", title: "delete", onclick: (ev) => { ev.preventDefault(); delLayout(x.id); } }));
    list.append(chip);
  });
  $("lyAdd").disabled = !ed;
  $("lyInfo").textContent = !ed ? "LAYOUTS is code or has comments: edit it in config.py"
    : tool === "lystart" ? "click the START on the map" : tool === "lyfinish" ? "click the FINISH on the map" : "";
  $("lyInfo").className = tool === "lystart" || tool === "lyfinish" ? "warn" : "dim";
}
// «click on the map…» can be the only option of the selector (no route points): the Pick buttons always start the mode
const pickOn = (w, sel) => { sel.value = "map"; setTool(null); setTool(w === "start" ? "lystart" : "lyfinish"); };
$("lyStartSel").onchange = () => { if ($("lyStartSel").value === "map") pickOn("start", $("lyStartSel")); else if (tool === "lystart") setTool(null); };
$("lyFinishSel").onchange = () => { if ($("lyFinishSel").value === "map") pickOn("finish", $("lyFinishSel")); else if (tool === "lyfinish") setTool(null); };
$("lyPickStart").onclick = () => (tool === "lystart" ? setTool(null) : pickOn("start", $("lyStartSel")));
$("lyPickFinish").onclick = () => (tool === "lyfinish" ? setTool(null) : pickOn("finish", $("lyFinishSel")));
function lyPoint(w) {
  const v = $(w === "start" ? "lyStartSel" : "lyFinishSel").value;
  if (v === "none") return null;
  if (v === "") throw new Error("choose the start: a route point or «click on the map…» (button Pick)");
  if (v === "map") { if (!lyPick[w]) throw new Error(`click the ${w} on the map first`); return lyPick[w]; }
  return rtPts[+v.slice(1)];
}
function drawLayouts() {
  lyLayer.forEach((l) => map.removeLayer(l)); lyLayer = [];
  if (!cur) return;
  cur.layouts.items.forEach((x) => {
    lyLayer.push(L.circleMarker(x.start, { radius: 7, color: "#080", fillOpacity: 0.9 }).bindTooltip(`start: ${x.name} (${x.road})`).addTo(map));
    if (x.toward) lyLayer.push(...arrow(x.start, x.toward));
    if (x.finish) lyLayer.push(L.circleMarker(x.finish, { radius: 7, color: "#c00", fillOpacity: 0.9 }).bindTooltip(`finish: ${x.name}`).addTo(map));
  });
  [["start", "#4a4"], ["finish", "#d66"]].forEach(([w, c]) => lyPick[w] && lyLayer.push(L.circleMarker(lyPick[w], { radius: 5, color: c, dashArray: "3", fillOpacity: 0.3 }).addTo(map)));
}
$("lyUpdate").onclick = () => guard(() => runAction("generate", STARTS_OPTS));
$("lyAdd").onclick = () => guard(async () => {
  if (rtDirty) throw new Error("save the route first (Save route)");
  const a = lyPoint("start"); if (!a) throw new Error("choose the start");
  const r = await api(`/api/map/${cur.id}/layout`, { start: a, finish: lyPoint("finish"), name: $("lyName").value });
  $("lyName").value = "";
  await openMap(cur.id);
  status(`start "${r.id}" added on ${r.layout.road}` + (r.far > 100 ? ` (${r.far} m from the road: check the point)` : ""), "ok");
});
function arrow(a, b) {            // line from the start towards the direction of travel, with an arrow head
  const pa = map.latLngToLayerPoint(a), pb = map.latLngToLayerPoint(b);
  const ang = (Math.atan2(pb.y - pa.y, pb.x - pa.x) * 180) / Math.PI;
  return [L.polyline([a, b], { color: "#080", weight: 3, opacity: 0.9 }).addTo(map),
    L.marker(b, { interactive: false, icon: L.divIcon({ className: "", iconSize: [18, 18], html: `<div class="arrow" style="transform:rotate(${ang}deg)">➤</div>` }) }).addTo(map)];
}
async function flipLayout(id) {
  if (rtDirty && !confirm("The route has unsaved changes that reopening will lose. Continue?")) return;
  await api(`/api/map/${cur.id}/layout_flip`, { id });
  await openMap(cur.id);
  status(`start "${id}" reversed`, "ok");
}
async function setDefaultLayout(id) {
  if (rtDirty && !confirm("The route has unsaved changes that reopening will lose. Continue?")) return;
  await api(`/api/map/${cur.id}/layout`, { default: id });
  await openMap(cur.id);
  status(`"${id}" is now the default start`, "ok");
}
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
$("rtSave").onclick = () => guard(() => saveAll({}));
$("rtMain").onchange = $("rtExact").onchange = () => { rtDirty = true; drawRoute(); };
$("rtWin").onclick = () => guard(async () => {
  if (rtPts.length < 2) throw new Error("mark at least two points");
  await saveAll({ fit: true });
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
    cur.stale = n.stale; renderWarns(); renderSteps();
    if (!quiet) status(`network.json: ${n.lines.length} stroke(s), ${n.km} km`, "ok");
  } catch (e) { if (!quiet) status(e.message, "err"); }
}

// ------------------------------------------------------------------------------- roads: candidates, LINKS, shape (phase 2)
let candLayer = [], cand = null, lkLayer = [], lkPts = [], shapeLayer = [], shapeTimer = null, shapeSeq = 0;
// candidates live in their own pane above the vector layers (window, network, links): otherwise one of those takes the click
map.createPane("cand"); map.getPane("cand").style.zIndex = 450;
const canvas = L.canvas({ padding: 0.3, pane: "cand" });
const TOOL_NAMES = { segdel: "Delete in area", segres: "Restore in area", wwadd: "Pick two points (widths and bumps)", wwarea: "Select in area (widths and bumps)", rect: "Rectangle", route: "A → B", rtadd: "Add point", lystart: "pick start", lyfinish: "pick finish", linkadd: "New link", loopadd: "AI loop points", fenceadd: "Pick start, end and side (fences)", znadd: "New zone / New crop parcel" };

function confirmLoss() {
  const dirty = formDirty() || rtDirty;
  return !dirty || confirm("There are unsaved changes (form or route): editing the roads reloads the map and loses them. Continue?");
}
async function roadsOp(path, body, msg) {
  if (!confirmLoss()) return;
  await api(`/api/map/${cur.id}/${path}`, body);
  map.closePopup();
  const on = $("candOn").checked;
  await openMap(cur.id);
  $("candOn").checked = on; if (on) loadCandidates();
  setTimeout(() => status(msg + " (previous file: config.py.bak). Run network.py (View route) to see the result.", "ok"), 700);
}

function loadRoads() {
  $("roadbar").hidden = !cur;
  lkPts = []; if (tool === "linkadd" || isSeg(tool)) setTool(null);
  segButtons();
  $("candOn").checked = false; clearCandidates(); $("candInfo").textContent = ""; $("candLegend").hidden = true;
  $("candDl").hidden = cur.has_osm;
  if (!cur.has_osm) $("candInfo").textContent = "OSM is not downloaded yet: candidates come from data/osm/osm.json.";
  drawLinks(); scheduleShape();
}
let candSeq = 0;          // a load that another load or a clear has overtaken draws nothing
function clearCandidates() { candSeq++; candLayer.forEach((l) => map.removeLayer(l)); candLayer = []; cand = null; }
$("candDl").onclick = () => guard(() => runAction("fetch_osm"));
$("candOn").onchange = () => guard(async () => {
  if ($("candOn").checked) await loadCandidates();
  else { if (isSeg(tool)) setTool(null); clearCandidates(); $("candInfo").textContent = ""; $("candLegend").hidden = true; }
});

async function loadCandidates() {
  clearCandidates();
  if (!cur.has_osm) { $("candOn").checked = false; throw new Error("no data/osm/osm.json: press «Download OSM» first"); }
  $("candInfo").textContent = "loading…";
  const seq = candSeq;
  const got = await api(`/api/map/${cur.id}/candidates`);
  if (seq !== candSeq) return;
  cand = got;
  const ed = cand.editable;
  const style = (kind, c, w) => {
    if (w.excluded) return { color: "#c22", weight: 5, dashArray: "2 6", opacity: 0.9 };
    if (c.included) return { color: "#06c", weight: 4, opacity: 0.55 };
    if (c.in_network) return { color: "#999", weight: 3, opacity: 0.6 };
    return kind === "ref" ? { color: "#e08a00", weight: 4, dashArray: "6 4", opacity: 0.85 } : { color: "#1a8a3a", weight: 3, opacity: 0.85 };
  };
  const add = (kind, c, label) => c.ways.forEach((w) => {
    const l = L.polyline(w.pts, { renderer: canvas, ...style(kind, c, w) }).bindTooltip(label(c) + (w.oneway ? " (one way)" : "") + ` · ${w.hw} · segment ${w.id}`, { sticky: true }).addTo(map);
    l.seg = { c, w, style: style(kind, c, w) };
    if (segSel.has(w.id)) l.setStyle(SEG_STYLE);
    l.on("click", (e) => {
      if (isSeg(tool)) { L.DomEvent.stopPropagation(e); segClick(l); return; }
      if (tool) { status(`The tool «${TOOL_NAMES[tool] || tool}» is active, so this click went to it and no popup opens: press its button again (or Clear) to use the candidates`); return; }
      L.DomEvent.stopPropagation(e); candPopup(kind, c, w, e.latlng, ed); });
    candLayer.push(l);
  });
  cand.refs.forEach((c) => add("ref", c, (x) => `${x.ref} · ${x.km} km` + (x.name && x.name !== x.ref ? ` → ${x.name}` : "")));
  cand.plain.forEach((c) => add("plain", c, (x) => `${x.name || "no name"} · ${x.km} km`));
  cand.places.forEach((p) => candLayer.push(L.circleMarker(p.ll, { radius: 3, color: "#222", renderer: canvas }).bindTooltip(p.name, { permanent: p.kind !== "hamlet", direction: "right", className: "plc" }).addTo(map)));
  $("candInfo").textContent = `${cand.refs.length} numbered roads, ${cand.plain.length} streets without a ref (${cand.urban_left_out} village stretches left out)`;
  $("candLegend").hidden = false;
  if (cur.corridor) status("Corridor map: a click offers «Add as ROUTE waypoint» (the route takes the shortest path) or adds the whole road to INCLUDE.");
}

function popBtn(txt, fn, disabled) { return el("button", { textContent: txt, disabled: !!disabled, onclick: () => guard(fn) }); }
function candPopup(kind, c, w, latlng, ed) {
  const box = el("div", { className: "pop" });
  const title = kind === "ref" ? `${c.ref} · ${c.km} km · ${c.cls}` : `${c.name || "street without a name"} · ${c.km} km`;
  box.append(el("b", { textContent: title }), el("div", { className: "dim", textContent: `segment ${w.id}` + (c.in_network ? " · in network.json" : "") }));
  if (cur.route.editable && (cur.corridor || cur.route.points.length)) {
    box.append(popBtn("Add as ROUTE waypoint", async () => {
      insertRoutePoint(latlng); map.closePopup();
      status("waypoint added to ROUTE: Save route, then View route", "ok");
    }));
  }
  const nm = el("input", { type: "text", value: kind === "ref" ? c.ref : c.name || "road", title: "stroke name" });
  const wnote = (n) => el("div", { className: "dim", textContent: ed[n] ? "" : `${n} is code or has comments: edit it by hand in config.py` });
  if (kind === "ref") {
    if (!c.included) {
      box.append(el("div", {}, "name ", nm), popBtn(`Add ${c.ref} to INCLUDE` + (cur.corridor ? " (whole road)" : ""),
        () => roadsOp("roads", { op: "include_ref", ref: c.ref, name: nm.value }, `${c.ref} added to INCLUDE`), !ed.INCLUDE), wnote("INCLUDE"));
    } else {
      box.append(popBtn(`Remove ${c.ref} from INCLUDE`, () => roadsOp("roads", { op: "remove_ref", ref: c.ref }, `${c.ref} removed from INCLUDE`), !ed.INCLUDE), wnote("INCLUDE"));
      if (!w.excluded) box.append(popBtn(`Exclude this segment (${w.id})`, () => roadsOp("roads", { op: "exclude_way", id: w.id }, `segment ${w.id} excluded`), !ed.WAY_EXCLUDE), wnote("WAY_EXCLUDE"));
    }
  } else if (!c.included) {
    box.append(el("div", {}, "name ", nm), popBtn(`Add these ${c.ways.length} segment(s) to WAY_INCLUDE`,
      () => roadsOp("roads", { op: "include_ways", name: nm.value, ids: c.ids }, "streets added to WAY_INCLUDE"), !ed.WAY_INCLUDE), wnote("WAY_INCLUDE"));
    box.append(el("div", { className: "dim", textContent: "Tip: a link by points (LINKS) survives a new OSM download; segment ids may change." }));
  } else {
    box.append(popBtn("Remove these segments from WAY_INCLUDE", () => roadsOp("roads", { op: "remove_ways", ids: c.ids }, "streets removed from WAY_INCLUDE"), !ed.WAY_INCLUDE), wnote("WAY_INCLUDE"));
  }
  if (w.excluded) box.append(popBtn(`Include segment ${w.id} again`, () => roadsOp("roads", { op: "unexclude_way", id: w.id }, `segment ${w.id} no longer excluded`), !ed.WAY_EXCLUDE));
  L.popup().setLatLng(latlng).setContent(box).openOn(map);
}

// ---------------------------------------------------------------------------------- delete / restore segments in a rectangle
// the selection is a set of OSM way ids, painted on the candidate lines; only WAY_EXCLUDE is written, once, on apply
const SEG_STYLE = { color: "#00b8d4", weight: 7, dashArray: null, opacity: 0.95 };
let segSel = new Set(), segStartPt = null, segRect = null, segDragged = false;
function isSeg(t) { return t === "segdel" || t === "segres"; }
const segValid = (s) => (tool === "segres" ? s.w.excluded : (s.w.included ?? s.c.included) && !s.w.excluded);
const segLines = () => candLayer.filter((l) => l.seg);

function segButtons() {
  const ed = !!cur && cur.roads.editable.WAY_EXCLUDE;
  $("segDel").disabled = $("segRes").disabled = !(ed && cur.has_osm);
  $("segNote").textContent = cur && !ed ? "WAY_EXCLUDE is code or has comments: edit it by hand in config.py" : "";
}

function segReset() {                     // leaving or changing the tool: no rectangle, no selection
  segDragEnd();
  segSel.clear();
  segLines().forEach((l) => l.setStyle({ dashArray: null, ...l.seg.style }));
  $("segDel").style.fontWeight = tool === "segdel" ? "bold" : "";
  $("segRes").style.fontWeight = tool === "segres" ? "bold" : "";
  segBar();
}

function segBar() {
  $("segbar").hidden = !isSeg(tool);
  if (!isSeg(tool)) return;
  const del = tool === "segdel", sel = segLines().filter((l) => segSel.has(l.seg.w.id));
  let m = 0;
  sel.forEach((l) => { const p = l.getLatLngs(); for (let i = 1; i < p.length; i++) m += map.distance(p[i - 1], p[i]); });
  $("segTitle").textContent = TOOL_NAMES[tool] + ":";
  $("segInfo").textContent = sel.length ? `${sel.length} segment${sel.length > 1 ? "s" : ""}, ${(m / 1000).toFixed(2)} km (click one to keep it or add it)`
    : "drag a rectangle on the map";
  $("segApply").textContent = del ? "Delete" : "Restore";
  $("segApply").disabled = !sel.length;
  $("segWarn").textContent = del ? segLinkWarn(sel) : "";
}

// network.py does not take links or the route through an excluded segment: say so, and name those that pass close
function segLinkWarn(sel) {
  const route = cur.route.points.length > 0 || !cur.route.editable;
  if (!route && !cur.links.items.length) return "";
  let txt = "Links and the route cannot use deleted segments (check with View route).";
  if (!sel.length) return txt;
  const k = Math.cos(map.getCenter().lat * Math.PI / 180);
  const xy = (p) => { const q = L.latLng(p); return L.point(q.lng * 111320 * k, q.lat * 110540); };   // metres, near enough
  const lines = sel.map((l) => l.getLatLngs().map(xy));
  const near = (pts) => pts.some((p) => { const q = xy(p); return lines.some((ln) => ln.some((b, i) => i && L.LineUtil.pointToSegmentDistance(q, ln[i - 1], b) < 30)); });
  const hit = cur.links.items.filter((x) => near(x.pts)).map((x) => `link ${x.name}`);
  if (near(cur.route.points)) hit.push("the route");
  if (hit.length) txt += ` Close to a selected segment: ${hit.join(", ")}.`;
  return txt;
}

// every stretch of the line against the rectangle: a long straight one can cross it with no vertex inside
function segTouches(l, bounds) {
  const z = map.getZoom(), box = L.bounds(map.project(bounds.getNorthWest(), z), map.project(bounds.getSouthEast(), z));
  const p = l.getLatLngs().map((q) => map.project(q, z));
  return p.some((b, i) => i && L.LineUtil.clipSegment(p[i - 1], b, box, false, false) !== false);
}

function segArea(bounds) {
  const hit = segLines().filter((l) => segValid(l.seg) && segTouches(l, bounds));
  if (!hit.length) {
    status(tool === "segres" ? "Nothing to restore in this rectangle: no excluded segment there."
      : "Nothing to delete in this rectangle: no segment of INCLUDE or WAY_INCLUDE there." +
        (cur.route.points.length || !cur.route.editable ? " A road that only comes from ROUTE is changed in the Route tab." : ""));
    return;
  }
  hit.forEach((l) => { segSel.add(l.seg.w.id); l.setStyle(SEG_STYLE); });
  status("");
  segBar();
}

function segClick(l) {
  if (segDragged) return;                 // the click the browser sends after a drag
  const id = l.seg.w.id;
  if (segSel.has(id)) { segSel.delete(id); l.setStyle({ dashArray: null, ...l.seg.style }); }
  else if (segValid(l.seg)) { segSel.add(id); l.setStyle(SEG_STYLE); }
  else { status(tool === "segres" ? `segment ${id} is not excluded` : `segment ${id} is ${l.seg.w.excluded ? "already excluded" : "not in the config"}`); return; }
  status("");
  segBar();
}

function segDragEnd() {
  window.removeEventListener("mouseup", segUp);
  if (segRect) map.removeLayer(segRect);
  if (segStartPt) map.dragging.enable();
  segRect = segStartPt = null;
}
function segUp(ev) {                      // on window: the button may be released outside the map
  const end = map.mouseEventToLatLng(ev);  // where it was released, not where the last mousemove was
  if (map.latLngToContainerPoint(segStartPt).distanceTo(map.latLngToContainerPoint(end)) > 4) segDragged = true;
  const b = segDragged ? L.latLngBounds(segStartPt, end) : null;
  segDragEnd();
  if (b && cand) segArea(b);
}
map.on("mousedown", (e) => {
  segDragged = false;
  if (!isSeg(tool) || e.originalEvent.button !== 0) return;
  segDragEnd();
  map.dragging.disable(); segStartPt = e.latlng;
  segRect = L.rectangle([segStartPt, segStartPt], { color: "#00b8d4", weight: 1, dashArray: "4", interactive: false }).addTo(map);
  window.addEventListener("mouseup", segUp);
});
map.on("mousemove", (e) => {
  if (!segStartPt) return;
  if (map.latLngToContainerPoint(segStartPt).distanceTo(e.containerPoint) > 4) segDragged = true;
  segRect.setBounds([segStartPt, e.latlng]);
});

async function segOpen(t) {
  if (tool === t) { setTool(null); return; }
  setTool(null); map.closePopup();
  if (!cand) {                            // the geometries of the candidates are needed
    $("candOn").checked = true;
    await loadCandidates();
    if (!cand) return;
  }
  if (tool !== t) setTool(t);
  status("");
}
$("segDel").onclick = () => guard(() => segOpen("segdel"));
$("segRes").onclick = () => guard(() => segOpen("segres"));
$("segCancel").onclick = () => setTool(null);
window.addEventListener("keydown", (e) => { if (e.key === "Escape" && isSeg(tool)) setTool(null); });
$("segApply").onclick = () => guard(async () => {
  const ids = [...segSel], del = tool === "segdel";
  if (!ids.length) return;
  $("segApply").disabled = true;
  try {
    await roadsOp("roads", { op: del ? "exclude_ways" : "unexclude_ways", ids }, `${ids.length} segment(s) ${del ? "excluded" : "no longer excluded"}`);
  } finally { segBar(); }
});

// a point clicked on a candidate goes into ROUTE: between the two points it is nearest to, or at an end
function insertRoutePoint(latlng) {
  const p = [latlng.lat, latlng.lng];
  if (rtPts.length < 2) rtPts.push(p);
  else {
    const q = map.latLngToLayerPoint(latlng); let best = 0, bd = 1e9, bq = null;
    for (let i = 0; i < rtPts.length - 1; i++) {
      const a = map.latLngToLayerPoint(rtPts[i]), b = map.latLngToLayerPoint(rtPts[i + 1]);
      const c = L.LineUtil.closestPointOnSegment(q, a, b), d = c.distanceTo(q);
      if (d < bd) { bd = d; best = i; bq = c; }
    }
    const last = rtPts.length - 2;
    if (best === last && bq.distanceTo(map.latLngToLayerPoint(rtPts[last + 1])) < 1) { rtPts.push(p); best = rtPts.length - 2; }
    else if (best === 0 && bq.distanceTo(map.latLngToLayerPoint(rtPts[0])) < 1) { rtPts.unshift(p); best = -1; }
    else rtPts.splice(best + 1, 0, p);
    rtSel = best + 1;
  }
  if (rtPts.length === 1) rtSel = 0;
  rtDirty = true; drawRoute();
}

// ------------------------------------------------------------------------------------------------------ LINKS
function drawLinks() {
  lkLayer.forEach((l) => map.removeLayer(l)); lkLayer = [];
  const lk = cur ? cur.links : { items: [], editable: false };
  const list = $("lkList"); list.textContent = "";
  if (!lk.items.length) list.append(el("span", { className: "dim", textContent: "none " }));
  lk.items.forEach((x) => {
    lkLayer.push(L.polyline(x.pts, { color: "#a3a", weight: 4, dashArray: "8 5", opacity: 0.9 }).bindTooltip(`link ${x.name}` + (x.pad ? " (ends at a road end)" : "")).addTo(map));
    x.pts.forEach((p, i) => lkLayer.push(L.circleMarker(p, { radius: 4, color: "#a3a", fillOpacity: 1 }).addTo(map)));
    const chip = el("span", { className: "chip", textContent: `${x.name} ` });
    if (lk.editable) chip.append(el("a", { textContent: "×", href: "#", title: "delete link", onclick: (ev) => { ev.preventDefault(); if (confirm(`Delete the link "${x.name}"?`)) guard(() => roadsOp("links", { op: "del", name: x.name }, `link ${x.name} deleted`)); } }));
    list.append(chip);
  });
  lkPts.forEach((p, i) => lkLayer.push(L.circleMarker(p, { radius: 6, color: "#d3d", fillOpacity: 0.8 }).bindTooltip(String(i + 1), { permanent: true, direction: "top" }).addTo(map)));
  if (lkPts.length > 1) lkLayer.push(L.polyline(lkPts, { color: "#d3d", weight: 3, dashArray: "3 5" }).addTo(map));
  $("lkAdd").disabled = !lk.editable;
  $("lkSave").disabled = !(lkPts.length > 1);
  $("lkCancel").hidden = !(tool === "linkadd" || lkPts.length);
  $("lkInfo").textContent = !lk.editable ? "LINKS is code or has comments: edit it by hand in config.py"
    : tool === "linkadd" ? `${lkPts.length} point(s): click along the road, in order (a new link with an existing name replaces it)` : "";
  markDirty();
}
$("lkAdd").onclick = () => { lkPts = []; setTool("linkadd"); drawLinks(); };
$("lkCancel").onclick = () => { lkPts = []; if (tool === "linkadd") setTool(null); drawLinks(); };
$("lkSave").onclick = () => guard(async () => {
  const name = $("lkName").value.trim();
  if (!name) throw new Error("give the link a name");
  await roadsOp("links", { op: "set", name, points: lkPts, pad: $("lkPad").checked }, `link ${name} saved`);
});

// ------------------------------------------------------------------------------------------------ real shape
function clearShape() { shapeLayer.forEach((l) => map.removeLayer(l)); shapeLayer = []; }
function scheduleShape() { clearTimeout(shapeTimer); shapeTimer = setTimeout(() => guard(showShape), 350); }
$("shapeOn").onchange = () => scheduleShape();
async function showShape() {
  const seq = ++shapeSeq;
  clearShape();
  if (!cur || !$("shapeOn").checked) { $("shapeInfo").textContent = ""; $("legend").hidden = true; styleWindow(false); return; }
  const body = {};
  ["CORRIDOR", "HORIZON"].forEach((n) => { if (ctls[n] && ctls[n].o.editable) body[n] = ctls[n].get(); });
  if (rtDirty) body.route = rtPts;
  const r = await api(`/api/map/${cur.id}/shape`, body);
  if (seq !== shapeSeq) return;                         // a newer request is on its way
  const add = (l) => { l.addTo(map); l.bringToBack(); shapeLayer.push(l); };
  if (r.horizon) add(L.polygon(r.horizon, { color: "#789", weight: 1, dashArray: "2 6", fillColor: "#789", fillOpacity: 0.05, interactive: false }));
  add(L.polygon(r.ring, { color: "#888", weight: 1, dashArray: "4 4", fillColor: "#888", fillOpacity: 0.12, interactive: false }));
  const col = { detail: "#2a2", mid: "#ec2", far: "#889" };
  r.runs.forEach((x) => add(L.polygon(x.poly, { stroke: false, fillColor: col[x.level], fillOpacity: x.level === "far" ? 0.22 : 0.4, interactive: false })));
  r.wall.forEach((w) => add(L.polyline(w, { color: "#c22", weight: 2, interactive: false })));
  styleWindow(r.corridor && r.has_roads);
  $("shapeLabel").title = r.note || "";
  $("shapeInfo").textContent = r.approx ? "approximate until the network is made" : "";
  const lg = $("legend"); lg.textContent = "";
  if (r.corridor && r.has_roads) {
    const row = (style, text) => { const sw = el("s"); sw.style.cssText = style; lg.append(el("div", {}, sw, text)); };
    row("background:#2a2;opacity:.6", "full detail");
    row("background:#ec2;opacity:.6", "medium detail");
    row("background:#889;opacity:.45", "background only");
    row("border:1px dashed #888;background:#8881", "1 km beyond window");
    if (r.wall.length) row("border-top:2px solid #c22;height:0", "wall");
    if (r.horizon) row("border:1px dotted #789", r.counts.cut ? "distant mountains (also the uncoloured part of the window)" : "horizon");
  }
  lg.hidden = !lg.childElementCount;
}
function styleWindow(real) {            // the window rectangle is only the limit when the real shape is shown
  if (curPoly) curPoly.setStyle(real ? { fillOpacity: 0, weight: 1, dashArray: "6 4" } : { fillOpacity: 0.05, weight: 3, dashArray: null });
}
map.on("zoomend", () => cur && drawLayouts());

// ------------------------------------------------------------------------------------------------ vegetation (phase 3)
let znLayer = [], znPts = [], znEdit = null;          // znEdit: index of the zone being edited, -1 = new, null = none
let znKind = "zone";                                  // what is being drawn: "zone" (TREE_ZONES) or "crop" (CROP_ZONES)
function loadVeg() {
  const v = cur.veg;
  $("vegbar").hidden = false;
  znPts = []; znEdit = null; if (tool === "znadd") setTool(null);
  const info = $("vegInfo"); info.textContent = ""; info.className = "";
  const bname = (id) => (v.biomes.find((b) => b.id === id) || { name: id }).name;
  if (v.custom) {
    info.className = "warn";
    info.textContent = "custom vegetation: config.py has its own tree_weights(), which decides the species; TREE_BIOME and TREE_ZONES are ignored (not touched here).";
  } else {
    info.textContent = `biome ${v.effective} — ${bname(v.effective)}` + (v.biome ? "" : " (TREE_BIOME not set: the proposed one is used)") +
      ` · season ${v.season}` + (v.biome && v.biome !== v.proposed ? ` · proposed for this place: ${v.proposed} (${v.why})` : ` · ${v.why}`) +
      (v.median_z != null ? ` · median altitude ${v.median_z} m` : " · altitude unknown until the DEM is downloaded");
  }
  const c = ctls.TREE_BIOME;
  $("vegUse").hidden = v.custom || !c || !c.o.editable || v.biome === v.proposed;
  $("vegUse").textContent = `Use proposed biome (${v.proposed})`;
  const b = v.biomes.find((x) => x.id === v.effective);
  const sug = b && !v.custom ? Object.entries(b.suggest).filter(([k, x]) => ctls[k] && ctls[k].get() !== x) : [];
  $("vegSuggest").textContent = (b && !v.custom ? `species: ${b.species.join(", ")} (from ${b.source}). ` : "") +
    (b && b.riverside.length ? `Next to rivers, streams and lakes: ${b.riverside.join(", ")} (TREE_RIVERS). ` : "") +
    (sug.length ? "Suggested with this biome: " + sug.map(([k, x]) => `${k} = "${x}"`).join(", ") + " (change it in Advanced config)." : "");
  const sel = $("znSp"); sel.textContent = ""; v.species.forEach((s) => sel.append(el("option", { value: s, textContent: s })));
  const cs = $("czCrop"); cs.textContent = ""; v.crops.forEach((s) => cs.append(el("option", { value: s, textContent: s === "none" ? "none (leave it alone)" : s })));
  $("czState").textContent = v.crops_on ? "OSM crops on." : "OSM crops off (CROPS in Advanced config); parcels drawn here count anyway.";
  $("znForm").hidden = true; $("czForm").hidden = true;
  drawZones(); vegMissing();
}
// what «Preview species» needs and the map lacks, each with the button that makes it
const VEG_NEEDS = [["has_osm", "OSM", "fetch_osm", "Download OSM"], ["has_dem", "DEM", "fetch_dem", "Download DEM"],
  ["has_network", "network.json", "network", "network.py"], ["has_ortho", "orthophoto", "fetch_ortho", "Download ortho"]];
function previewMissing() { return cur ? VEG_NEEDS.filter(([k]) => !cur[k]) : []; }
function vegMissing() {
  const box = $("vegMissing"); box.textContent = "";
  const miss = previewMissing();
  if (!miss.length) return;
  box.append(`The preview needs: ${miss.map((m) => m[1]).join(", ")} `);
  miss.forEach(([, , act, label]) => box.append(el("button", { textContent: label, className: "run", onclick: () => guard(() => runAction(act)) })));
  lockUI();
}
function zoneForm(i) {
  const z = i >= 0 ? cur.veg.zones[i] : null;
  znKind = "zone"; $("czForm").hidden = true;
  znEdit = i; znPts = z ? z.ll.map((p) => p.slice()) : [];
  $("znName").value = z ? z.name : ""; $("znSp").value = z ? z.species : (cur.veg.species[0] || "");
  $("znW").value = z ? z.weight : 1.5; $("znAsp").value = z ? z.aspect : 0; $("znEdge").value = z ? z.edge : 150;
  $("znZ0").value = z && z.z && z.z[0] != null ? z.z[0] : ""; $("znZ1").value = z && z.z && z.z[1] != null ? z.z[1] : "";
  $("znForm").hidden = false; $("znDel").hidden = i < 0;
  armZn();
  drawZones();
}
function armZn() { tool = null; setTool("znadd"); }       // the drawing tool on, whatever was on before
function cropForm(i) {
  const z = i >= 0 ? cur.veg.crop_zones[i] : null;
  znKind = "crop"; $("znForm").hidden = true;
  znEdit = i; znPts = z ? z.ll.map((p) => p.slice()) : [];
  $("czName").value = z ? z.name : ""; $("czCrop").value = z ? z.crop : cur.veg.crops[0];
  $("czS0").value = z && z.spacing[0] != null ? z.spacing[0] : ""; $("czS1").value = z && z.spacing[1] != null ? z.spacing[1] : "";
  $("czAng").value = z && z.angle != null ? z.angle : "";
  $("czForm").hidden = false; $("czDel").hidden = i < 0;
  armZn();
  drawZones();
}
function drawCropZones() {
  const v = cur.veg, ed = v.crop_zones_editable;
  const list = $("czList"); list.textContent = "";
  v.crop_zones.forEach((z, i) => {
    if (znKind === "crop" && i === znEdit) return;
    const p = L.polygon(z.ll, { color: "#b06a00", weight: 2, dashArray: "2 4", fillOpacity: 0.15 }).bindTooltip(`${z.name || z.crop}: ${z.crop}` +
      (z.spacing.length ? `, ${z.spacing.join(" × ")} m` : ""), { sticky: true }).addTo(map);
    p.on("click", (e) => {
      if (tool === "znadd") return;                        // the click adds a corner (map handler)
      if (tool) { status(`The tool «${TOOL_NAMES[tool] || tool}» is active: press its button again to select a parcel`); return; }
      L.DomEvent.stopPropagation(e);
      if (!ed) { status("CROP_ZONES is code or has comments: edit it by hand in config.py", "err"); return; }
      cropForm(i);
    });
    znLayer.push(p);
    list.append(el("span", { className: "chip", textContent: (z.name || z.crop) + " " }));
  });
  const busy = znEdit !== null && znKind === "crop";
  $("czAdd").disabled = !ed;
  $("czSave").disabled = !(busy && znPts.length > 2);
  $("czInfo").textContent = v.crop_zones_error || (!ed ? "CROP_ZONES is code or has comments: edit it by hand in config.py"
    : busy ? `${znPts.length} point(s): click on the map to add corners (at least 3), drag to move, right-click a corner to delete it`
    : v.crop_zones.length ? "click a parcel on the map to edit it" : "");
}
function drawZones() {
  znLayer.forEach((l) => map.removeLayer(l)); znLayer = [];
  const v = cur.veg, ed = v.zones_editable;
  const list = $("znList"); list.textContent = "";
  if (!v.zones.length) list.append(el("span", { className: "dim", textContent: "none " }));
  v.zones.forEach((z, i) => {
    if (znKind === "zone" && i === znEdit) return;
    const desc = `${z.name || z.species}: ${z.species} +${z.weight}` + (z.z ? `, ${z.z[0] ?? "…"}–${z.z[1] ?? "…"} m` : "") +
      (z.aspect > 0 ? ", shady side" : z.aspect < 0 ? ", sunny side" : "");
    const p = L.polygon(z.ll, { color: v.custom ? "#888" : "#2a2", weight: 2, dashArray: "5 4", fillOpacity: 0.12 }).bindTooltip(desc + (v.custom ? " (ignored: tree_weights rules)" : ""), { sticky: true }).addTo(map);
    p.on("click", (e) => {
      if (tool === "znadd") return;                        // the click adds a corner (map handler)
      if (tool) { status(`The tool «${TOOL_NAMES[tool] || tool}» is active: press its button again to select a zone`); return; }
      L.DomEvent.stopPropagation(e);
      if (!ed) { status("TREE_ZONES is code or has comments: edit it by hand in config.py", "err"); return; }
      zoneForm(i);
    });
    znLayer.push(p);
    list.append(el("span", { className: "chip", textContent: (z.name || z.species) + " " }));
  });
  drawCropZones();
  if (znEdit !== null) {
    if (znPts.length > 1) znLayer.push(L.polygon(znPts, { color: "#e80", weight: 2, fillOpacity: 0.1, interactive: false }).addTo(map));
    znPts.forEach((p, i) => {
      const m = L.marker(p, { draggable: true, icon: L.divIcon({ className: "", iconSize: [14, 14], html: '<div class="zn-pt"></div>' }) }).addTo(map);
      m.on("drag", (e) => { znPts[i] = [e.latlng.lat, e.latlng.lng]; });
      m.on("dragend", () => drawZones());
      m.on("contextmenu", () => { znPts.splice(i, 1); drawZones(); });
      m.bindTooltip("drag to move · right-click to delete");
      znLayer.push(m);
    });
  }
  $("znAdd").disabled = !ed;
  const busy = znEdit !== null && znKind === "zone";
  $("znSave").disabled = !(busy && znPts.length > 2);
  $("znInfo").textContent = v.zones_error || (!ed ? "TREE_ZONES is code or has comments: edit it by hand in config.py"
    : busy ? `${znPts.length} point(s): click on the map to add corners (at least 3), drag to move, right-click a corner to delete it`
    : v.zones.length ? "click a zone on the map to edit it" : "");
  markDirty();
}
$("znAdd").onclick = () => { if (znEdit !== null && tool === "znadd" && znKind === "zone") { $("znCancel").onclick(); return; } zoneForm(-1); };
$("czAdd").onclick = () => { if (znEdit !== null && tool === "znadd" && znKind === "crop") { $("znCancel").onclick(); return; } cropForm(-1); };
$("znCancel").onclick = $("czCancel").onclick = () => { znEdit = null; znPts = []; $("znForm").hidden = true; $("czForm").hidden = true; if (tool === "znadd") setTool(null); drawZones(); };
$("znSave").onclick = () => guard(async () => {
  const body = { op: "set", i: znEdit >= 0 ? znEdit : null, points: znPts, name: $("znName").value, species: $("znSp").value,
    weight: numOrStr($("znW").value), zmin: $("znZ0").value.trim(), zmax: $("znZ1").value.trim(), aspect: numOrStr($("znAsp").value || "0"), edge: $("znEdge").value.trim() };
  await vegOp(body, `zone ${body.name || body.species} saved`);
});
$("znDel").onclick = () => guard(async () => {
  if (!confirm("Delete this zone?")) return;
  await vegOp({ op: "del", i: znEdit }, "zone deleted");
});
$("czSave").onclick = () => guard(async () => {
  const body = { op: "set", i: znEdit >= 0 ? znEdit : null, points: znPts, name: $("czName").value, crop: $("czCrop").value,
    spacing: [$("czS0").value.trim(), $("czS1").value.trim()], angle: $("czAng").value.trim() };
  await vegOp(body, `crop parcel ${body.name || body.crop} saved`, "crop_zones");
});
$("czDel").onclick = () => guard(async () => {
  if (!confirm("Delete this crop parcel?")) return;
  await vegOp({ op: "del", i: znEdit }, "crop parcel deleted", "crop_zones");
});
async function vegOp(body, msg, what = "zones") {
  if (!confirmLoss()) return;
  await api(`/api/map/${cur.id}/${what}`, body);
  if (tool === "znadd") setTool(null);
  await openMap(cur.id);
  setTimeout(() => status(msg + " (previous file: config.py.bak). «Preview species» shows the result.", "ok"), 700);
}
$("vegUse").onclick = () => {
  const c = ctls.TREE_BIOME; if (!c) return;
  c.show(cur.veg.proposed); c.row.dispatchEvent(new Event("change"));
  status(`TREE_BIOME = "${cur.veg.proposed}" in Advanced config: Save to write it`, "ok");
};
$("vegPreview").onclick = () => guard(async () => {
  const miss = previewMissing();
  if (miss.length) {
    tab = "map"; renderTabs();
    $("log").append(`Preview species: this map has no ${miss.map((m) => m[1]).join(", ")} yet. Run, in this order: ` +
      miss.map((m) => m[3]).join(", ") + " (buttons in the Vegetation tab, or the step bar).\n");
    status("the preview needs " + miss.map((m) => m[1]).join(", "), "err");
    return;
  }
  await runAction("trees_preview");
});
