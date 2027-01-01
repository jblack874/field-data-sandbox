"use strict";
/* The streams list, the formula dropdown on each stream, and the formulas put on streams.
   The server runs every formula. This file asks for results, keeps them, and describes the chart rows. */
(window.FDS_PARTS = window.FDS_PARTS || []).push((WB) => {
  const { S, $, h, fill, api, guard, num, STEP, hooks, matches, inBars, finance } = WB;
  const P_ = S.page;
  const GROUPS = { MTR: "Sales meter", POC: "Rodlift controller", CMP: "Compressor", STK: "Stocks, closing price", CALC: "Calculated", TST: "Beta test bench" };
  const LIBRARIES = ["Default", "Beta", "Mine"];
  const SPANS = ["15m", "30m", "1h", "2h", "3h", "6h", "12h", "24h", "48h", "72h", "7d", "15d", "30d"];
  const done = new Map(); // applied formula id -> { key, pending | error | out, parameters }
  const view = { q: "", onlyOn: false, open: null };
  let bench = {};

  const formula = (id) => S.formulas.find((f) => f.id === id);
  const library = (f) => f.library || "Default";
  /** Can go on any single stream. The server says so once it sends one_stream; until then it is worked out from the inputs. */
  const oneStream = (f) => (typeof f.one_stream === "boolean" ? f.one_stream : f.choices.includes("X") && !f.choices.some((c) => ["Y", "B", "G"].includes(c)) && !f.inputs.length);
  /** Needs a second stream: the code has an X = line and a Y = line, and names no other input. */
  const twoStream = (f) => !oneStream(f) && f.choices.includes("X") && f.choices.includes("Y") && !f.choices.some((c) => ["B", "G"].includes(c)) && !f.inputs.length;
  const drawable = (f) => oneStream(f) || twoStream(f);
  const contract2 = () => S.formulas.some((f) => f.library && !f.local);
  const titleOf = (stream) => (S.tagByName[stream] || {}).title || stream;
  const key = (stream) => `tag:${stream}`;
  const colorFor = (stream) => (S.series[key(stream)] ? WB.colorOf(S.series[key(stream)]) : WB.css("--accent"));
  const isOn = (stream) => Boolean(S.series[key(stream)] && S.series[key(stream)].visible);
  const end = () => S.cut ?? S.result.count;
  const fileDays = () => (S.result.count * STEP) / 86400000;

  // ---------------------------------------------------------------- streams on and off

  async function setStream(stream, on) {
    const began = performance.now(), k = key(stream);
    if (on) {
      S.hiddenAuto = S.hiddenAuto.filter((x) => x !== k);
      WB.addSeries(k, S.tagByName[stream].unit); S.series[k].auto = false;
      await WB.loadRaw();
    } else {
      delete S.series[k]; if (!S.hiddenAuto.includes(k)) S.hiddenAuto.push(k);
      WB.dropEmptyAxes();
    }
    WB.draw(); WB.renderAxes(); WB.remember();
    requestAnimationFrame(() => { S.page.lastSwitch = { stream, on, milliseconds: performance.now() - began }; });
  }

  /** Every stream of the well, fetched once in the background so later switches draw at once. */
  async function preload() {
    const well = S.well, all = S.ref.tags.map((t) => t.names[0]).filter((n) => !S.raw[n]);
    for (let i = 0; i < all.length; i += 30) {
      const got = await api(WB.seriesPath(all.slice(i, i + 30)));
      if (S.well !== well) return;
      if (S.rawWell !== well) { S.raw = {}; S.rawWell = well; }
      for (const [n, v] of Object.entries(got.series)) if (!S.raw[n]) S.raw[n] = v;
    }
  }

  /** One word per reading for each stream. Uses signal_status when the server has it, and the same rules in today's language when it does not. */
  async function loadSignals() {
    const well = S.well, direct = Boolean(S.fnByName.signal_status), found = {};
    // A planned stop is expected. A compressor trip is not, so a compressor that is down stays LIVE here and keeps its own shutdown code.
    // A machine that is off holds steady at zero. That is not a frozen sensor, so FROZEN needs the equipment to say it is running.
    const running = { MTR: 'FLOW == "FLOWING"', POC: 'WELL == "PUMPING"', CMP: 'UNIT == "RUNNING"' };
    const planned = { MTR: 'FLOW == "SHUT_IN"', POC: 'WELL == "IDLE"' };
    for (let i = 0; i < S.ref.tags.length; i += 30) {
      const tags = S.ref.tags.slice(i, i + 30), lines = tags.flatMap((t) => {
        const n = t.names[0], down = planned[t.type] ? `coalesce(${planned[t.type]}, False)` : "False", slow = n === "VY"; // yesterday's volume only changes once a day
        if (direct) return [`S_${n} = signal_status(${n}, ${t.type === "TST" ? (n === "BT_SHUT_IN" ? 'BT_STATUS == "SHUT IN"' : "False") : down}${slow ? ', frozen="30h"' : ""}${running[t.type] ? `, running=${running[t.type]}` : ""})`, `output("${n}", S_${n})`];
        const frozen = t.kind === "num" ? `coalesce(consecutive_count(delta(${n}, "15m") == 0) >= ${slow ? 120 : 12}${running[t.type] ? ` AND ${running[t.type]}` : ""}, False)` : "False";
        return [`S_${n} = state(name="${n}", rules=[("EXPECTED_DOWN", ${down}), ("NO_SIGNAL", is_stale(${n}, "45m")), ("BRIEF_GAP", is_missing(${n})), ("FROZEN", ${frozen}), ("LIVE", True)])`, `output("${n}", S_${n}, type="state")`];
      });
      const got = await api("/sandbox/calculations/preview", { method: "POST", body: { source: lines.join("\n"), params: {}, name: "signals", well } });
      if (S.well !== well) return;
      if (!got.ok) { console.warn("Signal status is not available:", got.errors); S.page.signalError = got.errors[0].message; return; }
      for (const s of got.states) found[s.key] = s;
      for (const o of got.outputs) if (!found[o.name]) found[o.name] = WB.asSpans(o.values, o.name, "#22C55E");
    }
    S.signals = found;
  }
  const wordAt = (stream, t) => { const s = S.signals && S.signals[stream]; if (!s) return null; const i = WB.spanAt(s, t); return i < 0 ? null : s.intervals[i].state; };

  // ---------------------------------------------------------------- formulas on streams

  function codeOf(item) {
    const f = formula(item.fid); if (!f) return "";
    let code = f.code.replace(/^X\s*=.*$/m, `X = ${item.stream}`);
    if (item.second) code = code.replace(/^Y\s*=.*$/m, `Y = ${item.second}`);
    if (Object.keys(item.windows || {}).length) code = code.replace(/"(\d+(?:m|h|d))"/g, (all, w) => (item.windows[w] ? `"${item.windows[w]}"` : all));
    return code;
  }
  const windowsOf = (f) => [...new Set([...f.code.matchAll(/"(\d+(?:m|h|d))"/g)].map((m) => m[1]))];
  const keyOf = (item) => JSON.stringify([item.fid, item.stream, item.second || null, item.params, item.windows, S.well, (formula(item.fid) || {}).code]);

  // ---------------------------------------------------------------- limits that start from the stream's own normal

  /** The library formulas whose limits are flat numbers, and where each limit starts: normal plus this many SD. The clearing limit of 167 and 168 sits at 2, as in Pressure watch. */
  const FROM_NORMAL = { 161: { high: 3 }, 162: { low: -3 }, 163: { low: -3, high: 3 }, 164: { low: -3, high: 3 }, 165: { high: 3 }, 166: { low: -3 }, 167: { high: 3, low: 2 }, 168: { low: -3, high: -2 }, 177: { change: 3 } };
  /** Normal and SD from the 7 days of readings before a slot, the way distance() works them out on the server: the middle value, and half the spread of the middle 68%. */
  function normalOf(values, before) {
    const known = values.slice(Math.max(0, before - 1 - 672), Math.max(0, before - 1)).filter((v) => typeof v === "number").sort((p, q) => p - q); if (known.length < 20) return null;
    const q = (p) => { const at = p * (known.length - 1), i = Math.floor(at); return known[i] + (at - i) * ((known[i + 1] ?? known[i]) - known[i]); }, sd = (q(0.84) - q(0.16)) / 2;
    return { middle: q(0.5), sd: sd > 1e-12 ? sd : 0, count: known.length };
  }
  const tidy = (v, sd) => +v.toFixed(Math.min(8, Math.max(0, 1 - Math.floor(Math.log10(sd)))));
  const labelsOf = (f) => [...f.code.matchAll(/parameter\("([^"]+)"/g)].map((m) => m[1]);
  /** Starting limits for a formula on a stream of this well, or null when the stream has too few readings or never moves. */
  function limitsFor(f, stream) {
    const plan = FROM_NORMAL[f.id]; if (!plan) return null;
    let values = (S.raw[stream] || {}).values;
    if (plan.change) { const a = S.raw.TP, b = S.raw.CP; if (!a || !b) return null; const dp = a.values.map((v, i) => (v === null || b.values[i] === null ? null : v - b.values[i])); values = dp.map((v, i) => (i < 4 || v === null || dp[i - 4] === null ? null : v - dp[i - 4])); }
    const got = values && normalOf(values, end()); if (!got || !got.sd) return null;
    const params = {};
    for (const label of labelsOf(f)) { const n = plan.change ? plan.change : /^low/i.test(label) ? plan.low : plan.high; params[label] = tidy((plan.change ? Math.abs(got.middle) : got.middle) + n * got.sd, got.sd); }
    return { ...got, params };
  }
  /** Limits nobody has edited follow the well. An edited limit stays as typed. */
  async function startLimits(item, f) {
    if (!f || !FROM_NORMAL[f.id]) return;
    if (item.own === undefined) item.own = !Object.keys(item.params).length; // put on before limits started this way
    if (!item.own || item.ownWell === S.well) return;
    await haveReadings([item.stream]); const got = limitsFor(f, item.stream); item.params = got ? got.params : {}; item.ownWell = got ? S.well : null; item.normal = got && { middle: got.middle, sd: got.sd }; WB.remember();
  }
  /** Readings of this well for the named streams, fetched if the page does not hold them yet. */
  async function haveReadings(names) {
    const well = S.well; if (S.rawWell === well && names.every((n) => S.raw[n])) return;
    const got = await api(WB.seriesPath(names)); if (S.well !== well) return;
    if (S.rawWell !== well) { S.raw = {}; S.rawWell = well; }
    Object.assign(S.raw, got.series);
  }
  /** On Finance the library's X = TP becomes the stock that is switched on, or the first one. Y becomes the next.
      Stocks switched on by hand come before ones a calculation put on the chart. */
  function onPrices(code) {
    if (!finance()) return code;
    const all = S.ref.tags.filter((t) => t.type === "STK").map((t) => t.names[0]), on = Object.keys(S.series).map((k) => k.slice(4)).filter((n) => all.includes(n) && isOn(n));
    const [x, y] = [...new Set([...on.filter((n) => !S.series[key(n)].auto), ...on, ...all])];
    return code.replace(/^X\s*=.*$/m, `X = ${x}  # change ${x} to any stock`).replace(/^Y\s*=.*$/m, `Y = ${y}  # change ${y} to any stock`);
  }
  /** The library's code for the code panel, with the starting limits written in. The library itself is not changed. */
  async function startCode(f) {
    f = { ...f, code: onPrices(f.code) }; if (!FROM_NORMAL[f.id]) return f.code;
    const stream = (f.code.match(/^X\s*=\s*(\w+)/m) || [])[1] || WB.home(), need = FROM_NORMAL[f.id].change ? ["TP", "CP"] : [stream];
    await haveReadings(need); return withStart(f.code, f, stream);
  }
  function withStart(code, f, stream) {
    const got = limitsFor(f, stream); if (!got) return code;
    return code.replace(/parameter\("([^"]+)", [-\d.]+/g, (all, label) => (label in got.params ? `parameter("${label}", ${got.params[label]}` : all));
  }

  async function runItem(item) {
    await startLimits(item, formula(item.fid));
    const k = keyOf(item), f = formula(item.fid), had = done.get(item.id);
    if (had && had.key === k && !had.error) return;
    if (!f) { done.set(item.id, { key: k, error: "This formula is no longer in the library." }); return; }
    done.set(item.id, { key: k, pending: true });
    let got = null;
    try {
      if (contract2() && !f.local && !item.second && !Object.keys(item.windows || {}).length) {
        got = await api(`/sandbox/formulas/${encodeURIComponent(f.id)}/apply`, { method: "POST", body: { stream: item.stream, well: S.well, params: item.params } }).catch((e) => { if (e.status === 404 || e.status === 405) return null; throw e; });
      }
      if (!got) got = await api("/sandbox/calculations/preview", { method: "POST", body: { source: codeOf(item), params: item.params, name: f.name.slice(0, 80), well: S.well } });
    } catch (e) { if (e.name === "AbortError") throw e; got = { ok: false, errors: [{ message: e.message }] }; }
    if ((done.get(item.id) || {}).key !== k) return; // the stream, well or settings changed while it ran
    if (!got.ok) { done.set(item.id, { key: k, error: [got.errors[0].message, got.errors[0].hint].filter(Boolean).join(" ") }); return; }
    const out = got.outputs[0], state = out && got.states.find((s) => s.key === out.name);
    done.set(item.id, { key: k, out, state, parameters: got.parameters, code: got.code || codeOf(item) });
  }
  async function runAll(items = S.applied.filter((i) => i.on)) {
    await Promise.all(items.map((i) => runItem(i).then(() => WB.draw())));
    WB.draw();
  }

  async function apply(fid, stream, second) {
    const f = formula(fid), began = performance.now();
    S.recent = [fid, ...S.recent.filter((x) => x !== fid)].slice(0, 20);
    if (!isOn(stream)) await setStream(stream, true);
    const item = { id: `a${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`, fid, stream, ...(second ? { second } : {}), on: true, params: {}, windows: {} };
    S.applied.push(item); WB.remember();
    await runItem(item); WB.draw();
    S.page.lastFormula = { formula: f.name, stream, milliseconds: performance.now() - began };
    return item;
  }
  /** A Beta formula opened with no stream chosen draws on the stream and well it was made to be seen on. */
  async function open(fid, stream) {
    const f = formula(fid); let to = stream;
    if (!to && f.preload && !finance()) {
      to = f.preload.stream;
      if (!S.tagByName[to]) throw new Error(`${f.name} opens on ${to}, and this server has no stream called ${to}.`);
      if (f.preload.well && f.preload.well !== S.well) await WB.setWell(f.preload.well);
    }
    if (!to) throw new Error("Pick a stream first.");
    to = S.tagByName[to].names[0]; if (!twoStream(f)) return apply(fid, to);
    const second = await S.page.askSecond(f, to); return second ? apply(fid, to, second) : null;
  }

  const days = (x) => finance() ? WB.bars(x * 96) : `${+x.toFixed(1)} day${+x.toFixed(1) === 1 ? "" : "s"}`;
  const span = (hoursBack) => (finance() ? WB.bars(hoursBack * 4) : hoursBack >= 48 ? days(hoursBack / 24) : `${+hoursBack.toFixed(1)} hours`);
  function blankWhy(out, stream, f) {
    const [a, b] = WB.inView(), raw = S.raw[stream], v = out.values;
    for (let i = a; i < b; i++) if (v[i] !== null) return "";
    const first = v.findIndex((x) => x !== null), need = out.lookbackHours;
    if (first < 0 || first >= end()) {
      if (need / 24 > fileDays()) return `Needs ${span(need)} of history. This file has ${days(fileDays())}.`;
      if (raw && raw.values.every((x) => x === null)) return `${titleOf(stream)} has no readings on this well.`;
      if (first >= 0) return `Needs ${span(need)} of history. The replay has not reached that yet.`;
      if (raw && raw.kind === "num" && new Set(raw.values.filter((x) => x !== null)).size === 1) return `${titleOf(stream)} never changes in this file, so there is nothing to measure.`;
      return f && f.tip && f.tip.history ? inBars(f.tip.history) : "No result: every reading came out missing. Hover the formula name for what it needs.";
    }
    if (first >= b) return `Needs ${span(need)} of history first. It starts at ${WB.when(S.result.start + first * STEP)}.`;
    return "No result in this stretch: readings are missing here.";
  }

  function rowOf(item) {
    const f = formula(item.fid), got = done.get(item.id), base = { id: item.id, formula: true, streams: [item.stream], color: colorFor(item.stream), library: f ? library(f) : "", title: `${f ? f.name : item.fid} on ${titleOf(item.stream)}${item.second ? ` with ${titleOf(item.second)}` : ""}` };
    if (!got || got.pending) return { ...base, type: "num", message: "Working…" };
    if (got.error) return { ...base, type: "num", message: got.error };
    return { ...base, ...shape(got, item.stream, f) };
  }
  function shape(got, stream, f) {
    const { out, state } = got, color = colorFor(stream);
    if (!out) return { type: "num", message: "This formula publishes nothing." };
    const message = blankWhy(out, stream, f);
    if (out.kind === "num") return { type: "num", unit: out.unit, values: out.values, message };
    return { type: "strip", state: message ? null : state || (got.spans && got.spanColor === color ? got.spans : (got.spanColor = color, got.spans = WB.asSpans(out.values, out.name, color))), message };
  }
  S.page.rowsFor = (stream) => S.applied.filter((i) => i.on && i.stream === stream).map(rowOf).concat(S.page.draftRow && S.page.draftStream() === stream ? S.page.draftRow() : []);
  S.page.otherRows = (shown) => S.applied.filter((i) => i.on && !shown.has(i.stream)).map(rowOf).concat(S.page.draftRow && !shown.has(S.page.draftStream()) ? S.page.draftRow() : []);
  S.page.hoverRows = (i, t) => {
    const out = [];
    for (const [k, s] of Object.entries(S.series)) { const raw = S.raw[k.slice(4)]; if (k.startsWith("tag:") && s.visible && raw && raw.kind !== "num") out.push({ name: titleOf(k.slice(4)), value: num(raw.values[i]), color: WB.colorOf(s) }); }
    for (const r of WB.rows()) if (r.formula && (r.values || r.state)) {
      const at = r.state ? WB.spanAt(r.state, t) : -1;
      out.push({ name: `ƒ ${r.title}`, value: r.values ? num(r.values[i], r.unit) : at < 0 ? "missing" : r.state.intervals[at].state, color: r.color });
    }
    for (const k of Object.keys(S.series)) if (k.startsWith("tag:") && S.series[k].visible) { const w = wordAt(k.slice(4), t); if (w && w !== "LIVE") out.push({ name: `${titleOf(k.slice(4))} signal`, value: WORDS[w] ? WORDS[w][0] : w, color: "" }); }
    return out;
  };
  S.page.csvColumns = () => S.applied.filter((i) => i.on && done.get(i.id) && done.get(i.id).out).map((i) => { const o = done.get(i.id).out; return [`${formula(i.fid).name} on ${titleOf(i.stream)}${i.second ? ` with ${titleOf(i.second)}` : ""}`, o.unit, o.values]; });

  // ---------------------------------------------------------------- small pictures

  const NS = "http://www.w3.org/2000/svg";
  /** A small line. Short enough that every reading still gets its own point; long ones keep the lowest and highest in each step. */
  function spark(values, color, width = 62, height = 18) {
    const svg = document.createElementNS(NS, "svg"); svg.setAttribute("viewBox", `0 0 ${width} ${height}`); svg.setAttribute("width", width); svg.setAttribute("height", height); svg.setAttribute("class", "spark"); svg.setAttribute("aria-hidden", "true");
    const n = values.length, x = (i) => (n < 2 ? 0 : (i / (n - 1)) * (width - 2) + 1);
    if (values.some((v) => typeof v === "string" || typeof v === "boolean")) {
      const usual = WB.asSpans(values, "", color);
      for (const s of usual.intervals) { const a = (s.start - S.result.start) / STEP, b = (s.end - S.result.start) / STEP, r = document.createElementNS(NS, "rect"); r.setAttribute("x", (a / n) * width); r.setAttribute("width", Math.max(0.8, ((b - a) / n) * width)); r.setAttribute("y", height / 2 - 4); r.setAttribute("height", 8); r.setAttribute("fill", s.state === "missing" ? "none" : usual.colors[s.state]); svg.append(r); }
      return svg;
    }
    const known = values.filter((v) => v !== null); if (!known.length) return svg;
    let low = Infinity, high = -Infinity; for (const v of known) { if (v < low) low = v; if (v > high) high = v; }
    const y = (v) => (high === low ? height / 2 : height - 2 - ((v - low) / (high - low)) * (height - 4)), wide = n > width * 3;
    let d = "", pen = false;
    if (wide) {
      const per = n / width;
      for (let c = 0; c < width; c++) { let a = Infinity, b = -Infinity; for (let i = Math.floor(c * per); i < Math.min(n, Math.ceil((c + 1) * per)); i++) { const v = values[i]; if (v === null) continue; if (v < a) a = v; if (v > b) b = v; } if (a === Infinity) { pen = false; continue; } d += `${pen ? "L" : "M"}${c},${y(a).toFixed(1)}L${c},${y(b).toFixed(1)}`; pen = true; }
    } else values.forEach((v, i) => { if (v === null) { pen = false; return; } d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`; if (!pen && (i + 1 >= n || values[i + 1] === null)) d += "h.8"; pen = true; });
    const path = document.createElementNS(NS, "path"); path.setAttribute("d", d); path.setAttribute("fill", "none"); path.setAttribute("stroke", color); path.setAttribute("stroke-width", 1.3); svg.append(path);
    return svg;
  }

  const WORDS = {
    LIVE: ["Live", "Readings are arriving and changing."],
    BRIEF_GAP: ["Brief gap", "Missing for 45 minutes or less. The last state is held and timers pause."],
    NO_SIGNAL: ["No signal", "Missing for more than 45 minutes."],
    EXPECTED_DOWN: ["Expected down", "The equipment says it is shut in or idle, so a quiet stream is normal."],
    FROZEN: ["Frozen", "Readings keep arriving but the value has not changed for 3 hours. Check the sensor, and distrust every result from this stream."],
  };
  const dot = (word, tip) => h("span", { cls: `sig sig-${word || "none"}`, "data-tip": tip ? `signal:${word}` : null, role: "img", "aria-label": `Signal: ${word ? (WORDS[word] || [word])[0] : "not known yet"}` });

  // ---------------------------------------------------------------- the list

  const toggle = (on, label, color, act, focus) => h("button", { type: "button", cls: "switch", role: "switch", "aria-checked": String(on), "aria-label": label, style: { "--c": color }, "data-focus": focus, onclick: act }, h("span", {}));
  const beta = (f) => (f && library(f) === "Beta" ? h("span", { cls: "beta" }, "Beta") : f && library(f) === "Mine" ? h("span", { cls: "beta mine" }, "Mine") : "");
  const device = (type) => { const w = WB.thisWell(); return type === "STK" ? "" : w && w.devices[type] ? w.devices[type] : type === "TST" ? 90001 : ""; };

  let signature = "";
  function render(force) {
    const host = $("streams"); if (!S.result || !S.ref) return;
    $("app").classList.toggle("no-streams", !S.streamsOpen); $("btn-streams").setAttribute("aria-pressed", String(S.streamsOpen));
    if (!S.streamsOpen) return;
    const now = JSON.stringify([S.ref.tags.map((t) => t.names[0]).join(), S.mode, S.well, S.cut, S.result.count, view, S.calcOn, S.theme, S.isDark, Object.entries(S.series).map(([k, s]) => [k, s.visible, s.slot, s.color]), S.applied, [...done].map(([k, d]) => [k, d.key, d.pending, d.error]), Object.keys(S.raw).length, Boolean(S.signals), Object.keys(bench).length]);
    if (now === signature && !force) return;
    const active = document.activeElement, editing = host.contains(active) && active.matches("input[type=number], select");
    if (editing && !force) return;
    signature = now; const focus = host.contains(active) ? active.getAttribute("data-focus") : null;
    const list = $("streams-list"), top = list.scrollTop, n = end(), t = WB.cutTime() - STEP;
    const calcs = S.result.outputs.length || S.result.states.length;
    fill(list,
      h("div", { cls: "stream calc" }, toggle(S.calcOn, "Show the calculation from the code panel", WB.css("--accent"), guard(async () => { S.calcOn = !S.calcOn; WB.adoptSeries(); await WB.loadRaw(); WB.draw(); WB.renderAxes(); WB.remember(); }), "calc"),
        h("span", { cls: "name" }, "Calculation in the code panel"), h("button", { type: "button", cls: "link small", "data-focus": "calc-open", onclick: () => S.page.showPanel("code") }, calcs ? "Open code" : "No results")),
      Object.entries(GROUPS).map(([type, title]) => {
        const all = S.ref.tags.filter((x) => x.type === type); if (!all.length) return "";
        const shown = all.filter((x) => (!view.onlyOn || isOn(x.names[0]) || S.applied.some((a) => a.stream === x.names[0])) && matches(view.q, [x.title, x.unit, title, ...x.names].join(" ")));
        if (!shown.length) return "";
        return [h("h3", {}, title, h("span", {}, ` ${device(type)}`), h("span", { cls: "count" }, `${all.filter((x) => isOn(x.names[0])).length} of ${all.length} on`)), shown.map((x) => streamRow(x, n, t))];
      }));
    if (!list.querySelector("h3")) list.append(h("p", { cls: "note empty" }, view.onlyOn && !view.q ? "No streams are on. Turn off “Only what's on” to see them all." : "No stream matches that search."));
    if (list.scrollTop !== top) list.scrollTop = top; P_.listDrawnAt = performance.now();
    if (focus) { const el = list.querySelector(`[data-focus="${CSS.escape(focus)}"]`); if (el) el.focus({ preventScroll: true }); }
  }

  function streamRow(x, n, t) {
    const name = x.names[0], on = isOn(name), raw = S.raw[name], word = wordAt(name, t), color = on ? colorFor(name) : WB.css("--muted"), mine = S.applied.filter((a) => a.stream === name);
    let latest = null, at = -1; if (raw) for (let i = n - 1; i >= 0; i--) if (raw.values[i] !== null) { latest = raw.values[i]; at = i; break; }
    const old = at >= 0 && at < n - 1, text = !raw ? "…" : at < 0 ? "no readings" : typeof latest === "number" ? num(latest) : typeof latest === "boolean" ? (latest ? "On" : "Off") : String(latest).replace(/_/g, " ").toLowerCase();
    return [h("div", { cls: `stream${on ? " on" : ""}${x.type === "CALC" ? " calc-row" : ""}` },
      toggle(on, `Draw ${x.title}`, color, guard(() => setStream(name, !on)), `s:${name}`),
      h("span", { cls: "name", "data-tip": `stream:${name}`, tabindex: 0, "data-focus": `n:${name}` }, x.title),
      raw ? spark(raw.values.slice(Math.max(0, n - 96), n), color, 40, 18) : h("span", {}),
      h("span", { cls: `value${old ? " old" : ""}`, title: old ? `Last reading ${WB.when(S.result.start + at * STEP)}` : "" }, text, x.unit && at >= 0 ? h("small", {}, ` ${x.unit}`) : ""),
      dot(word, true),
      h("button", { type: "button", cls: "fx", "aria-label": `Put a formula on ${x.title}`, "aria-haspopup": "dialog", "data-focus": `f:${name}`, onclick: (e) => menu(e.currentTarget, name) }, "ƒ")),
    word && word !== "LIVE" ? h("p", { cls: `sig-note sig-note-${word}` }, word === "FROZEN" ? "Frozen: check the sensor" : (WORDS[word] || [word])[0], old ? `, last reading ${WB.when(S.result.start + at * STEP).slice(5)}` : "") : "",
    x.type === "CALC" && !x.built_in ? h("p", { cls: "calc-tools" }, h("button", { type: "button", cls: "link small", "aria-label": `Edit ${name}`, "data-focus": `ce:${name}`, onclick: guard(() => S.page.editStream(x)) }, "Edit"), h("button", { type: "button", cls: "link small", "aria-label": `Delete ${name}`, "data-focus": `cd:${name}`, onclick: () => S.page.deleteStream(name) }, "Delete")) : "",
    mine.map((a) => appliedRow(a, n))];
  }

  function appliedRow(a, n) {
    const f = formula(a.fid), got = done.get(a.id), name = f ? f.name : a.fid, out = got && got.out, v = out ? out.values[n - 1] : null, openNow = view.open === a.id;
    const blank = out && out.values.every((x) => x === null);
    return h("div", { cls: `applied${a.on ? " on" : ""}` }, h("div", { cls: "line" },
      toggle(a.on, `Draw ${name} on ${titleOf(a.stream)}`, colorFor(a.stream), guard(async () => { a.on = !a.on; WB.remember(); WB.draw(); if (a.on) { await runItem(a); WB.draw(); } }), `a:${a.id}`),
      h("span", { cls: "name", "data-tip": `formula:${a.fid}:${a.stream}`, tabindex: 0, "data-focus": `an:${a.id}` }, a.second ? `${name}, ${titleOf(a.second)}` : name), beta(f),
      h("span", { cls: "value" }, !got || got.pending ? "…" : got.error ? "error" : blank ? "blank" : v === true ? "true" : v === false ? "false" : num(v, out.unit)),
      h("button", { type: "button", cls: "icon", "aria-label": `Settings for ${name}`, "aria-expanded": String(openNow), "data-focus": `as:${a.id}`, onclick: () => { view.open = openNow ? null : a.id; render(true); } }, "⚙"),
      h("button", { type: "button", cls: "icon", "aria-label": `Remove ${name} from ${titleOf(a.stream)}`, "data-focus": `ax:${a.id}`, onclick: () => { S.applied = S.applied.filter((x) => x !== a); done.delete(a.id); WB.remember(); WB.draw(); } }, "×")),
    got && got.error ? h("p", { cls: "sig-note bad" }, got.error) : blank ? h("p", { cls: "sig-note" }, blankWhy(out, a.stream, f)) : "",
    openNow && f ? settings(a, f, got) : "");
  }

  function settings(a, f, got) {
    const again = guard(async () => { WB.remember(); await runItem(a); WB.draw(); render(true); });
    const ps = (got && got.parameters) || [], low = ps.find((p) => /^low/i.test(p.label)), high = ps.find((p) => /^high/i.test(p.label)), raw = S.raw[a.stream], windows = windowsOf(f);
    let fit = "";
    const own = limitsFor(f, a.stream), from = FROM_NORMAL[f.id], sign = (n) => `${n > 0 ? "+" : "−"} ${Math.abs(n)} SD`;
    if (own) {
      const has = ps.length && ps.every((p) => p.value === own.params[p.label]), n = a.own && a.normal ? a.normal : own;
      fit = h("p", { cls: "note" }, a.own ? `Started from this stream's own last ${WB.span("7d")}: normal ${num(n.middle)}, 1 SD ${num(n.sd)}. ` : `Edited. This stream's normal is ${num(own.middle)} and 1 SD is ${num(own.sd)}. `, labelsOf(f).map((l) => `${l}: normal ${sign(/^low/i.test(l) ? from.low : from.high)}.`).join(" "), " ",
        has ? "" : h("button", { type: "button", cls: "link small", onclick: () => { a.own = true; a.ownWell = null; again(); } }, `Use ${Object.values(own.params).map((v) => num(v)).join(" and ")}`));
    } else if (from) fit = h("p", { cls: "note" }, `${titleOf(a.stream)} has too few readings, or never changes, so there is no normal to start from. Set the limits by hand.`);
    else if (raw && raw.kind === "num" && (low || high)) {
      const known = raw.values.filter((v) => v !== null).sort((p, q) => p - q), q = (x) => +known[Math.floor(x * (known.length - 1))].toPrecision(4);
      if (known.length && (low || high) && ((high && high.value > known[known.length - 1]) || (high && high.value < known[0]) || (low && low.value < known[0]) || (low && low.value > known[known.length - 1]))) {
        fit = h("p", { cls: "note" }, `This stream runs from ${num(known[0])} to ${num(known[known.length - 1])}, so these limits may never be crossed. `,
          h("button", { type: "button", cls: "link small", onclick: () => { if (low) a.params[low.label] = q(0.05); if (high) a.params[high.label] = q(0.95); again(); } }, `Try ${low ? num(q(0.05)) : ""}${low && high ? " to " : ""}${high ? num(q(0.95)) : ""}`));
      }
    }
    const other = a.second ? h("label", {}, "Second stream (Y)", h("select", { onchange: (e) => { a.second = e.target.value; again(); } }, S.ref.tags.filter((t) => t.kind === "num" && t.names[0] !== a.stream).map((t) => h("option", { value: t.names[0], selected: t.names[0] === a.second }, t.title)))) : "";
    return h("div", { cls: "settings" }, other,
      ps.map((p) => h("label", {}, p.label, h("input", { type: "number", step: "any", value: p.value, min: p.min, max: p.max, onchange: (e) => { const v = e.target.valueAsNumber; if (Number.isNaN(v) || v === p.default) delete a.params[p.label]; else a.params[p.label] = v; if (FROM_NORMAL[f.id]) a.own = false; again(); } }), p.unit || "")),
      windows.map((w, i) => h("label", {}, windows.length > 1 ? `Time span ${i + 1}` : "Time span", h("select", { onchange: (e) => { a.windows = { ...a.windows }; if (e.target.value === w) delete a.windows[w]; else a.windows[w] = e.target.value; again(); } },
        [...new Set([w, ...SPANS])].sort((p, q) => SPANS.indexOf(p) - SPANS.indexOf(q)).map((o) => h("option", { value: o, selected: (a.windows[w] || w) === o }, `${WB.span(o)}${o === w ? " (as written)" : ""}`))))),
      !a.second && !ps.length && !windows.length ? h("p", { cls: "note" }, "This formula has nothing to set.") : "", fit,
      h("button", { type: "button", cls: "secondary chip", onclick: guard(() => S.page.openInBuilder(a)) }, "Open in builder"),
      S.page.canSave() ? h("button", { type: "button", cls: "secondary chip", onclick: () => S.page.saveItem(a) }, "Save as stream") : "");
  }

  // ---------------------------------------------------------------- the formula dropdown

  let pop = null;
  function closeMenu(back) { if (!pop) return; const p = pop; pop = null; p.el.remove(); S.page.hideTip(); if (back && p.anchor.isConnected) p.anchor.focus(); else if (back) { const el = document.querySelector(`[data-focus="${CSS.escape(p.anchor.getAttribute("data-focus") || "")}"]`); if (el) el.focus(); } }
  /** Streams of words or true/false only take formulas whose every use of X accepts any stream. */
  function accepts(f, kind) {
    if (kind === "num") return true;
    let text = f.formula;
    for (const name of f.functions) { const d = S.fnByName[name], p = d && d.params[0]; if (p && (p.kind ? p.kind === "any" : p.type === "any stream")) text = text.replace(new RegExp(`\\b${name}\\(X\\b`, "g"), `${name}(_`); }
    return !/\bX\b/.test(text);
  }
  function menu(anchor, stream) {
    const again = pop && pop.anchor === anchor; closeMenu(); if (again) return;
    const state = { lib: S.page.lastLibrary || "Default", q: "", stream };
    const list = h("div", { cls: "fx-list", role: "listbox", "aria-label": "Formulas" }), seg = h("div", { cls: "seg", role: "group", "aria-label": "Library" });
    const q = h("input", { type: "search", placeholder: "Search formulas", "aria-label": "Search formulas" });
    const draw = () => {
      fill(seg, LIBRARIES.map((l) => h("button", { type: "button", "aria-pressed": String(l === state.lib), onclick: () => { state.lib = S.page.lastLibrary = l; draw(); q.focus(); } }, `${l} ${S.formulas.filter((f) => library(f) === l && drawable(f) && P_.fits(f)).length}`)));
      const kind = state.stream ? S.tagByName[state.stream].kind : "num";
      const pool = S.formulas.filter((f) => library(f) === state.lib && drawable(f) && P_.fits(f) && accepts(f, kind) && matches(state.q, [f.id, f.name, f.description, f.formula, f.category].join(" ")));
      const used = new Set(), take = (fs) => fs.filter((f) => f && pool.includes(f) && !used.has(f.id) && used.add(f.id));
      const sections = [["Favorites", take(S.fav.map(formula))], ["Recently used", take(S.recent.slice(0, 5).map(formula))], ...[...new Set(pool.map((f) => f.category))].map((c) => [c, take(pool.filter((f) => f.category === c))])].filter(([, fs]) => fs.length);
      const empty = { Default: "No formula matches that search.", Beta: contract2() ? "No Beta formula matches that search." : "The Beta formulas come with the backend update, which is not on this server yet.", Mine: "Nothing here yet. Build a formula in the Builder and save it to your library." };
      fill(list, sections.length ? sections.map(([c, fs]) => [h("h4", {}, c), fs.map((f) => item(f))]) : h("p", { cls: "note empty" }, state.q && state.lib !== "Default" && S.formulas.some((f) => library(f) === state.lib) ? "No formula matches that search." : empty[state.lib],
        state.lib === "Mine" ? h("div", {}, h("button", { type: "button", cls: "secondary chip", onclick: () => { closeMenu(); S.page.openBuilder(state.stream); } }, "Open the builder")) : ""));
    };
    const pick = guard(async (f) => {
      if (!state.stream && (!f.preload || finance())) { choose.focus(); choose.classList.add("ask"); return; }
      const to = state.stream; closeMenu(true); await open(f.id, to);
    });
    const item = (f) => h("div", { cls: "fx-item" },
      h("button", { type: "button", cls: "star", "aria-label": `Favorite ${f.name}`, "aria-pressed": String(S.fav.includes(f.id)), onclick: () => { S.fav = S.fav.includes(f.id) ? S.fav.filter((x) => x !== f.id) : [...S.fav, f.id]; WB.remember(); const top = list.scrollTop; draw(); list.scrollTop = top; } }, "★"),
      h("button", { type: "button", cls: "pick-fx", role: "option", "data-fx": f.id, "data-tip": `formula:${f.id}:${state.stream || ""}`, onclick: () => pick(f) }, h("span", {}, f.name, " ", beta(f)), h("small", {}, inBars(f.description), finance() && f.windows && f.windows.length ? ` Looks back ${f.windows.map((w) => WB.span(w)).join(", ")}.` : "")),
      f.library === "Mine" ? [h("button", { type: "button", cls: "icon", "aria-label": `Edit ${f.name}`, onclick: guard(async () => { closeMenu(); await S.page.editMine(f); }) }, "✎"), h("button", { type: "button", cls: "icon", "aria-label": `Delete ${f.name}`, onclick: guard(async () => { if (await S.page.deleteMine(f)) draw(); }) }, "×")] : "",
      h("button", { type: "button", cls: "icon info", "aria-label": `About ${f.name}`, "data-tip-open": `formula:${f.id}:${state.stream || ""}` }, "i"));
    const choose = h("select", { "aria-label": "Stream to put it on", onchange: (e) => { state.stream = e.target.value || null; choose.classList.remove("ask"); draw(); } }, h("option", { value: "" }, "Pick a stream"), S.ref.tags.map((x) => h("option", { value: x.names[0] }, x.title)));
    q.addEventListener("input", () => { state.q = q.value; draw(); });
    const el = h("div", { cls: "fx-menu", role: "dialog", "aria-label": stream ? `Formulas for ${titleOf(stream)}` : "Formulas", onkeydown: (e) => {
      if (e.key === "Escape") { e.stopPropagation(); if (!S.page.hideTip(true)) closeMenu(true); return; }
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      const all = [...list.querySelectorAll(".pick-fx")], i = all.indexOf(document.activeElement); e.preventDefault();
      if (e.key === "ArrowUp" && i <= 0) q.focus(); else { const to = all[e.key === "ArrowDown" ? Math.min(all.length - 1, i + 1) : i - 1]; if (to) { to.focus(); to.scrollIntoView({ block: "nearest" }); } }
    } }, h("div", { cls: "fx-head" }, h("strong", {}, stream ? `Put a formula on ${titleOf(stream)}` : "Open a formula"), h("button", { type: "button", cls: "icon", "aria-label": "Close", onclick: () => closeMenu(true) }, "×")), stream ? "" : choose, seg, q, list);
    draw(); document.body.append(el); pop = { el, anchor };
    const a = anchor.getBoundingClientRect(), b = el.getBoundingClientRect();
    el.style.left = `${Math.max(8, Math.min(a.right + 8, innerWidth - b.width - 8))}px`; el.style.top = `${Math.max(8, Math.min(a.top - 40, innerHeight - b.height - 8))}px`;
    (stream ? q : choose).focus();
  }
  document.addEventListener("pointerdown", (e) => { if (pop && !pop.el.contains(e.target) && !pop.anchor.contains(e.target) && !e.target.closest(".card, dialog")) closeMenu(); });

  // ---------------------------------------------------------------- start

  const refreshAll = guard(async () => {
    const well = S.well;
    await Promise.all([runAll(), preload().then(() => { if (S.well === well) { WB.draw(); render(); } }), S.signals ? null : loadSignals().then(() => WB.draw())]);
    render();
  });
  const keepKnown = () => { S.applied = S.applied.filter((a) => a && a.fid && S.tagByName[a.stream] && (!a.second || S.tagByName[a.second])).map((a) => ({ params: {}, windows: {}, ...a })); };
  const forgetStream = (name) => { S.applied = S.applied.filter((a) => a.stream !== name && a.second !== name); delete S.series[key(name)]; S.hiddenAuto = S.hiddenAuto.filter((k) => k !== key(name)); WB.dropEmptyAxes(); };
  /** Brings a stream's row into view, and puts the keyboard on its formula button. */
  const showStream = (name) => { if (view.q) { view.q = ""; $("streams").querySelector(".streams-head input[type=search]").value = ""; } S.streamsOpen = true; render(true); const el = $("streams-list").querySelector(`[data-focus="f:${CSS.escape(name)}"]`); if (el) { el.closest(".stream").scrollIntoView({ block: "center" }); el.focus({ preventScroll: true }); } };
  hooks.enter.push(() => {
    keepKnown(); signature = ""; Object.assign(view, { q: "", onlyOn: false }); // the list is rebuilt below, so it must fill again after a second sign-in
    fill($("streams"), h("div", { cls: "seg mode-switch", id: "mode-switch", role: "group", "aria-label": "Kind of stream" }), h("div", { cls: "streams-head" }, h("input", { type: "search", placeholder: "Search streams", "aria-label": "Search streams", oninput: (e) => { view.q = e.target.value; render(); } }),
      h("label", { cls: "inline" }, h("input", { type: "checkbox", id: "chk-only-on", onchange: (e) => { view.onlyOn = e.target.checked; render(); } }), " Only what's on")), h("div", { id: "streams-list", cls: "streams-list" }));
    S.page.showMode();
    if (S.opsRef.tags.some((t) => t.type === "TST")) guard(async () => { const got = await api("/sandbox/testbench").catch((e) => { if (e.status === 404) return null; throw e; }); const list = got && (got.tags || got.streams || got); for (const b of Array.isArray(list) ? list : []) bench[b.name || b.tag] = b; })();
  });
  hooks.ran.push(refreshAll);
  hooks.draw.push(() => { S.page.renderKey && S.page.renderKey(); render(); });
  hooks.theme.push(() => { for (const d of done.values()) d.spans = null; signature = ""; render(); });
  hooks.mode.push(() => { closeMenu(); view.open = null; signature = ""; keepKnown(); });
  hooks.signedOut.push(() => closeMenu());
  $("btn-streams").addEventListener("click", () => { S.streamsOpen = !S.streamsOpen; render(true); WB.remember(); WB.sizePanels(); });
  $("btn-formulas").addEventListener("click", (e) => menu(e.currentTarget, null));

  Object.assign(S.page, { keepKnown, forgetStream, showStream, twoStream, drawable, formula, library, oneStream, contract2, titleOf, colorFor, isOn, setStream, apply, startCode, withStart, startsFromNormal: (f) => Boolean(FROM_NORMAL[f.id]), normalOf, openFormula: open, codeOf, runAll, renderStreams: render, spark, WORDS, wordAt, beta, blankWhy, shape, menu, closeMenu, done, bench: () => bench, GROUPS, SPANS });
});
