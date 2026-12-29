import assert from "node:assert/strict";
import test from "node:test";
import { createAchievementCard } from "../public/js/ui/achievement-card.js";
import { createMedal } from "../public/js/ui/medal.js";
import { createTierLadder } from "../public/js/ui/tier-ladder.js";

class FakeElement {
  constructor(tagName) {
    this.tagName = tagName.toUpperCase();
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.style = {};
    this.className = "";
    this.textContent = "";
    this.classList = {
      add: (...names) => {
        const classes = new Set(this.className.split(/\s+/).filter(Boolean));
        names.forEach(name => classes.add(name));
        this.className = [...classes].join(" ");
      }
    };
  }

  append(...children) {
    this.children.push(...children);
  }

  setAttribute(name, value) {
    this.attributes[name] = String(value);
  }

  getAttribute(name) {
    return this.attributes[name] ?? null;
  }

  get childElementCount() {
    return this.children.length;
  }
}

const fakeDocument = {
  createElement: tagName => new FakeElement(tagName),
  createElementNS: (_namespace, tagName) => new FakeElement(tagName)
};

function findElements(root, predicate) {
  const matching = predicate(root) ? [root] : [];
  return matching.concat(
    ...root.children
      .filter(child => child instanceof FakeElement)
      .map(child => findElements(child, predicate))
  );
}

test("medals expose their tier and accessible label", () => {
  const medal = createMedal(fakeDocument, {
    icon: "flame",
    tier: 4,
    label: "Racha, nivel Platino"
  });
  assert.equal(medal.dataset.tier, "4");
  assert.equal(medal.getAttribute("aria-label"), "Racha, nivel Platino");
  assert.equal(medal.children[0].tagName, "SVG");
  assert.ok(medal.children[0].children.length > 0);
});

test("tier ladder marks earned, current, and unavailable levels", () => {
  const ladder = createTierLadder(fakeDocument, 3, 4);
  assert.equal(ladder.children.length, 6);
  assert.ok(ladder.children[2].className.includes("is-current"));
  assert.equal(ladder.children[2].getAttribute("aria-current"), "step");
  assert.ok(ladder.children[5].className.includes("is-unavailable"));
});

test("achievement cards include accessible, bounded progress and unlock history", () => {
  const card = createAchievementCard(fakeDocument, {
    code: "artist_devotion",
    name: "Devoción",
    description: "Escucha a la artista.",
    icon: "note",
    unit: "reproducciones",
    value: 950,
    tier: 4,
    tier_name: "Platino",
    max_tier: 6,
    next: {
      tier: 5,
      name: "Diamante",
      threshold: 1_000,
      progress_pct: 95
    },
    unlocked: [{ tier: 1, on: "2024-01-01", evidence: { sample: "ok" } }],
    rarity: { label: "Raro", pct: 3.7 },
    record: null
  });
  const progress = findElements(
    card,
    element => element.getAttribute("role") === "progressbar"
  );
  assert.equal(progress.length, 1);
  assert.equal(progress[0].getAttribute("aria-valuenow"), "95");
  assert.match(progress[0].getAttribute("aria-label"), /950 de 1\.000/);
  assert.equal(
    findElements(card, element => element.tagName === "LI").length,
    7
  );
  assert.ok(findElements(card, element => element.textContent.includes("2024-01-01")).length);
});

test("unavailable metrics render as locked instead of fabricating progress", () => {
  const card = createAchievementCard(fakeDocument, {
    name: "Regreso",
    description: "Pendiente de calibración.",
    icon: "repeat",
    unit: "años",
    value: null,
    tier: null,
    max_tier: 6,
    next: null,
    unlocked: [],
    rarity: null
  });
  assert.ok(card.className.includes("is-locked"));
  assert.equal(
    findElements(card, element => element.getAttribute("role") === "progressbar").length,
    0
  );
  assert.ok(findElements(card, element => element.textContent === "Métrica pendiente de calibración").length);
});
