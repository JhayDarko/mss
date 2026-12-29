import { formatNumber } from "../format.js?v=6.2";

export function createLevelBadge(doc, level, medals, familiesWithMedals) {
  const badge = doc.createElement("section");
  badge.className = "achievement-level-badge";
  badge.setAttribute("aria-label", "Nivel del artista");

  const emblem = doc.createElement("span");
  emblem.className = "achievement-level-emblem";
  emblem.textContent = String(level?.level ?? 1);
  emblem.setAttribute("aria-hidden", "true");

  const copy = doc.createElement("div");
  copy.className = "achievement-level-copy";
  const heading = doc.createElement("h4");
  heading.textContent = `Nivel ${level?.name || "Oyente"}`;
  const points = doc.createElement("p");
  points.textContent = `${formatNumber(level?.points || 0)} puntos · ${formatNumber(medals || 0)} medallas · ${formatNumber(familiesWithMedals || 0)} familias`;
  copy.append(heading, points);
  badge.append(emblem, copy);

  if (level?.next) {
    const progress = doc.createElement("div");
    progress.className = "achievement-progress";
    progress.setAttribute("role", "progressbar");
    progress.setAttribute("aria-valuemin", "0");
    progress.setAttribute("aria-valuemax", "100");
    progress.setAttribute("aria-valuenow", String(level.progress_pct || 0));
    progress.setAttribute(
      "aria-label",
      `Progreso hacia ${level.next.name}: ${formatNumber(level.points)} de ${formatNumber(level.next.at)} puntos`
    );
    const bar = doc.createElement("span");
    bar.style.width = `${Math.max(0, Math.min(100, level.progress_pct || 0))}%`;
    progress.append(bar);
    const next = doc.createElement("p");
    next.className = "achievement-progress-copy";
    next.textContent = `Siguiente nivel: ${level.next.name} · faltan ${formatNumber(level.next.remaining)} puntos`;
    badge.append(progress, next);
  }
  return badge;
}
