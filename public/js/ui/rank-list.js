import {
  formatArtists,
  formatNumber,
  metricLabel,
  metricValue
} from "../format.js?v=6.2";

export function renderRankList(
  containerId,
  rows,
  entity,
  metric,
  offset = 0,
  openEntityProfile
) {
  const container = document.getElementById(containerId);
  container.replaceChildren();
  const safeRows = Array.isArray(rows) ? rows : [];
  if (!safeRows.length) return false;

  const label = { artist: "artistas", track: "canciones", album: "álbumes" }[entity];
  const list = document.createElement("ol");
  list.className = "rank-list";
  list.setAttribute("aria-label", `Ranking de ${label}`);
  const maximum = Math.max(...safeRows.map(row => Number(row.rank_value ?? row.plays ?? 0)), 1);
  for (const [index, row] of safeRows.entries()) {
    const name = entity === "artist" ? row.name : entity === "track" ? row.title : row.album;
    const profile = entity === "artist" ? "artist" : entity === "track" ? "track" : "album";
    const item = document.createElement("li");
    item.className = "rank-row";
    const position = document.createElement("span");
    position.className = "rank-number";
    position.textContent = formatNumber(offset + index + 1);
    const nameCell = document.createElement("div");
    nameCell.className = "rank-name";
    const nameButton = document.createElement("button");
    nameButton.type = "button";
    nameButton.className = "entity-link rank-title";
    nameButton.textContent = String(name || "Sin nombre");
    nameButton.title = nameButton.textContent;
    nameButton.setAttribute("aria-label", `Abrir perfil de ${nameButton.textContent}`);
    nameButton.addEventListener("click", () => openEntityProfile(profile, row, name));
    nameCell.append(nameButton);
    const detail = document.createElement("span");
    detail.className = "rank-sub";
    detail.textContent = entity === "artist"
      ? `${formatNumber(row.tracks)} canciones · ${formatNumber(row.albums)} álbumes`
      : formatArtists(row.artists);
    nameCell.append(detail);
    const bar = document.createElement("div");
    bar.className = "rank-bar";
    bar.setAttribute("aria-hidden", "true");
    const fill = document.createElement("i");
    const value = Number(row.rank_value ?? row.plays ?? 0);
    fill.style.setProperty("--w", `${Math.max(0, Math.min(100, value * 100 / maximum))}%`);
    bar.append(fill);
    const valueLabel = document.createElement("span");
    valueLabel.className = "rank-value";
    valueLabel.textContent = metricValue(value, metric);
    valueLabel.setAttribute("aria-label", `${metricLabel(metric)}: ${valueLabel.textContent}`);
    item.append(position, nameCell, bar, valueLabel);
    list.append(item);
  }
  container.append(list);
  return true;
}
