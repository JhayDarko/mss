import assert from "node:assert/strict";
import test from "node:test";
import {
  createProfileHash,
  parseProfileHash
} from "../public/js/ui/profile-route.js";

test("profile routes preserve unicode names and identify artist profiles", () => {
  const hash = createProfileHash("artist", { name: "Capo Plaza & Rhove" });

  assert.deepEqual(parseProfileHash(hash), {
    profile: "artist",
    item: { name: "Capo Plaza & Rhove" },
    value: "Capo Plaza & Rhove"
  });
});

test("track routes retain repeated artist credits and reserved characters", () => {
  const item = {
    title: "¿Dónde está? #1",
    artists: ["Artista Uno", "Artista & Dos"]
  };
  const hash = createProfileHash("track", item, item.title);

  assert.deepEqual(parseProfileHash(hash), {
    profile: "track",
    item,
    value: item.title
  });
});

test("album routes preserve punctuation in the album name", () => {
  const hash = createProfileHash("album", { album: "Un disco (Edición Deluxe)" });

  assert.deepEqual(parseProfileHash(hash), {
    profile: "album",
    item: { album: "Un disco (Edición Deluxe)" },
    value: "Un disco (Edición Deluxe)"
  });
});

test("invalid and incomplete profile routes are ignored", () => {
  assert.equal(parseProfileHash("#summary"), null);
  assert.equal(parseProfileHash("#profile?type=track"), null);
  assert.equal(parseProfileHash("#profile?type=playlist&name=Mix"), null);
});
