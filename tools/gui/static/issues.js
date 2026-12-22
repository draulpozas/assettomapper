"use strict";
// Errors and warnings of the last build, Network or Check, on the map (GET /api/map/<id>/issues).
// Every text that comes from a log goes in as text (textContent), never as HTML.
let isData = null, isMap = null, isSeq = 0, isJson = "", isShown = [], isTimer = null;
const isLayer = L.layerGroup().addTo(map);      // its own layer: redrawing the roads leaves it alone
const IS_SOURCE = { build: "The last build failed", network: "Network failed", check: "build_track.py --check failed" };
const IS_OLD = { build: "from the last build", network: "from the last Network run", check: "from the last check",
  profiles: "from the last check of slopes and junctions", fetch_dem: "from the last Elevation download",
  fetch_ortho: "from the last Photo download" };

function issuesReset() { clearTimeout(isTimer); isSeq++; isData = null; isMap = null; isJson = ""; isDraw(); }
async function issuesLoad() {
  if (!cur) return;
  const id = cur.id, seq = ++isSeq;
  const r = await api(`/api/map/${id}/issues`);
  if (seq !== isSeq || !mapAlive(id)) return;
  clearTimeout(isTimer);
  if (r.check && r.check.state === "running") isTimer = setTimeout(() => guard(issuesLoad), 1000);
  const json = JSON.stringify(r);
  if (isMap === id && json === isJson) return;           // nothing new: an open popup stays
  isData = r; isMap = id; isJson = json;
  isDraw(); renderWarns();
}

function isPopup(m) {
  const box = el("div", { className: "is-pop" });
  const n = m.lines.length, what = m.level === "error" ? "Error" : "Warning";
  box.append(el("b", { textContent: n > 1 ? `${n} ${what.toLowerCase()}s here` : what }));
  if (m.old) box.append(el("span", { className: "dim", textContent: ` \u00b7 ${IS_OLD[m.source]}` }));
  let why = "";
  m.lines.forEach((l) => {
    if (l.why !== why) box.append(el("p", { textContent: (why = l.why) }));
    box.append(el("pre", { textContent: l.text }));
  });
  if (m.near.length) box.append(el("p", { className: "warn", textContent: `Near here: ${m.near.join(", ")}` }));
  if (m.related.length) {
    box.append(el("p", { textContent: "Warnings of the same road around this point:" }));
    m.related.forEach((l) => box.append(el("pre", { textContent: l.text })));
  }
  return box;
}

function isDraw() {
  isLayer.clearLayers(); isShown = [];
  const all = isData ? isData.marks : [], warns = all.filter((m) => m.level === "warning").length;
  $("isRow").hidden = !warns;
  $("isCount").textContent = warns;
  all.forEach((m) => {
    if (m.level === "warning" && !$("isWarns").checked) return;
    const n = m.lines.length;
    const icon = L.divIcon({ className: `is-mark is-${m.level}${m.old ? " old" : ""}`, iconSize: [24, 24], popupAnchor: [0, -10],
      html: `<i></i><span>${n > 1 ? Number(n) : "!"}</span>` });
    const marker = L.marker(m.ll, { icon, zIndexOffset: m.level === "error" ? 1000 : 500, title: m.lines[0].text })
      .bindPopup(() => isPopup(m), { maxWidth: 420, minWidth: 260 });
    isLayer.addLayer(marker);
    isShown.push({ m, marker });
  });
  isNotice();
}

// «Show on map» and a click on a line of the output: the only times the map moves by itself
function issueGo(ll, text) {
  if (tab !== "map") { tab = "map"; renderTabs(); }
  map.setView(ll, 17, { animate: false });
  const near = isShown.filter((s) => map.distance(s.m.ll, ll) < 20).sort((a, b) => map.distance(a.m.ll, ll) - map.distance(b.m.ll, ll))[0];
  if (near) near.marker.openPopup();
  else if (text) L.popup().setLatLng(ll).setContent(el("pre", { className: "is-pop", textContent: text })).openOn(map);
}

// one notice for each run that failed; under the map (renderWarns) and in the Build tab
function isNotices() {
  return (isData ? isData.failed : []).map((f) => {
    const first = isData.marks.find((m) => m.level === "error" && m.source === f.source);
    const parts = [];
    if (f.errors) parts.push(`${f.errors} error${f.errors > 1 ? "s" : ""} marked on the map`);
    f.nopos.forEach((i) => parts.push(`${i.text} (no position in the log)`));
    const kids = [el("span", { textContent: `${IS_SOURCE[f.source]}: ${parts.join("; ")}${f.old ? ` (${IS_OLD[f.source]})` : ""}.` })];
    if (first) kids.push(el("button", { textContent: "Show on map", onclick: () => issueGo(first.ll) }));
    return kids;
  });
}
function issueWarns(add) {
  if (!cur || isMap !== cur.id) return;
  isNotices().forEach((kids) => add(...kids));
  if (isData.check) checkNotice(add, isData.check);
}

// the check of slopes and junctions that runs after Network (GET issues -> check)
async function checkStart(id) {
  try { await api(`/api/map/${id}/run`, { action: "profiles" }); } catch (e) { return; }    // another command came first
  await issuesLoad();
}
function checkNotice(add, c) {
  const widths = c.widths === false ? " Widths not measured yet: the build checks again." : "";
  if (c.state === "running") add("Checking slopes and junctions\u2026").className = "note";
  else if (c.state === "ok") add("No steps found." + widths).className = "note";
  else if (c.state === "not_checked") add(`Not checked: ${c.text}.`);
  else if (c.state === "failed") add(`Slopes and junctions could not be checked: ${c.text}`);
  else if (c.state === "errors") {
    let text = "This network will not build";
    if (c.v) text += `: ${c.v} m step on ${c.road || "a road"}` + (c.joins ? `, where it joins ${c.joins}` : "");
    if (c.places > 1) text += ` (and ${c.places - 1} more place${c.places > 2 ? "s" : ""} marked on the map)`;
    const kids = [el("span", { textContent: text + "." + (c.old ? " (before your last changes)" : "") + widths })];
    if (c.ll) kids.push(el("button", { textContent: "Show on map", onclick: () => issueGo(c.ll) }));
    add(...kids);
  }
}
function isNotice() {
  const box = $("pgIssues"); box.textContent = "";
  isNotices().forEach((kids) => box.append(el("div", {}, ...kids)));
  if (typeof pg !== "undefined" && pg && tab === "progress") pgRender();
}
$("isWarns").onchange = isDraw;
