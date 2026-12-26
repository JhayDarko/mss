const profileTypes = new Set(["artist", "track", "album"]);
const supportedRanges = new Set([
  "all",
  "today",
  "week",
  "7d",
  "month",
  "30d",
  "year",
  "365d"
]);

export function createProfileHash(profile, item = {}, value = "", rangeParams = null) {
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
  if (rangeParams instanceof URLSearchParams) {
    for (const key of ["range", "from", "to"]) {
      const parameter = rangeParams.get(key);
      if (parameter) params.set(key, parameter);
    }
  } else if (rangeParams?.from && rangeParams?.to) {
    params.set("from", String(rangeParams.from));
    params.set("to", String(rangeParams.to));
  } else if (supportedRanges.has(rangeParams?.range)) {
    params.set("range", rangeParams.range);
  }
  return `#profile?${params.toString()}`;
}

export function parseProfileHash(hash) {
  if (typeof hash !== "string" || !hash.startsWith("#profile?")) return null;

  const params = new URLSearchParams(hash.slice("#profile?".length));
  const profile = params.get("type");
  if (!profileTypes.has(profile)) return null;
  const from = params.get("from");
  const to = params.get("to");
  const range = params.get("range");
  let profileRange = null;
  if (from || to) {
    const validDate = value => {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(value || "")) return false;
      const parsed = new Date(`${value}T00:00:00Z`);
      return !Number.isNaN(parsed.getTime())
        && parsed.toISOString().slice(0, 10) === value;
    };
    if (!validDate(from) || !validDate(to) || from > to) return null;
    profileRange = { from, to };
  } else if (range && supportedRanges.has(range)) {
    profileRange = { range };
  } else if (range) {
    return null;
  }

  if (profile === "artist") {
    const name = params.get("name")?.trim();
    return name ? { profile, item: { name }, value: name, range: profileRange } : null;
  }
  if (profile === "track") {
    const title = params.get("title")?.trim();
    if (!title) return null;
    const artists = params.getAll("artists").map(name => name.trim()).filter(Boolean);
    return { profile, item: { title, artists }, value: title, range: profileRange };
  }

  const album = params.get("name")?.trim();
  return album ? { profile, item: { album }, value: album, range: profileRange } : null;
}
