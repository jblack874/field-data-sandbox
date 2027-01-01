"use strict";
/* The formula builder: a panel where a formula is a chain of steps, each with its own small picture. */
(window.FDS_PARTS = window.FDS_PARTS || []).push((WB) => {
  const { S, $, h, fill, api, guard, num, STEP, hooks, matches } = WB, P = S.page, L = window.FDS_LANG;
  const OPS = { "-": "minus", "+": "plus", "*": "times", "/": "divided by", ">": "is above", ">=": "is at or above", "<": "is below", "<=": "is at or below", "==": "equals", "!=": "is not equal to", AND: "AND", OR: "OR", "**": "to the power", "%": "remainder after" };
  const SIGNS = { "-": "−", "*": "×", "/": "÷", ">=": "≥", "<=": "≤", "!=": "≠" };
  const MINE = "fds-mine";
  const blank = (stream = S.ref ? WB.home() : "TP") => ({ stream, name: "My formula", unit: "", main: "A", chains: { A: { src: { t: "x" }, steps: [] } } });
  const B = { model: blank(), code: "", where: {}, byHand: null, kept: null, traces: {}, out: null, errors: [], editing: null, save: { description: "", high: "", low: "", misleads: "", history: "" }, undo: [], id: null, stream: null };
  let editor = null, writing = false, timer = null, turn = 0, built = false, adder = null;

  const clone = (x) => JSON.parse(JSON.stringify(x));
  const isOpen = () => S.panel === "builder";

  // ---------------------------------------------------------------- panels

  /** After Operations and Finance swap, the panel holds the other side's formula. */
  function catchUp() { if (!B.stale || !isOpen()) return false; B.stale = false; if (B.byHand) { setCode(B.code); render(); runSoon(0); } else write(); return true; }
  function showPanel(name) {
    S.panel = name; const app = $("app");
    app.classList.toggle("no-panel", !name); $("panel-code").hidden = name !== "code"; $("panel-builder").hidden = name !== "builder"; $("split").hidden = !name;
    for (const [id, k] of [["btn-code", "code"], ["btn-builder", "builder"]]) { $(id).setAttribute("aria-pressed", String(name === k)); }
    if (name === "builder") { render(); if (editor) editor.refresh(); if (!catchUp()) runSoon(0); }
    WB.sizePanels(); if (S.result) WB.draw(); WB.remember();
  }
  P.showPanel = showPanel;
  P.openBuilder = (stream) => { if (stream) { B.model.stream = stream; } showPanel("builder"); write(); };

  // ---------------------------------------------------------------- changing the steps

  function remember() { B.undo.push({ model: clone(B.model), code: B.code, byHand: B.byHand }); if (B.undo.length > 60) B.undo.shift(); }
  function change(fn) { remember(); fn(B.model); tidy(); B.byHand = null; write(); }
  /** Chains nobody uses are dropped; undo brings them back. */
  function tidy() { let used; try { used = L.order(B.model); } catch { return; } for (const l of Object.keys(B.model.chains)) if (!used.includes(l)) delete B.model.chains[l]; }
  function setCode(text) { writing = true; if (editor && editor.getValue() !== text) editor.setValue(text); writing = false; B.code = text; }
  function write() {
    try { const made = L.toCode(B.model, S.fnByName); B.where = made.where; B.errors = []; setCode(made.code); runSoon(0); } catch (e) { B.errors = [{ message: e.message }]; B.out = null; }
    render(); WB.remember();
  }
  function typed() {
    if (writing) return; B.code = editor.getValue();
    try {
      const model = L.toModel(B.code, S.fnByName, (n) => Boolean(S.tagByName[n]), { stream: B.model.stream });
      if (model.stream && S.tagByName[model.stream]) model.stream = S.tagByName[model.stream].names.includes(model.stream) ? model.stream : model.stream;
      B.model = model; B.byHand = null; B.where = lineMap(B.code);
    } catch (e) { if (!(e instanceof L.CannotShow)) throw e; B.byHand = e.message; }
    render(); runSoon(450); WB.remember();
  }
  /** Which step each typed line belongs to, when it still uses the step names. */
  function lineMap(code) { const out = {}; code.split("\n").forEach((t, i) => { const m = /^([A-Z])(\d+)\s*=/.exec(t); if (m && B.model.chains[m[1]] && B.model.chains[m[1]].steps[m[2] - 1]) out[i + 1] = { chain: m[1], step: m[2] - 1 }; }); return out; }
  function undo() { const was = B.undo.pop(); if (!was) return; B.model = was.model; B.byHand = was.byHand; if (was.byHand) { setCode(was.code); runSoon(0); render(); } else write(); }

  // ---------------------------------------------------------------- running it

  function runSoon(wait) { clearTimeout(timer); timer = setTimeout(guard(run), wait); }
  const preview = (source) => api("/sandbox/calculations/preview", { method: "POST", body: { source, params: {}, name: "builder", well: S.well } });
  async function run() {
    if (!isOpen() || !S.result) return;
    const mine = ++turn, lines = B.code.replace(/\s+$/, "").split("\n"), steps = Object.entries(B.where).map(([line, at]) => ({ line: Number(line), at, name: `${at.chain}${at.step + 1}` }));
    const ask = (upTo) => steps.filter((s) => s.line < upTo).slice(0, 58).map((s) => `output("step ${s.name}", ${s.name})`);
    let got = B.byHand ? await preview(B.code) : await preview([...lines, ...ask(Infinity)].join("\n"));
    let errors = [];
    if (!got.ok) {
      errors = got.errors; const bad = errors[0].line || 1, before = ask(bad);
      if (!B.byHand && before.length) { const part = await preview([...lines.slice(0, bad - 1), ...before].join("\n")); if (part.ok) got = part; }
    }
    if (mine !== turn) return;
    B.errors = errors.map((e) => ({ message: [e.message, e.hint].filter(Boolean).join(" "), at: B.where[e.line], line: e.line })); B.traces = {};
    for (const o of got.outputs || []) { const m = /^step ([A-Z]\d+)$/.exec(o.name); if (m) B.traces[m[1]] = o; }
    const out = errors.length || !got.ok ? null : got.outputs[0]; B.out = out ? { out, state: got.states.find((s) => s.key === out.name) } : null;
    render(); WB.draw();
  }
  P.draftStream = () => (isOpen() ? (S.tagByName[B.model.stream] || { names: [""] }).names[0] : "");
  P.draftRow = () => {
    if (!isOpen() || !B.code || !S.result || (!B.byHand && !B.model.chains[B.model.main].steps.length)) return [];
    const base = { id: "draft", formula: true, draft: true, streams: [B.model.stream], color: WB.css("--accent"), title: B.model.name || "New formula" };
    if (!B.out) return [{ ...base, type: "num", message: B.errors.length ? "Fix the step marked in the builder to draw this." : "Working…" }];
    if (B.out.out.values.length !== S.result.count) return [{ ...base, type: "num", message: "Working…" }];
    return [{ ...base, ...P.shape(B.out, B.model.stream, null) }];
  };

  // ---------------------------------------------------------------- what it does, in words

  const SAY = {
    rolling_avg: (a) => `average it over ${a.window}`, rolling_median: (a) => `take the middle value over ${a.window}`, rolling_min: (a) => `take the lowest over ${a.window}`, rolling_max: (a) => `take the highest over ${a.window}`, rolling_std: (a) => `measure how much it scatters over ${a.window}`,
    rolling_range: (a) => `take highest minus lowest over ${a.window}`, rolling_zscore: (a) => `count how many standard deviations it sits from its average over ${a.window}`, rolling_slope: (a) => `take its trend over ${a.window}`, rolling_percentile: (a) => `take the level that ${a.percent}% of readings fall below over ${a.window}`, rolling_sum: (a) => `add up the readings over ${a.window}`,
    delta: (a) => `take the change over ${a.window}`, abs_delta: (a) => `take the size of the change over ${a.window}`, rate_of_change: (a) => `take the change per hour over ${a.window}`, pct_change: (a) => `take the percent change over ${a.window}`, lag: (a) => `use the value from ${a.window} ago`, ema: (a) => `smooth it with a ${a.window} memory`, abs: () => "ignore its sign", clip: (a) => `hold it between ${a.low} and ${a.high}`, round: (a) => `round it to ${a.digits || 0} decimals`,
    hold_for: (a) => `only count it once it has lasted ${a.enter_for}`, debounce: (a) => `ignore changes shorter than ${a.window}`, hysteresis: (a) => `turn on ${a.direction === "low" ? "at or below" : "at or above"} ${a.enter} and off again at ${a.clear}`, between: (a) => `check it is between ${a.low} and ${a.high}`, coverage: (a) => `take the share of the last ${a.window} that has readings`, is_missing: () => "check whether the reading is missing", is_valid: () => "check whether there is a reading", is_stale: (a) => `check whether the last reading is older than ${a.limit}`,
    distance: (a) => `count how far it sits from its own normal over ${a.window || timeWords("7d")}`, beyond_usual: (a) => `place it against its own usual range over ${a.window || timeWords("30d")}`, rarity: (a) => `work out how rare it is over ${a.window || timeWords("30d")}`, rsi: (a) => `take the share of its last ${a.bars || 14} moves that were upward`, move_size: () => "count each move in its own normal moves", is_frozen: (a) => `check whether it has not changed for ${a.window || timeWords("3h")}`,
    safe_div: (a) => `divide it by ${a.bottom}`, min: (a) => `take the smaller of it and ${a.more1}`, max: (a) => `take the larger of it and ${a.more1}`, coalesce: (a) => `fill gaps with ${a.more1}`, consecutive_count: () => "count how many readings in a row it is true", rolling_corr: (a) => `compare how it moves with ${a.y} over ${a.window}`, duration: (a) => `count the hours it is true in the last ${a.window}`, rolling_true_fraction: (a) => `take the share of the last ${a.window} it is true`, rolling_event_count: (a) => `count how often it happens in ${a.window}`,
  };
  const timeWords = (v) => WB.span(v, true);
  function sentence() {
    const M = B.model, named = (o) => (o.t === "x" ? P.titleOf(M.stream) : o.t === "tag" ? P.titleOf(o.v) : o.t === "chain" ? (M.chains[o.v].steps.length ? `chain ${o.v}` : named(M.chains[o.v].src)) : o.t === "str" ? timeWords(o.v) : String(o.v));
    const say = (l) => {
      const c = M.chains[l], parts = c.steps.map((s) => {
        if (s.t === "not") return "flip true and false";
        if (s.t === "op") return ({ "-": (o) => `subtract ${o}`, "+": (o) => `add ${o}`, "*": (o) => `multiply by ${o}`, "/": (o) => `divide by ${o}`, AND: (o) => `also require ${o}`, OR: (o) => `accept ${o} instead if that is true` }[s.op] || ((o) => `check that it ${OPS[s.op]} ${o}`))(named(s.other));
        const f = S.fnByName[s.fn], a = Object.fromEntries(Object.entries(s.args).map(([k, o]) => [k, named(o)])); return SAY[s.fn] ? SAY[s.fn](a) : `apply ${s.fn}${f ? ` (${f.description.split(/[.:]/)[0].toLowerCase()})` : ""}`;
      });
      return `${named(c.src)}${parts.length ? `: ${parts.join(", then ")}` : ""}`;
    };
    let list; try { list = L.order(M); } catch { return ""; }
    const others = list.filter((l) => l !== M.main && M.chains[l].steps.length);
    return `${others.map((l) => `Chain ${l} takes ${say(l)}.`).join(" ")} Take ${say(M.main)}.`.trim();
  }

  // ---------------------------------------------------------------- drawing the panel

  const errorAt = (chain, step) => B.errors.find((e) => e.at && e.at.chain === chain && e.at.step === step);
  function traceOf(values, color) { if (!values) return h("span", { cls: "trace" }); const [a, b] = WB.inView(), pic = P.spark(values.slice(a, b), color, 132, 30); pic.setAttribute("preserveAspectRatio", "none"); return h("span", { cls: "trace" }, pic); }
  const allTags = (kind) => S.ref.tags.filter((t) => kind === "any" || (kind === "cond" ? t.kind === "bool" : t.kind === "num"));
  const code = (o) => (o.t === "x" ? "x" : o.t === "tag" ? `tag:${o.v}` : o.t === "chain" ? `chain:${o.v}` : o.t === "num" ? "num" : "");

  /** A picker for a second input: the chosen stream, another stream, a number, or another chain. */
  function operandPicker(o, kind, label, set, here) {
    const others = Object.keys(B.model.chains).filter((l) => l !== here);
    const sel = h("select", { "aria-label": label, onchange: (e) => { const v = e.target.value; change(() => { if (v === "num") set({ t: "num", v: 0 }); else if (v === "x") set({ t: "x" }); else if (v === "new") { const l = "ABCDEFGHIJKLMNOPQRSTUVWYZ".split("").find((q) => !B.model.chains[q]); B.model.chains[l] = { src: { t: "x" }, steps: [] }; set({ t: "chain", v: l }); } else { const [t, n] = v.split(":"); set({ t, v: n }); } }); } },
      h("optgroup", { label: "Inputs" }, h("option", { value: "num", selected: code(o) === "num" }, "A number"), h("option", { value: "x", selected: code(o) === "x" }, `X (${P.titleOf(B.model.stream)})`)),
      h("optgroup", { label: "Chains" }, others.map((l) => h("option", { value: `chain:${l}`, selected: code(o) === `chain:${l}` }, `Chain ${l}`)), h("option", { value: "new" }, "Start a new chain…")),
      h("optgroup", { label: "Streams" }, allTags(kind).map((t) => h("option", { value: `tag:${t.names[0]}`, selected: o.t === "tag" && t.names.includes(o.v) }, t.title))));
    return [sel, o.t === "num" ? h("input", { type: "number", step: "any", value: o.v, "aria-label": `${label}, number`, onchange: (e) => { const v = e.target.valueAsNumber; if (!Number.isNaN(v)) change(() => set({ t: "num", v })); } }) : ""];
  }
  function argField(s, f, p, here) {
    const kind = L.kindOf(p), o = s.args[p.name], d = L.defaultOf(f, p), label = p.name.replace(/_/g, " "), set = (v) => { if (v === null) delete s.args[p.name]; else s.args[p.name] = v; };
    let field;
    if (kind === "span") { const now = o ? o.v : "", list = [...new Set([now, ...P.SPANS, "2obs", "4obs"])].filter(Boolean); field = h("select", { "aria-label": label, onchange: (e) => change(() => set(e.target.value ? { t: "str", v: e.target.value } : null)) }, p.required ? "" : h("option", { value: "", selected: !now }, "none"), list.map((w) => h("option", { value: w, selected: w === now }, timeWords(w)))); }
    else if (kind === "number") field = h("input", { type: "number", step: "any", value: o ? o.v : d ?? "", "aria-label": label, onchange: (e) => { const v = e.target.valueAsNumber; change(() => set(Number.isNaN(v) ? null : { t: "num", v })); } });
    else if (kind === "text") { const choices = { direction: ["high", "low"], initial: ["unknown", "clear", "active"], per: ["minute", "hour", "day"] }[p.name]; const now = o ? o.v : d ?? ""; field = choices ? h("select", { "aria-label": label, onchange: (e) => change(() => set({ t: "str", v: e.target.value })) }, [...new Set([now, ...choices])].map((c) => h("option", { value: c, selected: c === now }, c))) : h("input", { value: now, "aria-label": label, onchange: (e) => change(() => set(e.target.value ? { t: "str", v: e.target.value } : null)) }); }
    else field = operandPicker(o || { t: "num", v: 0 }, kind, label, set, here);
    return h("label", {}, label, field);
  }
  function stepCard(letter, s, i) {
    const M = B.model, c = M.chains[letter], name = `${letter}${i + 1}`, trace = B.traces[name], error = errorAt(letter, i), f = s.t === "fn" ? S.fnByName[s.fn] : null, main = f ? f.params.slice(1).filter((p) => p.required || s.args[p.name] || /^(clear_for|enter_for)$/.test(p.name)) : [], rest = f ? f.params.slice(1).filter((p) => !main.includes(p)) : [];
    return h("li", { cls: `step${error ? " bad" : ""}` }, h("span", { cls: "step-name" }, name),
      h("div", { cls: "step-body" }, h("div", { cls: "step-top" },
        s.t === "fn" ? h("strong", { "data-tip": `fn:${s.fn}`, tabindex: 0 }, s.fn) : s.t === "not" ? h("strong", {}, "NOT, flips true and false") : "",
        s.t === "op" ? [h("select", { "aria-label": "How to combine", onchange: (e) => change(() => { s.op = e.target.value; }) }, Object.entries(OPS).map(([k, v]) => h("option", { value: k, selected: k === s.op }, k === v ? k : `${SIGNS[k] || k}  ${v}`))), operandPicker(s.other, ["AND", "OR"].includes(s.op) ? "cond" : "any", "Second input", (o) => { s.other = o; }, letter)] : "",
        f ? (f.params[0].name.startsWith("*") ? Object.keys(s.args).map((k) => operandPicker(s.args[k], L.kindOf(f.params[0]), "Another input", (o) => { s.args[k] = o; }, letter)) : main.map((p) => argField(s, f, p, letter))) : ""),
        h("button", { type: "button", cls: "icon drop", "aria-label": `Remove step ${name}`, onclick: () => change(() => { c.steps.splice(i, 1); }) }, "×"),
      rest.length ? h("details", { open: s.more || null, ontoggle: (e) => { s.more = e.target.open || undefined; } }, h("summary", {}, "More settings"), h("div", { cls: "step-top" }, rest.map((p) => argField(s, f, p, letter)))) : "",
      error ? h("p", { cls: "step-error" }, error.message) : ""),
      h("div", { cls: "step-side" }, traceOf(trace && trace.values, WB.css("--accent")), trace ? h("small", {}, lastOf(trace)) : ""));
  }
  const lastOf = (t) => { const v = t.values[(S.cut ?? S.result.count) - 1]; return v === undefined ? "" : t.values.every((x) => x === null) ? "blank" : num(v, t.unit); };

  const resultKind = (letter) => { const c = B.model.chains[letter], t = c.steps.length && B.traces[`${letter}${c.steps.length}`]; if (t) return t.kind; const s = c.steps[c.steps.length - 1]; if (!s) { const o = c.src; return o.t === "x" ? S.tagByName[B.model.stream].kind : o.t === "tag" ? S.tagByName[o.v].kind : o.t === "chain" ? resultKind(o.v) : "num"; } if (s.t === "not") return "bool"; if (s.t === "op") return ["AND", "OR", ...L.COMPARE].includes(s.op) ? "bool" : "num"; const f = S.fnByName[s.fn]; return f && f.returns === "true/false" ? "bool" : "num"; };
  const tailValues = (letter) => { const c = B.model.chains[letter], t = c.steps.length ? B.traces[`${letter}${c.steps.length}`] : c.src.t === "x" ? S.raw[B.model.stream] : c.src.t === "tag" ? S.raw[c.src.v] : null; return t && t.kind === "num" ? t.values.filter((v) => v !== null).sort((a, b) => a - b) : []; };

  function addStep(letter, pick) {
    const vals = tailValues(letter), q = (x) => (vals.length ? +vals[Math.floor(x * (vals.length - 1))].toPrecision(3) : 0), kind = resultKind(letter);
    change((M) => {
      const c = M.chains[letter];
      if (pick === "NOT") { c.steps.push({ t: "not" }); return; }
      if (OPS[pick]) {
        if (pick === "AND" || pick === "OR") { const l = "ABCDEFGHIJKLMNOPQRSTUVWYZ".split("").find((x) => !M.chains[x]); M.chains[l] = { src: { t: "x" }, steps: [{ t: "fn", fn: "is_valid", args: {} }] }; c.steps.push({ t: "op", op: pick, other: { t: "chain", v: l } }); } else c.steps.push({ t: "op", op: pick, other: { t: "num", v: L.COMPARE.includes(pick) ? q(pick.startsWith("<") ? 0.05 : 0.95) : pick === "*" || pick === "/" ? 2 : 0 } }); return;
      }
      const f = S.fnByName[pick], args = {};
      if (f.params[0].name.startsWith("*")) args.more1 = kind === "bool" ? { t: "bool", v: false } : { t: "num", v: 0 };
      for (const p of f.params.slice(1)) { if (!p.required) continue; const k = L.kindOf(p); args[p.name] = k === "span" ? { t: "str", v: /_for$/.test(p.name) ? "30m" : "6h" } : k === "text" ? { t: "str", v: p.name === "per" ? "day" : "" } : { t: "num", v: { enter: q(0.95), clear: q(0.85), low: q(0.05), high: q(0.95), percent: 95, power: 2, bottom: 1 }[p.name] ?? (k === "number" ? 1 : 0) }; }
      if (/^hold_for$/.test(pick)) delete args.clear_for;
      c.steps.push({ t: "fn", fn: f.name, args });
    });
  }

  function closeAdder(back) { if (!adder) return; const a = adder; adder = null; a.el.remove(); P.hideTip(); if (back) { const b = document.querySelector(`[data-focus="add:${a.letter}"]`); if (b) b.focus(); } }
  function openAdder(anchor, letter) {
    closeAdder(); const kind = resultKind(letter), q = h("input", { type: "search", placeholder: "Search functions, e.g. average, lasted, gap", "aria-label": "Search functions" }), list = h("div", { cls: "fx-list" });
    const fits = (f) => { const k = L.kindOf(f.params[0]); return k === "any" || (kind === "num" ? k === "num" : kind === "bool" ? k === "cond" || k === "num" && false : false); };
    const pick = (x) => { closeAdder(); addStep(letter, x); const b = document.querySelector(`[data-focus="add:${letter}"]`); if (b) b.focus(); };
    const ops = kind === "num" ? ["-", "+", "*", "/", ">", ">=", "<", "<="] : kind === "bool" ? ["AND", "OR", "NOT"] : [];
    const draw = () => {
      const all = S.functions.filter((f) => L.stepFn(f) && P.fnFits(f) && fits(f) && matches(q.value, [f.name, f.description, f.behavior, ...f.aliases].join(" "))), groups = [...new Set(all.map((f) => f.behavior))], shown = ops.filter((o) => matches(q.value, `${o} ${OPS[o] || "flip"} combine compare`));
      fill(list, shown.length ? [h("h4", {}, kind === "num" ? "Combine or compare" : "Combine"), h("div", { cls: "ops" }, shown.map((o) => h("button", { type: "button", cls: "secondary chip pick-fx", onclick: () => pick(o) }, o === "NOT" ? "NOT" : `${SIGNS[o] || o}${OPS[o] === o ? "" : ` ${OPS[o]}`}`)))] : "",
        groups.map((g) => [h("h4", {}, { pointwise: "Each reading on its own", rolling: "Over a time window", "time series": "Change over time", stateful: "Remembers what came before", event: "Events", aggregating: "By block of time", cumulative: "Running totals" }[g] || g),
          all.filter((f) => f.behavior === g).map((f) => h("div", { cls: "fx-item" }, h("button", { type: "button", cls: "pick-fx", "data-fn": f.name, "data-tip": `fn:${f.name}`, onclick: () => pick(f.name) }, h("span", {}, f.name, f.library === "Beta" ? h("span", { cls: "beta" }, "Beta") : ""), h("small", {}, WB.inBars(f.description))), h("button", { type: "button", cls: "icon info", "aria-label": `About ${f.name}`, "data-tip-open": `fn:${f.name}` }, "i")))]),
        !all.length && !shown.length ? h("p", { cls: "note empty" }, kind === "cat" ? "This stream holds words. Steps work on numbers and true/false." : "No function matches that search.") : "");
    };
    q.addEventListener("input", draw); draw();
    const el = h("div", { cls: "fx-menu", role: "dialog", "aria-label": "Add a step", onkeydown: (e) => {
      if (e.key === "Escape") { e.stopPropagation(); if (!P.hideTip(true)) closeAdder(true); return; } if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      const all = [...list.querySelectorAll(".pick-fx")], i = all.indexOf(document.activeElement); e.preventDefault(); if (e.key === "ArrowUp" && i <= 0) q.focus(); else { const to = all[e.key === "ArrowDown" ? Math.min(all.length - 1, i + 1) : i - 1]; if (to) { to.focus(); to.scrollIntoView({ block: "nearest" }); } }
    } }, h("div", { cls: "fx-head" }, h("strong", {}, "Add a step"), h("button", { type: "button", cls: "icon", "aria-label": "Close", onclick: () => closeAdder(true) }, "×")), q, list);
    document.body.append(el); adder = { el, anchor, letter }; const a = anchor.getBoundingClientRect(), b = el.getBoundingClientRect();
    el.style.left = `${Math.max(8, Math.min(a.left, innerWidth - b.width - 8))}px`; el.style.top = `${a.bottom + 6 + b.height < innerHeight ? a.bottom + 6 : Math.max(8, a.top - b.height - 6)}px`; q.focus();
  }
  document.addEventListener("pointerdown", (e) => { if (adder && !adder.el.contains(e.target) && !e.target.closest(".card")) closeAdder(); });

  function chainCard(letter) {
    const M = B.model, c = M.chains[letter], main = letter === M.main, src = c.src, raw = src.t === "x" ? S.raw[M.stream] : src.t === "tag" ? S.raw[S.tagByName[src.v] ? S.tagByName[src.v].names[0] : src.v] : null, inner = src.t === "chain" && M.chains[src.v].steps.length ? B.traces[`${src.v}${M.chains[src.v].steps.length}`] : null;
    const users = Object.keys(M.chains).filter((l) => l !== letter && L.inputs(M.chains[l]).some((o) => o.t === "chain" && o.v === letter));
    return h("section", { cls: `chain${main ? " main" : ""}`, "aria-label": `Chain ${letter}` }, h("h3", {}, `Chain ${letter}`, h("span", {}, main ? " gives the result" : ` is used by chain ${users.join(", ")}`)),
      h("ol", {}, h("li", { cls: "step start" }, h("span", { cls: "step-name" }, "Start"), h("div", { cls: "step-body" }, h("div", { cls: "step-top" }, operandPicker(src, "any", `Chain ${letter} starts with`, (o) => { c.src = o; }, letter))), h("div", { cls: "step-side" }, traceOf((raw || inner || {}).values, src.t === "x" ? P.colorFor(M.stream) : WB.css("--muted")))),
        c.steps.map((s, i) => stepCard(letter, s, i))),
      h("button", { type: "button", cls: "secondary add", "data-focus": `add:${letter}`, "aria-haspopup": "dialog", onclick: (e) => openAdder(e.currentTarget, letter) }, "+ Add a step"));
  }

  function build() {
    built = true;
    fill($("panel-builder"), h("div", { cls: "bar builder-head" }, h("h2", {}, "Formula builder"), h("button", { type: "button", cls: "secondary chip", id: "fb-undo", onclick: undo }, "Undo"), h("button", { type: "button", cls: "secondary chip", onclick: () => { remember(); B.model = blank(B.model.stream); B.id = B.stream = null; B.byHand = null; B.kept = null; B.save = { description: "", high: "", low: "", misleads: "", history: "" }; fillSave(); write(); } }, "New"), h("button", { type: "button", cls: "icon", "aria-label": "Close the builder", onclick: () => showPanel(null) }, "×")),
      h("div", { cls: "bar" }, h("label", { cls: "inline grow" }, "Name ", h("input", { id: "fb-name", maxlength: 60, oninput: (e) => { B.model.name = e.target.value; clearTimeout(timer); timer = setTimeout(() => { if (!B.byHand) write(); }, 400); } })),
        h("label", { cls: "inline" }, "X is ", h("select", { id: "fb-stream", onchange: (e) => { const v = e.target.value; if (B.byHand) { remember(); setCode(B.code.replace(/^X\s*=.*$/m, `X = ${v}`)); B.model.stream = v; runSoon(0); } else change((M) => { M.stream = v; }); } }, S.ref.tags.map((t) => h("option", { value: t.names[0] }, t.title))))),
      h("p", { id: "fb-say", cls: "say", "aria-live": "polite" }), h("div", { id: "fb-hand" }), h("div", { id: "fb-chains" }),
      h("div", { cls: "code-head" }, h("h3", {}, "The code it makes"), h("span", { cls: "note" }, "One line per step. Change either side and the other follows.")), h("div", { id: "fb-code" }), h("p", { id: "fb-error", cls: "step-error" }), h("div", { id: "fb-stream-save", cls: "bar" }), h("p", { id: "fb-line", cls: "note one-line" }),
      h("details", { cls: "save", id: "fb-save" }, h("summary", {}, "Save to library"), h("form", { onsubmit: guard(saveMine) },
        [["description", "What it does, in one line", true], ["high", "What a high value means"], ["low", "What a low value means"], ["misleads", "When it misleads"], ["history", "History it needs"]].map(([k, label, must]) => h("label", { cls: "field" }, label, h("input", { id: `fb-${k}`, required: must, maxlength: 300, oninput: (e) => { B.save[k] = e.target.value; WB.remember(); } }))),
        h("label", { cls: "field" }, "Unit", h("input", { id: "fb-unit", maxlength: 20, oninput: (e) => { B.model.unit = e.target.value; clearTimeout(timer); timer = setTimeout(() => { if (!B.byHand) write(); }, 400); } })), h("div", { cls: "bar" }, h("button", { type: "submit" }, "Save to library"), h("span", { id: "fb-note", cls: "note" })))));
    editor = CodeMirror($("fb-code"), { value: B.code, mode: "workbench", lineNumbers: true, matchBrackets: true, viewportMargin: Infinity, extraKeys: { "Ctrl-Space": (cm) => cm.showHint({ hint: WB.hint, completeSingle: false }), Esc: (cm) => cm.display.input.blur() } });
    editor.getInputField().setAttribute("aria-label", "The code the builder makes. Press Escape to leave.");
    editor.on("beforeChange", () => { if (!writing && !editor.touched) { remember(); editor.touched = true; setTimeout(() => { editor.touched = false; }, 1500); } });
    editor.on("change", typed); fillSave();
  }
  function fillSave() { for (const k of Object.keys(B.save)) if ($(`fb-${k}`)) $(`fb-${k}`).value = B.save[k]; }

  function render() {
    if (!isOpen() || !S.ref || !S.result || !editor && !window.CodeMirror) return; if (!built) build();
    const M = B.model; if (B.tags !== S.ref.tags) { B.tags = S.ref.tags; fill($("fb-stream"), S.ref.tags.map((t) => h("option", { value: t.names[0] }, t.title))); }
    if ($("fb-name") !== document.activeElement) $("fb-name").value = M.name; if ($("fb-unit") !== document.activeElement) $("fb-unit").value = M.unit || ""; $("fb-stream").value = (S.tagByName[M.stream] || { names: [""] }).names[0]; $("fb-undo").disabled = !B.undo.length;
    const host = $("fb-chains"), active = document.activeElement, all = () => [...host.querySelectorAll("input, select, button, summary, [tabindex]")], at = host.contains(active) ? all().indexOf(active) : -1;
    $("fb-say").textContent = B.byHand ? "The steps cannot describe code that was edited by hand." : sentence();
    fill($("fb-hand"), B.byHand ? h("div", { cls: "hand" }, h("strong", {}, "Edited by hand"), h("p", {}, `The steps cannot show this code: ${B.byHand}. It still runs and draws. The steps below are the last version they could show.`), h("button", { type: "button", cls: "secondary chip", onclick: () => { B.kept = B.code; remember(); B.byHand = null; write(); } }, "Go back to the steps")) :
      B.kept ? h("div", { cls: "hand" }, h("p", {}, "Your hand-edited code is kept."), h("button", { type: "button", cls: "secondary chip", onclick: () => { remember(); const text = B.kept; B.kept = null; editor.setValue(text); } }, "Bring it back"), h("button", { type: "button", cls: "link small", onclick: () => { B.kept = null; render(); } }, "Forget it")) : "");
    let list; try { list = L.order(M); } catch { list = Object.keys(M.chains); }
    host.classList.toggle("off", Boolean(B.byHand)); host.inert = Boolean(B.byHand);
    fill(host, [M.main, ...list.filter((l) => l !== M.main).reverse()].map(chainCard));
    if (at >= 0) { const to = all()[at]; if (to) to.focus({ preventScroll: true }); }
    const loose = B.errors.filter((e) => !e.at); $("fb-error").textContent = loose.map((e) => `${e.line ? `Line ${e.line}: ` : ""}${e.message}`).join(" ");
    fill($("fb-stream-save"), !P.canSave() ? "" : [
      B.stream ? h("button", { type: "button", onclick: guard(async () => { ready4save(); await P.changeStream(B.stream, B.code); }) }, `Save changes to ${B.stream}`) : "",
      h("button", { type: "button", cls: "secondary chip", onclick: guard(async () => { ready4save(); const made = await P.saveCode(B.code, `${M.stream} ${M.name}`); if (made) { B.stream = made; render(); } }) }, B.stream ? "Save as a new stream" : "Save as stream")]);
    let one = ""; try { one = B.byHand ? "" : L.toFormula(M, S.fnByName); } catch { one = ""; }
    fill($("fb-line"), one && M.chains[M.main].steps.length ? ["On one line: ", h("code", {}, one)] : "");
    $("fb-note").textContent = P.contract2() ? "" : "This server cannot store formulas yet, so it is kept in this browser and moves to the server once it can.";
  }

  function ready4save() {
    if (B.errors.length) throw new Error("Fix the step marked in red first.");
    if (!B.byHand && !B.model.chains[B.model.main].steps.length) throw new Error("Add at least one step first.");
  }

  // ---------------------------------------------------------------- Mine

  const local = () => { try { return JSON.parse(localStorage.getItem(MINE)) || []; } catch { return []; } };
  const keep = (list) => localStorage.setItem(MINE, JSON.stringify(list));
  /** A formula kept in the browser, in the same shape the server uses. */
  function asFormula(m) {
    const fns = [...new Set([...m.formula.matchAll(/\b([A-Za-z_]\w*)\s*\(/g)].map((x) => x[1]))].filter((n) => S.fnByName[n]);
    return { ...m, library: "Mine", local: true, one_stream: true, category: "Mine", functions: fns, inputs: [], choices: ["X"], equipment: ["Any"], windows: [...new Set([...m.formula.matchAll(/"(\d+(?:m|h|d))"/g)].map((x) => x[1]))], limitations: [], code: `# ${m.name}\nX = TP\nMY_RESULT = ${m.formula}\noutput(${JSON.stringify(m.name)}, MY_RESULT${m.unit ? `, unit=${JSON.stringify(m.unit)}` : ""})\n` };
  }
  const body = (m) => ({ name: m.name, formula: m.formula, unit: m.unit || "", description: m.description, tip: m.tip });
  async function loadMine() {
    const list = local();
    if (P.contract2() && list.length) { // the server can store them now, so move them over
      const left = []; for (const m of list) { try { await api("/sandbox/formulas", { method: "POST", body: body(m) }); } catch (e) { if (e.name === "AbortError") throw e; left.push(m); } }
      keep(left); if (left.length < list.length) S.formulas = (await api("/sandbox/formulas")).formulas;
      if (left.length) WB.banner(`${left.length} of your formulas could not move to the server and are still kept in this browser.`);
    }
    S.formulas = [...S.formulas.filter((f) => !f.local), ...local().map(asFormula)];
  }
  async function saveMine(e) {
    e.preventDefault(); const M = B.model, name = (M.name || "").trim();
    if (B.byHand) throw new Error("Only a formula the steps can show can go in the library. Go back to the steps, or copy the code to the code panel and save it there.");
    if (!name) { $("fb-name").focus(); throw new Error("Give the formula a name first."); }
    if (!M.chains[M.main].steps.length) throw new Error("Add at least one step first.");
    if (B.errors.length) throw new Error("Fix the step marked in red first.");
    const text = L.toFormula(M, S.fnByName); if (!/\bX\b/.test(text)) throw new Error("The formula must use X, so it can go on any stream.");
    const test = await preview(`X = ${M.stream}\nMY_RESULT = ${text}\noutput("check", MY_RESULT)`); if (!test.ok) throw new Error(`The formula does not run: ${test.errors[0].message}`);
    const m = { name, formula: text, unit: M.unit || "", description: B.save.description.trim(), stream: M.stream, tip: { high: B.save.high, low: B.save.low, misleads: B.save.misleads, history: B.save.history } };
    const old = B.id && P.formula(B.id); let id;
    if (P.contract2()) { const got = await api(old && !old.local ? `/sandbox/formulas/${encodeURIComponent(old.id)}` : "/sandbox/formulas", { method: old && !old.local ? "PUT" : "POST", body: body(m) }); id = got.id || (got.formula && got.formula.id) || (old && old.id); S.formulas = (await api("/sandbox/formulas")).formulas; S.formulas.push(...local().map(asFormula)); }
    else { const list = local(), n = Math.max(0, ...list.map((x) => Number(x.id.split("-")[1]) || 0)) + 1; id = old ? old.id : `my-${n}`; keep([...list.filter((x) => x.id !== id), { ...m, id }]); await loadMine(); }
    B.id = id; P.lastLibrary = "Mine"; $("fb-save").open = false; WB.rebuildLibrary(); WB.remember(); render(); P.renderStreams(true); guard(P.runAll)();
    WB.banner(`Saved ${name} to Mine. It is now in the ƒ list of every stream.`); setTimeout(() => { if ($("banner").textContent.startsWith(`Saved ${name}`)) WB.banner(""); }, 6000);
  }
  function load(text, f, options) {
    remember(); B.byHand = null; B.kept = null; B.stream = options.edit || null;
    for (const [label, v] of Object.entries(options.params || {})) text = text.replace(/parameter\("([^"]+)",\s*(-?[\d.]+(?:e-?\d+)?)/gi, (all, l) => (l === label ? `parameter("${l}", ${v}` : all)); // the builder runs the code alone, so edited limits go into it
    try { B.model = L.toModel(text, S.fnByName, (n) => Boolean(S.tagByName[n]), options); if (f) { B.model.name = f.name; B.model.unit = f.unit || ""; } } catch (e) { if (!(e instanceof L.CannotShow)) throw e; B.byHand = e.message; B.model = { ...blank(options.stream), name: f ? f.name : "My formula" }; B.code = text; }
    const tip = (f && f.tip) || {}; B.save = { description: f ? f.description : "", high: tip.high || "", low: tip.low || "", misleads: tip.misleads || "", history: tip.history || "" };
    showPanel("builder"); fillSave(); if (B.byHand) { setCode(text); render(); runSoon(0); } else write();
  }
  P.openInBuilder = (item) => { const f = P.formula(item.fid); B.id = f.library === "Mine" ? f.id : null; load(P.codeOf(item), f, { params: item.params || {}, stream: item.stream }); };
  P.editMine = (f) => { B.id = f.id; load(P.codeOf({ fid: f.id, stream: S.tagByName[f.stream] ? f.stream : WB.home(), windows: {} }), f, { params: {}, stream: S.tagByName[f.stream] ? f.stream : WB.home() }); };
  P.editStream = (t) => { const first = [...(t.uses || []), ...(t.inputs || [])].find((n) => S.tagByName[n]) || WB.home(); B.id = null; load(t.source, null, { params: t.params || {}, stream: first, edit: t.names[0] }); };
  P.deleteMine = async (f) => {
    const n = S.applied.filter((a) => a.fid === f.id).length; if (!(await WB.confirmBox(`Delete ${f.name}?`, n ? `It is on ${n} stream${n > 1 ? "s" : ""} now and will be taken off.` : "It is removed from your library."))) return false;
    if (f.local) keep(local().filter((x) => x.id !== f.id)); else await api(`/sandbox/formulas/${encodeURIComponent(f.id)}`, { method: "DELETE" });
    S.formulas = S.formulas.filter((x) => x.id !== f.id); S.applied = S.applied.filter((a) => a.fid !== f.id); if (B.id === f.id) B.id = null; WB.rebuildLibrary(); WB.remember(); WB.draw(); return true;
  };

  // ---------------------------------------------------------------- start

  hooks.save.push(() => ({ builder: { model: B.model, byHand: B.byHand, code: B.code, kept: B.kept, save: B.save, id: B.id, stream: B.stream } }));
  hooks.recall.push((old) => { const b = old.builder; Object.assign(B, { model: blank(), byHand: null, code: "", kept: null, save: { description: "", high: "", low: "", misleads: "", history: "" }, id: null, stream: null, undo: [], out: null, traces: {}, errors: [], where: {}, stale: true }); if (built) fillSave(); if (b && b.model && b.model.chains && b.model.chains[b.model.main] && S.tagByName[b.model.stream]) Object.assign(B, { model: b.model, byHand: b.byHand || null, code: b.code || "", kept: b.kept || null, save: { ...B.save, ...b.save }, id: b.id || null, stream: S.tagByName[b.stream] ? b.stream : null }); if (built) fillSave(); });
  let ready = false;
  hooks.enter.push(() => { guard(loadMine)().then(() => { WB.rebuildLibrary(); if (S.result) P.runAll(); }); });
  hooks.ran.push(() => { if (!ready) { ready = true; showPanel(S.panel); if (!catchUp() && isOpen() && !B.byHand) write(); } else if (!catchUp() && isOpen()) runSoon(0); });
  hooks.theme.push(() => { if (built) render(); });
  let drawSoon = 0, seen = "";
  hooks.draw.push(() => { if (!isOpen()) return; const now = `${S.view.start}|${S.view.end}|${S.cut}`; if (now === seen) return; seen = now; clearTimeout(drawSoon); drawSoon = setTimeout(() => { if (!$("panel-builder").contains(document.activeElement) || !document.activeElement.matches("input")) render(); }, 200); });
  $("btn-builder").addEventListener("click", () => showPanel(isOpen() ? null : "builder"));
  $("btn-code").addEventListener("click", () => showPanel(S.panel === "code" ? null : "code"));
  P.builder = B;
});
