import { createMedal } from "./medal.js?v=6.26";
import { createTierLadder } from "./tier-ladder.js?v=6.26";
import { formatNumber } from "../format.js?v=6.2";

const tierNames = ["Bronce", "Plata", "Oro", "Platino", "Diamante", "Leyenda"];

function formatEvidence(evidence) {
  if (!evidence || typeof evidence !== "object" || Array.isArray(evidence)) return "";
  return Object.entries(evidence)
    .filter(([, value]) => value !== null && value !== "")
    .map(([key, value]) => `${key.replaceAll("_", " ")}: ${String(value)}`)
    .join(" · ");
}

function addProgress(doc, parent, family) {
  const next = family.next;
  if (!next) return;

  const wrapper = doc.createElement("div");
  wrapper.className = "achievement-card-progress";
  const progress = doc.createElement("div");
  progress.className = "achievement-progress";
  const pct = Math.max(0, Math.min(100, next.progress_pct || 0));
  progress.setAttribute("role", "progressbar");
  progress.setAttribute("aria-valuemin", "0");
  progress.setAttribute("aria-valuemax", "100");
  progress.setAttribute("aria-valuenow", String(pct));
  progress.setAttribute(
    "aria-label",
    `${family.name}: ${formatNumber(family.value || 0)} de ${formatNumber(next.threshold)} ${family.unit}`
  );
  const bar = doc.createElement("span");
  bar.style.width = `${pct}%`;
  progress.append(bar);
  const copy = doc.createElement("p");
  copy.className = "achievement-progress-copy";
  copy.textContent = family.direction === "down"
    ? `Meta ${formatNumber(next.threshold)} ${family.unit} · actual ${formatNumber(family.value || 0)}`
    : `${formatNumber(family.value || 0)} / ${formatNumber(next.threshold)} ${family.unit} · ${pct}%`;
  wrapper.append(progress, copy);
  parent.append(wrapper);
}

export function createAchievementCard(doc, family, { entityId = null } = {}) {
  const card = doc.createElement("article");
  card.className = "achievement-card";
  if (!family.tier) card.classList.add("is-locked");

  const header = doc.createElement("div");
  header.className = "achievement-card-header";
  const tierName = family.tier_name || (
    family.next?.tier ? tierNames[family.next.tier - 1] : "Bloqueada"
  );
  const accessibleLabel = family.tier
    ? `${family.name}, nivel ${tierName}`
    : `${family.name}, bloqueada; meta ${family.next ? formatNumber(family.next.threshold) : "pendiente"}`;
  header.append(createMedal(doc, {
    icon: family.icon,
    tier: family.tier || 0,
    label: accessibleLabel
  }));

  const titleGroup = doc.createElement("div");
  titleGroup.className = "achievement-card-title";
  const title = doc.createElement("h4");
  title.textContent = family.name;
  const status = doc.createElement("span");
  status.className = "achievement-tier-name";
  status.textContent = family.tier ? `Nivel ${tierName}` : "Sin desbloquear";
  titleGroup.append(title, status);
  header.append(titleGroup);

  if (family.record && Number(family.record.entity_id) === Number(entityId)) {
    const record = doc.createElement("span");
    record.className = "achievement-record";
    record.textContent = "Récord";
    record.title = "Récord de la biblioteca";
    header.append(record);
  }
  card.append(header);

  const description = doc.createElement("p");
  description.className = "achievement-card-description";
  description.textContent = family.description;
  card.append(description, createTierLadder(doc, family.tier || 0, family.max_tier || 6));

  const metrics = doc.createElement("p");
  metrics.className = "achievement-card-value";
  metrics.textContent = family.value == null
    ? "Métrica pendiente de calibración"
    : `${formatNumber(family.value)} ${family.unit}`;
  card.append(metrics);
  addProgress(doc, card, family);

  if (family.rarity) {
    const rarity = doc.createElement("p");
    rarity.className = "achievement-rarity";
    rarity.textContent =
      `${family.rarity.label} · ${formatNumber(family.rarity.pct)}% de la biblioteca`;
    card.append(rarity);
  }

  const details = doc.createElement("details");
  details.className = "achievement-card-details";
  const summary = doc.createElement("summary");
  summary.textContent = "Cómo se consigue y desbloqueos";
  details.append(summary);
  const instruction = doc.createElement("p");
  instruction.textContent = family.description;
  details.append(instruction);
  const unlocks = doc.createElement("ol");
  for (const unlock of family.unlocked || []) {
    const item = doc.createElement("li");
    const evidence = formatEvidence(unlock.evidence);
    item.textContent = `Nivel ${tierNames[unlock.tier - 1] || unlock.tier} · ${unlock.on}${evidence ? ` · ${evidence}` : ""}`;
    unlocks.append(item);
  }
  if (unlocks.childElementCount) details.append(unlocks);
  else {
    const empty = doc.createElement("p");
    empty.textContent = "Todavía no se ha desbloqueado ningún nivel.";
    details.append(empty);
  }
  card.append(details);
  return card;
}
