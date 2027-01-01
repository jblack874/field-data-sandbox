"use strict";
/* The Operations | Finance switch. Finance puts saved stock prices through the same streams list, formulas, chart and builder.
   One bar takes one 15-minute step of the calculation language, so every window is shown as a count of bars. */
(window.FDS_PARTS = window.FDS_PARTS || []).push((WB) => {
  const { S, $, h, fill, guard, finance } = WB, P = S.page;
  const CLOCK_ONLY = new Set(["previous_contract_day", "tag", "group"]); // need a clock, a device or a group of wells

  /** Finance offers only what runs on a price: formulas that take any one stream, or any two. B28 stays with the wells. */
  P.fits = (f) => !finance() || P.oneStream(f) || (P.twoStream(f) && f.id !== "B28");
  P.fnFits = (f) => !finance() || (!CLOCK_ONLY.has(f.name) && !/^group_/.test(f.name));
  /** A function's example, with field tags swapped for tickers. */
  P.example = (text) => {
    if (!finance()) return text;
    const field = new Set([...S.opsRef.tags.flatMap((t) => t.names), ...Object.keys(S.opsRef.derived)]), used = [];
    return text.replace(/"[^"]*"|\b[A-Za-z_]\w*\b/g, (w) => { if (!field.has(w)) return w; if (!used.includes(w)) used.push(w); return S.ref.tags[used.indexOf(w) % S.ref.tags.length].names[0]; });
  };
  P.priceNote = (functions) => (finance() && functions.includes("distance") ? "Distance suits streams with a set point. A stock that keeps climbing can read high for months, and that is not a fault." : "");

  P.showInterval = () => fill($("interval"), [["hourly", "Hourly"], ["daily", "Daily"]].map(([k, name]) => h("button", { type: "button", "aria-pressed": String(S.well === k), onclick: guard(() => WB.setWell(k)) }, name)));
  P.showMode = () => {
    const on = finance();
    if ($("mode-switch")) fill($("mode-switch"), [["ops", "Operations"], ["finance", "Finance"]].map(([k, name]) => h("button", { type: "button", "aria-pressed": String(S.mode === k), onclick: guard(() => WB.setMode(k)) }, name)));
    $("well-label").hidden = on; $("interval").hidden = !on; if (on) P.showInterval();
    $("data-badge").textContent = on ? "Real prices, saved on this computer" : "All data is synthetic";
    $("btn-add").textContent = on ? "+ Stock" : "+ Measurement";
    for (const o of $("sel-speed").options) { o.dataset.ops = o.dataset.ops || o.textContent; o.textContent = on ? `${o.value} bar${o.value === "1" ? "" : "s"} per second` : o.dataset.ops; }
    P.noPrices();
  };
  /** True, with the command on the page, when Finance has nothing to draw. */
  P.noPrices = () => {
    const none = finance() && !S.ref.market.saved, box = $("market-empty"); $("app").classList.toggle("no-prices", none); box.hidden = !none; if (!none) return false;
    fill(box, h("h2", {}, `No ${S.well} prices are saved yet`), h("p", {}, "Finance draws prices saved on this computer. In the VS Code terminal, in this project's folder, run:"),
      h("pre", {}, S.ref.market.commands.join("\n")), h("p", {}, "It needs the internet. Prices stay in the market_data folder and never go to GitHub."),
      h("button", { type: "button", onclick: guard(() => WB.setWell(S.well)) }, "Check again"));
    return true;
  };
});
