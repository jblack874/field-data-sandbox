"use strict";
/* Reads and writes the small part of the calculation language that the builder's steps can show.
   It only turns text into steps and steps into text. It never runs anything: the server does that.

   A model is { stream, name, unit, main: "A", chains: { A: { src, steps } } }.
   src and every operand are one of: {t:"x"} the chosen stream, {t:"tag",v:"CP"}, {t:"num",v:3}, {t:"str",v:"6h"}, {t:"bool",v:true}, {t:"chain",v:"B"}.
   A step is {t:"fn",fn,args:{name:operand}}, {t:"op",op,other:operand} or {t:"not"}. */
window.FDS_LANG = (() => {
  class CannotShow extends Error {}
  const no = (why) => { throw new CannotShow(why); };
  const COMPARE = ["<", "<=", ">", ">=", "==", "!="];

  function tokens(text) {
    const out = [], re = /[ \t]+|#[^\n]*|(\r?\n)|("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|(\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+)|([A-Za-z_]\w*)|(\*\*|<=|>=|==|!=|[-+*\/%<>=(),\[\]])/gy;
    let depth = 0, at = 0, line = 1;
    while (at < text.length) {
      re.lastIndex = at; const m = re.exec(text); if (!m) no(`line ${line} has something the steps cannot show`);
      at = re.lastIndex;
      if (m[1]) { line += 1; if (!depth) out.push({ k: "end", line: line - 1 }); } else if (m[2]) out.push({ k: "str", v: m[2].slice(1, -1).replace(/\\(.)/g, "$1"), line });
      else if (m[3]) out.push({ k: "num", v: Number(m[3]), line }); else if (m[4]) out.push({ k: "name", v: m[4], line });
      else if (m[5]) { if ("([".includes(m[5])) depth += 1; if (")]".includes(m[5])) depth -= 1; out.push({ k: m[5], line }); }
    }
    out.push({ k: "end", line }); return out;
  }

  function parse(text) {
    const ts = tokens(text); let i = 0;
    const peek = (k, v) => ts[i] && ts[i].k === k && (v === undefined || ts[i].v === v), take = (k) => { if (!peek(k)) no(`line ${(ts[i] || {}).line || "?"} is not finished`); return ts[i++]; };
    const word = (w) => ts[i] && ts[i].k === "name" && ts[i].v.toUpperCase() === w && (ts[i].v === w || ts[i].v === w.toLowerCase());
    const chain = (next, ops) => () => { let a = next(); while (ts[i] && ops.includes(ts[i].k)) { const op = ts[i++].k; a = { k: "op", op, a, b: next() }; } return a; };
    const or = () => { let a = and(); while (word("OR")) { i++; a = { k: "op", op: "OR", a, b: and() }; } return a; };
    const and = () => { let a = not(); while (word("AND")) { i++; a = { k: "op", op: "AND", a, b: not() }; } return a; };
    const not = () => { if (word("NOT")) { i++; return { k: "not", a: not() }; } return compare(); };
    const compare = () => { const a = sum(); if (ts[i] && COMPARE.includes(ts[i].k)) { const op = ts[i++].k, b = sum(); if (ts[i] && COMPARE.includes(ts[i].k)) no("a comparison compares two things at a time"); return { k: "op", op, a, b }; } return a; };
    const unary = () => { if (peek("-")) { i++; const a = unary(); return a.k === "num" ? { k: "num", v: -a.v } : { k: "op", op: "*", a, b: { k: "num", v: -1 } }; } if (peek("+")) { i++; return unary(); } return power(); };
    const power = () => { const a = atom(); if (peek("**")) { i++; return { k: "op", op: "**", a, b: unary() }; } return a; };
    const product = chain(unary, ["*", "/", "%"]), sum = chain(product, ["+", "-"]);
    const atom = () => {
      if (peek("num") || peek("str")) { const t = ts[i++]; return { k: t.k, v: t.v }; }
      if (peek("(")) { i++; const a = or(); take(")"); return a; }
      if (!peek("name")) no(`line ${(ts[i] || {}).line || "?"} has something the steps cannot show`);
      const name = ts[i++].v; if (!peek("(")) return name === "True" || name === "False" ? { k: "bool", v: name === "True" } : { k: "name", v: name };
      i++; const args = [], named = {};
      while (!peek(")")) { if (peek("name") && ts[i + 1].k === "=") { const n = ts[i].v; i += 2; named[n] = or(); } else args.push(or()); if (!peek(")")) take(","); }
      i++; return { k: "call", fn: name, args, named };
    };
    const lines = [];
    while (i < ts.length) {
      if (peek("end")) { i++; continue; }
      if (peek("name") && ["def", "return", "if", "for", "while", "import", "from"].includes(ts[i].v)) no(`"${ts[i].v}" is not something the steps can show`);
      if (peek("name") && ts[i + 1] && ts[i + 1].k === "=") { const name = ts[i].v; i += 2; lines.push({ name, value: or() }); } else lines.push({ value: or() });
      if (!peek("end")) no(`line ${ts[i].line} has something the steps cannot show`);
    }
    return lines;
  }

  /** Code to steps. fns are the server's functions by name, isTag says whether a name is a stream. options.params turns parameter() lines into plain numbers. */
  function toModel(text, fns, isTag, options = {}) {
    const lines = parse(text), defs = new Map(), uses = {}, outs = [];
    let stream = null;
    for (const l of lines) {
      if (l.name) {
        if (defs.has(l.name) || (l.name === "X" && stream)) no(`${l.name} is set twice`);
        if (l.name === "X") { if (l.value.k !== "name" || !isTag(l.value.v)) no("X must be one stream"); stream = l.value.v; continue; }
        if (l.value.k === "call" && l.value.fn === "parameter") { if (!options.params) no("parameter(...) lines are not steps"); const label = l.value.args[0].v, d = l.value.args[1] || l.value.named.default; defs.set(l.name, { k: "num", v: options.params[label] ?? (d || {}).v }); continue; }
        defs.set(l.name, l.value);
      } else if (l.value.k === "call" && l.value.fn === "output") outs.push(l.value); else no("one of the lines is not a step");
    }
    if (outs.length !== 1) no(outs.length ? "it publishes more than one result" : "it does not publish a result");
    const count = (e) => { if (!e) return; if (e.k === "name") uses[e.v] = (uses[e.v] || 0) + 1; for (const x of [e.a, e.b, ...(e.args || []), ...Object.values(e.named || {})]) count(x); };
    for (const d of defs.values()) count(d); count(outs[0]);
    for (const name of defs.keys()) if (!uses[name]) no(`${name} is worked out but never used`);

    const chains = {}, letters = new Map(), busy = new Set();
    const letterFrom = (name) => { const m = /^([A-Z])\d+$/.exec(name || ""); return m && !chains[m[1]] ? m[1] : null; };
    const fresh = (wish) => { const all = "ABCDEFGHIJKLMNOPQRSTUVWYZ".split(""), l = wish && !chains[wish] ? wish : all.find((x) => !chains[x]); if (!l) no("it has too many chains"); chains[l] = { src: null, steps: [] }; return l; };
    const shared = (name) => { if (busy.has(name)) no(`${name} depends on itself`); if (!letters.has(name)) { busy.add(name); const l = fresh(letterFrom(name)); letters.set(name, l); fillChain(l, defs.get(name)); busy.delete(name); } return letters.get(name); };
    const simple = (e) => (e.k === "num" || e.k === "str" || e.k === "bool" ? { t: e.k, v: e.v } : e.k === "name" ? (e.v === "X" ? { t: "x" } : defs.has(e.v) ? (["num", "str"].includes(defs.get(e.v).k) ? simple(defs.get(e.v)) : null) : isTag(e.v) ? { t: "tag", v: e.v } : no(`${e.v} is not a stream`)) : null);
    const operand = (e) => simple(e) || { t: "chain", v: e.k === "name" ? shared(e.v) : (() => { const l = fresh(); fillChain(l, e); return l; })() };
    function fillChain(letter, e) { const c = unroll(e); chains[letter].src = c.src; chains[letter].steps = c.steps; }
    function unroll(e) {
      const s = simple(e); if (s) { if (s.t === "str") no("text cannot start a chain"); return { src: s, steps: [] }; }
      if (e.k === "name") { if (uses[e.v] > 1) return { src: { t: "chain", v: shared(e.v) }, steps: [] }; if (busy.has(e.v)) no(`${e.v} depends on itself`); busy.add(e.v); const c = unroll(defs.get(e.v)); busy.delete(e.v); return c; }
      if (e.k === "not") { const c = unroll(e.a); c.steps.push({ t: "not" }); return c; }
      if (e.k === "op") { let { a, b, op } = e; if ((op === "*" || op === "+") && a.k === "num" && b.k !== "num") [a, b] = [b, a]; const c = unroll(a); c.steps.push({ t: "op", op, other: operand(b) }); return c; }
      const f = fns[e.fn]; if (!f) no(`${e.fn} is not a function on this server`); if (!stepFn(f)) no(`${e.fn} is not something the steps can show`);
      const ps = f.params.map((p) => p.name), args = {}, many = ps[0].startsWith("*");
      const first = e.args[0] || e.named[ps[0]]; if (!first) no(`${e.fn} needs an input`); const c = unroll(first);
      if (many) { if (e.args.length < 2) no(`${e.fn} needs two inputs`); e.args.slice(1).forEach((a, k) => { args[`more${k + 1}`] = operand(a); }); } else { e.args.slice(1).forEach((a, k) => { if (!ps[k + 1]) no(`${e.fn} has too many inputs`); args[ps[k + 1]] = operand(a); }); for (const [n, a] of Object.entries(e.named)) if (n !== ps[0]) args[n] = operand(a); }
      c.steps.push({ t: "fn", fn: f.name, args }); return c;
    }
    const out = outs[0], result = out.args[1] || out.named.value, unit = out.args[2] || out.named.unit;
    if (!out.args[0] || out.args[0].k !== "str" || !result) no("the output line needs a name and a result");
    const name = result.k === "name" ? letterFrom(result.v) : null, main = fresh(name || "A"); fillChain(main, result);
    return { stream: stream || options.stream || null, name: out.args[0].v, unit: unit && unit.v ? unit.v : "", main, chains };
  }

  /** Functions that take a stream first and give a stream back can be steps. */
  function stepFn(f) {
    if (!f || !f.params.length || /^(tag|calc|group|parameter|output|state|state_style|overlay_state|alarm)$/.test(f.name) || /^group_/.test(f.name)) return false;
    return ["num", "cond", "any"].includes(kindOf(f.params[0]));
  }
  const KIND = { "numeric stream or number": "num", "true/false stream": "cond", "any stream": "any", "one number": "number", text: "text", "group of wells": "group", "numeric streams or numbers": "num", "streams or values": "any" };
  const kindOf = (p) => (p.kind || KIND[p.type] || (/^time such as/.test(p.type) ? "span" : "any")).replace("?", "").replace(/^nums$/, "num").replace(/^anys$/, "any");
  /** A parameter's default. Comes from the server, or from the syntax line on servers that do not send it. */
  function defaultOf(f, p) {
    if (p.required) return null; if (p.default !== undefined) return p.default;
    const m = new RegExp(`[(,]\\s*${p.name}=('[^']*'|[^,)]*)`).exec(f.syntax); if (!m || m[1] === "None") return null;
    return m[1][0] === "'" ? m[1].slice(1, -1) : Number(m[1]);
  }

  const str = (v) => `"${String(v).replace(/[\\"]/g, "\\$&").replace(/[\r\n]+/g, " ")}"`;
  const number = (v) => { const t = String(v); return /e/i.test(t) ? Number(v).toFixed(12).replace(/0+$/, "") : t; };

  /** The chains a chain needs, in an order where each comes after what it uses. Throws when they go in a circle. */
  function order(model) {
    const out = [], busy = new Set();
    const visit = (l) => { if (out.includes(l)) return; if (busy.has(l)) no(`Chain ${l} uses itself. Pick another input.`); if (!model.chains[l]) no(`Chain ${l} is missing.`); busy.add(l); for (const o of inputs(model.chains[l])) if (o.t === "chain") visit(o.v); busy.delete(l); out.push(l); };
    visit(model.main); return out;
  }
  const inputs = (c) => [c.src, ...c.steps.flatMap((s) => (s.t === "op" ? [s.other] : s.t === "fn" ? Object.values(s.args) : []))].filter(Boolean);

  function stepText(s, left, write, fns) {
    if (s.t === "not") return `NOT ${left}`;
    if (s.t === "op") return `${left} ${s.op} ${write(s.other)}`;
    const f = fns[s.fn], args = [left], many = f && f.params[0].name.startsWith("*"); let named = false;
    if (many) for (const o of Object.values(s.args)) args.push(write(o));
    else for (const p of f ? f.params.slice(1) : []) { const o = s.args[p.name]; if (!o || o.v === "") { named = true; continue; } const d = defaultOf(f, p); if (!p.required && (o.t === "num" || o.t === "str") && o.v === d) { named = true; continue; } const text = write(o); args.push(named || !p.required ? `${p.name}=${text}` : text); }
    return `${s.fn}(${args.join(", ")})`;
  }

  /** Steps to code: one line per step, so every line has its own picture and its own error. */
  function toCode(model, fns) {
    const where = {}, lines = [`# ${model.name || "New formula"}`.replace(/[\r\n]+/g, " ")]; let usesX = false;
    const last = (l) => { const c = model.chains[l]; return c.steps.length ? `${l}${c.steps.length}` : write(c.src); };
    const write = (o) => { if (o.t === "x") { usesX = true; return "X"; } return o.t === "tag" ? o.v : o.t === "num" ? number(o.v) : o.t === "str" ? str(o.v) : o.t === "bool" ? (o.v ? "True" : "False") : last(o.v); };
    const body = [];
    for (const l of order(model)) { let left = write(model.chains[l].src); model.chains[l].steps.forEach((s, i) => { body.push([`${l}${i + 1} = ${stepText(s, left, write, fns)}`, { chain: l, step: i }]); left = `${l}${i + 1}`; }); }
    const end = `output(${str(model.name || "New formula")}, ${last(model.main)}${model.unit ? `, unit=${str(model.unit)}` : ""})`;
    if (usesX) lines.push(`X = ${model.stream}`);
    for (const [text, at] of body) { lines.push(text); where[lines.length] = at; }
    lines.push(end); return { code: `${lines.join("\n")}\n`, where };
  }

  /** The same steps as one line, which is how the library stores a formula. */
  function toFormula(model, fns) {
    order(model);
    const whole = (l) => { const c = model.chains[l]; let e = { text: write(c.src), plain: c.src.t !== "chain" }; if (c.src.t === "chain") e = whole(c.src.v); for (const s of c.steps) { const left = s.t === "fn" ? e.text : e.plain ? e.text : `(${e.text})`; e = { text: stepText(s, left, s.t === "fn" ? open : write, fns), plain: s.t === "fn" }; } return e; };
    const open = (o) => (o.t === "chain" ? whole(o.v).text : write(o));
    const write = (o) => { if (o.t !== "chain") return o.t === "x" ? "X" : o.t === "tag" ? o.v : o.t === "num" ? number(o.v) : o.t === "str" ? str(o.v) : o.v ? "True" : "False"; const e = whole(o.v); return e.plain ? e.text : `(${e.text})`; };
    return whole(model.main).text;
  }

  return { CannotShow, parse, toModel, toCode, toFormula, order, inputs, stepFn, kindOf, defaultOf, COMPARE };
})();
