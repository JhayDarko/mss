export function setPanelBusy(panelId, busy) {
  const panel = document.getElementById(panelId);
  if (!panel) return;
  panel.setAttribute("aria-busy", String(busy));
  if (busy) {
    panel.querySelector(":scope > .panel-state")?.remove();
    const state = document.createElement("div");
    state.className = "panel-state panel-state--loading";
    state.setAttribute("role", "status");
    const message = document.createElement("span");
    message.textContent = "Cargando esta sección…";
    const skeleton = document.createElement("div");
    skeleton.className = "panel-skeleton";
    skeleton.setAttribute("aria-hidden", "true");
    for (let index = 0; index < 3; index += 1) {
      skeleton.append(document.createElement("i"));
    }
    state.append(message, skeleton);
    panel.prepend(state);
  } else {
    panel.querySelector(":scope > .panel-state--loading")?.remove();
  }
}

export function showPanelError(panelId, message, onRetry) {
  const panel = document.getElementById(panelId);
  if (!panel) return;
  panel.querySelector(":scope > .panel-state")?.remove();
  const state = document.createElement("div");
  state.className = "panel-state panel-state--error";
  state.setAttribute("role", "alert");
  const copy = document.createElement("span");
  copy.textContent = message;
  const retry = document.createElement("button");
  retry.type = "button";
  retry.className = "secondary-button";
  retry.textContent = "Reintentar";
  retry.addEventListener("click", onRetry);
  state.append(copy, retry);
  panel.prepend(state);
}

export function showPanelEmpty(panelId, onShowAll) {
  const panel = document.getElementById(panelId);
  if (!panel) return;
  panel.querySelector(":scope > .panel-state")?.remove();
  const state = document.createElement("div");
  state.className = "panel-state panel-state--empty";
  state.setAttribute("role", "status");
  const icon = document.createElement("span");
  icon.className = "panel-state-icon";
  icon.setAttribute("aria-hidden", "true");
  icon.textContent = "♪";
  const message = document.createElement("span");
  message.textContent = "No hay reproducciones en este periodo.";
  const showAll = document.createElement("button");
  showAll.type = "button";
  showAll.className = "secondary-button";
  showAll.textContent = "Ver todo el historial";
  showAll.addEventListener("click", onShowAll);
  state.append(icon, message, showAll);
  panel.prepend(state);
}

export function renderEmptyState(container, onShowAll) {
  const empty = document.createElement("div");
  empty.className = "empty";
  const message = document.createElement("div");
  message.textContent = "No hay reproducciones en este periodo. Prueba con Siempre.";
  const showAll = document.createElement("button");
  showAll.type = "button";
  showAll.className = "empty-action secondary-button";
  showAll.textContent = "Ver todo el historial";
  showAll.addEventListener("click", onShowAll);
  empty.append(message, showAll);
  container.append(empty);
}
