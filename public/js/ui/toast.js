const shownUnlocks = new Set();

function unlockKey(item) {
  return `${item.entity_type}:${item.entity_id}:${item.code}:${item.tier}`;
}

export function showAchievementNotices(root, items, {
  onOpen,
  onSeen,
  doc = document
} = {}) {
  const unseen = (items || []).filter(item =>
    item.seen_at == null && !shownUnlocks.has(unlockKey(item))
  );
  if (!unseen.length) return [];
  for (const item of unseen) shownUnlocks.add(unlockKey(item));

  const visible = unseen.slice(0, 3);
  root.replaceChildren();
  root.hidden = false;
  for (const item of visible) {
    const notice = doc.createElement("article");
    notice.className = "achievement-toast";
    notice.setAttribute("role", "status");
    const text = doc.createElement("p");
    text.textContent = `¡Nuevo logro! ${item.entity_name}: ${item.code} · nivel ${item.tier}`;
    notice.append(text);
    root.append(notice);
  }
  if (unseen.length > visible.length) {
    const grouped = doc.createElement("p");
    grouped.className = "achievement-toast-more";
    grouped.textContent = `+${unseen.length - visible.length} logros más`;
    root.append(grouped);
  }
  const actions = doc.createElement("div");
  actions.className = "achievement-toast-actions";
  const open = doc.createElement("button");
  open.type = "button";
  open.className = "secondary-button";
  open.textContent = "Ver logros";
  open.addEventListener("click", onOpen);
  const dismiss = doc.createElement("button");
  dismiss.type = "button";
  dismiss.className = "subtle-button";
  dismiss.textContent = "Cerrar";
  dismiss.addEventListener("click", () => {
    root.hidden = true;
    root.replaceChildren();
  });
  actions.append(open, dismiss);
  root.append(actions);
  Promise.resolve(onSeen?.(unseen)).catch(error => {
    console.warn("No se pudieron marcar como vistos los avisos de logros.", error);
  });
  return unseen;
}
