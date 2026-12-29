// Runs the <script> of a built LANDSCAPE.html against a minimal fake DOM and prints what it drew, as JSON.
// Usage: node dashboard_harness.js <LANDSCAPE.html> [<actions.json>]
// actions.json: {"storage": {"mc-tab": "s-trust"}, "steps": [{"sort": ["t-master", "Traffic/mo"]},
//                                                             {"filter": ["q-master", "text"]}]}
// No network, no file writes. Used by tests/test_scripts.py.
"use strict";
const fs = require("fs");
const vm = require("vm");

const html = fs.readFileSync(process.argv[2], "utf8");
const actions = process.argv[3] ? JSON.parse(fs.readFileSync(process.argv[3], "utf8")) : {};
const scriptMatch = /<script>([\s\S]*?)<\/script>/.exec(html);
if (!scriptMatch) {
  console.log(JSON.stringify({ error: "no <script> block in the page" }));
  process.exit(1);
}

const decode = s => String(s)
  .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, "&");
const textOf = s => decode(String(s).replace(/<[^>]*>/g, "")).trim();

function readAttrs(el, openTag) {
  const re = /([a-zA-Z][a-zA-Z0-9-]*)="([^"]*)"/g;
  let m;
  while ((m = re.exec(openTag))) {
    const value = decode(m[2]);
    el.attrs[m[1]] = value;
    if (m[1].startsWith("data-")) el.dataset[m[1].slice(5)] = value;
  }
}

class El {
  constructor(tag, id) {
    this.tagName = tag;
    this.id = id || "";
    this._html = "";
    this._cache = {};
    this._text = "";
    this.textContent = "";
    this.dataset = {};
    this.attrs = {};
    this.children = [];
    this.onclick = null;
    this.oninput = null;
    const cls = new Set();
    this.classList = {
      toggle: (c, on) => { const v = on === undefined ? !cls.has(c) : !!on; if (v) cls.add(c); else cls.delete(c); return v; },
      add: c => { cls.add(c); },
      remove: c => { cls.delete(c); },
      contains: c => cls.has(c),
    };
  }
  set innerHTML(v) { this._html = String(v); this._cache = {}; }
  get innerHTML() { return this._html; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  appendChild(c) { this.children.push(c); return c; }
  addEventListener(type, fn) { this["on" + type] = fn; }
  focus() { El.focused = this; }
  click() { if (this.onclick) this.onclick({ target: this }); }
  // Header cells and header buttons are parsed out of innerHTML once per draw, so a handler the page
  // attaches to one of them is still there when the test clicks it.
  _headers() {
    if (!this._cache.th) {
      const ths = [], buttons = [];
      const head = (/<thead>([\s\S]*?)<\/thead>/.exec(this._html) || ["", ""])[1];
      const re = /<th\b([^>]*)>([\s\S]*?)<\/th>/g;
      let m;
      while ((m = re.exec(head))) {
        const th = new El("th");
        readAttrs(th, m[1]);
        th._text = textOf(m[2]);
        ths.push(th);
        const b = /<button\b([^>]*)>([\s\S]*?)<\/button>/.exec(m[2]);
        if (b) {
          const btn = new El("button");
          readAttrs(btn, b[1]);
          btn._text = textOf(b[2]);
          th._button = btn;
          buttons.push(btn);
        }
      }
      this._cache.th = ths;
      this._cache.button = buttons;
    }
    return this._cache;
  }
  querySelectorAll(sel) {
    if (this.children.length && sel === "button") return this.children.filter(c => c.tagName === "button");
    const m = /^(th button|th|button)(?:\[data-([a-z-]+)="([^"]*)"\])?$/.exec(sel);
    if (!m) return [];
    const list = m[1] === "th" ? this._headers().th : this._headers().button;
    return m[2] ? list.filter(e => e.dataset[m[2]] === m[3]) : list;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}

const els = {};
const idRe = /<([a-zA-Z0-9]+)\b[^>]*\sid="([^"]+)"/g;
let im;
const markup = html.slice(0, scriptMatch.index);  // ids come from the page markup, never from the data
while ((im = idRe.exec(markup))) els[im[2]] = new El(im[1].toLowerCase(), im[2]);
const sections = Object.values(els).filter(e => e.tagName === "section");
const document = {
  getElementById: id => els[id] || (els[id] = new El("div", id)),
  querySelectorAll: sel => (sel === "section" ? sections : []),
  querySelector: () => null,
  createElement: tag => new El(tag),
};
const store = Object.assign({}, actions.storage || {});
const localStorage = {
  getItem: k => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
};

function snapshot() {
  const tables = {};
  for (const [id, el] of Object.entries(els)) {
    if (el.tagName !== "table") continue;
    const ths = el.querySelectorAll("th");
    const body = (/<tbody>([\s\S]*?)<\/tbody>/.exec(el.innerHTML) || ["", ""])[1];
    const rows = [];
    const trRe = /<tr\b([^>]*)>([\s\S]*?)<\/tr>/g;
    let tr;
    while ((tr = trRe.exec(body))) {
      if (/class="empty"/.test(tr[1])) continue;
      const cells = [];
      const tdRe = /<td\b[^>]*>([\s\S]*?)<\/td>/g;
      let td;
      while ((td = tdRe.exec(tr[2]))) cells.push(textOf(td[1]));
      rows.push(cells);
    }
    tables[id] = {
      headers: ths.map(th => th._text),
      sort: ths.map(th => th.getAttribute("aria-sort")),
      buttons: el.querySelectorAll("th button").length,
      rows,
      html: el.innerHTML,
    };
  }
  const nav = els.tabs;
  const notes = {};  // the "columns not drawn" line under a table: id "u-<name>"
  for (const [id, el] of Object.entries(els)) if (id.startsWith("u-")) notes[id] = el.textContent;
  return {
    notes,
    tabs: nav ? nav.children.map(b => b.dataset.id) : [],
    visible: sections.filter(s => s.classList.contains("on")).map(s => s.id),
    tables,
  };
}

function step(s) {
  if (s.sort) {
    const [tableId, label] = s.sort;
    const table = els[tableId];
    const ths = table.querySelectorAll("th");
    const i = ths.findIndex(th => th._text === label);
    if (i < 0) throw new Error(`no column "${label}" in ${tableId}: ${ths.map(t => t._text).join(" | ")}`);
    const target = ths[i]._button || ths[i];  // keyboard-friendly pages put a <button> in the header cell
    if (!target.onclick) throw new Error(`column "${label}" in ${tableId} has no click handler`);
    target.click();
  } else if (s.filter) {
    const [inputId, value] = s.filter;
    const input = els[inputId];
    if (!input || !input.oninput) throw new Error(`no input handler on ${inputId}`);
    input.oninput({ target: { value } });
  }
}

try {
  vm.runInNewContext(scriptMatch[1], { document, localStorage, console });
  const out = { start: snapshot(), after: [] };
  for (const s of actions.steps || []) {
    step(s);
    out.after.push(snapshot());
  }
  console.log(JSON.stringify(out));
} catch (e) {
  console.log(JSON.stringify({ error: String(e && e.stack ? e.stack : e) }));
  process.exit(1);
}
