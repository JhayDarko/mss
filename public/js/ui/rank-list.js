import {
  formatNumber,
  metricLabel,
  metricValue
} from "../format.js?v=6.2";
import {
  appendEntityLinks,
  createEntityLink
} from "./entity-links.js?v=6.3";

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
    const nameButton = createEntityLink(
      profile,
      row,
      name,
      openEntityProfile
    );
    if (nameButton) {
      nameButton.classList.add("rank-title");
      nameCell.append(nameButton);
    } else {
      nameCell.textContent = "Sin nombre";
    }
    const detail = document.createElement("span");
    detail.className = "rank-sub";
    if (entity === "artist") {
      detail.textContent =
        `${formatNumber(row.tracks)} canciones · ${formatNumber(row.albums)} álbumes`;
    } else {
      appendEntityLinks(detail, "artist", row.artists, row, openEntityProfile);
    }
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
