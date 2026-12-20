const profileLabels = {
  artist: "artista",
  track: "canción",
  album: "álbum"
};

export function createEntityLink(
  profile,
  item,
  value,
  openEntityProfile,
  { inline = false } = {}
) {
  if (value == null || String(value).trim() === "") return null;

  const name = String(value);
  const button = document.createElement("button");
  button.type = "button";
  button.className = inline
    ? "entity-link entity-link-inline"
    : "entity-link";
  button.textContent = name;
  button.title = `Ver perfil de ${name}`;
  button.setAttribute(
    "aria-label",
    `Abrir perfil de ${profileLabels[profile] || "elemento"} ${name}`
  );
  button.addEventListener("click", event => {
    event.stopPropagation();
    void openEntityProfile(profile, item || {}, value);
  });
  return button;
}

export function appendEntityLinks(
  container,
  profile,
  names,
  item,
  openEntityProfile
) {
  const values = Array.isArray(names) ? names : names == null ? [] : [names];
  let visibleCount = 0;
  for (const rawName of values) {
    const name = String(rawName ?? "").trim();
    if (!name) continue;
    if (visibleCount > 0) container.append(document.createTextNode(" · "));
    const context = profile === "artist"
      ? { ...item, name }
      : item;
    const link = createEntityLink(
      profile,
      context,
      name,
      openEntityProfile,
      { inline: true }
    );
    if (link) {
      container.append(link);
      visibleCount += 1;
    }
  }
  if (visibleCount === 0) container.textContent = "—";
}
