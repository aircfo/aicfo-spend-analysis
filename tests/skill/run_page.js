// Runs a built dashboard page's main script without a browser and prints what it put on the page.
//
//   node run_page.js <dashboard.html>
//
// Prints one JSON object: for every element the script looked up by id, the text it ended up
// holding and whether it is hidden. The elements are stand-ins that only record what the script
// does to them, so this checks the words and numbers the page shows, not how they look, and not
// anything that needs a click, a layout or the page's database.
"use strict";
const fs = require("fs");
const vm = require("vm");

const page = fs.readFileSync(process.argv[2], "utf8");
const dataStart = page.indexOf('id="spend-data">') + 'id="spend-data">'.length;
const dataEnd = page.indexOf("</script>", dataStart);
const scriptStart = page.indexOf("<script>", dataEnd) + "<script>".length;
const scriptEnd = page.indexOf("</script>", scriptStart);

class Node {
  constructor(tag) {
    this.tagName = (tag || "").toUpperCase();
    this.childNodes = [];
    this.ownText = "";
    this.hidden = false;
    this.className = "";
    this.style = {};
    this.dataset = {};
    this.attributes = {};
    this.value = "";
    this.options = [];
    const node = this;
    this.classList = {
      add: (...names) => { node.className = [...new Set([...node.className.split(" "), ...names])].filter(Boolean).join(" "); },
      remove: (...names) => { node.className = node.className.split(" ").filter((name) => !names.includes(name)).join(" "); },
      toggle: (name, on) => { (on === undefined ? !node.className.split(" ").includes(name) : on) ? node.classList.add(name) : node.classList.remove(name); },
      contains: (name) => node.className.split(" ").includes(name),
    };
  }
  get children() { return this.childNodes.filter((child) => child.tagName !== "#TEXT"); }
  get rows() { return this.all("TR"); }
  get tBodies() { return this.children.filter((child) => child.tagName === "TBODY"); }
  get firstChild() { return this.childNodes[0] || null; }
  get textContent() { return this.ownText + this.childNodes.map((child) => child.textContent).join(""); }
  set textContent(value) { this.childNodes = []; this.ownText = String(value); }
  appendChild(child) { this.childNodes.push(child); child.parentNode = this; return child; }
  append(...items) { items.forEach((item) => this.appendChild(item instanceof Node ? item : textNode(item))); }
  replaceChildren(...items) { this.childNodes = []; this.ownText = ""; this.append(...items); }
  remove() { if (this.parentNode) this.parentNode.childNodes = this.parentNode.childNodes.filter((child) => child !== this); }
  make(tag) { return this.appendChild(new Node(tag)); }
  createTHead() { return this.make("thead"); }
  createTBody() { return this.make("tbody"); }
  insertRow() { return this.make("tr"); }
  insertCell() { return this.make("td"); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener() {}
  focus() {}
  scrollIntoView() {}
  closest() { return this.parentNode || (this.parentNode = new Node("div")); }
  all(tag) { return this.children.flatMap((child) => (child.tagName === tag ? [child] : []).concat(child.all(tag))); }
  // Only the two shapes the page asks for: every cell in a column, and every element of a kind.
  querySelectorAll(selector) {
    const column = /^td:nth-child\((\d+)\)$/.exec(selector);
    if (column) return this.rows.map((row) => row.children[Number(column[1]) - 1]).filter(Boolean);
    return /^[a-z]+$/.test(selector) ? this.all(selector.toUpperCase()) : [];
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  // The text as a reader meets it: table cells side by side, and one line per row, paragraph or list item.
  get shown() {
    if (this.hidden) return "";
    const parts = this.childNodes.map((child) => child.shown).filter((part) => part !== "");
    if (this.tagName === "TR") return parts.join(" | ");
    const blocks = this.children.some((child) => ["TR", "P", "LI", "DIV", "THEAD", "TBODY"].includes(child.tagName));
    return this.ownText + parts.join(blocks ? "\n" : "");
  }
}
function textNode(value) {
  const node = new Node("#text");
  node.ownText = String(value);
  return node;
}

const byId = new Map();
function element(id) {
  if (!byId.has(id)) {
    const node = new Node("div");
    node.id = id;
    byId.set(id, node);
  }
  return byId.get(id);
}
element("spend-data").ownText = page.slice(dataStart, dataEnd);

const document = {
  getElementById: element,
  createElement: (tag) => new Node(tag),
  createTextNode: textNode,
  querySelectorAll: () => [],
  querySelector: () => null,
  addEventListener() {},
  activeElement: null,
  body: new Node("body"),
  documentElement: new Node("html"),
};
const window = { addEventListener() {}, scrollTo() {}, document, location: { hash: "" } };
const context = vm.createContext({
  document, window, Node, location: window.location, history: { replaceState() {}, pushState() {} },
  console, setTimeout() {}, clearTimeout() {}, setInterval() {}, clearInterval() {}, URL, Intl, Date, Math, JSON,
});
vm.runInContext(page.slice(scriptStart, scriptEnd), context, { filename: "dashboard_page.html" });

const said = {};
byId.forEach((node, id) => {
  if (id !== "spend-data") said[id] = { text: node.shown, hidden: node.hidden };
});
process.stdout.write(JSON.stringify(said));
