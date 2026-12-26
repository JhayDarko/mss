import assert from "node:assert/strict";
import test from "node:test";
import {
  createProfileHash,
  parseProfileHash
} from "../public/js/ui/profile-route.js";

test("profile routes preserve unicode names and identify artist profiles", () => {
  const hash = createProfileHash(
    "artist",
    { name: "Capo Plaza & Rhove" },
    "",
    new URLSearchParams({ range: "year" }),
  );

  assert.deepEqual(parseProfileHash(hash), {
    profile: "artist",
    item: { name: "Capo Plaza & Rhove" },
    value: "Capo Plaza & Rhove",
    range: { range: "year" }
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
    value: item.title,
    range: null
  });
});

test("album routes preserve punctuation in the album name", () => {
  const hash = createProfileHash(
    "album",
    { album: "Un disco (Edición Deluxe)" },
    "",
    { from: "2024-01-01", to: "2024-12-31" },
  );

  assert.deepEqual(parseProfileHash(hash), {
    profile: "album",
    item: { album: "Un disco (Edición Deluxe)" },
    value: "Un disco (Edición Deluxe)",
    range: { from: "2024-01-01", to: "2024-12-31" }
  });
});

test("invalid and incomplete profile routes are ignored", () => {
  assert.equal(parseProfileHash("#summary"), null);
  assert.equal(parseProfileHash("#profile?type=track"), null);
  assert.equal(parseProfileHash("#profile?type=playlist&name=Mix"), null);
  assert.equal(parseProfileHash("#profile?type=artist&name=Test&range=future"), null);
  assert.equal(parseProfileHash("#profile?type=album&name=Test&from=2025-02-01&to=2025-01-01"), null);
  assert.equal(parseProfileHash("#profile?type=album&name=Test&from=2025-02-30&to=2025-03-01"), null);
});
