const tierNames = ["Bronce", "Plata", "Oro", "Platino", "Diamante", "Leyenda"];

export function createTierLadder(doc, currentTier = 0, maxTier = 6) {
  const ladder = doc.createElement("ol");
  ladder.className = "achievement-tier-ladder";
  ladder.setAttribute("aria-label", "Progreso de niveles de medalla");
  for (let tier = 1; tier <= tierNames.length; tier += 1) {
    const step = doc.createElement("li");
    step.className = "achievement-tier-step";
    step.dataset.tier = String(tier);
    step.textContent = tierNames[tier - 1];
    if (tier <= currentTier) step.classList.add("is-earned");
    if (tier === currentTier) {
      step.classList.add("is-current");
      step.setAttribute("aria-current", "step");
    }
    if (tier > maxTier) {
      step.classList.add("is-unavailable");
      step.setAttribute("aria-disabled", "true");
    }
    ladder.append(step);
  }
  return ladder;
}
