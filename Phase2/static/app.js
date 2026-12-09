// Phase 2 v1 UI: source -> application -> (website) -> traces -> model -> conformance.
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const S = { apps: [], app: null, site: null, notion: null, excluded: new Set(), algo: "inductive", busy: 0, cases: null };
let vizP = null;

// ---- plumbing -------------------------------------------------------------------
async function api(path, body) {
  busy(1);
  try {
    const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.statusText);
    return j;
  } catch (e) { toast(e.message); throw e; }
  finally { busy(-1); }
}
function busy(d) {
  S.busy += d;
  const s = $("#status");
  s.textContent = S.busy ? "WORKING" : "READY";
  s.classList.toggle("busy", S.busy > 0);
}
function toast(msg) {
  const t = $("#toast"); t.textContent = "ERROR /// " + msg; t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => (t.hidden = true), 7000);
}
const unlock = (...ids) => ids.forEach((i) => $(i).classList.remove("locked"));
const lock = (...ids) => ids.forEach((i) => $(i).classList.add("locked"));

async function draw(el, dot) {
  el.innerHTML = "";
  if (!dot) return;
  if (!window.Viz) { el.innerHTML = '<p class="note">GRAPH RENDERER (static/vendor/viz-standalone.js) DID NOT LOAD.</p>'; return; }
  vizP = vizP || Viz.instance();
  const viz = await vizP;
  try {
    const svg = viz.renderSVGElement(dot);
    svg.dataset.w = svg.viewBox.baseVal.width;
    el.appendChild(svg);
    zoom(el, 0);
  } catch (e) { el.innerHTML = `<p class="note">COULD NOT DRAW: ${esc(e.message)}</p>`; }
}
function zoom(el, z) {
  const svg = el.querySelector("svg"); if (!svg) return;
  const base = +svg.dataset.w || 800;
  const fit = Math.max(0.6, Math.min(1.4, (el.clientWidth - 30) / base)); // wide nets scroll instead of shrinking to dust
  svg._k = z === 0 ? fit : (svg._k || fit) * (z > 0 ? 1.25 : 0.8);
  svg.style.width = base * svg._k + "px";
}
document.addEventListener("click", (e) => {
  const b = e.target.closest(".zoom button"); if (!b) return;
  const bar = b.closest(".graphbar");
  let g = bar.nextElementSibling;
  while (g && !g.classList.contains("graph")) g = g.nextElementSibling;
  if (g) zoom(g, +b.dataset.z);
});

function table(el, rows, cols, opts = {}) {
  if (!rows || !rows.length) { el.innerHTML = '<tr><td class="note">/// EMPTY</td></tr>'; return; }
  const head = cols.map((c) => `<th>${esc(c.h)}</th>`).join("");
  const body = rows.map((r, i) => {
    const cls = [opts.click ? "click" : "", opts.rowClass ? opts.rowClass(r) : ""].join(" ");
    return `<tr class="${cls}" data-i="${i}">` + cols.map((c) => `<td class="${c.cls || ""}">${c.f ? c.f(r) : esc(r[c.k])}</td>`).join("") + "</tr>";
  }).join("");
  el.innerHTML = `<thead><tr>${head}</tr></thead><tbody>${body}</tbody>`;
  if (opts.click) el.querySelectorAll("tbody tr").forEach((tr) => tr.addEventListener("click", (e) => {
    if (e.target.matches("input")) return;
    el.querySelectorAll("tr.sel").forEach((x) => x.classList.remove("sel"));
    tr.classList.add("sel"); opts.click(rows[+tr.dataset.i]);
  }));
}
const flow = (s) => `<div class="flow">${String(s).split(" → ").map((a) => `<i>${esc(a)}</i>`).join("")}</div>`;
const stat = (n, label, red) => `<div class="stat${red ? " red" : ""}"><b>${esc(n)}</b><span>${esc(label)}</span></div>`;

// tabs
$$(".tabs").forEach((nav) => nav.addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  nav.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
  $("#" + nav.dataset.for).querySelectorAll("[data-pane]").forEach((p) => p.classList.toggle("on", p.dataset.pane === b.dataset.tab));
  if (b.dataset.tab === "map") zoom($("#dfg"), 0);
  if (b.dataset.tab === "tree") zoom($("#tree"), 0);
  if (b.dataset.tab === "net") zoom($("#net"), 0);
}));

// ---- 01 source --------------------------------------------------------------------
async function init() {
  busy(0);
  const s = await api("/api/sources");
  $(".reg").classList.toggle("alt", !!s.alt);
  const items = s.days.map((d) => ({ id: d.id, label: d.label, sub: `${d.kb} KB` }));
  if (s.demo) items.push({ id: "demo", label: "DEMO · EXPENSE CLAIMS", sub: "SYNTHETIC" });
  $("#days").innerHTML = items.map((d, i) =>
    `<label class="chip"><input type="checkbox" value="${esc(d.id)}" ${i === 0 ? "checked" : ""}><span>${esc(d.label)}<small>${esc(d.sub)}</small></span></label>`).join("")
    || '<p class="note">NO PHASE 1 LOGS FOUND.</p>';
}
// Hidden switch between the real logs and "logs added": double-click the ® or Ctrl+Shift+L.
async function switchLogs() {
  try { await api("/api/logdir", {}); } catch { return; }
  S.apps = []; S.app = null; S.site = null; S.excluded.clear();
  $("#metaInput").textContent = "NO LOG"; $("#metaSpan").textContent = "—";
  lock("#s2", "#s3", "#s4", "#s5");
  window.scrollTo({ top: 0 });
  init();
}
$(".reg").addEventListener("dblclick", (e) => { e.preventDefault(); switchLogs(); });
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === "l") { e.preventDefault(); switchLogs(); }
});
$("#btnLoad").addEventListener("click", async () => {
  const ids = $$("#days input:checked").map((i) => i.value);
  const r = await api("/api/load", { ids });
  S.apps = r.apps; S.app = null; S.site = null; S.excluded.clear();
  $("#metaInput").textContent = `${ids.length} LOG${ids.length > 1 ? "S" : ""} · ${r.events} EVENTS`;
  $("#metaSpan").textContent = `${r.from.slice(5)} → ${r.to.slice(5)}`;
  const opt = (a) => `<option value="${esc(a.app)}">${esc(a.name)}  ·  ${a.events}${a.browser ? `  ·  ${a.sites} SITES` : ""}</option>`;
  $("#app").innerHTML = `<option value="" selected disabled>— CHOOSE —</option>` + r.apps.map(opt).join("") +
    `<option value="*">ALL APPLICATIONS (CROSS-APP PROCESS)</option>`;
  $("#siteField").hidden = true;
  $("#appNote").textContent = "Pick an application. Browsers then list the websites used in them.";
  unlock("#s2"); lock("#s3", "#s4", "#s5");
  $("#s2").scrollIntoView({ behavior: "smooth", block: "start" });
});

// ---- 02 application / website ----------------------------------------------------
$("#app").addEventListener("change", async () => {
  S.app = $("#app").value; S.site = null; S.notion = null; S.excluded.clear(); $("#regex").value = ""; $("#labels").innerHTML = "";
  const a = S.apps.find((x) => x.app === S.app);
  if (a && a.browser) {
    const r = await api("/api/sites", { app: S.app });
    $("#siteField").hidden = false;
    $("#site").innerHTML = `<option value="" selected disabled>— CHOOSE A WEBSITE —</option>` +
      r.sites.map((s) => `<option value="${esc(s.id)}">${esc(s.label)}  ·  ${s.events}</option>`).join("") +
      `<option value="__all">WHOLE BROWSER (EVERY SITE)</option>`;
    const how = r.sites.length && r.sites[0].how === "title"
      ? "No extension in this browser: websites are read from the tab titles."
      : "Websites from the page URLs. Clicks, dialogs and shortcuts in the browser window are matched to their page.";
    $("#appNote").textContent = how;
    lock("#s3", "#s4", "#s5");
  } else {
    $("#siteField").hidden = true;
    $("#appNote").textContent = S.app === "*" ? "Every app together: the case id comes from a document / record id in titles." : "Desktop app: each usage session or each document becomes a case.";
    loadCases();
  }
});
$("#site").addEventListener("change", () => {
  S.site = $("#site").value === "__all" ? null : $("#site").value;
  S.notion = null; S.excluded.clear(); $("#labels").innerHTML = "";
  loadCases();
});

// ---- 03 traces --------------------------------------------------------------------
function params() {
  return {
    app: S.app, site: S.site, notion: S.notion, regex: $("#regex").value || null,
    labels: $("#labels").value || null, gap_min: +$("#gap").value || 10, min_events: +$("#minEvents").value || 1,
    context_sec: +$("#context").value || 0, drop_generic: $("#dropGeneric").checked, merge: $("#merge").checked,
    min_edge: +$("#minEdge").value || 1,
  };
}
async function loadCases() {
  const r = await api("/api/cases", params());
  S.cases = r; S.notion = r.notion;
  $("#notion").innerHTML = r.notions.map((o) => `<option value="${esc(o.id)}" ${o.id === r.notion ? "selected" : ""}>${esc(o.label)}${o.cases ? ` · ${o.cases}` : ""}</option>`).join("");
  const cur = r.notions.find((o) => o.id === r.notion) || {};
  $("#notionHint").textContent = cur.hint ? `> ${cur.hint}` : "";
  $("#regexField").hidden = r.notion !== "regex";
  if (r.notion === "regex" && !$("#regex").value) $("#regex").value = r.regex || "";
  $("#labels").innerHTML = Object.entries(r.label_modes).map(([k, v]) => `<option value="${k}" ${k === r.labels ? "selected" : ""}>${esc(v)}</option>`).join("");
  if (r.labels !== "high") S.lowMode = r.labels;
  $$("#level button").forEach((b) => b.classList.toggle("on", (b.dataset.l === "high") === (r.labels === "high")));

  const st = r.stats;
  $("#stats").innerHTML = stat(r.scope_events, "events in scope") + stat(st.cases, "cases", st.cases < 2) +
    stat(st.events, "events in cases") + stat(st.variants, "variants") + stat(st.activities, "distinct steps");
  const v = $("#verdict"); v.className = "verdict " + r.verdict.level; v.textContent = r.verdict.text;

  renderCases();
  table($("#variantsTbl"), r.variants, [
    { h: "#", k: "#", cls: "num" }, { h: "cases", k: "cases", cls: "num" }, { h: "%", k: "share %", cls: "num" },
    { h: "steps", k: "events", cls: "num" }, { h: "sequence", f: (x) => flow(x.variant), cls: "wrap" }]);
  $("#eventsTbl").innerHTML = ""; $("#caseHead").textContent = "← CLICK A CASE TO SEE ITS EVENTS";
  await draw($("#dfg"), r.dfg);
  unlock("#s3");
  if (st.cases > 0) unlock("#s4"); else lock("#s4");
  lock("#s5"); $("#net").innerHTML = ""; $("#modelStats").innerHTML = ""; $("#modelNote").textContent = "";
  updateExcluded();
}
function renderCases(flagged) {
  const r = S.cases; if (!r) return;
  const bad = new Set(flagged || []);
  table($("#casesTbl"), r.cases, [
    { h: "out", f: (c) => `<input type="checkbox" title="Leave this case out of discovery" data-case="${esc(c.case)}" ${S.excluded.has(String(c.case)) ? "checked" : ""}>` },
    { h: "case", f: (c) => esc(String(c.case).slice(0, 28)) }, { h: "start", k: "start" },
    { h: "steps", k: "events", cls: "num" }, { h: "min", k: "minutes", cls: "num" }, { h: "var", k: "variant", cls: "num" }],
  { click: showCase, rowClass: (c) => (bad.has(String(c.case)) ? "bad" : "") });
  $$("#casesTbl input[data-case]").forEach((cb) => cb.addEventListener("change", () => {
    cb.checked ? S.excluded.add(cb.dataset.case) : S.excluded.delete(cb.dataset.case); updateExcluded();
  }));
}
function updateExcluded() {
  $("#excluded").textContent = S.excluded.size ? [...S.excluded].join(", ") : "NONE · TICK CASES IN THE CASES TABLE";
}
async function showCase(c) {
  const r = await api("/api/case", { case: c.case });
  $("#caseHead").textContent = `CASE ${c.case} · ${r.events.length} STEPS · ${c.start}`;
  table($("#eventsTbl"), r.events, [{ h: "time", k: "timestamp" }, { h: "step", k: "act", cls: "wrap" },
    ...(r.events.some((e) => e.low_level) ? [{ h: "low-level steps inside", k: "low_level", cls: "wrap" }] : [{ h: "type", k: "event_type" }])]);
}
// LOW LEVEL = every click / field / navigation; HIGH LEVEL = one step per page visit.
$("#level").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b || b.classList.contains("on") || !$("#labels").options.length) return;
  $("#labels").value = b.dataset.l === "high" ? "high" : (S.lowMode || (S.site && !S.site.startsWith("title:") ? "activity_page" : "activity"));
  loadCases();
});
["#notion", "#labels", "#dropGeneric", "#merge"].forEach((s) => $(s).addEventListener("change", () => {
  if (s === "#notion") { S.notion = $("#notion").value; $("#regex").value = ""; }
  loadCases();
}));
["#regex", "#gap", "#minEvents", "#context", "#minEdge"].forEach((s) => $(s).addEventListener("change", loadCases));

// ---- 04 discovery -----------------------------------------------------------------
$("#algo").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  S.algo = b.dataset.a;
  $$("#algo button").forEach((x) => x.classList.toggle("on", x === b));
  $("#noiseField").style.visibility = S.algo === "inductive" ? "visible" : "hidden";
  if ($("#imField")) $("#imField").style.visibility = S.algo === "inductive" ? "visible" : "hidden";
});
$("#noise").addEventListener("input", () => ($("#noiseOut").textContent = (+$("#noise").value).toFixed(2)));
$("#coverage").addEventListener("input", () => ($("#covOut").textContent = $("#coverage").value));
$("#btnDiscover").addEventListener("click", async () => {
  const r = await api("/api/discover", { algorithm: S.algo, im_variant: $("#imVariant")?.value || "auto", noise: +$("#noise").value, coverage: +$("#coverage").value, exclude: [...S.excluded] });
  const s = r.stats;
  $("#modelStats").innerHTML = stat(r.trained_on, "cases learned from") + stat(s.transitions, "steps") +
    stat(s["silent transitions"], "silent") + stat(s.places, "places") +
    stat(s["sound (WF-net)"] === true || String(s["sound (WF-net)"]).startsWith("yes") ? "YES" : "NO", "sound wf-net", !(s["sound (WF-net)"] === true || String(s["sound (WF-net)"]).startsWith("yes")));
  $("#modelNote").textContent = `${r.algorithm.toUpperCase()} · PETRI NET · DARKER = MORE FREQUENT`;
  await draw($("#net"), r.dot);
  if (r.tree_dot) {
    $("#treeNote").textContent = "PROCESS TREE · INDUCTIVE MINER · THE PETRI NET IS CONVERTED FROM THIS TREE";
    $("#treeLegend").innerHTML = r.tree_legend.map((l) => `<div><b>${esc(l.symbol)}</b><span><strong>${esc(l.operator.toUpperCase())}</strong> · ${esc(l.meaning)}</span></div>`).join("")
      + `<div><b class="tau">τ</b><span><strong>TAU</strong> · silent step: lets a branch be skipped</span></div>`;
    await draw($("#tree"), r.tree_dot);
    $("#treeText").textContent = r.tree_text;
    $(".treetext").hidden = false;
  } else {
    $("#treeNote").textContent = "PROCESS TREE";
    $("#treeLegend").innerHTML = "";
    $("#tree").innerHTML = `<div class="empty-note">${esc(r.algorithm)} builds a Petri net directly from the log's footprint (→ ‖ #); it does not produce a process tree. <b>Switch to INDUCTIVE and discover again to see the tree.</b></div>`;
    $(".treetext").hidden = true;
  }
  unlock("#s5");
  resetConformance();
  $$("#conf button").forEach((x) => x.classList.remove("on"));
  renderCases();
});

// ---- 05 conformance ---------------------------------------------------------------
const HOW = {
  tbr: (r) => [
    "Put <b>one token</b> in the start place i of the Petri net. Every token put in counts as <b>produced (p)</b>.",
    "Read the case event by event. For each event, find its transition. If all its input places hold a token it is <b>enabled</b>: fire it, taking tokens (<b>consumed, c</b>) and putting tokens in its output places (<b>produced, p</b>).",
    "If it is <b>not enabled</b>, first try free invisible steps (τ). If that fails, create the lacking tokens: these are <b>missing (m)</b>. Fire it anyway.",
    "At the end, consume the token in the end place o. Tokens still lying elsewhere are <b>remaining (r)</b>: steps that were started but never finished.",
    `Fitness = ½(1 − m/c) + ½(1 − r/p). For the whole log: m = ${r.summary["missing tokens"]}, c = ${r.summary.consumed}, r = ${r.summary["remaining tokens"]}, p = ${r.summary.produced} → <b>${r.summary["log fitness"]}</b>.`,
  ],
  footprint: (r) => [
    `From the log, collect every pair <b>a → b</b> where b directly follows a in some case (${r.log_pairs} pairs).`,
    "Turn the pairs into a <b>footprint matrix</b>: a → b (always this order, causal), a ← b (only the other order), a ‖ b (both orders, parallel), a # b (never next to each other).",
    `Do the same for the model: play out every run the Petri net allows and collect its pairs (${r.model_pairs} pairs)${r.truncated ? " (model too large/unbounded: exploration was cut off)" : ""}.`,
    `Compare the two matrices cell by cell. <b>${r.summary["differing cells"]}</b> of ${r.summary.cells} cells differ (red).`,
    `Footprint fitness = 1 − differing / all cells = <b>${r.summary["footprint fitness"]}</b>. Per case: every consecutive pair must be allowed by the model.`,
    "Limit: footprints only see <b>neighbouring</b> steps. A step skipped inside a parallel block often goes unnoticed; alignments catch it.",
  ],
  align: (r) => [
    "Write the case (the log) and a run of the model side by side, move by move.",
    "<b>Synchronous move</b>: both do the same step (cost 0). <b>Invisible model step τ</b>: cost 0.",
    "<b>Log move</b> (+): the case did a step the model cannot do here (cost 1). <b>Model move</b> (−): the model needs a step the case skipped (cost 1).",
    r.engine === "tree"
      ? "Search for the pairing with the <b>lowest total cost</b>. This model is large, so the search runs on the <b>process tree</b> instead of the Petri net: much faster, but on some cases it can report one or two deviations more than the true optimum."
      : "Search (A*) over the Petri net for the pairing with the <b>lowest total cost</b>: the optimal alignment. It names every deviation exactly.",
    `Fitness = 1 − cost / (case length + shortest model run). Average over all cases: <b>${r.summary["average fitness"]}</b>; ${r.summary["fitting cases %"]}% of cases fit perfectly.`,
  ],
  quality: () => [
    "<b>Fitness</b>: can the model replay the log?",
    "<b>Precision</b>: does the model allow only what the log shows? Low precision = the model allows much more than was ever done.",
    "<b>Generalization</b>: will the model fit future cases, rather than just these?",
    "<b>Simplicity</b>: how small and simple is the net? It is based on the average number of arcs per node.",
  ],
};
const W = { method: null, data: null, k: 0, timer: null, model: null };

function resetConformance() {
  ["#confStats", "#flagged", "#confTbl", "#movesTbl", "#confNet", "#fpLog", "#fpModel", "#fpLegend"].forEach((s) => ($(s).innerHTML = ""));
  ["#how", "#fpBox", "#varBox", "#walk"].forEach((s) => ($(s).hidden = true));
  $$("#conf button").forEach((x) => x.classList.remove("on"));
  stopPlay(); W.method = null;
}

$("#conf").addEventListener("click", async (e) => {
  const b = e.target.closest("button"); if (!b) return;
  const m = b.dataset.m;
  let r;
  // Alignments can take ~30 s on long traces: show how many variants are done.
  const tick = m === "align" ? setInterval(async () => {
    try { const p = await (await fetch("/api/progress")).json(); if (p.total && S.busy) $("#status").textContent = `ALIGNED ${p.done} / ${p.total}`; } catch {}
  }, 1000) : null;
  try { r = await api("/api/conformance", { method: m }); } catch { return; } finally { clearInterval(tick); }
  $$("#conf button").forEach((x) => x.classList.toggle("on", x === b));
  stopPlay(); W.method = m; W.model = r.dot || W.model;
  $("#how").innerHTML = HOW[m](r).map((t) => `<li><span>${t}</span></li>`).join(""); $("#how").hidden = false;
  const sm = r.summary;
  $("#confStats").innerHTML = Object.entries(sm).map(([k, v]) => stat(v ?? "—", k,
    (k.includes("fitting") && v < 100) || (k.includes("fitness") && v < 1))).join("");
  $("#flagged").innerHTML = r.cases ? (r.cases.length
    ? `<b>NON-CONFORMING (${r.cases.length}):</b>` + r.cases.map((c) => `<code>${esc(c)}</code>`).join("")
    : "<b>EVERY CASE FITS THE MODEL.</b>") : "";
  $("#fpBox").hidden = m !== "footprint";
  $("#varBox").hidden = m === "quality";
  $("#walk").hidden = true;
  const pick = (x) => x.i != null && walkVariant(x.i);
  const bad = (x) => (x.fit === false || x.violations > 0 || (x.fitness != null && x.fitness < 1) ? "bad" : "");
  if (m === "tbr") {
    table($("#confTbl"), r.table, [{ h: "#", f: (x) => (x.i ?? 0) + 1, cls: "num" }, { h: "cases", k: "cases", cls: "num" },
      { h: "fit", f: (x) => (x.fit ? "YES" : "<b class='redtxt'>NO</b>") }, { h: "fitness", k: "fitness", cls: "num" },
      { h: "m", k: "missing", cls: "num" }, { h: "r", k: "remaining", cls: "num" }, { h: "c", k: "consumed", cls: "num" }, { h: "p", k: "produced", cls: "num" }],
    { click: pick, rowClass: bad });
    table($("#movesTbl"), r.table, [{ h: "variant", f: (x) => flow(x.variant), cls: "wrap" }], { click: pick, rowClass: bad });
  } else if (m === "footprint") {
    drawMatrices(r);
    table($("#confTbl"), r.variants, [{ h: "#", f: (x) => (x.i ?? 0) + 1, cls: "num" }, { h: "cases", k: "cases", cls: "num" },
      { h: "violations", k: "violations", cls: "num" }, { h: "fitness", k: "fitness", cls: "num" },
      { h: "pairs the model forbids", f: (x) => x.details.length ? `<div class="flow">${x.details.map((d) => `<i class="minus">${esc(d)}</i>`).join("")}</div>` : "—", cls: "wrap" }],
    { click: pick, rowClass: bad });
    table($("#movesTbl"), r.variants, [{ h: "variant", f: (x) => flow(x.variant), cls: "wrap" }], { click: pick, rowClass: bad });
  } else if (m === "align") {
    table($("#confTbl"), r.table, [{ h: "#", f: (x) => (x.i ?? 0) + 1, cls: "num" }, { h: "cases", k: "cases", cls: "num" }, { h: "fitness", k: "fitness", cls: "num" },
      { h: "deviations (+extra / −skipped)", f: (x) => x.deviations === "none" ? "—" :
        `<div class="flow">${x.deviations.split("; ").map((d) => `<i class="${d[0] === "+" ? "plus" : "minus"}">${esc(d)}</i>`).join("")}</div>`, cls: "wrap" }],
    { click: pick, rowClass: bad });
    table($("#movesTbl"), r.moves, [{ h: "step", k: "activity", cls: "wrap" }, { h: "sync", k: "synchronous", cls: "num" },
      { h: "+extra", k: "log moves (extra)", cls: "num" }, { h: "−skipped", k: "model moves (skipped)", cls: "num" }]);
  }
  $("#confNetNote").textContent = m === "tbr" ? "MODEL · SHADE = HOW OFTEN EACH TRANSITION FIRED IN REPLAY"
    : m === "align" ? "MODEL · RED OUTLINE = STEP THE MODEL EXPECTS BUT CASES SKIPPED" : "MODEL";
  if (r.dot) await draw($("#confNet"), r.dot);
  renderCases(r.cases);
  // open the walkthrough on the first deviating variant (or the most frequent one)
  const rows = (m === "footprint" ? r.variants : r.table) || [];
  const first = rows.find((x) => bad(x)) || rows[0];
  if (m !== "quality" && first) walkVariant(first.i);
});

function drawMatrices(r) {
  const head = `<tr><th class="rowh"></th>${r.acts.map((a) => `<th title="${esc(a.name)}">${a.id}</th>`).join("")}</tr>`;
  const mk = (M, other) => head + M.map((row, i) => `<tr><th class="rowh" title="${esc(r.acts[i].name)}">${r.acts[i].id}</th>` +
    row.map((v, j) => `<td class="${i === j ? "self" : ""} ${other && other[i][j] !== v ? "d" : ""}" title="${esc(r.acts[i].name)} ${v} ${esc(r.acts[j].name)}">${v}</td>`).join("") + "</tr>").join("");
  $("#fpLog").innerHTML = mk(r.log);
  $("#fpModel").innerHTML = mk(r.model, r.log);
  $("#fpFormula").textContent = r.formula;
  table($("#fpLegend"), r.acts, [{ h: "id", k: "id" }, { h: "activity", k: "name", cls: "wrap" }]);
}

// ---- step-by-step walkthrough ----------------------------------------------------
async function walkVariant(i) {
  stopPlay();
  const d = await api("/api/walk", { method: W.method, i });
  W.data = d; W.k = 0;
  const w = $("#walk"); w.hidden = false;
  const name = { tbr: "TOKEN GAME", footprint: "PAIR-BY-PAIR FOOTPRINT CHECK", align: "OPTIMAL ALIGNMENT" }[W.method];
  $("#walkTitle").textContent = `${name} · VARIANT #${i + 1} · ${d.n_cases} CASE${d.n_cases > 1 ? "S" : ""} (${d.cases.slice(0, 6).join(", ")}${d.n_cases > 6 ? "…" : ""})`;
  $("#walkFormula").textContent = (W.method === "align" ? "FITNESS = " : "FITNESS = ") + d.formula;
  const steps = W.method === "align" ? d.moves : d.steps;
  if (W.method === "tbr") {
    table($("#walkTbl"), steps, [{ h: "#", f: (x) => steps.indexOf(x), cls: "num" }, { h: "event", k: "event", cls: "wrap" },
      { h: "fired", f: (x) => esc(x.fired.join(" ")) }, { h: "p", k: "p", cls: "num" }, { h: "c", k: "c", cls: "num" }, { h: "m", k: "m", cls: "num" }],
    { click: (x) => goto(steps.indexOf(x)), rowClass: (x) => "k-" + x.kind });
    $("#walkLegend").textContent = "● = TOKEN · RED PLACE = MISSING TOKEN ADDED · RED BOX = FIRED NOW";
  } else if (W.method === "footprint") {
    table($("#walkTbl"), steps, [{ h: "#", f: (x) => steps.indexOf(x) + 1, cls: "num" }, { h: "pair in the case", k: "pair", cls: "wrap" },
      { h: "model says", k: "model" }, { h: "", f: (x) => `<span class="mv ${x.ok ? "ok" : "bad"}">${x.ok ? "ALLOWED" : "VIOLATION"}</span>` }],
    { click: (x) => goto(steps.indexOf(x)), rowClass: (x) => (x.ok ? "" : "k-bad") });
    $("#walkLegend").textContent = "FOOTPRINTS COMPARE NEIGHBOURING STEPS, NOT TOKENS";
  } else {
    table($("#walkTbl"), steps, [{ h: "#", f: (x) => steps.indexOf(x) + 1, cls: "num" }, { h: "log", k: "log", cls: "wrap" }, { h: "model", k: "model", cls: "wrap" },
      { h: "move", f: (x) => `<span class="mv ${x.type}">${x.type.toUpperCase()}</span>` }, { h: "cost", k: "cost", cls: "num" }],
    { click: (x) => goto(steps.indexOf(x)), rowClass: (x) => "k-" + x.type });
    $("#walkLegend").textContent = "BLACK = SYNC MOVE NOW · RED = MODEL MOVE (SKIPPED IN THE CASE) · GREY = DONE";
  }
  if (W.method === "footprint") { $("#walkNet").innerHTML = ""; $("#walkNet").closest(".walk-graph").hidden = true; }
  else { $("#walkNet").closest(".walk-graph").hidden = false; await draw($("#walkNet"), W.model); }
  goto(0);
  w.scrollIntoView({ behavior: "smooth", block: "start" });
}

function stepsOf() { return W.data ? (W.method === "align" ? W.data.moves : W.data.steps) : []; }
function goto(k) {
  const steps = stepsOf(); if (!steps.length) return;
  W.k = Math.max(0, Math.min(steps.length - 1, k));
  const s = steps[W.k];
  $("#walkPos").textContent = `${W.k + 1} / ${steps.length}`;
  $$("#walkTbl tbody tr").forEach((tr, i) => tr.classList.toggle("cur", i === W.k));
  const tr = $$("#walkTbl tbody tr")[W.k]; if (tr) tr.scrollIntoView({ block: "nearest" });
  const now = $("#walkNow");
  if (W.method === "tbr") {
    now.className = "walk-now " + (s.kind === "ok" ? "" : s.kind);
    now.innerHTML = `<em>EVENT: ${esc(s.event)}</em>${esc(s.action)}`;
    const last = W.k === steps.length - 1;
    $("#walkCounters").innerHTML = [["p", s.p, "PRODUCED"], ["c", s.c, "CONSUMED"], ["m", s.m, "MISSING"], ["r", last ? (s.r ?? 0) : "…", "REMAINING"]]
      .map(([k, v, l]) => `<div><b>${v}</b><span>${k} · ${l}</span></div>`).join("");
    paintTokens(s);
  } else if (W.method === "footprint") {
    now.className = "walk-now " + (s.ok ? "" : "bad");
    now.innerHTML = `<em>PAIR ${W.k + 1}</em>${esc(s.pair)} — model: ${esc(s.model)}`;
    const done = steps.slice(0, W.k + 1); const v = done.filter((x) => !x.ok).length;
    $("#walkCounters").innerHTML = `<div><b>${done.length}</b><span>PAIRS CHECKED</span></div><div><b>${v}</b><span>VIOLATIONS SO FAR</span></div><div><b>${steps.length}</b><span>PAIRS IN CASE</span></div>`;
  } else {
    now.className = "walk-now " + (s.type === "log" || s.type === "model" ? "bad" : s.type === "silent" ? "silent" : "");
    now.innerHTML = `<em>MOVE ${W.k + 1} · ${s.type.toUpperCase()} MOVE · COST ${s.cost}</em>LOG: ${esc(s.log)}  ·  MODEL: ${esc(s.model)}<br>${esc(s.why)}`;
    const done = steps.slice(0, W.k + 1);
    $("#walkCounters").innerHTML = [["SYNC", done.filter((x) => x.type === "sync").length], ["LOG MOVES (+)", done.filter((x) => x.type === "log").length],
      ["MODEL MOVES (−)", done.filter((x) => x.type === "model").length], ["COST SO FAR", done.reduce((a, x) => a + x.cost, 0)]]
      .map(([l, v]) => `<div><b>${v}</b><span>${l}</span></div>`).join("");
    paintAlign(steps, W.k);
  }
}
$(".player").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  const n = stepsOf().length;
  if (b.dataset.p === "play") return W.timer ? stopPlay() : startPlay();
  stopPlay();
  goto({ first: 0, prev: W.k - 1, next: W.k + 1, last: n - 1 }[b.dataset.p]);
});
document.addEventListener("keydown", (e) => {
  if ($("#walk").hidden || e.target.matches("input, select, textarea")) return;
  if (e.key === "ArrowRight") { stopPlay(); goto(W.k + 1); }
  if (e.key === "ArrowLeft") { stopPlay(); goto(W.k - 1); }
});
function startPlay() {
  if (W.k >= stepsOf().length - 1) goto(0);
  $("#playBtn").textContent = "PAUSE"; $("#playBtn").classList.add("on");
  W.timer = setInterval(() => { if (W.k >= stepsOf().length - 1) return stopPlay(); goto(W.k + 1); }, 900);
}
function stopPlay() {
  clearInterval(W.timer); W.timer = null;
  const b = $("#playBtn"); if (b) { b.textContent = "PLAY"; b.classList.remove("on"); }
}

// Graphviz SVG: each node is <g class="node"><title>ID</title>…</g>; ids are P1/T3/τ2 from the server.
function nodes(el) {
  const out = {};
  el.querySelectorAll("g.node").forEach((g) => { const t = g.querySelector("title"); if (t) out[t.textContent] = g; });
  return out;
}
function shapeOf(g) { return g.querySelector("ellipse, polygon"); }
function remember(g) {
  const s = shapeOf(g); if (s && !s.dataset.fill) { s.dataset.fill = s.getAttribute("fill") || "none"; s.dataset.stroke = s.getAttribute("stroke") || "#111111"; }
  return s;
}
function paintTokens(s) {
  const N = nodes($("#walkNet"));
  for (const [id, g] of Object.entries(N)) {
    const sh = remember(g); if (!sh) continue;
    sh.setAttribute("fill", sh.dataset.fill); sh.setAttribute("stroke", sh.dataset.stroke); sh.setAttribute("stroke-width", "1.5");
    g.querySelectorAll("text").forEach((t) => (t.style.fill = ""));
    if (sh.tagName === "ellipse") {
      g.querySelectorAll(".tok").forEach((t) => t.remove());
      const cx = +sh.getAttribute("cx"), cy = +sh.getAttribute("cy");
      g.querySelectorAll("text").forEach((t) => { if (Math.abs(+t.getAttribute("x") - cx) < 2 && !t.classList.contains("tok")) t.style.display = "none"; });
      const n = s.marking[id] || 0;
      if (s.missing_at.includes(id)) { sh.setAttribute("fill", "#E61919"); sh.setAttribute("stroke", "#E61919"); }
      if (n) {
        const t = document.createElementNS("http://www.w3.org/2000/svg", "text");
        t.setAttribute("class", "tok"); t.setAttribute("x", cx); t.setAttribute("y", cy + 5); t.setAttribute("text-anchor", "middle");
        t.setAttribute("font-size", n > 1 ? "13" : "16"); t.setAttribute("font-weight", "700");
        t.setAttribute("fill", s.missing_at.includes(id) ? "#F4F4F0" : "#111111");
        t.textContent = n > 1 ? String(n) : "●";
        g.appendChild(t);
      }
    } else if (s.fired.includes(id)) {
      sh.setAttribute("fill", "#E61919"); sh.setAttribute("stroke", "#E61919"); sh.setAttribute("stroke-width", "3");
      g.querySelectorAll("text").forEach((t) => (t.style.fill = "#F4F4F0"));
    }
  }
  focusNode(N[s.fired[s.fired.length - 1]]);
}
function paintAlign(steps, k) {
  const N = nodes($("#walkNet"));
  for (const g of Object.values(N)) {
    const sh = remember(g); if (!sh) continue;
    sh.setAttribute("fill", sh.dataset.fill); sh.setAttribute("stroke", sh.dataset.stroke); sh.setAttribute("stroke-width", "1.5");
    g.querySelectorAll("text").forEach((t) => (t.style.fill = ""));
  }
  steps.slice(0, k + 1).forEach((s, i) => {
    const g = s.t && N[s.t]; if (!g) return;
    const sh = shapeOf(g); const nowStep = i === k;
    if (s.type === "model") { sh.setAttribute("stroke", "#E61919"); sh.setAttribute("stroke-width", "3"); }
    if (nowStep) {
      sh.setAttribute("fill", s.type === "model" ? "#E61919" : "#111111");
      g.querySelectorAll("text").forEach((t) => (t.style.fill = "#F4F4F0"));
    } else if (s.type === "sync") sh.setAttribute("fill", "#B8B6AE");
  });
  focusNode(steps[k].t && N[steps[k].t]);
}
function focusNode(g) {
  if (!g) return;
  const box = $("#walkNet"), r = g.getBoundingClientRect(), b = box.getBoundingClientRect();
  if (r.left < b.left || r.right > b.right || r.top < b.top || r.bottom > b.bottom)
    box.scrollTo({ left: box.scrollLeft + r.left - b.left - b.width / 2, top: box.scrollTop + r.top - b.top - b.height / 2, behavior: "smooth" });
}

init();
