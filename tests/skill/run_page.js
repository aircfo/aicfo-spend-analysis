// Runs a built dashboard page's scripts without a browser and prints what they did.
//
//   node run_page.js <dashboard.html> [scenario.json]
//
// All three of the page's scripts run, in order: the tabs, the seat roster and the drop panel.
// The elements are stand-ins that record what the scripts do to them, so this checks the words
// and numbers the page shows and what it reads and writes, not how it looks.
//
// The scenario says who is looking and what they do:
//   role    "editor", "viewer", "rejects" (canEdit fails), "says-false-as-text" (canEdit answers
//           the text "false"), "no-answer" (canEdit answers nothing); left out, the page has no
//           Claude runtime behind it at all
//   seats   the documents in the page's seats collection, by id
//   inbox   the documents in its inbox collection, by id
//   tools   the documents in its tools collection, by id
//   refuse_reads   the names of collections the database won't let this person read
//   refuse_writes  true: every write is refused the way the database refuses one
//   fault   the id of an element that fails when a script asks for it, to see what one panel's
//           fault does to the rest of the page
//   steps   what the person does, in order: {"click": id}, {"click": {"within": id, "text": words}},
//           {"set": id, "value": text, "fire": "input" or "change"}, {"tick": id, "on": true or false},
//           {"drop": id, "files": [...]} and {"pick": id, "files": [...]}, where a file is
//           {"name", "text", "size"}; size is what the file claims, when that differs from its text
//
// Prints one JSON object:
//   said      for every element a script looked up by id, the text it ended up holding and whether it is hidden
//   ops       every use of the runtime and the database, in order
//   markup    every write of markup in place of text (there should be none)
//   listeners which looked-up elements, and the document, are listening for what
//   fields    the ids of the fields a script made for a person to change
"use strict";
const fs = require("fs");
const vm = require("vm");
const { webcrypto } = require("crypto");

const page = fs.readFileSync(process.argv[2], "utf8");
const scenario = process.argv[3] ? JSON.parse(fs.readFileSync(process.argv[3], "utf8")) : {};
const dataStart = page.indexOf('id="spend-data">') + 'id="spend-data">'.length;
const dataEnd = page.indexOf("</script>", dataStart);
const scripts = [];
for (let at = page.indexOf("<script>", dataEnd); at >= 0; at = page.indexOf("<script>", at + 1)) {
  scripts.push(page.slice(at + "<script>".length, page.indexOf("</script>", at)));
}
const markupWrites = [];
const ops = [];

class PageEvent {
  constructor(type) { this.type = type; }
  preventDefault() {}
}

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
    this.listeners = {};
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
  addEventListener(kind, listener) { (this.listeners[kind] = this.listeners[kind] || []).push(listener); }
  fire(kind, event) { (this.listeners[kind] || []).slice().forEach((listener) => listener(Object.assign(new PageEvent(kind), event || {}))); }
  click() { if (!this.disabled) this.fire("click"); }
  prepend(...items) { const before = this.childNodes; this.childNodes = []; this.append(...items); this.childNodes.push(...before); if (this.ownText) { this.childNodes.unshift(textNode(this.ownText)); this.ownText = ""; this.childNodes.push(this.childNodes.splice(0, 1)[0]); } }
  // Markup is never how this page writes: every way of setting it is recorded, and a test fails on any.
  set innerHTML(value) { markupWrites.push({ how: "innerHTML", value: String(value) }); }
  set outerHTML(value) { markupWrites.push({ how: "outerHTML", value: String(value) }); }
  setHTMLUnsafe(value) { markupWrites.push({ how: "setHTMLUnsafe", value: String(value) }); }
  setHTML(value) { markupWrites.push({ how: "setHTML", value: String(value) }); }
  insertAdjacentHTML(where, value) { markupWrites.push({ how: "insertAdjacentHTML", value: String(value) }); }
  focus() {}
  scrollIntoView() {}
  closest() { return this.parentNode || (this.parentNode = new Node("div")); }
  everyNode() { return [this].concat(this.children.flatMap((child) => child.everyNode())); }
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
const lookedUp = new Set();
// Every element the page's markup gives an id starts as the markup has it: hidden or not, with
// its attributes, and with its words when it holds nothing but words.
const markup = page.slice(0, dataStart);
for (const found of markup.matchAll(/<([a-z0-9]+)\b([^>]*)>/g)) {
  const attributes = {};
  for (const each of found[2].matchAll(/([a-z-]+)(?:="([^"]*)")?/g)) attributes[each[1]] = each[2] === undefined ? "" : each[2];
  if (!("id" in attributes)) continue;
  const node = new Node(found[1]);
  node.id = attributes.id;
  node.attributes = attributes;
  node.hidden = "hidden" in attributes;
  node.disabled = "disabled" in attributes;
  if ("class" in attributes) node.className = attributes.class;
  if ("value" in attributes) node.value = attributes.value;
  Object.keys(attributes).filter((name) => name.startsWith("data-")).forEach((name) => {
    node.dataset[name.slice(5).replace(/-([a-z])/g, (_, letter) => letter.toUpperCase())] = attributes[name];
  });
  const after = found.index + found[0].length;
  const words = /^([^<]*)<\/([a-z0-9]+)>/.exec(markup.slice(after, after + 2000));
  if (words && words[2] === found[1]) node.ownText = words[1];
  byId.set(node.id, node);
}
function element(id) {
  // A panel that fails for any reason, stood in for by its element failing to be found.
  if (scenario.fault === id) throw new Error("the page couldn't use " + id);
  if (!byId.has(id)) {
    const node = new Node("div");
    node.id = id;
    byId.set(id, node);
  }
  lookedUp.add(id);
  return byId.get(id);
}
element("spend-data").ownText = page.slice(dataStart, dataEnd);
// An element by id wherever it is: one from the markup, or one a script made and gave an id.
function anywhere(id) {
  if (byId.has(id)) return byId.get(id);
  for (const root of byId.values()) {
    const found = root.everyNode().find((node) => node.id === id);
    if (found) return found;
  }
  throw new Error("the page has nothing with the id " + id);
}

const documentListeners = {};
const windowListeners = {};
const document = {
  getElementById: element,
  createElement: (tag) => new Node(tag),
  createTextNode: textNode,
  querySelectorAll: () => [],
  querySelector: () => null,
  addEventListener(kind, listener) { (documentListeners[kind] = documentListeners[kind] || []).push(listener); },
  write(value) { markupWrites.push({ how: "document.write", value: String(value) }); },
  activeElement: null,
  body: new Node("body"),
  documentElement: new Node("html"),
};
const window = {
  addEventListener(kind, listener) { (windowListeners[kind] = windowListeners[kind] || []).push(listener); },
  dispatchEvent(event) { (windowListeners[event.type] || []).slice().forEach((listener) => listener(event)); },
  scrollTo() {}, document, location: { hash: "" }, crypto: webcrypto,
};

// What is written to the log in place of a file's slice, which can be a quarter of a million characters.
const brief = (data) => Object.fromEntries(Object.entries(data).map(([name, value]) =>
  [name, typeof value === "string" && value.length > 300 ? "<" + value.length + " characters>" : value]));

function database() {
  const collections = Object.fromEntries(["seats", "inbox", "tools"].map((name) => [name, new Map(Object.entries(scenario[name] || {}))]));
  const of = (name) => collections[name] || (collections[name] = new Map());
  const listening = [];
  const snapshot = (name, where) => ({
    docs: [...of(name)].filter(([, data]) => !where || (data && data[where[0]] === where[1]))
      // A stored row that isn't an object comes back as it is, as the real database gives it.
      .map(([id, data]) => ({ id, exists: true, data: () => (data && typeof data === "object" && !Array.isArray(data) ? { ...data } : data) })),
  });
  const tell = (name) => listening.filter((each) => each.name === name).forEach((each) => each.heard(snapshot(name, each.where)));
  const collection = (name, where) => ({
    where: (field, how, value) => collection(name, [field, value]),
    onSnapshot(heard, failed) {
      ops.push({ op: "read", collection: name });
      if ((scenario.refuse_reads || []).includes(name)) {
        Promise.resolve().then(() => failed(Object.assign(new Error("refused"), { code: "permission_denied" })));
        return () => {};
      }
      const each = { name, where, heard };
      listening.push(each);
      Promise.resolve().then(() => heard(snapshot(name, where)));
      return () => { if (listening.includes(each)) listening.splice(listening.indexOf(each), 1); };
    },
  });
  // The database gives one answer to a write it won't take, whether access is missing or the row is.
  const refusal = () => Object.assign(new Error("refused"), { code: "invalid_argument" });
  function doc(path) {
    const cut = path.indexOf("/");
    const name = path.slice(0, cut);
    const id = path.slice(cut + 1);
    const write = (op, data, change) => async () => {
      ops.push(data === undefined ? { op, path } : { op, path, data: brief(data) });
      if (scenario.refuse_writes) throw refusal();
      change();
      tell(name);
    };
    return {
      set: (data) => write("set", data, () => of(name).set(id, { ...data }))(),
      update: (data) => write("update", data, () => {
        if (!of(name).has(id)) throw refusal();
        of(name).set(id, { ...of(name).get(id), ...data });
      })(),
      delete: () => write("delete", undefined, () => of(name).delete(id))(),
    };
  }
  return { collection: (name) => collection(name, null), doc };
}

if (scenario.role) {
  const answers = {
    "editor": async () => true,
    "viewer": async () => false,
    "rejects": async () => { throw new Error("couldn't tell"); },
    "says-false-as-text": async () => "false",
    "no-answer": async () => undefined,
  };
  const store = database();
  window.claude = {
    use: async (name) => {
      ops.push({ op: "use", name });
      if (name === "user") return { canEdit: answers[scenario.role], id: () => "viewer-1" };
      if (name === "db") return store;
      throw new Error("no such capability");
    },
  };
}

const context = vm.createContext({
  document, window, Node, Event: PageEvent, location: window.location, history: { replaceState() {}, pushState() {} },
  console, setTimeout() {}, clearTimeout() {}, setInterval() {}, clearInterval() {}, URL, Intl, Date, Math, JSON,
  btoa: (text) => Buffer.from(text, "latin1").toString("base64"),
});

function fileOf(spec) {
  const bytes = Buffer.from(spec.text || "", "latin1");
  return {
    name: spec.name,
    size: typeof spec.size === "number" ? spec.size : bytes.length,
    arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length),
  };
}

// Long enough for everything a step set going to finish: the database stand-in answers at once,
// and only fingerprinting a file leaves this thread.
async function settle() {
  for (let turn = 0; turn < 3; turn += 1) {
    for (let tick = 0; tick < 40; tick += 1) await new Promise((done) => setImmediate(done));
    await new Promise((done) => setTimeout(done, 15));
  }
}

function take(step) {
  if (typeof step.click === "string") return anywhere(step.click).click();
  if (step.click) {
    const button = anywhere(step.click.within).everyNode().find((node) => node.tagName === "BUTTON" && node.textContent === step.click.text);
    if (!button) throw new Error("no button reads " + step.click.text);
    return button.click();
  }
  if (step.set) {
    const field = anywhere(step.set);
    field.value = step.value;
    return field.fire(step.fire || "input");
  }
  if (step.tick) {
    const box = anywhere(step.tick);
    box.checked = step.on;
    return box.fire("change");
  }
  if (step.drop) return anywhere(step.drop).fire("drop", { dataTransfer: { files: step.files.map(fileOf) } });
  if (step.pick) {
    const input = anywhere(step.pick);
    input.files = step.files.map(fileOf);
    return input.fire("change");
  }
  throw new Error("a step this runner doesn't know: " + JSON.stringify(step));
}

(async () => {
  scripts.forEach((script, index) => vm.runInContext(script, context, { filename: "dashboard_page.html script " + (index + 1) }));
  await settle();
  for (const step of scenario.steps || []) {
    take(step);
    await settle();
  }
  const said = {};
  const listeners = { document: Object.keys(documentListeners) };
  byId.forEach((node, id) => {
    if (id === "spend-data" || !lookedUp.has(id)) return;
    said[id] = { text: node.shown, hidden: node.hidden };
    if (Object.keys(node.listeners).length) listeners[id] = Object.keys(node.listeners);
  });
  // Every field a script made that a person could change, by its id.
  const fields = [...byId.values()].flatMap((node) => node.everyNode())
    .filter((node) => ["SELECT", "INPUT"].includes(node.tagName) && node.id && !byId.has(node.id)).map((node) => node.id);
  process.stdout.write(JSON.stringify({ said, ops, markup: markupWrites, listeners, fields }));
})().catch((error) => { process.stderr.write(String(error && error.stack || error)); process.exit(1); });
