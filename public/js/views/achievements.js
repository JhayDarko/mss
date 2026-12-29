import { createAchievementCard } from "../ui/achievement-card.js?v=6.26";
import { createMedal } from "../ui/medal.js?v=6.26";
import { formatNumber } from "../format.js?v=6.2";

const segments = [
  ["artists", "Artistas"],
  ["tracks", "Canciones"],
  ["global", "Sala de trofeos"],
  ["secrets", "Secretos"]
];

function text(doc, tag, value, className = "") {
  const element = doc.createElement(tag);
  element.textContent = value == null ? "" : String(value);
  if (className) element.className = className;
  return element;
}

function createProgress(doc, value, threshold, pct, label) {
  const wrapper = doc.createElement("div");
  wrapper.className = "achievement-progress-block";
  const bar = doc.createElement("div");
  bar.className = "achievement-progress";
  const progressPct = Math.max(0, Math.min(100, pct || 0));
  bar.setAttribute("role", "progressbar");
  bar.setAttribute("aria-valuemin", "0");
  bar.setAttribute("aria-valuemax", "100");
  bar.setAttribute("aria-valuenow", String(progressPct));
  bar.setAttribute("aria-label", label);
  const fill = doc.createElement("span");
  fill.style.width = `${progressPct}%`;
  bar.append(fill);
  wrapper.append(
    bar,
    text(
      doc,
      "p",
      `${formatNumber(value || 0)} / ${formatNumber(threshold)} · ${progressPct}%`,
      "achievement-progress-copy"
    )
  );
  return wrapper;
}

function renderNextAchievements(doc, root, overview) {
  const section = doc.createElement("section");
  section.className = "achievement-section";
  section.append(text(doc, "h3", "Próximos logros"));
  const list = doc.createElement("div");
  list.className = "achievement-next-grid";
  for (const item of overview.next || []) {
    const card = doc.createElement("article");
    card.className = "achievement-next-card";
    card.append(
      text(doc, "h4", item.name),
      text(doc, "p", `${formatNumber(item.remaining)} ${item.unit} para el siguiente nivel`),
      createProgress(
        doc,
        item.value,
        item.threshold,
        item.progress_pct,
        `${item.name}: ${formatNumber(item.value)} de ${formatNumber(item.threshold)} ${item.unit}`
      )
    );
    const details = doc.createElement("details");
    const summary = text(doc, "summary", "Ver detalle");
    const description = text(
      doc,
      "p",
      `Siguiente objetivo: ${formatNumber(item.threshold)} ${item.unit}.`
    );
    details.append(summary, description);
    card.append(details);
    list.append(card);
  }
  if (!list.childElementCount) {
    list.append(text(doc, "p", "Todavía no hay próximos logros calculados.", "achievement-empty"));
  }
  section.append(list);
  root.append(section);
}

function renderArtistSearch(doc, root, openArtist) {
  const form = doc.createElement("form");
  form.className = "achievement-artist-search";
  const label = text(doc, "label", "Buscar vitrina de artista");
  label.htmlFor = "achievement-artist-query";
  const input = doc.createElement("input");
  input.id = "achievement-artist-query";
  input.type = "search";
  input.name = "artist";
  input.placeholder = "Nombre del artista";
  input.autocomplete = "off";
  const submit = text(doc, "button", "Abrir perfil");
  submit.type = "submit";
  submit.className = "secondary-button";
  const feedback = text(doc, "span", "", "sr-only");
  feedback.setAttribute("aria-live", "polite");
  form.append(label, input, submit, feedback);
  form.addEventListener("submit", event => {
    event.preventDefault();
    const name = input.value.trim();
    if (!name) {
      feedback.textContent = "Escribe el nombre de un artista.";
      input.focus();
      return;
    }
    openArtist(name);
  });
  root.append(form);
}

function renderFamilyLeaders(doc, container, families, leaders, entity, openArtist) {
  const leaderByCode = new Map(
    leaders.map(item => [item.code, item])
  );
  const list = doc.createElement("div");
  list.className = "achievement-family-grid";
  const matching = families.filter(family => family.entity === entity);
  for (const family of matching) {
    const leader = leaderByCode.get(family.code);
    if (entity === "global") {
      if (!leader) continue;
      const card = doc.createElement("article");
      card.className = "achievement-family-card";
      card.append(createMedal(doc, {
        icon: family.icon,
        tier: leader.tier,
        label: `${family.name}, nivel ${leader.tier}`
      }));
      const copy = doc.createElement("div");
      copy.append(
        text(doc, "h4", family.name),
        text(
          doc,
          "p",
          `Nivel ${leader.tier} · ${formatNumber(leader.value)} ${family.unit}`
        ),
        text(doc, "p", `Desbloqueado el ${leader.unlocked_on}`)
      );
      card.append(copy);
      list.append(card);
      continue;
    }

    const card = doc.createElement("article");
    card.className = "achievement-family-card";
    card.append(createMedal(doc, {
      icon: family.icon,
      tier: leader?.tier || 0,
      label: leader
        ? `${family.name}, nivel ${leader.tier}`
        : `${family.name}, sin desbloqueos`
    }));
    const copy = doc.createElement("div");
    copy.append(text(doc, "h4", family.name));
    if (leader) {
      const link = doc.createElement("button");
      link.type = "button";
      link.className = "entity-link";
      link.textContent = leader.entity_name;
      link.addEventListener("click", () => openArtist(leader.entity_name));
      copy.append(
        link,
        text(
          doc,
          "p",
          `Nivel ${leader.tier} · ${formatNumber(leader.value)} ${family.unit}`
        )
      );
    } else {
      copy.append(text(doc, "p", "Aún no hay desbloqueos."));
    }
    list.append(card);
  }
  if (!list.childElementCount) {
    list.append(text(doc, "p", "No hay medallas desbloqueadas en esta categoría.", "achievement-empty"));
  }
  container.append(list);
}

function renderSegments(doc, root, catalog, leaders, openArtist) {
  const section = doc.createElement("section");
  section.className = "achievement-section";
  section.append(text(doc, "h3", "Colecciones"));
  const tablist = doc.createElement("div");
  tablist.className = "achievement-segments";
  tablist.setAttribute("role", "tablist");
  tablist.setAttribute("aria-label", "Categorías de logros");
  const content = doc.createElement("div");
  content.className = "achievement-segment-content";
  const panelId = "achievement-segment-panel";
  const buttons = [];
  function activate(key, focus = false) {
    for (const button of buttons) {
      const selected = button.dataset.segment === key;
      button.setAttribute("aria-selected", String(selected));
      button.tabIndex = selected ? 0 : -1;
    }
    content.replaceChildren();
    content.setAttribute("role", "tabpanel");
    content.setAttribute("aria-labelledby", `achievement-segment-${key}`);
    if (key === "artists") {
      renderArtistSearch(doc, content, openArtist);
      renderFamilyLeaders(doc, content, catalog.families || [], leaders, "artist", openArtist);
    } else if (key === "tracks") {
      renderFamilyLeaders(doc, content, catalog.families || [], leaders, "track", openArtist);
    } else if (key === "global") {
      renderFamilyLeaders(doc, content, catalog.families || [], leaders, "global", openArtist);
    } else {
      content.append(
        text(doc, "p", "Los logros secretos están desactivados hasta definir y aprobar sus umbrales.", "achievement-empty")
      );
    }
    if (focus) buttons.find(button => button.dataset.segment === key)?.focus();
  }
  for (const [key, label] of segments) {
    const button = text(doc, "button", label);
    button.id = `achievement-segment-${key}`;
    button.type = "button";
    button.dataset.segment = key;
    button.setAttribute("role", "tab");
    button.setAttribute("aria-controls", panelId);
    button.setAttribute("aria-selected", "false");
    button.tabIndex = -1;
    button.addEventListener("click", () => activate(key));
    button.addEventListener("keydown", event => {
      const index = buttons.indexOf(button);
      let nextIndex = index;
      if (event.key === "ArrowRight") nextIndex = (index + 1) % buttons.length;
      else if (event.key === "ArrowLeft") nextIndex = (index - 1 + buttons.length) % buttons.length;
      else if (event.key === "Home") nextIndex = 0;
      else if (event.key === "End") nextIndex = buttons.length - 1;
      else return;
      event.preventDefault();
      activate(buttons[nextIndex].dataset.segment, true);
    });
    buttons.push(button);
    tablist.append(button);
  }
  content.id = panelId;
  section.append(tablist, content);
  root.append(section);
  activate("artists");
}

function renderRecent(doc, root, items, openArtist) {
  const section = doc.createElement("section");
  section.className = "achievement-section";
  section.append(text(doc, "h3", "Desbloqueos recientes"));
  const list = doc.createElement("ol");
  list.className = "achievement-recent-list";
  for (const item of items || []) {
    const entry = doc.createElement("li");
    const entity = item.entity_type === "artist" && item.entity_name !== "Biblioteca"
      ? doc.createElement("button")
      : doc.createElement("span");
    entity.textContent = item.entity_name;
    if (entity.tagName === "BUTTON") {
      entity.type = "button";
      entity.className = "entity-link";
      entity.addEventListener("click", () => openArtist(item.entity_name));
    }
    const detail = text(
      doc,
      "span",
      `${item.code} · nivel ${item.tier} · ${item.unlocked_on}`
    );
    entry.append(entity, detail);
    list.append(entry);
  }
  if (!list.childElementCount) {
    list.append(text(doc, "li", "Todavía no hay desbloqueos registrados."));
  }
  section.append(list);
  root.append(section);
}

export function renderAchievementPage(root, data, openArtist) {
  const doc = root.ownerDocument;
  root.replaceChildren();
  root.classList.add("achievement-page");
  const overview = data.overview;
  root.append(text(doc, "div", "TODO EL HISTORIAL", "eyebrow"));
  root.append(text(doc, "h2", "Logros y medallas"));

  const collector = doc.createElement("section");
  collector.className = "achievement-collector";
  collector.append(
    text(doc, "div", `Nivel ${overview.level.name}`, "achievement-collector-level"),
    text(doc, "p", `${formatNumber(overview.level.points)} puntos`),
    text(
      doc,
      "p",
      `${formatNumber(overview.medals)} / ${formatNumber(overview.medals_total)} medallas globales`
    ),
    text(doc, "p", `Mejor racha: ${formatNumber(overview.best_streak)} días`)
  );
  const levelProgress = doc.createElement("div");
  levelProgress.className = "achievement-progress";
  levelProgress.setAttribute("role", "progressbar");
  levelProgress.setAttribute("aria-valuemin", "0");
  levelProgress.setAttribute("aria-valuemax", "100");
  levelProgress.setAttribute("aria-valuenow", String(overview.level.progress_pct || 0));
  levelProgress.setAttribute(
    "aria-label",
    `Progreso del coleccionista: ${overview.level.progress_pct || 0}%`
  );
  const levelBar = doc.createElement("span");
  levelBar.style.width = `${Math.max(0, Math.min(100, overview.level.progress_pct || 0))}%`;
  levelProgress.append(levelBar);
  collector.append(levelProgress);
  root.append(collector);

  renderNextAchievements(doc, root, overview);
  renderSegments(doc, root, data.catalog, data.leaders, openArtist);
  renderRecent(doc, root, overview.recent, openArtist);
}

export function renderAchievementWidget(root, overview, openAchievements) {
  const doc = root.ownerDocument;
  root.replaceChildren();
  const widget = doc.createElement("section");
  widget.className = "achievement-summary-widget";
  widget.append(text(doc, "h3", "Logros"));
  const recent = overview.recent?.[0];
  const next = overview.next?.[0];
  widget.append(
    text(
      doc,
      "p",
      recent
        ? `Último logro: ${recent.entity_name} · ${recent.code} · ${recent.unlocked_on}`
        : "Último logro: todavía no hay desbloqueos."
    ),
    text(
      doc,
      "p",
      next
        ? `Próximo: ${next.name} · faltan ${formatNumber(next.remaining)} ${next.unit}.`
        : "No hay próximos logros pendientes."
    )
  );
  const button = text(doc, "button", "Ver todos los logros");
  button.type = "button";
  button.className = "secondary-button";
  button.addEventListener("click", openAchievements);
  widget.append(button);
  root.append(widget);
}

export default {
  id: "achievements",
  tabId: "tab-achievements",
  panelId: "panel-achievements",
  label: "Logros",
  icon: "achievement",
  scope: "all",
  load: async ({ request }) => {
    const params = new URLSearchParams();
    const leaderParams = new URLSearchParams({ limit: "100" });
    const [overview, catalog, leaders] = await Promise.all([
      request("achievements/overview", params),
      request("achievements/catalog", params),
      request("achievements/leaders", leaderParams)
    ]);
    return { overview, catalog, leaders };
  },
  render: ({ data, renderAchievementPage, openEntityProfile }) =>
    renderAchievementPage(data, name =>
      openEntityProfile("artist", { name }, name)
    )
};
