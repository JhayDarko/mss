export function renderStatCards(containerId, entries) {
  const container = document.getElementById(containerId);
  container.replaceChildren();
  for (const [label, value] of entries) {
    const card = document.createElement("div");
    card.className = "stat-card";
    const caption = document.createElement("span");
    caption.className = "stat-label";
    caption.textContent = label;
    const detail = document.createElement("strong");
    detail.className = "stat-value";
    detail.textContent = value == null || value === "" ? "—" : String(value);
    card.append(caption, detail);
    container.append(card);
  }
}
