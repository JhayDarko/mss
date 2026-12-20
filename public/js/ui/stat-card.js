import {
  appendEntityLinks,
  createEntityLink
} from "./entity-links.js?v=6.3";

export function renderStatCards(containerId, entries, openEntityProfile) {
  const container = document.getElementById(containerId);
  container.replaceChildren();
  for (const [label, value, entity] of entries) {
    const card = document.createElement("div");
    card.className = "stat-card";
    const caption = document.createElement("span");
    caption.className = "stat-label";
    caption.textContent = label;
    const detail = document.createElement("strong");
    detail.className = "stat-value";
    if (entity?.profile) {
      const link = createEntityLink(
        entity.profile,
        entity.item,
        value,
        openEntityProfile
      );
      if (link) detail.append(link);
      else detail.textContent = "—";
    } else if (entity?.profileList) {
      const links = document.createElement("span");
      appendEntityLinks(
        links,
        entity.profileList,
        value,
        entity.item,
        openEntityProfile
      );
      detail.append(links);
    } else {
      detail.textContent = value == null || value === "" ? "—" : String(value);
    }
    card.append(caption, detail);
    container.append(card);
  }
}
