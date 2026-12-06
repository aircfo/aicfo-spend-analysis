// Runs a built card page's script without a browser and prints what it drew.
//
//   node card_run_page.js <card.html> [works|fails|refused]
//
// The elements are stand-ins that record what the script does to them, so this checks the
// words, numbers and shapes the card holds, not how it looks. The second argument presses
// "Save image" in a browser where saving works, where the picture can't be loaded, or where
// the canvas hands nothing back.
//
// Prints one JSON object:
//   card      the SVG the script put in the page, as nested {tag, attributes, text, children}
//   said      the text each element with an id ended up holding, and whether it is hidden
//   notes     the small print under the card, one entry per note
//   markup    every write of markup in place of text (there should be none)
//   saved     what a press of "Save image" downloaded: the file's name and the picture's size
"use strict";
const fs = require("fs");
const vm = require("vm");

const page = fs.readFileSync(process.argv[2], "utf8");
const saving = process.argv[3] || "";
const dataStart = page.indexOf('id="card-data">') + 'id="card-data">'.length;
const dataEnd = page.indexOf("</script>", dataStart);
const scriptStart = page.indexOf("<script>", dataEnd) + "<script>".length;
const script = page.slice(scriptStart, page.indexOf("</script>", scriptStart));
const markupWrites = [];
const saved = [];

class Node {
  constructor(tag, namespace) {
    this.tagName = tag;
    this.namespace = namespace || "";
    this.childNodes = [];
    this.ownText = "";
    this.attributes = {};
    this.hidden = false;
    this.disabled = false;
    this.listeners = {};
  }
  get textContent() { return this.ownText + this.childNodes.map((child) => child.textContent).join(""); }
  set textContent(value) { this.childNodes = []; this.ownText = String(value); }
  appendChild(child) { this.childNodes.push(child); child.parentNode = this; return child; }
  remove() { if (this.parentNode) this.parentNode.childNodes = this.parentNode.childNodes.filter((child) => child !== this); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; }
  addEventListener(kind, listener) { (this.listeners[kind] = this.listeners[kind] || []).push(listener); }
  click() {
    if (this.tagName === "a") saved.push({ name: this.download, from: this.href });
    if (!this.disabled) (this.listeners.click || []).slice().forEach((listener) => listener({ type: "click" }));
  }
  everyNode() { return [this].concat(this.childNodes.flatMap((child) => child.everyNode())); }
  // Only the one shape the page asks for: every element of a tag that has an attribute.
  querySelectorAll(selector) {
    const asked = /^([a-z]+)\[([a-z-]+)\]$/.exec(selector);
    return asked ? this.everyNode().filter((node) => node.tagName === asked[1] && asked[2] in node.attributes) : [];
  }
  // Markup is never how this page writes: every way of setting it is recorded, and a test fails on any.
  set innerHTML(value) { markupWrites.push({ how: "innerHTML", value: String(value) }); }
  set outerHTML(value) { markupWrites.push({ how: "outerHTML", value: String(value) }); }
  insertAdjacentHTML(where, value) { markupWrites.push({ how: "insertAdjacentHTML", value: String(value) }); }
  getContext() { return { drawImage: (image, x, y, width, height) => { this.drawn = { width, height }; } }; }
  toBlob(done, type) { done(saving === "refused" ? null : { type, width: this.width, height: this.height }); }
  tree() {
    return { tag: this.tagName, namespace: this.namespace, attributes: this.attributes, text: this.ownText, children: this.childNodes.map((child) => child.tree()) };
  }
}

const byId = new Map();
// Every element the page's markup gives an id starts as the markup has it.
for (const found of page.slice(0, dataStart).matchAll(/<([a-z0-9]+)\b([^>]*)>/g)) {
  const id = /\bid="([^"]*)"/.exec(found[2]);
  if (!id) continue;
  const node = new Node(found[1]);
  node.hidden = /\bhidden\b/.test(found[2]);
  byId.set(id[1], node);
}
byId.get("card-data").ownText = page.slice(dataStart, dataEnd);

const pictures = new Map();
const document = {
  getElementById: (id) => { if (!byId.has(id)) throw new Error("the page has nothing with the id " + id); return byId.get(id); },
  createElement: (tag) => new Node(tag),
  createElementNS: (namespace, tag) => new Node(tag, namespace),
  write(value) { markupWrites.push({ how: "document.write", value: String(value) }); },
  body: new Node("body"),
};
class Blob { constructor(pieces, options) { this.text = pieces.join(""); this.type = options.type; } }
class XMLSerializer { serializeToString(node) { return "<" + node.tagName + ">"; } }
class Image {
  set src(address) {
    // A browser loads the picture after the script that asked for it has moved on.
    setTimeout(() => (saving === "fails" ? this.onerror() : this.onload()), 0);
  }
}
const URL = {
  createObjectURL(thing) { const address = "blob:" + pictures.size; pictures.set(address, thing); return address; },
  revokeObjectURL() {},
};

vm.runInNewContext(script, { document, Blob, XMLSerializer, Image, URL, setTimeout, console });
if (saving) byId.get("save").click();

setTimeout(() => {
  const card = byId.get("card").childNodes[0];
  const said = {};
  byId.forEach((node, id) => { if (id !== "card-data" && id !== "card") said[id] = { text: node.textContent, hidden: node.hidden, disabled: node.disabled }; });
  process.stdout.write(JSON.stringify({
    card: card ? card.tree() : null,
    said,
    notes: byId.get("notes").childNodes.map((note) => note.textContent),
    markup: markupWrites,
    saved: saved.map((file) => ({ name: file.name, picture: pictures.get(file.from) })),
  }));
}, 20);
