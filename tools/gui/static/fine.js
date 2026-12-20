"use strict";
// Phase 5: road widths, direction signs, review tools, relief, rebuild options and the picture of a running build.
// Loaded after app.js and using its globals (map, cur, ctls, tool, api, guard, status, el, $, runAction, …).

const newPane = (name, z) => { map.createPane(name); map.getPane(name).style.zIndex = z; return name; };
newPane("relief", 250); newPane("widths", 440); newPane("fences", 445); newPane("signs", 460);
const fileUrl = (n) => `/api/map/${cur.id}/file/${n}?tok=${encodeURIComponent(TOK)}&t=${Date.now()}`;
const mapAlive = (id) => cur && cur.id === id;            // the answer of a map that is no longer open is dropped

// ------------------------------------------------------------------------------------------- widths and bumpiness
// wwSel: stretches picked to correct together, {k: road (index in ww.strokes), pts, km}
let ww = null, wwLayer = [], wwPts = [], wwSel = [], wwStart = null, wwRect = null, wwDragged = false;
const WW_COL = [[5, "#d7263d"], [6, "#f08a24"], [7, "#e6c229"], [8.5, "#2a9d4b"], [99, "#2456c8"]];
const wwColour = (w) => WW_COL.find(([max]) => w < max)[1];
const LV_COL = ["#2456c8", "#1fa3c4", "#2a9d4b", "#e6c229", "#f08a24", "#d7263d", "#7a0c2e"];
const lvColour = (v) => LV_COL[Math.round(v)];
const lvName = (v) => `${v} (${ww.level_names[Math.round(v)]})`;
const wwByLevel = () => $("wwView").value === "level";
const isWw = (t) => t === "wwadd" || t === "wwarea";

function wwClear() { wwLayer.forEach((l) => map.removeLayer(l)); wwLayer = []; }
function wwReset() {
  wwDragEnd(); ww = null; wwPts = []; wwSel = []; wwClear(); $("wwOn").checked = false; $("wwInfo").textContent = "";
  $("wwList").textContent = $("wwBumps").textContent = "";
  $("wwTools").hidden = true; if (isWw(tool)) setTool(null);
}
async function wwLoad() {
  if (!cur) return;
  if (!$("wwOn").checked) { wwReset(); return; }
  const id = cur.id;
  $("wwInfo").textContent = "loading…";
  try {
    const r = await api(`/api/map/${id}/widths`);
    if (!mapAlive(id)) return;
    ww = r;
  } catch (e) { wwReset(); throw e; }
  $("wwTools").hidden = false;
  const was = $("wwLevel").value;
  $("wwLevel").replaceChildren(...lvOptions()); $("wwLevel").value = was;
  $("wwLevels").replaceChildren(...ww.level_names.map((n, i) => { const s = el("span", { className: "lg", textContent: `${i} ${n}` }); s.style.borderColor = LV_COL[i]; return s; }));
  wwDraw();
}
const lvOptions = () => [el("option", { value: "", textContent: "default" }), ...ww.level_names.map((n, i) => el("option", { value: String(i), textContent: `${i} – ${n}` }))];

function wwTip(s, g) {
  if (wwByLevel()) return `${s.ref || "?"}: bumpiness ${lvName(g.lv)} · ${g.src === "manual" ? `set by hand (default ${g.default})` : "default for its class and width"} · ${g.km} km`;
  return `${s.ref || "?"}: ${g.w} m · ${g.src === "class" ? "width of its class (not measured)" : g.src === "manual" ? "corrected by hand" : "measured"} · ${g.km} km`;
}
function wwDraw() {
  wwClear();
  if (!ww) return;
  const byLv = wwByLevel();
  ww.strokes.forEach((s, k) => (byLv ? s.levels : s.segments).forEach((g) => {
    if (g.src === "manual") wwLayer.push(L.polyline(g.pts, { pane: "widths", color: "#000", weight: 10, opacity: 0.85, interactive: false }).addTo(map));
    const l = L.polyline(g.pts, { pane: "widths", color: byLv ? lvColour(g.lv) : wwColour(g.w), weight: 6, opacity: 0.95, dashArray: g.src === "class" ? "7 6" : null })
      .bindTooltip(wwTip(s, g), { sticky: true }).addTo(map);
    l.on("click", (e) => {
      if (tool === "wwarea") { L.DomEvent.stopPropagation(e); if (!wwDragged) wwPick(k, g); return; }
      if (tool) return;                                    // the click goes to the active tool (two points of a correction)
      L.DomEvent.stopPropagation(e); wwPopup(s, k, g, e.latlng);
    });
    wwLayer.push(l);
  }));
  wwSel.forEach((p) => {
    const l = L.polyline(p.pts, { pane: "widths", color: "#00e5ff", weight: 12, opacity: 0.6, interactive: tool !== "wwadd" })
      .bindTooltip("selected: click it with Select in area to leave it out", { sticky: true }).addTo(map);
    l.on("click", (e) => { if (tool !== "wwarea") return; L.DomEvent.stopPropagation(e); if (wwDragged) return; wwSel = wwSel.filter((q) => q !== p); wwDraw(); });
    wwLayer.push(l);
  });
  wwPts.forEach((p, i) => wwLayer.push(L.circleMarker(p, { pane: "widths", radius: 6, color: "#000", fillColor: "#fff", fillOpacity: 1 })
    .bindTooltip(i ? "to" : "from", { permanent: true, direction: "top" }).addTo(map)));
  wwChips($("wwList"), ww.corrections, (c) => (c.width == null ? "class width" : c.width + " m"), ww.editable, "del", "width");
  wwChips($("wwBumps"), ww.bumps, (c) => (c.level == null ? "default" : lvName(c.level)), ww.bumps_editable, "level_del", "bumpiness");
  const msgs = [];
  if (!ww.measured) msgs.push("no widths.json yet: every road has the width of its class (Measure widths needs the orthophoto)");
  else if (ww.stale) msgs.push("widths.json is older than network.json: measure again if the roads changed");
  if (!ww.on) msgs.push("ROAD_WIDTHS = False: the measurements are not used");
  if (ww.clamp) msgs.push(`WIDTH_CLAMP ${ww.clamp.join("–")} × class width limits the measurements`);
  if (!ww.editable) msgs.push("WIDTH_OVERRIDES is code or has comments: edit it by hand in config.py");
  if (!ww.bumps_editable) msgs.push("SURFACE_OVERRIDES is code or has comments: edit it by hand in config.py");
  $("wwInfo").textContent = msgs.join(" · ");
  $("wwLegend").hidden = byLv; $("wwLevels").hidden = !byLv;
  $("wwKey").textContent = byLv ? "0–6, by road class and width; black outline = set by hand. It fades out beside the junctions"
    : "dashed = not measured; black outline = corrected by hand";
  const km = wwSel.reduce((a, p) => a + p.km, 0);
  const any = wwSel.length > 0 || wwPts.length === 2;
  $("wwSelInfo").textContent = tool === "wwadd" && wwPts.length < 2 ? `click the ${wwPts.length ? "END" : "START"} of the stretch on the road`
    : wwPts.length === 2 ? "stretch between the two points: set its width or its bumpiness"
    : wwSel.length ? `${wwSel.length} stretch${wwSel.length > 1 ? "es" : ""}, ${km.toFixed(2)} km (click one to leave it out, or another one to add it)`
    : tool === "wwarea" ? "drag a rectangle on the map, or click stretches" : "";
  const ed = ww.editable || ww.bumps_editable;
  $("wwPick").disabled = $("wwArea").disabled = !ed;
  $("wwNone").disabled = !wwSel.length && !wwPts.length;
  $("wwAdd").disabled = !(ww.editable && any);
  $("wwLevelSet").disabled = !(ww.bumps_editable && any);
}
function wwChips(list, items, text, editable, op, what) {
  list.textContent = "";
  if (!items.length) list.append(el("span", { className: "dim", textContent: "none " }));
  items.forEach((c) => {
    const chip = el("span", { className: "chip" });
    chip.append(el("a", { href: "#", className: "plain", textContent: `${c.road || "?"}: ${text(c)}`, title: "show it on the map",
      onclick: (ev) => { ev.preventDefault(); map.fitBounds(L.latLngBounds([c.frm, c.to]).pad(0.5), { maxZoom: 16 }); } }));
    if (!c.applies) chip.append(el("span", { className: "warn", textContent: " (on no road)" }));
    if (editable) chip.append(" ", el("a", { href: "#", textContent: "×", title: "delete", onclick: (ev) => {
      ev.preventDefault(); if (confirm(`Delete this ${what} correction?`)) guard(() => wwOp({ op, i: c.i }, "correction deleted")); } }));
    list.append(chip);
  });
}
async function wwOp(body, msg) {
  if (!confirmLoss()) return;
  const r = await api(`/api/map/${cur.id}/widths`, body);
  const bump = body.op.startsWith("level"), view = $("wwView").value;
  map.closePopup(); wwPts = []; wwSel = []; if (isWw(tool)) setTool(null);
  await openMap(cur.id);
  $("wwOn").checked = true; $("wwView").value = view; await wwLoad();
  status(`${msg}${r.road ? " on " + r.road : ""} (config.py only; previous file: config.py.bak). The build uses it from the ${bump ? "build step on (-From build)" : "terrain step on (-From terrain)"}.`, "ok");
}
function wwPopup(s, k, g, latlng) {
  const box = el("div", { className: "pop" }), byLv = wwByLevel(), manualW = !byLv && g.src === "manual";
  box.append(el("b", { textContent: `${s.ref || "?"}: ${byLv ? "bumpiness " + lvName(g.lv) : g.w + " m"}` }),
    el("div", { className: "dim", textContent: byLv ? `${g.src === "manual" ? "set by hand" : "default for its class and width"} · ${g.km} km · default ${g.default}`
      : `${g.src === "manual" ? "corrected by hand" : g.src === "measured" ? "measured on the orthophoto" : "class width"} · ${g.km} km · class width ${s.default} m` }));
  const piece = { k, frm: g.pts[0], to: g.pts[g.pts.length - 1] };
  const w = el("input", { type: "text", value: byLv ? "" : g.w, placeholder: "class", title: "width in m; empty = the width of the class" });
  const width = el("div", {}, "width ", w, " m ");
  if (manualW) {
    width.append(popBtn("Change this correction", () => wwOp({ op: "set", i: g.n, width: w.value.trim() }, "width changed"), !ww.editable),
      popBtn("Delete this correction", () => wwOp({ op: "del", i: g.n }, "correction deleted"), !ww.editable));
  } else width.append(popBtn("Correct this stretch", () => wwOp({ op: "add", ...piece, width: w.value.trim() }, "correction added"), !ww.editable));
  const lv = el("select", {}, ...lvOptions());
  if (byLv && g.src === "manual") lv.value = String(g.lv);
  const bump = el("div", {}, "bumpiness ", lv, " ", popBtn("Set bumpiness", () => wwOp({ op: "level", ...piece, level: lv.value }, "bumpiness set"), !ww.bumps_editable));
  box.append(...(byLv ? [bump, width] : [width, bump]));
  L.popup().setLatLng(latlng).setContent(box).openOn(map);
}

// selection: a whole stretch with a click, or the part of each road inside a rectangle
const wwKm = (p) => p.reduce((a, q, i) => (i ? a + map.distance(p[i - 1], q) / 1000 : 0), 0);
const wwPiece = (k, pts) => ({ k, pts, km: wwKm(pts) });
function wwPick(k, g) { wwPts = []; wwSel.push(wwPiece(k, g.pts)); wwDraw(); }
function wwInside(bounds) {
  const out = [];
  ww.strokes.forEach((s, k) => {
    let run = [];
    const end = () => { if (run.length > 1) out.push(wwPiece(k, run)); run = []; };
    s.segments.flatMap((g, i) => (i ? g.pts.slice(1) : g.pts)).forEach((p) => { if (bounds.contains(p)) run.push(p); else end(); });
    end();
  });
  return out;
}
function wwDragEnd() {
  window.removeEventListener("mouseup", wwUp);
  if (wwRect) map.removeLayer(wwRect);
  if (wwStart) map.dragging.enable();
  wwRect = wwStart = null;
}
function wwUp(ev) {                       // on window: the button may be released outside the map
  const end = map.mouseEventToLatLng(ev);
  if (map.latLngToContainerPoint(wwStart).distanceTo(map.latLngToContainerPoint(end)) > 4) wwDragged = true;
  const b = wwDragged ? L.latLngBounds(wwStart, end) : null;
  wwDragEnd();
  if (!b || !ww || tool !== "wwarea") return;
  const got = wwInside(b);
  if (!got.length) { status("No road of the network in this rectangle."); return; }
  status(""); wwPts = []; wwSel.push(...got); wwDraw();
}
map.on("mousedown", (e) => {
  wwDragged = false;
  if (tool !== "wwarea" || !ww || e.originalEvent.button !== 0) return;
  wwDragEnd();
  map.dragging.disable(); wwStart = e.latlng;
  wwRect = L.rectangle([wwStart, wwStart], { color: "#00b8d4", weight: 1, dashArray: "4", interactive: false }).addTo(map);
  window.addEventListener("mouseup", wwUp);
});
map.on("mousemove", (e) => {
  if (!wwStart) return;
  if (map.latLngToContainerPoint(wwStart).distanceTo(e.containerPoint) > 4) wwDragged = true;
  wwRect.setBounds([wwStart, e.latlng]);
});
const wwPieces = () => (wwSel.length ? wwSel.map((p) => ({ k: p.k, frm: p.pts[0], to: p.pts[p.pts.length - 1] })) : [{ frm: wwPts[0], to: wwPts[1] }]);

$("wwOn").onchange = () => guard(wwLoad);
$("wwView").onchange = () => { map.closePopup(); if (!$("wwOn").checked) $("wwOn").checked = true; if (ww) wwDraw(); else guard(wwLoad); };
$("wwPick").onclick = () => { wwPts = []; wwSel = []; setTool("wwadd"); wwDraw(); };
$("wwArea").onclick = () => { wwPts = []; map.closePopup(); setTool("wwarea"); wwDraw(); };
$("wwNone").onclick = () => { wwPts = []; wwSel = []; wwDraw(); };
$("wwAdd").onclick = () => guard(() => wwOp({ op: "add", pieces: wwPieces(), width: $("wwWidth").value.trim() }, "correction added"));
$("wwLevelSet").onclick = () => guard(() => wwOp({ op: "level", pieces: wwPieces(), level: $("wwLevel").value }, "bumpiness set"));
$("wwMeasure").onclick = () => guard(async () => {
  if (cur.has_widths && !confirm("road_widths.py rewrites widths.json (hand edits of that file are replaced; the previous file is kept as widths.json.bak). The corrections of WIDTH_OVERRIDES stay. Measure?")) return;
  await runAction("widths");
});
map.on("click", (e) => {
  if (tool !== "wwadd") return;
  if (wwPts.length >= 2) wwPts = [];
  wwPts.push([e.latlng.lat, e.latlng.lng]); wwDraw();
});

// ------------------------------------------------------------------------------------------- fences and walls
let fc = null, fcLayer = [], fcPts = [], fcCanvas = null, fcSeq = 0;
const FC_COL = { osm: "#d71414", fill: "#f08c00", manual: "#8a2be2" };
const FC_NAMES = { wood_wire: "wooden posts and wire", block_mesh: "block wall and mesh", stone_low: "low stone wall",
  plaster_wall: "rendered wall", concrete_wall: "concrete wall", chain_link: "chain-link fence", railing: "wall and railing", hedge: "hedge" };
const FC_SRC = { osm: "OpenStreetMap", fill: "invented next to houses", manual: "added by hand (FENCES)" };

// the canvas is only on the map while it is used: it would take the pointer from the layers below it
function fcClear() {
  fcLayer.forEach((l) => map.removeLayer(l)); fcLayer = [];
  if (fcCanvas) { map.removeLayer(fcCanvas); fcCanvas = null; }
}
function fenceReset() {
  fc = null; fcPts = []; fcSeq++; fcClear(); $("fenceOn").checked = false; $("fenceTools").hidden = true; $("fenceDl").hidden = true;
  ["fenceList", "fenceGone", "fenceInfo", "fenceNotes"].forEach((i) => ($(i).textContent = ""));
  if (tool === "fenceadd") setTool(null);
}
async function fenceLoad() {
  if (!cur) return;
  if (!$("fenceOn").checked) { fenceReset(); return; }
  const id = cur.id, seq = ++fcSeq;
  $("fenceInfo").textContent = "placing the fences… (a few seconds; up to a minute on a large map)";
  let r;
  try { r = await api(`/api/map/${id}/barriers`); }
  catch (e) { if (seq === fcSeq) fenceReset(); throw e; }
  if (!mapAlive(id) || seq !== fcSeq) return;
  fc = r;
  const sel = $("fenceStyle"), keep = sel.value;
  sel.textContent = ""; fc.styles.forEach((s) => sel.append(el("option", { value: s, textContent: FC_NAMES[s] || s })));
  sel.value = keep && fc.styles.includes(keep) ? keep : "stone_low";
  $("fenceTools").hidden = false;
  fenceDraw();
}
function fcShow(pts) { map.fitBounds(L.latLngBounds(pts).pad(0.5), { maxZoom: 18 }); }
function fenceDraw() {
  fcClear();
  if (!fc || side !== "fences") { if (tool === "fenceadd") setTool(null); return; }
  fcCanvas = L.canvas({ pane: "fences", tolerance: 5 });
  fc.lines.forEach((g) => {
    const l = L.polyline(g.pts, { renderer: fcCanvas, color: FC_COL[g.src], weight: 3, opacity: 0.95 })
      .bindTooltip(`${FC_NAMES[g.style] || g.style} · ${FC_SRC[g.src]} · ${g.m} m`, { sticky: true }).addTo(map);
    l.on("mouseover", () => l.setStyle({ weight: 7 }));
    l.on("mouseout", () => l.setStyle({ weight: 3 }));
    l.on("click", (e) => {
      if (tool) return;                                    // the click goes to the active tool
      L.DomEvent.stopPropagation(e); fcPopup(g, l, e.latlng);
    });
    fcLayer.push(l);
  });
  fc.removes.forEach((r) => fcLayer.push(L.circleMarker(r.ll[0], { pane: "signs", radius: 5, color: "#555", fillColor: "#fff", fillOpacity: 1, dashArray: "2 2" })
    .bindTooltip(r.matched ? "removed here" : "removes nothing", { sticky: true }).addTo(map)));
  fcPts.forEach((p, i) => fcLayer.push(L.circleMarker(p, { pane: "signs", radius: 6, color: "#000", fillColor: "#fff", fillOpacity: 1 })
    .bindTooltip(["start", "end", "side"][i], { permanent: true, direction: "top" }).addTo(map)));
  fcPanel();
}
function fcPanel() {
  const km = {};
  fc.lines.forEach((g) => (km[g.src] = (km[g.src] || 0) + g.m / 1000));
  $("fenceInfo").textContent = Object.keys(km).length ? Object.entries(km).map(([k, v]) => `${FC_SRC[k]}: ${v.toFixed(2)} km`).join(" · ") : "no fences or walls on this map";
  const msgs = [];
  if (!fc.auto) msgs.push("BARRIERS is off (General tab): only what is added by hand");
  if (!fc.editable.fences) msgs.push("FENCES is code or has comments: edit it by hand in config.py");
  if (!fc.editable.remove) msgs.push("BARRIERS_REMOVE is code or has comments: edit it by hand in config.py");
  if (tool === "fenceadd" && fcPts.length < 3) msgs.push(`click the ${["START on the road", "END on the same road", "SIDE, at the distance you want it"][fcPts.length]}`);
  $("fenceNotes").textContent = [...msgs, ...fc.notes].join(" · ");
  $("fenceDl").hidden = !(fc.auto && !fc.has_osm_barriers);
  const list = $("fenceList"); list.textContent = "";
  if (!fc.fences.length) list.append(el("span", { className: "dim", textContent: "none " }));
  fc.fences.forEach((f) => {
    const chip = el("span", { className: "chip" });
    chip.append(el("a", { href: "#", className: "plain", textContent: `${f.road}: ${FC_NAMES[f.style] || f.style}`, title: "show it on the map",
      onclick: (ev) => { ev.preventDefault(); fcShow(f.ll); } }));
    if (!f.drawn) chip.append(el("span", { className: "warn", textContent: " (not drawn)" }));
    if (fc.editable.fences) chip.append(" ", el("a", { href: "#", textContent: "×", title: "delete", onclick: (ev) => {
      ev.preventDefault(); if (confirm("Delete this segment of FENCES?")) guard(() => fcOp({ op: "del", i: f.i }, "segment deleted")); } }));
    list.append(chip);
  });
  const gone = $("fenceGone"); gone.textContent = "";
  if (!fc.removes.length) gone.append(el("span", { className: "dim", textContent: "none " }));
  fc.removes.forEach((r) => {
    const chip = el("span", { className: "chip" });
    chip.append(el("a", { href: "#", className: "plain", textContent: r.kind === "at" ? `segment ${r.i + 1}` : `stretch of road ${r.i + 1}`,
      title: "show it on the map", onclick: (ev) => { ev.preventDefault(); fcShow(r.ll); } }));
    if (!r.matched) chip.append(el("span", { className: "warn", textContent: " (removes nothing)" }));
    if (fc.editable.remove) chip.append(" ", el("a", { href: "#", textContent: "↺", title: "restore", onclick: (ev) => {
      ev.preventDefault(); guard(() => fcOp({ op: "restore", i: r.i }, "restored")); } }));
    gone.append(chip);
  });
  $("fencePick").disabled = !fc.editable.fences;
  $("fencePick").style.fontWeight = tool === "fenceadd" ? "bold" : "";
  $("fenceAdd").disabled = !(fc.editable.fences && fcPts.length === 3);
}
async function fcOp(body, msg) {
  if (!confirmLoss()) return;
  const r = await api(`/api/map/${cur.id}/barriers`, body);
  map.closePopup(); fcPts = []; if (tool === "fenceadd") setTool(null);
  await openMap(cur.id);
  $("fenceOn").checked = true; await fenceLoad();
  status(`${msg}${r.road ? ` on ${r.road}, ${r.offset} m from the asphalt` : ""} (config.py only; previous file: config.py.bak). The next build uses it.`, "ok");
}
function fcPopup(g, layer, latlng) {
  const box = el("div", { className: "pop" });
  box.append(el("b", { textContent: FC_NAMES[g.style] || g.style }), el("div", { className: "dim", textContent: `${FC_SRC[g.src]} · segment of ${g.m} m` }));
  if (g.src === "manual") {
    box.append(popBtn("Delete this entry of FENCES", () => fcOp({ op: "del", i: g.i }, "segment deleted"), !fc.editable.fences));
  } else {
    // the point of this very segment next to the click: BARRIERS_REMOVE takes the one that passes nearest
    const at = map.layerPointToLatLng(layer.closestLayerPoint(map.latLngToLayerPoint(latlng)));
    box.append(popBtn("Remove this segment", () => fcOp({ op: "remove", at: [at.lat, at.lng] }, "segment removed"), !fc.editable.remove));
  }
  L.popup().setLatLng(latlng).setContent(box).openOn(map);
}
$("fenceOn").onchange = () => guard(fenceLoad);
$("fencePick").onclick = () => { fcPts = []; setTool("fenceadd"); fenceDraw(); };
$("fenceAdd").onclick = () => guard(() => fcOp({ op: "add", frm: fcPts[0], to: fcPts[1], side: fcPts[2], style: $("fenceStyle").value }, "segment added"));
$("fenceDl").onclick = () => guard(() => runAction("fetch_osm"));
map.on("click", (e) => {
  if (tool !== "fenceadd") return;
  if (fcPts.length >= 3) fcPts = [];
  fcPts.push([e.latlng.lat, e.latlng.lng]); fenceDraw();
});

// ------------------------------------------------------------------------------------------- direction signs
let sg = null, sgSel = new Set(), sgCands = null, sgLayer = [], sgSeq = 0;
function sgClear() { sgLayer.forEach((l) => map.removeLayer(l)); sgLayer = []; }
function sgReset() {
  sg = null; sgCands = null; sgSel = new Set(); sgSeq++; sgClear();
  $("sgOn").checked = false; $("sgInfo").textContent = ""; $("sgTowns").textContent = ""; $("sgTools").hidden = true;
}
const sgDirty = () => sg && JSON.stringify([...sgSel].sort()) !== JSON.stringify([...sg.saved].sort());
async function sgLoad(preview) {
  if (!cur) return;
  if (!$("sgOn").checked) { sgReset(); return; }
  const id = cur.id, seq = ++sgSeq;
  $("sgInfo").textContent = "computing the signs… (a few seconds; up to a minute on a large map)";
  const r = await api(`/api/map/${id}/signs`, { towns: preview ? [...sgSel] : null, candidates: !sgCands });
  if (!mapAlive(id) || seq !== sgSeq) return;
  sg = r;
  if (r.candidates) sgCands = r.candidates;
  if (!preview) sgSel = new Set(r.towns);
  $("sgTools").hidden = false;
  sgDraw(); sgList(); markDirty();
}
function sgDraw() {
  sgClear();
  if (!sg) return;
  const near = map.getZoom() >= 13;
  sg.junctions.forEach((j) => {
    const text = j.branches.map((b) => `${b.ref || "?"} → ${b.dests.map(([n, km]) => `${n} ${km}`).join(", ")}`);
    j.branches.forEach((b) => {
      sgLayer.push(L.polyline(b.way, { pane: "signs", color: "#0a4", weight: 3, opacity: 0.8, interactive: false }).addTo(map));
      const end = b.way[b.way.length - 1];
      const tip = L.circleMarker(end, { pane: "signs", radius: 3, color: "#063", fillOpacity: 1, interactive: false }).addTo(map);
      if (near) tip.bindTooltip(b.dests.map(([n, km]) => `${n} ${km}`).join("<br>"), { permanent: true, direction: "right", className: "dest" }).openTooltip();
      sgLayer.push(tip);
    });
    const m = L.circleMarker(j.ll, { pane: "signs", radius: 8, color: "#063", fillColor: "#3c6", fillOpacity: 0.95 }).addTo(map);
    m.bindTooltip(text.join("<br>"), { sticky: true });
    m.on("click", (e) => {
      if (tool) return;
      L.DomEvent.stopPropagation(e);
      const box = el("div", { className: "pop" });
      box.append(el("b", { textContent: j.ring ? "Roundabout with signs" : "Junction with signs" }), ...text.map((t) => el("div", { textContent: t })));
      L.popup().setLatLng(e.latlng).setContent(box).openOn(map);
    });
    sgLayer.push(m);
  });
  (sgCands || []).filter((t) => sgSel.has(t.name)).forEach((t) => sgLayer.push(L.circleMarker(t.ll, { pane: "signs", radius: 5, color: "#000", fillColor: "#fd0", fillOpacity: 1 })
    .bindTooltip(t.name, { permanent: true, direction: "top" }).addTo(map)));
  $("sgInfo").textContent = `${sg.junctions.length} junction(s) with signs` + (sgDirty() ? " — preview, not saved" : "") +
    (sg.editable ? "" : " · DIRECTION_TOWNS is code or has comments: the preview works, edit it by hand in config.py") +
    (near ? "" : " · zoom in to read the destinations");
  $("sgLog").textContent = sg.log.join("\n");
  $("sgSave").disabled = !(sg.editable && sgDirty());
  $("sgRevert").disabled = !sgDirty();
}
function sgList() {
  const box = $("sgTowns"); box.textContent = "";
  if (!sg) return;
  const q = $("sgFilter").value.trim().toLowerCase();
  const rows = (sgCands || []).slice();
  [...sgSel].filter((n) => !rows.some((t) => t.name === n)).forEach((n) => rows.unshift({ name: n, where: "not a town of the OSM data", branches: 0 }));
  const t = el("table");
  t.append(el("tr", {}, ...["", "town", "kind", "population", "where", "branches"].map((h) => el("th", { textContent: h }))));
  rows.filter((r) => !q || r.name.toLowerCase().includes(q)).forEach((r) => {
    const c = el("input", { type: "checkbox", checked: sgSel.has(r.name) });
    c.onchange = () => { if (c.checked) sgSel.add(r.name); else sgSel.delete(r.name); guard(() => sgLoad(true)); };
    const name = el("a", { href: "#", className: "plain", textContent: r.name, onclick: (ev) => { ev.preventDefault(); if (r.ll) map.setView(r.ll, Math.max(map.getZoom(), 11)); } });
    t.append(el("tr", {}, el("td", {}, c), el("td", {}, name), el("td", { textContent: r.kind || "" }), el("td", { textContent: r.population || "" }),
      el("td", { textContent: r.where }), el("td", { textContent: r.branches })));
  });
  box.append(t);
}
$("sgOn").onchange = () => guard(() => sgLoad(false));
$("sgFilter").oninput = sgList;
$("sgRevert").onclick = () => { sgSel = new Set(sg.saved); guard(() => sgLoad(true)); };
$("sgSave").onclick = () => guard(async () => {
  if (!confirmLoss()) return;
  await api(`/api/map/${cur.id}/save`, { changes: { DIRECTION_TOWNS: JSON.stringify([...sgSel]) } });
  await openMap(cur.id);
  $("sgOn").checked = true; await sgLoad(false);
  status("DIRECTION_TOWNS saved (previous file: config.py.bak). The signs are made by the build.", "ok");
});
map.on("zoomend", () => sg && sgDraw());

// ------------------------------------------------------------------------------------------------- relief
let reliefLayer = null;
function reliefClear() { if (reliefLayer) map.removeLayer(reliefLayer); reliefLayer = null; }
async function reliefShow() {
  reliefClear();
  if (!cur || !$("reliefOn").checked) { $("reliefInfo").textContent = ""; return; }
  const id = cur.id;
  if (!cur.has_dem) { $("reliefInfo").textContent = "(no DEM yet)"; return; }
  $("reliefInfo").textContent = "…";
  const r = await api(`/api/map/${id}/relief`);
  if (!mapAlive(id) || !$("reliefOn").checked) return;
  reliefClear();
  reliefLayer = L.imageOverlay(fileUrl("relief.png"), r.bounds, { pane: "relief", opacity: 0.6, interactive: false }).addTo(map);
  $("reliefInfo").textContent = `${r.zmin}–${r.zmax} m`;
}
$("reliefOn").onchange = () => guard(reliefShow);

// ------------------------------------------------------------------------------------------- review tools
async function pvLoad() {
  if (!cur) return;
  const id = cur.id;
  const r = await api(`/api/map/${id}/previews`);
  if (!mapAlive(id)) return;
  const box = $("pvList"); box.textContent = "";
  r.tools.forEach((t) => {
    const row = el("div", { className: "pvrow" });
    row.append(el("button", { textContent: t.label, className: "run", disabled: !!t.missing.length, title: t.help,
      onclick: () => guard(async () => { await runAction(t.act); }) }));
    row.append(el("span", { className: "dim", textContent: (t.build ? " after a build · " : " no build · ") + t.help }));
    if (t.missing.length) row.append(el("div", { className: "warn", textContent: "needs " + t.missing.join(", ") }));
    if (t.files.length) {
      const fs = el("div", { className: "files" });
      t.files.forEach((f) => fs.append(el("a", { href: "#", textContent: f.name.replace(/\.(png|txt)$/, ""), title: `made ${f.when}`,
        onclick: (ev) => { ev.preventDefault(); tab = "file:" + f.name; renderTabs(); } })));
      row.append(el("div", { className: "dim", textContent: `made ${t.files[0].when}` }), fs);
    }
    box.append(row);
  });
  lockUI();
}
async function showFile(name) {
  const txt = name.endsWith(".txt");
  $("img").hidden = txt; $("txtbox").hidden = !txt;
  if (txt) { const r = await fetch(fileUrl(name)); $("txtbox").textContent = await r.text(); }
  else $("img").src = fileUrl(name);
}

// ------------------------------------------------------------------------------------------------- rebuild
const buildOpts = () => ({ from: $("fromSel").value || undefined, full: $("fullBox").checked && !$("fromSel").value, no_install: $("noInstall").checked });
const STARTS_OPTS = { from: "layouts", full: false, no_install: false };       // «Update starts in AC»
let planSeq = 0;
const installs = (r) => r.steps.includes("build") || r.steps.includes("layouts");
async function planLoad() {
  if (!cur) return null;
  const id = cur.id, seq = ++planSeq;
  $("planSteps").textContent = "asking rebuild.ps1 -DryRun…";
  const r = await api(`/api/map/${id}/plan`, buildOpts());
  if (!mapAlive(id) || seq !== planSeq) return null;
  $("planSteps").textContent = r.steps.length ? "Would run: " + r.steps.join(" → ") + (buildOpts().no_install ? " (not installed)" : installs(r) ? " + install in AC" : "")
    : r.lines.join(" ");
  const warn = r.lines.filter((l) => /branches with changes|WARNING|repeat with -Force|no downloaded data|^Cannot build/i.test(l));
  $("planWarn").textContent = warn.join(" ");
  const t = $("planTable"); t.textContent = "";
  Object.entries(r.help).forEach(([step, help]) => {
    const on = r.steps.includes(step);
    t.append(el("tr", { className: on ? "on" : "off" }, el("td", { textContent: on ? "▶" : "" }), el("td", { textContent: step }), el("td", { textContent: help })));
  });
  return r;
}
["fromSel", "fullBox", "noInstall"].forEach((i) => $(i).addEventListener("change", () => {
  $("fullBox").disabled = !!$("fromSel").value;
  if (i !== "noInstall") { autoFrom = false; fromByHand = startsOnly(); }
  if (side === "rebuild") guard(planLoad);
}));
// text of the confirmation before Generate: the real steps, and what they overwrite
async function confirmGenerate(b) {
  const id = cur.id, r = await api(`/api/map/${id}/plan`, b);
  if (!mapAlive(id)) return false;
  if (!r.steps.length) { alert(r.lines.join("\n")); return false; }
  if (r.stop) { alert(`${cur.id} cannot be built yet.\n${r.stop}`); return false; }
  const starts = r.steps.includes("layouts");
  let msg = `${starts ? "Update the starts of" : "Generate"} ${cur.id}: ${r.steps.join(" → ")}.\n` + (installs(r) ? (b.no_install ? "Not installed in AC." : "The track is installed in AC.") : "") +
    (starts ? "\nOnly the starts, the AI line and the traffic are made again; it takes a few minutes." : "\nIt can take from minutes to hours and loads the PC.");
  if (b.full && r.steps.includes("osm")) msg += "\n«full» also downloads the data that are missing: it needs internet and takes longer.";
  if (r.steps.includes("network")) msg += "\nnetwork.json is made again (hand edits of it are lost).";
  if (r.steps.includes("widths")) msg += "\nwidths.json is measured again (the previous one is kept as widths.json.bak; WIDTH_OVERRIDES stay).";
  if (starts && outdated().length && !startsOnly())
    msg += `\nWARNING: there are other changes after the last build (${outdated().join(", ")}) and this does not include them: for those, generate the map.`;
  else if (outdated().includes("network.json") && !r.steps.includes("network"))
    msg += "\nWARNING: network.json changed after the last build, and this chain keeps the terrain of the old roads. Tick «full» instead.";
  const miss = r.steps.includes("build") ? r.missing.filter((m) => !r.steps.includes(m.step)).map((m) => m.what) : [];
  if (miss.length) msg += `\nWARNING: this chain does not download what is still missing: ${miss.join(", ")}. Tick «full» instead` +
    ($("fromSel").value ? " (choose «chain from default» first)." : ".");
  return confirm(msg + "\nContinue?");
}

// --------------------------------------------------------------------------------------- the build picture
let pg = null, pgScene = { id: null, blocks: [], w: 0, h: 0, layers: {}, stamps: {} }, pgTimer = null, pgBusy = false;
let pgView = { z: 1, x: 0, y: 0 }, pgDrag = null;      // zoom and offset of the picture
function pgReset() { pgView = { z: 1, x: 0, y: 0 }; pg = null; pgScene = { id: null, blocks: [], w: 0, h: 0, layers: {}, stamps: {} }; clearTimeout(pgTimer); }
async function pgPoll() {
  clearTimeout(pgTimer);
  if (!cur || pgBusy) { if (cur) pgTimer = setTimeout(pgPoll, 1000); return; }
  pgBusy = true;
  const id = cur.id;
  try {
    const r = await api(`/api/map/${id}/progress`);
    if (mapAlive(id)) {
      const want = Object.keys(r.layers).filter((k) => pgScene.id !== id || pgScene.stamps[k] !== r.layers[k]);
      if (pgScene.id !== id || want.length) {
        const s = await api(`/api/map/${id}/scene`, { want });
        if (pgScene.id !== id) pgScene = { id, layers: {}, stamps: {} };
        Object.assign(pgScene, { blocks: s.blocks, w: s.w, h: s.h });
        Object.entries(s.layers).forEach(([k, v]) => { pgScene.layers[k] = v; pgScene.stamps[k] = r.layers[k]; });
      }
      if (mapAlive(id)) {
        const ended = pg && pg.run !== r.run && r.run !== "running" && r.run !== "starting";      // also a build from a terminal
        pg = r; pgRender();
        if (ended) guard(issuesLoad);
      }
    }
  } catch (e) { $("pgText").textContent = e.message; } finally { pgBusy = false; }
  // follow a command of this page, or a running build (also one started from a terminal), while the tab is open
  const build = pg && (pg.run === "running" || pg.run === "starting");
  if (mapAlive(id) && ((build && (tab === "progress" || pg.job)) || (jobRunning && tab === "progress"))) pgTimer = setTimeout(pgPoll, 2000);
  if (jobRunning && build && jobAct === "generate") markJob(`generate ${id}`, true);
}
function pgRender() {
  if (!pg || tab !== "progress") return;
  const names = { starting: "starting…", running: "running", done: "finished" + (pg.installed ? " and installed in AC" : ""), failed: "FAILED", stopped: "stopped before the end", none: "" };
  const now = (pg.steps || []).find((s) => s.status === "running");
  $("pgText").textContent = pg.run === "none" ? "No rebuild of this map yet: the picture shows what is already on disk."
    : `${names[pg.run]}` + (now ? ` — ${now.id}` : "") + (pg.pct !== undefined ? ` · about ${pg.pct} %` : "") + (pg.log ? ` · ${pg.log}` : "");
  $("pgText").className = pg.run === "failed" || pg.run === "stopped" ? "warn" : "";
  const st = $("pgSteps"); st.textContent = "";
  (pg.steps || []).forEach((s) => st.append(el("span", { className: "step " + s.status, textContent: s.id + (s.minutes != null ? ` ${s.minutes}′` : "") })));
  $("pgResume").hidden = !(pg.resume && (pg.run === "failed" || pg.run === "stopped"));
  $("pgResume").textContent = pg.resume_full ? "Continue with the full chain…" : `Continue from ${pg.resume}…`;
  $("pgLast").textContent = pg.run === "none" ? "" : pg.last || "";
  pgDraw();
}
function pgDraw() {
  const cv = $("pgCanvas"), box = cv.parentElement;
  const W = box.clientWidth, H = Math.max(120, $("buildbox").clientHeight - box.offsetTop - 6);
  if (!W || !pgScene.w) return;
  cv.width = W; cv.height = H;
  const g = cv.getContext("2d");
  g.fillStyle = "#0e1418"; g.fillRect(0, 0, W, H);
  const B = pgScene.blocks.length ? pgScene.blocks : [[0, 0, "far"], [Math.ceil(pgScene.w / 1000) - 1, Math.ceil(pgScene.h / 1000) - 1, "far"]];
  const x0 = Math.min(0, ...B.map((b) => b[0] * 1000)), x1 = Math.max(pgScene.w, ...B.map((b) => b[0] * 1000 + 1000));
  const y0 = Math.min(0, ...B.map((b) => b[1] * 1000)), y1 = Math.max(pgScene.h, ...B.map((b) => b[1] * 1000 + 1000));
  const fit = Math.min(W / (x1 - x0), H / (y1 - y0)) * 0.96, k = fit * pgView.z;
  const ox = ((W - (x1 - x0) * fit) / 2 - x0 * fit) * pgView.z + pgView.x, oy = ((H + (y1 - y0) * fit) / 2 + y0 * fit) * pgView.z + pgView.y;
  const X = (x) => ox + x * k, Y = (y) => oy - y * k, s = 1000 * k;
  const have = (name) => new Set((pg.blocks[name] || []).map((b) => b.join(",")));
  const ortho = have("ortho"), terr = have("terrain"), marks = new Set(pg.marks || []);
  const built = pg.run === "none" || pg.run === "done";
  const land = marks.has("land") || built && pg.layers.signs;
  const base = { detail: 0.22, mid: 0.14, far: 0.07 };
  pgScene.blocks.forEach(([bx, by, lvl]) => {
    const key = bx + "," + by, x = X(bx * 1000), y = Y((by + 1) * 1000);
    let fill = `rgba(120,140,150,${base[lvl]})`;
    if (ortho.has(key)) fill = lvl === "far" ? "#3b3a2e" : "#6e6748";
    if (terr.has(key)) fill = lvl === "far" ? "#2e3f2a" : lvl === "mid" ? "#48602f" : "#5c7a37";
    if (land && terr.has(key)) fill = lvl === "far" ? "#33492c" : lvl === "mid" ? "#557238" : "#6f9242";
    g.fillStyle = fill; g.fillRect(x + 0.5, y + 0.5, s - 1, s - 1);
  });
  g.strokeStyle = "rgba(255,255,255,0.25)"; g.lineWidth = 1; g.setLineDash([4, 4]); g.strokeRect(X(0), Y(pgScene.h), pgScene.w * k, pgScene.h * k); g.setLineDash([]);
  const L_ = (name) => (pg.layers[name] ? pgScene.layers[name] || [] : []);
  const dots = (pts, colour, size) => { g.fillStyle = colour; pts.forEach(([x, y]) => g.fillRect(X(x) - size / 2, Y(y) - size / 2, size, size)); };
  const line = (p) => { g.beginPath(); p.forEach(([x, y], i) => (i ? g.lineTo(X(x), Y(y)) : g.moveTo(X(x), Y(y)))); g.stroke(); };
  g.strokeStyle = "#b07ab8"; g.lineWidth = 1; L_("vines").forEach(line);
  dots(L_("trees"), "#1f3d17", Math.max(1.5, 14 * k));
  g.lineCap = "round"; g.lineJoin = "round";
  const roads = L_("roads"), paved = marks.has("asphalt") || built && pg.layers.signs;
  if (paved) { g.strokeStyle = "#000"; g.lineWidth = 5; roads.forEach(line); }
  g.strokeStyle = paved ? "#d8d8d8" : "#9aa"; g.lineWidth = paved ? 2.5 : 1.2; roads.forEach(line);
  dots(L_("buildings"), "#e0b080", Math.max(1.5, 12 * k));
  dots(L_("signs"), "#4aa8ff", 3);
}
$("pgCanvas").addEventListener("wheel", (e) => {
  e.preventDefault();
  const z = Math.min(40, Math.max(1, pgView.z * (e.deltaY < 0 ? 1.25 : 0.8))), f = z / pgView.z;
  pgView = z === 1 ? { z, x: 0, y: 0 } : { z, x: e.offsetX - (e.offsetX - pgView.x) * f, y: e.offsetY - (e.offsetY - pgView.y) * f };
  if (pg) pgDraw();
}, { passive: false });
$("pgCanvas").onpointerdown = (e) => { pgDrag = [e.clientX - pgView.x, e.clientY - pgView.y]; $("pgCanvas").setPointerCapture(e.pointerId); };
$("pgCanvas").onpointermove = (e) => { if (!pgDrag) return; pgView.x = e.clientX - pgDrag[0]; pgView.y = e.clientY - pgDrag[1]; if (pg) pgDraw(); };
$("pgCanvas").onpointerup = $("pgCanvas").onpointercancel = () => (pgDrag = null);
$("pgCanvas").ondblclick = () => { pgView = { z: 1, x: 0, y: 0 }; if (pg) pgDraw(); };
$("pgResume").onclick = () => guard(async () => {
  if (pg.resume_full) { await runAction("generate", { full: true, no_install: pg.no_install }); return; }
  if (pg.resume === "layouts") { await runAction("generate", { ...STARTS_OPTS, no_install: pg.no_install }); return; }
  $("fromSel").value = pg.resume; $("fullBox").disabled = true;
  if (pg.no_install) $("noInstall").checked = true;          // a reload unticks it: the run that stopped did not install
  await runAction("generate");
});
window.addEventListener("resize", () => tab === "progress" && pgRender());

// ------------------------------------------------------------------------------------------------- hooks
// called by openMap (app.js) and after a command ends
function loadFine() {
  ["fencebar", "widthbar", "signbar", "pvbar", "buildbar"].forEach((i) => ($(i).hidden = false));
  const same = pgScene.id === cur.id;
  fenceReset(); wwReset(); sgReset(); reliefClear(); if (!same) pgReset();
  if (isMap !== cur.id) issuesReset();
  guard(issuesLoad);
  guard(reliefShow);
  if (side === "previews") guard(pvLoad);
  if (side === "rebuild") guard(planLoad);
  pgPoll();
}
async function fineAfterJob(r) {
  cur.has_widths = (await api(`/api/map/${cur.id}`)).has_widths;
  if (r.title.startsWith("widths ") && r.code === 0) { $("wwOn").checked = true; await wwLoad(); }
  if (r.title.startsWith("fetch_dem ")) await reliefShow();
  if ($("fenceOn").checked) await fenceLoad();          // new data: the plan changes
  if (side === "previews") await pvLoad();
  await issuesLoad();
  pgPoll();
}
// after a reload of the page: go back to the map of the command that is still running and follow it
async function fineResume() {
  const r = await api("/api/jobs");
  const j = r.jobs[0];
  if (!j) return;
  $("mapSel").value = j.map;
  await openMap(j.map);
  job = j.job; jobRunning = true; jobAct = j.action; $("log").textContent = ""; tab = j.action === "generate" ? "progress" : "map"; renderTabs(); poll(0); pgPoll();
}
guard(async () => { await loadMaps(); renderTabs(); renderSteps(); await fineResume(); });
