"use strict";
/* Calculated streams: a saved result that behaves like a measured stream. The server keeps the code and works out the values.
   This file saves, edits and deletes them, reloads the list, and asks for the second stream when a formula needs two. */
(window.FDS_PARTS = window.FDS_PARTS || []).push((WB) => {
  const { S, $, h, fill, api, guard, hooks, matches } = WB, P = S.page;
  const NAME = /^[A-Za-z][A-Za-z0-9_]{1,39}$/;
  const suggest = (text) => text.toUpperCase().replace(/[^A-Z0-9]+/g, "_").replace(/^[^A-Z]+/, "").slice(0, 40).replace(/_+$/, "");
  P.canSave = () => S.ref.tags.some((t) => t.type === "CALC") || Boolean(S.opsRef && S.opsRef.tags.some((t) => t.type === "CALC")); // an older server has none of these routes

  /** The streams list again, after one was added, changed or removed. Everything worked out from calculated streams is asked for afresh. */
  async function reload() {
    await WB.reloadTags();
    for (const k of Object.keys(S.series)) if (k.startsWith("tag:") && !S.tagByName[k.slice(4)]) delete S.series[k];
    const calc = new Set(S.ref.tags.filter((t) => t.type === "CALC").flatMap((t) => t.names));
    for (const n of Object.keys(S.raw)) if (calc.has(n) || !S.tagByName[n]) delete S.raw[n];
    P.keepKnown(); for (const a of S.applied) if (calc.has(a.stream) || calc.has(a.second)) P.done.delete(a.id);
    S.signals = null; WB.dropEmptyAxes(); await WB.loadRaw(); await WB.run();
  }

  /** Ask for a name and save code as a stream. The server's own words are shown when it says no, and the name can be fixed in place. */
  async function saveAs({ source, params, description, wish }) {
    const made = await WB.box((close) => {
      const name = h("input", { value: suggest(wish), maxlength: 40, autocomplete: "off", spellcheck: false, style: { width: "100%" } }), bad = h("p", { cls: "step-error", role: "alert" }), go = h("button", { type: "submit" }, "Save stream");
      return h("form", { onsubmit: async (e) => {
        e.preventDefault(); const n = name.value.trim(); bad.textContent = "";
        if (!NAME.test(n)) { bad.textContent = "Use 2 to 40 letters, digits or underscores, starting with a letter."; name.focus(); return; }
        go.disabled = true;
        try { close(await api("/sandbox/streams", { method: "POST", body: { name: n, source, params: params || {}, title: "", description: description || "", well: S.well } })); } catch (x) { if (x.name === "AbortError") { close(null); return; } bad.textContent = x.message; go.disabled = false; name.focus(); }
      } }, h("h2", {}, "Save as stream"), h("p", {}, `It joins the Calculated group, and any formula can run on it.${WB.finance() ? "" : " It follows the well you open."}`), h("label", { cls: "field" }, "Name", name), bad,
        h("div", { cls: "bar", style: { "margin-top": "12px" } }, go, h("button", { type: "button", cls: "secondary", onclick: () => close(null) }, "Cancel")));
    });
    if (!made) return null;
    const name = made.names[0]; await reload(); await P.setStream(name, true); P.showStream(name);
    say(`Saved ${name}. It is on, under Calculated.`); return name;
  }
  function say(text) { WB.banner(text); setTimeout(() => { if ($("banner").textContent.startsWith(text)) WB.banner(""); }, 6000); }

  P.saveItem = guard(async (item) => {
    const f = P.formula(item.fid), got = P.done.get(item.id); if (!got || !got.code) throw new Error("This formula has not finished running.");
    await saveAs({ source: got.code, params: item.params, wish: `${item.stream} ${f.name}`, description: `${f.name} on ${P.titleOf(item.stream)}${item.second ? ` with ${P.titleOf(item.second)}` : ""}` });
  });
  P.saveCode = (source, wish) => saveAs({ source, params: {}, wish, description: "Made in the builder" });
  P.changeStream = async (name, source) => {
    const t = S.tagByName[name]; if (!t) throw new Error(`${name} is no longer there. Save it as a new stream.`);
    await api(`/sandbox/streams/${encodeURIComponent(name)}`, { method: "PUT", body: { name, source, params: {}, title: t.title === name ? "" : t.title, description: t.description || "", well: S.well } });
    await reload(); say(`Changed ${name}. Everything built on it follows.`);
  };
  P.deleteStream = guard(async (name) => {
    const n = S.applied.filter((a) => a.stream === name || a.second === name).length;
    if (!(await WB.confirmBox(`Delete ${name}?`, n ? `${n} formula${n > 1 ? "s" : ""} on your chart use${n > 1 ? "" : "s"} it and will be taken off.` : "It is removed from the streams list."))) return;
    await api(`/sandbox/streams/${encodeURIComponent(name)}`, { method: "DELETE" }); // when something depends on it, the server's message names it
    P.forgetStream(name); await reload(); WB.remember(); say(`Deleted ${name}.`);
  });

  /** The second stream, Y, for a formula on two. Resolves to its name, or null. */
  P.askSecond = (f, stream) => WB.box((close) => {
    const list = h("div", { cls: "pick" }), q = h("input", { type: "search", placeholder: "Search streams", "aria-label": "Search streams", style: { width: "100%" } });
    const group = (t) => P.GROUPS[t.type] || "";
    const update = () => fill(list, S.ref.tags.filter((t) => t.kind === "num" && t.names[0] !== stream && matches(q.value, [t.title, group(t), t.unit, ...t.names].join(" "))).map((t) => h("button", { type: "button", "data-second": t.names[0], onclick: () => close(t.names[0]) }, `${t.title}${t.unit ? ` (${t.unit})` : ""}  `, h("span", { cls: "note" }, `${group(t)}, ${t.names[0]} in code`))));
    q.addEventListener("input", update); update();
    return [h("h2", {}, `${f.name}: pick the second stream`), h("p", {}, `The first one, X, is ${P.titleOf(stream)}. This one is Y.`), q, list, h("button", { type: "button", cls: "secondary", onclick: () => close(null) }, "Cancel")];
  });
});
