"use strict";
/* Replay over the server's feed (GET /stream) and the service strip (GET /health). With neither on the server, Replay steps through the file here.
   Real live readings are in page-now.js.

   The feed replays data the server already holds and no function looks ahead, so a result is shown once the feed reaches its time
   and equals what a live run would have given at that reading. */
(window.FDS_PARTS = window.FDS_PARTS || []).push((WB) => {
  const { S, $, h, fill, api, guard, clock: when, STEP, hooks } = WB, P = S.page;
  let feed = null, clock = null, missing = false, healthTimer = null;
  const SPEEDS = { 1: 900, 4: 3600, 24: 21600, 96: 86400 }; // the page's replay speeds, as seconds of data per second

  function show() {
    const el = $("live"); el.hidden = !feed; if (!feed) return;
    const now = Date.now(), quiet = (now - feed.seen) / 1000, due = (STEP / 1000) / feed.speed, since = feed.reading ? (now - feed.readingAt) / 1000 : null;
    const state = !feed.open ? (feed.tries > 0 ? "stopped" : "late") : feed.reading === null ? "late" : quiet > 40 ? "stopped" : since > Math.max(5, due * 2.5) ? "late" : "live";
    const word = { live: "Replaying", late: feed.reading === null ? "Connecting" : "Late", stopped: "Stopped, reconnecting" }[state];
    el.className = `live live-${state}`;
    fill(el, h("span", { cls: "live-dot" }), h("strong", {}, word), feed.reading ? ` Latest reading is from ${when(feed.reading)}, received ${since < 2 ? "just now" : since < 120 ? `${Math.round(since)} s ago` : `${Math.round(since / 60)} min ago`}.` : "");
  }

  function take(block) {
    let id = null, event = "message", data = "";
    for (const row of block.split(/\r?\n/)) {
      const m = row.match(/^(id|event|data):\s?(.*)$/); if (!m) continue;
      if (m[1] === "data") data += (data ? "\n" : "") + m[2]; else if (m[1] === "event") event = m[2].trim(); else id = m[2].trim();
    }
    // The contract shows event and data on one line; accept that as well as the usual two lines.
    const both = event.match(/^(\w+)\s+data:\s*(.*)$/); if (both) { event = both[1]; data = both[2]; }
    if (!data) return; const body = JSON.parse(data); feed.seen = Date.now();
    if (event === "hello") { if (body.speed) feed.speed = body.speed; }
    if (event !== "reading") return;
    feed.last = id || String(body.time); feed.reading = body.time; feed.readingAt = Date.now();
    const i = Math.round((body.time - S.result.start) / STEP); if (i < 0 || i >= S.result.count) return;
    for (const [n, v] of Object.entries(body.values || {})) { const t = S.tagByName[n]; if (t && S.raw[t.names[0]]) S.raw[t.names[0]].values[i] = v; }
    if (i + 1 !== S.cut) feed.next = i + 1;
  }

  async function listen(mine) {
    while (feed === mine) {
      mine.stop = new AbortController();
      try {
        const tags = [...new Set([...Object.keys(S.series).filter((k) => k.startsWith("tag:")).map((k) => k.slice(4)), ...S.applied.map((a) => a.stream)])];
        const url = new URL("/sandbox/stream", location.origin); url.search = new URLSearchParams({ companyId: S.company, well: S.well, tags: (tags.length ? tags : [S.ref.tags[0].names[0]]).join(","), speed: mine.speed });
        const res = await fetch(url, { signal: mine.stop.signal, headers: { Authorization: `Bearer ${S.token}`, Accept: "text/event-stream", ...(mine.last ? { "Last-Event-ID": mine.last } : {}) } });
        if (res.status === 404 || res.status === 405) { missing = true; if (feed === mine) { end(); WB.renderReplay(); $("btn-play").click(); } return; }
        if (res.status === 401) { end(); await api("/sandbox/layouts"); return; } // lets the page's own sign-in handling take over
        if (!res.ok) throw new Error(`The server answered ${res.status}`);
        mine.open = true; mine.seen = Date.now(); let text = "";
        const reader = res.body.getReader(), decode = new TextDecoder();
        for (;;) {
          const { value, done } = await reader.read(); if (done) break;
          text += decode.decode(value, { stream: true }); let at;
          while ((at = text.search(/\r?\n\r?\n/)) >= 0) { const block = text.slice(0, at); text = text.slice(at).replace(/^\r?\n\r?\n/, ""); if (feed === mine) take(block); }
          mine.tries = 0;
        }
      } catch (e) { if (feed !== mine) return; console.warn("Live feed:", e.message); }
      if (feed !== mine) return;
      if (S.cut !== null && S.cut >= S.result.count) { end(); WB.renderReplay(); return; } // reached the end of the file
      mine.open = false; mine.tries += 1; show();
      await new Promise((go) => setTimeout(go, Math.min(15000, 500 * 2 ** mine.tries)));
    }
  }

  function end() { if (feed && feed.stop) feed.stop.abort(); feed = null; clearInterval(clock); if (S.playing === "feed") S.playing = null; show(); }
  /** True when the live feed has taken over. False means: use the built-in replay. */
  P.startFeed = () => {
    if (missing || WB.finance() || !P.contract2()) return false;
    feed = { speed: SPEEDS[$("sel-speed").value] || 3600, last: String(S.result.start + (S.cut - 1) * STEP), reading: null, readingAt: 0, seen: Date.now(), open: false, tries: 0, next: null };
    S.playing = "feed"; const mine = feed; listen(mine).catch((e) => WB.banner(e.message, true));
    clock = setInterval(() => { if (feed !== mine) return; if (mine.next !== null && mine.next !== S.cut) { const to = mine.next; mine.next = null; WB.moveReplay(to); } show(); }, 250); show(); return true;
  };
  P.stopFeed = end;
  P.liveState = () => feed && { ...feed, stop: undefined };

  // ---------------------------------------------------------------- services

  const health = guard(async () => {
    clearTimeout(healthTimer); if (!S.token) return;
    const got = await api("/sandbox/health").catch((e) => { if (e.status === 404) return null; if (e.name === "AbortError") throw e; return { down: e.message }; });
    const el = $("services"); el.hidden = !got; if (!got) return;
    const MARK = { ok: ["●", "OK"], late: ["▲", "Late"], stopped: ["■", "Stopped"], draft: ["◌", "Draft"] };
    fill(el, got.down ? h("span", { cls: "svc svc-stopped" }, "■ ", got.down) : got.services.map((s) => { const m = MARK[s.status] || ["?", s.status], lag = s.status === "draft" ? "never run against the real service" : !s.lag_seconds ? "" : s.lag_seconds < 120 ? `${Math.round(s.lag_seconds)} s behind` : `${Math.round(s.lag_seconds / 60)} min behind`;
      return h("span", { cls: `svc svc-${s.status}`, title: [s.note, s.last_seen ? `Last seen ${typeof s.last_seen === "number" ? when(s.last_seen) : s.last_seen}` : ""].filter(Boolean).join(" ") }, h("i", {}, m[0]), ` ${s.name} `, h("b", {}, m[1]), lag ? ` ${lag}` : ""); }));
    healthTimer = setTimeout(health, 15000);
  });
  hooks.enter.push(health);
  hooks.signedOut.push(() => { end(); clearTimeout(healthTimer); $("services").hidden = true; });
});
