import assert from "node:assert/strict";
import test from "node:test";
import {
  appendEntityLinks,
  createEntityLink
} from "../public/js/ui/entity-links.js";

class FakeElement {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.listeners = new Map();
    this.attributes = new Map();
    this.dataset = {};
  }

  set textContent(value) {
    this.children = [];
    this.text = String(value);
  }

  get textContent() {
    return this.text || this.children.map(child => child.textContent).join("");
  }

  append(...children) {
    this.children.push(...children);
  }

  addEventListener(type, listener) {
    this.listeners.set(type, listener);
  }

  setAttribute(name, value) {
    this.attributes.set(name, value);
  }
}

function installFakeDocument(t) {
  const previousDocument = globalThis.document;
  globalThis.document = {
    createElement: tagName => new FakeElement(tagName),
    createTextNode: text => ({ textContent: String(text) })
  };
  t.after(() => {
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
  });
}

test("entity links use accessible text and open the matching profile", t => {
  installFakeDocument(t);
  const opened = [];
  const item = { title: "Song", artists: ["Artist"] };
  const link = createEntityLink("track", item, "<Song>", (...args) => opened.push(args));

  assert.equal(link.tagName, "button");
  assert.equal(link.textContent, "<Song>");
  assert.equal(link.attributes.get("aria-label"), "Abrir perfil de canción <Song>");
  link.listeners.get("click")({ stopPropagation() {} });
  assert.deepEqual(opened, [["track", item, "<Song>"]]);
});

test("artist lists create a separate link for each artist and ignore blank entries", t => {
  installFakeDocument(t);
  const opened = [];
  const container = new FakeElement("span");
  const item = { title: "Song" };

  appendEntityLinks(
    container,
    "artist",
    [" Artist One ", "", "Artist Two"],
    item,
    (...args) => opened.push(args)
  );

  const links = container.children.filter(child => child.tagName === "button");
  assert.deepEqual(links.map(link => link.textContent), ["Artist One", "Artist Two"]);
  assert.deepEqual(
    container.children.map(child => child.textContent),
    ["Artist One", " · ", "Artist Two"]
  );
  links.forEach(link => link.listeners.get("click")({ stopPropagation() {} }));
  assert.deepEqual(opened, [
    ["artist", { title: "Song", name: "Artist One" }, "Artist One"],
    ["artist", { title: "Song", name: "Artist Two" }, "Artist Two"]
  ]);
});

test("missing entity names do not produce a profile link", t => {
  installFakeDocument(t);
  assert.equal(createEntityLink("artist", {}, "  ", () => {}), null);
});
