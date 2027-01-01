"use strict";
/* Live now: the live worker's own readings (GET /stream with mode=worker), drawn on a moving window as they arrive.

   This is not Replay. Replay steps through the history file on its 15-minute grid. Here every reading keeps the time the worker gave it,
   so a 2-second stream and a 30-second stream each move at their own pace. No formula runs in the browser, and no history is mixed in. */
(window.FDS_PARTS = window.FDS_PARTS || []).push((WB) => {
  const { S, $, h, fill, api, guard, num, hooks, css } = WB, P = S.page;
  const WINDOWS = { "2 min": 120, "5 min": 300, "15 min": 900, "1 hour": 3600 }, MOST = 44; // the server takes 44 streams on one connection
  const START = ".\\.venv\\Scripts\\python.exe -X utf8 start_beta.py";
  const data = new Map(); // stream -> [[time, value], ...]
  let feed = null, chart = null, clock = null, span = 300, held = null, painted = 0;

  const finance = () => Boolean(WB.finance && WB.finance());
  const clockTime = (t, full) => { const d = new Date(t), two = (x) => String(x).padStart(2, "0"); return `${full ? `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ` : ""}${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`; };
  const ago = (ms) => (ms < 1500 ? "1 s" : ms < 120000 ? `${Math.round(ms / 1000)} s` : ms < 7200000 ? `${Math.round(ms / 60000)} min` : `${Math.round(ms / 3600000)} hours`);
  const isOn = (n) => P.isOn(n), titleOf = (n) => P.titleOf(n);
  /** The right edge of the window. It glides between readings, and stands still if they stop. */
  const edge = () => held ?? (feed.latest ? feed.latest + Math.min(3000, Date.now() - feed.seen) : Date.now());
  /** Usual time between a stream's readings, learned from the readings themselves. */
  function every(list) { const gaps = []; for (let i = Math.max(1, list.length - 20); i < list.length; i++) gaps.push(list[i][0] - list[i - 1][0]); return gaps.length ? gaps.sort((a, b) => a - b)[gaps.length >> 1] : null; }
  function lastOf(name) { const list = data.get(name); return list && list.length ? list[list.length - 1] : null; }

  // ---------------------------------------------------------------- the feed

  function wanted() {
    const all = S.ref.tags.filter((t) => t.type !== "CALC").map((t) => t.names[0]).filter((n) => !feed.without.has(n)); // calculated streams come from the server's history
    return [...all.filter(isOn), ...all.filter((n) => !isOn(n))].slice(0, MOST);
  }
  function take(block) {
    let id = null, event = "", body = "";
    for (const row of block.split(/\r?\n/)) { const m = row.match(/^(id|event|data):\s?(.*)$/); if (!m) continue; if (m[1] === "data") body += m[2]; else if (m[1] === "event") event = m[2].trim(); else id = m[2].trim(); }
    if (!body) return; const got = JSON.parse(body); feed.heard = Date.now();
    if (event === "hello") {
      if (got.mode !== "worker") throw Object.assign(new Error("This server replays history here. It has no live worker feed."), { final: true });
      feed.worker = got.start; return;
    }
    if (event !== "reading") return;
    feed.last = id || String(got.time); feed.latest = Math.max(feed.latest || 0, got.time); feed.seen = Date.now(); feed.fresh = true;
    for (const [n, v] of Object.entries(got.values || {})) {
      let list = data.get(n); if (!list) data.set(n, list = []);
      if (!list.length || got.time > list[list.length - 1][0]) list.push([got.time, v]);
    }
  }
  async function listen(mine) {
    while (feed === mine) {
      mine.stop = new AbortController(); let wait = Math.min(15000, 500 * 2 ** mine.tries);
      try {
        const url = new URL("/sandbox/stream", location.origin); mine.names = wanted();
        url.search = new URLSearchParams({ companyId: S.company, well: S.well, tags: mine.names.join(","), mode: "worker" });
        const res = await fetch(url, { signal: mine.stop.signal, headers: { Authorization: `Bearer ${S.token}`, Accept: "text/event-stream", "Last-Event-ID": mine.last || String(Date.now() - span * 1000) } });
        if (feed !== mine) return;
        if (res.status === 401) { leave(); await api("/sandbox/layouts"); return; } // lets the page's own sign-in handling take over
        if (res.status === 422) {
          const text = JSON.stringify((await res.json().catch(() => ({}))).detail || ""), bad = mine.names.filter((n) => new RegExp(`\\b${n}\\b`).test(text));
          if (bad.length && bad.length < mine.names.length) { bad.forEach((n) => mine.without.add(n)); continue; } // this stream has no live readings; ask again without it
          throw Object.assign(new Error("This server has no live worker feed."), { final: true });
        }
        if (res.status === 503) { mine.missing = true; mine.open = false; wait = 5000; throw new Error("The live worker is not running"); }
        if (res.status === 404 || res.status === 405) throw Object.assign(new Error("This server has no live worker feed."), { final: true });
        if (!res.ok) throw new Error(`The server answered ${res.status}`);
        mine.open = true; mine.missing = false; mine.heard = Date.now(); let text = "";
        const reader = res.body.getReader(), decode = new TextDecoder();
        for (;;) {
          const { value, done } = await reader.read(); if (done) break;
          text += decode.decode(value, { stream: true }); let at;
          while ((at = text.search(/\r?\n\r?\n/)) >= 0) { const block = text.slice(0, at); text = text.slice(at).replace(/^\r?\n\r?\n/, ""); if (feed !== mine) return; take(block); }
          mine.tries = 0;
        }
      } catch (e) { if (feed !== mine) return; if (e.final) { mine.open = false; mine.error = e.message; show(); return; } console.info("Live now:", e.message); }
      if (feed !== mine) return;
      mine.open = false; mine.tries += 1; show();
      await new Promise((go) => setTimeout(go, wait));
    }
  }
  function connect() {
    if (feed && feed.stop) feed.stop.abort();
    data.clear(); held = null; feed = { last: null, latest: null, seen: 0, heard: 0, open: false, tries: 0, without: new Set(), missing: false, error: null, span };
    const mine = feed; listen(mine).catch((e) => WB.banner(e.message, true)); render();
  }

  // ---------------------------------------------------------------- in and out

  function enter() {
    if (feed || finance()) return;
    if (S.cut !== null) $("btn-stop").click(); // leaves Replay first, so the two are never on together
    S.live = true; $("app").classList.add("live-now"); $("now-bar").hidden = $("now").hidden = false; switches(); connect();
    clock = setInterval(guard(async () => { if (!feed) return; trim(); render(); }), 1000);
  }
  function leave() {
    if (!feed) return; if (feed.stop) feed.stop.abort(); feed = null; clearInterval(clock); data.clear(); held = null; S.live = false;
    $("app").classList.remove("live-now"); $("now-bar").hidden = $("now").hidden = true; switches();
    if (S.result && S.token) { WB.draw(); P.renderStreams(true); }
  }
  function trim() { const from = edge() - span * 1000 - 120000; for (const list of data.values()) { let i = 0; while (i < list.length && list[i][0] < from) i++; if (i) list.splice(0, i); } }
  function switches() {
    $("time-mode").hidden = finance();
    fill($("time-mode"), h("button", { type: "button", "aria-pressed": String(!S.live), onclick: leave }, "History"), h("button", { type: "button", "aria-pressed": String(Boolean(S.live)), onclick: enter }, "Live now"));
    if (S.live) fill($("now-bar"), h("span", { cls: "mode now-mode", id: "now-mode" }, "CONNECTING"),
      h("div", { cls: "seg", role: "group", "aria-label": "Live window" }, Object.entries(WINDOWS).map(([name, s]) => h("button", { type: "button", "aria-pressed": String(s === span), onclick: () => { const more = s > feed.span; span = s; switches(); if (more) connect(); else render(); } }, name))),
      h("button", { type: "button", cls: "secondary chip", id: "now-hold", "aria-pressed": String(held !== null), onclick: () => { held = held === null ? edge() : null; switches(); render(); } }, held === null ? "Hold the picture" : "Catch up"),
      h("span", { id: "now-text", cls: "note" }));
  }

  // ---------------------------------------------------------------- drawing

  function status() {
    if (feed.error) return ["stopped", "NOT LIVE", feed.error];
    if (feed.missing) return ["stopped", "NOT LIVE", "The live worker is not running."];
    if (!feed.latest) { const old = feed.worker && Date.now() - feed.worker > 60000; return old ? ["stopped", "STOPPED", `The worker's last reading was ${ago(Date.now() - feed.worker)} ago.`] : [feed.tries ? "stopped" : "late", feed.tries ? "RECONNECTING" : "CONNECTING", ""]; }
    const age = Date.now() - feed.latest, text = `Newest reading ${ago(age)} ago, at ${clockTime(feed.latest)}.`;
    if (!feed.open) return ["stopped", "RECONNECTING", text];
    return age > 60000 ? ["stopped", "STOPPED", text] : age > 10000 ? ["late", "LATE", text] : ["live", "LIVE NOW", text];
  }
  function show() {
    if (!feed || !$("now-mode")) return; const [state, word, text] = status();
    $("now-mode").textContent = held === null || state !== "live" ? word : "HELD"; $("now-mode").className = `mode now-mode now-${held === null ? state : "late"}`; $("now-text").textContent = text;
    const some = S.applied.some((a) => a.on) || S.ref.tags.some((t) => t.type === "CALC" && isOn(t.names[0])), on = lanes(), note = $("now-note");
    fill(note, feed.missing ? [h("p", {}, h("strong", {}, "The live worker is not running. "), "Stop this server with Ctrl+C in its window. Then start the full Beta, which runs the page and the worker together:"), h("pre", {}, START), h("p", { cls: "note" }, "If it prints another address, open that one. This page keeps checking.")]
      : feed.error ? h("p", {}, feed.error) : !on.length ? h("p", {}, "Switch on a stream in the list to see it arrive.") : "",
    some && !feed.missing ? h("p", { cls: "note" }, "Formulas and calculated streams are not drawn here yet, because the server does not send their results on live readings. They are all under History.") : "");
  }
  const lanes = () => S.ref.tags.filter((t) => t.type !== "CALC" && isOn(t.names[0])).map((t) => ({ ...t, name: t.names[0] }));
  const shown = (v, unit) => (v === null ? "no reading" : typeof v === "number" ? num(v, unit) : typeof v === "boolean" ? (v ? "On" : "Off") : String(v).replace(/_/g, " ").toLowerCase());

  function draw() {
    const on = lanes(), box = $("now-chart"), empty = !on.length || (!feed.latest && !data.size); box.hidden = empty; if (empty) return;
    const TOP = 8, FOOT = 30, HEAD = 22, small = 26, strips = on.filter((t) => t.kind !== "num").length, numbers = on.length - strips, room = Math.max(300, innerHeight - box.getBoundingClientRect().top - scrollY - 60);
    const tall = numbers ? Math.max(92, Math.min(260, (room - TOP - FOOT - strips * (HEAD + small + 6)) / numbers - HEAD - 6)) : 0, height = TOP + FOOT + on.reduce((sum, t) => sum + HEAD + 6 + (t.kind === "num" ? tall : small), 0);
    box.style.height = `${Math.round(height)}px`;
    if (!chart) chart = echarts.init(box, null, { renderer: "canvas" }); if (chart.getWidth() !== box.clientWidth || chart.getHeight() !== box.clientHeight) chart.resize();
    const text = css("--text"), muted = css("--muted"), line = css("--line"), to = edge(), from = to - span * 1000, grid = [], xAxis = [], yAxis = [], series = [], title = []; let y = TOP;
    on.forEach((t, i) => {
      const list = data.get(t.name) || [], isNumber = t.kind === "num", color = WB.colorOf(S.series[`tag:${t.name}`]), last = lastOf(t.name), pace = every(list), high = isNumber ? tall : small, foot = i === on.length - 1;
      title.push({ text: `{a|${t.title}}  {b|${!feed.latest ? "" : feed.without.has(t.name) ? "has no live readings" : !last ? "no readings in this window" : shown(last[1], t.unit)}}  {c|${pace ? `every ${Math.round(pace / 1000)} s` : ""}}`, left: 58, top: y + 2, padding: 0, textStyle: { rich: { a: { color: text, fontSize: 12, fontWeight: 600 }, b: { color, fontSize: 12, fontWeight: 600 }, c: { color: muted, fontSize: 11 } } } });
      grid.push({ left: 58, right: 20, top: y + HEAD, height: high });
      xAxis.push({ type: "time", gridIndex: i, min: from, max: to, axisLine: { lineStyle: { color: line } }, axisTick: { show: foot }, splitLine: { show: isNumber, lineStyle: { color: line } }, axisLabel: { show: foot, color: muted, fontSize: 11, hideOverlap: true, showMinLabel: false, showMaxLabel: false, formatter: (v) => clockTime(v) }, axisPointer: { label: { show: false } } });
      yAxis.push(isNumber ? { type: "value", gridIndex: i, scale: true, splitNumber: 3, axisLabel: { color: muted, fontSize: 10, hideOverlap: true }, splitLine: { lineStyle: { color: line } } } : { type: "value", gridIndex: i, min: 0, max: 1, show: false });
      const points = []; list.forEach((p, k) => { if (k && pace && p[0] - list[k - 1][0] > pace * 3) points.push([p[0] - 1, null]); points.push(p); }); // a silence breaks the line instead of being drawn across
      if (isNumber) series.push({ id: t.name, type: "line", xAxisIndex: i, yAxisIndex: i, data: points, showSymbol: span <= 300, symbol: "circle", symbolSize: 4, lineStyle: { width: 1.6, color }, itemStyle: { color }, connectNulls: false });
      else {
        const spans = []; list.forEach((p, k) => { const end = k + 1 < list.length ? list[k + 1][0] : Math.min(to, p[0] + (pace || 30000)), was = spans[spans.length - 1]; if (was && was[2] === p[1]) was[1] = end; else spans.push([p[0], end, p[1]]); });
        const on1 = spans.length ? spans[0][2] : null;
        series.push({ id: t.name, type: "custom", xAxisIndex: i, yAxisIndex: i, data: spans.map((s) => [s[0], s[1]]), encode: { x: [0, 1] }, clip: true, renderItem: (q, p) => {
          const s = spans[q.dataIndex]; if (!s) return null; const b = q.coordSys, x0 = Math.max(p.coord([s[0], 0])[0], b.x), x1 = Math.min(p.coord([s[1], 0])[0], b.x + b.width); if (x1 <= x0) return null; const label = shown(s[2]);
          return { type: "group", children: [{ type: "rect", shape: { x: x0, y: b.y + 4, width: x1 - x0, height: b.height - 8, r: 2 }, style: { fill: s[2] === null ? line : color, opacity: s[2] === null ? 1 : s[2] === on1 ? 0.35 : 0.8 } }, ...(x1 - x0 > label.length * 7 + 8 ? [{ type: "text", style: { text: label, x: (x0 + x1) / 2, y: b.y + b.height / 2, textAlign: "center", textVerticalAlign: "middle", fill: text, fontSize: 11 } }] : [])] };
        } });
      }
      y += HEAD + high + 6;
    });
    chart.setOption({ animation: false, backgroundColor: "transparent", title, grid, xAxis, yAxis, series, axisPointer: { link: [{ xAxisIndex: "all" }] },
      tooltip: { trigger: "axis", confine: true, axisPointer: { type: "line", lineStyle: { color: muted } }, backgroundColor: css("--panel"), borderColor: line, padding: 10, formatter: tip } }, { replaceMerge: ["series", "xAxis", "yAxis", "grid", "title"] });
  }
  /** Each stream's own latest reading at the pointer, with its own time, because the streams do not tick together. */
  function tip(params) {
    const at = Number((Array.isArray(params) ? params[0] : params).axisValue); if (!feed || Number.isNaN(at)) return "";
    return h("div", { cls: "tip" }, h("strong", {}, clockTime(at, true)), lanes().map((t) => {
      const list = data.get(t.name) || []; let p = null; for (const x of list) { if (x[0] > at + 500) break; p = x; }
      return h("div", { cls: "row" }, h("span", {}, h("span", { cls: "dot", style: { background: WB.colorOf(S.series[`tag:${t.name}`]) } }), t.title), h("b", {}, p ? shown(p[1], t.unit) : "none yet", p ? h("small", { cls: "note" }, ` at ${clockTime(p[0])}`) : ""));
    }));
  }
  /** Live values in the streams list. Only the text, picture and dot change, so a click is never lost to a redraw. */
  function paint() {
    if (!feed) return;
    for (const t of S.ref.tags) {
      if (t.type === "CALC") continue;
      const name = t.names[0], btn = document.querySelector(`#streams [data-focus="s:${CSS.escape(name)}"]`), row = btn && btn.closest(".stream"); if (!row) continue;
      const list = data.get(name) || [], last = lastOf(name), pace = every(list), quiet = last && feed.latest - last[0] > Math.max(10000, (pace || 30000) * 3), word = !last ? "none" : last[1] === null || quiet ? "NO_SIGNAL" : "LIVE";
      const value = row.querySelector(".value"), dot = row.querySelector(".sig"), old = row.querySelector(".spark"), color = isOn(name) ? P.colorFor(name) : css("--muted");
      fill(value, !last ? (feed.without.has(name) ? "not live" : feed.names && !feed.names.includes(name) ? "off" : "…") : shown(last[1]), t.unit && last && last[1] !== null ? h("small", {}, ` ${t.unit}`) : ""); value.className = `value${quiet ? " old" : ""}`; value.title = last ? `Live reading at ${clockTime(last[0])}` : "No live reading yet";
      dot.className = `sig sig-${word}`; dot.removeAttribute("data-tip"); dot.setAttribute("aria-label", word === "LIVE" ? "Live readings are arriving" : word === "NO_SIGNAL" ? "No live signal" : "No live reading yet");
      if (t.kind === "num") { const from = edge() - span * 1000, pic = P.spark(list.filter((p) => p[0] >= from).map((p) => p[1]), color, 40, 18); pic.classList.add("spark"); if (old) old.replaceWith(pic); } else if (old) old.replaceChildren();
    }
    for (const el of document.querySelectorAll("#streams .applied .value, #streams .calc-row .value")) { el.textContent = "history"; el.title = "This result comes from the history file. Live formula results are not sent yet."; }
    painted += 1;
  }
  function render() { if (!feed) return; show(); draw(); paint(); }
  P.drawNow = () => {
    P.renderStreams(true);
    if (feed && feed.names && lanes().some((t) => !feed.names.includes(t.name) && !feed.without.has(t.name))) connect(); // one connection carries 44 streams, so a stream outside it needs a new one
    else render();
  };
  P.nowState = () => feed && { latest: feed.latest, open: feed.open, painted };

  hooks.enter.push(switches);
  hooks.well.push(() => { if (feed) connect(); });
  hooks.theme.push(() => { if (feed) render(); });
  hooks.signedOut.push(leave);
  if (hooks.mode) hooks.mode.push(() => { leave(); switches(); });
  new ResizeObserver(() => { if (feed && chart) draw(); }).observe($("now"));
});
