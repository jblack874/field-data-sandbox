"use strict";
/* Engineering workbench. The server does every calculation; this file only edits, draws and asks. */
(() => {
  const $ = (id) => document.getElementById(id);
  const STEP = 900000;
  const KEY = "fds-workbench";
  const LIGHT = ["#0a6c63", "#4f46e5", "#b5179e", "#0369a1", "#9a3412", "#525c63", "#7c3aed", "#0e7490"];
  const DARK = ["#4fd1c2", "#a5b4fc", "#f0abfc", "#7dd3fc", "#fdba74", "#cbd5e1", "#c4b5fd", "#67e8f9"];
  const DASH = { solid: "Solid", dashed: "Dashed", dotted: "Dotted" };
  const STARTER = `# Tubing-casing pressure differential
# TP, CP and the other names follow the well picked at the top right.

DP = TP - CP

DP_FAST = rolling_avg(DP, "1h")
DP_SLOW = rolling_avg(DP, "24h")
DP_DEVIATION = abs(DP_FAST - DP_SLOW)

# Limits you can also change below the editor. Demo values that suit the 7-day sample data.
WATCH_ENTER = parameter("Watch enter", 0.6, unit="psi")
WATCH_CLEAR = parameter("Watch clear", 0.4, unit="psi")
WARN_ENTER = parameter("Warning enter", 1.2, unit="psi")
WARN_CLEAR = parameter("Warning clear", 0.8, unit="psi")
CRIT_ENTER = parameter("Critical enter", 1.7, unit="psi")
CRIT_CLEAR = parameter("Critical clear", 1.2, unit="psi")

# Each level must hold before it turns on, and must drop below a lower limit before it turns off.
WATCH_ON = hysteresis(DP_DEVIATION, enter=WATCH_ENTER, clear=WATCH_CLEAR, enter_for="15m", clear_for="30m")
WARN_ON = hysteresis(DP_DEVIATION, enter=WARN_ENTER, clear=WARN_CLEAR, enter_for="30m", clear_for="30m")
CRIT_ON = hysteresis(DP_DEVIATION, enter=CRIT_ENTER, clear=CRIT_CLEAR, enter_for="30m", clear_for="30m")

PRESSURE_STATE = state(name="Pressure state", rules=[
    ("UNKNOWN", NOT is_valid(DP_DEVIATION)),
    ("CRITICAL", CRIT_ON),
    ("WARNING", WARN_ON),
    ("WATCH", WATCH_ON),
    ("NORMAL", True),
])

alarm(name="Pressure differential", when=PRESSURE_STATE == "CRITICAL",
      message="Differential is far from its daily normal", acknowledge=True)

output("DP", DP, unit="psi")
output("DP deviation", DP_DEVIATION, unit="psi")
output("Pressure state", PRESSURE_STATE, type="state")
overlay_state(PRESSURE_STATE, style="background_and_ribbon")
`;

  const S = {
    token: null, company: "000", ref: null, functions: [], formulas: [], fnByName: {}, tagByName: {},
    well: 1, calc: null, savedSource: "", params: {}, result: null, resultCode: null, raw: {}, rawWell: null,
    axes: [], series: {}, hiddenAuto: [], stateLine: "", showRibbon: {}, view: null, cut: null, playing: null,
    leftTab: "why", rightTab: "code", why: null, fleet: null, compare: null, fav: [], recent: [], theme: "auto", run: 0,
  };
  let chart = null, editor = null, marks = [], timer = null, saveTimer = null;

  // ------------------------------------------------------------------ small helpers

  function h(tag, props = {}, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "style") for (const [p, x] of Object.entries(v)) el.style.setProperty(p, x);
      else if (k === "value") el.value = v;
      else if (k === "checked" || k === "disabled" || k === "selected") el[k] = Boolean(v);
      else el.setAttribute(k === "cls" ? "class" : k, v === true ? "" : v);
    }
    el.append(...kids.flat(9).filter((x) => x !== null && x !== undefined && x !== false));
    return el;
  }
  const fill = (el, ...kids) => { el.replaceChildren(...kids.flat(9).filter((x) => x !== null && x !== undefined && x !== false)); return el; };
  const pad = (n) => String(n).padStart(2, "0");
  const when = (ms) => { const d = new Date(ms); return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`; };
  const hours = (x) => (x >= 48 ? `${(x / 24).toFixed(1)} days` : `${Math.floor(x)}h ${pad(Math.round((x % 1) * 60))}m`);
  const pct = (x) => `${(100 * x).toFixed(1)}%`;
  function num(v, unit) {
    if (v === null || v === undefined) return "missing";
    if (v === true || v === false) return String(v);
    if (typeof v !== "number") return String(v);
    const a = Math.abs(v), text = a >= 1000 ? v.toLocaleString("en-US", { maximumFractionDigits: 0 }) : a >= 100 ? v.toFixed(1) : a >= 1 || a === 0 ? v.toFixed(2) : v.toPrecision(3);
    return unit ? `${text} ${unit}` : text;
  }
  const isDark = () => S.theme === "dark" || (S.theme === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
  const palette = (i) => (isDark() ? DARK : LIGHT)[i % DARK.length];
  const css = (name) => { const p = h("span", { style: { color: `var(${name})` } }); document.body.append(p); const c = getComputedStyle(p).color; p.remove(); return c; };

  function banner(text, error) {
    $("banner").hidden = !text;
    $("banner").textContent = text || "";
    $("banner").classList.toggle("error", Boolean(error));
  }

  async function api(path, options = {}) {
    const url = new URL(path, location.origin);
    if (!url.searchParams.has("companyId")) url.searchParams.set("companyId", S.company);
    let res;
    try {
      res = await fetch(url, {
        method: options.method || "GET", signal: options.signal,
        headers: { "Content-Type": "application/json", ...(S.token ? { Authorization: `Bearer ${S.token}` } : {}) },
        body: options.body === undefined ? undefined : JSON.stringify(options.body),
      });
    } catch (err) {
      if (err.name === "AbortError") throw err;
      throw new Error("The server did not answer. Check that it is still running.");
    }
    if (res.status === 401) {
      signedOut(options.login ? "Wrong user name, password or company ID." : "Your session ended. Sign in again; your code is still here.");
      const stop = new Error("signed out"); stop.name = "AbortError"; throw stop;
    }
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      const d = body.detail;
      const err = new Error(typeof d === "string" ? d : d && d.message ? d.message + (d.hint ? ` ${d.hint}` : "") : `The server answered ${res.status}`);
      err.detail = d; throw err;
    }
    return body;
  }
  const guard = (fn) => async (...a) => { try { await fn(...a); } catch (e) { if (e.name !== "AbortError") { console.error(e); banner(e.message, true); } } };

  // ------------------------------------------------------------------ sign-in and saved browser state

  function signedOut(text) {
    S.token = null; sessionStorage.removeItem("fds-session"); stopReplay();
    $("app").hidden = true; $("auth").hidden = false; $("btn-signout").hidden = true; $("well-label").hidden = true;
    banner(text, true);
  }

  function remember() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      try {
        localStorage.setItem(KEY, JSON.stringify({
          source: editor.getValue(), name: $("calc-name").value, params: S.params, calc: S.calc && { id: S.calc.id, revision: S.calc.revision, name: S.calc.name },
          savedSource: S.savedSource, well: S.well, layout: layoutBody(), fav: S.fav, recent: S.recent, theme: S.theme, right: $("app").style.getPropertyValue("--right"),
        }));
      } catch { /* browser storage is a convenience only */ }
    }, 250);
  }
  function recall() { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; } }

  const layoutBody = () => ({ axes: S.axes, series: S.series, hiddenAuto: S.hiddenAuto, stateLine: S.stateLine, showRibbon: S.showRibbon });
  function useLayout(body) {
    S.axes = Array.isArray(body.axes) ? body.axes : []; S.series = body.series || {}; S.hiddenAuto = body.hiddenAuto || [];
    S.stateLine = body.stateLine || ""; S.showRibbon = body.showRibbon || {};
  }

  // ------------------------------------------------------------------ running the code

  const codeBody = (extra = {}) => ({ source: editor.getValue(), params: S.params, name: S.calc ? S.calc.name : "draft", well: S.well, ...extra });

  function runSoon() { clearTimeout(timer); timer = setTimeout(guard(run), 450); }

  async function run() {
    const turn = ++S.run;
    const body = codeBody();
    const result = await api("/sandbox/calculations/preview", { method: "POST", body });
    if (turn !== S.run) return;
    showProblems(result);
    if (!result.ok) { $("chart-note").textContent = "Showing the last version that worked. Fix the problem under the editor to update it."; return; }
    S.result = result; S.resultCode = body;
    adoptSeries();
    await loadRaw();
    if (turn !== S.run) return;
    if (S.cut !== null) S.cut = Math.min(S.cut, result.count);
    if (!S.view) setRange("7d", false);
    renderParams(); draw(); renderLeft(); remember();
    $("chart-note").textContent = "";
  }

  function showProblems(result) {
    marks.forEach((m) => m.clear()); marks = [];
    editor.eachLine((l) => { editor.removeLineClass(l, "background", "cm-badline"); });
    const list = [...result.errors, ...(result.warnings || [])];
    for (const e of result.errors) {
      if (!e.line || e.line > editor.lineCount()) continue;
      editor.addLineClass(e.line - 1, "background", "cm-badline");
      const ch = Math.max(0, (e.column || 1) - 1), token = editor.getTokenAt({ line: e.line - 1, ch: ch + 1 });
      marks.push(editor.markText({ line: e.line - 1, ch }, { line: e.line - 1, ch: Math.max(ch + 1, token.end) }, { className: "cm-bad" }));
    }
    fill($("problems"), list.map((e) => h("button", {
      type: "button", cls: `problem${e.category === "Warning" ? " warning" : ""}`,
      onclick: () => { if (e.line) { editor.focus(); editor.setCursor(e.line - 1, Math.max(0, (e.column || 1) - 1)); } },
    }, h("strong", {}, `${e.category === "Warning" ? "Check" : `${e.category} error`}${e.line ? `, line ${e.line}` : ""}: `), e.message, e.hint ? h("span", {}, ` ${e.hint}`) : "")));
  }

  function renderParams() {
    if ($("params").contains(document.activeElement)) return;
    fill($("params"), S.result.parameters.map((p) => h("label", { cls: p.value !== p.default ? "changed" : "", title: `Default ${p.default}. Set on line ${p.line}.` },
      p.label,
      h("input", { type: "number", step: "any", value: p.value, min: p.min, max: p.max, onchange: (e) => {
        const v = e.target.valueAsNumber;
        if (Number.isNaN(v) || v === p.default) delete S.params[p.label]; else S.params[p.label] = v;
        e.target.blur(); saveNote(); runSoon();
      } }), p.unit ? h("span", { cls: "note" }, p.unit) : "")),
      Object.keys(S.params).length ? h("button", { type: "button", cls: "link", onclick: () => { S.params = {}; saveNote(); runSoon(); } }, "Use defaults") : "");
  }

  async function loadRaw() {
    if (S.rawWell !== S.well) { S.raw = {}; S.rawWell = S.well; }
    const wanted = Object.keys(S.series).filter((k) => k.startsWith("tag:")).map((k) => k.slice(4)).filter((n) => S.tagByName[n] && !S.raw[n]);
    if (!wanted.length) return;
    const got = await api(`/sandbox/series?well=${S.well}&tags=${encodeURIComponent(wanted.join(","))}`);
    if (got.start !== S.result.start || got.count !== S.result.count) S.raw = {};
    Object.assign(S.raw, got.series);
  }

  // ------------------------------------------------------------------ axes and lines

  function axisFor(unit) {
    const same = S.axes.find((a) => a.unit === (unit || ""));
    if (same) return same.id;
    if (S.axes.length >= 8) return S.axes[S.axes.length - 1].id;
    return addAxis(unit || "").id;
  }
  function addAxis(unit) {
    const id = Math.max(0, ...S.axes.map((a) => a.id)) + 1;
    const left = S.axes.filter((a) => a.side === "left").length, right = S.axes.length - left;
    const axis = { id, name: "", unit, side: left <= right ? "left" : "right", min: null, max: null, log: false, inverse: false, show: true, grid: !S.axes.length };
    S.axes.push(axis);
    return axis;
  }
  function addSeries(key, unit, ownAxis) {
    if (S.series[key]) { S.series[key].visible = true; return; }
    const used = Object.values(S.series).map((s) => s.slot);
    let slot = 0; while (used.includes(slot)) slot += 1;
    S.series[key] = { axis: ownAxis && S.axes.length < 8 ? addAxis(unit || "").id : axisFor(unit), slot, color: null, width: 1.6, dash: "solid", opacity: 1, step: false, visible: true };
  }

  /** New numeric results and the measurements behind them join the chart by themselves, once. */
  function adoptSeries() {
    const live = new Set(), judged = new Set(S.result.overlays.flatMap((o) => o.thresholds.map((t) => t.output)));
    for (const o of S.result.outputs) {
      if (o.kind !== "num") continue;
      const key = `out:${o.name}`; live.add(key);
      if (!S.series[key] && !S.hiddenAuto.includes(key)) addSeries(key, o.unit, judged.has(o.name));
    }
    const direct = Object.values(S.result.sources).filter((s) => S.ref.wells[S.well - 1] && Object.values(S.ref.wells[S.well - 1].devices).includes(s.device));
    for (const s of direct) {
      const tag = S.ref.tags.find((t) => t.field === s.field && t.title === s.title);
      if (!tag || tag.kind !== "num") continue;
      const key = `tag:${tag.names[0]}`; live.add(key);
      const shown = Object.keys(S.series).filter((k) => k.startsWith("tag:")).length;
      if (!S.series[key] && !S.hiddenAuto.includes(key) && shown < 4) { addSeries(key, tag.unit); S.series[key].auto = true; S.series[key].opacity = 0.7; }
    }
    for (const [key, s] of Object.entries(S.series)) if (!live.has(key) && (key.startsWith("out:") || s.auto)) delete S.series[key];
    dropEmptyAxes();
  }
  function dropEmptyAxes() {
    const used = new Set(Object.values(S.series).map((s) => s.axis));
    S.axes = S.axes.filter((a) => used.has(a.id) || a.pinned);
  }
  const labelOf = (key) => (key.startsWith("tag:") ? (S.tagByName[key.slice(4)] || {}).title || key.slice(4) : key.slice(4));
  function dataOf(key) {
    if (key.startsWith("tag:")) { const r = S.raw[key.slice(4)]; return r && r.kind === "num" ? { values: r.values, unit: r.unit } : null; }
    const o = S.result.outputs.find((x) => x.name === key.slice(4));
    return o && o.kind === "num" ? { values: o.values, unit: o.unit } : null;
  }
  const colorOf = (s) => s.color || palette(s.slot);

  function renderAxes() {
    const panel = $("axes-panel");
    if (panel.hidden || !S.result) return;
    const change = (fn) => (e) => { fn(e.target); draw(); renderAxes(); remember(); };
    const value = (t) => (t.value === "" || Number.isNaN(t.valueAsNumber) ? null : t.valueAsNumber);
    const check = (o, k, label) => h("input", { type: "checkbox", checked: o[k], "aria-label": label, onchange: change((t) => { o[k] = t.checked; }) });
    fill(panel,
      h("table", {}, h("thead", {}, h("tr", {}, ["Axis", "Name", "Side", "From", "To", "Log", "Flip", "Grid", "Show", ""].map((x) => h("th", {}, x)))),
        h("tbody", {}, S.axes.map((a, i) => h("tr", {},
          h("td", {}, `${i + 1} ${a.unit ? `(${a.unit})` : ""}`),
          h("td", {}, h("input", { cls: "short", value: a.name, placeholder: a.unit, "aria-label": `Axis ${i + 1} name`, onchange: change((t) => { a.name = t.value.slice(0, 30); }) })),
          h("td", {}, h("select", { "aria-label": `Axis ${i + 1} side`, onchange: change((t) => { a.side = t.value; }) }, ["left", "right"].map((x) => h("option", { value: x, selected: a.side === x }, x)))),
          h("td", {}, h("input", { type: "number", step: "any", placeholder: "auto", value: a.min, "aria-label": `Axis ${i + 1} from`, onchange: change((t) => { a.min = value(t); }) })),
          h("td", {}, h("input", { type: "number", step: "any", placeholder: "auto", value: a.max, "aria-label": `Axis ${i + 1} to`, onchange: change((t) => { a.max = value(t); }) })),
          h("td", {}, check(a, "log", `Axis ${i + 1} log scale`)), h("td", {}, check(a, "inverse", `Axis ${i + 1} flipped`)),
          h("td", {}, check(a, "grid", `Axis ${i + 1} grid lines`)), h("td", {}, check(a, "show", `Axis ${i + 1} shown`)),
          h("td", {}, h("button", { type: "button", cls: "secondary chip", onclick: () => { a.min = a.max = null; a.log = a.inverse = false; draw(); renderAxes(); remember(); } }, "Auto")))))),
      h("table", { style: { "margin-top": "8px" } }, h("thead", {}, h("tr", {}, ["Line", "Axis", "Color", "Width", "Style", "Fade", "Steps", "Show", ""].map((x) => h("th", {}, x)))),
        h("tbody", {}, Object.entries(S.series).map(([key, s]) => h("tr", {},
          h("td", {}, h("span", { cls: "dot", style: { background: colorOf(s) } }), labelOf(key)),
          h("td", {}, h("select", { "aria-label": `${labelOf(key)} axis`, onchange: (e) => {
            if (e.target.value === "new") { const a = addAxis((dataOf(key) || {}).unit || ""); s.axis = a.id; } else s.axis = Number(e.target.value);
            dropEmptyAxes(); draw(); renderAxes(); remember();
          } }, S.axes.map((a, i) => h("option", { value: a.id, selected: a.id === s.axis }, `${i + 1} ${a.name || a.unit}`)), S.axes.length < 8 ? h("option", { value: "new" }, "Its own axis") : "")),
          h("td", {}, h("input", { type: "color", value: colorOf(s), "aria-label": `${labelOf(key)} color`, onchange: change((t) => { s.color = t.value; }) })),
          h("td", {}, h("input", { type: "number", min: 0.5, max: 6, step: 0.5, value: s.width, "aria-label": `${labelOf(key)} width`, onchange: change((t) => { s.width = value(t) || 1.6; }) })),
          h("td", {}, h("select", { "aria-label": `${labelOf(key)} style`, onchange: change((t) => { s.dash = t.value; }) }, Object.entries(DASH).map(([k, v]) => h("option", { value: k, selected: s.dash === k }, v)))),
          h("td", {}, h("input", { type: "number", min: 0.1, max: 1, step: 0.1, value: s.opacity, "aria-label": `${labelOf(key)} opacity`, onchange: change((t) => { s.opacity = value(t) || 1; }) })),
          h("td", {}, check(s, "step", `${labelOf(key)} as steps`)), h("td", {}, check(s, "visible", `${labelOf(key)} shown`)),
          h("td", {}, h("button", { type: "button", cls: "secondary chip", onclick: () => {
            delete S.series[key]; if (!S.hiddenAuto.includes(key)) S.hiddenAuto.push(key);
            dropEmptyAxes(); draw(); renderAxes(); remember();
          } }, "Remove")))))),
      h("div", { cls: "bar", style: { "margin-top": "8px" } },
        h("label", { cls: "inline" }, "Color a line by state ", h("select", { onchange: change((t) => { S.stateLine = t.value; }) },
          h("option", { value: "" }, "None"), Object.keys(S.series).map((k) => h("option", { value: k, selected: S.stateLine === k }, labelOf(k))))),
        ribbonChoices().map((r) => h("label", { cls: "inline" }, h("input", { type: "checkbox", checked: r.on, onchange: change((t) => { S.showRibbon[r.key] = t.checked; }) }), `Ribbon: ${r.title}`)),
        S.hiddenAuto.length ? h("button", { type: "button", cls: "secondary chip", onclick: guard(async () => { S.hiddenAuto = []; adoptSeries(); await loadRaw(); draw(); renderAxes(); remember(); }) }, "Bring back removed lines") : "",
        h("button", { type: "button", cls: "secondary chip", onclick: guard(async () => { useLayout({}); adoptSeries(); await loadRaw(); draw(); renderAxes(); remember(); }) }, "Start the layout over")));
  }

  // ------------------------------------------------------------------ states on the chart

  function ribbonChoices() {
    const over = Object.fromEntries(S.result.overlays.map((o) => [o.state, o]));
    const out = S.result.states.map((s) => ({ key: s.key, title: s.title === s.key ? s.key : `${s.key}`, state: s, on: S.showRibbon[s.key] ?? (!over[s.key] || over[s.key].style !== "background") }));
    for (const o of S.result.outputs) if (o.kind === "bool" || o.kind === "cat") out.push({ key: o.name, title: o.name, state: asState(o), on: S.showRibbon[o.name] ?? true });
    return out;
  }
  function asState(o) {
    const names = [...new Set(o.values.map((v) => (v === null ? "missing" : String(v))))], colors = {}, spans = [];
    names.forEach((n, i) => { colors[n] = n === "missing" ? "#94A3B8" : n === "true" ? "#F97316" : n === "false" ? (isDark() ? "#334047" : "#d5dddb") : palette(i); });
    let from = 0;
    for (let i = 1; i <= o.values.length; i++) if (i === o.values.length || o.values[i] !== o.values[from]) {
      const v = o.values[from]; spans.push({ start: S.result.start + from * STEP, end: S.result.start + i * STEP, state: v === null ? "missing" : String(v), why: "" }); from = i;
    }
    return { key: o.name, title: o.name, names, colors, intervals: spans };
  }
  const cutTime = () => S.result.start + (S.cut ?? S.result.count) * STEP;
  /** During replay, nothing after the replay time is drawn. Every function looks only backward, so this equals running live. */
  const spansOf = (state) => state.intervals.filter((i) => i.start < cutTime()).map((i) => ({ ...i, end: Math.min(i.end, cutTime()) }));
  const spanAt = (state, t) => { const l = state.intervals; let a = 0, b = l.length - 1; while (a <= b) { const m = (a + b) >> 1; if (t < l[m].start) b = m - 1; else if (t >= l[m].end) a = m + 1; else return m; } return -1; };

  function renderBadges() {
    fill($("badges"), S.result.states.map((s) => {
      const list = spansOf(s); if (!list.length) return "";
      const last = list[list.length - 1], open = S.result.alarms.filter((a) => a.start < cutTime() && (a.end === null || a.end > cutTime())).length;
      return h("div", { cls: "badge", style: { "--c": s.colors[last.state] } }, h("div", {}, h("strong", {}, last.state), `${s.key} for ${hours((last.end - last.start) / 3600000)}`,
        open ? ` · ${open} open alarm${open > 1 ? "s" : ""}` : "", S.calc ? ` · revision ${S.calc.revision}${changed() ? " (edited)" : ""}` : " · not saved"), h("div", { cls: "why" }, last.why));
    }));
  }

  let hatch = null;
  function hatching() {
    if (hatch) return hatch;
    const c = document.createElement("canvas"); c.width = c.height = 8; const g = c.getContext("2d");
    g.strokeStyle = "rgba(148,163,184,.55)"; g.lineWidth = 1.5; g.beginPath(); g.moveTo(-2, 6); g.lineTo(6, -2); g.moveTo(2, 10); g.lineTo(10, 2); g.stroke();
    return (hatch = { image: c, repeat: "repeat" });
  }
  const tint = (hex, a) => `${hex}${Math.round(a * 255).toString(16).padStart(2, "0")}`;

  /** Every reading in view, never thinned, so the line and the hover box always show real readings. */
  const inView = () => [Math.max(0, Math.floor((S.view.start - S.result.start) / STEP)), Math.min(S.cut ?? S.result.count, Math.ceil((S.view.end - S.result.start) / STEP) + 1)];
  function pointsOf(key) { const [a, b] = inView(), v = dataOf(key).values, out = []; for (let i = a; i < b; i++) out.push([S.result.start + i * STEP, v[i]]); return out; }
  const drawn = () => Object.keys(S.series).filter((k) => S.series[k].visible && dataOf(k));

  function draw() {
    if (!S.result || !chart) return;
    const R = S.result, n = S.cut ?? R.count, t0 = R.start, keys = drawn();
    const muted = css("--muted"), line = css("--line"), text = css("--text"), panel = css("--panel");
    const axes = S.axes.length ? S.axes : [{ id: 0, name: "", unit: "", side: "left", show: true, grid: true }];
    const offsets = { left: 0, right: 0 };
    const ribbons = ribbonChoices().filter((r) => r.on), low = 70 + ribbons.length * 24;
    const clipped = [], [first, last] = inView();
    const yAxis = axes.map((a) => {
      const mine = keys.filter((k) => S.series[k].axis === a.id), color = mine.length === 1 ? colorOf(S.series[mine[0]]) : muted, side = a.show ? offsets[a.side] : 0;
      if (a.show) offsets[a.side] += 58;
      const ok = !a.log || mine.every((k) => dataOf(k).values.every((v) => v === null || v > 0));
      const low = a.min, high = a.max !== null && a.min !== null && a.max <= a.min ? null : a.max;
      return { type: a.log && ok ? "log" : "value", name: a.name || a.unit || "", position: a.side, offset: side, scale: true, nameLocation: a.inverse ? "start" : "end", min: low ?? undefined, max: high ?? undefined, inverse: Boolean(a.inverse), show: Boolean(a.show),
        nameTextStyle: { color, fontSize: 11 }, axisLine: { show: true, lineStyle: { color } }, axisLabel: { color, fontSize: 11, hideOverlap: true, formatter: (v) => (Math.abs(v) >= 10000 ? `${+(v / 1000).toFixed(1)}k` : String(+v.toFixed(3))) },
        splitLine: { show: Boolean(a.grid), lineStyle: { color: line } }, axisPointer: { show: false } };
    });
    const main = { left: Math.max(offsets.left, 12) + 14, right: Math.max(offsets.right, 12) + 14, top: 58, bottom: low };
    const from = S.view.start, to = S.view.end;
    const xAxis = [{ type: "time", gridIndex: 0, min: t0, max: t0 + R.count * STEP, axisLine: { lineStyle: { color: muted } }, axisLabel: { color: muted, fontSize: 11, hideOverlap: true, show: true }, splitLine: { show: false } }];
    const grid = [main];
    ribbons.forEach((r, i) => {
      grid.push({ left: main.left, right: main.right, bottom: low - 28 - (i + 1) * 24 + 4, height: 18 });
      xAxis.push({ type: "time", gridIndex: i + 1, min: t0, max: t0 + R.count * STEP, show: false });
      yAxis.push({ type: "value", gridIndex: i + 1, min: 0, max: 1, show: false });
    });
    const series = [];

    // Colored background and change markers from the first overlay that asks for them.
    const over = R.overlays.find((o) => o.style.startsWith("background")), back = over && R.states.find((s) => s.key === over.state);
    if (back) {
      const list = spansOf(back), seen = list.filter((i) => i.end > from && i.start < to);
      const moves = over.transitions && seen.length < 30 ? seen.filter((i) => i.start > from && i.start > t0) : [];
      series.push({ id: "background", type: "line", data: [], silent: true, xAxisIndex: 0, yAxisIndex: 0, z: 0,
        markArea: { silent: true, animation: false, data: list.map((i) => [{ xAxis: i.start, itemStyle: { color: i.state === "UNKNOWN" ? hatching() : tint(back.colors[i.state], isDark() ? 0.17 : 0.2) } }, { xAxis: i.end }]) },
        markLine: { silent: true, animation: false, symbol: "none", lineStyle: { color: muted, type: "solid", width: 1, opacity: 0.7 },
          label: { show: true, color: text, fontSize: 10, position: "end", rotate: 0, distance: 2, formatter: (p) => p.name },
          data: moves.map((i) => ({ xAxis: i.start, name: (i.end - i.start) / (to - from) > 0.09 ? i.state : "" })) } });
    }

    const lines = R.overlays.flatMap((o) => o.thresholds.map((t) => ({ ...t, color: (R.states.find((s) => s.key === o.state) || { colors: {} }).colors[t.state] })));
    for (const key of keys) {
      const s = S.series[key], d = dataOf(key), a = axes.findIndex((x) => x.id === s.axis), axis = axes[a], color = colorOf(s), limits = key.startsWith("out:") ? lines.filter((t) => t.output === key.slice(4)) : [];
      const points = pointsOf(key);
      series.push({ id: key, name: labelOf(key), type: "line", data: points, xAxisIndex: 0, yAxisIndex: a, showSymbol: false, connectNulls: false, step: s.step ? "end" : false, animation: false, z: 3,
        color, lineStyle: { color: S.stateLine === key ? undefined : color, width: s.width, type: s.dash, opacity: s.opacity }, emphasis: { disabled: true },
        markLine: limits.length ? { silent: true, animation: false, symbol: "none", data: limits.sort((x, y) => x.value - y.value).map((t, k) => ({ yAxis: t.value, name: `${t.state} ${t.role}`, lineStyle: { color: t.color, type: t.role === "clear" ? "dotted" : "dashed", width: 1.3 },
          label: { color: text, fontSize: 10, position: "insideStartTop", distance: [6 + (k % 4) * 124, 1], formatter: `${t.state} ${t.role} ${+t.value.toFixed(3)}${t.unit ? ` ${t.unit}` : ""}` } })) } : undefined });
      // Readings outside a fixed axis range are marked at the edge instead of silently disappearing.
      if (axis && (axis.min !== null || axis.max !== null) && !axis.log) {
        const marksAt = [[], []]; let count = 0;
        for (let i = first; i < last; i++) {
          const v = d.values[i]; if (v === null) continue;
          const side = axis.max !== null && v > axis.max ? 1 : axis.min !== null && v < axis.min ? 0 : -1;
          if (side < 0) continue; count += 1; marksAt[side].push([t0 + i * STEP, side ? axis.max : axis.min]);
        }
        if (count) clipped.push(`${labelOf(key)}: ${count} reading${count > 1 ? "s" : ""} in view outside its axis range`);
        marksAt.forEach((data, side) => data.length && series.push({ id: `${key}-clip${side}`, type: "scatter", data, xAxisIndex: 0, yAxisIndex: a, symbol: "triangle", symbolRotate: (side === 1) !== Boolean(axis.inverse) ? 0 : 180, symbolSize: 7, itemStyle: { color }, silent: true, large: false, animation: false, z: 4 }));
      }
    }
    ribbons.forEach((r, i) => series.push({ id: `ribbon-${r.key}`, type: "custom", xAxisIndex: i + 1, yAxisIndex: axes.length + i, silent: true, animation: false, clip: true,
      data: spansOf(r.state).map((x) => [x.start, x.end, r.state.names.indexOf(x.state)]), encode: { x: [0, 1] },
      renderItem: (params, p) => {
        const box = params.coordSys, a = Math.max(p.coord([p.value(0), 0])[0], box.x), b = Math.min(p.coord([p.value(1), 0])[0], box.x + box.width), name = r.state.names[p.value(2)];
        if (b < a) return null;
        const rect = { type: "rect", shape: { x: a, y: box.y, width: Math.max(b - a, 1.5), height: box.height }, style: { fill: r.state.colors[name], opacity: name === "UNKNOWN" ? 0.45 : 0.85 } };
        return b - a < name.length * 7 + 10 ? rect : { type: "group", children: [rect, { type: "text", style: { x: (a + b) / 2, y: box.y + box.height / 2, text: name, fill: inkOn(r.state.colors[name]), font: "600 10px system-ui", textAlign: "center", textVerticalAlign: "middle" } }] };
      } }));
    const zoomed = xAxis.map((_, i) => i);
    const lineAt = series.findIndex((s) => s.id === S.stateLine), by = R.states[0];
    chart.setOption({
      animation: false, useUTC: true, backgroundColor: "transparent", textStyle: { color: text }, grid, xAxis, yAxis, series,
      graphic: ribbons.map((r, i) => ({ id: `name-${i}`, type: "text", left: main.left, bottom: low - 28 - (i + 1) * 24 + 7, z: 10, style: { text: ribbons.length > 1 ? ` ${r.title}` : "", fill: text, font: "10px system-ui", backgroundColor: panel, opacity: 0.85 }, silent: true })),
      legend: { type: "scroll", icon: "roundRect", itemWidth: 12, itemHeight: 10, top: 4, left: 10, right: 10, textStyle: { color: text, fontSize: 11 }, pageTextStyle: { color: muted }, inactiveColor: muted, selectedMode: false, data: keys.map((k) => ({ name: labelOf(k), itemStyle: { color: colorOf(S.series[k]) } })) },
      dataZoom: [{ type: "inside", xAxisIndex: zoomed, startValue: from, endValue: to, filterMode: "none", minValueSpan: STEP * 4 },
        { type: "slider", xAxisIndex: zoomed, startValue: from, endValue: to, filterMode: "none", bottom: 12, height: 18, borderColor: line, textStyle: { color: muted, fontSize: 10 }, showDataShadow: false, labelFormatter: (v) => when(v).slice(5) }],
      visualMap: lineAt >= 0 && by ? [{ show: false, type: "piecewise", seriesIndex: lineAt, dimension: 0, outOfRange: { color: "#94A3B8" }, pieces: spansOf(by).map((i) => ({ gte: i.start, lt: i.end, color: by.colors[i.state] })) }] : [],
      tooltip: { trigger: "axis", confine: true, axisPointer: { type: "line", lineStyle: { color: muted } }, backgroundColor: panel, borderColor: line, padding: 10, formatter: tooltip },
    }, { replaceMerge: ["series", "xAxis", "yAxis", "grid", "graphic", "visualMap"] });
    if (clipped.length) $("chart-note").textContent = `▲▼ ${clipped.join(". ")}.`; else if ($("chart-note").textContent.startsWith("▲")) $("chart-note").textContent = "";
    renderBadges(); renderReplay();
  }
  function inkOn(hex) { const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)); return r * 0.299 + g * 0.587 + b * 0.114 > 140 ? "#10181b" : "#ffffff"; }

  function tooltip(params) {
    const list = Array.isArray(params) ? params : [params]; if (!list.length || !S.result) return "";
    const i = Math.round((Number(list[0].axisValue) - S.result.start) / STEP); if (i < 0 || i >= (S.cut ?? S.result.count)) return "";
    const t = S.hover = S.result.start + i * STEP;
    const row = (name, value, color) => h("div", { cls: "row" }, h("span", {}, color ? h("span", { cls: "dot", style: { background: color } }) : "", name), h("b", {}, value));
    return h("div", { cls: "tip" }, h("strong", {}, when(t)),
      Object.keys(S.series).filter((k) => S.series[k].visible && dataOf(k)).map((k) => { const d = dataOf(k); return row(labelOf(k), num(d.values[i], d.unit), colorOf(S.series[k])); }),
      S.result.states.map((s) => {
        const at = spanAt(s, t); if (at < 0) return ""; const x = s.intervals[at], before = s.intervals[at - 1];
        const alarm = S.result.alarms.filter((a) => a.start <= t && (a.end === null || a.end > t)).map((a) => a.name);
        return h("div", { style: { "margin-top": "6px", "border-top": "1px solid var(--line)", "padding-top": "6px" } }, row(s.key, x.state, s.colors[x.state]),
          row("Time in state", hours((t - x.start) / 3600000)), before ? row("Before that", before.state) : "", alarm.length ? row("Open alarm", alarm.join(", ")) : "",
          h("div", { cls: "note", style: { "max-width": "340px" } }, x.why, " Click for the full reasoning."));
      }));
  }

  // ------------------------------------------------------------------ time range and replay

  const RANGES = { "1h": 4, "6h": 24, "24h": 96, "7d": 672, "30d": 2880, "All": Infinity };
  function setRange(name, redraw = true) {
    const end = S.cut === null ? S.result.start + S.result.count * STEP : cutTime();
    S.view = { start: Math.max(S.result.start, end - RANGES[name] * STEP), end, name };
    if (RANGES[name] === Infinity) S.view.start = S.result.start;
    markRange(); if (redraw) draw();
  }
  function markRange() { for (const b of $("ranges").children) b.setAttribute("aria-pressed", String(b.textContent === (S.view && S.view.name))); }
  function zoomTo(start, end) {
    const room = Math.max((end - start) * 0.6, STEP * 16), last = S.result.start + S.result.count * STEP;
    S.view = { start: Math.max(S.result.start, start - room), end: Math.min(last, end + room), name: null }; markRange(); draw();
  }
  function renderReplay() {
    const on = S.cut !== null, slider = $("replay-at"), mode = $("mode");
    slider.max = S.result.count; slider.value = S.cut ?? S.result.count; slider.disabled = !on;
    for (const id of ["btn-back", "btn-next", "btn-stop"]) $(id).disabled = !on;
    mode.textContent = !on ? "HISTORICAL" : S.playing ? "SIMULATED LIVE" : "PAUSED";
    mode.className = `mode${!on ? "" : S.playing ? " live" : " paused"}`;
    $("btn-play").textContent = S.playing ? "Pause" : on ? "Resume" : "Play as live";
    $("replay-time").textContent = on ? when(cutTime() - STEP) : "";
  }
  function moveReplay(to) {
    S.cut = Math.max(1, Math.min(S.result.count, to));
    if ($("chk-follow").checked) { const width = S.view.end - S.view.start; S.view = { start: cutTime() - width, end: cutTime(), name: S.view.name }; if (S.view.start < S.result.start) S.view = { start: S.result.start, end: S.result.start + width, name: null }; }
    if (S.cut >= S.result.count && S.playing) pauseReplay();
    draw(); if (S.leftTab === "alarms") renderLeft();
  }
  function pauseReplay() { clearInterval(S.playing); S.playing = null; }
  function stopReplay() { pauseReplay(); S.cut = null; }
  function playReplay() {
    if (S.playing) { pauseReplay(); renderReplay(); return; }
    if (S.cut === null || S.cut >= S.result.count) S.cut = Math.max(1, Math.round((S.view.start - S.result.start) / STEP) + 1);
    const begin = () => { const speed = Number($("sel-speed").value), slow = speed < 4; S.playing = setInterval(() => moveReplay(S.cut + Math.max(1, Math.round(speed / 4))), slow ? 1000 / speed : 250); };
    begin(); moveReplay(S.cut);
  }

  // ------------------------------------------------------------------ lower tabs

  const LEFT = { why: "Why this state", alarms: "Alarms", fleet: "All wells", compare: "Compare", history: "Revisions" };
  function tabs(host, names, current, pick) {
    fill(host, Object.entries(names).map(([k, v]) => h("button", { type: "button", role: "tab", "aria-selected": String(k === current), onclick: () => pick(k) }, v)));
  }
  function showLeft(k) { S.leftTab = k; renderLeft(); }
  function renderLeft() {
    if (!S.result) return;
    const open = S.result.alarms.filter((a) => a.start < cutTime()).length;
    tabs($("left-tabs"), { ...LEFT, alarms: `Alarms (${open})` }, S.leftTab, showLeft);
    const body = $("left-body");
    ({ why: whyTab, alarms: alarmTab, fleet: fleetTab, compare: compareTab, history: historyTab })[S.leftTab](body);
  }
  const pill = (state, name) => h("span", { cls: "pill", style: { "--c": (state && state.colors[name]) || "#94A3B8" } }, name);

  async function askWhy(state, time) {
    S.leftTab = "why"; S.why = { loading: true }; renderLeft();
    const got = await api("/sandbox/states/explain", { method: "POST", body: { ...S.resultCode, state, time } }); S.why = { ...got, now: got.state, state }; renderLeft();
  }
  function whyTab(body) {
    const W = S.why, states = S.result.states;
    if (!states.length) return fill(body, h("p", {}, "This code has no state yet. Add one with ", h("code", {}, "state(...)"), ", then click the chart to see why it chose each state."));
    if (!W) return fill(body, h("p", {}, "Click any time on the chart to see which rule set the state there, with the values and timers behind it."),
      h("h3", {}, "Recent changes"), changeTable(states[0]));
    if (W.loading) return fill(body, h("p", {}, "Working it out…"));
    const state = states.find((s) => s.key === W.state), at = state ? spanAt(state, W.time) : -1, mark = (r) => (r === true ? h("span", { cls: "yes" }, "true") : r === false ? h("span", { cls: "no" }, "false") : h("span", { cls: "maybe" }, "unknown"));
    return fill(body,
      h("div", { cls: "bar" }, states.length > 1 ? h("select", { "aria-label": "State", onchange: guard((e) => askWhy(e.target.value, W.time)) }, states.map((s) => h("option", { value: s.key, selected: s.key === W.state }, s.key))) : "",
        h("h3", { style: { margin: 0 } }, `${when(W.time)}  `), pill(state, W.now),
        at > 0 ? h("button", { type: "button", cls: "secondary chip", onclick: guard(() => { const x = state.intervals[at - 1]; zoomTo(x.start, x.end); return askWhy(W.state, x.start); }) }, "◀ Earlier state") : "",
        at >= 0 && at < state.intervals.length - 1 ? h("button", { type: "button", cls: "secondary chip", onclick: guard(() => { const x = state.intervals[at + 1]; zoomTo(x.start, x.end); return askWhy(W.state, x.start); }) }, "Later state ▶") : "",
        h("button", { type: "button", cls: "link", onclick: () => { S.why = null; renderLeft(); } }, "Recent changes")),
      h("p", {}, h("strong", {}, "Now: "), W.why), h("p", {}, h("strong", {}, `Since ${when(W.since)} (${hours(W.hours)}): `), W.began, W.previous ? ` It was ${W.previous} before.` : ""),
      h("table", {}, h("thead", {}, h("tr", {}, ["Rule, top wins", "Condition", "Result", "Why", "Turning on", "Turning off"].map((x) => h("th", {}, x)))),
        h("tbody", {}, W.rules.map((r) => h("tr", {}, h("td", {}, pill(state, r.state)), h("td", {}, h("code", {}, r.condition)), h("td", {}, mark(r.result)), h("td", {}, r.why),
          h("td", { cls: "num" }, r.timer ? `${r.timer.above} of ${r.timer.above_needed}` : ""), h("td", { cls: "num" }, r.timer ? `${r.timer.below} of ${r.timer.below_needed}` : ""))))),
      h("p", { cls: "note" }, "Turning on and off count readings in a row past each limit."),
      h("h3", { style: { "margin-top": "10px" } }, "Values at this time"), h("p", {}, Object.entries(W.inputs).map(([k, v]) => h("span", { style: { "margin-right": "16px", display: "inline-block" } }, h("code", {}, k), " ", num(v.value, v.unit)))));
  }
  function changeTable(state) {
    const list = spansOf(state).slice(-40).reverse();
    return h("table", {}, h("thead", {}, h("tr", {}, ["State", "Began", "Lasted", "Why"].map((x) => h("th", {}, x)))),
      h("tbody", {}, list.map((i) => { const go = guard(() => { zoomTo(i.start, i.end); return askWhy(state.key, i.start); });
        return h("tr", { cls: "go", tabindex: 0, onclick: go, onkeydown: (e) => { if (e.key === "Enter") go(); } }, h("td", {}, pill(state, i.state)), h("td", { cls: "mono" }, when(i.start)), h("td", {}, hours((i.end - i.start) / 3600000)), h("td", {}, i.why)); })));
  }

  function alarmTab(body) {
    const list = S.result.alarms.filter((a) => a.start < cutTime()).reverse();
    if (!list.length) return fill(body, h("p", {}, "No alarms in this data. Add one with ", h("code", {}, "alarm(name=..., when=...)"), ". Alarms only inform; nothing here can control equipment."));
    return fill(body, h("table", {}, h("thead", {}, h("tr", {}, ["Alarm", "Status", "Began", "Ended", "Lasted", "Why", ""].map((x) => h("th", {}, x)))),
      h("tbody", {}, list.slice(0, 300).map((a) => {
        const open = a.end === null || a.end > cutTime(), end = open ? cutTime() : a.end;
        const status = `${open ? "Active" : "Returned to normal"}${a.acknowledged ? ", acknowledged" : a.needsAck ? ", not acknowledged" : ""}`;
        return h("tr", { cls: "go", tabindex: 0, onclick: guard(() => { zoomTo(a.start, end); return S.result.states.length ? askWhy(S.result.states[0].key, a.start) : null; }) },
          h("td", {}, h("strong", {}, a.name), h("div", { cls: "note" }, a.message)), h("td", {}, status, a.missing ? h("div", { cls: "note" }, `${a.missing} readings missing while open`) : ""),
          h("td", { cls: "mono" }, when(a.start)), h("td", { cls: "mono" }, open ? "still open" : when(a.end)), h("td", {}, hours((end - a.start) / 3600000)), h("td", {}, a.why),
          h("td", {}, a.needsAck && !a.acknowledged ? h("button", { type: "button", cls: "secondary chip", onclick: guard(async (e) => {
            e.stopPropagation();
            if (!S.calc) throw new Error("Save the calculation before acknowledging its alarms.");
            a.acknowledged = (await api(`/sandbox/alarms/${a.id}/acknowledge`, { method: "POST", body: { calculation: S.calc.name } })).acknowledged; renderLeft();
          }) }, "Acknowledge") : a.acknowledged ? h("span", { cls: "note" }, a.acknowledged) : ""));
      }))));
  }

  function stripSvg(spans) {
    const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg"), t0 = S.result.start, total = S.result.count * STEP;
    svg.setAttribute("viewBox", "0 0 1000 16"); svg.setAttribute("preserveAspectRatio", "none"); svg.setAttribute("class", "strip"); svg.setAttribute("aria-hidden", "true");
    for (const [a, b, color] of spans) {
      const r = document.createElementNS(ns, "rect"); r.setAttribute("x", (1000 * (a - t0)) / total); r.setAttribute("width", Math.max(1, (1000 * (b - a)) / total)); r.setAttribute("height", 16); r.setAttribute("fill", color); svg.append(r);
    }
    return svg;
  }

  function fleetTab(body) {
    const go = guard(async () => { S.fleet = { loading: true }; renderLeft(); const code = codeBody(); S.fleet = { ...(await api("/sandbox/calculations/fleet", { method: "POST", body: code })), source: code.source, params: JSON.stringify(code.params) }; renderLeft(); });
    const F = S.fleet, button = h("button", { type: "button", onclick: go, disabled: F && F.loading }, F && F.loading ? "Running on every well…" : "Run on all wells");
    if (!F || F.loading) return fill(body, h("p", {}, "Runs this code on every well. Names such as TP and CP switch to each well's own equipment."), button);
    const stale = F.source !== editor.getValue() || F.params !== JSON.stringify(S.params), withState = F.wells.some((w) => w.latest), names = (F.wells.find((w) => w.values) || { values: [] }).values.slice(0, 3);
    return fill(body, h("div", { cls: "bar" }, button, stale ? h("span", { cls: "maybe" }, "The code has changed since this ran.") : "", F.fixedDevices.length ? h("span", { cls: "maybe" }, `Devices ${F.fixedDevices.join(", ")} are fixed with tag(...), so they are the same on every row.`) : ""),
      h("table", {}, h("thead", {}, h("tr", {}, ["Well", ...(withState ? ["Now", "Whole period", "Changes"] : []), "Alarms", "Open", ...names.map((v) => v.name)].map((x) => h("th", {}, x)))),
        h("tbody", {}, F.wells.map((w) => { const pick = guard(() => setWell(w.well));
          return h("tr", { cls: "go", tabindex: 0, onclick: pick, onkeydown: (e) => { if (e.key === "Enter") pick(); } }, h("td", {}, w.name.replace("Synthetic ", ""), w.well === S.well ? " ●" : ""),
            !w.ok ? h("td", { colspan: 8, cls: "maybe" }, w.error) : [withState ? [h("td", {}, w.latest ? h("span", { cls: "pill", style: { "--c": w.latest.color } }, w.latest.state) : ""), h("td", { style: { width: "34%" } }, stripSvg(w.strip)), h("td", { cls: "num" }, w.transitions)] : "",
              h("td", { cls: "num" }, w.alarms), h("td", { cls: "num" }, w.openAlarms), names.map((v) => { const x = w.values.find((y) => y.name === v.name); return h("td", { cls: "num" }, x ? num(x.value, x.unit) : ""); })]); }))));
  }

  function compareTab(body) {
    const C = S.compare || (S.compare = { pick: "" });
    const load = guard(async () => {
      const choices = [["defaults", "This code with its default limits"]];
      if (S.calc) for (const r of (await api(`/sandbox/calculations/${S.calc.id}/revisions`)).revisions) choices.push([`${S.calc.id}:${r.revision}`, `${S.calc.name}, revision ${r.revision}${r.note ? ` (${r.note})` : ""}`]);
      for (const c of (await api("/sandbox/calculations")).calculations) if (!S.calc || c.id !== S.calc.id) choices.push([`${c.id}:${c.revision}`, c.name]);
      C.choices = choices; C.pick = C.pick && choices.some((x) => x[0] === C.pick) ? C.pick : choices[choices.length > 1 && S.calc ? 1 : 0][0]; renderLeft();
    });
    if (!C.choices) { fill(body, h("p", {}, "Loading saved versions…")); load(); return; }
    const go = guard(async () => {
      let b;
      if (C.pick === "defaults") b = codeBody({ params: {} }); else { const [id, rev] = C.pick.split(":"); const r = await api(`/sandbox/calculations/${id}?revision=${rev}`); b = { source: r.source, params: r.params, name: r.name, well: S.well }; }
      C.result = await api("/sandbox/calculations/compare", { method: "POST", body: { a: codeBody(), b, well: S.well } }); C.well = S.well; renderLeft();
    });
    const R = C.result, rows = R && [["State changes", (x) => x.transitions], ["Alarms", (x) => x.alarms], ["Average alarm", (x) => (x.alarms ? hours(x.meanAlarmHours) : "–")], ["Longest alarm", (x) => (x.alarms ? hours(x.longestAlarmHours) : "–")],
      ...[...new Set([...Object.keys(R.a.share), ...Object.keys(R.b.share)])].map((n) => [`Time in ${n}`, (x) => pct(x.share[n] || 0)]), ["Run time", (x) => `${x.milliseconds} ms`]];
    const strip = (x) => (x.state ? stripSvg(x.state.intervals.map((i) => [i.start, i.end, x.state.colors[i.state]])) : "");
    return fill(body, h("div", { cls: "bar" }, "A is the code in the editor. B is", h("select", { "aria-label": "Version B", onchange: (e) => { C.pick = e.target.value; } }, C.choices.map(([v, t]) => h("option", { value: v, selected: v === C.pick }, t))),
      h("button", { type: "button", onclick: go }, "Compare"), h("button", { type: "button", cls: "link", onclick: () => { C.choices = null; renderLeft(); } }, "Refresh list")),
      !R ? h("p", { cls: "note" }, "Shows where two versions disagree over all of the data. It does not say which one is right.") : [
        C.well !== S.well ? h("p", { cls: "maybe" }, `These results are for well ${C.well}.`) : "",
        h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, ""), h("th", {}, "A"), h("th", {}, "B"))), h("tbody", {}, h("tr", {}, h("td", {}, R.state || "State"), h("td", { style: { width: "38%" } }, strip(R.a)), h("td", { style: { width: "38%" } }, strip(R.b))),
          rows.map(([n, f]) => h("tr", {}, h("td", {}, n), h("td", {}, f(R.a)), h("td", {}, f(R.b)))))),
        R.disagreeShare === null ? h("p", {}, "The two versions do not both have a state to compare.") : h("p", {}, h("strong", {}, `They disagree ${pct(R.disagreeShare)} of the time`), `, in ${R.disagreements.length} stretches.${R.disagreements.length ? " Click one to see it." : ""}`),
        R.disagreements.length ? h("table", {}, h("tbody", {}, R.disagreements.slice(0, 100).map((d) => h("tr", { cls: "go", tabindex: 0, onclick: guard(() => { zoomTo(d.start, d.end); return askWhy(R.state, d.start); }) }, h("td", { cls: "mono" }, when(d.start)), h("td", {}, hours((d.end - d.start) / 3600000)), h("td", {}, "A: ", pill(R.a.state, d.a)), h("td", {}, "B: ", pill(R.b.state, d.b)))))) : "",
        R.numbers.length ? h("p", { cls: "note" }, "Difference between outputs: ", R.numbers.map((x) => `${x.name} averages ${num(x.mean, x.unit)}, at most ${num(x.largest, x.unit)}`).join("; ")) : ""]);
  }

  function historyTab(body) {
    if (!S.calc) return fill(body, h("p", {}, "Save this calculation and every later save will be listed here."));
    fill(body, h("p", {}, "Loading…"));
    guard(async () => {
      const [{ revisions }, all] = await Promise.all([api(`/sandbox/calculations/${S.calc.id}/revisions`), api("/sandbox/calculations")]);
      if (S.leftTab !== "history") return;
      const me = all.calculations.find((c) => c.id === S.calc.id) || { uses: [], usedBy: [] };
      fill(body, h("p", {}, "Measurements → ", h("strong", {}, S.calc.name), me.uses.length ? ` · uses ${me.uses.join(", ")}` : "", me.usedBy.length ? ` · used by ${me.usedBy.join(", ")}` : " · not used by other calculations"),
        h("table", {}, h("thead", {}, h("tr", {}, ["Revision", "Saved", "Note", "Works", "Fingerprint", ""].map((x) => h("th", {}, x)))), h("tbody", {}, revisions.map((r) => h("tr", {}, h("td", {}, r.revision, r.revision === S.calc.revision ? " ●" : ""), h("td", { cls: "mono" }, r.created), h("td", {}, r.note), h("td", {}, r.valid ? "yes" : h("span", { cls: "maybe" }, "had errors")),
          h("td", { cls: "mono" }, r.sha256.slice(0, 10)), h("td", {}, h("button", { type: "button", cls: "secondary chip", onclick: guard(async () => {
            if (changed() && !(await confirmBox("Replace the code in the editor?", "Your unsaved changes will be lost."))) return;
            const old = await api(`/sandbox/calculations/${S.calc.id}?revision=${r.revision}`); S.params = { ...old.params }; editor.setValue(old.source); saveNote(); guard(run)();
          }) }, "Load into editor")))))), h("p", { cls: "note" }, "Loading an old revision only fills the editor. Press Save to make it the current one; nothing is ever erased."));
    })();
  }

  // ------------------------------------------------------------------ right side: library, functions, saved

  const RIGHT = { code: "Code", library: "Formula library", functions: "Functions", saved: "Saved" };
  function showRight(k) {
    S.rightTab = k; tabs($("right-tabs"), RIGHT, k, showRight);
    for (const id of Object.keys(RIGHT)) $(`tab-${id}`).hidden = id !== k;
    if (k === "code") editor.refresh(); if (k === "library") renderLibrary(); if (k === "functions") renderFunctions(); if (k === "saved") guard(renderSaved)();
  }
  const matches = (words, text) => words.toLowerCase().split(/\s+/).filter(Boolean).every((w) => text.toLowerCase().includes(w));

  function insertCode(code) {
    const text = editor.getValue().replace(/\s+$/, "");
    const at = text.split("\n").length + 1;
    editor.replaceRange(`${text ? "\n\n" : ""}${code}`, { line: editor.lineCount(), ch: 0 });
    editor.setValue(editor.getValue().replace(/\n{4,}/g, "\n\n")); showRight("code"); editor.focus(); editor.setCursor(Math.min(at + 1, editor.lineCount() - 1), 0); editor.scrollIntoView({ line: editor.lineCount() - 1, ch: 0 });
  }

  let libraryBuilt = false;
  function renderLibrary() {
    const host = $("tab-library");
    if (!libraryBuilt) {
      libraryBuilt = true;
      const cats = [...new Set(S.formulas.map((f) => f.category))], list = h("div", {}), count = h("span", { cls: "note" });
      const q = h("input", { type: "search", placeholder: "Search 200 formulas, e.g. pump fillage", "aria-label": "Search formulas" }), cat = h("select", { "aria-label": "Category" }, h("option", { value: "" }, "All categories"), h("option", { value: "*" }, "Favorites"), h("option", { value: "~" }, "Recently used"), cats.map((c) => h("option", { value: c }, c)));
      const update = () => {
        const pool = S.formulas.filter((f) => (cat.value === "*" ? S.fav.includes(f.id) : cat.value === "~" ? S.recent.includes(f.id) : !cat.value || f.category === cat.value) && matches(q.value, [f.id, f.name, f.description, f.formula, f.category, ...f.equipment, ...f.inputs.map((n) => (S.tagByName[n] || {}).title || "")].join(" ")));
        count.textContent = `${pool.length} formula${pool.length === 1 ? "" : "s"}`;
        fill(list, pool.map((f) => h("div", { cls: "item" }, h("div", { cls: "top" },
          h("button", { type: "button", cls: "star", "aria-label": `Favorite ${f.name}`, "aria-pressed": String(S.fav.includes(f.id)), onclick: (e) => { S.fav = S.fav.includes(f.id) ? S.fav.filter((x) => x !== f.id) : [...S.fav, f.id]; e.target.setAttribute("aria-pressed", String(S.fav.includes(f.id))); remember(); } }, "★"),
          h("strong", {}, `${f.id} ${f.name}`), h("button", { type: "button", cls: "secondary chip", onclick: () => { S.recent = [f.id, ...S.recent.filter((x) => x !== f.id)].slice(0, 20); insertCode(f.code); remember(); } }, "Add to code")),
          h("p", {}, h("code", {}, f.formula), f.unit ? ` ${f.unit}` : ""), h("p", {}, f.description),
          h("details", {}, h("summary", {}, "Details"), h("p", {}, `Equipment: ${f.equipment.join(", ")}. `, f.windows.length ? `Looks back ${f.windows.join(", ")}. ` : "No history needed. ", f.choices.length ? `You choose: ${f.choices.join(", ")}.` : ""), f.limitations.map((x) => h("p", {}, x)), h("p", {}, "Any limit in this formula is an editable demonstration value, not an operating limit.")))));
      };
      q.addEventListener("input", update); cat.addEventListener("change", update);
      fill(host, h("div", { cls: "bar filters" }, q, cat, count), list); update();
    }
  }

  function functionDoc(f) {
    return [h("p", {}, h("code", {}, f.syntax)), h("p", {}, f.description), h("p", {}, "Example: ", h("code", {}, f.example)), h("p", { cls: "note" }, `${f.behavior}${f.returns ? ` · gives ${f.returns}` : ""}${f.aliases.length ? ` · also ${f.aliases.join(", ")}` : ""}`), f.caution ? h("p", { cls: "note" }, f.caution) : ""];
  }
  let functionsBuilt = false;
  function renderFunctions() {
    if (functionsBuilt) return; functionsBuilt = true;
    const list = h("div", {}), q = h("input", { type: "search", placeholder: "Search functions, e.g. smooth, deadband, gap", "aria-label": "Search functions" });
    const update = () => fill(list, S.functions.filter((f) => matches(q.value, [f.name, f.description, f.behavior, ...f.aliases].join(" "))).map((f) => h("div", { cls: "item" }, h("strong", {}, f.name), functionDoc(f))));
    q.addEventListener("input", update); fill($("tab-functions"), h("div", { cls: "bar filters" }, q), list); update();
  }

  async function renderSaved() {
    const { calculations } = await api("/sandbox/calculations");
    fill($("tab-saved"), h("div", { cls: "bar filters" }, h("button", { type: "button", cls: "secondary", onclick: guard(async () => download("calculations.json", JSON.stringify(await api("/sandbox/calculations/export"), null, 2), "application/json")) }, "Back up all"),
      h("label", { cls: "inline" }, "Restore from backup ", h("input", { type: "file", accept: ".json,application/json", onchange: guard(async (e) => {
        const file = e.target.files[0]; if (!file) return; let bundle; try { bundle = JSON.parse(await file.text()); } catch { throw new Error("That file is not a calculations backup."); }
        const got = await api("/sandbox/calculations/import", { method: "POST", body: bundle }); banner(`Added ${got.added.length}. Left alone ${got.skipped.length} that already exist.`); await renderSaved();
      }) }))),
      calculations.length ? calculations.map((c) => h("div", { cls: "item" }, h("div", { cls: "top" }, h("strong", {}, c.name), h("button", { type: "button", cls: "secondary chip", onclick: guard(() => openCalc(c.id)) }, "Open"),
        h("button", { type: "button", cls: "secondary chip", onclick: guard(async () => { if (!(await confirmBox(`Delete ${c.name}?`, "It disappears from this list. Its history stays in the database file."))) return; await api(`/sandbox/calculations/${c.id}`, { method: "DELETE" }); if (S.calc && S.calc.id === c.id) { S.calc = null; saveNote(); } await renderSaved(); }) }, "Delete")),
        h("p", { cls: "note" }, `Revision ${c.revision}, saved ${c.updated}${c.valid ? "" : ", has errors"}${c.uses.length ? `. Uses ${c.uses.join(", ")}` : ""}${c.usedBy.length ? `. Used by ${c.usedBy.join(", ")}` : ""}`), h("p", { cls: "note" }, "Reuse a result with ", h("code", {}, `calc("${c.name}", "output name")`)))) : h("p", {}, "Nothing saved yet. Name your calculation at the top and press Save."));
  }
  async function openCalc(id) {
    if (changed() && !(await confirmBox("Open another calculation?", "Your unsaved changes will be lost."))) return;
    const c = await api(`/sandbox/calculations/${id}`);
    S.calc = { id: c.id, name: c.name, revision: c.revision, params: JSON.stringify(c.params) }; S.savedSource = c.source; S.params = { ...c.params }; S.why = S.compare = S.fleet = null; useLayout({});
    $("calc-name").value = c.name; editor.setValue(c.source); editor.clearHistory(); showRight("code"); saveNote(); await run();
  }
  const changed = () => editor.getValue() !== S.savedSource || (S.calc ? JSON.stringify(S.params) !== (S.calc.params || "{}") : Object.keys(S.params).length > 0);
  function saveNote() { $("save-state").textContent = S.calc ? (changed() ? `Revision ${S.calc.revision}, unsaved changes` : `Revision ${S.calc.revision}`) : "Not saved"; remember(); }
  async function save() {
    const name = $("calc-name").value.trim();
    if (!name) { $("calc-name").focus(); throw new Error("Give the calculation a name first."); }
    const body = { name, source: editor.getValue(), params: S.params, description: "", note: "" };
    if (S.calc && S.calc.name !== name) {
      const pick = await choiceBox("The name changed", "Rename this calculation, or save a separate copy?", ["Rename", "Save a copy"]);
      if (!pick) return; if (pick === "Save a copy") S.calc = null;
    } else if (S.calc) { const note = await askBox("Save a new revision", "What changed? (optional)"); if (note === null) return; body.note = note; }
    const c = S.calc ? await api(`/sandbox/calculations/${S.calc.id}`, { method: "PUT", body }) : await api("/sandbox/calculations", { method: "POST", body });
    S.calc = { id: c.id, name: c.name, revision: c.revision, params: JSON.stringify(c.params) }; S.savedSource = c.source; if (S.compare) S.compare.choices = null;
    saveNote(); banner(c.valid ? "" : "Saved, but the code has an error, so other calculations cannot use it yet."); await run(); if (S.rightTab === "saved") await renderSaved();
  }

  // ------------------------------------------------------------------ dialogs

  function box(build) {
    return new Promise((done) => {
      const d = $("dialog"); let answer = null; const close = (v) => { answer = v; d.close(); };
      fill(d, build(close)); d.onclose = () => done(answer); d.showModal();
    });
  }
  const confirmBox = (title, text) => box((close) => [h("h2", {}, title), h("p", {}, text), h("div", { cls: "bar" }, h("button", { type: "button", onclick: () => close(true) }, "Continue"), h("button", { type: "button", cls: "secondary", onclick: () => close(false) }, "Cancel"))]);
  const choiceBox = (title, text, names) => box((close) => [h("h2", {}, title), h("p", {}, text), h("div", { cls: "bar" }, names.map((n) => h("button", { type: "button", onclick: () => close(n) }, n)), h("button", { type: "button", cls: "secondary", onclick: () => close(null) }, "Cancel"))]);
  const askBox = (title, label, value = "") => box((close) => { const i = h("input", { value, maxlength: 80, style: { width: "100%" } }); return h("form", { onsubmit: (e) => { e.preventDefault(); close(i.value.trim()); } }, h("h2", {}, title), h("label", { cls: "field" }, label, i), h("div", { cls: "bar", style: { "margin-top": "12px" } }, h("button", { type: "submit" }, "Save"), h("button", { type: "button", cls: "secondary", onclick: () => close(null) }, "Cancel"))); });
  function pickMeasurement() {
    const TYPE = { MTR: "Sales meter", POC: "Rodlift controller", CMP: "Compressor" };
    return box((close) => {
      const list = h("div", { cls: "pick" }), q = h("input", { type: "search", placeholder: "Search", "aria-label": "Search measurements", style: { width: "100%" } });
      const update = () => fill(list, S.ref.tags.filter((t) => t.kind === "num" && matches(q.value, [t.title, TYPE[t.type], t.unit, ...t.names].join(" "))).map((t) => h("button", { type: "button", onclick: () => close(t.names[0]) }, `${t.title} (${t.unit})  `, h("span", { cls: "note" }, `${TYPE[t.type]}, ${t.names[0]} in code`))));
      q.addEventListener("input", update); update();
      return [h("h2", {}, "Add a measurement to the chart"), q, list, h("button", { type: "button", cls: "secondary", onclick: () => close(null) }, "Cancel")];
    });
  }

  function download(name, text, type) { const a = h("a", { href: URL.createObjectURL(new Blob([text], { type })), download: name }); a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); }
  function csv(which) {
    const R = S.result, n = S.cut ?? R.count, a = which === "view" ? Math.max(0, Math.ceil((S.view.start - R.start) / STEP)) : 0, b = which === "view" ? Math.min(n, Math.floor((S.view.end - R.start) / STEP) + 1) : n;
    const columns = [...Object.keys(S.series).filter((k) => k.startsWith("tag:") && dataOf(k)).map((k) => [labelOf(k), dataOf(k).unit, dataOf(k).values]), ...R.outputs.map((o) => [o.name, o.unit, o.values])];
    const cell = (v) => { let s = v === null || v === undefined ? "" : String(v); if (typeof v === "string" && /^[=+\-@\t]/.test(s)) s = `'${s}`; return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
    const rows = [["dateTime", ...columns.map(([x, u]) => (u ? `${x} (${u})` : x))].map(cell).join(",")];
    for (let i = a; i < b; i++) rows.push([`${when(R.start + i * STEP)}:00`, ...columns.map((c) => c[2][i])].map(cell).join(","));
    download(`well-${S.well}-${which === "view" ? "visible" : "all"}.csv`, `${rows.join("\n")}\n`, "text/csv");
  }

  // ------------------------------------------------------------------ editor

  function words() {
    const made = [...editor.getValue().matchAll(/^[ \t]*([A-Za-z_]\w*)[ \t]*=(?!=)/gm)].map((m) => [m[1], "your variable"]), own = [...editor.getValue().matchAll(/^def\s+([A-Za-z_]\w*)/gm)].map((m) => [`${m[1]}`, "your function"]);
    return [...new Map([...S.functions.map((f) => [f.name, f.description]), ...S.ref.tags.flatMap((t) => t.names.map((n) => [n, `${t.title}${t.unit ? `, ${t.unit}` : ""}`])), ...Object.entries(S.ref.derived), ["AND", ""], ["OR", ""], ["NOT", ""], ["True", ""], ["False", ""], ...made, ...own]).entries()];
  }
  function hint(cm) {
    const cur = cm.getCursor(), line = cm.getLine(cur.line).slice(0, cur.ch), start = line.match(/[A-Za-z_]\w*$/);
    if (!start) return null; const typed = start[0].toLowerCase();
    const list = words().filter(([w]) => w.toLowerCase().includes(typed) && w !== start[0]).sort((a, b) => (b[0].toLowerCase().startsWith(typed) - a[0].toLowerCase().startsWith(typed)) || a[0].length - b[0].length).slice(0, 14);
    return { from: CodeMirror.Pos(cur.line, cur.ch - start[0].length), to: cur, list: list.map(([w, d]) => ({ text: S.fnByName[w] ? `${w}(` : w, render: (el) => el.append(w, h("small", {}, d.length > 64 ? `${d.slice(0, 62)}…` : d)) })) };
  }
  function callAt(pos) {
    const text = editor.getRange({ line: Math.max(0, pos.line - 12), ch: 0 }, pos); let depth = 0;
    for (let i = text.length - 1; i >= 0; i--) { if (text[i] === ")") depth++; else if (text[i] === "(") { if (!depth) { const m = text.slice(0, i).match(/([A-Za-z_]\w*)\s*$/); if (m && S.fnByName[m[1]]) return S.fnByName[m[1]]; } else depth--; } }
    return null;
  }
  function describe(word) {
    if (S.fnByName[word]) return [h("strong", {}, word), functionDoc(S.fnByName[word])];
    const t = S.tagByName[word];
    if (t) { const dev = S.ref.wells[S.well - 1].devices[t.type], raw = S.raw[t.names[0]]; return [h("strong", {}, t.title), h("p", {}, `${t.unit || (t.kind === "bool" ? "true/false" : "text")} · device ${dev}, tag ${t.field} · also ${t.names.filter((n) => n !== word).join(", ")}`), raw ? h("p", {}, "Latest: ", num(raw.values[raw.values.length - 1], raw.unit)) : ""]; }
    if (S.ref.derived[word]) return [h("strong", {}, word), h("p", {}, h("code", {}, S.ref.derived[word]))];
    const o = S.result && S.result.outputs.find((x) => x.variable === word);
    if (o) return [h("strong", {}, word), h("p", {}, `Published as ${o.name}. Latest: ${num(o.values[o.values.length - 1], o.unit)}`), h("p", { cls: "note" }, `${pct(o.valid)} of readings valid · needs ${hours(o.lookbackHours)} of history`)];
    return null;
  }
  function showHelp() {
    const pos = editor.getCursor(), token = editor.getTokenAt(pos), next = editor.getTokenAt({ line: pos.line, ch: pos.ch + 1 }), about = describe(token.string) || describe(next.string);
    const call = callAt(pos);
    fill($("help"), about || (call ? [h("strong", {}, call.name), functionDoc(call)] : h("p", { cls: "note" }, "Put the cursor on any name or inside a function to see what it does. Ctrl+Space completes, Ctrl+F finds, Ctrl+/ comments, Ctrl+Enter runs, Ctrl+S saves.")));
  }

  function makeEditor(text) {
    CodeMirror.defineMode("workbench", (config) => {
      const base = CodeMirror.getMode(config, { name: "python", extra_keywords: ["AND", "OR", "NOT"] });
      return { ...base, token: (stream, state) => { const style = base.token(stream, state), w = stream.current(); return style === "variable" || style === "builtin" ? (S.fnByName[w] ? "wbfn" : S.tagByName[w] || S.ref.derived[w] ? "wbtag" : "variable") : style; } };
    });
    editor = CodeMirror($("editor"), { value: text, mode: "workbench", lineNumbers: true, lineWrapping: false, matchBrackets: true, indentUnit: 4, tabSize: 4, extraKeys: {
      "Ctrl-Space": (cm) => cm.showHint({ hint, completeSingle: false }), "Ctrl-/": "toggleComment", "Cmd-/": "toggleComment", "Ctrl-Enter": guard(run), "Cmd-Enter": guard(run), "Ctrl-S": guard(save), "Cmd-S": guard(save), Tab: (cm) => (cm.somethingSelected() ? cm.indentSelection("add") : cm.replaceSelection("    ")), Esc: (cm) => cm.display.input.blur() } });
    editor.getInputField().setAttribute("aria-label", "Calculation code. Press Escape to leave.");
    editor.on("change", () => { runSoon(); saveNote(); });
    editor.on("cursorActivity", showHelp);
    editor.on("inputRead", (cm, c) => { if (!cm.state.completionActive && /^[A-Za-z_]$/.test(c.text[0]) && !/string|comment/.test(cm.getTokenTypeAt(cm.getCursor()) || "")) cm.showHint({ hint, completeSingle: false }); });
    let over = null;
    editor.getWrapperElement().addEventListener("mousemove", (e) => {
      const pos = editor.coordsChar({ left: e.clientX, top: e.clientY }, "window"), token = pos.outside ? { string: "" } : editor.getTokenAt({ line: pos.line, ch: pos.ch + 1 }), word = /\w/.test(token.string) ? token.string : "";
      if (word === over) return; over = word; const about = word && !/string|comment/.test(token.type || "") && describe(word); hover(about, e);
    });
    editor.getWrapperElement().addEventListener("mouseleave", () => { over = null; hover(null); });
  }
  function hover(content, e) {
    const el = $("hover"); el.hidden = !content; if (!content) return; fill(el, content);
    const box = el.getBoundingClientRect(); el.style.left = `${Math.max(8, Math.min(e.clientX + 14, innerWidth - box.width - 8))}px`; el.style.top = `${e.clientY + 22 + box.height > innerHeight ? Math.max(8, e.clientY - box.height - 14) : e.clientY + 22}px`;
  }

  // ------------------------------------------------------------------ quick formula builder

  const OPS = [["-", "minus"], ["+", "plus"], ["*", "times"], ["/", "divided by"], ["rolling_avg", "averaged over"], ["abs_delta", "size of change over"], ["delta", "change over"], ["rolling_std", "scatter over"], ["rolling_max", "highest over"], ["rolling_min", "lowest over"], ["absdiff", "distance from"]];
  function fillBuilder() {
    const vars = [...editor.getValue().matchAll(/^([A-Za-z_]\w*)[ \t]*=(?!=)/gm)].map((m) => m[1]);
    const inputs = () => [vars.length ? h("optgroup", { label: "Your results" }, [...new Set(vars)].map((v) => h("option", { value: v }, v))) : "", h("optgroup", { label: "Measurements" }, S.ref.tags.filter((t) => t.kind === "num").map((t) => h("option", { value: t.names[0] }, `${t.title} (${t.names[0]})`)))];
    const left = $("b-left").value, right = $("b-right").value, timed = !["-", "+", "*", "/", "absdiff"].includes($("b-op").value);
    fill($("b-left"), inputs()); fill($("b-right"), timed ? ["30m", "1h", "2h", "6h", "12h", "24h", "72h", "7d", "30d"].map((w) => h("option", { value: w }, w)) : inputs());
    $("b-left").value = left || "TP"; if (!$("b-left").value) $("b-left").value = "TP"; $("b-right").value = right || (timed ? "6h" : "CP"); if (!$("b-right").value) $("b-right").value = timed ? "6h" : "CP";
  }

  // ------------------------------------------------------------------ start

  async function setWell(w) {
    S.well = w; $("sel-well").value = w; S.why = null; stopReplay();
    await run();
  }
  function applyTheme() {
    document.documentElement.style.colorScheme = S.theme === "auto" ? "light dark" : S.theme; $("btn-theme").textContent = `Theme: ${S.theme[0].toUpperCase()}${S.theme.slice(1)}`; hatch = null; if (S.result) { draw(); renderAxes(); }
  }
  async function refreshLayouts() {
    const { layouts } = await api("/sandbox/layouts"); S.layouts = layouts;
    fill($("sel-layout"), h("option", { value: "" }, "Layouts"), h("option", { value: "\u0000save" }, "Save this layout…"), layouts.map((l) => h("option", { value: l.name }, l.name)), layouts.length ? h("option", { value: "\u0000delete" }, "Delete a layout…") : "");
  }

  async function enter() {
    const [ref, fns, forms] = await Promise.all([api("/sandbox/workbench"), api("/sandbox/functions"), api("/sandbox/formulas")]);
    S.ref = ref; S.functions = fns.functions; S.formulas = forms.formulas;
    for (const f of S.functions) for (const n of [f.name, ...f.aliases]) S.fnByName[n] = f;
    for (const t of ref.tags) for (const n of t.names) S.tagByName[n] = t;
    $("auth").hidden = true; $("app").hidden = false; $("btn-signout").hidden = false; $("well-label").hidden = false; banner("");
    if (!editor) {
      const old = recall();
      S.params = old.params || {}; S.calc = old.calc || null; S.savedSource = old.savedSource ?? ""; S.fav = old.fav || []; S.recent = old.recent || []; useLayout(old.layout || {});
      if (S.calc) { const live = await api(`/sandbox/calculations/${S.calc.id}`).catch((e) => { if (e.name === "AbortError") throw e; return null; }); if (live) { S.calc = { id: live.id, name: live.name, revision: live.revision, params: JSON.stringify(live.params) }; S.savedSource = live.source; } else S.calc = null; }
      S.well = ref.wells.some((w) => w.well === old.well) ? old.well : ref.wells[0].well; $("calc-name").value = old.name || "Pressure watch"; if (old.right) $("app").style.setProperty("--right", old.right);
      fill($("sel-well"), ref.wells.map((w) => h("option", { value: w.well, selected: w.well === S.well }, w.name)));
      makeEditor(old.source || STARTER); fill($("b-op"), OPS.map(([v, t]) => h("option", { value: v }, t))); fillBuilder(); showRight("code"); showHelp();
      fill($("ranges"), Object.keys(RANGES).map((n) => h("button", { type: "button", onclick: () => setRange(n) }, n)));
      chart = echarts.init($("chart"), null, { renderer: "canvas" }); new ResizeObserver(() => chart.resize()).observe($("chart"));
      chart.on("datazoom", () => { const z = chart.getOption().dataZoom[0]; S.view = { start: z.startValue, end: z.endValue, name: null }; markRange(); clearTimeout(chart.redraw); chart.redraw = setTimeout(() => (chart.held ? chart.setOption({ series: drawn().map((id) => ({ id, data: pointsOf(id) })) }) : draw()), chart.held ? 25 : 90); });
      $("chart").addEventListener("pointerdown", () => { chart.held = true; });
      addEventListener("pointerup", () => { if (!chart.held) return; chart.held = false; if (S.result && S.view.name === null) setTimeout(draw, 30); });
      chart.getZr().on("click", guard(async (e) => { if (!S.result.states.length || !chart.containPixel({ gridIndex: 0 }, [e.offsetX, e.offsetY])) return; const exact = chart.convertFromPixel({ xAxisIndex: 0 }, e.offsetX), slack = Math.max(STEP, (S.view.end - S.view.start) / 100), t = S.hover && Math.abs(S.hover - exact) <= slack ? S.hover : S.result.start + Math.round((exact - S.result.start) / STEP) * STEP; if (t >= S.result.start && t < cutTime()) await askWhy(S.why && S.result.states.some((s) => s.key === S.why.state) ? S.why.state : S.result.states[0].key, t); }));
    }
    saveNote(); await refreshLayouts(); await run();
  }

  $("auth-form").addEventListener("submit", guard(async (e) => {
    e.preventDefault(); const co = $("auth-co").value.trim() || "000"; S.company = co;
    const q = new URLSearchParams({ username: $("auth-user").value.trim(), password: $("auth-pass").value, companyId: co });
    S.token = (await api(`/zdapi/auth/login?${q}`, { method: "POST", login: true })).token; $("auth-pass").value = "";
    sessionStorage.setItem("fds-session", JSON.stringify({ token: S.token, company: co })); await enter();
  }));
  $("btn-signout").addEventListener("click", () => { signedOut(""); banner("Signed out."); });
  $("btn-theme").addEventListener("click", () => { S.theme = { auto: "light", light: "dark", dark: "auto" }[S.theme]; applyTheme(); remember(); });
  $("sel-well").addEventListener("change", guard((e) => setWell(Number(e.target.value))));
  $("btn-add").addEventListener("click", guard(async () => { const name = await pickMeasurement(); if (!name) return; const key = `tag:${name}`; S.hiddenAuto = S.hiddenAuto.filter((k) => k !== key); addSeries(key, S.tagByName[name].unit); S.series[key].auto = false; await loadRaw(); draw(); renderAxes(); remember(); }));
  $("btn-axes").addEventListener("click", () => { const p = $("axes-panel"); p.hidden = !p.hidden; $("btn-axes").setAttribute("aria-expanded", String(!p.hidden)); renderAxes(); });
  $("sel-layout").addEventListener("change", guard(async (e) => {
    const v = e.target.value; e.target.value = ""; if (!v) return;
    if (v === "\u0000save") { const name = await askBox("Save this chart layout", "Layout name"); if (name) { await api("/sandbox/layouts", { method: "PUT", body: { name, body: layoutBody() } }); await refreshLayouts(); } return; }
    if (v === "\u0000delete") { const name = await choiceBox("Delete a layout", "Pick the layout to delete.", S.layouts.map((l) => l.name)); if (name) { await api(`/sandbox/layouts?name=${encodeURIComponent(name)}`, { method: "DELETE" }); await refreshLayouts(); } return; }
    useLayout(structuredClone(S.layouts.find((l) => l.name === v).body)); adoptSeries(); await loadRaw(); draw(); renderAxes(); remember();
  }));
  $("sel-csv").addEventListener("change", (e) => { if (e.target.value) csv(e.target.value); e.target.value = ""; });
  $("btn-full").addEventListener("click", () => { if (document.fullscreenElement) document.exitFullscreen(); else document.querySelector(".left").requestFullscreen(); });
  $("btn-play").addEventListener("click", playReplay);
  $("btn-stop").addEventListener("click", () => { stopReplay(); setRange("7d"); renderLeft(); });
  $("btn-back").addEventListener("click", () => { pauseReplay(); moveReplay(S.cut - 1); }); $("btn-next").addEventListener("click", () => { pauseReplay(); moveReplay(S.cut + 1); });
  $("replay-at").addEventListener("input", (e) => { pauseReplay(); moveReplay(Number(e.target.value)); });
  $("sel-speed").addEventListener("change", () => { if (S.playing) { pauseReplay(); playReplay(); } });
  $("btn-save").addEventListener("click", guard(save));
  $("btn-new").addEventListener("click", guard(async () => { if (changed() && !(await confirmBox("Start a new calculation?", "Your unsaved changes will be lost."))) return; S.calc = null; S.savedSource = ""; S.params = {}; S.why = S.compare = S.fleet = null; useLayout({}); $("calc-name").value = ""; editor.setValue('# Write a calculation, or add one from the formula library.\n\nDP = TP - CP\n\noutput("DP", DP, unit="psi")\n'); editor.clearHistory(); showRight("code"); saveNote(); await run(); }));
  $("calc-name").addEventListener("input", remember);
  $("b-op").addEventListener("change", fillBuilder); $("builder").addEventListener("focusin", fillBuilder);
  $("builder").addEventListener("submit", (e) => {
    e.preventDefault(); const name = $("b-name").value, a = $("b-left").value, op = $("b-op").value, b = $("b-right").value;
    const code = op === "absdiff" ? `abs(${a} - ${b})` : op === "/" ? `safe_div(${a}, ${b})` : /^[-+*]$/.test(op) ? `${a} ${op} ${b}` : `${op}(${a}, "${b}")`;
    insertCode(`${name} = ${code}\noutput("${name}", ${name})\n`); $("b-name").value = "";
  });
  {
    const split = $("split"), size = (x) => { $("app").style.setProperty("--right", `${Math.max(320, Math.min(innerWidth - 420, innerWidth - x))}px`); editor.refresh(); remember(); };
    split.addEventListener("pointerdown", (e) => { split.setPointerCapture(e.pointerId); split.onpointermove = (m) => size(m.clientX); }); split.addEventListener("pointerup", () => { split.onpointermove = null; });
    split.addEventListener("keydown", (e) => { const d = { ArrowLeft: -30, ArrowRight: 30 }[e.key]; if (d) { e.preventDefault(); size(split.getBoundingClientRect().left + d); } });
  }
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => S.theme === "auto" && applyTheme());

  S.theme = recall().theme || "auto"; applyTheme();
  let old = null; try { old = JSON.parse(sessionStorage.getItem("fds-session")); } catch { old = null; }
  if (!window.echarts) banner("The chart library could not load. Check your internet connection and refresh.", true);
  else if (old && old.token) { S.token = old.token; S.company = old.company || "000"; guard(enter)(); } else { $("auth").hidden = false; }
})();
