"use strict";
/* The tooltip card, the key under the chart, and the Learn labels on the chart. */
(window.FDS_PARTS = window.FDS_PARTS || []).push((WB) => {
  const { S, $, h, fill, api, guard, num, when, STEP, hooks, inBars, finance } = WB, P = S.page;
  let card = null, tipNow = "", waiting = "", anchor = null, pinned = false, opening = null, closing = null, turn = 0;
  const demos = new Map();

  // ---------------------------------------------------------------- the card

  function place(el, at) {
    const a = (at.closest(".fx-menu") || at).getBoundingClientRect(), row = at.getBoundingClientRect(), b = el.getBoundingClientRect(), gap = 10;
    const left = a.right + gap + b.width < innerWidth ? a.right + gap : a.left - gap - b.width > 8 ? a.left - gap - b.width : Math.max(8, Math.min(a.left, innerWidth - b.width - 8));
    const beside = left >= a.right || left + b.width <= a.left;
    el.style.left = `${left}px`;
    el.style.top = `${beside ? Math.max(8, Math.min(row.top - 12, innerHeight - b.height - 8)) : a.bottom + gap + b.height < innerHeight ? a.bottom + gap : Math.max(8, a.top - gap - b.height)}px`;
  }
  P.hideTip = (wasOpen) => { clearTimeout(opening); waiting = ""; clearTimeout(closing); const had = Boolean(card); if (card) card.remove(); const back = pinned && anchor; card = anchor = null; pinned = false; turn += 1; if (back && back.isConnected && wasOpen) back.focus(); return had; };
  function show(el, id, pin) {
    const body = build(id); if (!body) return;
    P.hideTip(); anchor = el; tipNow = id; pinned = pin;
    card = h("div", { cls: "card", role: pin ? "dialog" : "tooltip", "aria-label": "Details", id: "card" }, pin ? h("button", { type: "button", cls: "icon close", "aria-label": "Close", onclick: () => P.hideTip(true) }, "×") : "", body);
    card.addEventListener("pointerenter", () => clearTimeout(closing)); card.addEventListener("pointerleave", (e) => { if (!pinned && e.pointerType === "mouse") later(); });
    const grow = new ResizeObserver(() => { if (card && anchor && anchor.isConnected) place(card, anchor); }); grow.observe(card);
    document.body.append(card); place(card, el); el.setAttribute("aria-describedby", "card");
    if (pin) card.querySelector("button").focus({ preventScroll: true });
  }
  const later = () => { clearTimeout(closing); closing = setTimeout(() => P.hideTip(), 220); };

  document.addEventListener("pointerover", (e) => {
    if (e.pointerType !== "mouse") return;
    const el = e.target.closest && e.target.closest("[data-tip]");
    if (!el) { if (card && !pinned && !card.contains(e.target)) later(); if (!card) { clearTimeout(opening); waiting = ""; } return; }
    if (pinned) return; clearTimeout(closing); if (el === anchor && card) return;
    const id = el.getAttribute("data-tip"); if (!card && waiting === id) return;
    clearTimeout(opening); waiting = id;
    if (card && tipNow === id) { anchor = el; return; } // the same entry, redrawn under the pointer
    opening = setTimeout(() => { waiting = ""; const now = el.isConnected ? el : document.querySelector(`[data-tip="${CSS.escape(id)}"]`); if (now) show(now, id); }, card ? 60 : 260);
  });
  let pressed = false; // focus that comes from a press must not open a card on its own
  document.addEventListener("pointerdown", (e) => { pressed = true; setTimeout(() => { pressed = false; }, 400); clearTimeout(opening); if (card && !card.contains(e.target) && !(e.target.closest && e.target.closest("[data-tip],[data-tip-open]"))) P.hideTip(); }, true);
  document.addEventListener("keydown", () => { pressed = false; }, true);
  document.addEventListener("focusin", (e) => {
    const el = e.target.closest && e.target.closest("[data-tip]");
    if (el && !pressed && e.target === el) { if (el !== anchor) show(el, el.getAttribute("data-tip")); } else if (card && !pinned && !card.contains(e.target)) later();
  });
  document.addEventListener("click", (e) => {
    const info = e.target.closest("[data-tip-open]"), plain = e.target.closest("[data-tip]");
    if (info) { show(info, info.getAttribute("data-tip-open"), true); return; }
    if (plain && !plain.matches("button")) show(plain, plain.getAttribute("data-tip"), true); // names, dots and key entries do nothing else, so a tap opens their card
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && card) { P.hideTip(true); return; }
    const el = e.target.closest && e.target.closest("[data-tip]");
    if (el && e.target === el && (e.key === "?" || ((e.key === "Enter" || e.key === " ") && !el.matches("button")))) { e.preventDefault(); show(el, el.getAttribute("data-tip"), true); }
  });
  addEventListener("scroll", (e) => { if (card && !pinned && !card.contains(e.target) && performance.now() - (P.listDrawnAt || 0) > 120) P.hideTip(); }, true);

  const part = (name, text) => (text ? [h("dt", {}, name), h("dd", {}, typeof text === "string" ? inBars(text) : text)] : "");

  // ---------------------------------------------------------------- pictures

  function picture(input, output, color, note) {
    const draw = (v, c) => { const s = P.spark(v, c, 300, 44); s.setAttribute("preserveAspectRatio", "none"); return s; };
    return h("figure", {}, h("span", {}, "Before"), draw(input, WB.css("--muted")), h("span", {}, "After"), output.some((x) => x !== null) ? draw(output, color) : h("em", {}, "No result yet in this stretch"), note ? h("figcaption", {}, note) : "");
  }
  /** When the server sends no picture, run the real formula on the well being looked at and show its last 120 readings. */
  function demoOf(key, code, stream, holder) {
    const show = (d) => { if (d && holder.isConnected) fill(holder, picture(d.input, d.output, WB.css("--accent"), finance() ? `${P.titleOf(d.stream)}, last 120 ${d.well} bars` : `${P.titleOf(d.stream)}, well ${d.well}, last 120 readings`)); };
    const k = `${key}|${S.well}`, had = demos.get(k); if (had) { queueMicrotask(() => show(had)); return; }
    const well = S.well;
    guard(async () => {
      const got = await api("/sandbox/calculations/preview", { method: "POST", body: { source: `${code}\noutput("before picture", ${stream})\n`, params: {}, name: "picture", well } });
      if (!got.ok) return;
      const before = got.outputs.find((o) => o.name === "before picture"), after = got.outputs[0]; if (after === before) return;
      const last = Math.max(120, after.values.length); demos.set(k, { input: before.values.slice(last - 120), output: after.values.slice(last - 120), stream, well }); show(demos.get(k));
    })();
  }

  function copyButton(text) { return h("button", { type: "button", cls: "secondary chip", onclick: async (e) => { const b = e.currentTarget; try { await navigator.clipboard.writeText(text); b.textContent = "Copied"; } catch { b.textContent = "Press Ctrl+C"; const r = document.createRange(); r.selectNodeContents(b.closest(".codes").querySelector("pre")); getSelection().removeAllRanges(); getSelection().addRange(r); } setTimeout(() => { b.textContent = "Copy"; }, 1500); } }, "Copy"); }
  function codeCard(f, stream) {
    const c = f.code_card || {}, tabs = [["Formula", c.sandbox || P.codeOf({ fid: f.id, stream: stream || WB.home(), windows: {} })], ["Python", c.python], ["Endpoint", c.endpoint], ["SQL", c.sql]].filter(([n, t]) => t && !(finance() && (n === "Endpoint" || n === "SQL"))); // those two are written for field tags
    if (finance()) tabs[0][1] = P.codeOf({ fid: f.id, stream: stream || WB.home(), windows: {} });
    const box = h("div", { cls: "codes" });
    const draw = (now) => { const text = typeof now[1] === "string" ? now[1] : JSON.stringify(now[1], null, 2), params = now[0] === "SQL" && c.sql_params;
      fill(box, h("div", { cls: "tabs", role: "tablist" }, tabs.map((t) => h("button", { type: "button", role: "tab", "aria-selected": String(t === now), onclick: () => draw(t) }, t[0])), copyButton(text)), h("pre", { tabindex: 0 }, text),
        now[0] === "Python" && c.python_note ? h("p", { cls: "note" }, c.python_note) : "", params ? h("p", { cls: "note" }, "Values to fill in: ", h("code", {}, typeof params === "string" ? params : JSON.stringify(params))) : "", h("p", { cls: "note" }, "Text to read and copy. Nothing here runs from this card.")); };
    draw(tabs[0]); return box;
  }

  // ---------------------------------------------------------------- what each card says

  const STATE_WORDS = { NORMAL: "No higher rule is true.", WATCH: "First level. Worth a look.", WARNING: "Second level. It has gone further from normal.", CRITICAL: "Top level. Needs someone now.", UNKNOWN: "A rule could not be decided, usually because readings are missing.", DOWN: "The equipment is off.", RECOVERING: "Coming back after a problem." };
  function build(id) {
    const [kind, a, b] = id.split(":");
    if (kind === "formula") {
      const f = P.formula(a); if (!f) return null;
      const tip = f.tip || {}, windows = f.windows && f.windows.length ? `Looks back ${f.windows.map((w) => WB.span(w)).join(", ")}.` : "", stream = b || (!finance() && f.preload && f.preload.stream) || WB.home();
      const holder = h("div", { cls: "picture" }), code = h("div", {}), demo = f.demo;
      if (demo && demo.input) fill(holder, picture(demo.input, demo.output, WB.css("--accent"), "Made-up signal")); else if (P.drawable(f)) { const second = P.twoStream(f) ? S.ref.tags.map((t) => t.names[0]).find((n) => n !== stream && (finance() || n === "CP" || n === "TP")) : undefined; demoOf(`f${f.id}${stream}${f.formula}`, P.withStart(P.codeOf({ fid: f.id, stream, second, windows: {} }), f, stream), stream, holder); }
      const own = P.startsFromNormal(f), misleads = tip.misleads && own ? tip.misleads.replace(/ ?(The starting limit of \d+ is an example|Check the units before using the example range of \d+ to \d+)\./, "").trim() : tip.misleads;
      return [h("h2", {}, f.name, " ", P.beta(f)), h("p", {}, inBars(f.description)), holder,
        h("dl", {}, part("High means", tip.high), part("Low means", tip.low), part("When it misleads", misleads || (f.limitations || []).map((x) => x.replace(/^\w+: /, "")).join(" ")), part("History needed", tip.history || windows), own ? part("Limits", `Start at 3 SD from this stream's own normal, from its last ${WB.span("7d")}. You can edit them.`) : "", part("On prices", P.priceNote(f.functions || []))),
        h("button", { type: "button", cls: "secondary chip", "aria-expanded": "false", onclick: (e) => { const open = !code.firstChild; fill(code, open ? codeCard(f, stream) : ""); e.currentTarget.setAttribute("aria-expanded", String(open)); } }, "Code"), code];
    }
    if (kind === "fn") {
      const f = S.fnByName[a]; if (!f) return null;
      const example = P.example(f.example), holder = h("div", { cls: "picture" }), used = (example.match(/\b[A-Z][A-Za-z]*\b/g) || []).find((n) => S.tagByName[n]), stream = used || WB.home();
      if (!/^(output|state|state_style|overlay_state|alarm|parameter|calc|group|tag)$/.test(f.name) && !/^group_/.test(f.name)) demoOf(`n${f.name}`, `X = ${WB.home()}\nY = ${finance() ? S.ref.tags[1].names[0] : "CP"}\nEXAMPLE_RESULT = ${example}\noutput("after", EXAMPLE_RESULT)`, stream, holder);
      return [h("h2", {}, h("code", {}, f.name), " ", f.library === "Beta" ? h("span", { cls: "beta" }, "Beta") : ""), h("p", {}, inBars(f.description)), holder,
        h("dl", {}, part("Write it", h("code", {}, f.syntax)), part("Example", h("code", {}, example)), part("Gives", f.returns), part("When it misleads", f.caution), part("On prices", P.priceNote([f.name])))];
    }
    if (kind === "signal") { const w = P.WORDS[a]; return w ? [h("h2", {}, h("span", { cls: `sig sig-${a}` }), " ", w[0]), h("p", {}, inBars(w[1]))] : null; }
    if (kind === "stream") {
      const t = S.tagByName[a], raw = S.raw[a], made = P.bench()[a], word = P.wordAt(a, WB.cutTime() - STEP); if (!t) return null;
      const w = WB.thisWell(), known = raw && raw.kind === "num" ? raw.values.filter((v) => v !== null) : [];
      return [h("h2", {}, t.title), t.type === "STK" ? h("p", {}, `${t.company}. Closing price in US dollars, adjusted for splits and dividends.${t.saved ? "" : " No prices are saved for it yet."}`) : t.type === "CALC" ? h("p", {}, t.built_in ? "Built in. " : t.description ? `${t.description}. ` : "", "Worked out from its code each time, so it is never out of date. Called ", h("code", {}, a), " in formulas.") : h("p", {}, `${t.unit || (t.kind === "bool" ? "True or false" : "Words")}, from device ${(w && w.devices[t.type]) || 90001}, tag ${t.field}. Called `, h("code", {}, a), " in formulas."),
        made ? h("p", {}, made.shape || made.description || "") : "",
        h("dl", {}, t.type === "CALC" ? [part("Measured inputs", (t.inputs || []).map((n) => (P.titleOf(n) === n ? n : `${P.titleOf(n)} (${n})`)).join(", ")), part("Calculated streams it uses", (t.uses || []).join(", ")), part("Code", h("pre", {}, t.source.trim()))] : "", part("Range in this file", known.length ? `${num(known.reduce((p, q) => Math.min(p, q)))} to ${num(known.reduce((p, q) => Math.max(p, q)), t.unit)}` : ""), part("Signal now", word ? `${P.WORDS[word][0]}. ${P.WORDS[word][1]}` : ""))];
    }
    if (kind === "state") {
      const s = S.result.states.find((x) => x.key === a), name = b; if (!s) return null;
      const limits = S.result.overlays.filter((o) => o.state === a).flatMap((o) => o.thresholds).filter((t) => t.state === name);
      return [h("h2", {}, h("span", { cls: "dot", style: { background: s.colors[name] } }), name), h("p", {}, STATE_WORDS[name] || `One of the states of ${a}.`),
        h("dl", {}, part("Share of this file", `${(100 * (s.share[name] || 0)).toFixed(1)}%`), part("Limits behind it", limits.length ? limits.map((t) => `${t.role} ${+t.value.toFixed(3)}${t.unit ? ` ${t.unit}` : ""}`).join(", ") : ""), part("Order", "The first true rule wins, so a more serious state always shows over a milder one."))];
    }
    if (kind === "limit") {
      const t = limitsInUse()[Number(a)]; if (!t) return null;
      const text = { enter: `${t.output} must go past this line, and stay there for the time set in the code, before ${t.state} turns on.`, clear: `${t.output} must come back past this line, and stay there, before ${t.state} turns off. It sits apart from the turn-on line so a value near the limit cannot flicker.`, limit: `${t.state} is decided by comparing ${t.output} with this line.` }[t.role];
      return [h("h2", {}, `${t.state} ${t.role}: ${+t.value.toFixed(3)}${t.unit ? ` ${t.unit}` : ""}`), h("p", {}, text), h("dl", {}, part("Drawn as", t.role === "clear" ? "Dotted line" : "Dashed line"), part("Change it", "Under the code, or in the code itself. Every limit here is a demonstration value."))];
    }
    return null;
  }
  P.tipFor = build;

  // ---------------------------------------------------------------- the key under the chart

  const limitsInUse = () => WB.calcView().overlays.flatMap((o) => o.thresholds.map((t) => ({ ...t, color: (S.result.states.find((s) => s.key === o.state) || { colors: {} }).colors[t.state] })));
  let keyNow = "";
  P.renderKey = () => {
    const R = WB.calcView(), words = new Set();
    for (const k of WB.drawn()) { const sig = k.startsWith("tag:") && S.signals && S.signals[k.slice(4)]; if (sig) for (const x of sig.intervals) if (x.state !== "LIVE" && x.state !== "UNKNOWN" && x.end > S.view.start && x.start < Math.min(S.view.end, WB.cutTime())) words.add(x.state); }
    const limits = limitsInUse(), now = JSON.stringify([R.states.map((s) => [s.key, s.names]), limits, [...words], S.theme]); if (now === keyNow) return; keyNow = now;
    const entry = (tip, mark, text) => h("span", { cls: "key-item", tabindex: 0, "data-tip": tip }, mark, text);
    fill($("key"), R.states.filter((s) => R.overlays.some((o) => o.state === s.key)).map((s) => s.names.filter((n) => s.share[n]).map((n) => entry(`state:${s.key}:${n}`, h("span", { cls: "dot", style: { background: s.colors[n] } }), n))),
      limits.map((t, i) => entry(`limit:${i}`, h("span", { cls: `limit ${t.role}`, style: { "--c": t.color } }), `${t.state} ${t.role} ${+t.value.toFixed(3)}`)),
      [...words].map((w) => entry(`signal:${w}`, h("span", { cls: `sig sig-${w}` }), P.WORDS[w] ? P.WORDS[w][0] : w)));
  };

  // ---------------------------------------------------------------- Learn

  function findDisagreement() {
    const on = S.applied.filter((a) => a.on);
    for (const d of on.filter((a) => a.fid === "B03" || a.fid === "B04")) {
      const v = on.find((a) => a.fid === "B05" && a.stream === d.stream), x = (P.done.get(d.id) || {}).out, y = v && (P.done.get(v.id) || {}).out; if (!x || !y) continue;
      const [a, b] = WB.inView(); let best = null, run = 0; // the longest stretch where one is above zero and the other below
      for (let i = a; i < b; i++) { run = x.values[i] && y.values[i] && Math.sign(x.values[i]) !== Math.sign(y.values[i]) ? run + 1 : 0; if (run && (!best || run > best.run)) best = { run, i: i - Math.floor(run / 2) }; }
      if (best) return { row: v.id, i: best.i, value: y.values[best.i] };
    }
    return null;
  }
  function renderLearn() {
    $("chk-learn").checked = S.learn;
    const host = $("learn"); if (!S.learn || !S.result || !S.view) { host.replaceChildren(); return; }
    const chart = WB.chart(), rows = WB.rows(), R = WB.calcView(), out = [], W = chart.getWidth(), at = (row, t, v) => chart.convertToPixel({ xAxisIndex: row, yAxisIndex: chart.getOption().yAxis.findIndex((y) => y.gridIndex === row) }, [t, v]);
    const x = (t) => at(0, t, 0)[0], { start: from, end: to } = S.view, view = (a) => Math.max(a, from);
    const over = R.overlays.find((o) => o.style.startsWith("background")), state = over && R.states.find((s) => s.key === over.state);
    if (state) { const wide = state.intervals.filter((i) => i.end > from && i.start < to && i.start < WB.cutTime() && !["NORMAL", "UNKNOWN"].includes(i.state)).sort((a, b) => (b.end - b.start) - (a.end - a.start))[0]; if (wide) out.push({ x: x((view(wide.start) + Math.min(wide.end, to)) / 2), y: rows[P.stateRow || 0].top + rows[P.stateRow || 0].height * 0.38, text: `This colored band is the state. Here it was ${wide.state}.` }); }
    rows.forEach((r, i) => {
      if (r.type !== "main") return;
      const t = limitsInUse().filter((l) => r.keys.includes(`out:${l.output}`)).sort((a, b) => b.value - a.value)[0];
      if (t && !out.some((o) => o.limit)) { const s = S.series[`out:${t.output}`], yi = chart.getOption().yAxis.findIndex((y, k) => y.gridIndex === i && (r.axes[k - chart.getOption().yAxis.findIndex((z) => z.gridIndex === i)] || {}).id === s.axis), p = chart.convertToPixel({ xAxisIndex: i, yAxisIndex: yi }, [from + (to - from) * 0.78, t.value]); if (p && p[1] > r.top && p[1] < r.top + r.height) out.push({ x: p[0], y: p[1], text: `This line is the limit that ${t.role === "clear" ? "turns off" : "turns on"} ${t.state}.`, limit: true }); }
      for (const name of r.streams) for (const [word, text] of [["NO_SIGNAL", "This is a gap. Nothing arrived, so no line is drawn."], ["BRIEF_GAP", "A short gap. The line breaks and the state is held."], ["FROZEN", "The readings stopped changing here. Check the sensor."], ["EXPECTED_DOWN", "The equipment was shut in or idle, so this is expected."]]) {
        const sig = S.signals && S.signals[name], g = sig && sig.intervals.find((z) => z.state === word && z.end > from && z.start < to && z.start < WB.cutTime()); if (g && !out.some((o) => o.word === word)) out.push({ x: x((view(g.start) + Math.min(g.end, to)) / 2), y: r.top + r.height * 0.7, text, word });
      }
    });
    const f = rows.findIndex((r) => r.formula && !r.message && (r.values || r.state)); if (f >= 0) out.push({ x: x(from + (to - from) * 0.25), y: rows[f].top + rows[f].height / 2, text: rows[f].values ? "This lane is what the formula gives, lined up in time with the stream above." : "This strip is a yes or no answer. Color means yes." });
    const no = findDisagreement(); if (no) { const i = rows.findIndex((r) => r.id === no.row), p = i >= 0 && at(i, S.result.start + no.i * STEP, no.value); if (p) out.push({ x: p[0], y: p[1], text: "Here the delta and the speed disagree: one says up, the other down." }); }
    if (!out.length) out.push({ x: W / 2, y: rows[0].top + 20, text: "Nothing to point at in this view. Turn on a formula, or zoom to a state change." });
    const placed = [];
    fill(host, out.map((o) => {
      const w = 190, left = Math.max(4, Math.min(W - w - 4, o.x + 14)); let top = Math.max(4, o.y - 44);
      for (let tries = 0; tries < 12; tries++) { const hit = placed.find((p) => left < p.left + w && left + w > p.left && top < p.top + 46 && top + 46 > p.top); if (!hit) break; top = hit.top + 50; }
      placed.push({ left, top });
      return [h("span", { cls: "pin", style: { left: `${o.x}px`, top: `${o.y}px` } }), h("span", { cls: "learn-label", style: { left: `${left}px`, top: `${top}px`, width: `${w}px` } }, o.text)];
    }));
  }
  let learnSoon = 0;
  hooks.draw.push(() => { cancelAnimationFrame(learnSoon); learnSoon = requestAnimationFrame(renderLearn); });
  $("chk-learn").addEventListener("change", (e) => { S.learn = e.target.checked; WB.remember(); renderLearn(); });
  hooks.theme.push(() => { keyNow = ""; if (S.result) P.renderKey(); P.hideTip(); });
  hooks.well.push(() => P.hideTip());
  hooks.signedOut.push(() => P.hideTip());
});
