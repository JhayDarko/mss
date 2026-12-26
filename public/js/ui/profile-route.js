const profileTypes = new Set(["artist", "track", "album"]);

export function createProfileHash(profile, item = {}, value = "") {
  if (!profileTypes.has(profile)) {
    throw new TypeError(`Perfil no válido: ${profile}`);
  }

  const params = new URLSearchParams();
  params.set("type", profile);
  if (profile === "artist") {
    params.set("name", String(item.name || value));
  } else if (profile === "track") {
    params.set("title", String(item.title || value));
    for (const artist of Array.isArray(item.artists) ? item.artists : []) {
      const name = String(artist || "").trim();
      if (name) params.append("artists", name);
    }
  } else {
    params.set("name", String(item.album || value));
  }
  return `#profile?${params.toString()}`;
}

export function parseProfileHash(hash) {
  if (!hash.startsWith("#profile?")) return null;

  const params = new URLSearchParams(hash.slice("#profile?".length));
  const profile = params.get("type");
  if (!profileTypes.has(profile)) return null;

  if (profile === "artist") {
    const name = params.get("name")?.trim();
    return name ? { profile, item: { name }, value: name } : null;
  }
  if (profile === "track") {
    const title = params.get("title")?.trim();
    if (!title) return null;
    const artists = params.getAll("artists").map(name => name.trim()).filter(Boolean);
    return { profile, item: { title, artists }, value: title };
  }

  const album = params.get("name")?.trim();
  return album ? { profile, item: { album }, value: album } : null;
}
