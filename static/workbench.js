"use strict";
/* Engineering workbench. The server does every calculation; this file only edits, draws and asks. */
(() => {
  const $ = (id) => document.getElementById(id);
  const STEP = 900000;
  const KEY = "fds-workbench";
  const FINANCE_STARTER = "# Write a calculation on prices. Tickers are the names, such as NVDA.\n";
  const MAX_AXES = 24, PER_LANE = 2; // a third unit opens a new lane under the chart
  const LIGHT = ["#0a6c63", "#4f46e5", "#b5179e", "#0369a1", "#9a3412", "#525c63", "#7c3aed", "#0e7490"];
  const DARK = ["#4fd1c2", "#a5b4fc", "#f0abfc", "#7dd3fc", "#fdba74", "#cbd5e1", "#c4b5fd", "#67e8f9"];
  const DASH = { solid: "Solid", dashed: "Dashed", dotted: "Dotted" };
  const STARTER = `# Tubing-casing pressure differential
# TP, CP and the other names follow the well picked at the top right.

DP = TP - CP

# How far DP sits from its own normal, in standard deviations (SD) of its last 7 days.
# The SD comes from percentiles, so one big event does not inflate it. The first answer comes after 3.5 days.
DP_SD = abs(distance(DP, "7d"))

# Limits you can also change below the editor. They are in SD, so they suit any well.
# To see every state, change the first line to DP = BT_STAIRS, a test bench stream that steps down.
WATCH_ENTER = parameter("Watch enter", 3, unit="SD")
WATCH_CLEAR = parameter("Watch clear", 2, unit="SD")
WARN_ENTER = parameter("Warning enter", 4, unit="SD")
WARN_CLEAR = parameter("Warning clear", 2.5, unit="SD")
CRIT_ENTER = parameter("Critical enter", 5, unit="SD")
CRIT_CLEAR = parameter("Critical clear", 3, unit="SD")

# Each level must hold before it turns on, and must drop below a lower limit before it turns off.
WATCH_ON = hysteresis(DP_SD, enter=WATCH_ENTER, clear=WATCH_CLEAR, enter_for="30m", clear_for="30m")
WARN_ON = hysteresis(DP_SD, enter=WARN_ENTER, clear=WARN_CLEAR, enter_for="30m", clear_for="30m")
CRIT_ON = hysteresis(DP_SD, enter=CRIT_ENTER, clear=CRIT_CLEAR, enter_for="30m", clear_for="30m")

PRESSURE_STATE = state(name="Pressure state", rules=[
    ("UNKNOWN", NOT is_valid(DP_SD)),
    ("CRITICAL", CRIT_ON),
    ("WARNING", WARN_ON),
    ("WATCH", WATCH_ON),
    ("NORMAL", True),
])

alarm(name="Pressure differential", when=PRESSURE_STATE == "CRITICAL",
      message="Differential is far from its own normal", acknowledge=True)

output("DP", DP, unit="psi")
output("DP SD", DP_SD, unit="SD")
output("Pressure state", PRESSURE_STATE, type="state")
overlay_state(PRESSURE_STATE, style="background_and_ribbon")
`;

  /** The starter as it was before 1 January 2027, with flat psi limits. A browser still holding it untouched gets the new one; edited code is left alone. */
  const isOldStarter = (text) => { let x = 0; for (let i = 0; i < text.length; i++) x = (x * 31 + text.charCodeAt(i)) | 0; return text.length === 1625 && x === -1647110814; };
  const S = {
    token: null, company: "000", ref: null, functions: [], formulas: [], fnByName: {}, tagByName: {},
    well: 1, calc: null, savedSource: "", params: {}, result: null, resultCode: null, raw: {}, rawWell: null,
    axes: [], series: {}, hiddenAuto: [], stateLine: "", showRibbon: {}, view: null, cut: null, playing: null,
    leftTab: "why", rightTab: "code", why: null, fleet: null, compare: null, fav: [], recent: [], theme: "auto", run: 0,
    mode: "ops", bars: null, saved: {}, applied: [], calcOn: true, streamsOpen: true, panel: null, learn: false, signals: null, page: {},
  };
  // The page parts (static/page-*.js) load first and fill these in. Nothing else is shared between files.
  const hooks = { enter: [], ran: [], well: [], draw: [], theme: [], save: [], recall: [], mode: [], signedOut: [] };
  const fire = (name, ...a) => hooks[name].forEach((fn) => fn(...a));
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
  const finance = () => S.mode === "finance";
  const clock = (ms) => { const d = new Date(ms); return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`; };
  /** The time a reading is shown with. Prices sit in consecutive slots, so their real time is looked up. */
  const when = (ms) => (!finance() || !S.bars || !S.bars.length ? clock(ms) : S.bars[Math.max(0, Math.min(S.bars.length - 1, Math.round((ms - S.ref.market.start) / STEP)))]);
  const bars = (n) => `${Math.round(n).toLocaleString("en-US")} bar${Math.round(n) === 1 ? "" : "s"}`;
  const MINUTES = { m: 1, minute: 1, h: 60, hour: 60, d: 1440, day: 1440, obs: 15, week: 10080 };
  /** "7d" in words. On prices one 15-minute step is one bar, so it reads as 672 bars. */
  function span(text, long) { const m = /^(\d+(?:\.\d+)?)(m|h|d|obs)$/.exec(text); if (!m) return String(text); if (finance()) return bars(m[1] * MINUTES[m[2]] / 15); return long ? `${m[1]} ${{ m: "minute", h: "hour", d: "day", obs: "reading" }[m[2]]}${m[1] === "1" ? "" : "s"}` : m[0]; }
  /** Lengths of time inside a sentence, turned into bars on the Finance side. */
  function inBars(text) {
    if (!finance() || !text) return text;
    const spelled = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
    return String(text).replace(/\b(two|three|four|five|six|seven|eight|nine|ten)(?=[ -](minute|hour|day|week)s?\b)/gi, (w) => spelled.indexOf(w.toLowerCase())).replace(/\b(\d+(?:\.\d+)?)([ -]?)(minute|hour|day|week)(s?)\b/gi, (_, n, gap, unit) => (gap === "-" ? `${Math.round(n * MINUTES[unit.toLowerCase()] / 15).toLocaleString("en-US")}-bar` : bars(n * MINUTES[unit.toLowerCase()] / 15)))
      .replace(/\bper hour\b/gi, "per bar").replace(/\b(a|one) day\b/gi, "96 bars").replace(/\b(a|an|one) (hour|week|month)\b/gi, (_, a, u) => bars({ hour: 4, week: 672, month: 2880 }[u.toLowerCase()])).replace(/\blast hour\b/gi, "last 4 bars").replace(/\bday average\b/gi, "96-bar average");
  }
  const hours = (x) => (finance() ? bars(x * 4) : x >= 48 ? `${(x / 24).toFixed(1)} days` : `${Math.floor(x)}h ${pad(Math.round((x % 1) * 60))}m`);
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

  /** On the Finance side the "well" is the bar length, which the server takes as a market. */
  function addressed(b) { if (!b || typeof b !== "object") return b; const out = { ...b }; if (typeof b.well === "string") { out.market = b.well; out.well = 1; } for (const k of ["a", "b"]) if (b[k] && b[k].source !== undefined) out[k] = addressed(b[k]); return out; }
  const seriesPath = (names) => { const tags = encodeURIComponent(names.join(",")); return finance() ? `/sandbox/market/series?interval=${S.well}&tags=${tags}` : `/sandbox/series?well=${S.well}&tags=${tags}`; };
  const thisWell = () => S.ref.wells.find((w) => w.well === S.well);
  const home = () => S.ref.tags[0].type === "STK" ? S.ref.tags[0].names[0] : "TP";

  async function api(path, options = {}) {
    const url = new URL(path, location.origin);
    if (!url.searchParams.has("companyId")) url.searchParams.set("companyId", S.company);
    let res;
    try {
      res = await fetch(url, {
        method: options.method || "GET", signal: options.signal,
        headers: { "Content-Type": "application/json", ...(S.token ? { Authorization: `Bearer ${S.token}` } : {}) },
        body: options.body === undefined ? undefined : JSON.stringify(path.startsWith("/sandbox/layouts") ? options.body : addressed(options.body)),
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
      err.detail = d; err.status = res.status; throw err;
    }
    return body;
  }
  const guard = (fn) => async (...a) => { try { await fn(...a); } catch (e) { if (e.name !== "AbortError") { console.error(e); banner(e.message, true); } } };

  // ------------------------------------------------------------------ sign-in and saved browser state

  function signedOut(text) {
    S.token = null; switches += 1; goBack(); sessionStorage.removeItem("fds-session"); stopReplay(); fire("signedOut");
    $("app").hidden = true; $("auth").hidden = false; $("learn-wrap").hidden = $("panel-buttons").hidden = true; $("btn-signout").hidden = true; $("well-label").hidden = $("interval").hidden = true;
    banner(text, true);
  }

  /** What one side, Operations or Finance, comes back to. */
  const snapshot = () => ({
    source: editor.getValue(), name: $("calc-name").value, params: S.params, calc: S.calc && { id: S.calc.id, revision: S.calc.revision, name: S.calc.name }, savedSource: S.savedSource, well: S.well, layout: layoutBody(),
    calcOn: S.calcOn, view: S.view ? S.view.name : S.page.view, ...Object.assign({}, ...hooks.save.map((fn) => fn())),
  });
  function remember() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      try {
        S.saved[S.mode] = snapshot();
        localStorage.setItem(KEY, JSON.stringify({ ...S.saved.ops, finance: S.saved.finance, mode: S.mode, fav: S.fav, recent: S.recent, theme: S.theme, right: $("app").style.getPropertyValue("--right"), streamsOpen: S.streamsOpen, panel: S.panel, learn: S.learn }));
      } catch { /* browser storage is a convenience only */ }
    }, 250);
  }
  function recall() {
    let old; try { old = JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; }
    // Before 2 January 2027 an interrupted switch could leave Pressure watch under Finance, where it can only fail. Code that was saved or edited stays as it is.
    const f = old.finance, same = (a, b) => JSON.stringify(a || {}) === JSON.stringify(b || {});
    if (f && f.source && !f.calc && (f.source === STARTER || isOldStarter(f.source)) && (same(f.params) || same(f.params, old.params))) Object.assign(f, { source: "", params: {}, savedSource: "", name: f.name === "Pressure watch" ? "" : f.name });
    if (old.source && !old.calc && isOldStarter(old.source)) old.source = STARTER;
    return old;
  }

  const layoutBody = () => ({ axes: S.axes, series: S.series, hiddenAuto: S.hiddenAuto, stateLine: S.stateLine, showRibbon: S.showRibbon, applied: S.applied, calcOn: S.calcOn, mode: S.mode });
  function useLayout(body) {
    S.axes = Array.isArray(body.axes) ? body.axes : []; S.axes.forEach((a, i) => { a.lane = a.lane || Math.floor(i / PER_LANE) + 1; }); // layouts saved before lanes existed
    S.series = body.series || {}; S.hiddenAuto = body.hiddenAuto || [];
    S.stateLine = body.stateLine || ""; S.showRibbon = body.showRibbon || {};
    if (Array.isArray(body.applied)) S.applied = body.applied;
    if (typeof body.calcOn === "boolean") S.calcOn = body.calcOn;
  }
  /** Another calculation opens with its own lines, but the streams switched on by hand stay on. */
  function freshLayout() {
    const mine = Object.entries(S.series).filter(([k, s]) => k.startsWith("tag:") && s.auto === false);
    useLayout({});
    for (const [key, s] of mine) { addSeries(key, (S.tagByName[key.slice(4)] || {}).unit); Object.assign(S.series[key], { ...s, axis: S.series[key].axis }); }
  }

  // ------------------------------------------------------------------ running the code

  const codeBody = (extra = {}) => ({ source: editor.getValue(), params: S.params, name: S.calc ? S.calc.name : "draft", well: S.well, ...extra });

  function runSoon() { clearTimeout(timer); timer = setTimeout(guard(run), 450); }

  async function run() {
    const turn = ++S.run;
    try { await work(turn); } catch (e) {
      if (!leaving || turn !== S.run) throw e;
      const mode = S.mode; goBack(); throw cannotOpen(mode, e);
    }
  }
  async function work(turn) {
    if (S.page.noPrices()) { leaving = null; return; }
    const body = codeBody();
    const result = await api("/sandbox/calculations/preview", { method: "POST", body });
    if (turn !== S.run) return;
    showProblems(result);
    if (!result.ok) {
      $("chart-note").textContent = "Showing the last version that worked. Fix the problem under the editor to update it.";
      if (S.result && S.result.well === S.well) return;
      // The streams must still draw when the code in the editor does not run.
      const only = await api(seriesPath([S.ref.tags[0].names[0]]));
      if (turn !== S.run) return;
      S.result = { well: S.well, start: only.start, step: only.step, count: only.count, outputs: [], states: [], overlays: [], alarms: [], parameters: [], sources: {}, warnings: [] };
    } else { S.result = result; $("chart-note").textContent = ""; }
    if (finance() && S.result.count !== S.bars.length) await useRef(); // new prices were saved while the page was open
    S.resultCode = body;
    adoptSeries();
    await loadRaw();
    if (turn !== S.run) return;
    if (S.cut !== null) S.cut = Math.min(S.cut, S.result.count);
    if (!S.view) setRange(ranges()[S.page.view] ? S.page.view : finance() ? "3 months" : "7d", false);
    leaving = null; renderParams(); draw(); renderLeft(); remember(); fire("ran");
  }
  /** What the code in the editor publishes, or nothing when its switch is off. */
  const calcView = () => (S.calcOn ? S.result : { ...S.result, outputs: [], states: [], overlays: [], alarms: [] });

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

  /** What one SD is worth in the stream's own unit, when the code measures a result with distance(NAME, "7d") and publishes NAME. */
  function oneSD() {
    if (!S.result.parameters.some((p) => p.unit === "SD")) return null;
    const m = editor.getValue().match(/^[^#\n]*\bdistance\(\s*(\w+)\s*,\s*"7d"\s*\)/m), out = m && S.result.outputs.find((o) => o.name === m[1] && o.kind === "num"), got = out && S.page.normalOf(out.values, S.cut ?? S.result.count);
    return got && got.sd ? { ...got, name: out.name, unit: out.unit, place: finance() ? `${S.well} bars` : thisWell().name } : null;
  }
  function renderParams() {
    if ($("params").contains(document.activeElement)) return;
    const one = oneSD();
    fill($("params"), S.result.parameters.map((p) => h("label", { cls: p.value !== p.default ? "changed" : "", title: `Default ${p.default}. Set on line ${p.line}.` },
      p.label,
      h("input", { type: "number", step: "any", value: p.value, min: p.min, max: p.max, onchange: (e) => {
        const v = e.target.valueAsNumber;
        if (Number.isNaN(v) || v === p.default) delete S.params[p.label]; else S.params[p.label] = v;
        e.target.blur(); saveNote(); runSoon();
      } }), p.unit ? h("span", { cls: "note" }, p.unit, one && p.unit === "SD" ? ` = ${num(p.value * one.sd, one.unit)}` : "") : "")),
      one ? h("p", { cls: "note" }, `On ${one.place}, 1 SD of ${one.name} is ${num(one.sd, one.unit)} and its normal is ${num(one.middle, one.unit)}, from the ${span("7d")} before ${when(cutTime())}.`) : "",
      Object.keys(S.params).length ? h("button", { type: "button", cls: "link", onclick: () => { S.params = {}; saveNote(); runSoon(); } }, "Use defaults") : "");
  }

  async function loadRaw() {
    if (S.rawWell !== S.well) { S.raw = {}; S.rawWell = S.well; }
    const wanted = Object.keys(S.series).filter((k) => k.startsWith("tag:")).map((k) => k.slice(4)).filter((n) => S.tagByName[n] && !S.raw[n]);
    if (!wanted.length) return;
    const got = await api(seriesPath(wanted));
    if (got.start !== S.result.start || got.count !== S.result.count) S.raw = {};
    Object.assign(S.raw, got.series);
  }

  // ------------------------------------------------------------------ axes and lines

  const laneOf = (a) => a.lane || 1;
  function axisFor(unit) {
    const same = S.axes.find((a) => a.unit === (unit || ""));
    if (same) return same.id;
    if (S.axes.length >= MAX_AXES) return S.axes[S.axes.length - 1].id;
    return addAxis(unit || "").id;
  }
  function addAxis(unit) {
    const id = Math.max(0, ...S.axes.map((a) => a.id)) + 1;
    let lane = 1; while (S.axes.filter((a) => laneOf(a) === lane).length >= PER_LANE) lane += 1;
    const here = S.axes.filter((a) => laneOf(a) === lane), left = here.filter((a) => a.side === "left").length, right = here.length - left;
    const axis = { id, name: "", unit, lane, side: left <= right ? "left" : "right", min: null, max: null, log: false, inverse: false, show: true, grid: !here.length };
    S.axes.push(axis);
    return axis;
  }
  function addSeries(key, unit, ownAxis) {
    if (S.series[key]) { S.series[key].visible = true; return; }
    const used = Object.values(S.series).map((s) => s.slot);
    let slot = 0; while (used.includes(slot)) slot += 1;
    const words = key.startsWith("tag:") && (S.tagByName[key.slice(4)] || {}).kind !== "num"; // status and true/false tags draw as a strip, without an axis
    S.series[key] = { axis: words ? null : ownAxis && S.axes.length < MAX_AXES ? addAxis(unit || "").id : axisFor(unit), slot, color: null, width: 1.6, dash: slot < LIGHT.length ? "solid" : "dashed", opacity: 1, step: false, visible: true };
  }

  /** New numeric results and the measurements behind them join the chart by themselves, once. */
  function adoptSeries() {
    const live = new Set(), judged = new Set(S.result.overlays.flatMap((o) => o.thresholds.map((t) => t.output)));
    for (const o of calcView().outputs) {
      if (o.kind !== "num") continue;
      const key = `out:${o.name}`; live.add(key);
      if (!S.series[key] && !S.hiddenAuto.includes(key)) addSeries(key, o.unit, judged.has(o.name));
    }
    const direct = !S.calcOn ? [] : Object.values(S.result.sources).filter((s) => thisWell() && Object.values(thisWell().devices).includes(s.device));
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
    const lanes = [...new Set(S.axes.map(laneOf))].sort((x, y) => x - y);
    for (const a of S.axes) a.lane = lanes.indexOf(laneOf(a)) + 1;
    lanes.forEach((_, i) => { const here = S.axes.filter((a) => a.lane === i + 1); if (here.length && !here.some((a) => a.grid)) here[0].grid = true; });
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
      h("table", {}, h("thead", {}, h("tr", {}, ["Axis", "Name", "Lane", "Side", "From", "To", "Log", "Flip", "Grid", "Show", ""].map((x) => h("th", {}, x)))),
        h("tbody", {}, S.axes.map((a, i) => h("tr", {},
          h("td", {}, `${i + 1} ${a.unit ? `(${a.unit})` : ""}`),
          h("td", {}, h("input", { cls: "short", value: a.name, placeholder: a.unit, "aria-label": `Axis ${i + 1} name`, onchange: change((t) => { a.name = t.value.slice(0, 30); }) })),
          h("td", {}, h("input", { type: "number", min: 1, max: 9, step: 1, value: laneOf(a), "aria-label": `Axis ${i + 1} lane`, onchange: change((t) => { a.lane = Math.max(1, Math.min(9, Math.round(value(t) || 1))); dropEmptyAxes(); }) })),
          h("td", {}, h("select", { "aria-label": `Axis ${i + 1} side`, onchange: change((t) => { a.side = t.value; }) }, ["left", "right"].map((x) => h("option", { value: x, selected: a.side === x }, x)))),
          h("td", {}, h("input", { type: "number", step: "any", placeholder: "auto", value: a.min, "aria-label": `Axis ${i + 1} from`, onchange: change((t) => { a.min = value(t); }) })),
          h("td", {}, h("input", { type: "number", step: "any", placeholder: "auto", value: a.max, "aria-label": `Axis ${i + 1} to`, onchange: change((t) => { a.max = value(t); }) })),
          h("td", {}, check(a, "log", `Axis ${i + 1} log scale`)), h("td", {}, check(a, "inverse", `Axis ${i + 1} flipped`)),
          h("td", {}, check(a, "grid", `Axis ${i + 1} grid lines`)), h("td", {}, check(a, "show", `Axis ${i + 1} shown`)),
          h("td", {}, h("button", { type: "button", cls: "secondary chip", onclick: () => { a.min = a.max = null; a.log = a.inverse = false; draw(); renderAxes(); remember(); } }, "Auto")))))),
      h("table", { style: { "margin-top": "8px" } }, h("thead", {}, h("tr", {}, ["Line", "Axis", "Color", "Width", "Style", "Fade", "Steps", "Show", ""].map((x) => h("th", {}, x)))),
        h("tbody", {}, Object.entries(S.series).filter(([, s]) => s.axis !== null).map(([key, s]) => h("tr", {},
          h("td", {}, h("span", { cls: "dot", style: { background: colorOf(s) } }), labelOf(key)),
          h("td", {}, h("select", { "aria-label": `${labelOf(key)} axis`, onchange: (e) => {
            if (e.target.value === "new") { const a = addAxis((dataOf(key) || {}).unit || ""); s.axis = a.id; } else s.axis = Number(e.target.value);
            dropEmptyAxes(); draw(); renderAxes(); remember();
          } }, S.axes.map((a, i) => h("option", { value: a.id, selected: a.id === s.axis }, `${i + 1} ${a.name || a.unit}`)), S.axes.length < MAX_AXES ? h("option", { value: "new" }, "Its own axis") : "")),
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
    const R = calcView(), over = Object.fromEntries(R.overlays.map((o) => [o.state, o]));
    const out = R.states.map((s) => ({ key: s.key, title: s.title === s.key ? s.key : `${s.key}`, state: s, on: S.showRibbon[s.key] ?? (!over[s.key] || over[s.key].style !== "background") }));
    for (const o of R.outputs) if (o.kind === "bool" || o.kind === "cat") out.push({ key: o.name, title: o.name, state: asState(o), on: S.showRibbon[o.name] ?? true });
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
    fill($("badges"), calcView().states.map((s) => {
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
  function pointsIn(v) { const [a, b] = inView(), out = []; for (let i = a; i < b; i++) out.push([S.result.start + i * STEP, v[i]]); return out; }
  const pointsOf = (key) => pointsIn(dataOf(key).values);
  /** A reading with a gap on both sides has no line to sit on, so it gets a dot. */
  function lonePoints(v) { const [a, b] = inView(), out = []; for (let i = a; i < b; i++) if (v[i] !== null && (i === 0 || v[i - 1] === null) && (i + 1 >= b || v[i + 1] === null)) out.push([S.result.start + i * STEP, v[i]]); return out; }
  const drawn = () => Object.keys(S.series).filter((k) => S.series[k].visible && dataOf(k));

  let rows = [], liveLines = [];
  const NEUTRAL = () => (isDark() ? "#334047" : "#d5dddb");

  /** Runs of equal values as colored spans, for anything that is words or true/false. */
  function asSpans(values, key, on) {
    const names = [...new Set(values.map((v) => (v === null ? "missing" : String(v))))], count = {}, colors = {}, spans = [];
    for (const v of values) count[v] = (count[v] || 0) + 1;
    const usual = names.filter((n) => n !== "missing").sort((a, b) => count[b] - count[a])[0];
    names.forEach((n, i) => { colors[n] = n === "missing" ? "#94A3B8" : n === "true" ? on : n === "false" || n === usual ? NEUTRAL() : palette(i + 3); });
    let from = 0;
    for (let i = 1; i <= values.length; i++) if (i === values.length || values[i] !== values[from]) {
      spans.push({ start: S.result.start + from * STEP, end: S.result.start + i * STEP, state: values[from] === null ? "missing" : String(values[from]), why: "" }); from = i;
    }
    return { key, title: key, names, colors, intervals: spans };
  }

  /** The chart is a stack of rows that share one time axis: lanes of streams, formula lanes under their stream, then strips. */
  function buildRows(axes, keys) {
    const list = [], done = new Set(), under = (stream) => { if (done.has(stream)) return []; done.add(stream); return S.page.rowsFor ? S.page.rowsFor(stream) : []; };
    for (const lane of [...new Set(axes.map(laneOf))].sort((a, b) => a - b)) {
      const mine = axes.filter((a) => laneOf(a) === lane), here = keys.filter((k) => mine.some((a) => a.id === S.series[k].axis));
      list.push({ type: "main", axes: mine, keys: here, streams: here.filter((k) => k.startsWith("tag:")).map((k) => k.slice(4)) });
      for (const k of here) if (k.startsWith("tag:")) list.push(...under(k.slice(4)));
    }
    for (const [key, s] of Object.entries(S.series)) {
      const name = key.slice(4), raw = S.raw[name];
      if (!key.startsWith("tag:") || s.axis !== null || !s.visible || !raw || raw.kind === "num") continue;
      list.push({ type: "strip", id: key, title: labelOf(key), state: asSpans(raw.values, name, colorOf(s)), streams: [name] }, ...under(name));
    }
    if (S.page.otherRows) list.push(...S.page.otherRows(done));
    for (const r of ribbonChoices().filter((x) => x.on)) list.push({ type: "strip", id: `ribbon-${r.key}`, title: r.title, state: r.state, streams: [], calc: true });
    return list;
  }

  const SIGNAL_LABEL = { NO_SIGNAL: "No signal", EXPECTED_DOWN: "Expected down", FROZEN: "Frozen, check the sensor", BRIEF_GAP: "" };
  function signalStyle(word) {
    if (word === "BRIEF_GAP") return { color: hatching() };
    if (word === "NO_SIGNAL") return { color: isDark() ? "rgba(148,163,184,.26)" : "rgba(100,116,139,.24)" };
    if (word === "FROZEN") return { color: "rgba(139,92,246,.24)", borderColor: "#8B5CF6", borderWidth: 1 };
    return { color: isDark() ? "rgba(96,165,250,.10)" : "rgba(59,130,246,.08)" };
  }
  /** Gaps, frozen sensors and expected downtime behind a lane. One band per device, not one per tag. */
  function signalBands(streams, from, to, labels) {
    if (!S.signals) return [];
    const seen = new Map();
    for (const name of streams) {
      const sig = S.signals[name], tag = S.tagByName[name]; if (!sig || !tag || tag.type === "CALC") continue; // a calculated stream that is warming up has not lost its signal
      for (const x of sig.intervals) {
        if (x.state === "LIVE" || x.state === "UNKNOWN" || x.start >= cutTime() || x.end <= from || x.start >= to) continue;
        const gap = x.state === "BRIEF_GAP" || x.state === "NO_SIGNAL", key = x.state === "FROZEN" ? `${name}${x.start}` : `${tag.type === "STK" ? name : tag.type}${x.state}${x.start}${x.end}`;
        if (!seen.has(key)) seen.set(key, { word: x.state, name, start: gap ? x.start - STEP : x.start, end: Math.min(x.end, cutTime()) });
      }
    }
    return [...seen.values()].map((b) => {
      const wide = (b.end - b.start) / (to - from) * Math.max(200, $("chart").clientWidth - 120), text = `${b.word === "FROZEN" ? `${S.tagByName[b.name].title}: frozen, check the sensor` : SIGNAL_LABEL[b.word]}`;
      const short = b.word === "FROZEN" ? "Check the sensor" : text, name = !labels ? "" : wide > text.length * 6.2 ? text : wide > short.length * 6.2 || b.word === "FROZEN" ? short : "";
      return [{ xAxis: b.start, name, itemStyle: signalStyle(b.word) }, { xAxis: b.end }];
    });
  }
  /** A brief gap keeps the color of the state before it, hatched, so the strip does not flicker to gray. */
  function heldSpans(state, streams, calc) {
    const list = spansOf(state), feeds = calc ? Object.values(S.result.sources).map((x) => (S.ref.tags.find((t) => t.field === x.field && t.title === x.title) || { names: [] }).names[0]) : streams;
    if (!S.signals) return list;
    return list.flatMap((x, i) => {
      if (!i || (x.state !== "UNKNOWN" && x.state !== "missing")) return [x];
      let until = 0; for (const n of feeds) { const sig = S.signals[n], at = sig ? spanAt(sig, x.start) : -1; if (at >= 0 && sig.intervals[at].state === "BRIEF_GAP") until = Math.max(until, sig.intervals[at].end); }
      if (!until) return [x];
      const held = { ...x, held: list[i - 1].state, end: Math.min(x.end, until) }; // once the gap is no longer brief, the strip goes gray
      return held.end < x.end ? [held, { ...x, start: held.end }] : [held];
    });
  }

  function draw() {
    if (S.live) { S.page.drawNow(); return; } // the live chart is on screen instead
    if (!S.result || !S.view || !chart) return; // a resize can ask for a drawing while the first data is still loading
    const R = calcView(), t0 = R.start, keys = drawn();
    const muted = css("--muted"), line = css("--line"), text = css("--text"), panel = css("--panel"), accent = css("--accent");
    const axes = S.axes.length ? S.axes : [{ id: 0, name: "", unit: "", side: "left", show: true, grid: true }];
    const clipped = [], [first, last] = inView(), from = S.view.start, to = S.view.end;
    rows = buildRows(axes, keys);

    // Heights. Stream lanes share whatever room is left after the formula lanes and strips.
    const TOP = 30, FOOT = 56, mains = rows.filter((r) => r.type === "main"), fixed = { num: 92, strip: 34 };
    const taken = rows.reduce((sum, r) => sum + (fixed[r.type] || 24), TOP + FOOT), floor = mains.reduce((sum, _, i) => sum + (i ? 120 : 190), 0);
    $("chart").style.minHeight = `${Math.max(360, taken + floor)}px`;
    if (chart.getHeight() !== $("chart").clientHeight || chart.getWidth() !== $("chart").clientWidth) chart.resize();
    const spare = Math.max(floor, chart.getHeight() - taken), share = spare / (mains.length + 0.5);
    let y = TOP;
    for (const r of rows) {
      if (r.type === "main") { r.top = y + 18; r.height = r === mains[0] ? spare - share * (mains.length - 1) : share; y = r.top + r.height + 6; }
      else if (r.type === "num") { r.top = y + 18; r.height = 68; y += fixed.num; }
      else { r.top = y + 15; r.height = 13; y += fixed.strip; }
    }

    const offsets = {}, yAxis = [], xAxis = [], grid = [], series = [], graphic = [], yIndex = {};
    liveLines = [];
    for (const r of mains) { const o = { left: 0, right: 0 }; for (const a of r.axes) { offsets[a.id] = a.show ? o[a.side] : 0; if (a.show) o[a.side] += 58; } r.left = o.left; r.right = o.right; }
    const left = Math.max(44, ...mains.map((r) => r.left)) + 14, right = Math.max(12, ...mains.map((r) => r.right)) + 14;
    rows.forEach((r, i) => {
      grid.push({ left, right, top: r.top, height: r.height });
      xAxis.push({ type: "time", gridIndex: i, min: t0, max: t0 + R.count * STEP, axisLine: { show: i === rows.length - 1, lineStyle: { color: muted } }, axisTick: { show: i === rows.length - 1 },
        axisLabel: { color: muted, fontSize: 11, hideOverlap: true, show: i === rows.length - 1, formatter: finance() ? (v) => ((to - from) / STEP > 40 ? when(v).slice(0, 10) : when(v)) : undefined }, splitLine: { show: r.type !== "strip", lineStyle: { color: line, opacity: 0.45 } } });
      if (r.type !== "main") {
        yIndex[i] = yAxis.length;
        yAxis.push(r.type === "strip" ? { type: "value", gridIndex: i, min: 0, max: 1, show: false } : { type: "value", gridIndex: i, scale: true, splitNumber: 2, axisLine: { show: true, lineStyle: { color: r.color || muted } }, axisLabel: { color: muted, fontSize: 10, hideOverlap: true, formatter: (v) => (Math.abs(v) >= 10000 ? `${+(v / 1000).toFixed(1)}k` : String(+v.toPrecision(4))) }, splitLine: { show: true, lineStyle: { color: line, opacity: 0.6 } }, axisPointer: { show: false } });
        graphic.push({ id: `title-${i}`, type: "text", left, top: r.top - 15, z: 10, silent: true, style: { text: `${r.formula ? "{f|ƒ} " : ""}${r.title}${r.unit ? `  (${r.unit})` : ""}${r.library === "Beta" ? "  {b|Beta}" : ""}${r.draft ? "  {d|Building}" : ""}`, fill: text, font: "11px system-ui",
          rich: { f: { fill: r.color || accent, font: "italic 700 12px Georgia, serif" }, b: { fill: panel, backgroundColor: isDark() ? "#f0abfc" : "#a21caf", padding: [1, 5], borderRadius: 3, font: "700 9px system-ui" }, d: { fill: panel, backgroundColor: accent, padding: [1, 5], borderRadius: 3, font: "700 9px system-ui" } } } });
        if (r.message) graphic.push({ id: `blank-${i}`, type: "text", left: left + 10, top: r.top + (r.type === "strip" ? 0 : r.height / 2 - 7), z: 10, silent: true, style: { text: r.message, fill: muted, font: "12px system-ui" } });
        return;
      }
      for (const a of r.axes) {
        const mine = keys.filter((k) => S.series[k].axis === a.id), color = mine.length === 1 ? colorOf(S.series[mine[0]]) : muted;
        const ok = !a.log || mine.every((k) => dataOf(k).values.every((v) => v === null || v > 0)), high = a.max !== null && a.min !== null && a.max <= a.min ? null : a.max;
        yIndex[`a${a.id}`] = yAxis.length;
        yAxis.push({ type: a.log && ok ? "log" : "value", gridIndex: i, name: a.name || a.unit || "", position: a.side, offset: offsets[a.id], scale: true, nameLocation: a.inverse ? "start" : "end", nameGap: 6, min: a.min ?? undefined, max: high ?? undefined, inverse: Boolean(a.inverse), show: Boolean(a.show), splitNumber: r.height < 170 ? 3 : 5,
          nameTextStyle: { color, fontSize: 11 }, axisLine: { show: true, lineStyle: { color } }, axisLabel: { color, fontSize: 11, hideOverlap: true, formatter: (v) => (Math.abs(v) >= 10000 ? `${+(v / 1000).toFixed(1)}k` : String(+v.toFixed(3))) },
          splitLine: { show: Boolean(a.grid), lineStyle: { color: line } }, axisPointer: { show: false } });
      }
    });

    // Colored background and change markers from the first overlay that asks for them.
    const over = R.overlays.find((o) => o.style.startsWith("background")), back = over && R.states.find((s) => s.key === over.state);
    if (back) {
      const list = heldSpans(back, [], true), seen = list.filter((i) => i.end > from && i.start < to);
      const moves = over.transitions && seen.length < 30 ? seen.filter((i) => i.start > from && i.start > t0) : [];
      // The color goes behind the lane that holds the result it judges, or the first lane.
      const judged = over.thresholds.map((t) => `out:${t.output}`), lane = S.page.stateRow = Math.max(0, rows.findIndex((r) => r.type === "main" && r.keys.some((k) => judged.includes(k))));
      series.push({ id: "background", type: "line", data: [], silent: true, xAxisIndex: lane, yAxisIndex: yIndex[`a${rows[lane].axes[0].id}`], z: 0,
        markArea: { silent: true, animation: false, data: list.map((i) => [{ xAxis: i.start, itemStyle: { color: i.held || i.state === "UNKNOWN" ? hatching() : tint(back.colors[i.state], isDark() ? 0.17 : 0.2) } }, { xAxis: i.end }]) },
        markLine: { silent: true, animation: false, symbol: "none", lineStyle: { color: muted, type: "solid", width: 1, opacity: 0.7 },
          label: { show: true, color: text, fontSize: 10, position: "end", rotate: 0, distance: 2, formatter: (p) => p.name },
          data: moves.map((i) => ({ xAxis: i.start, name: (i.end - i.start) / (to - from) > 0.09 ? i.state : "" })) } });
    }
    rows.forEach((r, i) => {
      if (r.type === "strip") return;
      const bands = signalBands(r.streams, from, to, r.type === "main");
      if (bands.length) series.push({ id: `signal-${i}`, type: "line", data: [], silent: true, xAxisIndex: i, yAxisIndex: r.type === "main" ? yIndex[`a${r.axes[0].id}`] : yIndex[i], z: 1,
        markArea: { silent: true, animation: false, label: { color: text, fontSize: 10, position: "insideBottom", distance: 4 }, data: bands } });
    });

    const addLine = (id, name, values, x, yi, color, style, extra = {}) => {
      series.push({ id, name, type: "line", data: pointsIn(values), xAxisIndex: x, yAxisIndex: yi, showSymbol: false, connectNulls: false, animation: false, z: 3, color, lineStyle: style, emphasis: { disabled: true }, ...extra });
      liveLines.push({ id, values });
      const lone = lonePoints(values);
      if (lone.length) series.push({ id: `${id}-lone`, type: "scatter", data: lone, xAxisIndex: x, yAxisIndex: yi, symbolSize: 4, itemStyle: { color }, silent: true, animation: false, z: 4 });
    };
    const lines = R.overlays.flatMap((o) => o.thresholds.map((t) => ({ ...t, color: (R.states.find((s) => s.key === o.state) || { colors: {} }).colors[t.state] })));
    rows.forEach((r, x) => {
      if (r.type === "num" && r.values) addLine(`row-${r.id}`, r.title, r.values, x, yIndex[x], r.color, { color: r.color, width: 1.5 });
      if (r.type !== "main") return;
      for (const key of r.keys) {
        const s = S.series[key], d = dataOf(key), axis = r.axes.find((a) => a.id === s.axis), yi = yIndex[`a${s.axis}`], color = colorOf(s), limits = key.startsWith("out:") ? lines.filter((t) => t.output === key.slice(4)) : [];
        addLine(key, labelOf(key), d.values, x, yi, color, { color: S.stateLine === key ? undefined : color, width: s.width, type: s.dash, opacity: s.opacity }, { step: s.step ? "end" : false,
          markLine: limits.length ? { silent: true, animation: false, symbol: "none", data: limits.sort((p, q) => p.value - q.value).map((t, k) => ({ yAxis: t.value, name: `${t.state} ${t.role}`, lineStyle: { color: t.color, type: t.role === "clear" ? "dotted" : "dashed", width: 1.3 },
            label: { color: text, fontSize: 10, position: "insideStartTop", distance: [6 + (k % Math.min(4, Math.max(1, Math.floor(($("chart").clientWidth - 140) / 124)))) * 124, 1], formatter: `${t.state} ${t.role} ${+t.value.toFixed(3)}${t.unit ? ` ${t.unit}` : ""}` } })) } : undefined });
        // Readings outside a fixed axis range are marked at the edge instead of silently disappearing.
        if ((axis.min !== null || axis.max !== null) && !axis.log) {
          const marksAt = [[], []]; let count = 0;
          for (let i = first; i < last; i++) {
            const v = d.values[i]; if (v === null) continue;
            const side = axis.max !== null && v > axis.max ? 1 : axis.min !== null && v < axis.min ? 0 : -1;
            if (side < 0) continue; count += 1; marksAt[side].push([t0 + i * STEP, side ? axis.max : axis.min]);
          }
          if (count) clipped.push(`${labelOf(key)}: ${count} reading${count > 1 ? "s" : ""} in view outside its axis range`);
          marksAt.forEach((data, side) => data.length && series.push({ id: `${key}-clip${side}`, type: "scatter", data, xAxisIndex: x, yAxisIndex: yi, symbol: "triangle", symbolRotate: (side === 1) !== Boolean(axis.inverse) ? 0 : 180, symbolSize: 7, itemStyle: { color }, silent: true, large: false, animation: false, z: 4 }));
        }
      }
    });
    rows.forEach((r, x) => {
      if (r.type !== "strip" || !r.state) return;
      const spans = heldSpans(r.state, r.streams, r.calc);
      series.push({ id: `strip-${r.id}`, type: "custom", xAxisIndex: x, yAxisIndex: yIndex[x], silent: true, animation: false, clip: true,
        data: spans.map((v) => [v.start, v.end, r.state.names.indexOf(v.held || v.state), v.held ? 1 : 0]), encode: { x: [0, 1] },
        renderItem: (params, p) => {
          const box = params.coordSys, a = Math.max(p.coord([p.value(0), 0])[0], box.x), b = Math.min(p.coord([p.value(1), 0])[0], box.x + box.width), name = r.state.names[p.value(2)];
          if (b < a) return null;
          const shape = { x: a, y: box.y, width: Math.max(b - a, 1.5), height: box.height }, rect = { type: "rect", shape, style: { fill: r.state.colors[name], opacity: name === "UNKNOWN" || name === "missing" || p.value(3) ? 0.45 : 0.85 } };
          if (p.value(3)) return { type: "group", children: [rect, { type: "rect", shape, style: { fill: hatching() } }] };
          return b - a < name.length * 7 + 10 ? rect : { type: "group", children: [rect, { type: "text", style: { x: (a + b) / 2, y: box.y + box.height / 2, text: name, fill: inkOn(r.state.colors[name]), font: "600 10px system-ui", textAlign: "center", textVerticalAlign: "middle" } }] };
        } });
    });
    const zoomed = xAxis.map((_, i) => i);
    const lineAt = series.findIndex((s) => s.id === S.stateLine), by = R.states[0];
    // A chart taller than its panel would trap the wheel, so there the wheel scrolls and Ctrl with the wheel zooms.
    const tall = chart.tall = chart.getHeight() > document.querySelector(".left").clientHeight - 40;
    $("wheel-note").textContent = tall ? "Wheel scrolls. Hold Ctrl to zoom in time." : "";
    chart.setOption({
      animation: false, useUTC: true, backgroundColor: "transparent", textStyle: { color: text }, grid, xAxis, yAxis, series, graphic, axisPointer: { link: [{ xAxisIndex: "all" }] },
      legend: { type: "scroll", icon: "roundRect", itemWidth: 12, itemHeight: 10, top: 4, left: 10, right: 10, textStyle: { color: text, fontSize: 11 }, pageTextStyle: { color: muted }, inactiveColor: muted, selectedMode: false, data: keys.map((k) => ({ name: labelOf(k), itemStyle: { color: colorOf(S.series[k]) } })) },
      dataZoom: [{ type: "inside", xAxisIndex: zoomed, startValue: from, endValue: to, filterMode: "none", minValueSpan: STEP * 4 },
        { type: "slider", xAxisIndex: zoomed, startValue: from, endValue: to, filterMode: "none", bottom: 8, height: 18, borderColor: line, textStyle: { color: muted, fontSize: 10 }, showDataShadow: false, labelFormatter: (v) => (finance() ? when(v) : when(v).slice(5)) }],
      visualMap: lineAt >= 0 && by ? [{ show: false, type: "piecewise", seriesIndex: lineAt, dimension: 0, outOfRange: { color: "#94A3B8" }, pieces: spansOf(by).map((i) => ({ gte: i.start, lt: i.end, color: by.colors[i.state] })) }] : [],
      tooltip: { trigger: "axis", confine: true, axisPointer: { type: "line", lineStyle: { color: muted } }, backgroundColor: panel, borderColor: line, padding: 10, formatter: tooltip },
    }, { replaceMerge: ["series", "xAxis", "yAxis", "grid", "graphic", "visualMap"] });
    if (clipped.length) $("chart-note").textContent = `▲▼ ${clipped.join(". ")}.`; else if ($("chart-note").textContent.startsWith("▲")) $("chart-note").textContent = "";
    renderBadges(); renderReplay(); fire("draw");
  }
  function inkOn(hex) { const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)); return r * 0.299 + g * 0.587 + b * 0.114 > 140 ? "#10181b" : "#ffffff"; }

  function tooltip(params) {
    const list = Array.isArray(params) ? params : [params]; if (!list.length || !S.result) return "";
    const i = Math.round((Number(list[0].axisValue) - S.result.start) / STEP); if (i < 0 || i >= (S.cut ?? S.result.count)) return "";
    const t = S.hover = S.result.start + i * STEP;
    const row = (name, value, color) => h("div", { cls: "row" }, h("span", {}, color ? h("span", { cls: "dot", style: { background: color } }) : "", name), h("b", {}, value));
    return h("div", { cls: "tip" }, h("strong", {}, when(t)),
      Object.keys(S.series).filter((k) => S.series[k].visible && dataOf(k)).map((k) => { const d = dataOf(k); return row(labelOf(k), num(d.values[i], d.unit), colorOf(S.series[k])); }),
      (S.page.hoverRows ? S.page.hoverRows(i, t) : []).map((r) => row(r.name, r.value, r.color)),
      calcView().states.map((s) => {
        const at = spanAt(s, t); if (at < 0) return ""; const x = s.intervals[at], before = s.intervals[at - 1];
        const alarm = S.result.alarms.filter((a) => a.start <= t && (a.end === null || a.end > t)).map((a) => a.name);
        return h("div", { style: { "margin-top": "6px", "border-top": "1px solid var(--line)", "padding-top": "6px" } }, row(s.key, x.state, s.colors[x.state]),
          row("Time in state", hours((t - x.start) / 3600000)), before ? row("Before that", before.state) : "", alarm.length ? row("Open alarm", alarm.join(", ")) : "",
          h("div", { cls: "note", style: { "max-width": "340px" } }, x.why, " Click for the full reasoning."));
      }));
  }

  // ------------------------------------------------------------------ time range and replay

  const RANGES = { "1h": 4, "6h": 24, "24h": 96, "7d": 672, "30d": 2880, "All": Infinity };
  // On prices a range is a count of bars. There are 7 hourly bars in a trading day and about 21 trading days in a month.
  const ranges = () => (!finance() ? RANGES : S.well === "daily" ? { "1 month": 21, "3 months": 63, "1 year": 252, "5 years": 1260, "All": Infinity } : { "1 week": 35, "1 month": 147, "3 months": 441, "1 year": 1764, "All": Infinity });
  function showRanges() { fill($("ranges"), Object.keys(ranges()).map((n) => h("button", { type: "button", onclick: () => setRange(n) }, n))); markRange(); }
  function setRange(name, redraw = true) {
    const end = S.cut === null ? S.result.start + S.result.count * STEP : cutTime();
    S.view = { start: Math.max(S.result.start, end - ranges()[name] * STEP), end, name };
    if (ranges()[name] === Infinity) S.view.start = S.result.start;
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
    mode.textContent = !on ? "HISTORICAL" : S.playing ? "REPLAY" : "PAUSED"; $("sel-speed").disabled = S.playing === "feed";
    mode.className = `mode${!on ? "" : S.playing ? " live" : " paused"}`;
    $("btn-play").textContent = S.playing ? "Pause" : on ? "Resume" : "Replay";
    $("replay-time").textContent = on ? when(cutTime() - STEP) : "";
  }
  function moveReplay(to) {
    S.cut = Math.max(1, Math.min(S.result.count, to));
    if ($("chk-follow").checked) { const width = S.view.end - S.view.start; S.view = { start: cutTime() - width, end: cutTime(), name: S.view.name }; if (S.view.start < S.result.start) S.view = { start: S.result.start, end: S.result.start + width, name: null }; }
    if (S.cut >= S.result.count && S.playing && S.playing !== "feed") pauseReplay();
    draw(); if (S.leftTab === "alarms") renderLeft();
  }
  function pauseReplay() { if (S.playing === "feed") S.page.stopFeed(); else clearInterval(S.playing); S.playing = null; }
  function stopReplay() { pauseReplay(); S.cut = null; }
  function playReplay() {
    if (S.playing) { pauseReplay(); renderReplay(); return; }
    if (S.cut === null || S.cut >= S.result.count) S.cut = Math.max(1, Math.round((S.view.start - S.result.start) / STEP) + 1);
    if (S.page.startFeed && S.page.startFeed()) { moveReplay(S.cut); return; }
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
    const names = { ...LEFT, alarms: `Alarms (${open})` }; if (finance()) { delete names.fleet; if (S.leftTab === "fleet") S.leftTab = "why"; }
    tabs($("left-tabs"), names, S.leftTab, showLeft);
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
        C.well !== S.well ? h("p", { cls: "maybe" }, finance() ? `These results are for ${C.well} bars.` : `These results are for well ${C.well}.`) : "",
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
      const P = S.page, count1 = (l) => S.formulas.filter((f) => P.library(f) === l && P.fits(f)).length; let lib = P.lastLibrary || "Default";
      const seg = h("div", { cls: "seg", role: "group", "aria-label": "Library" }), cats = [...new Set(S.formulas.map((f) => f.category))], list = h("div", {}), count = h("span", { cls: "note" });
      const q = h("input", { type: "search", placeholder: "Search formulas, e.g. pump fillage", "aria-label": "Search formulas" }), cat = h("select", { "aria-label": "Category" }, h("option", { value: "" }, "All categories"), h("option", { value: "*" }, "Favorites"), h("option", { value: "~" }, "Recently used"), cats.map((c) => h("option", { value: c }, c)));
      const update = () => {
        fill(seg, ["Default", "Beta", "Mine"].map((l) => h("button", { type: "button", "aria-pressed": String(l === lib), onclick: () => { lib = P.lastLibrary = l; update(); } }, `${l} ${count1(l)}`)));
        const pool = S.formulas.filter((f) => P.library(f) === lib && P.fits(f) && (cat.value === "*" ? S.fav.includes(f.id) : cat.value === "~" ? S.recent.includes(f.id) : !cat.value || f.category === cat.value) && matches(q.value, [f.id, f.name, f.description, f.formula, f.category, ...f.equipment, ...f.inputs.map((n) => (S.tagByName[n] || {}).title || "")].join(" ")));
        count.textContent = `${pool.length} formula${pool.length === 1 ? "" : "s"}`;
        if (!pool.length) fill(list, h("p", { cls: "note" }, lib === "Beta" && !count1(lib) ? "The Beta formulas come with the backend update, which is not on this server yet." : lib === "Mine" && !count1(lib) ? "Nothing here yet. Build a formula in the Builder and save it to your library." : "No formula matches that search."));
        else fill(list, pool.map((f) => h("div", { cls: "item" }, h("div", { cls: "top" },
          h("button", { type: "button", cls: "star", "aria-label": `Favorite ${f.name}`, "aria-pressed": String(S.fav.includes(f.id)), onclick: (e) => { S.fav = S.fav.includes(f.id) ? S.fav.filter((x) => x !== f.id) : [...S.fav, f.id]; e.target.setAttribute("aria-pressed", String(S.fav.includes(f.id))); remember(); } }, "★"),
          h("strong", { tabindex: 0, "data-tip": `formula:${f.id}:` }, `${f.id} ${f.name} `, P.beta(f)), P.drawable(f) ? h("button", { type: "button", cls: "secondary chip", onclick: guard(async (e) => { if (f.preload && !finance()) await P.openFormula(f.id); else { const on = drawn().filter((k) => k.startsWith("tag:")); await P.openFormula(f.id, on.length ? on[0].slice(4) : home()); } }), title: f.preload && !finance() ? `Draws on ${f.preload.stream}, well ${f.preload.well}` : "Draws on the first stream that is on" }, "Draw it") : "", h("button", { type: "button", cls: "secondary chip", onclick: guard(async () => { const code = await P.startCode(f); S.recent = [f.id, ...S.recent.filter((x) => x !== f.id)].slice(0, 20); insertCode(code); remember(); }) }, "Add to code")),
          h("p", {}, h("code", {}, f.formula), f.unit ? ` ${f.unit}` : ""), h("p", {}, inBars(f.description)),
          h("details", {}, h("summary", {}, "Details"), h("p", {}, `Equipment: ${f.equipment.join(", ")}. `, f.windows.length ? `Looks back ${f.windows.map((w) => span(w)).join(", ")}. ` : "No history needed. ", f.choices.length ? `You choose: ${f.choices.join(", ")}.` : ""), f.limitations.map((x) => h("p", {}, inBars(x))), h("p", {}, "Any limit in this formula is an editable demonstration value, not an operating limit.")))));
      };
      q.addEventListener("input", update); cat.addEventListener("change", update);
      fill(host, h("div", { cls: "bar filters" }, seg, q, cat, count), list); update();
    }
  }

  function functionDoc(f) {
    return [h("p", {}, h("code", {}, f.syntax)), h("p", {}, inBars(f.description)), h("p", {}, "Example: ", h("code", {}, S.page.example(f.example))), h("p", { cls: "note" }, `${f.behavior}${f.returns ? ` · gives ${inBars(f.returns)}` : ""}${f.aliases.length ? ` · also ${f.aliases.join(", ")}` : ""}`), f.caution ? h("p", { cls: "note" }, inBars(f.caution)) : ""];
  }
  let functionsBuilt = false;
  function renderFunctions() {
    if (functionsBuilt) return; functionsBuilt = true;
    const list = h("div", {}), q = h("input", { type: "search", placeholder: "Search functions, e.g. smooth, deadband, gap", "aria-label": "Search functions" });
    const update = () => fill(list, S.functions.filter((f) => S.page.fnFits(f) && matches(q.value, [f.name, f.description, f.behavior, ...f.aliases].join(" "))).map((f) => h("div", { cls: "item" }, h("strong", { tabindex: 0, "data-tip": `fn:${f.name}` }, f.name, f.library === "Beta" ? h("span", { cls: "beta" }, "Beta") : ""), functionDoc(f))));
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
    S.calc = { id: c.id, name: c.name, revision: c.revision, params: JSON.stringify(c.params) }; S.savedSource = c.source; S.params = { ...c.params }; S.why = S.compare = S.fleet = null; freshLayout();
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
    const TYPE = S.page.GROUPS;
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
    const columns = [...Object.keys(S.series).filter((k) => k.startsWith("tag:") && dataOf(k)).map((k) => [labelOf(k), dataOf(k).unit, dataOf(k).values]), ...(S.page.csvColumns ? S.page.csvColumns() : []), ...calcView().outputs.map((o) => [o.name, o.unit, o.values])];
    const cell = (v) => { let s = v === null || v === undefined ? "" : String(v); if (typeof v === "string" && /^[=+\-@\t]/.test(s)) s = `'${s}`; return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
    const rows = [[finance() ? (S.well === "daily" ? "date" : "New York time") : "dateTime", ...columns.map(([x, u]) => (u ? `${x} (${u})` : x))].map(cell).join(",")];
    for (let i = a; i < b; i++) rows.push([finance() ? when(R.start + i * STEP) : `${when(R.start + i * STEP)}:00`, ...columns.map((c) => c[2][i])].map(cell).join(","));
    download(`${finance() ? "prices" : "well"}-${S.well}-${which === "view" ? "visible" : "all"}.csv`, `${rows.join("\n")}\n`, "text/csv");
  }

  // ------------------------------------------------------------------ editor

  function words() {
    const made = [...editor.getValue().matchAll(/^[ \t]*([A-Za-z_]\w*)[ \t]*=(?!=)/gm)].map((m) => [m[1], "your variable"]), own = [...editor.getValue().matchAll(/^def\s+([A-Za-z_]\w*)/gm)].map((m) => [`${m[1]}`, "your function"]);
    return [...new Map([...S.functions.filter(S.page.fnFits).map((f) => [f.name, f.description]), ...S.ref.tags.flatMap((t) => t.names.map((n) => [n, `${t.title}${t.unit ? `, ${t.unit}` : ""}`])), ...Object.entries(S.ref.derived), ["AND", ""], ["OR", ""], ["NOT", ""], ["True", ""], ["False", ""], ...made, ...own]).entries()];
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
    if (t) { const dev = (thisWell().devices || {})[t.type], raw = S.raw[t.names[0]]; return [h("strong", {}, t.title), h("p", {}, t.type === "STK" ? `${t.company}, closing price in ${t.unit}` : `${t.unit || (t.kind === "bool" ? "true/false" : "text")} · device ${dev}, tag ${t.field} · also ${t.names.filter((n) => n !== word).join(", ")}`), raw ? h("p", {}, "Latest: ", num(raw.values[raw.values.length - 1], raw.unit)) : ""]; }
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
    fill($("b-left"), inputs()); fill($("b-right"), timed ? ["30m", "1h", "2h", "6h", "12h", "24h", "72h", "7d", "30d"].map((w) => h("option", { value: w }, span(w))) : inputs());
    const first = home(), second = finance() ? S.ref.tags[1].names[0] : "CP"; $("b-left").value = left || first; if (!$("b-left").value) $("b-left").value = first; $("b-right").value = right || (timed ? "6h" : second); if (!$("b-right").value) $("b-right").value = timed ? "6h" : second;
  }

  // ------------------------------------------------------------------ start

  async function setWell(w) {
    S.well = w; S.why = null; stopReplay(); S.signals = null; fire("well");
    if (finance()) { S.page.view = S.view && S.view.name; S.view = null; await useRef(); showRanges(); S.page.showInterval(); } else $("sel-well").value = w;
    await run();
  }
  function applyTheme() {
    document.documentElement.style.colorScheme = S.theme === "auto" ? "light dark" : S.theme; $("btn-theme").textContent = `Theme: ${S.theme[0].toUpperCase()}${S.theme.slice(1)}`; hatch = null; if (S.result) { draw(); renderAxes(); } fire("theme");
  }
  async function refreshLayouts() {
    S.layouts = (await api("/sandbox/layouts")).layouts; showLayouts();
  }
  function showLayouts() {
    const layouts = S.layouts.filter((l) => (l.body.mode || "ops") === S.mode);
    fill($("sel-layout"), h("option", { value: "" }, "Layouts"), h("option", { value: "\u0000save" }, "Save this layout…"), layouts.map((l) => h("option", { value: l.name }, l.name)), layouts.length ? h("option", { value: "\u0000delete" }, "Delete a layout…") : "");
  }

  /** The streams and bar times of the side being looked at. */
  async function useRef() {
    const mode = S.mode, well = S.well, market = finance() ? await marketOf(well) : null;
    if (mode === S.mode && well === S.well) applyRef(market); // otherwise the page has moved on since
  }
  const marketOf = (interval) => api(`/sandbox/market?interval=${interval}`);
  function applyRef(market) {
    if (market) { S.bars = market.bars; S.ref = { tags: market.tags, derived: {}, limits: S.opsRef.limits, market, wells: ["hourly", "daily"].map((w) => ({ well: w, name: w, devices: { STK: "market" } })) }; } else { S.bars = null; S.ref = S.opsRef; }
    for (const n of Object.keys(S.tagByName)) delete S.tagByName[n];
    for (const t of S.ref.tags) for (const n of t.names) S.tagByName[n] = t;
  }
  async function reloadTags() { if (!finance()) S.opsRef = await api("/sandbox/workbench"); await useRef(); fillBuilder(); }
  /** Everything one side needs from the server, fetched before the page changes at all. With strict, a saved calculation that cannot be checked is a failure. */
  async function loadSide(mode, opsRef, strict) {
    const old = S.saved[mode] || {}, allowed = mode === "finance" ? ["hourly", "daily"] : opsRef.wells.map((w) => w.well), well = allowed.includes(old.well) ? old.well : allowed[0];
    const market = mode === "finance" ? await marketOf(well) : null;
    const live = old.calc ? await api(`/sandbox/calculations/${old.calc.id}`).catch((e) => { if (e.name === "AbortError" || (strict && e.status !== 404)) throw e; return null; }) : null;
    return { mode, well, market, live };
  }
  /** Bring back one side exactly as it was left. Nothing here waits, so it cannot stop half way. */
  function applySide({ mode, well, market, live }) {
    const old = S.saved[mode] || {}; S.mode = mode; S.well = well; applyRef(market);
    Object.assign(S, { raw: {}, rawWell: null, result: null, signals: null, view: null, why: null, fleet: null, compare: null, cut: null, params: old.params || {}, calc: old.calc || null, savedSource: old.savedSource ?? "", applied: [], calcOn: true });
    useLayout(structuredClone(old.layout || {})); S.calcOn = old.calcOn !== false; S.page.view = old.view; fire("recall", old);
    if (finance()) { for (const k of Object.keys(S.series)) if (k.startsWith("tag:") && !S.tagByName[k.slice(4)]) delete S.series[k]; dropEmptyAxes(); } // field streams left here by an interrupted switch
    if (S.calc) { if (live) { S.calc = { id: live.id, name: live.name, revision: live.revision, params: JSON.stringify(live.params) }; S.savedSource = live.source; } else S.calc = null; }
    $("calc-name").value = old.name || (finance() ? "" : "Pressure watch"); editor.setValue(old.source || (finance() ? FINANCE_STARTER : STARTER)); editor.clearHistory(); showSide();
  }
  /** The parts of the page that differ between the sides. */
  function showSide() {
    clearTimeout(timer); fillBuilder(); showRanges(); showLayouts(); libraryBuilt = functionsBuilt = false; showRight(S.rightTab); showHelp(); $("sel-well").value = S.well; $("chart-note").textContent = ""; $("params").replaceChildren(); $("problems").replaceChildren(); S.page.showMode();
  }
  /** The side on screen, kept until the other side has drawn, so a failed switch can go back without asking the server for anything. */
  const SIDE = ["mode", "well", "ref", "bars", "raw", "rawWell", "result", "resultCode", "signals", "view", "why", "fleet", "compare", "cut", "params", "calc", "savedSource", "applied", "calcOn", "axes", "series", "hiddenAuto", "stateLine", "showRibbon"];
  const keepSide = () => ({ fields: Object.fromEntries(SIDE.map((k) => [k, S[k]])), tags: { ...S.tagByName }, view: S.page.view, text: editor.getValue(), history: editor.getHistory(), name: $("calc-name").value, saved: S.saved[S.mode] });
  function goBack() {
    const was = leaving; leaving = null; if (!was) return;
    S.run += 1; Object.assign(S, was.fields); S.page.view = was.view;
    for (const n of Object.keys(S.tagByName)) delete S.tagByName[n]; Object.assign(S.tagByName, was.tags);
    fire("recall", was.saved); editor.setValue(was.text); editor.setHistory(was.history); $("calc-name").value = was.name;
    showSide(); fire("mode"); saveNote(); remember();
    if (S.token && S.result) { renderParams(); draw(); renderAxes(); renderLeft(); fire("ran"); } // signed out, the next sign-in draws it
  }
  const SIDES = { ops: "Operations", finance: "Finance" };
  const cannotOpen = (mode, e) => (e.name === "AbortError" ? e : new Error(`${SIDES[mode]} could not be opened. ${e.message} Press ${SIDES[mode]} to try again.`));
  let leaving = null, switches = 0;
  async function setMode(mode) {
    const turn = ++switches; // the last click wins
    if (leaving && leaving.fields.mode === mode) { goBack(); return; } // changed their mind before the other side drew
    if (mode === S.mode) { if (!S.result) await run(); return; }
    let side; try { side = await loadSide(mode, S.opsRef, true); } catch (e) { if (turn !== switches) return; throw cannotOpen(mode, e); }
    if (turn !== switches) return;
    S.saved[S.mode] = snapshot(); leaving = leaving || keepSide();
    S.run += 1; clearTimeout(saveTimer); stopReplay(); fire("well"); applySide(side); fire("mode"); saveNote(); await run();
    if (turn === switches && $("banner").textContent.startsWith(`${SIDES[mode]} could not be opened.`)) banner("");
  }

  async function enter() {
    const [ref, fns, forms] = await Promise.all([api("/sandbox/workbench"), api("/sandbox/functions"), api("/sandbox/formulas")]);
    const first = !editor; let side = null, market = null, failed = null;
    if (first) { const old = recall(); S.saved = { ops: old, finance: old.finance }; S.mode = old.mode === "finance" ? "finance" : "ops"; }
    try { if (first) side = await loadSide(S.mode, ref, finance()); else if (finance()) market = await marketOf(S.well); } catch (e) {
      if (e.name === "AbortError" || !finance()) throw e;
      failed = cannotOpen("finance", e); if (!first) S.saved.finance = snapshot(); // Finance keeps its code, and the page opens on Operations
      S.mode = "ops"; side = await loadSide("ops", ref, false);
    }
    await refreshLayouts();
    S.ref = S.opsRef = ref; S.functions = fns.functions; S.formulas = forms.formulas;
    for (const f of S.functions) for (const n of [f.name, ...f.aliases]) S.fnByName[n] = f;
    for (const t of ref.tags) for (const n of t.names) S.tagByName[n] = t;
    $("auth").hidden = true; $("app").hidden = false; $("learn-wrap").hidden = $("panel-buttons").hidden = false; $("btn-signout").hidden = false; banner("");
    if (first) {
      const old = S.saved.ops; S.fav = old.fav || []; S.recent = old.recent || [];
      S.streamsOpen = old.streamsOpen !== false; S.panel = old.panel === undefined ? (innerWidth >= 1500 ? "code" : null) : old.panel; S.learn = Boolean(old.learn);
      if (old.right) $("app").style.setProperty("--right", old.right);
      fill($("sel-well"), ref.wells.map((w) => h("option", { value: w.well, selected: w.well === S.well }, w.name)));
      makeEditor(""); fill($("b-op"), OPS.map(([v, t]) => h("option", { value: v }, t)));
      chart = echarts.init($("chart"), null, { renderer: "canvas" }); let size = ""; new ResizeObserver(() => { const now = `${$("chart").clientWidth}x${$("chart").clientHeight}`; if (now === size) return; size = now; chart.resize(); if (S.result && !chart.held) draw(); }).observe($("chart"));
      chart.on("datazoom", () => { const z = chart.getOption().dataZoom[0]; S.view = { start: z.startValue, end: z.endValue, name: null }; markRange(); clearTimeout(chart.redraw); chart.redraw = setTimeout(() => (chart.held ? chart.setOption({ series: liveLines.map((l) => ({ id: l.id, data: pointsIn(l.values) })) }) : draw()), chart.held ? 25 : 90); });
      $("chart").parentElement.addEventListener("wheel", (e) => { if (chart.tall && !e.ctrlKey && !e.metaKey) e.stopPropagation(); }, { capture: true, passive: true });
      $("chart").addEventListener("pointerdown", () => { chart.held = true; });
      addEventListener("pointerup", () => { if (!chart.held) return; chart.held = false; if (S.result && S.view.name === null) setTimeout(draw, 30); });
      chart.getZr().on("click", guard(async (e) => { if (!S.result.states.length || !rows.some((r, i) => r.type === "main" && chart.containPixel({ gridIndex: i }, [e.offsetX, e.offsetY]))) return; const exact = chart.convertFromPixel({ xAxisIndex: 0 }, e.offsetX), slack = Math.max(STEP, (S.view.end - S.view.start) / 100), t = S.hover && Math.abs(S.hover - exact) <= slack ? S.hover : S.result.start + Math.round((exact - S.result.start) / STEP) * STEP; if (t >= S.result.start && t < cutTime()) await askWhy(S.why && S.result.states.some((s) => s.key === S.why.state) ? S.why.state : S.result.states[0].key, t); }));
    }
    if (side) { applySide(side); if (!first) fire("mode"); } else { applyRef(market); S.page.showMode(); }
    fire("enter"); saveNote(); await run(); if (failed) throw failed;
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
    if (v === "\u0000save") { const name = await askBox("Save this chart layout", "Layout name"); if (name) { await api("/sandbox/layouts", { method: "PUT", body: { name: finance() ? `${name} (Finance)` : name, body: layoutBody() } }); await refreshLayouts(); } return; }
    if (v === "\u0000delete") { const name = await choiceBox("Delete a layout", "Pick the layout to delete.", S.layouts.filter((l) => (l.body.mode || "ops") === S.mode).map((l) => l.name)); if (name) { await api(`/sandbox/layouts?name=${encodeURIComponent(name)}`, { method: "DELETE" }); await refreshLayouts(); } return; }
    useLayout(structuredClone(S.layouts.find((l) => l.name === v).body)); adoptSeries(); await loadRaw(); draw(); renderAxes(); remember(); fire("ran");
  }));
  $("sel-csv").addEventListener("change", (e) => { if (e.target.value) csv(e.target.value); e.target.value = ""; });
  $("btn-full").addEventListener("click", () => { if (document.fullscreenElement) document.exitFullscreen(); else document.querySelector(".left").requestFullscreen(); });
  $("btn-play").addEventListener("click", playReplay);
  $("btn-stop").addEventListener("click", () => { stopReplay(); setRange("7d"); renderLeft(); });
  $("btn-back").addEventListener("click", () => { pauseReplay(); moveReplay(S.cut - 1); }); $("btn-next").addEventListener("click", () => { pauseReplay(); moveReplay(S.cut + 1); });
  $("replay-at").addEventListener("input", (e) => { pauseReplay(); moveReplay(Number(e.target.value)); });
  $("sel-speed").addEventListener("change", () => { if (S.playing) { pauseReplay(); playReplay(); } });
  $("btn-save").addEventListener("click", guard(save));
  $("btn-new").addEventListener("click", guard(async () => { if (changed() && !(await confirmBox("Start a new calculation?", "Your unsaved changes will be lost."))) return; S.calc = null; S.savedSource = ""; S.params = {}; S.why = S.compare = S.fleet = null; freshLayout(); $("calc-name").value = ""; editor.setValue(finance() ? FINANCE_STARTER : '# Write a calculation, or add one from the formula library.\n\nDP = TP - CP\n\noutput("DP", DP, unit="psi")\n'); editor.clearHistory(); showRight("code"); saveNote(); await run(); }));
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

  const WB = { reloadTags, box, S, $, h, fill, api, guard, num, when, clock, hours, bars, span, inBars, finance, seriesPath, thisWell, home, setMode, css, palette, isDark, banner, remember, hooks, STEP, labelOf, dataOf, colorOf, addSeries, dropEmptyAxes, adoptSeries, loadRaw, draw: () => draw(), run, runSoon, drawn, spanAt, cutTime, inView, asSpans, tint, matches, setWell: (w) => setWell(w), setRange, moveReplay, renderReplay, renderLibrary, rebuildLibrary: () => { libraryBuilt = false; if (S.rightTab === "library") renderLibrary(); }, showRight, insertCode, hint, confirmBox, calcView, renderAxes, editor: () => editor, chart: () => chart, rows: () => rows, sizePanels: () => { if (editor) editor.refresh(); if (chart) chart.resize(); } };
  for (const part of window.FDS_PARTS || []) part(WB);
  S.theme = recall().theme || "auto"; applyTheme();
  let old = null; try { old = JSON.parse(sessionStorage.getItem("fds-session")); } catch { old = null; }
  if (!window.echarts) banner("The chart library could not load. Check your internet connection and refresh.", true);
  else if (old && old.token) { S.token = old.token; S.company = old.company || "000"; guard(enter)(); } else { $("auth").hidden = false; }
})();
