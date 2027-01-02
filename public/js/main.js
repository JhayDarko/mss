import { createApiClient } from "./api.js?v=6.4";
import {
  formatArtists,
  formatDate,
  formatDateTime,
  formatDays,
  formatDecimal,
  formatDuration as formatDurationModule,
  formatNumber,
  metricLabel,
  metricValue
} from "./format.js?v=6.2";
import { drawChart as drawChartModule } from "./charts.js?v=6.2";
import { dashboardState } from "./state.js?v=6.2";
import {
  renderEmptyState as renderEmptyStateUi,
  setPanelBusy as setPanelBusyUi,
  showPanelEmpty as showPanelEmptyUi,
  showPanelError as showPanelErrorUi
} from "./ui/states.js?v=6.2";
import {
  appendEntityLinks,
  createEntityLink
} from "./ui/entity-links.js?v=6.3";
import {
  createProfileHash,
  parseProfileHash
} from "./ui/profile-route.js?v=6.25";
import { renderRankList as renderRankListUi } from "./ui/rank-list.js?v=6.3";
import { renderStatCards as renderStatCardsUi } from "./ui/stat-card.js?v=6.3";
import { attachRovingTabNavigation } from "./ui/tabs.js?v=6.2";
import { getRangeParams } from "./ui/period.js?v=6.2";
import { getViewByPanelId } from "./views/registry.js?v=6.26";

    const pageError = document.getElementById("page-error");
    const pageErrorMessage = document.getElementById("page-error-message");
    const loadStatus = document.getElementById("load-status");
    const loadStatusDot = document.getElementById("load-status-dot");
    const filterFeedback = document.getElementById("filter-feedback");
    const nowPlayingCard = document.getElementById("now-playing-card");
    const nowPlayingTrack = document.getElementById("now-playing-track");
    const nowPlayingArtist = document.getElementById("now-playing-artist");
    const nowPlayingAlbum = document.getElementById("now-playing-album");
    const nowPlayingStatus = document.getElementById("now-playing-status");
    const charts = new Map();
    let currentNowPlaying = null;
    const dashboardDocumentTitle = document.title;
    let activeEntityProfile = null;
    let profileRequestRevision = 0;
    let lastRenderedProfileKey = "";
    let pendingProfileHomeHash = null;
    let profileReturnFocus = null;
    let lastHandledLocation = "";
    const NOW_PLAYING_INTERVAL_MS = 1_000;
    const dashboardSnapshotStorageKey = "mss-dashboard-snapshot-v1";
    const dashboardSnapshotMaxLength = 1000000;
    const rankOffsets = { artist: 0, track: 0, album: 0 };
    const tablePageOffsets = new Map();
    const detailPageSize = 10;
    const reportHistoryPageSize = 120;
    const weekdays = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];
    const shortWeekdays = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"];
    const weekDayOrder = [5, 6, 7, 1, 2, 3, 4];
    localStorage.removeItem("mss-api-key");
    let dashboardRevision = 0;
    let reportRevision = 0;
    let artistSearchTimer = null;
    let reportHistoryRows = [];
    let reportHistoryPeriod = "";
    let reportHistoryHasMore = false;
    let lastRenderedTab = null;
    let nowPlayingTimer = null;
    let nowPlayingFailures = 0;
    let nowPlayingRevision = 0;
    let nowPlayingRequestPending = false;
    let dashboardHasStaleData = false;
    let dashboardRevalidationFailed = false;
    let dashboardPrefetchScheduled = false;
    let revalidationReloadTimer = null;
    let settingsData = null;
    let settingsDraft = null;
    let settingsPreview = null;
    let settingsDirty = false;
    let settingsReviewOffset = 0;
    let settingsReviewTotal = 0;
    let settingsReviewItems = [];
    let settingsEnrichmentReviewOffset = 0;
    let settingsEnrichmentReviewTotal = 0;
    let settingsEnrichmentReviewItems = [];
    let settingsTrackSearchResults = [];
    let settingsTrackSearchTimer = null;
    let settingsReviewSearchTimer = null;
    let settingsEditingReviewId = null;
    let settingsAdminKey = "";
    let settingsReturnTab = "tab-summary";
    let settingsReturnHash = null;
    let settingsMode = false;
    const apiClient = createApiClient({
      onStale: ({ url }) => {
        if (isActiveProfileApiUrl(url)) {
          setProfileFeedback("Cargando los datos más recientes…");
        } else if (isActiveApiUrl(url)) {
          dashboardHasStaleData = true;
          dashboardRevalidationFailed = false;
        }
      },
      onRevalidated: ({ changed, url }) => {
        if (isActiveProfileApiUrl(url)) {
          if (changed && activeEntityProfile) {
            void renderEntityProfile(activeEntityProfile, { focus: false });
          } else {
            clearProfileFeedback();
          }
          return;
        }
        if (!isActiveApiUrl(url)) return;
        dashboardHasStaleData = changed;
        dashboardRevalidationFailed = false;
        if (changed) {
          clearTimeout(revalidationReloadTimer);
          revalidationReloadTimer = setTimeout(
            () => loadDashboard({ refresh: true }),
            80,
          );
        } else {
          setLoadStatus("Actualizado", "Datos revalidados", "ready");
        }
      },
      onRevalidationError: (error, { url }) => {
        if (isActiveProfileApiUrl(url)) {
          console.warn("No se pudo actualizar el perfil guardado.", error);
          setProfileFeedback(
            "No se pudo actualizar; se muestran los últimos datos guardados.",
            { error: true, retry: true },
          );
          return;
        }
        if (!isActiveApiUrl(url)) return;
        dashboardRevalidationFailed = true;
        console.warn("No se pudieron revalidar datos guardados.", error);
        setLoadStatus(
          "Datos guardados",
          "No se pudieron actualizar; se muestran los últimos datos disponibles",
          "error",
        );
      }
    });
    const request = apiClient.request;

    function isActiveApiUrl(url) {
      const activeTab = document.querySelector(
        '.section-nav [role="tab"][aria-selected="true"]',
      );
      const panelId = activeTab?.getAttribute("aria-controls");
      const path = new URL(url, location.href).pathname;
      const pathsByPanel = {
        "panel-summary": ["/api/bootstrap/summary"],
        "panel-rhythm": ["/api/bootstrap/habits"],
        "panel-rankings": ["/api/top", "/api/obsessions"],
        "panel-reports": ["/api/bootstrap/history", "/api/report-history", "/api/summary"],
        "panel-explore": ["/api/new-artists", "/api/collabs", "/api/enrichment"],
        "panel-achievements": [
          "/api/achievements/overview",
          "/api/achievements/catalog",
          "/api/achievements/leaders",
          "/api/achievements/recent",
          "/api/milestones",
          "/api/summary"
        ]
      };
      return (pathsByPanel[panelId] || []).some(item => path === item);
    }

    function isActiveProfileApiUrl(url) {
      if (!document.body.classList.contains("profile-page-active")) return false;
      const route = parseProfileHash(location.hash);
      if (!route || !activeEntityProfile) return false;
      const requestUrl = new URL(url, location.href);
      const pathByProfile = {
        artist: "/api/artist-profile",
        track: "/api/track-profile",
        album: "/api/album-profile",
      };
      const achievementsPath = route.profile === "artist"
        ? "/api/achievements/artist"
        : route.profile === "track"
          ? "/api/achievements/track"
          : route.profile === "album"
            ? "/api/achievements/album"
            : null;
      if (achievementsPath && requestUrl.pathname === achievementsPath) {
        if (route.profile === "artist") {
          return requestUrl.searchParams.get("name") === route.item.name;
        }
        if (route.profile === "album") {
          return requestUrl.searchParams.get("name") === route.item.album;
        }
        return requestUrl.searchParams.get("title") === route.item.title
          && JSON.stringify(requestUrl.searchParams.getAll("artists"))
            === JSON.stringify(route.item.artists);
      }
      if (requestUrl.pathname !== pathByProfile[route.profile]) return false;
      for (const key of ["range", "from", "to"]) {
        if (requestUrl.searchParams.get(key) !== (route.range?.[key] || null)) return false;
      }
      if (route.profile === "artist" || route.profile === "album") {
        return requestUrl.searchParams.get("name")
          === (route.profile === "artist" ? route.item.name : route.item.album);
      }
      return requestUrl.searchParams.get("title") === route.item.title
        && JSON.stringify(requestUrl.searchParams.getAll("artists"))
          === JSON.stringify(route.item.artists);
    }

    function setProfileFeedback(message, { error = false, retry = false } = {}) {
      const status = document.getElementById("profile-feedback");
      status.replaceChildren();
      if (message) status.append(document.createTextNode(message));
      if (retry) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "secondary-button";
        button.dataset.profileAction = "retry";
        button.textContent = "Reintentar";
        status.append(button);
      }
      status.classList.toggle("is-error", error);
      status.hidden = !message;
    }

    function clearProfileFeedback() {
      setProfileFeedback("");
    }

    function themeName() {
      return document.documentElement.dataset.theme || "dark";
    }

    function setTheme(theme) {
      document.documentElement.dataset.theme = theme;
      localStorage.setItem("mss-theme", theme);
      const isDark = theme === "dark";
      document.getElementById("theme-button").innerHTML = isDark
        ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"></circle><path d="M12 2v2m0 16v2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42M2 12h2m16 0h2M4.93 19.07l1.42-1.42m11.3-11.3 1.42-1.42"></path></svg>'
        : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5 8.5 8.5 0 1 0 20.5 14.5Z"></path></svg>';
    }

    function chartColors() {
      const style = getComputedStyle(document.documentElement);
      return {
        emerald: style.getPropertyValue("--emerald").trim(),
        mint: style.getPropertyValue("--mint").trim(),
        gold: style.getPropertyValue("--gold").trim(),
        muted: style.getPropertyValue("--muted").trim(),
        grid: style.getPropertyValue("--grid").trim(),
        tooltipBg: style.getPropertyValue("--tooltip-bg").trim(),
        tooltipFg: style.getPropertyValue("--tooltip-fg").trim()
      };
    }

    function renderYearShortcuts(years) {
      const container = document.getElementById("range-year-shortcuts");
      container.replaceChildren();
      const currentYear = String(new Date().getFullYear());
      for (const year of years.slice(0, 3)) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "year-shortcut";
        button.textContent = year;
        button.setAttribute("aria-label", `Filtrar por el año ${year}`);
        button.addEventListener("click", () => {
          const now = new Date();
          const today = [
            now.getFullYear(),
            String(now.getMonth() + 1).padStart(2, "0"),
            String(now.getDate()).padStart(2, "0")
          ].join("-");
          fromDate.value = `${year}-01-01`;
          toDate.value = year === currentYear ? today : `${year}-12-31`;
          fromDate.max = toDate.value;
          toDate.min = fromDate.value;
          updateCustomRange();
        });
        container.append(button);
      }
    }

    function setPanelBusy(panelId, busy) {
      setPanelBusyUi(panelId, busy);
    }

    function showPanelEmpty(panelId) {
      showPanelEmptyUi(panelId, showAllHistory);
    }

    function showAllHistory() {
      document.getElementById("from-date").value = "";
      document.getElementById("to-date").value = "";
      document.getElementById("range-select").value = "all";
      document.querySelectorAll(".period-chip").forEach(chip => {
        chip.setAttribute("aria-pressed", String(chip.dataset.range === "all"));
      });
      loadDashboard();
    }

    function renderEmptyState(container) {
      renderEmptyStateUi(container, showAllHistory);
    }

    function showPanelError(panelId, message, onRetry) {
      showPanelErrorUi(
        panelId,
        message,
        onRetry || (() => loadDashboard({ refresh: true })),
      );
    }

    function rangeParams() {
      const selectedTab = document.querySelector(
        '.section-nav [role="tab"][aria-selected="true"]',
      );
      const selectedPanel = selectedTab
        ? document.getElementById(selectedTab.getAttribute("aria-controls"))
        : null;
      return getRangeParams({
        selectedPanel,
        fromDate: document.getElementById("from-date"),
        toDate: document.getElementById("to-date"),
        rangeSelect: document.getElementById("range-select")
      });
    }

    function currentProfileRange() {
      if (activeEntityProfile?.range
        && document.body.classList.contains("profile-page-active")) {
        return activeEntityProfile.range;
      }
      const params = rangeParams();
      if (params.has("from") && params.has("to")) {
        return { from: params.get("from"), to: params.get("to") };
      }
      return { range: params.get("range") || "all" };
    }

    function applyProfileRange(range) {
      const profileRangeSelect = document.getElementById("profile-range-select");
      const customRange = document.getElementById("profile-custom-range");
      const fromDate = document.getElementById("profile-from-date");
      const toDate = document.getElementById("profile-to-date");
      if (range?.from && range?.to) {
        profileRangeSelect.value = "custom";
        customRange.hidden = false;
        fromDate.value = range.from;
        toDate.value = range.to;
        toDate.min = range.from;
        fromDate.max = range.to;
        document.getElementById("profile-period-caption").textContent =
          `Estadísticas del ${formatDate(range.from)} al ${formatDate(range.to)}.`;
      } else {
        const requestedRange = range?.range || "all";
        profileRangeSelect.value = [...profileRangeSelect.options]
          .some(option => option.value === requestedRange)
          ? requestedRange
          : "all";
        customRange.hidden = true;
        fromDate.value = "";
        toDate.value = "";
        fromDate.removeAttribute("max");
        toDate.removeAttribute("min");
        const selectedOption = profileRangeSelect.selectedOptions[0];
        document.getElementById("profile-period-caption").textContent =
          `Estadísticas limitadas a «${selectedOption.textContent.toLowerCase()}».`;
      }
    }

    function syncDashboardRange(range) {
      const fromDate = document.getElementById("from-date");
      const toDate = document.getElementById("to-date");
      const rangeSelect = document.getElementById("range-select");
      if (range.from && range.to) {
        fromDate.value = range.from;
        toDate.value = range.to;
        toDate.min = range.from;
        fromDate.max = range.to;
      } else {
        fromDate.value = "";
        toDate.value = "";
        fromDate.removeAttribute("max");
        toDate.removeAttribute("min");
        rangeSelect.value = range.range || "all";
      }
      document.querySelectorAll(".period-chip").forEach(button => {
        button.setAttribute(
          "aria-pressed",
          String(!range.from && button.dataset.range === range.range),
        );
      });
    }

    function setProfileRange(route, range) {
      const nextRoute = { ...route, range };
      const nextHash = createProfileHash(
        route.profile,
        route.item,
        route.value,
        range,
      );
      history.replaceState(history.state, "", nextHash);
      lastHandledLocation = location.href;
      activeEntityProfile = nextRoute;
      syncDashboardRange(range);
      applyProfileRange(range);
      void renderEntityProfile(nextRoute, { focus: false, rangeIsSynced: true });
    }

    function updateProfileNavigation() {
      const state = history.state;
      const backButton = document.getElementById("profile-back");
      const returnRoute = parseProfileHash(state?.returnHash || "");
      backButton.hidden = !state?.mssProfileRoute || !state.canGoBack;
      backButton.textContent = returnRoute
        ? "← Perfil anterior"
        : "← Atrás";
    }

    function goToProfileDashboard() {
      const state = history.state;
      const dashboardHash = state?.dashboardHash || "#summary";
      const depth = Math.max(0, Number(state?.profileDepth) || 0);
      if (state?.mssProfileRoute && state.hasDashboardEntry && depth > 0) {
        history.go(-depth);
        return;
      }
      if (state?.mssProfileRoute && depth > 0) {
        pendingProfileHomeHash = dashboardHash;
        history.go(-depth);
        return;
      }
      history.replaceState(null, "", dashboardHash);
      lastHandledLocation = "";
      handleLocationChange();
      window.scrollTo({ top: 0, behavior: "instant" });
    }

    function movePanelContents(sourceSelector, targetSelector) {
      const source = document.querySelector(sourceSelector);
      const target = typeof targetSelector === "string"
        ? document.querySelector(targetSelector)
        : targetSelector;
      const panel = source?.closest(".panel");
      if (panel && target) target.append(panel);
    }

    function prepareDashboardLayout() {
      const appbar = document.getElementById("appbar");
      const sectionNav = document.querySelector(".section-nav");
      const filters = document.querySelector(".filters");
      const scopeBadge = document.getElementById("scope-badge");
      if (sectionNav && filters) appbar.append(sectionNav, filters);
      if (scopeBadge && filters) filters.append(scopeBadge);

      const summaryOverview = document.getElementById("summary-overview");
      summaryOverview.append(
        document.getElementById("overview"),
        document.getElementById("now-playing-card"),
        document.querySelector(".overview-grid:not(.overview-grid--secondary)"),
        document.querySelector(".more-metrics"),
      );

      const summaryPanels = document.getElementById("summary-panels");
      const timelinePanel = document.getElementById("timeline-chart")?.closest(".panel");
      if (timelinePanel) summaryPanels.insertBefore(timelinePanel, summaryPanels.firstChild);
      document.getElementById("summary-rankings").style.display = "contents";
      document.getElementById("summary-recent").append(document.getElementById("recent"));

      const recapPane = document.getElementById("history-pane-recap");
      recapPane.append(
        document.getElementById("overall-report"),
        document.getElementById("year-recap"),
      );
      const reportPane = document.getElementById("history-pane-reports");
      reportPane.append(document.getElementById("report-history"));
      movePanelContents("#year-chart", "#history-pane-recap");
      movePanelContents("#period-leaders-chart", "#history-pane-artists");
      movePanelContents("#period-leaders-table", "#history-pane-artists");
      movePanelContents("#artist-lifecycle-table", "#history-pane-artists");
      movePanelContents("#inactive-artists-table", "#history-pane-artists");
      movePanelContents("#comparison-summary", "#history-pane-milestones");
      movePanelContents("#milestones-summary", "#achievement-legacy-milestones");
      movePanelContents("#artists-to-100-table", "#achievement-legacy-milestones");
      movePanelContents("#projection-summary", "#history-pane-milestones");
      movePanelContents("#sessions-summary", "#habits-extra-grid");
      movePanelContents("#marathons-table", "#habits-extra-grid");
      movePanelContents("#streak-summary", "#habits-extra-grid");
      movePanelContents("#quality-summary", "#settings-view-quality");
      movePanelContents("#aliases-table", "#settings-view-quality");

      const catalogLayout = document.getElementById("catalog-layout");
      for (const selector of [
        "#enrichment-duration-summary",
        "#enrichment-decades-chart",
        "#enrichment-genres-chart",
        "#enrichment-areas-chart",
        "#enrichment-countries-chart",
        "#enrichment-artist-tags-chart",
        "#enrichment-types-chart",
      ]) {
        movePanelContents(selector, catalogLayout);
      }

      const pageSize = document.getElementById("rank-page-size");
      if (pageSize) {
        const label = pageSize.previousElementSibling;
        if (label) label.hidden = true;
        pageSize.hidden = true;
        const footer = document.createElement("div");
        footer.className = "rank-page-size-footer";
        const footerLabel = document.createElement("span");
        footerLabel.textContent = "Mostrar";
        const choices = document.createElement("div");
        choices.className = "segmented rank-page-size";
        choices.setAttribute("role", "group");
        choices.setAttribute("aria-label", "Filas por página");
        for (const value of ["10", "20", "50", "100"]) {
          const button = document.createElement("button");
          button.type = "button";
          button.dataset.pageSize = value;
          button.textContent = value;
          button.setAttribute("aria-pressed", String(pageSize.value === value));
          choices.append(button);
        }
        footer.append(footerLabel, choices, pageSize);
        document.querySelector("#panel-rankings .panel").append(footer);
      }

      const currentRankHeading = document.querySelector("#rankings .section-heading h2");
      if (currentRankHeading) currentRankHeading.textContent = "Tus favoritos";
      const currentRankOptions = document.querySelector("#rankings .section-heading .rank-options");
      if (currentRankOptions) currentRankOptions.hidden = true;
      const latestTitle = document.querySelector("#recent .section-heading h2");
      if (latestTitle) latestTitle.textContent = "Últimas escuchas";
      const latestEyebrow = document.querySelector("#recent .section-heading .eyebrow");
      if (latestEyebrow) latestEyebrow.textContent = "ÚLTIMAS ESCUCHAS";
    }

    function withParams(path, params, extra = {}) {
      const query = new URLSearchParams(params);
      for (const [key, value] of Object.entries(extra)) query.set(key, value);
      return request(path, query);
    }

    function clearDashboardSnapshot() {
      try {
        localStorage.removeItem(dashboardSnapshotStorageKey);
      } catch (error) {
        console.warn("No se pudo borrar la última vista guardada.", error);
      }
    }

    function readDashboardSnapshot(activeTab, params, pageSize) {
      try {
        const serialized = localStorage.getItem(dashboardSnapshotStorageKey);
        if (!serialized) return null;
        const snapshot = JSON.parse(serialized);
        if (
          snapshot.version !== 2
          || snapshot.activeTab !== activeTab
          || snapshot.params !== params.toString()
          || snapshot.pageSize !== pageSize
          || snapshot.artistSearch !== (
            activeTab === "panel-rankings"
              ? document.getElementById("artist-search").value.trim()
              : ""
          )
          || !snapshot.summary
          || !snapshot.tabData
        ) {
          return null;
        }
        return snapshot;
      } catch (error) {
        console.warn("No se pudo leer la última vista guardada.", error);
        clearDashboardSnapshot();
        return null;
      }
    }

    function saveDashboardSnapshot(activeTab, params, pageSize, summary, tabData) {
      if (activeTab === "panel-reports") return;
      try {
        const serialized = JSON.stringify({
          version: 2,
          activeTab,
          params: params.toString(),
          pageSize,
          artistSearch: activeTab === "panel-rankings"
            ? document.getElementById("artist-search").value.trim()
            : "",
          summary,
          tabData
        });
        if (serialized.length > dashboardSnapshotMaxLength) {
          clearDashboardSnapshot();
          console.warn("La última vista es demasiado grande para guardarla localmente.");
          return;
        }
        localStorage.setItem(dashboardSnapshotStorageKey, serialized);
      } catch (error) {
        console.warn("No se pudo guardar la última vista.", error);
      }
    }

    function renderNowPlaying(data) {
      const playing = data.playing === true;
      currentNowPlaying = playing ? data : null;
      nowPlayingCard.dataset.state = playing ? "playing" : "idle";
      nowPlayingCard.hidden = !playing;
      nowPlayingTrack.textContent = playing
        ? data.track || "Pista sin título"
        : "No hay una canción reproduciéndose";
      nowPlayingArtist.textContent = playing
        ? data.artist || "Artista desconocido"
        : "Pano Scrobbler enviará aquí la pista actual";
      nowPlayingAlbum.textContent = playing ? data.album || "" : "";
      nowPlayingAlbum.hidden = !playing || !data.album;
      nowPlayingStatus.textContent = playing ? "En reproducción" : "Sin reproducción";
      const popover = document.getElementById("now-playing-popover");
      popover.hidden = !playing;
      if (!playing) popover.open = false;
      const track = data.track || "Pista sin título";
      const artist = data.artist || "Artista desconocido";
      document.getElementById("now-playing-pill-text").textContent =
        `${track} — ${artist}`;
      document.getElementById("now-playing-pill").title = `${track} — ${artist}`;
      document.getElementById("now-playing-pill-track").textContent = track;
      document.getElementById("now-playing-pill-artist").textContent = artist;
      document.getElementById("now-playing-pill-album").textContent = data.album || "";
      document.getElementById("now-playing-pill-album").hidden = !data.album;
      document.getElementById("now-playing-pill-status").textContent =
        playing ? "En reproducción" : "Sin reproducción";
    }

    async function loadNowPlaying() {
      if (nowPlayingRequestPending) return;
      nowPlayingRequestPending = true;
      const revision = ++nowPlayingRevision;
      try {
        const data = await request("now-playing", new URLSearchParams(), { refresh: true });
        if (revision !== nowPlayingRevision) return;
        nowPlayingFailures = 0;
        renderNowPlaying(data);
      } catch {
        if (revision !== nowPlayingRevision) return;
        nowPlayingFailures += 1;
        currentNowPlaying = null;
        nowPlayingCard.dataset.state = "error";
        nowPlayingCard.hidden = true;
        document.getElementById("now-playing-popover").hidden = true;
        nowPlayingTrack.textContent = "Estado no disponible";
        nowPlayingArtist.textContent = "Se volverá a intentar automáticamente";
        nowPlayingAlbum.hidden = true;
        nowPlayingStatus.textContent = "No se pudo actualizar";
      } finally {
        nowPlayingRequestPending = false;
      }
    }

    function scheduleNowPlaying() {
      if (nowPlayingTimer !== null) window.clearTimeout(nowPlayingTimer);
      nowPlayingTimer = null;
      if (document.hidden) return;
      const delay = NOW_PLAYING_INTERVAL_MS * Math.min(2 ** nowPlayingFailures, 6);
      nowPlayingTimer = window.setTimeout(async () => {
        nowPlayingTimer = null;
        await loadNowPlaying();
        scheduleNowPlaying();
      }, delay);
    }

    function startNowPlayingPolling() {
      if (nowPlayingTimer !== null) window.clearTimeout(nowPlayingTimer);
      nowPlayingTimer = null;
      if (!document.hidden) {
        void loadNowPlaying().finally(scheduleNowPlaying);
      }
    }

    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        if (nowPlayingTimer !== null) window.clearTimeout(nowPlayingTimer);
        nowPlayingTimer = null;
      } else {
        void loadNowPlaying().finally(scheduleNowPlaying);
      }
    });

    function showError(message) {
      pageErrorMessage.textContent = message;
      pageError.style.display = message ? "flex" : "none";
    }

    function setLoadStatus(message, title, state) {
      loadStatus.textContent = message;
      loadStatus.title = title;
      loadStatus.dataset.state = state;
      loadStatusDot.dataset.state = state;
    }

    function addCell(row, value, className = "", label = "") {
      const cell = document.createElement("td");
      if (className) cell.className = className;
      if (label) cell.dataset.label = label;
      cell.textContent = value == null ? "—" : String(value);
      row.append(cell);
    }

    function renderTable(containerId, rows, columns, rankOffset = 0) {
      const container = document.getElementById(containerId);
      container.replaceChildren();
      if (!rows || rows.length === 0) {
        renderEmptyState(container);
        return;
      }
      const table = document.createElement("table");
      const panelHeading = container.closest(".panel")?.querySelector("h3");
      if (panelHeading?.textContent) {
        table.setAttribute("aria-label", panelHeading.textContent);
        const caption = document.createElement("caption");
        caption.className = "sr-only";
        caption.textContent = panelHeading.textContent;
        table.append(caption);
      }
      const head = document.createElement("thead");
      const header = document.createElement("tr");
      for (const column of columns) {
        const th = document.createElement("th");
        th.scope = "col";
        th.textContent = column.label;
        if (column.numeric) th.className = "number-cell";
        header.append(th);
      }
      head.append(header);
      table.append(head);
      const body = document.createElement("tbody");
      rows.forEach((item, index) => {
        const row = document.createElement("tr");
        for (const column of columns) {
          if (column.rank) {
            addCell(row, String(rankOffset + index + 1), "rank-cell", column.label);
          } else {
            let value = item[column.key];
            if (column.format) value = column.format(value, item);
            const subline = column.sub ? column.sub(item) : null;
            if (column.profile || column.profileList) {
              const cell = document.createElement("td");
              cell.dataset.label = column.label;
              if (column.profileList) {
                const links = document.createElement("span");
                appendEntityLinks(
                  links,
                  column.profileList,
                  value,
                  item,
                  openEntityProfile
                );
                cell.append(links);
              } else {
                const button = createEntityLink(
                  column.profile,
                  item,
                  value,
                  openEntityProfile
                );
                if (button) cell.append(button);
                else cell.textContent = "—";
              }
              if (subline) {
                const sub = document.createElement("span");
                sub.className = "rank-subline";
                sub.textContent = String(subline);
                cell.append(sub);
              }
              row.append(cell);
            } else {
              const cell = document.createElement("td");
              cell.dataset.label = column.label;
              if (column.numeric) cell.className = column.bar ? "rank-value-cell" : "number-cell";
              cell.textContent = value == null ? "—" : String(value);
              if (column.bar) {
                const scaleMaximum = Math.max(0, ...rows.map(candidate => Number(candidate[column.key]) || 0));
                cell.style.setProperty("--rank-share", `${scaleMaximum ? Number(item[column.key]) / scaleMaximum * 100 : 0}%`);
              }
              if (subline) {
                const sub = document.createElement("span");
                sub.className = "rank-subline";
                sub.textContent = String(subline);
                cell.append(sub);
              }
              row.append(cell);
            }
          }
        }
        body.append(row);
      });
      table.append(body);
      container.append(table);
    }

    function renderPaginatedTable(containerId, rows, columns) {
      const safeRows = Array.isArray(rows) ? rows : [];
      const pageCount = Math.ceil(safeRows.length / detailPageSize);
      const maxOffset = Math.max(0, (pageCount - 1) * detailPageSize);
      const offset = Math.min(tablePageOffsets.get(containerId) || 0, maxOffset);
      tablePageOffsets.set(containerId, offset);
      renderTable(
        containerId,
        safeRows.slice(offset, offset + detailPageSize),
        columns,
        offset
      );

      const container = document.getElementById(containerId);
      const pagerId = `${containerId}-pager`;
      let pager = document.getElementById(pagerId);
      if (!pager) {
        pager = document.createElement("div");
        pager.id = pagerId;
        pager.className = "table-pager";
        container.after(pager);
      }
      pager.replaceChildren();
      pager.hidden = pageCount <= 1;
      if (pager.hidden) return;

      const label = document.createElement("span");
      label.textContent =
        `Mostrando ${formatNumber(offset + 1)}–${formatNumber(Math.min(offset + detailPageSize, safeRows.length))}` +
        ` de ${formatNumber(safeRows.length)} · página ${formatNumber(offset / detailPageSize + 1)} de ${formatNumber(pageCount)}`;
      const controls = document.createElement("div");
      controls.className = "pager-actions";
      const previous = document.createElement("button");
      previous.type = "button";
      previous.textContent = "Anterior";
      previous.disabled = offset === 0;
      previous.addEventListener("click", () => {
        tablePageOffsets.set(containerId, Math.max(0, offset - detailPageSize));
        renderPaginatedTable(containerId, safeRows, columns);
      });
      const next = document.createElement("button");
      next.type = "button";
      next.textContent = "Siguiente";
      next.disabled = offset + detailPageSize >= safeRows.length;
      next.addEventListener("click", () => {
        tablePageOffsets.set(containerId, offset + detailPageSize);
        renderPaginatedTable(containerId, safeRows, columns);
      });
      controls.append(previous, next);
      pager.append(label, controls);
    }

    function resetTablePages() {
      tablePageOffsets.clear();
    }

    function appendAchievementMetrics(parent, entries) {
      const grid = document.createElement("div");
      grid.className = "report-summary-grid profile-achievement-metrics";
      for (const [label, value] of entries) {
        const card = document.createElement("div");
        card.className = "stat-card";
        const caption = document.createElement("span");
        caption.className = "stat-label";
        caption.textContent = label;
        const total = document.createElement("strong");
        total.className = "stat-value";
        total.textContent = value == null ? "—" : String(value);
        card.append(caption, total);
        grid.append(card);
      }
      parent.append(grid);
    }

    function appendAchievementDetails(parent, label, count, rows, renderRow) {
      const details = document.createElement("details");
      details.className = "profile-achievement-details";
      const summary = document.createElement("summary");
      summary.textContent = `${label} · ${formatNumber(count)}`;
      details.append(summary);
      const list = document.createElement("ol");
      list.className = "profile-achievement-list";
      for (const row of rows) list.append(renderRow(row));
      if (!rows.length) {
        const empty = document.createElement("p");
        empty.className = "profile-achievement-empty";
        empty.textContent = "Aún no hay logros en esta categoría.";
        details.append(empty);
      } else {
        details.append(list);
      }
      parent.append(details);
    }

    function achievementTrackRow(row, detail) {
      const entry = document.createElement("li");
      entry.className = "profile-achievement-item";
      const title = createEntityLink(
        "track",
        { title: row.title, artists: row.artists || [] },
        row.title,
        openEntityProfile,
      );
      if (title) entry.append(title);
      else entry.append(document.createTextNode(row.title || "Canción sin título"));
      const metadata = document.createElement("span");
      metadata.className = "profile-achievement-meta";
      metadata.textContent = detail;
      entry.append(metadata);
      return entry;
    }

    function appendArtistAchievements(achievements) {
      const container = document.getElementById("profile-achievements");
      container.replaceChildren();
      if (!achievements) return;

      const heading = document.createElement("h3");
      heading.textContent = "Logros y posiciones";
      const caption = document.createElement("p");
      caption.className = "profile-achievements-caption";
      caption.textContent =
        "Las posiciones actuales usan los datos disponibles hasta hoy; los hitos históricos cuentan solo semanas, meses y años completos.";
      container.append(heading, caption);

      const ranks = achievements.current_ranks || {};
      const positionText = value => value == null ? "Fuera del ranking" : `#${formatNumber(value)}`;
      const positions = document.createElement("section");
      positions.className = "profile-achievement-group";
      const positionsHeading = document.createElement("h4");
      positionsHeading.textContent = "Posición actual de artista";
      positions.append(positionsHeading);
      appendAchievementMetrics(positions, [
        ["Siempre", positionText(ranks.all_time)],
        ["Esta semana", positionText(ranks.week)],
        ["Este mes", positionText(ranks.month)],
        ["Este año", positionText(ranks.year)],
      ]);
      container.append(positions);

      const leaderWins = achievements.period_leader_wins || {};
      const leadership = document.createElement("section");
      leadership.className = "profile-achievement-group";
      const leadershipHeading = document.createElement("h4");
      leadershipHeading.textContent = "Artista más escuchado";
      leadership.append(leadershipHeading);
      const leaderEntries = [
        ["week", "Semanas"],
        ["month", "Meses"],
        ["year", "Años"],
      ];
      appendAchievementMetrics(
        leadership,
        leaderEntries.map(([period, label]) => [
          label,
          formatNumber(leaderWins[period]?.count || 0),
        ]),
      );
      for (const [period, label] of leaderEntries) {
        const rows = leaderWins[period]?.periods || [];
        appendAchievementDetails(
          leadership,
          `${label} como artista #1`,
          leaderWins[period]?.count || 0,
          rows,
          row => {
            const item = document.createElement("li");
            item.textContent = `${formatDate(row.start)} · ${formatNumber(row.plays)} reproducciones`;
            return item;
          },
        );
      }
      container.append(leadership);

      const trackWins = achievements.top_track_wins || {};
      const topSongs = document.createElement("section");
      topSongs.className = "profile-achievement-group";
      const topSongsHeading = document.createElement("h4");
      topSongsHeading.textContent = "Canción más escuchada del periodo";
      topSongs.append(topSongsHeading);
      const songWinEntries = [
        ["month", "Meses"],
        ["year", "Años"],
      ];
      appendAchievementMetrics(
        topSongs,
        songWinEntries.map(([period, label]) => [
          `${label} con canción #1`,
          formatNumber(trackWins[period]?.count || 0),
        ]),
      );
      for (const [period, label] of songWinEntries) {
        const rows = trackWins[period]?.periods || [];
        appendAchievementDetails(
          topSongs,
          `${label} con canción #1`,
          trackWins[period]?.count || 0,
          rows,
          row => achievementTrackRow(
            row,
            `${formatDate(row.start)} · ${formatNumber(row.plays)} reproducciones`,
          ),
        );
      }
      container.append(topSongs);

      const yearlyArtists = achievements.yearly_artist_ranks || [];
      const yearlyArtistCounts = achievements.yearly_artist_counts || {};
      const yearlyArtistSection = document.createElement("section");
      yearlyArtistSection.className = "profile-achievement-group";
      const yearlyArtistHeading = document.createElement("h4");
      yearlyArtistHeading.textContent = "Puestos anuales del artista";
      yearlyArtistSection.append(yearlyArtistHeading);
      appendAchievementMetrics(
        yearlyArtistSection,
        [5, 10, 50, 100].map(limit => [
          `Años en el top ${limit}`,
          formatNumber(yearlyArtistCounts[`top_${limit}`] || 0),
        ]),
      );
      for (const limit of [5, 10, 50, 100]) {
        const rows = yearlyArtists.filter(row => row.position <= limit);
        appendAchievementDetails(
          yearlyArtistSection,
          `Puestos anuales en el top ${limit}`,
          yearlyArtistCounts[`top_${limit}`] || 0,
          rows,
          row => {
            const item = document.createElement("li");
            item.textContent = `${row.year} · #${formatNumber(row.position)} · ${formatNumber(row.plays)} reproducciones`;
            return item;
          },
        );
      }
      container.append(yearlyArtistSection);

      const yearlyTracks = achievements.yearly_track_ranks || [];
      const yearlyTrackCounts = achievements.yearly_track_counts || {};
      const yearlyTrackSection = document.createElement("section");
      yearlyTrackSection.className = "profile-achievement-group";
      const yearlyTrackHeading = document.createElement("h4");
      yearlyTrackHeading.textContent = "Canciones en los tops anuales";
      yearlyTrackSection.append(yearlyTrackHeading);
      appendAchievementMetrics(
        yearlyTrackSection,
        [5, 10, 50, 100].map(limit => [
          `Apariciones en el top ${limit}`,
          formatNumber(yearlyTrackCounts[`top_${limit}`] || 0),
        ]),
      );
      for (const limit of [5, 10, 50, 100]) {
        const rows = yearlyTracks.filter(row => row.position <= limit);
        appendAchievementDetails(
          yearlyTrackSection,
          `Canciones en el top ${limit} anual`,
          yearlyTrackCounts[`top_${limit}`] || 0,
          rows,
          row => achievementTrackRow(
            row,
            `${row.year} · #${formatNumber(row.position)} · ${formatNumber(row.plays)} reproducciones`,
          ),
        );
      }
      container.append(yearlyTrackSection);

      const certifications = achievements.certifications || {};
      const certifiedTracks = certifications.tracks || [];
      const certificationSection = document.createElement("section");
      certificationSection.className = "profile-achievement-group";
      const certificationHeading = document.createElement("h4");
      certificationHeading.textContent = "Discos de Oro, Platino y Diamante";
      certificationSection.append(certificationHeading);
      appendAchievementMetrics(certificationSection, [
        ["Discos de Oro · ≥50 reproducciones", formatNumber(certifications.gold || 0)],
        ["Discos de Platino · ≥75 reproducciones", formatNumber(certifications.platinum || 0)],
        ["Discos de Diamante · ≥100 reproducciones", formatNumber(certifications.diamond || 0)],
      ]);
      for (const [tier, label, threshold] of [
        ["gold", "Oro", 50],
        ["platinum", "Platino", 75],
        ["diamond", "Diamante", 100],
      ]) {
        const rows = certifiedTracks.filter(row => row.plays >= threshold);
        appendAchievementDetails(
          certificationSection,
          `Canciones que alcanzan disco de ${label} (≥${threshold})`,
          certifications[tier] || 0,
          rows,
          row => achievementTrackRow(
            row,
            `${formatNumber(row.plays)} reproducciones`,
          ),
        );
      }
      container.append(certificationSection);

      const allTimeTracks = achievements.all_time_track_ranks || [];
      const allTimeTrackCounts = achievements.all_time_track_counts || {};
      const allTimeSection = document.createElement("section");
      allTimeSection.className = "profile-achievement-group";
      const allTimeHeading = document.createElement("h4");
      allTimeHeading.textContent = "Canciones actuales en el ranking histórico";
      allTimeSection.append(allTimeHeading);
      appendAchievementMetrics(
        allTimeSection,
        [5, 10, 50, 100, 200].map(limit => [
          `Canciones en el top ${limit}`,
          formatNumber(allTimeTrackCounts[`top_${limit}`] || 0),
        ]),
      );
      for (const limit of [5, 10, 50, 100, 200]) {
        const rows = allTimeTracks.filter(row => row.position <= limit);
        appendAchievementDetails(
          allTimeSection,
          `Canciones en el top ${limit} histórico`,
          allTimeTrackCounts[`top_${limit}`] || 0,
          rows,
          row => achievementTrackRow(
            row,
            `#${formatNumber(row.position)} · ${formatNumber(row.plays)} reproducciones`,
          ),
        );
      }
      container.append(allTimeSection);
      const historyDetails = document.createElement("details");
      historyDetails.className = "profile-achievement-history";
      const historySummary = document.createElement("summary");
      historySummary.textContent = "Historial de posiciones y logros anteriores";
      const historyContent = document.createElement("div");
      historyContent.append(...container.childNodes);
      historyDetails.append(historySummary, historyContent);
      const certificationSummary = document.createElement("section");
      certificationSummary.className = "profile-certification-summary";
      const certificationSummaryHeading = document.createElement("h4");
      certificationSummaryHeading.textContent = "Discos de Oro, Platino y Diamante";
      const certificationSummaryCaption = document.createElement("p");
      certificationSummaryCaption.textContent =
        "Las canciones certificadas y el historial completo siguen disponibles.";
      appendAchievementMetrics(certificationSummary, [
        ["Oro · ≥50", formatNumber(certifications.gold || 0)],
        ["Platino · ≥75", formatNumber(certifications.platinum || 0)],
        ["Diamante · ≥100", formatNumber(certifications.diamond || 0)],
      ]);
      const historyButton = document.createElement("button");
      historyButton.type = "button";
      historyButton.className = "secondary-button";
      historyButton.textContent = "Ver canciones certificadas y posiciones";
      historyButton.addEventListener("click", () => {
        historyDetails.open = true;
        historyDetails.scrollIntoView({ behavior: "smooth", block: "start" });
      });
      certificationSummary.append(
        certificationSummaryHeading,
        certificationSummaryCaption,
        historyButton,
      );
      container.replaceChildren(certificationSummary, historyDetails);
    }

    function appendTrackAchievements(achievements) {
      const container = document.getElementById("profile-achievements");
      container.replaceChildren();
      if (!achievements) return;

      const heading = document.createElement("h3");
      heading.textContent = "Posiciones y logros";
      const caption = document.createElement("p");
      caption.className = "profile-achievements-caption";
      caption.textContent =
        "Las posiciones actuales incluyen las reproducciones disponibles hasta hoy; los hitos cuentan solo meses y años completos.";
      container.append(heading, caption);

      const positionText = value =>
        value == null ? "Fuera del ranking" : `#${formatNumber(value)}`;
      const positions = document.createElement("section");
      positions.className = "profile-achievement-group";
      const positionsHeading = document.createElement("h4");
      positionsHeading.textContent = "Posición actual de la canción";
      positions.append(positionsHeading);
      const ranks = achievements.current_ranks || {};
      appendAchievementMetrics(positions, [
        ["Siempre", positionText(ranks.all_time)],
        ["Este año", positionText(ranks.year)],
      ]);
      container.append(positions);

      const wins = achievements.top_song_wins || {};
      const leadership = document.createElement("section");
      leadership.className = "profile-achievement-group";
      const leadershipHeading = document.createElement("h4");
      leadershipHeading.textContent = "Canción más escuchada";
      leadership.append(leadershipHeading);
      const periods = [
        ["month", "Mes"],
        ["year", "Año"],
      ];
      appendAchievementMetrics(
        leadership,
        periods.map(([period, label]) => {
          const count = wins[period]?.count || 0;
          return [
            `Canción del ${label.toLowerCase()}`,
            count ? `Sí · ${formatNumber(count)} ${count === 1 ? "vez" : "veces"}` : "Nunca",
          ];
        }),
      );
      for (const [period, label] of periods) {
        const rows = wins[period]?.periods || [];
        appendAchievementDetails(
          leadership,
          `${label === "Mes" ? "Meses" : "Años"} como canción #1`,
          wins[period]?.count || 0,
          rows,
          row => {
            const item = document.createElement("li");
            item.textContent =
              `${formatDate(row.start)} · ${formatNumber(row.plays)} reproducciones`;
            return item;
          },
        );
      }
      container.append(leadership);
      const historyDetails = document.createElement("details");
      historyDetails.className = "profile-achievement-history";
      const historySummary = document.createElement("summary");
      historySummary.textContent = "Historial de posiciones y canciones del año";
      const historyContent = document.createElement("div");
      historyContent.append(...container.childNodes);
      historyDetails.append(historySummary, historyContent);
      container.replaceChildren(historyDetails);
    }

    function appendAchievementVitrine(data, profile) {
      const container = document.getElementById("profile-achievements");
      if (profile === "artist") {
        const showcase = document.createElement("section");
        showcase.className = "profile-achievement-showcase";
        const heading = document.createElement("div");
        heading.className = "profile-achievement-heading";
        heading.append(
          createAchievementMedal(
            data.level.level,
            "trophy",
            `Nivel ${data.level.level}, ${data.level.name}`,
          ),
        );
        const copy = document.createElement("div");
        const title = document.createElement("h3");
        title.textContent = `${data.level.name} · ${formatNumber(data.level.points)} puntos`;
        const caption = document.createElement("p");
        caption.textContent = `${formatNumber(data.medals)} medallas en ${data.families_with_medals} familias`;
        copy.append(title, caption);
        heading.append(copy);
        showcase.append(heading);
        if (data.level.next) {
          const next = document.createElement("p");
          next.className = "achievement-next";
          next.textContent =
            `Siguiente nivel: ${data.level.next.name} · faltan ${formatNumber(data.level.next.remaining)} puntos`;
          showcase.append(next);
          appendAchievementProgress(
            showcase,
            data.level,
            data.level.points,
            "puntos",
          );
        }
        const positions = document.createElement("div");
        positions.className = "achievement-summary-stats";
        for (const [label, value] of [
          ["Siempre", data.positions.all_time],
          ["Esta semana", data.positions.week],
          ["Este mes", data.positions.month],
          ["Este año", data.positions.year]
        ]) {
          const item = document.createElement("div");
          const name = document.createElement("span");
          name.textContent = label;
          const rank = document.createElement("strong");
          rank.textContent = value == null ? "Fuera del ranking" : `#${formatNumber(value)}`;
          item.append(name, rank);
          positions.append(item);
        }
        showcase.append(positions);
        if (data.tags.length) {
          const tags = document.createElement("div");
          tags.className = "achievement-tags";
          for (const tag of data.tags) {
            const chip = document.createElement("span");
            chip.textContent = tag.code.replace("tag_", "").replaceAll("_", " ");
            tags.append(chip);
          }
          showcase.append(tags);
        }
        if (data.discovery_guarded) {
          const note = document.createElement("p");
          note.className = "achievement-discovery-note";
          note.textContent =
            "Los logros de descubrimiento no cuentan para artistas que aparecen al inicio del historial.";
          showcase.append(note);
        }
        const grid = document.createElement("div");
        grid.className = "profile-achievement-grid";
        for (const family of data.families) {
          grid.append(renderAchievementCard(family));
        }
        showcase.append(grid);
        container.prepend(showcase);
        return;
      }

      if (profile === "album") {
        if (!data.album) {
          const message = document.createElement("p");
          message.className = "profile-achievement-error";
          message.textContent = "No se encontraron medallas para este álbum.";
          container.append(message);
          return;
        }
        const showcase = document.createElement("section");
        showcase.className = "profile-achievement-showcase";
        const heading = document.createElement("h3");
        heading.textContent = `Medallas de ${data.album.name}`;
        const grid = document.createElement("div");
        grid.className = "profile-achievement-grid";
        for (const family of data.families) {
          grid.append(renderAchievementCard(family));
        }
        showcase.append(heading, grid);
        container.append(showcase);
        return;
      }

      const tracks = data.tracks || [];
      if (!tracks.length) {
        const message = document.createElement("p");
        message.className = "profile-achievement-error";
        message.textContent = "No se encontraron medallas para esta canción.";
        container.append(message);
        return;
      }
      for (const track of tracks) {
        const showcase = document.createElement("section");
        showcase.className = "profile-achievement-showcase";
        const heading = document.createElement("h3");
        heading.textContent = `Medallas de ${track.track.title}`;
        showcase.append(heading);
        const grid = document.createElement("div");
        grid.className = "profile-achievement-grid";
        for (const family of track.families) {
          grid.append(renderAchievementCard(family));
        }
        showcase.append(grid);
        container.prepend(showcase);
      }
    }

    async function loadAchievementProfile(route, revision, profile) {
      const params = new URLSearchParams();
      const path = `achievements/${profile}`;
      if (profile === "artist") {
        params.set("name", route.item.name);
      } else if (profile === "track") {
        params.set("title", route.item.title);
        for (const artist of route.item.artists || []) params.append("artists", artist);
      } else {
        params.set("name", route.item.album);
      }
      try {
        const data = await request(path, params);
        if (revision !== profileRequestRevision) return;
        appendAchievementVitrine(data, profile);
      } catch (error) {
        if (revision !== profileRequestRevision) return;
        console.warn("No se pudieron cargar las medallas del perfil.", error);
        const message = document.createElement("p");
        message.className = "profile-achievement-error";
        message.textContent = error instanceof Error
          ? `No se pudieron cargar las medallas: ${error.message}`
          : "No se pudieron cargar las medallas del perfil.";
        document.getElementById("profile-achievements").append(message);
      }
    }

    async function openEntityProfile(profile, item, value) {
      let range;
      try {
        range = currentProfileRange();
      } catch (error) {
        showError(error instanceof Error ? error.message : "Selecciona un periodo válido antes de abrir el perfil.");
        return;
      }
      if (!parseProfileHash(location.hash)
        && document.activeElement instanceof HTMLElement
        && document.activeElement !== document.body) {
        profileReturnFocus = document.activeElement;
      }
      const hash = createProfileHash(profile, item, value, range);
      if (hash !== location.hash) {
        const previousRoute = parseProfileHash(location.hash);
        const dashboardHash = history.state?.mssProfileRoute
          ? history.state.dashboardHash || "#summary"
          : location.hash === "#settings"
            ? `#${settingsReturnTab.replace("tab-", "")}`
            : tabFromHash() ? location.hash : "#summary";
        const hasDashboardEntry = history.state?.mssProfileRoute
          ? Boolean(history.state.hasDashboardEntry)
          : !previousRoute && Boolean(tabFromHash() || location.hash === "#settings");
        history.pushState(
          {
            mssProfileRoute: true,
            returnHash: location.hash || dashboardHash,
            dashboardHash,
            hasDashboardEntry,
            profileDepth: previousRoute
              ? Math.max(0, Number(history.state?.profileDepth) || 0) + 1
              : 1,
            canGoBack: true,
          },
          "",
          hash,
        );
        window.scrollTo({ top: 0, behavior: "instant" });
      }
      lastHandledLocation = location.href;
      const route = parseProfileHash(hash);
      if (route) await renderEntityProfile(route);
    }

    function showEntityProfilePage(route, { focus = true } = {}) {
      activeEntityProfile = route;
      setProfileTitle(route.value);
      settingsMode = false;
      document.body.classList.remove("settings-mode");
      document.body.classList.add("profile-page-active");
      document.getElementById("entity-profile-page").hidden = false;
      document.getElementById("panel-settings").hidden = true;
      document.getElementById("appbar").hidden = true;
      updateProfileNavigation();
      if (focus) document.getElementById("profile-title").focus({ preventScroll: true });
    }

    function leaveEntityProfilePage() {
      if (!document.body.classList.contains("profile-page-active")) return;
      document.body.classList.remove("profile-page-active");
      document.getElementById("entity-profile-page").hidden = true;
      activeEntityProfile = null;
      document.title = dashboardDocumentTitle;
      profileRequestRevision += 1;
    }

    function setProfileTitle(title) {
      const value = String(title || "Detalle");
      document.getElementById("profile-title").textContent = value;
      document.title = `${value} · mss`;
    }

    async function renderEntityProfile(route, {
      focus = true,
      refresh = false,
      rangeIsSynced = false
    } = {}) {
      if (!route) return;
      if (!route.range) {
        route = { ...route, range: currentProfileRange() };
        history.replaceState(
          history.state,
          "",
          createProfileHash(route.profile, route.item, route.value, route.range),
        );
        lastHandledLocation = location.href;
      }
      if (!rangeIsSynced) syncDashboardRange(route.range);
      applyProfileRange(route.range);
      showEntityProfilePage(route, { focus });
      const revision = ++profileRequestRevision;
      const profileKey = createProfileHash(
        route.profile,
        route.item,
        route.value,
        route.range,
      );
      if (lastRenderedProfileKey !== profileKey) {
        tablePageOffsets.set("profile-primary-list", 0);
        tablePageOffsets.set("profile-recent-list", 0);
        lastRenderedProfileKey = profileKey;
      }
      for (const id of ["profile-primary-list-pager", "profile-recent-list-pager"]) {
        const pager = document.getElementById(id);
        if (pager) {
          pager.replaceChildren();
          pager.hidden = true;
        }
      }
      const profilePage = document.getElementById("entity-profile-page");
      profilePage.setAttribute("aria-busy", "true");
      document.getElementById("profile-achievements").replaceChildren();
      const kind = {
        artist: "PERFIL DE ARTISTA",
        track: "PERFIL DE CANCIÓN",
        album: "PERFIL DE ÁLBUM",
      }[route.profile];
      document.getElementById("profile-kind").textContent = kind;
      setProfileTitle(route.value);
      renderStatCards("profile-summary", [["Cargando", "Perfil"]]);
      document.getElementById("profile-primary-list").replaceChildren();
      document.getElementById("profile-recent-list").replaceChildren();
      setProfileFeedback("Cargando perfil…");

      const params = new URLSearchParams(route.range);
      try {
        let data;
        if (route.profile === "artist") {
          params.set("name", route.item.name);
          data = await request("artist-profile", params, { refresh });
          if (revision !== profileRequestRevision) return;
          setProfileTitle(data.name || route.value);
          renderStatCards("profile-summary", [
            ["Reproducciones totales", formatNumber(data.plays)],
            ["Días activos", formatNumber(data.activeDays || data.active_days)],
            ["Canciones distintas", formatNumber(data.tracks)],
            ["Álbumes", formatNumber(data.albums)],
            ["Primera escucha", formatDateTime(data.first_play)],
            ["Última escucha", formatDateTime(data.last_play)]
          ]);
          appendArtistAchievements(data.achievements);
          void loadAchievementProfile(route, revision, "artist");
          document.getElementById("profile-primary-list-title").textContent = "Temas principales";
          renderPaginatedTable("profile-primary-list", data.top_tracks, [
            { label: "Canción", key: "title", profile: "track" },
            { label: "Reproducciones", key: "plays", numeric: true, format: formatNumber },
            { label: "Días activos", key: "active_days", numeric: true, format: formatNumber }
          ]);
          renderPaginatedTable("profile-recent-list", data.recent, [
            { label: "Fecha", key: "played_at", format: formatDateTime },
            { label: "Canción", key: "title", profile: "track" },
            { label: "Álbum", key: "album", profile: "album" }
          ]);
        } else if (route.profile === "track") {
          params.set("title", route.item.title);
          for (const artist of route.item.artists) params.append("artists", artist);
          data = await request("track-profile", params, { refresh });
          if (revision !== profileRequestRevision) return;
          setProfileTitle(data.title || route.value);
          renderStatCards("profile-summary", [
            ["Reproducciones totales", formatNumber(data.plays)],
            ["Días activos", formatNumber(data.active_days)],
            ["Artistas", data.artists, { profileList: "artist" }],
            [
              "Álbum",
              data.album || "Sencillo / no identificado",
              data.album ? { profile: "album", item: { album: data.album } } : undefined
            ],
            ["Primera escucha", formatDateTime(data.first_play)],
            ["Última escucha", formatDateTime(data.last_play)]
          ]);
          appendTrackAchievements(data.achievements);
          void loadAchievementProfile(route, revision, "track");
          document.getElementById("profile-primary-list-title").textContent = "Créditos";
          renderPaginatedTable("profile-primary-list", (data.artists || []).map(name => ({ name })), [
            { label: "Artista", key: "name", profile: "artist" }
          ]);
          renderPaginatedTable("profile-recent-list", data.recent, [
            { label: "Fecha", key: "played_at", format: formatDateTime },
            { label: "Álbum", key: "album", profile: "album" }
          ]);
        } else {
          params.set("name", route.item.album);
          data = await request("album-profile", params, { refresh });
          if (revision !== profileRequestRevision) return;
          setProfileTitle(data.album || route.value);
          renderStatCards("profile-summary", [
            ["Reproducciones totales", formatNumber(data.plays)],
            ["Días activos", formatNumber(data.active_days)],
            ["Canciones distintas", formatNumber(data.tracks)],
            ["Artistas", data.artists, { profileList: "artist" }],
            ["Primera escucha", formatDateTime(data.first_play)],
            ["Última escucha", formatDateTime(data.last_play)]
          ]);
          void loadAchievementProfile(route, revision, "album");
          document.getElementById("profile-primary-list-title").textContent = "Temas del álbum";
          renderPaginatedTable("profile-primary-list", data.top_tracks, [
            { label: "Canción", key: "title", profile: "track" },
            { label: "Reproducciones", key: "plays", numeric: true, format: formatNumber },
            { label: "Días activos", key: "active_days", numeric: true, format: formatNumber }
          ]);
          renderPaginatedTable("profile-recent-list", data.recent, [
            { label: "Fecha", key: "played_at", format: formatDateTime },
            { label: "Canción", key: "title", profile: "track" }
          ]);
        }
        clearProfileFeedback();
      } catch (error) {
        if (revision !== profileRequestRevision) return;
        document.getElementById("profile-achievements").replaceChildren();
        renderStatCards("profile-summary", [["Estado", error instanceof Error ? error.message : "No se pudo cargar el perfil"]]);
        setProfileFeedback(
          error instanceof Error ? error.message : "No se pudo cargar el perfil.",
          { error: true, retry: true },
        );
      } finally {
        if (revision === profileRequestRevision) {
          profilePage.setAttribute("aria-busy", "false");
        }
      }
    }

    function openNowPlayingProfile(profile, field) {
      const value = currentNowPlaying?.[field];
      if (!value) return;
      const item = profile === "track"
        ? { title: currentNowPlaying.track, artists: [] }
        : profile === "album"
          ? { album: currentNowPlaying.album }
          : {};
      void openEntityProfile(profile, item, value);
    }

    function setEntityValue(container, profile, item, value) {
      container.replaceChildren();
      const link = createEntityLink(
        profile,
        item,
        value,
        openEntityProfile,
        { inline: true }
      );
      if (link) container.append(link);
      else container.textContent = value == null ? "—" : String(value);
    }

    function renderSummary(summary) {
      document.getElementById("hero-plays").textContent = formatNumber(summary.total_plays);
      const heroArtist = document.getElementById("hero-artist");
      if (summary.top_artist) {
        setEntityValue(
          heroArtist,
          "artist",
          summary.top_artist,
          summary.top_artist.name
        );
      } else {
        heroArtist.textContent = "Aún por descubrir";
      }
      heroArtist.title = summary.top_artist?.name || "";
      document.getElementById("hero-artist-count").textContent = summary.top_artist
        ? `${formatNumber(summary.top_artist.plays)} reproducciones · ${formatDecimal(summary.top_artist_share_percent)}% del total`
        : "";
      document.getElementById("hero-artist-count").title =
        document.getElementById("hero-artist-count").textContent;
      const heroTrack = document.getElementById("hero-track");
      if (summary.top_track) {
        setEntityValue(
          heroTrack,
          "track",
          summary.top_track,
          summary.top_track.title
        );
      } else {
        heroTrack.textContent = "Sin reproducciones";
      }
      heroTrack.title = summary.top_track?.title || "";
      const heroTrackArtists = document.getElementById("hero-track-artists");
      heroTrackArtists.replaceChildren();
      if (summary.top_track) {
        const artistLinks = document.createElement("span");
        appendEntityLinks(
          artistLinks,
          "artist",
          summary.top_track.artists,
          summary.top_track,
          openEntityProfile
        );
        heroTrackArtists.append(artistLinks);
        const detail = document.createElement("span");
        detail.textContent =
          ` · ${formatNumber(summary.top_track.plays)} reproducciones · ${formatDecimal(summary.top_track_share_percent)}% del total`;
        heroTrackArtists.append(detail);
      }
      heroTrackArtists.title = summary.top_track
        ? `${formatArtists(summary.top_track.artists)} · ${formatNumber(summary.top_track.plays)} reproducciones · ${formatDecimal(summary.top_track_share_percent)}% del total`
        : "";
      document.getElementById("metric-artists").textContent = formatNumber(summary.unique_artists);
      document.getElementById("metric-tracks").textContent = formatNumber(summary.unique_tracks);
      document.getElementById("metric-albums").textContent = formatNumber(summary.unique_albums);
      document.getElementById("metric-active-days").textContent = formatNumber(summary.active_days);
      document.getElementById("metric-span").textContent = `${formatNumber(summary.calendar_span_days)} días entre primera y última escucha`;
      document.getElementById("metric-active-average").textContent = formatDecimal(summary.average_plays_per_active_day);
      document.getElementById("metric-calendar-average").textContent = formatDecimal(summary.average_plays_per_calendar_day);
      document.getElementById("metric-median").textContent = formatDecimal(summary.median_plays_per_active_day);
      document.getElementById("metric-repeat-share").textContent = `${formatDecimal(summary.repeat_share_percent)}%`;
      document.getElementById("metric-repeat-detail").textContent = `${formatNumber(summary.repeat_plays)} reproducciones posteriores a la primera de cada canción`;
      document.getElementById("metric-plays-per-track").textContent = formatDecimal(summary.plays_per_unique_track);
      document.getElementById("metric-discovery-share").textContent = `${formatDecimal(summary.discovery_share_percent)}%`;
      document.getElementById("metric-discovery-detail").textContent =
        `${formatNumber(summary.discovery_plays)} primeras escuchas de artistas · ${formatNumber(summary.repeat_artist_plays)} reproducciones posteriores`;
      document.getElementById("metric-top10-share").textContent = `${formatDecimal(summary.top10_artist_share_percent)}%`;
      document.getElementById("metric-top10-detail").textContent =
        `${formatNumber(summary.top10_artist_plays)} reproducciones con al menos un artista del top 10`;
      document.getElementById("metric-single-track-artists").textContent = formatNumber(summary.single_track_artists);
      document.getElementById("period-label").textContent = summary.first_play
        ? `${formatDate(summary.first_play.slice(0, 10))} — ${formatDate(summary.last_play.slice(0, 10))}`
        : "TU HISTORIA MUSICAL";
    }

    function chartOptions() {
      const colors = chartColors();
      return {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { intersect: false, mode: "index" },
        plugins: {
          legend: { labels: { color: colors.muted, usePointStyle: true, boxWidth: 7, boxHeight: 7 } },
          tooltip: { backgroundColor: colors.tooltipBg, titleColor: colors.tooltipFg, bodyColor: colors.tooltipFg, padding: 12, cornerRadius: 12 }
        },
        scales: {
          x: {
            ticks: {
              color: colors.muted,
              maxRotation: 0,
              autoSkip: true,
              maxTicksLimit: window.innerWidth < 720 ? 4 : 8,
              callback(value) {
                return this.type === "category" ? this.getLabelForValue(value) : formatNumber(value);
              }
            },
            grid: { color: colors.grid, drawOnChartArea: false }
          },
          y: {
            beginAtZero: true,
            ticks: {
              color: colors.muted,
              maxTicksLimit: 7,
              callback(value) {
                return this.type === "category" ? this.getLabelForValue(value) : formatNumber(value);
              }
            },
            grid: { color: colors.grid }
          }
        }
      };
    }

    function drawChart(id, config) {
      drawChartModule(id, config, { charts, renderDataDetails: renderChartDataDetails });
    }

    function renderChartDataDetails(canvas, id, chartData) {
      document.querySelector(`[data-chart-data-for="${id}"]`)?.remove();
      const labels = Array.isArray(chartData.labels) ? chartData.labels : [];
      const datasets = Array.isArray(chartData.datasets) ? chartData.datasets : [];
      const primary = datasets[0];
      const values = Array.isArray(primary?.data) ? primary.data.map(value => Number(value) || 0) : [];
      const peakValue = Math.max(0, ...values);
      const peakIndex = peakValue > 0 ? values.indexOf(peakValue) : -1;
      const chartTitle = primary?.label || "Datos";
      const summary = peakIndex >= 0
        ? `Gráfico de ${chartTitle}. Máximo: ${labels[peakIndex]}, ${formatNumber(peakValue)}.`
        : `Gráfico de ${chartTitle}. Sin valores registrados en este periodo.`;
      canvas.setAttribute("aria-label", summary);

      const details = document.createElement("details");
      details.className = "chart-data-details";
      details.dataset.chartDataFor = id;
      const heading = document.createElement("summary");
      heading.textContent = `Ver datos del gráfico · ${chartTitle}`;
      const container = document.createElement("div");
      container.className = "table-wrap";
      details.append(heading, container);
      details.addEventListener("toggle", () => {
        if (!details.open || container.hasChildNodes()) return;
        const table = document.createElement("table");
        table.setAttribute("aria-label", `Datos del gráfico de ${chartTitle}`);
        const caption = document.createElement("caption");
        caption.className = "sr-only";
        caption.textContent = `Valores del gráfico de ${chartTitle}`;
        table.append(caption);
        const head = document.createElement("thead");
        const header = document.createElement("tr");
        for (const label of ["Periodo", ...datasets.map(dataset => dataset.label || "Serie")]) {
          const cell = document.createElement("th");
          cell.scope = "col";
          cell.textContent = label;
          header.append(cell);
        }
        head.append(header);
        table.append(head);
        const body = document.createElement("tbody");
        labels.forEach((label, index) => {
          const row = document.createElement("tr");
          addCell(row, label, "", "Periodo");
          for (const dataset of datasets) {
            const value = dataset.data?.[index];
            const formatted = Number.isFinite(Number(value)) ? formatNumber(value) : "—";
            const artistName = dataset.artistNames?.[index];
            if (artistName) {
              const cell = document.createElement("td");
              cell.className = "number-cell";
              cell.dataset.label = dataset.label || "Serie";
              const artistLink = createEntityLink(
                "artist",
                { name: artistName },
                artistName,
                openEntityProfile,
                { inline: true }
              );
              if (artistLink) {
                cell.append(artistLink, document.createTextNode(` · ${formatted}`));
              } else {
                cell.textContent = formatted;
              }
              row.append(cell);
            } else {
              addCell(row, formatted, "number-cell", dataset.label || "Serie");
            }
          }
          body.append(row);
        });
        table.append(body);
        container.append(table);
      });
      canvas.parentElement.after(details);
    }

    function formatPeriodLabel(value, unit) {
      const raw = String(value || "");
      const parsed = new Date(`${raw.slice(0, 10)}T12:00:00`);
      if (Number.isNaN(parsed.getTime())) return raw;
      if (unit === "year") return String(parsed.getFullYear());
      if (unit === "month") {
        return new Intl.DateTimeFormat("es-ES", { month: "short", year: "numeric" }).format(parsed);
      }
      if (unit === "week" || (unit === "day" && window.innerWidth < 720)) {
        const shortDate = new Intl.DateTimeFormat("es-ES", {
          day: "2-digit",
          month: "short"
        }).format(parsed);
        return `${shortDate} ${String(parsed.getFullYear()).slice(-2)}`;
      }
      return formatDate(raw.slice(0, 10));
    }

    function renderTimeline(rows) {
      const colors = chartColors();
      const unit = document.getElementById("timeline-unit").value;
      const metric = document.getElementById("timeline-metric").value;
      const metricLabels = { plays: "Reproducciones", artists: "Artistas", tracks: "Canciones" };
      const labels = rows.map(row => formatPeriodLabel(row.period, unit));
      const values = rows.map(row => Number(row[metric]) || 0);
      const datasets = [{
        label: metricLabels[metric],
        data: values,
        borderColor: colors.emerald,
        backgroundColor: "rgb(23 178 106 / 12%)",
        fill: true,
        tension: .28,
        pointRadius: rows.length > 60 ? 0 : 3,
        pointHoverRadius: 4
      }];
      if (unit === "day" && metric === "plays" && rows.length > 180) {
        datasets.push({
          label: "Media móvil (7 días)",
          data: values.map((_, index) => {
            const window = values.slice(Math.max(0, index - 6), index + 1);
            return window.reduce((sum, value) => sum + value, 0) / window.length;
          }),
          borderColor: colors.gold,
          backgroundColor: "transparent",
          borderDash: [5, 4],
          tension: .3,
          pointRadius: 0,
          pointHoverRadius: 3
        });
      }
      const options = chartOptions();
      options.plugins.tooltip.callbacks = {
        title(items) {
          const row = rows[items[0]?.dataIndex];
          return row ? formatDate(row.period) : "";
        }
      };
      drawChart("timeline-chart", {
        type: "line",
        data: {
          labels,
          datasets
        },
        options
      });
    }

    function renderCalendar(rows) {
      const yearSelect = document.getElementById("calendar-year");
      const years = [...new Set(rows.map(row => String(row.period).slice(0, 4)))].sort().reverse();
      const currentSelection = yearSelect.value;
      yearSelect.replaceChildren();
      for (const year of years) {
        const option = document.createElement("option");
        option.value = year;
        option.textContent = year;
        yearSelect.append(option);
      }
      const selectedYear = years.includes(currentSelection)
        ? currentSelection
        : years.includes(String(new Date().getFullYear()))
          ? String(new Date().getFullYear())
          : years[0];
      yearSelect.value = selectedYear || "";
      const calendar = document.getElementById("activity-calendar-grid");
      calendar.replaceChildren();
      const monthLabels = document.getElementById("activity-calendar-months");
      monthLabels.replaceChildren();
      const selectedRows = rows.filter(row => String(row.period).startsWith(`${selectedYear}-`));
      const counts = new Map(selectedRows.map(row => [String(row.period).slice(0, 10), Number(row.plays)]));
      const dates = [...counts.keys()].sort();
      const calendarData = document.getElementById("activity-calendar-data");
      calendarData.replaceChildren();
      if (!selectedYear || !selectedRows.length) {
        calendar.innerHTML = '<div class="empty">Sin días con música en este año y periodo.</div>';
        calendar.setAttribute("aria-label", `Sin días activos en ${selectedYear || "el año seleccionado"}`);
        const emptyData = document.createElement("div");
        emptyData.className = "empty";
        emptyData.textContent = "No hay reproducciones diarias para mostrar.";
        calendarData.append(emptyData);
      } else {
        const coverageStart = dates[0];
        const coverageEnd = dates.at(-1);
        const year = Number(selectedYear);
        const firstDay = new Date(Date.UTC(year, 0, 1));
        const firstWeekday = (firstDay.getUTCDay() + 6) % 7;
        const daysInYear = (Date.UTC(year + 1, 0, 1) - Date.UTC(year, 0, 1)) / 86400000;
        const weeks = Math.ceil((firstWeekday + daysInYear) / 7);
        const monthFormat = new Intl.DateTimeFormat("es-ES", { month: "short", timeZone: "UTC" });
        for (let month = 0; month < 12; month++) {
          const monthDay = (Date.UTC(year, month, 1) - Date.UTC(year, 0, 1)) / 86400000;
          const nextMonthDay = month === 11
            ? daysInYear
            : (Date.UTC(year, month + 1, 1) - Date.UTC(year, 0, 1)) / 86400000;
          const firstWeek = Math.floor((firstWeekday + monthDay) / 7);
          const nextWeek = Math.min(weeks, Math.floor((firstWeekday + nextMonthDay) / 7));
          const label = document.createElement("span");
          label.textContent = monthFormat.format(new Date(Date.UTC(year, month, 1))).replace(".", "");
          label.title = new Intl.DateTimeFormat("es-ES", { month: "long", timeZone: "UTC" }).format(new Date(Date.UTC(year, month, 1)));
          label.style.gridColumn = `${firstWeek + 1} / ${Math.max(firstWeek + 2, nextWeek + 1)}`;
          monthLabels.append(label);
        }
        const maxPlays = Math.max(1, ...counts.values());
        for (let week = 0; week < weeks; week++) {
          for (let weekday = 0; weekday < 7; weekday++) {
            const dayIndex = week * 7 + weekday - firstWeekday;
            if (dayIndex < 0) {
              const placeholder = document.createElement("span");
              placeholder.className = "activity-day-placeholder";
              placeholder.setAttribute("aria-hidden", "true");
              calendar.append(placeholder);
              continue;
            }
            if (dayIndex >= daysInYear) continue;
            const date = new Date(Date.UTC(year, 0, dayIndex + 1)).toISOString().slice(0, 10);
            const plays = counts.get(date) || 0;
            const covered = date >= coverageStart && date <= coverageEnd;
            const cell = document.createElement("div");
            cell.className = "activity-day";
            cell.dataset.covered = String(covered);
            cell.dataset.level = plays
              ? String(Math.min(4, Math.ceil(plays / maxPlays * 4)))
              : "0";
            cell.title = covered ? `${date}: ${formatNumber(plays)} reproducciones` : `${date}: fuera del intervalo con datos`;
            cell.setAttribute("aria-hidden", "true");
            calendar.append(cell);
          }
        }
        renderCalendarData(calendarData, dates, counts);
      }
      let longestStreak = 0;
      let currentStreak = 0;
      let longestPause = 0;
      let previousDate = null;
      for (const date of dates) {
        const currentDate = Date.parse(`${date}T00:00:00Z`);
        const gapDays = previousDate === null
          ? 1
          : (currentDate - previousDate) / 86400000;
        currentStreak = gapDays === 1 ? currentStreak + 1 : 1;
        longestStreak = Math.max(longestStreak, currentStreak);
        longestPause = Math.max(longestPause, gapDays - 1);
        previousDate = currentDate;
      }
      const coveredDays = dates.length
        ? (Date.parse(`${dates.at(-1)}T00:00:00Z`) - Date.parse(`${dates[0]}T00:00:00Z`)) / 86400000 + 1
        : 0;
      if (selectedYear && selectedRows.length) {
        calendar.setAttribute(
          "aria-label",
          `Calendario de actividad de ${selectedYear}: ${formatNumber(dates.length)} días activos, ${formatNumber(Math.max(coveredDays - dates.length, 0))} días vacíos entre la primera y última escucha`
        );
      }
      renderStatCards("calendar-summary", [
        ["Días activos en el año", formatNumber(dates.length)],
        ["Días sin escuchas*", formatNumber(Math.max(coveredDays - dates.length, 0))],
        ["Racha máxima", formatDays(longestStreak)],
        ["Pausa máxima*", formatDays(longestPause)]
      ]);
    }

    function renderCalendarData(container, dates, counts) {
      const table = document.createElement("table");
      table.setAttribute("aria-label", "Reproducciones por día");
      const caption = document.createElement("caption");
      caption.className = "sr-only";
      caption.textContent = "Días con reproducciones y su cantidad";
      table.append(caption);
      const head = document.createElement("thead");
      const header = document.createElement("tr");
      for (const label of ["Fecha", "Reproducciones"]) {
        const cell = document.createElement("th");
        cell.scope = "col";
        cell.textContent = label;
        header.append(cell);
      }
      head.append(header);
      table.append(head);
      const body = document.createElement("tbody");
      for (const date of dates) {
        const row = document.createElement("tr");
        addCell(row, formatDate(date), "", "Fecha");
        addCell(row, formatNumber(counts.get(date)), "number-cell", "Reproducciones");
        body.append(row);
      }
      table.append(body);
      container.append(table);
    }

    function renderBarChart(id, labels, values, label, horizontal = false) {
      const colors = chartColors();
      const maxValue = Math.max(0, ...values.map(Number));
      const peakIndex = maxValue > 0 ? values.findIndex(value => Number(value) === maxValue) : -1;
      drawChart(id, {
        type: "bar",
        data: {
          labels,
          datasets: [{
            label,
            data: values,
            backgroundColor: values.map((_, index) => index === peakIndex ? colors.emerald : "rgb(125 141 132 / 45%)"),
            borderRadius: 8,
            maxBarThickness: 26
          }]
        },
        options: {
          ...chartOptions(),
          indexAxis: horizontal ? "y" : "x",
          plugins: { ...chartOptions().plugins, legend: { display: false } }
        }
      });
    }

    function renderActivity(data) {
      const hourCounts = new Map(data.by_hour.map(item => [Number(item.hour), Number(item.plays)]));
      const hourLabels = Array.from({ length: 24 }, (_, hour) => `${String(hour).padStart(2, "0")}:00`);
      const hourlyValues = hourLabels.map((_, hour) => hourCounts.get(hour) || 0);
      renderBarChart("hour-chart", hourLabels, hourlyValues, "Reproducciones");
      const busiestHour = hourlyValues.indexOf(Math.max(0, ...hourlyValues));
      document.getElementById("hour-chart-title").textContent =
        hourlyValues.some(Boolean) ? `Escuchas más a las ${String(busiestHour).padStart(2, "0")}:00` : "Tu hora favorita";
      const weekdayCounts = new Map(data.by_weekday.map(item => [Number(item.weekday), Number(item.plays)]));
      const weekdayLabels = weekDayOrder.map(weekday => shortWeekdays[weekday - 1]);
      const weekdayValues = weekDayOrder.map(weekday => weekdayCounts.get(weekday) || 0);
      renderBarChart("weekday-chart", weekdayLabels, weekdayValues, "Reproducciones", true);
      const busiestWeekday = weekdayValues.indexOf(Math.max(0, ...weekdayValues));
      document.getElementById("weekday-chart-title").textContent =
        weekdayValues.some(Boolean)
          ? `Tu día más activo: ${weekdays[weekDayOrder[busiestWeekday] - 1]}`
          : "Tu semana musical";
      renderHeatmap(data.heatmap);
      renderWeekdayComparison(data.weekday_comparison);
    }

    function renderHeatmap(rows) {
      const container = document.getElementById("listening-heatmap");
      container.replaceChildren();
      const dataContainer = document.getElementById("listening-heatmap-data");
      dataContainer.replaceChildren();
      const counts = new Map(rows.map(row => [`${row.weekday}-${row.hour}`, Number(row.plays)]));
      const max = Math.max(0, ...counts.values());
      const peak = rows.reduce((highest, row) => Number(row.plays) > Number(highest?.plays || 0) ? row : highest, null);
      container.setAttribute(
        "aria-label",
        peak
          ? `Mapa de actividad: mayor concentración ${weekdays[Number(peak.weekday) - 1]} a las ${String(peak.hour).padStart(2, "0")}:00, ${formatNumber(peak.plays)} reproducciones`
          : "Mapa de actividad por día y hora, sin reproducciones en el periodo"
      );
      const corner = document.createElement("span");
      corner.className = "heat-hour";
      corner.textContent = "Día";
      container.append(corner);
      for (let hour = 0; hour < 24; hour++) {
        const label = document.createElement("span");
        label.className = "heat-hour";
        label.textContent = hour % 3 === 0 ? String(hour).padStart(2, "0") : "";
        container.append(label);
      }
      for (const weekday of weekDayOrder) {
        const label = document.createElement("span");
        label.className = "heat-label";
        label.textContent = shortWeekdays[weekday - 1];
        container.append(label);
        for (let hour = 0; hour < 24; hour++) {
          const plays = counts.get(`${weekday}-${hour}`) || 0;
          const cell = document.createElement("span");
          const level = max === 0 || plays === 0 ? 0 : Math.min(4, Math.ceil(plays / max * 4));
          cell.className = "heat-cell";
          cell.dataset.level = String(level);
          cell.dataset.weekday = String(weekday);
          cell.dataset.hour = String(hour);
          cell.title = `${weekdays[weekday - 1]}, ${String(hour).padStart(2, "0")}:00 · ${formatNumber(plays)} reproducciones`;
          cell.setAttribute("aria-hidden", "true");
          cell.addEventListener("mouseenter", () => highlightHeatmapCell(container, cell));
          cell.addEventListener("mouseleave", () => clearHeatmapHighlight(container));
          cell.addEventListener("focus", () => highlightHeatmapCell(container, cell));
          cell.addEventListener("blur", () => clearHeatmapHighlight(container));
          container.append(cell);
        }
      }
      if (rows.length) {
        const table = document.createElement("table");
        table.setAttribute("aria-label", "Reproducciones por día y hora");
        const caption = document.createElement("caption");
        caption.className = "sr-only";
        caption.textContent = "Intervalos horarios con reproducciones";
        table.append(caption);
        const head = document.createElement("thead");
        const header = document.createElement("tr");
        for (const label of ["Día", "Hora", "Reproducciones"]) {
          const cell = document.createElement("th");
          cell.scope = "col";
          cell.textContent = label;
          header.append(cell);
        }
        head.append(header);
        table.append(head);
        const body = document.createElement("tbody");
        [...rows]
          .sort((left, right) => Number(left.weekday) - Number(right.weekday) || Number(left.hour) - Number(right.hour))
          .forEach(rowData => {
            const row = document.createElement("tr");
            addCell(row, weekdays[Number(rowData.weekday) - 1], "", "Día");
            addCell(row, `${String(rowData.hour).padStart(2, "0")}:00`, "", "Hora");
            addCell(row, formatNumber(rowData.plays), "number-cell", "Reproducciones");
            body.append(row);
          });
        table.append(body);
        dataContainer.append(table);
      } else {
        const empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = "No hay datos horarios en este periodo.";
        dataContainer.append(empty);
      }
    }

    function highlightHeatmapCell(container, target) {
      for (const cell of container.querySelectorAll(".heat-cell")) {
        cell.classList.toggle(
          "is-highlighted",
          cell.dataset.weekday === target.dataset.weekday || cell.dataset.hour === target.dataset.hour
        );
      }
    }

    function clearHeatmapHighlight(container) {
      container.querySelectorAll(".heat-cell.is-highlighted").forEach(cell => {
        cell.classList.remove("is-highlighted");
      });
    }

    function renderWeekdayComparison(rows) {
      const container = document.getElementById("weekday-comparison");
      container.replaceChildren();
      const title = container.closest(".panel")?.querySelector("h3");
      if (title) title.textContent = "Entre semana o finde";
      if (!rows.length) {
        container.innerHTML = '<div class="empty">Sin datos en este periodo.</div>';
        return;
      }
      const max = Math.max(...rows.map(item => Number(item.average_plays_per_active_day)));
      for (const item of rows) {
        const row = document.createElement("div");
        row.className = "compare-row";
        const label = document.createElement("span");
        label.textContent = item.day_type === "fin_de_semana" ? "Fin de semana" : "Entre semana";
        const track = document.createElement("span");
        track.className = "compare-track";
        const fill = document.createElement("span");
        fill.className = "compare-fill";
        fill.style.display = "block";
        fill.style.width = `${max ? Number(item.average_plays_per_active_day) / max * 100 : 0}%`;
        track.append(fill);
        const value = document.createElement("span");
        value.className = "compare-value";
        value.textContent = `${formatDecimal(item.average_plays_per_active_day)} / día`;
        row.append(label, track, value);
        container.append(row);
      }
      const weekdaysAverage = Number(rows.find(item => item.day_type !== "fin_de_semana")?.average_plays_per_active_day || 0);
      const weekendAverage = Number(rows.find(item => item.day_type === "fin_de_semana")?.average_plays_per_active_day || 0);
      if (title && weekdaysAverage > 0) {
        const change = (weekendAverage - weekdaysAverage) * 100 / weekdaysAverage;
        title.textContent = `${change >= 0 ? "+" : ""}${formatDecimal(change)}% en fin de semana`;
      }
    }

    function renderRecords(records) {
      const definitions = [
        ["Día más activo", records.day, record => `${formatDate(record.period)} · ${formatNumber(record.plays)} reproducciones`],
        ["Mes más activo", records.month, record => `${formatDate(record.period)} · ${formatNumber(record.plays)} reproducciones`],
        ["Año más activo", records.year, record => `${record.period.slice(0, 4)} · ${formatNumber(record.plays)} reproducciones`],
        ["Día más diverso", records.most_artists_day, record => `${formatDate(record.period)} · ${formatNumber(record.artists)} artistas`]
      ];
      const container = document.getElementById("records-grid");
      container.replaceChildren();
      for (const [label, record, detail] of definitions) {
        const card = document.createElement("article");
        card.className = "record-card";
        const heading = document.createElement("div");
        heading.className = "record-label";
        heading.textContent = label;
        const value = document.createElement("div");
        value.className = "record-value";
        value.textContent = record ? detail(record).split(" · ")[0] : "—";
        const note = document.createElement("div");
        note.className = "record-detail";
        note.textContent = record ? detail(record).split(" · ").slice(1).join(" · ") : "Sin datos en este periodo";
        card.append(heading, value, note);
        container.append(card);
      }
    }

    function renderYearRecap(rows) {
      const container = document.getElementById("year-recap-grid");
      container.replaceChildren();
      const years = [...new Set(rows.map(item => String(item.year)))].sort((a, b) => Number(b) - Number(a));
      updateYearSelect("recap-year", years, { preferCurrent: true });
      renderYearShortcuts(years);
      if (!rows.length) {
        container.innerHTML = '<div class="empty">Sin años en este periodo.</div>';
        return;
      }
      for (const item of rows) {
        const card = document.createElement("article");
        card.className = "year-card";
        const heading = document.createElement("div");
        heading.className = "year-heading";
        const year = document.createElement("div");
        year.className = "year-number";
        year.textContent = String(item.year);
        const total = document.createElement("div");
        total.className = "year-total";
        total.innerHTML = `<strong>${formatNumber(item.plays)}</strong> reproducciones`;
        heading.append(year, total);
        const favorites = document.createElement("div");
        favorites.className = "year-favorites";
        const values = [
          ["Artista #1", item.top_artist, "artist", { name: item.top_artist }],
          ["Canción #1", item.top_track, "track", {
            title: item.top_track,
            artists: item.top_track_artists
          }],
          ["Artistas", item.top_track_artists, "artist-list"],
          ["Álbum #1", item.top_album, "album", { album: item.top_album }]
        ];
        for (const [label, value, profile, context] of values) {
          const line = document.createElement("div");
          line.className = "year-favorite";
          const term = document.createElement("span");
          term.textContent = label;
          const detail = document.createElement("strong");
          if (profile === "artist-list") {
            appendEntityLinks(
              detail,
              "artist",
              value,
              { artists: value },
              openEntityProfile
            );
          } else {
            const link = createEntityLink(
              profile,
              context,
              value,
              openEntityProfile,
              { inline: true }
            );
            if (link) detail.append(link);
            else detail.textContent = "—";
          }
          line.append(term, detail);
          favorites.append(line);
        }
        const foot = document.createElement("div");
        foot.className = "year-foot";
        foot.textContent = `${formatNumber(item.active_days)} días activos · ${formatNumber(item.artists)} artistas · ${formatNumber(item.tracks)} canciones · ${formatNumber(item.albums)} álbumes`;
        card.append(heading, favorites, foot);
        container.append(card);
      }
    }

    function updateYearSelect(id, years, { includeCurrentScope = false, preferCurrent = false } = {}) {
      const select = document.getElementById(id);
      const currentValue = select.value;
      const availableYears = [...new Set(years.map(String))].sort((a, b) => Number(b) - Number(a));
      select.replaceChildren();
      if (includeCurrentScope) {
        const option = document.createElement("option");
        option.value = "";
        option.textContent = "Periodo seleccionado";
        select.append(option);
      }
      for (const year of availableYears) {
        const option = document.createElement("option");
        option.value = year;
        option.textContent = year;
        select.append(option);
      }
      if (!availableYears.length && !includeCurrentScope) {
        const option = document.createElement("option");
        option.value = String(new Date().getFullYear());
        option.textContent = option.value;
        select.append(option);
        availableYears.push(option.value);
      }
      const currentYear = String(new Date().getFullYear());
      const selectedYear = currentValue === "" && includeCurrentScope
        ? ""
        : availableYears.includes(currentValue)
          ? currentValue
          : preferCurrent && availableYears.includes(currentYear)
            ? currentYear
            : availableYears[0] || "";
      select.value = selectedYear;
      return selectedYear;
    }

    function yearRangeParams(year) {
      return new URLSearchParams({ from: `${year}-01-01`, to: `${year}-12-31` });
    }

    const annualRankingPageSize = 10;
    const annualRankingMaxOffset = 1_000_000;
    let annualRankingEntity = "artist";
    let annualRankingOffset = 0;
    let annualRankingRevision = 0;

    async function loadAnnualRankingPage(year, offset = 0) {
      const revision = ++annualRankingRevision;
      annualRankingOffset = offset;
      const table = document.getElementById("annual-ranking-table");
      const status = document.getElementById("annual-ranking-status");
      const previousButton = document.getElementById("annual-ranking-previous");
      const nextButton = document.getElementById("annual-ranking-next");
      const retryButton = document.getElementById("annual-ranking-retry");
      const tablePanel = document.getElementById("annual-ranking-table-panel");
      const tab = document.querySelector(
        `[data-annual-ranking="${annualRankingEntity}"]`,
      );

      if (!year) {
        table.replaceChildren();
        status.textContent = "No hay años disponibles para consultar.";
        previousButton.disabled = true;
        nextButton.hidden = true;
        retryButton.hidden = true;
        return;
      }

      status.textContent = `Cargando ranking de ${year}…`;
      previousButton.disabled = true;
      nextButton.hidden = true;
      retryButton.hidden = true;
      const params = yearRangeParams(year);
      params.set("entity", annualRankingEntity);
      params.set("limit", String(annualRankingPageSize + 1));
      params.set("offset", String(offset));

      try {
        const rows = await request("top", params);
        if (revision !== annualRankingRevision) return;
        const pageRows = rows.slice(0, annualRankingPageSize);
        const columns = [
          { label: "#", rank: true },
          ...(annualRankingEntity === "artist"
            ? [{ label: "Artista", key: "name", profile: "artist" }]
            : annualRankingEntity === "track"
              ? [
                  { label: "Canción", key: "title", profile: "track" },
                  { label: "Artistas", key: "artists", profileList: "artist" }
                ]
              : [
                  { label: "Álbum", key: "album", profile: "album" },
                  { label: "Artistas", key: "artists", profileList: "artist" }
                ]),
          { label: "Reproducciones", key: "plays", numeric: true, format: formatNumber }
        ];
        if (pageRows.length) {
          renderTable("annual-ranking-table", pageRows, columns, offset);
        } else {
          table.replaceChildren();
        }
        const firstPosition = offset + 1;
        const lastPosition = offset + pageRows.length;
        status.textContent = pageRows.length
          ? `Puestos ${formatNumber(firstPosition)}–${formatNumber(lastPosition)} · ${year}`
          : `No hay reproducciones en el ranking de ${year}.`;
        if (rows.length > annualRankingPageSize && offset >= annualRankingMaxOffset) {
          status.textContent += " · Se alcanzó el límite de paginación.";
        }
        previousButton.disabled = offset === 0;
        nextButton.hidden = rows.length <= annualRankingPageSize
          || offset >= annualRankingMaxOffset;
        retryButton.hidden = true;
        if (tab) tablePanel.setAttribute("aria-labelledby", tab.id);
      } catch (error) {
        if (revision !== annualRankingRevision) return;
        table.replaceChildren();
        status.textContent = error instanceof Error
          ? `No se pudo cargar el ranking: ${error.message}`
          : "No se pudo cargar el ranking anual.";
        previousButton.disabled = offset === 0;
        nextButton.hidden = true;
        retryButton.hidden = false;
      }
    }

    function activateAnnualRankingTab(button, { focus = false } = {}) {
      for (const item of document.querySelectorAll("#annual-ranking-tabs [role='tab']")) {
        const selected = item === button;
        item.setAttribute("aria-selected", String(selected));
        item.tabIndex = selected ? 0 : -1;
      }
      annualRankingEntity = button.dataset.annualRanking;
      annualRankingOffset = 0;
      document.getElementById("annual-ranking-table-panel")
        .setAttribute("aria-labelledby", button.id);
      if (focus) button.focus({ preventScroll: true });
      void loadAnnualRankingPage(document.getElementById("recap-year").value);
    }

    function renderStatCards(containerId, entries) {
      renderStatCardsUi(containerId, entries, openEntityProfile);
    }

    function renderCurrentYearRecap(summary, year, highlights) {
      document.getElementById("current-year-title").textContent = `Recap ${year}`;
      const entries = [
        ["Reproducciones", formatNumber(summary.total_plays)],
        ["Días activos", formatNumber(summary.active_days)],
        ["Artistas únicos", formatNumber(summary.unique_artists)],
        ["Canciones únicas", formatNumber(summary.unique_tracks)],
        ["Álbumes", formatNumber(summary.unique_albums)],
        ["Media por día activo", `${formatDecimal(summary.average_plays_per_active_day)} reproducciones`],
        ["Artista más escuchado", summary.top_artist?.name, {
          profile: "artist",
          item: summary.top_artist
        }],
        ["Canción más escuchada", summary.top_track?.title, {
          profile: "track",
          item: summary.top_track
        }],
        ["Álbum más escuchado", summary.top_album?.album, {
          profile: "album",
          item: summary.top_album
        }],
        ["Primera reproducción", formatDateTime(summary.first_play)],
        ["Última reproducción", formatDateTime(summary.last_play)],
        ["Artista nuevo más escuchado", highlights?.new_artists?.[0]?.name, {
          profile: "artist",
          item: { name: highlights?.new_artists?.[0]?.name }
        }],
        ["Canción nueva más escuchada", highlights?.new_tracks?.[0]?.title, {
          profile: "track",
          item: highlights?.new_tracks?.[0]
        }]
      ];
      if (!Number(summary.total_plays)) {
        entries.unshift(["Estado del año", "Aún no hay reproducciones"]);
      }
      renderStatCards("current-year-summary", entries);
    }

    function renderAnnualRecapHighlights(highlights, year) {
      const container = document.getElementById("annual-recap-highlights");
      container.replaceChildren();

      function createPanel(title, caption, rows, renderRow, emptyMessage) {
        const panel = document.createElement("article");
        panel.className = "panel annual-recap-panel";
        const header = document.createElement("div");
        header.className = "panel-header";
        const heading = document.createElement("div");
        const titleElement = document.createElement("h3");
        titleElement.textContent = title;
        const captionElement = document.createElement("p");
        captionElement.textContent = caption;
        heading.append(titleElement, captionElement);
        header.append(heading);
        panel.append(header);

        if (!rows.length) {
          const empty = document.createElement("p");
          empty.className = "annual-recap-empty";
          empty.textContent = emptyMessage;
          panel.append(empty);
        } else {
          const list = document.createElement("ol");
          list.className = "annual-recap-list";
          rows.forEach((row, index) => {
            list.append(renderRow(row, index));
          });
          panel.append(list);
        }
        return panel;
      }

      function createRow(label, detail) {
        const row = document.createElement("li");
        row.className = "annual-recap-row";
        const name = document.createElement("span");
        name.className = "annual-recap-name";
        name.textContent = label;
        const value = document.createElement("span");
        value.className = "annual-recap-detail";
        value.textContent = detail;
        row.append(name, value);
        return row;
      }

      const newArtists = highlights?.new_artists || [];
      container.append(createPanel(
        "Artistas nuevos que más escuchaste",
        `Artistas cuya primera reproducción registrada fue en ${year}.`,
        newArtists,
        item => {
          const row = document.createElement("li");
          row.className = "annual-recap-row";
          const name = document.createElement("span");
          name.className = "annual-recap-name";
          const link = createEntityLink(
            "artist",
            { name: item.name },
            item.name,
            openEntityProfile,
            { inline: true },
          );
          if (link) name.append(link);
          else name.textContent = item.name;
          const detail = document.createElement("span");
          detail.className = "annual-recap-detail";
          detail.textContent = `${formatNumber(item.plays)} reproducciones · ${formatDate(item.first_day)}`;
          row.append(name, detail);
          return row;
        },
        "No aparecen artistas nuevos este año.",
      ));

      const growingArtists = highlights?.growing_artists || [];
      container.append(createPanel(
        "Artistas con mayor crecimiento",
        "Más reproducciones que el año anterior; ordenados por aumento absoluto.",
        growingArtists,
        item => {
          const row = document.createElement("li");
          row.className = "annual-recap-row";
          const name = document.createElement("span");
          name.className = "annual-recap-name";
          const link = createEntityLink(
            "artist",
            { name: item.name },
            item.name,
            openEntityProfile,
            { inline: true },
          );
          if (link) name.append(link);
          else name.textContent = item.name;
          const detail = document.createElement("span");
          detail.className = "annual-recap-detail";
          detail.textContent = `+${formatNumber(item.increase)} · ${formatDecimal(item.growth_percent)}% (${formatNumber(item.previous_plays)} → ${formatNumber(item.plays)})`;
          row.append(name, detail);
          return row;
        },
        "No hubo artistas con más reproducciones que el año anterior.",
      ));

      const topGrowthPercent = highlights?.top_growth_percent || [];
      container.append(createPanel(
        "Artistas con mayor crecimiento porcentual",
        "Top 5 entre artistas con reproducciones el año anterior; los artistas nuevos se muestran aparte.",
        topGrowthPercent,
        item => {
          const row = document.createElement("li");
          row.className = "annual-recap-row";
          const name = document.createElement("span");
          name.className = "annual-recap-name";
          const link = createEntityLink(
            "artist",
            { name: item.name },
            item.name,
            openEntityProfile,
            { inline: true },
          );
          if (link) name.append(link);
          else name.textContent = item.name;
          const detail = document.createElement("span");
          detail.className = "annual-recap-detail";
          detail.textContent = `${formatDecimal(item.growth_percent)}% · +${formatNumber(item.increase)} (${formatNumber(item.previous_plays)} → ${formatNumber(item.plays)})`;
          row.append(name, detail);
          return row;
        },
        "No hubo artistas con reproducciones en aumento frente al año anterior.",
      ));

      const newTracks = highlights?.new_tracks || [];
      container.append(createPanel(
        "Canciones nuevas más escuchadas",
        `Canciones que aparecieron por primera vez en tu historial durante ${year}.`,
        newTracks,
        item => {
          const row = document.createElement("li");
          row.className = "annual-recap-row";
          const name = document.createElement("span");
          name.className = "annual-recap-name";
          const link = createEntityLink(
            "track",
            { title: item.title, artists: item.artists },
            item.title,
            openEntityProfile,
            { inline: true },
          );
          if (link) name.append(link);
          else name.textContent = item.title;
          const detail = document.createElement("span");
          detail.className = "annual-recap-detail";
          detail.textContent = `${formatNumber(item.plays)} reproducciones · ${formatArtists(item.artists)}`;
          row.append(name, detail);
          return row;
        },
        "No aparecen canciones nuevas este año.",
      ));

      const titleWords = highlights?.title_words || [];
      container.append(createPanel(
        "Palabras que más se repiten en tus canciones",
        "Palabras en los títulos; se excluyen artículos comunes y etiquetas como “remix”.",
        titleWords,
        item => createRow(
          item.word,
          `${formatNumber(item.tracks)} canciones · ${formatNumber(item.plays)} reproducciones`,
        ),
        "No hay suficientes títulos para encontrar palabras destacadas.",
      ));

      const moments = highlights?.moments || {};
      const weekdayNames = [
        "lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"
      ];
      const peakMonth = moments.peak_month
        ? new Date(`${moments.peak_month}T12:00:00`).toLocaleDateString(
          "es-ES",
          { month: "long", year: "numeric" },
        )
        : "—";
      const momentRows = [
        {
          label: "Primera reproducción",
          value: formatDateTime(moments.first_play),
          track: moments.first_track,
          artists: moments.first_artists
        },
        {
          label: "Última reproducción",
          value: formatDateTime(moments.last_play),
          track: moments.last_track,
          artists: moments.last_artists
        },
        {
          label: "Día más activo",
          value: moments.peak_day
            ? `${formatDate(moments.peak_day)} · ${formatNumber(moments.peak_day_plays)} reproducciones`
            : "—"
        },
        {
          label: "Mes más activo",
          value: moments.peak_month
            ? `${peakMonth} · ${formatNumber(moments.peak_month_plays)} reproducciones`
            : "—"
        },
        {
          label: "Hora más escuchada",
          value: moments.peak_hour == null
            ? "—"
            : `${String(moments.peak_hour).padStart(2, "0")}:00 · ${formatNumber(moments.peak_hour_plays)} reproducciones`
        },
        {
          label: "Día de la semana favorito",
          value: moments.peak_weekday == null
            ? "—"
            : `${weekdayNames[moments.peak_weekday - 1]} · ${formatNumber(moments.peak_weekday_plays)} reproducciones`
        },
        {
          label: "Racha más larga",
          value: `${formatNumber(moments.longest_streak)} días seguidos`
        }
      ];
      const momentsPanel = createPanel(
        "Momentos del año",
        "Fechas, canciones y hábitos que marcaron tu año.",
        momentRows,
        item => {
          const row = document.createElement("li");
          row.className = "annual-recap-row annual-recap-moment";
          const label = document.createElement("span");
          label.className = "annual-recap-name";
          label.textContent = item.label;
          const detail = document.createElement("span");
          detail.className = "annual-recap-detail";
          detail.textContent = item.value;
          row.append(label, detail);
          if (item.track) {
            const track = document.createElement("span");
            track.className = "annual-recap-track";
            const link = createEntityLink(
              "track",
              { title: item.track, artists: item.artists },
              item.track,
              openEntityProfile,
              { inline: true },
            );
            if (link) track.append(link);
            row.append(track);
          }
          return row;
        },
        "No hay reproducciones registradas este año.",
      );
      container.append(momentsPanel);
    }

    function renderOverallSummary(summary) {
      renderStatCards("overall-summary", [
        ["Reproducciones totales", formatNumber(summary.total_plays)],
        ["Artistas únicos", formatNumber(summary.unique_artists)],
        ["Canciones únicas", formatNumber(summary.unique_tracks)],
        ["Álbumes", formatNumber(summary.unique_albums)],
        ["Primera escucha", formatDateTime(summary.first_play)],
        ["Última escucha", formatDateTime(summary.last_play)],
        [
          "Artista más escuchado",
          summary.top_artist?.name,
          { profile: "artist", item: summary.top_artist }
        ],
        [
          "Canción más escuchada",
          summary.top_track?.title,
          { profile: "track", item: summary.top_track }
        ],
        [
          "Álbum más escuchado",
          summary.top_album?.album,
          { profile: "album", item: { album: summary.top_album?.album } }
        ]
      ]);
    }

    function formatReportPeriod(value, period, seasonLabel = null) {
      if (period === "season") return seasonLabel || "Estación";
      if (period === "quarter" && seasonLabel) return seasonLabel;
      if (!value) return "—";
      const parsed = new Date(`${String(value).slice(0, 10)}T12:00:00`);
      if (Number.isNaN(parsed.getTime())) return String(value);
      if (period === "year") return String(value).slice(0, 4);
      if (period === "month") {
        return new Intl.DateTimeFormat("es-ES", { month: "long", year: "numeric" }).format(parsed);
      }
      if (period === "quarter") return `T${Math.floor(parsed.getMonth() / 3) + 1} ${parsed.getFullYear()}`;
      return `Semana del ${formatDate(String(value).slice(0, 10))}`;
    }

    function renderReportHistory(rows, period, hasMore = false) {
      const container = document.getElementById("report-history-table");
      const safeRows = Array.isArray(rows) ? rows : [];
      const pageCount = Math.ceil(safeRows.length / detailPageSize);
      const maxOffset = Math.max(0, (pageCount - 1) * detailPageSize);
      const offset = Math.min(tablePageOffsets.get("report-history-table") || 0, maxOffset);
      tablePageOffsets.set("report-history-table", offset);
      const pageRows = safeRows.slice(offset, offset + detailPageSize);
      document.getElementById("report-history-count").textContent =
        `${formatNumber(safeRows.length)} periodos cargados`;
      container.replaceChildren();
      if (!pageRows.length) {
        const empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = "Aún no hay informes de este tipo.";
        container.append(empty);
      } else {
        const table = document.createElement("table");
        table.className = "report-history-table";
        table.setAttribute("aria-label", "Historial de informes");
        const head = document.createElement("thead");
        const header = document.createElement("tr");
        for (const label of [
          "Periodo / detalles",
          "Reproducciones",
          "Días activos",
          "Artista #1"
        ]) {
          const cell = document.createElement("th");
          cell.scope = "col";
          cell.textContent = label;
          header.append(cell);
        }
        head.append(header);
        table.append(head);
        const body = document.createElement("tbody");
        pageRows.forEach(rowData => {
          const row = document.createElement("tr");
          const periodCell = document.createElement("td");
          const toggle = document.createElement("button");
          toggle.type = "button";
          toggle.className = "entity-link";
          toggle.textContent = formatReportPeriod(
            rowData.period_start,
            period,
            rowData.period_label,
          );
          toggle.setAttribute("aria-expanded", "false");
          periodCell.dataset.label = "Periodo";
          periodCell.append(toggle);
          row.append(periodCell);
          addCell(row, formatNumber(rowData.plays), "number-cell", "Reproducciones");
          addCell(row, formatNumber(rowData.active_days), "number-cell", "Días activos");
          const topArtistCell = document.createElement("td");
          topArtistCell.dataset.label = "Artista #1";
          const topArtistLink = createEntityLink(
            "artist",
            { name: rowData.top_artist },
            rowData.top_artist,
            openEntityProfile,
            { inline: true }
          );
          if (topArtistLink) {
            topArtistCell.append(
              topArtistLink,
              document.createTextNode(` · ${formatNumber(rowData.top_artist_plays)}`)
            );
          } else {
            topArtistCell.textContent = "—";
          }
          row.append(topArtistCell);
          toggle.addEventListener("click", () => {
            const existing = row.nextElementSibling;
            if (existing?.classList.contains("history-details-row")) {
              existing.remove();
              toggle.setAttribute("aria-expanded", "false");
              return;
            }
            const detailRow = document.createElement("tr");
            detailRow.className = "history-details-row";
            const detailCell = document.createElement("td");
            detailCell.colSpan = 4;
            const detailGrid = document.createElement("div");
            detailGrid.className = "history-details history-details-grid";
            const details = [
              {
                label: "Canción #1",
                profile: "track",
                value: rowData.top_track,
                item: {
                  title: rowData.top_track,
                  artists: rowData.top_track_artists
                },
                artists: rowData.top_track_artists,
                plays: rowData.top_track_plays
              },
              {
                label: "Álbum #1",
                profile: "album",
                value: rowData.top_album,
                item: { album: rowData.top_album },
                plays: rowData.top_album_plays
              },
              {
                label: "Artistas",
                value: formatNumber(rowData.artists)
              },
              {
                label: "Canciones",
                value: formatNumber(rowData.tracks)
              },
              {
                label: "Álbumes",
                value: formatNumber(rowData.albums)
              }
            ];
            for (const detail of details) {
              const item = document.createElement("div");
              const caption = document.createElement("span");
              caption.textContent = detail.label;
              const content = document.createElement("strong");
              const link = detail.profile
                ? createEntityLink(
                  detail.profile,
                  detail.item,
                  detail.value,
                  openEntityProfile,
                  { inline: true }
                )
                : null;
              if (link) {
                content.append(link);
                if (detail.artists?.length) {
                  content.append(document.createTextNode(" — "));
                  appendEntityLinks(
                    content,
                    "artist",
                    detail.artists,
                    detail.item,
                    openEntityProfile
                  );
                }
                if (detail.plays != null) {
                  content.append(
                    document.createTextNode(` · ${formatNumber(detail.plays)}`)
                  );
                }
              } else {
                content.textContent = detail.value == null
                  ? "—"
                  : String(detail.value);
              }
              item.append(caption, content);
              detailGrid.append(item);
            }
            detailCell.append(detailGrid);
            detailRow.append(detailCell);
            row.after(detailRow);
            toggle.setAttribute("aria-expanded", "true");
          });
          body.append(row);
        });
        table.append(body);
        container.append(table);
      }
      const pagerId = "report-history-table-pager";
      let pager = document.getElementById(pagerId);
      if (!pager) {
        pager = document.createElement("div");
        pager.id = pagerId;
        pager.className = "table-pager";
        container.after(pager);
      }
      pager.replaceChildren();
      pager.hidden = pageCount <= 1;
      if (!pager.hidden) {
        const label = document.createElement("span");
        label.textContent = `Mostrando ${formatNumber(offset + 1)}–${formatNumber(Math.min(offset + detailPageSize, safeRows.length))} de ${formatNumber(safeRows.length)}`;
        const controls = document.createElement("div");
        controls.className = "pager-actions";
        for (const [text, nextOffset, disabled] of [
          ["Anterior", Math.max(0, offset - detailPageSize), offset === 0],
          ["Siguiente", offset + detailPageSize, offset + detailPageSize >= safeRows.length]
        ]) {
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = text;
          button.disabled = disabled;
          button.addEventListener("click", () => {
            tablePageOffsets.set("report-history-table", nextOffset);
            renderReportHistory(safeRows, period, reportHistoryHasMore);
          });
          controls.append(button);
        }
        pager.append(label, controls);
      }
      let loadMore = document.getElementById("load-more-reports");
      if (!loadMore) {
        loadMore = document.createElement("button");
        loadMore.id = "load-more-reports";
        loadMore.type = "button";
        loadMore.className = "secondary-button report-load-more";
        loadMore.textContent = "Cargar más periodos";
        loadMore.addEventListener("click", () => loadMoreReportHistory(loadMore));
        pager.after(loadMore);
      }
      loadMore.hidden = !hasMore;
      loadMore.disabled = false;
      loadMore.textContent = "Cargar más periodos";
      renderPeriodLeadersChart(rows, period);
    }

    async function loadMoreReportHistory(button) {
      if (button.disabled) return;
      const revision = reportRevision;
      const period = reportHistoryPeriod;
      const offset = reportHistoryRows.length;
      button.disabled = true;
      button.textContent = "Cargando…";
      showError("");
      try {
        const pageParams = new URLSearchParams({
          period,
          limit: String(reportHistoryPageSize),
          offset: String(offset)
        });
        const page = await request("report-history", pageParams);
        if (revision !== reportRevision) return;
        if (!Array.isArray(page)) {
          throw new Error("La respuesta del historial no tiene un formato válido.");
        }
        reportHistoryRows = reportHistoryRows.concat(page);
        reportHistoryHasMore = page.length === reportHistoryPageSize;
        renderReportHistory(reportHistoryRows, period, reportHistoryHasMore);
      } catch (error) {
        if (revision !== reportRevision) return;
        button.disabled = false;
        button.textContent = "Reintentar carga";
        const message = error instanceof Error ? error.message : "No se pudieron cargar más informes.";
        showPanelError("panel-reports", message, () => loadReportTab({ refresh: true }));
      }
    }

    function renderPeriodLeadersChart(rows, period) {
      const chronological = [...rows.slice(0, 52)].reverse();
      const latestLeader = rows[0]?.top_artist;
      const title = document.getElementById("period-leaders-chart-title");
      title.replaceChildren();
      if (latestLeader) {
        title.append(
          createEntityLink(
            "artist",
            { name: latestLeader },
            latestLeader,
            openEntityProfile,
            { inline: true }
          ),
          document.createTextNode(" lideró el periodo más reciente")
        );
      } else {
        title.textContent = "Sin reproducciones en los periodos recientes";
      }
      document.getElementById("period-leaders-chart-caption").textContent = latestLeader
        ? `Evolución de reproducciones del artista líder; se muestran los 52 periodos más recientes.`
        : "No hay datos de liderazgo para mostrar en este periodo.";
      const colors = chartColors();
      drawChart("period-leaders-chart", {
        type: "line",
        data: {
          labels: chronological.map(row =>
            formatReportPeriod(row.period_start, period, row.period_label),
          ),
          datasets: [{
            label: "Reproducciones del artista líder",
            data: chronological.map(row => row.top_artist_plays),
            artistNames: chronological.map(row => row.top_artist || "Sin artista"),
            borderColor: colors.emerald,
            backgroundColor: "rgb(23 178 106 / 12%)",
            fill: true,
            tension: .24,
            pointRadius: 2
          }]
        },
        options: {
          ...chartOptions(),
          onClick: (_event, elements) => {
            const selected = elements[0];
            const artist = selected && chronological[selected.index]?.top_artist;
            if (artist) {
              void openEntityProfile("artist", { name: artist }, artist);
            }
          },
          plugins: {
            ...chartOptions().plugins,
            tooltip: {
              ...chartOptions().plugins.tooltip,
              callbacks: {
                label: context => `${context.dataset.artistNames[context.dataIndex]}: ${formatNumber(context.raw)} reproducciones`
              }
            }
          }
        }
      });
    }

    function renderPeriodLeaders(containerId, rows, period) {
      const unit = period === "week" ? "semanas" : "meses";
      renderPaginatedTable(containerId, rows, [
        { label: "#", rank: true },
        { label: "Artista", key: "name", profile: "artist" },
        { label: `${unit} en el #1`, key: "periods_as_top_artist", numeric: true, format: formatNumber },
        { label: "% de periodos", key: "periods_as_top_artist", numeric: true, format: (value, row) => `${formatDecimal(Number(value) * 100 / Number(row.periods_with_plays || 1))}%` }
      ]);
    }

    function renderTopTables(data) {
      const artistMetric = document.getElementById("artist-metric").value;
      const trackMetric = document.getElementById("track-metric").value;
      const albumMetric = document.getElementById("album-metric").value;
      const pageSize = Number(document.getElementById("rank-page-size").value);
      document.getElementById("artist-rank-caption").textContent = `Orden: ${metricLabel(artistMetric)}`;
      document.getElementById("track-rank-caption").textContent = `Orden: ${metricLabel(trackMetric)}`;
      document.getElementById("album-rank-caption").textContent = `Orden: ${metricLabel(albumMetric)}`;
      renderRankList("top-artists-table", data.artists.slice(0, pageSize), "artist", artistMetric, rankOffsets.artist);
      renderRankList("top-tracks-table", data.tracks.slice(0, pageSize), "track", trackMetric, rankOffsets.track);
      renderRankList("top-albums-table", data.albums.slice(0, pageSize), "album", albumMetric, rankOffsets.album);
      renderRankPager("artist-pager", "artist", data.artists, pageSize);
      renderRankPager("track-pager", "track", data.tracks, pageSize);
      renderRankPager("album-pager", "album", data.albums, pageSize);
    }

    function renderRankPager(containerId, entity, rows, pageSize) {
      const container = document.getElementById(containerId);
      container.replaceChildren();
      const offset = rankOffsets[entity];
      const count = Math.min(rows.length, pageSize);
      const label = document.createElement("span");
      label.textContent = count
        ? `Puestos ${formatNumber(offset + 1)}–${formatNumber(offset + count)}${rows.length > pageSize ? " · hay más" : " · fin del ranking"}`
        : "Sin más resultados.";
      const controls = document.createElement("div");
      controls.className = "pager-actions";
      const previous = document.createElement("button");
      previous.type = "button";
      previous.textContent = "Anterior";
      previous.disabled = offset === 0;
      previous.addEventListener("click", () => {
        rankOffsets[entity] = Math.max(0, offset - pageSize);
        loadDashboard();
      });
      const next = document.createElement("button");
      next.type = "button";
      next.textContent = "Siguiente";
      next.disabled = rows.length <= pageSize;
      next.addEventListener("click", () => {
        rankOffsets[entity] = offset + pageSize;
        loadDashboard();
      });
      controls.append(previous, next);
      container.append(label, controls);
    }

    function renderDiscoveries(rows) {
      const labels = rows.map(row => formatDate(row.month));
      renderBarChart("discoveries-chart", labels, rows.map(row => row.artists), "Artistas nuevos");
      renderPaginatedTable("new-artists-table", [...rows].reverse(), [
        { label: "Mes", key: "month", format: formatDate },
        { label: "Nuevos artistas", key: "artists", numeric: true, format: formatNumber }
      ]);
    }

    function renderYearChart(rows) {
      const chronological = [...rows].reverse();
      const colors = chartColors();
      const labels = chronological.map(row => String(row.year));
      const values = chronological.map(row => Number(row.plays) || 0);
      const peakValue = Math.max(0, ...values);
      const peakIndex = peakValue > 0 ? values.indexOf(peakValue) : -1;
      document.getElementById("year-chart-title").textContent = peakIndex >= 0
        ? `${labels[peakIndex]} fue tu año con más reproducciones`
        : "Volumen anual";
      drawChart("year-chart", {
        type: "bar",
        data: {
          labels,
          datasets: [{
            label: "Reproducciones",
            data: values,
            backgroundColor: values.map((_, index) => index === peakIndex ? colors.emerald : "rgb(125 141 132 / 45%)"),
            borderRadius: 8,
            maxBarThickness: 34
          }]
        },
        options: {
          ...chartOptions(),
          scales: {
            ...chartOptions().scales,
            y: { ...chartOptions().scales.y, grace: "12%" }
          },
          plugins: {
            ...chartOptions().plugins,
            legend: { display: false }
          }
        },
        plugins: [{
          id: "year-bar-value-labels",
          afterDatasetsDraw(chart) {
            const metadata = chart.getDatasetMeta(0);
            const context = chart.ctx;
            context.save();
            context.fillStyle = colors.muted;
            context.font = "11px Inter, sans-serif";
            context.textAlign = "center";
            context.textBaseline = "bottom";
            metadata.data.forEach((bar, index) => {
              context.fillText(formatNumber(values[index]), bar.x, bar.y - 5);
            });
            context.restore();
          }
        }]
      });
    }

    function renderStreaks(data) {
      const longest = data.overall || {};
      const summary = document.getElementById("streak-summary");
      summary.replaceChildren();
      const highlight = document.createElement("div");
      highlight.className = "streak-highlight";
      const value = document.createElement("strong");
      value.textContent = `${formatDays(longest.longest_days || 0)} seguidos`;
      const note = document.createElement("span");
      note.textContent = longest.started_at
        ? `${formatDate(longest.started_at)} — ${formatDate(longest.ended_at)}`
        : "No hay rachas en este periodo.";
      highlight.append(value, note);
      summary.append(highlight);
      const details = document.createElement("div");
      details.id = "streak-summary-details";
      details.className = "report-summary-grid";
      summary.append(details);
      renderStatCards("streak-summary-details", [
        ["Días sin escuchas", formatNumber(longest.inactive_days)],
        ["Pausa máxima", `${formatNumber(longest.longest_inactive_days)} días`]
      ]);
      renderPaginatedTable("artist-streaks-table", data.by_artist, [
        { label: "Artista", key: "name", profile: "artist" },
        { label: "Racha máxima", key: "longest_days", numeric: true, format: formatDays }
      ]);
    }

    function formatDuration(seconds) {
      return formatDurationModule(seconds);
    }

    function renderInsights(data, summary) {
      if (data.sessions) {
        const sessions = data.sessions;
        const longest = sessions.longest;
        const usualStart = sessions.start_hours[0]?.hour;
        renderStatCards("sessions-summary", [
          ["Sesiones", formatNumber(sessions.sessions)],
          ["Media por sesión", `${formatDecimal(sessions.average_plays)} reproducciones`],
          ["Sesión más larga", longest ? formatDuration(longest.span_seconds) : "—"],
          ["Reproducciones en la más larga", formatNumber(longest?.plays)],
          ["Hora de inicio más común", usualStart == null ? "—" : `${String(usualStart).padStart(2, "0")}:00`]
        ]);
        const sessionCounts = new Map(sessions.start_hours.map(row => [Number(row.hour), Number(row.sessions)]));
        renderBarChart(
          "session-start-chart",
          Array.from({ length: 24 }, (_, hour) => `${String(hour).padStart(2, "0")}:00`),
          Array.from({ length: 24 }, (_, hour) => sessionCounts.get(hour) || 0),
          "Sesiones iniciadas"
        );
      }

      if (data.comparisons) {
        const comparisons = data.comparisons;
        const compareEntries = [];
        for (const [period, label] of [["month", "Mes"], ["year", "Año"]]) {
          const item = comparisons[period];
          compareEntries.push(
            [`${label}: reproducciones`, `${formatNumber(item.current.plays)} vs ${formatNumber(item.previous.plays)}`],
            [`${label}: media diaria`, `${formatDecimal(item.current.average_plays_per_day)} vs ${formatDecimal(item.previous.average_plays_per_day)}`],
            [`${label}: variación diaria`, item.daily_average_change_percent == null ? "Sin periodo previo" : `${item.daily_average_change_percent > 0 ? "+" : ""}${formatDecimal(item.daily_average_change_percent)}%`]
          );
        }
        renderStatCards("comparison-summary", compareEntries);
      }

      if (data.milestones) {
        const milestone = data.milestones.play_10000;
        renderStatCards("milestones-summary", [
          ["Reproducción 10.000", milestone ? formatDateTime(milestone.played_at) : "Aún no alcanzada"],
          [
            "Canción en el hito",
            milestone?.title,
            { profile: "track", item: milestone }
          ],
          [
            "Artistas del hito",
            milestone?.artists || [],
            { profileList: "artist", item: milestone }
          ]
        ]);
        renderPaginatedTable("artists-to-100-table", data.milestones.artists_to_100, [
          { label: "Artista", key: "name", profile: "artist" },
          { label: "Primera escucha", key: "first_play", format: formatDateTime },
          { label: "Escucha #100", key: "hundredth_play", format: formatDateTime },
          { label: "Tiempo hasta 100", key: "time_to_100_seconds", format: formatDuration }
        ]);
      }
      if (data.marathons) {
        renderPaginatedTable("marathons-table", data.marathons, [
          { label: "Artista", key: "artist", profile: "artist" },
          { label: "Reproducciones seguidas", key: "scrobbles", numeric: true, format: formatNumber },
          { label: "Canciones", key: "tracks", numeric: true, format: formatNumber },
          { label: "Desde", key: "started_at", format: formatDateTime },
          { label: "Hasta", key: "ended_at", format: formatDateTime }
        ]);
      }
      if (data.quality) {
        renderStatCards("quality-summary", [
          ["Canciones únicas", formatNumber(data.quality.unique_tracks)],
          ["Con revisión pendiente", formatNumber(data.quality.tracks_needing_review)],
          ["Reproducciones afectadas", formatNumber(data.quality.plays_needing_review)],
          ["Canciones con alias aplicado", formatNumber(data.quality.alias_applied_tracks)]
        ]);
        renderPaginatedTable("aliases-table", data.quality.aliases_applied, [
          { label: "Variante", key: "alias" },
          { label: "Nombre canónico", key: "canonical", profile: "artist" },
          { label: "Canciones", key: "tracks", numeric: true, format: formatNumber }
        ]);
      }

      if (data.overallSummary && data.inactiveArtists) {
        const historical = data.overallSummary;
        const remaining = Math.max(100000 - Number(historical.total_plays), 0);
        const projectedDate = remaining && Number(historical.average_plays_per_calendar_day)
          ? new Date(Date.now() + Math.ceil(remaining / historical.average_plays_per_calendar_day) * 86400000)
          : null;
        const alerts = data.inactiveArtists;
        renderStatCards("projection-summary", [
          ["Proyección a 100.000", remaining === 0 ? "Hito alcanzado" : projectedDate ? formatDate(projectedDate.toISOString().slice(0, 10)) : "Sin ritmo suficiente para proyectar"],
          ["Promedio usado", `${formatDecimal(historical.average_plays_per_calendar_day)} reproducciones/día`],
          ["Artistas sin escuchar ≥90 días", formatNumber(alerts.length)]
        ]);
        renderPaginatedTable("inactive-artists-table", alerts, [
          { label: "Artista", key: "name", profile: "artist" },
          { label: "Última escucha", key: "last_day", format: formatDate },
          { label: "Días sin escuchar", key: "days_since_last", numeric: true, format: formatNumber }
        ]);
      }

      if (data.enrichment) {
        const enrichment = data.enrichment;
        const duration = enrichment.duration || {};
        renderStatCards("enrichment-duration-summary", [
          ["Canciones con duración", formatNumber(duration.duration_tracks)],
          ["Duración media", formatDuration(Number(duration.average_duration_ms || 0) / 1000)],
          ["Duración máxima", formatDuration(Number(duration.longest_duration_ms || 0) / 1000)],
          ["Duración mínima", formatDuration(Number(duration.shortest_duration_ms || 0) / 1000)]
        ]);
        renderEnrichmentChart("enrichment-decades-chart", enrichment.decades, "decade", "Reproducciones por década", value => `${formatNumber(value)}s`);
        renderEnrichmentChart("enrichment-genres-chart", enrichment.genres, "tag", "Reproducciones por género");
        renderEnrichmentChart("enrichment-areas-chart", enrichment.areas, "area", "Reproducciones por área");
        renderEnrichmentChart("enrichment-countries-chart", enrichment.countries, "country", "Reproducciones por país");
        renderEnrichmentChart("enrichment-artist-tags-chart", enrichment.artist_tags, "tag", "Artistas por perfil");
        renderEnrichmentChart("enrichment-types-chart", enrichment.release_types, "release_type", "Reproducciones por tipo de lanzamiento");
      }
    }

    function renderEnrichmentChart(canvasId, rows, nameKey, label, formatName = value => String(value)) {
      const canvas = document.getElementById(canvasId);
      const frame = canvas.parentElement;
      const items = Array.isArray(rows)
        ? rows.filter(row => row?.[nameKey] != null)
          .sort((left, right) => Number(right.plays || 0) - Number(left.plays || 0))
          .slice(0, 8)
        : [];
      frame.querySelector(".catalog-chart-empty")?.remove();
      if (!items.length) {
        charts.get(canvasId)?.destroy();
        charts.delete(canvasId);
        document.querySelector(`[data-chart-data-for="${canvasId}"]`)?.remove();
        canvas.hidden = true;
        const empty = document.createElement("p");
        empty.className = "empty catalog-chart-empty";
        empty.textContent = "Aún no hay metadatos de catálogo para este periodo.";
        frame.append(empty);
        return;
      }

      canvas.hidden = false;
      const options = chartOptions();
      options.indexAxis = "y";
      options.plugins.legend.display = false;
      options.scales.x.beginAtZero = true;
      options.scales.y.ticks.maxTicksLimit = 8;
      const colors = chartColors();
      drawChart(canvasId, {
        type: "bar",
        data: {
          labels: items.map(row => formatName(row[nameKey])),
          datasets: [{
            label,
            data: items.map(row => Number(row.plays) || 0),
            backgroundColor: colors.emerald,
            borderRadius: 5
          }]
        },
        options
      });
    }

    function renderSummaryPreviews(data) {
      renderRankList("summary-top-artists", data.artists, "artist", "plays");
      renderRankList("summary-top-tracks", data.tracks, "track", "plays");
      renderRankList("summary-top-albums", data.albums, "album", "plays");
      renderTable("recent-table", data.recent, [
        { label: "Hora", key: "played_at", format: formatDateTime },
        { label: "Canción", key: "title", profile: "track" },
        { label: "Artistas", key: "artists", profileList: "artist" }
      ]);
    }

    function renderRankList(containerId, rows, entity, metric, offset = 0) {
      return renderRankListUi(containerId, rows, entity, metric, offset, openEntityProfile);
    }

    const achievementIconPaths = {
      music: "M9 18V5l12-2v13 M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6 M18 19a3 3 0 1 0 0-6 3 3 0 0 0 0 6",
      calendar: "M4 6h16v15H4z M8 3v6 M16 3v6 M4 11h16",
      flame: "M12 22a7 7 0 0 0 7-7c0-4-3-6-4-11-1 3-2 4-4 6-1-3-2-4-2-4-1 4-4 6-4 9a7 7 0 0 0 7 7Z",
      pulse: "M3 12h4l3-7 4 14 3-7h4",
      rocket: "M5 19c3 0 4-1 4-4l7-7a5 5 0 0 1 5-2 5 5 0 0 1-2 5l-7 7c-3 0-4 1-4 4 M14 7l3 3 M5 19l-2 2",
      note: "M9 18V5l12-2v13 M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6 M18 19a3 3 0 1 0 0-6 3 3 0 0 0 0 6",
      star: "m12 3 2.7 5.5 6.1.9-4.4 4.3 1 6.1-5.4-2.9-5.4 2.9 1-6.1-4.4-4.3 6.1-.9L12 3Z",
      crown: "m3 7 4 4 5-7 5 7 4-4-2 12H5L3 7Z",
      trophy: "M8 4h8v4a4 4 0 0 1-8 0V4Z M8 6H5v2a4 4 0 0 0 4 4m7-6h3v2a4 4 0 0 1-4 4m-3 0v4m-4 3h8m-7-3h6",
      link: "M10 13a5 5 0 0 0 7.1 0l3-3A5 5 0 0 0 13 2.9l-1.7 1.7 M14 11a5 5 0 0 0-7.1 0l-3 3A5 5 0 0 0 11 21.1l1.7-1.7",
      shield: "M12 22s8-4 8-11V5l-8-3-8 3v6c0 7 8 11 8 11Z",
      return: "M9 14 4 9l5-5 M4 9h10a6 6 0 0 1 0 12h-2",
      disc: "M12 12m-9 0a9 9 0 1 0 18 0a9 9 0 1 0-18 0 M12 12m-2 0a2 2 0 1 0 4 0a2 2 0 1 0-4 0",
      repeat: "m17 1 4 4-4 4 M3 11V9a4 4 0 0 1 4-4h14 M7 23l-4-4 4-4 M21 13v2a4 4 0 0 1-4 4H3",
      player: "M9 18V5l12-2v13 M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6 M18 19a3 3 0 1 0 0-6 3 3 0 0 0 0 6",
      map: "M3 6 9 3l6 3 6-3v15l-6 3-6-3-6 3V6Z M9 3v15 M15 6v15",
      archive: "M3 4h18v4H3z M5 8v12h14V8 M9 12h6",
      marathon: "M4 17c0-3 2-5 5-5 2 0 3 1 5 1s4-2 4-5 M8 7h.01 M18 18h.01 M5 21h14",
      veteran: "M12 3v18 M5 7h14 M6 17h12 M8 3h8l3 4-3 4H8L5 7l3-4Z",
      heart: "M20.8 8.8c0 5.4-8.8 11-8.8 11s-8.8-5.6-8.8-11A4.8 4.8 0 0 1 12 6a4.8 4.8 0 0 1 8.8 2.8Z"
    };

    function createAchievementMedal(level, icon, accessibleName) {
      const medal = document.createElement("span");
      medal.className = `achievement-medal tier-${level || 0}`;
      medal.setAttribute("role", "img");
      medal.setAttribute("aria-label", accessibleName);
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("viewBox", "0 0 24 24");
      svg.setAttribute("aria-hidden", "true");
      svg.setAttribute("fill", "none");
      svg.setAttribute("stroke", "currentColor");
      svg.setAttribute("stroke-width", "1.8");
      svg.setAttribute("stroke-linecap", "round");
      svg.setAttribute("stroke-linejoin", "round");
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", achievementIconPaths[icon] || achievementIconPaths.music);
      svg.append(path);
      medal.append(svg);
      return medal;
    }

    function appendAchievementProgress(container, progress, value, unit) {
      const progressBar = document.createElement("div");
      progressBar.className = "achievement-progress";
      const percent = Math.max(0, Math.min(100, Number(progress?.progress_pct || 0)));
      progressBar.setAttribute("role", "progressbar");
      progressBar.setAttribute("aria-valuemin", "0");
      progressBar.setAttribute("aria-valuemax", "100");
      progressBar.setAttribute("aria-valuenow", String(percent));
      progressBar.setAttribute(
        "aria-valuetext",
        progress?.next
          ? `${formatNumber(value || 0)} de ${formatNumber(progress.next.threshold)} ${unit || ""}`.trim()
          : progress?.tier
            ? "Todos los niveles conseguidos"
            : "Aún sin desbloquear",
      );
      const fill = document.createElement("span");
      fill.style.width = `${percent}%`;
      progressBar.append(fill);
      const label = document.createElement("span");
      label.className = "achievement-progress-label";
      if (progress?.next) {
        label.textContent =
          `${formatNumber(value || 0)} / ${formatNumber(progress.next.threshold)} ${unit}`;
      } else {
        label.textContent = progress?.tier ? "Todos los niveles conseguidos" : "Aún sin desbloquear";
      }
      label.setAttribute("aria-hidden", "true");
      container.append(progressBar, label);
    }

    function renderAchievementCard(family) {
      const card = document.createElement("article");
      card.className = "achievement-card";
      const top = document.createElement("div");
      top.className = "achievement-card-top";
      const tierName = family.tier_name || "Sin medalla";
      top.append(
        createAchievementMedal(
          family.tier,
          family.icon,
          `${family.name}, ${tierName}${family.next ? `, progreso al nivel ${family.next.name}` : ""}`,
        ),
      );
      const copy = document.createElement("div");
      copy.className = "achievement-card-copy";
      const title = document.createElement("h4");
      title.textContent = family.name;
      const level = document.createElement("span");
      level.className = "achievement-tier-name";
      level.textContent = family.tier_name || (family.next ? `Meta: ${family.next.name}` : "En progreso");
      if (family.display_name && family.display_name !== family.name) {
        const entityName = document.createElement("span");
        entityName.className = "achievement-card-entity";
        entityName.textContent = family.display_name;
        copy.append(title, entityName, level);
      } else {
        copy.append(title, level);
      }
      top.append(copy);
      card.append(top);
      const metric = document.createElement("p");
      metric.className = "achievement-metric";
      metric.textContent = family.value == null
        ? "Todavía no alcanzado"
        : `${formatNumber(family.value)} ${family.unit || ""}`.trim();
      card.append(metric);
      if (family.next) {
        const next = document.createElement("p");
        next.className = "achievement-next";
        next.textContent =
          `Faltan ${formatNumber(family.next.remaining)} ${family.unit || ""} para ${family.next.name}`.trim();
        card.append(next);
      }
      appendAchievementProgress(card, family, family.value, family.unit);
      if (family.tiers?.length) {
        const ladder = document.createElement("ol");
        ladder.className = "achievement-tier-ladder";
        ladder.setAttribute("aria-label", "Niveles de medalla");
        for (const tier of family.tiers) {
          const step = document.createElement("li");
          const achieved = family.unlocked?.some(item => item.tier === tier.tier);
          step.className = achieved ? "is-unlocked" : "";
          step.title = `${tier.name}: ${formatNumber(tier.threshold)} ${family.unit || ""}`.trim();
          step.setAttribute("aria-label", step.title);
          step.textContent = tier.name;
          ladder.append(step);
        }
        card.append(ladder);
      }
      if (family.rarity?.rarity) {
        const rarity = document.createElement("span");
        rarity.className = "achievement-rarity";
        rarity.textContent = `${family.rarity.rarity} · ${formatDecimal(family.rarity.pct)}%`;
        card.append(rarity);
      }
      if (family.record) {
        const record = document.createElement("span");
        record.className = "achievement-rarity";
        record.textContent = "Récord de la biblioteca";
        card.append(record);
      }
      const details = document.createElement("details");
      details.className = "achievement-card-details";
      const summary = document.createElement("summary");
      summary.textContent = "Cómo se consigue y fechas";
      details.append(summary);
      if (family.description) {
        const description = document.createElement("p");
        description.textContent = family.description;
        details.append(description);
      }
      const unlocked = family.unlocked || [];
      if (unlocked.length) {
        const list = document.createElement("ol");
        list.className = "achievement-level-history";
        for (const item of unlocked) {
          const row = document.createElement("li");
          const tier = document.createElement("strong");
          const catalogTier = family.tiers?.find(entry => entry.tier === item.tier);
          tier.textContent = catalogTier?.name || `Nivel ${item.tier}`;
          const date = document.createElement("time");
          date.dateTime = String(item.on);
          date.textContent = formatDate(item.on);
          row.append(tier, date);
          if (item.evidence?.streak_start && item.evidence?.streak_end) {
            const evidence = document.createElement("span");
            evidence.textContent =
              `Racha del ${formatDate(item.evidence.streak_start)} al ${formatDate(item.evidence.streak_end)}`;
            row.append(evidence);
          }
          list.append(row);
        }
        details.append(list);
      }
      card.append(details);
      return card;
    }

    function renderTrackCertifications(catalog) {
      const container = document.getElementById("achievements-track-certifications");
      container.replaceChildren();
      const family = catalog.families.find(item => item.code === "track_certification");
      if (!family?.tiers?.length) {
        const message = document.createElement("p");
        message.className = "achievement-data-note";
        message.textContent = "No se pudo cargar el catálogo de discos.";
        container.append(message);
        return;
      }
      for (const tier of family.tiers) {
        const card = document.createElement("article");
        card.className = `achievement-certification-card tier-${tier.tier}`;
        const medal = createAchievementMedal(
          tier.tier,
          family.icon,
          `Disco de ${tier.name}`,
        );
        const copy = document.createElement("div");
        copy.className = "achievement-certification-copy";
        const title = document.createElement("h4");
        title.textContent = `Disco de ${tier.name}`;
        const threshold = document.createElement("span");
        threshold.className = "achievement-certification-threshold";
        threshold.textContent = `≥${formatNumber(tier.threshold)} reproducciones`;
        const stats = tier.stats || {};
        const count = document.createElement("strong");
        count.className = "achievement-certification-count";
        count.textContent = stats.holders == null
          ? "—"
          : formatNumber(stats.holders);
        const countLabel = document.createElement("span");
        countLabel.className = "achievement-certification-threshold";
        countLabel.textContent = stats.holders == null ? "datos no disponibles" : "canciones";
        copy.append(title, threshold, count, countLabel);
        if (stats.rarity) {
          const rarity = document.createElement("span");
          rarity.className = "achievement-certification-rarity";
          rarity.textContent =
            `${stats.rarity} · ${formatDecimal(stats.pct)}% de las canciones`;
          copy.append(rarity);
        }
        card.append(medal, copy);
        container.append(card);
      }
    }

    function renderAchievementLeaders(containerId, entity, catalog, leaders) {
      const container = document.getElementById(containerId);
      container.replaceChildren();
      const families = catalog.families.filter(
        family => family.entity === entity && !family.calibration_required,
      );
      for (const family of families) {
        const rows = leaders.filter(row => row.code === family.code);
        const card = document.createElement("article");
        card.className = "achievement-card achievement-leader-card";
        const heading = document.createElement("div");
        heading.className = "achievement-card-top";
        heading.append(createAchievementMedal(0, family.icon, `${family.name}, líderes`));
        const headingCopy = document.createElement("div");
        headingCopy.className = "achievement-card-copy";
        const title = document.createElement("h4");
        title.textContent = family.name;
        const detail = document.createElement("span");
        detail.className = "achievement-tier-name";
        detail.textContent = family.unit;
        headingCopy.append(title, detail);
        heading.append(headingCopy);
        card.append(heading);
        const list = document.createElement("ol");
        list.className = "achievement-leader-list";
        for (const row of rows.slice(0, 3)) {
          const item = document.createElement("li");
          const button = document.createElement("button");
          button.type = "button";
          button.className = "achievement-entity-link";
          button.textContent = row.name;
          button.addEventListener("click", () => {
            if (row.entity_type === "artist") {
              void openEntityProfile("artist", { name: row.name }, row.name);
            } else if (row.entity_type === "track") {
              void openEntityProfile(
                "track",
                { title: row.title, artists: row.artists || [] },
                row.title || row.name,
              );
            } else {
              void openEntityProfile("album", { album: row.name }, row.name);
            }
          });
          const value = document.createElement("span");
          value.textContent = `${formatNumber(row.value)} ${family.unit}`;
          item.append(button, value);
          list.append(item);
        }
        if (!rows.length) {
          const empty = document.createElement("li");
          empty.textContent = "Aún no hay datos";
          list.append(empty);
        }
        card.append(list);
        container.append(card);
      }
    }

    function renderAchievementRecent(items, catalog) {
      const container = document.getElementById("achievements-recent");
      container.replaceChildren();
      const families = new Map(catalog.families.map(family => [family.code, family]));
      for (const item of items) {
        const row = document.createElement("li");
        row.className = "achievement-timeline-item";
        const date = document.createElement("time");
        date.dateTime = String(item.unlocked_on);
        date.textContent = formatDate(item.unlocked_on);
        const content = document.createElement("div");
        const family = families.get(item.code);
        const entityName = item.entity_type === "global"
          ? "Biblioteca"
          : item.entity_type === "track" && item.artist_names?.length
            ? `${item.name} — ${item.artist_names.join(", ")}`
            : item.name;
        const heading = document.createElement("strong");
        heading.textContent =
          `${family?.name || item.code} · ${family?.tiers?.find(tier => tier.tier === item.tier)?.name || `Nivel ${item.tier}`}`;
        const subject = document.createElement("span");
        subject.textContent = entityName;
        content.append(heading, subject);
        if (item.entity_type !== "global") {
          const link = document.createElement("button");
          link.type = "button";
          link.className = "achievement-entity-link";
          link.textContent = "Abrir";
          link.addEventListener("click", () => {
            if (item.entity_type === "artist") {
              void openEntityProfile("artist", { name: item.name }, item.name);
            } else if (item.entity_type === "track") {
              void openEntityProfile(
                "track",
                { title: item.name, artists: item.artist_names || [] },
                item.name,
              );
            } else {
              void openEntityProfile("album", { album: item.name }, item.name);
            }
          });
          content.append(link);
        }
        row.append(date, content);
        container.append(row);
      }
      if (!items.length) {
        const empty = document.createElement("li");
        empty.className = "empty";
        empty.textContent = "Todavía no hay medallas desbloqueadas.";
        container.append(empty);
      }
    }

    function renderAchievementToasts(items) {
      const region = document.getElementById("achievement-toast-region");
      region.replaceChildren();
      let previouslyShown = [];
      try {
        previouslyShown = JSON.parse(
          localStorage.getItem("mss-achievement-notified") || "[]",
        );
      } catch (error) {
        console.warn("No se pudo leer el historial local de avisos de logros.", error);
      }
      const previouslyShownIds = Array.isArray(previouslyShown) ? previouslyShown : [];
      const shown = new Set(previouslyShownIds);
      const freshItems = items.filter(
        item => !shown.has(`${item.entity_type}:${item.entity_id}:${item.code}:${item.tier}`),
      );
      if (
        localStorage.getItem("mss-achievement-notifications") === "off"
        || !freshItems.length
      ) {
        region.hidden = true;
        return;
      }
      region.hidden = false;
      const visible = freshItems.slice(0, 3);
      const message = document.createElement("div");
      message.className = "achievement-toast";
      const text = document.createElement("p");
      text.textContent = visible
        .map(item => `${item.name}: ${item.code.replaceAll("_", " ")}`)
        .join(" · ");
      if (freshItems.length > visible.length) {
        text.textContent += ` · +${freshItems.length - visible.length} logros más`;
      }
      const view = document.createElement("button");
      view.type = "button";
      view.className = "secondary-button";
      view.textContent = "Ver";
      view.addEventListener("click", () => {
        document.getElementById("tab-achievements").click();
      });
      const close = document.createElement("button");
      close.type = "button";
      close.className = "icon-button";
      close.setAttribute("aria-label", "Cerrar aviso de logros");
      close.textContent = "×";
      close.addEventListener("click", () => {
        region.replaceChildren();
        region.hidden = true;
      });
      message.append(text, view, close);
      region.setAttribute("role", "status");
      region.setAttribute("aria-live", "polite");
      region.append(message);
      const ids = freshItems.map(item => ({
        entity_type: item.entity_type,
        entity_id: item.entity_id,
        code: item.code,
        tier: item.tier
      }));
      const shownIds = [
        ...previouslyShownIds,
        ...freshItems.map(item =>
          `${item.entity_type}:${item.entity_id}:${item.code}:${item.tier}`,
        ),
      ].slice(-500);
      localStorage.setItem("mss-achievement-notified", JSON.stringify(shownIds));
      fetch("/api/achievements/seen", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids })
      }).catch(error => console.warn("No se pudieron marcar los logros como vistos.", error));
    }

    function setupAchievementSegments() {
      const tablist = document.querySelector(".achievement-segments");
      if (!tablist || tablist.dataset.bound) return;
      tablist.dataset.bound = "true";
      attachRovingTabNavigation(tablist, (button, { focus = false } = {}) => {
        for (const tab of tablist.querySelectorAll('[role="tab"]')) {
          const selected = tab === button;
          tab.setAttribute("aria-selected", String(selected));
          tab.tabIndex = selected ? 0 : -1;
          const panel = document.getElementById(tab.getAttribute("aria-controls"));
          if (panel) panel.hidden = !selected;
        }
        if (focus) button.focus();
      });
    }

    function setupAchievementArtistSearch() {
      const input = document.getElementById("achievement-artist-search");
      const button = document.getElementById("achievement-artist-search-button");
      if (!input || !button || button.dataset.bound) return;
      button.dataset.bound = "true";
      const search = async () => {
        const term = input.value.trim();
        const results = document.getElementById("achievement-artist-search-results");
        results.replaceChildren();
        if (!term) {
          results.textContent = "Escribe el nombre de un artista.";
          return;
        }
        button.disabled = true;
        results.textContent = "Buscando…";
        try {
          const params = new URLSearchParams({
            entity: "artist",
            metric: "plays",
            search: term,
            limit: "10"
          });
          const rows = await request("top", params);
          results.replaceChildren();
          if (!rows.length) {
            results.textContent = "No se encontraron artistas.";
            return;
          }
          for (const row of rows) {
            const result = document.createElement("button");
            result.type = "button";
            result.className = "achievement-entity-link";
            result.textContent = `${row.name} · ${formatNumber(row.plays)} reproducciones`;
            result.addEventListener("click", () => {
              void openEntityProfile("artist", { name: row.name }, row.name);
            });
            results.append(result);
          }
        } catch (error) {
          results.textContent = error instanceof Error ? error.message : "No se pudo buscar.";
        } finally {
          button.disabled = false;
        }
      };
      button.addEventListener("click", () => void search());
      input.addEventListener("keydown", event => {
        if (event.key === "Enter") {
          event.preventDefault();
          void search();
        }
      });
    }

    function renderAchievements(data) {
      const overview = document.getElementById("achievements-overview");
      overview.replaceChildren();
      const collector = data.overview.collector;
      const summary = document.createElement("article");
      summary.className = "panel achievement-collector";
      const title = document.createElement("div");
      title.className = "achievement-collector-level";
      title.append(
        createAchievementMedal(collector.level, "trophy", `Nivel ${collector.level}, ${collector.name}`),
      );
      const levelCopy = document.createElement("div");
      const heading = document.createElement("h3");
      heading.textContent = collector.name;
      const points = document.createElement("p");
      points.textContent = `${formatNumber(collector.points)} puntos de coleccionista`;
      levelCopy.append(heading, points);
      title.append(levelCopy);
      summary.append(title);
      const summaryStats = document.createElement("div");
      summaryStats.className = "achievement-summary-stats";
      for (const [label, value] of [
        ["Medallas globales", `${data.overview.global_medals} / ${data.overview.global_medals_possible}`],
        ["Medallas totales", formatNumber(data.overview.medals)],
        ["Mejor racha", `${formatNumber(data.overview.longest_streak)} días`]
      ]) {
        const item = document.createElement("div");
        const name = document.createElement("span");
        name.textContent = label;
        const number = document.createElement("strong");
        number.textContent = value;
        item.append(name, number);
        summaryStats.append(item);
      }
      summary.append(summaryStats);
      if (collector.next) {
        const next = document.createElement("p");
        next.className = "achievement-collector-next";
        next.textContent =
          `Siguiente nivel: ${collector.next.name} · faltan ${formatNumber(collector.next.remaining)} puntos`;
        summary.append(next);
        appendAchievementProgress(summary, collector, collector.points, "puntos");
      }
      overview.append(summary);

      const upcoming = document.getElementById("achievements-upcoming");
      upcoming.replaceChildren();
      for (const achievement of data.overview.upcoming) {
        upcoming.append(renderAchievementCard(achievement));
      }
      if (!data.overview.upcoming.length) {
        upcoming.textContent = "Todos los logros disponibles están desbloqueados.";
      }

      const leaderContainers = [
        ["achievements-artist-leaders", "artist"],
        ["achievements-track-leaders", "track"],
        ["achievements-album-leaders", "album"],
      ];
      if (data.leadersError) {
        for (const [containerId] of leaderContainers) {
          const container = document.getElementById(containerId);
          container.replaceChildren();
          const message = document.createElement("p");
          message.className = "achievement-data-note";
          message.textContent = `No se pudieron cargar los líderes: ${data.leadersError}`;
          container.append(message);
        }
      } else {
        for (const [containerId, entity] of leaderContainers) {
          renderAchievementLeaders(
            containerId,
            entity,
            data.catalog,
            data.leaders,
          );
        }
      }
      renderTrackCertifications(data.catalog);
      for (const [entity, containerId] of [
        ["artist", "achievements-artist-leaders"],
        ["track", "achievements-track-leaders"],
        ["album", "achievements-album-leaders"]
      ]) {
        const container = document.getElementById(containerId);
        for (const family of data.catalog.families.filter(
          item => item.entity === entity && item.calibration_required,
        )) {
          const pending = document.createElement("article");
          pending.className = "achievement-card achievement-pending-card";
          pending.append(createAchievementMedal(0, family.icon, `${family.name}, pendiente de calibración`));
          const title = document.createElement("h4");
          title.textContent = family.name;
          const description = document.createElement("p");
          description.textContent = "Pendiente de calibración; todavía no suma puntos ni se desbloquea.";
          pending.append(title, description);
          container.append(pending);
        }
      }
      const global = document.getElementById("achievements-global-families");
      global.replaceChildren();
      for (const family of data.overview.global_families) {
        const definition = data.catalog.families.find(item => item.code === family.code);
        global.append(renderAchievementCard({ ...definition, ...family }));
      }

      const secrets = document.getElementById("achievements-secrets");
      secrets.replaceChildren();
      for (const name of ["El primero", "Abre-años", "Cierra-años", "Banda sonora del día"]) {
        const card = document.createElement("article");
        card.className = "achievement-card achievement-secret-card";
        card.append(createAchievementMedal(0, "shield", "Logro secreto"));
        const title = document.createElement("h4");
        title.textContent = "???";
        const detail = document.createElement("p");
        detail.textContent = `Secreto de artista · ${name} · en calibración`;
        card.append(title, detail);
        secrets.append(card);
      }

      if (data.recentError) {
        const recent = document.getElementById("achievements-recent");
        recent.replaceChildren();
        const message = document.createElement("li");
        message.className = "empty";
        message.textContent = `No se pudo cargar la cronología: ${data.recentError}`;
        recent.append(message);
      } else {
        renderAchievementRecent(data.recent.items, data.catalog);
      }
      if (data.unseenError) {
        const region = document.getElementById("achievement-toast-region");
        region.replaceChildren();
        region.hidden = true;
      } else {
        renderAchievementToasts(data.unseen.items);
      }
      const legacyMilestones = document.getElementById("achievement-legacy-milestones");
      legacyMilestones.querySelector(".achievement-data-note")?.remove();
      if (data.milestonesError) {
        const message = document.createElement("p");
        message.className = "achievement-data-note";
        message.textContent = `No se pudieron cargar los hitos históricos: ${data.milestonesError}`;
        legacyMilestones.append(message);
      } else {
        renderInsights({ milestones: data.milestones }, data.summary);
      }
      const state = document.getElementById("achievements-state");
      state.replaceChildren();
      const optionalErrors = [
        data.leadersError && `líderes: ${data.leadersError}`,
        data.recentError && `cronología: ${data.recentError}`,
        data.unseenError && `avisos: ${data.unseenError}`,
        data.milestonesError && `hitos históricos: ${data.milestonesError}`,
      ].filter(Boolean);
      state.hidden = !optionalErrors.length;
      if (optionalErrors.length) {
        const message = document.createElement("span");
        message.textContent =
          `Logros cargados con datos parciales. ${optionalErrors.join(" · ")}`;
        const retry = document.createElement("button");
        retry.type = "button";
        retry.className = "secondary-button";
        retry.textContent = "Actualizar logros";
        retry.addEventListener("click", () => loadDashboard({ refresh: true }));
        state.append(message, retry);
      }
    }

    function renderTabData(tabId, data, summary = null) {
      if (tabId === "panel-summary") {
        renderTimeline(data.timeline);
        renderSummaryPreviews(data);
      } else if (tabId === "panel-rhythm") {
        renderActivity(data.activity);
        renderRecords(data.records);
        renderCalendar(data.calendar);
        renderStreaks(data.streaks);
        renderInsights({ sessions: data.sessions, marathons: data.marathons }, summary);
      } else if (tabId === "panel-rankings") {
        renderTopTables(data);
        const obsessionPeriod = document.getElementById("obsession-period").value;
        const obsessionLabels = {
          day: {
            title: "Obsesiones de hoy",
            caption: "Canciones con más reproducciones durante el día de hoy."
          },
          "7d": {
            title: "Obsesiones · mejor tramo de 7 días",
            caption: "Mayor número de reproducciones de cada canción en cualquier tramo histórico de 7 días."
          },
          "30d": {
            title: "Obsesiones · mejor tramo de 30 días",
            caption: "Mayor número de reproducciones de cada canción en cualquier tramo histórico de 30 días."
          },
          "365d": {
            title: "Obsesiones · mejor tramo de 365 días",
            caption: "Mayor número de reproducciones de cada canción en cualquier tramo histórico de 365 días."
          }
        };
        const obsessionInfo = obsessionLabels[obsessionPeriod];
        document.getElementById("obsessions-title").textContent = obsessionInfo.title;
        document.getElementById("obsessions-caption").textContent = obsessionInfo.caption;
        renderPaginatedTable("obsessions-table", data.obsessions, [
          { label: "Canción", key: "title", profile: "track" },
          { label: "Artistas", key: "artists", profileList: "artist" },
          { label: "Reproducciones", key: "plays", numeric: true, format: formatNumber },
          {
            label: "Tramo",
            key: "start_day",
            format: (value, row) => `${formatDate(value)} — ${formatDate(row.end_day)}`
          }
        ]);
      } else if (tabId === "panel-reports") {
        renderYearChart(data.recap);
        renderOverallSummary(data.overallSummary);
        renderInsights(data, summary);
        renderPeriodLeaders(
          "period-leaders-table",
          data.periodLeaders,
          document.getElementById("leader-period").value,
        );
        renderPaginatedTable("artist-lifecycle-table", data.lifecycle, [
          { label: "Artista", key: "name", profile: "artist" },
          { label: "Primera escucha", key: "first_day", format: formatDate },
          { label: "Última escucha", key: "last_day", format: formatDate },
          { label: "Regresos ≥30 días", key: "comebacks", numeric: true, format: formatNumber },
          { label: "Días desde la última", key: "days_since_last", numeric: true, format: formatNumber }
        ]);
      } else if (tabId === "panel-explore") {
        renderDiscoveries(data.newArtists);
        renderInsights({ enrichment: data.enrichment }, summary);
        renderPaginatedTable("featured-table", data.collabs.top_featurings, [
          { label: "#", rank: true },
          { label: "Artista invitado", key: "name", profile: "artist" },
          { label: "Reproducciones", key: "plays", numeric: true, format: formatNumber }
        ]);
        renderPaginatedTable("pairs-table", data.collabs.top_pairs, [
          { label: "Artista", key: "artist_1", profile: "artist" },
          { label: "Artista", key: "artist_2", profile: "artist" },
          { label: "Juntos", key: "plays", numeric: true, format: formatNumber }
        ]);
        renderPaginatedTable("connected-table", data.collabs.most_connected, [
          { label: "Artista", key: "name", profile: "artist" },
          { label: "Colaboradores distintos", key: "collaborators", numeric: true, format: formatNumber }
        ]);
        renderPaginatedTable("featuring-only-table", data.collabs.featuring_only, [
          { label: "Artista", key: "name", profile: "artist" },
          { label: "Reproducciones como invitado", key: "featuring_plays", numeric: true, format: formatNumber }
        ]);
      } else if (tabId === "panel-achievements") {
        renderAchievements(data);
      }
      lastRenderedTab = { tabId, data, summary };
    }

    async function loadTabData(tabId, params, pageSize) {
      if (tabId === "panel-summary") {
        const bootstrapParams = new URLSearchParams(params);
        bootstrapParams.set("by", document.getElementById("timeline-unit").value);
        return request("bootstrap/summary", bootstrapParams);
      }
      if (tabId === "panel-rhythm") {
        return request("bootstrap/habits", params);
      }
      if (tabId === "panel-rankings") {
        const artistParams = new URLSearchParams(params);
        artistParams.set("entity", "artist");
        artistParams.set("role", document.getElementById("artist-role").value);
        artistParams.set("metric", document.getElementById("artist-metric").value);
        const artistSearch = document.getElementById("artist-search").value.trim();
        if (artistSearch) artistParams.set("search", artistSearch);
        artistParams.set("limit", String(pageSize + 1));
        artistParams.set("offset", String(rankOffsets.artist));
        const trackParams = new URLSearchParams(params);
        trackParams.set("entity", "track");
        trackParams.set("metric", document.getElementById("track-metric").value);
        trackParams.set("limit", String(pageSize + 1));
        trackParams.set("offset", String(rankOffsets.track));
        const albumParams = new URLSearchParams(params);
        albumParams.set("entity", "album");
        albumParams.set("metric", document.getElementById("album-metric").value);
        albumParams.set("limit", String(pageSize + 1));
        albumParams.set("offset", String(rankOffsets.album));
        const obsessionParams = new URLSearchParams();
        obsessionParams.set("limit", "20");
        obsessionParams.set("period", document.getElementById("obsession-period").value);
        const [artists, tracks, albums, obsessions] = await Promise.all([
          request("top", artistParams),
          request("top", trackParams),
          request("top", albumParams),
          request("obsessions", obsessionParams)
        ]);
        return { artists, tracks, albums, obsessions };
      }
      if (tabId === "panel-reports") {
        const bootstrapParams = new URLSearchParams({ range: "all" });
        bootstrapParams.set("period", document.getElementById("report-period").value);
        bootstrapParams.set("leader_period", document.getElementById("leader-period").value);
        const selectedYear = document.getElementById("recap-year").value;
        if (selectedYear) bootstrapParams.set("year", selectedYear);
        return request("bootstrap/history", bootstrapParams);
      }
      if (tabId === "panel-explore") {
        const [newArtists, collabs, enrichment] = await Promise.all([
          request("new-artists", params),
          withParams("collabs", params, { limit: "20" }),
          request("enrichment", params)
        ]);
        return { newArtists, collabs, enrichment };
      }
      if (tabId === "panel-achievements") {
        const optionalRequest = promise => promise.then(
          value => ({ value }),
          error => ({ error }),
        );
        const [
          overview,
          catalog,
          leadersResult,
          recentResult,
          unseenResult,
          milestonesResult,
        ] = await Promise.all([
          request("achievements/overview", new URLSearchParams()),
          request("achievements/catalog", new URLSearchParams()),
          optionalRequest(
            request("achievements/leaders", new URLSearchParams({ limit: "3" })),
          ),
          optionalRequest(
            request("achievements/recent", new URLSearchParams({ limit: "30" })),
          ),
          optionalRequest(request(
            "achievements/recent",
            new URLSearchParams({ limit: "50", unseen: "true" }),
          )),
          optionalRequest(request("milestones", new URLSearchParams())),
        ]);
        const errorMessage = result => result.error instanceof Error
          ? result.error.message
          : "Error de conexión.";
        return {
          overview,
          catalog,
          leaders: leadersResult.value,
          leadersError: leadersResult.error ? errorMessage(leadersResult) : null,
          recent: recentResult.value,
          recentError: recentResult.error ? errorMessage(recentResult) : null,
          unseen: unseenResult.value,
          unseenError: unseenResult.error ? errorMessage(unseenResult) : null,
          milestones: milestonesResult.value,
          milestonesError: milestonesResult.error ? errorMessage(milestonesResult) : null,
        };
      }
      return {};
    }

    function escapeHtml(value) {
      return String(value ?? "").replace(/[&<>"']/g, character => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
      })[character]);
    }

    function cloneSettings(value) {
      return JSON.parse(JSON.stringify(value));
    }

    function setSettingsStatus(message, state = "ready") {
      const target = document.getElementById("settings-state");
      target.textContent = message;
      target.dataset.state = state;
    }

    async function loadAchievementSettings() {
      const status = document.getElementById("settings-achievements-status");
      const button = document.getElementById("settings-achievements-recalculate");
      try {
        const response = await fetch("/api/achievements/status");
        const result = await response.json();
        if (!response.ok) {
          throw new Error(result.detail || "No se pudo consultar el estado.");
        }
        button.dataset.available = String(result.available);
        button.disabled = !result.available;
        if (!result.computed) {
          status.textContent =
            "Aún no se ha ejecutado el primer cálculo de logros.";
          return;
        }
        const calculatedAt = result.computed_at
          ? formatDateTime(result.computed_at)
          : "sin fecha";
        const versionNote = result.catalog_version === result.current_catalog_version
          ? `Catálogo v${result.catalog_version}`
          : `Hay que actualizar el catálogo a v${result.current_catalog_version}`;
        const dataNote = result.computed_for_data_version === result.current_data_version
          ? "datos al día"
          : "hay cambios pendientes de calcular";
        status.textContent =
          `${versionNote} · ${dataNote} · último cálculo: ${calculatedAt}`;
      } catch (error) {
        button.dataset.available = "false";
        button.disabled = true;
        status.textContent = error instanceof Error
          ? `No se pudo consultar el cálculo de logros: ${error.message}`
          : "No se pudo consultar el cálculo de logros.";
      }
    }

    async function recalculateAchievements() {
      const button = document.getElementById("settings-achievements-recalculate");
      const status = document.getElementById("settings-achievements-status");
      if (!window.confirm(
        "Se recalcularán todas las medallas a partir de los resúmenes actuales. No se modificarán reproducciones ni resúmenes. ¿Continuar?",
      )) return;
      button.disabled = true;
      status.textContent = "Recalculando medallas; puede tardar unos instantes…";
      try {
        const headers = {};
        if (settingsAdminKey) headers["X-API-Key"] = settingsAdminKey;
        const response = await fetch("/api/achievements/recalculate", {
          method: "POST",
          headers,
        });
        const result = await response.json();
        if (!response.ok) {
          throw new Error(result.detail || "No se pudieron recalcular las medallas.");
        }
        status.textContent =
          `Cálculo completado · catálogo v${result.catalog_version} · ${formatDateTime(result.computed_at)}`;
        await loadAchievementSettings();
      } catch (error) {
        console.error("No se pudieron recalcular los logros.", error);
        status.textContent = error instanceof Error
          ? `No se pudo recalcular: ${error.message}`
          : "No se pudieron recalcular los logros.";
      } finally {
        button.disabled = button.dataset.available !== "true";
      }
    }

    function clearSettingsPreview() {
      settingsPreview = null;
      document.getElementById("settings-preview-result").hidden = true;
      document.getElementById("settings-apply").disabled = true;
    }

    function markSettingsDirty() {
      settingsDirty = true;
      clearSettingsPreview();
      setSettingsStatus("Hay cambios sin guardar en este navegador.", "draft");
    }

    async function settingsFetch(path = "", { method = "GET", body, query = "" } = {}) {
      const suffix = query ? `?${query}` : "";
      const headers = {};
      if (method !== "GET" && settingsAdminKey) {
        headers["X-API-Key"] = settingsAdminKey;
      }
      const options = { method, headers };
      if (body !== undefined) {
        headers["Content-Type"] = "application/json";
        options.body = JSON.stringify(body);
      }
      const response = await fetch(`/api/settings${path}${suffix}`, options);
      if (response.status === 401) {
        throw new Error("Clave de administración no válida; los datos se pueden consultar sin clave.");
      }
      let payload = {};
      try {
        payload = await response.json();
      } catch {
        payload = {};
      }
      if (!response.ok) {
        throw new Error(payload.detail || "No se pudieron guardar los ajustes.");
      }
      return payload;
    }

    function renderSettingsSummary() {
      const pending = settingsData.pending_reviews;
      const counts = settingsDraft ? {
        track_overrides: settingsDraft.track_overrides.length,
        artist_aliases: settingsDraft.artist_aliases.length
      } : settingsData.draft_rule_counts;
      document.getElementById("settings-summary").textContent =
        `${formatNumber(pending)} revisiones pendientes · ` +
        `${formatNumber(settingsData.pending_enrichment_reviews || 0)} metadatos por revisar · ` +
        `${formatNumber(counts.track_overrides)} correcciones · ` +
        `${formatNumber(counts.artist_aliases)} alias · reglas v${settingsData.active_version}`;
    }

    function renderSettingsRuleLists() {
      document.getElementById("settings-known-artists").innerHTML =
        settingsDraft.known_artists.map((artist, index) => `
          <div class="settings-rule-row" data-rule-list="known_artists">
            <label><span>Artista protegido</span><input class="settings-rule-input" data-field="value" value="${escapeHtml(artist)}"></label>
            <button type="button" class="icon-button subtle-button" aria-label="Eliminar artista protegido" data-settings-action="remove-rule" data-rule-list="known_artists" data-index="${index}">×</button>
          </div>
        `).join("") || '<p class="settings-empty">No hay artistas protegidos.</p>';

      document.getElementById("settings-alias-list").innerHTML =
        settingsDraft.artist_aliases.map((row, index) => `
          <div class="settings-rule-row settings-rule-row--two" data-rule-list="artist_aliases">
            <label><span>Alias</span><input class="settings-rule-input" data-field="alias" value="${escapeHtml(row.alias)}"></label>
            <label><span>Nombre canónico</span><input class="settings-rule-input" data-field="canonical" value="${escapeHtml(row.canonical)}"></label>
            <button type="button" class="icon-button subtle-button" aria-label="Eliminar alias" data-settings-action="remove-rule" data-rule-list="artist_aliases" data-index="${index}">×</button>
          </div>
        `).join("") || '<p class="settings-empty">No hay alias.</p>';

      document.getElementById("settings-artist-overrides").innerHTML =
        settingsDraft.artist_overrides.map((row, index) => `
          <div class="settings-rule-row settings-rule-row--two" data-rule-list="artist_overrides">
            <label><span>Artista crudo</span><input class="settings-rule-input" data-field="raw_artist" value="${escapeHtml(row.raw_artist)}"></label>
            <label><span>Artistas resultantes (separados por |)</span><input class="settings-rule-input" data-field="artists" value="${escapeHtml(row.artists.join(" | "))}"></label>
            <button type="button" class="icon-button subtle-button" aria-label="Eliminar separación exacta" data-settings-action="remove-rule" data-rule-list="artist_overrides" data-index="${index}">×</button>
          </div>
        `).join("") || '<p class="settings-empty">No hay separaciones exactas.</p>';

      document.getElementById("settings-title-noise").innerHTML =
        settingsDraft.title_noise.map((row, index) => `
          <div class="settings-rule-row settings-rule-row--two" data-rule-list="title_noise">
            <label><span>Tipo</span><select class="settings-rule-input" data-field="kind">
              ${["noise", "album_noise", "remix", "artist_title", "artist_separator", "featuring", "featuring_with", "producer", "artist_producer", "artist_noise"].map(kind => `<option value="${kind}" ${kind === row.kind ? "selected" : ""}>${kind}</option>`).join("")}
            </select></label>
            <label><span>Expresión regular</span><input class="settings-rule-input" data-field="pattern" value="${escapeHtml(row.pattern)}"></label>
            <button type="button" class="icon-button subtle-button" aria-label="Eliminar patrón" data-settings-action="remove-rule" data-rule-list="title_noise" data-index="${index}">×</button>
          </div>
        `).join("") || '<p class="settings-empty">No hay patrones.</p>';

      document.getElementById("settings-track-overrides").innerHTML =
        settingsDraft.track_overrides.map((row, index) => `
          <div class="settings-rule-row settings-track-rule" data-rule-list="track_overrides">
            <label><span>Artista crudo</span><input class="settings-rule-input" data-field="raw_artist" value="${escapeHtml(row.raw_artist)}"></label>
            <label><span>Título crudo</span><input class="settings-rule-input" data-field="raw_title" value="${escapeHtml(row.raw_title)}"></label>
            <label><span>Título y featuring (si aplica)</span><input class="settings-rule-input" data-field="title" value="${escapeHtml(row.title)}"></label>
            <label><span>Artistas principales (separados por |)</span><input class="settings-rule-input" data-field="artists" value="${escapeHtml(row.artists.join(" | "))}"></label>
            <label><span>Álbum normalizado (opcional)</span><input class="settings-rule-input" data-field="album" value="${escapeHtml(row.album || "")}"></label>
            <button type="button" class="icon-button subtle-button" aria-label="Eliminar corrección" data-settings-action="remove-rule" data-rule-list="track_overrides" data-index="${index}">×</button>
          </div>
        `).join("") || '<p class="settings-empty">No hay correcciones puntuales.</p>';
    }

    function reviewEditorMarkup(item) {
      const primary = item.artists.filter(artist => artist.role === "primary")
        .map(artist => artist.name).join(" | ");
      const featuring = item.artists.filter(artist => artist.role === "featuring")
        .map(artist => artist.name).join(" | ");
      return `
        <form class="settings-review-editor" data-review-form data-track-id="${item.track_id}">
          <label><span>Título limpio</span><input name="title" value="${escapeHtml(item.title)}" required></label>
          <label><span>Artistas principales (separados por |)</span><input name="primary" value="${escapeHtml(primary)}" required></label>
          <label><span>Featurings (separados por |)</span><input name="featuring" value="${escapeHtml(featuring)}"></label>
          <div class="settings-inline-actions">
            <button class="primary-button" type="submit">Guardar en borrador</button>
            <button class="secondary-button" type="button" data-settings-action="cancel-review-edit">Cancelar</button>
          </div>
          <p>La regla se aplicará a todas las reproducciones con estos mismos datos crudos.</p>
        </form>
      `;
    }

    function renderSettingsReviews() {
      const container = document.getElementById("settings-review-list");
      if (!settingsReviewItems.length) {
        container.innerHTML = '<p class="settings-empty">No hay resultados para este filtro.</p>';
      } else {
        container.innerHTML = settingsReviewItems.map(item => {
          const isAccepted = item.review_status === "accepted";
          const editing = settingsEditingReviewId === item.track_id;
          const credits = item.artists.map(artist =>
            `<span class="settings-credit" data-role="${escapeHtml(artist.role)}">${escapeHtml(artist.name)}${artist.role === "featuring" ? " · feat." : ""}</span>`
          ).join("");
          return `
            <article class="settings-review-card">
              <div class="settings-review-copy">
                <div class="settings-review-title">${escapeHtml(item.title)} <span>${formatNumber(item.play_count)} reproducciones</span></div>
                <div class="settings-review-raw">${escapeHtml(item.raw_artist)} · ${escapeHtml(item.raw_title)}</div>
                <div class="settings-credits">${credits || '<span class="settings-empty">Sin créditos normalizados</span>'}</div>
                <p class="settings-review-reason">${escapeHtml(item.review_reason)}</p>
                ${isAccepted ? `<p class="settings-accepted-note">Revisada: ${escapeHtml(item.review_note || "aceptada como está")}</p>` : ""}
              </div>
              <div class="settings-review-actions">
                <button class="secondary-button" type="button" data-settings-action="edit-review" data-track-id="${item.track_id}">Editar</button>
                ${isAccepted ? "" : `<button class="secondary-button" type="button" data-settings-action="accept-review" data-track-id="${item.track_id}">Aceptar</button>`}
              </div>
              ${editing ? reviewEditorMarkup(item) : ""}
            </article>
          `;
        }).join("");
      }
      const pager = document.getElementById("settings-review-pager");
      const page = Math.floor(settingsReviewOffset / 25) + 1;
      const pages = Math.max(1, Math.ceil(settingsReviewTotal / 25));
      pager.innerHTML = `
        <span>${formatNumber(settingsReviewTotal)} resultados · página ${page} de ${pages}</span>
        <div>
          <button class="secondary-button" type="button" data-settings-action="reviews-previous" ${settingsReviewOffset <= 0 ? "disabled" : ""}>Anterior</button>
          <button class="secondary-button" type="button" data-settings-action="reviews-next" ${settingsReviewOffset + 25 >= settingsReviewTotal ? "disabled" : ""}>Siguiente</button>
        </div>
      `;
    }

    async function loadSettingsReviews() {
      const params = new URLSearchParams({
        status: document.getElementById("settings-review-status").value,
        search: document.getElementById("settings-review-search").value.trim(),
        limit: "25",
        offset: String(settingsReviewOffset)
      });
      const result = await settingsFetch("/reviews", { query: params.toString() });
      settingsReviewItems = result.items;
      settingsReviewTotal = result.total;
      renderSettingsReviews();
    }

    function renderEnrichmentReviews() {
      const container = document.getElementById("settings-enrichment-review-list");
      if (!settingsEnrichmentReviewItems.length) {
        container.innerHTML = '<p class="settings-empty">No hay resultados para este filtro.</p>';
      } else {
        container.innerHTML = settingsEnrichmentReviewItems.map(item => {
          const candidates = Array.isArray(item.candidates) ? item.candidates : [];
          const candidateMarkup = candidates.map((candidate, index) => {
            const details = item.entity_type === "track"
              ? [
                Array.isArray(candidate.artist_credit) ? candidate.artist_credit.join(" · ") : "",
                Array.isArray(candidate.releases)
                  ? candidate.releases.map(release => release.name).filter(Boolean).join(" · ")
                  : ""
              ].filter(Boolean).join(" — ")
              : [
                candidate.area,
                candidate.artist_type,
                candidate.begin_year ? `Desde ${candidate.begin_year}` : "",
                candidate.disambiguation,
                Array.isArray(candidate.aliases) ? candidate.aliases.join(" · ") : ""
              ].filter(Boolean).join(" — ");
            const confidence = Number.isFinite(candidate.score)
              ? ` · puntuación ${candidate.score}`
              : "";
            return `
              <div class="settings-review-card">
                <div class="settings-review-copy">
                  <div class="settings-review-title">${escapeHtml(candidate.name || "Candidato sin nombre")}${confidence}</div>
                  <div class="settings-review-raw">MBID: ${escapeHtml(candidate.mbid || "no disponible")} · consulta ${escapeHtml(candidate.search_form || "artista")}</div>
                  <div class="settings-review-raw">${escapeHtml(details || "Sin metadatos adicionales")}</div>
                  ${candidate.title_exact === false || candidate.artists_exact === false
                    ? '<p class="settings-review-reason">El título o los artistas no coinciden exactamente; verifica antes de aceptar.</p>'
                    : ""}
                </div>
                ${item.status === "pending" ? `
                  <div class="settings-review-actions">
                    <button class="primary-button" type="button" data-settings-action="accept-enrichment" data-review-id="${item.id}" data-candidate-index="${index}">Usar coincidencia</button>
                  </div>
                ` : ""}
              </div>
            `;
          }).join("");
          const statusLabel = {
            pending: "Pendiente",
            accepted: "Aceptada",
            dismissed: "Descartada",
            no_match: "Sin coincidencias"
          }[item.status] || item.status;
          return `
            <article class="settings-review-card">
              <div class="settings-review-copy">
                <div class="settings-review-title">${escapeHtml(item.display_name)} <span>${item.entity_type === "track" ? "Canción" : "Artista"} · ${escapeHtml(statusLabel)}</span></div>
                <div class="settings-review-raw">${escapeHtml(item.reason)}</div>
                ${item.selected_mbid ? `<p class="settings-accepted-note">MBID seleccionado: ${escapeHtml(item.selected_mbid)}</p>` : ""}
                ${candidates.length ? `<div class="settings-review-list">${candidateMarkup}</div>` : ""}
              </div>
              ${item.status === "pending" && candidates.length ? `
                <div class="settings-review-actions">
                  <button class="secondary-button" type="button" data-settings-action="dismiss-enrichment" data-review-id="${item.id}">Descartar</button>
                </div>
              ` : ""}
            </article>
          `;
        }).join("");
      }
      const page = Math.floor(settingsEnrichmentReviewOffset / 25) + 1;
      const pages = Math.max(1, Math.ceil(settingsEnrichmentReviewTotal / 25));
      document.getElementById("settings-enrichment-review-pager").innerHTML = `
        <span>${formatNumber(settingsEnrichmentReviewTotal)} resultados · página ${page} de ${pages}</span>
        <div>
          <button class="secondary-button" type="button" data-settings-action="enrichment-previous" ${settingsEnrichmentReviewOffset <= 0 ? "disabled" : ""}>Anterior</button>
          <button class="secondary-button" type="button" data-settings-action="enrichment-next" ${settingsEnrichmentReviewOffset + 25 >= settingsEnrichmentReviewTotal ? "disabled" : ""}>Siguiente</button>
        </div>
      `;
    }

    async function loadSettingsEnrichmentReviews() {
      const params = new URLSearchParams({
        status: document.getElementById("settings-enrichment-status").value,
        search: document.getElementById("settings-enrichment-search").value.trim(),
        limit: "25",
        offset: String(settingsEnrichmentReviewOffset)
      });
      const result = await settingsFetch("/enrichment-reviews", { query: params.toString() });
      settingsEnrichmentReviewItems = result.items;
      settingsEnrichmentReviewTotal = result.total;
      renderEnrichmentReviews();
    }

    function renderSettingsTrackSearch() {
      const container = document.getElementById("settings-track-search-results");
      if (!settingsTrackSearchResults.length) {
        container.innerHTML = '<p class="settings-empty">Escribe parte del título o artista para buscar.</p>';
        return;
      }
      container.innerHTML = settingsTrackSearchResults.map((item, index) => `
        <article class="settings-search-result">
          <div>
            <strong>${escapeHtml(item.title)}</strong>
            <span>${escapeHtml(item.raw_artist)} · ${escapeHtml(item.raw_title)} · ${formatNumber(item.play_count)} reproducciones</span>
            <small>${item.artists.map(artist => escapeHtml(artist.name)).join(" · ")}</small>
          </div>
          <button class="secondary-button" type="button" data-settings-action="add-search-correction" data-index="${index}">Añadir corrección</button>
        </article>
      `).join("");
    }

    function renderSettings() {
      renderSettingsSummary();
      renderSettingsRuleLists();
      document.getElementById("settings-state").textContent = settingsDirty
        ? "Hay cambios sin guardar en este navegador."
        : `Borrador v${settingsData.draft_version} · activa v${settingsData.active_version}`;
      document.getElementById("settings-state").dataset.state = settingsDirty ? "draft" : "ready";
    }

    async function loadSettingsPanel() {
      setPanelBusy("panel-settings", true);
      try {
        settingsData = await settingsFetch();
        settingsDraft = cloneSettings(settingsData.draft_rules);
        settingsDirty = false;
        settingsEditingReviewId = null;
        clearSettingsPreview();
        renderSettings();
        await loadSettingsReviews();
        await loadSettingsEnrichmentReviews();
        const quality = await request("data-quality", new URLSearchParams());
        renderInsights({ quality });
        document.getElementById("settings-track-search-results").innerHTML =
          '<p class="settings-empty">Escribe parte del título o artista para buscar.</p>';
      } finally {
        setPanelBusy("panel-settings", false);
      }
    }

    async function loadDashboard({ refresh = false } = {}) {
      if (refresh) {
        apiClient.clearCache({ bypassPersistentCache: true });
      }
      const revision = ++dashboardRevision;
      showError("");
      document.body.classList.add("is-loading");
      let activeTab = "panel-summary";
      setLoadStatus("Cargando…", "Cargando datos", "loading");
      try {
        const params = rangeParams();
        const pageSize = Number(document.getElementById("rank-page-size").value);
        activeTab = settingsMode
          ? "panel-settings"
          : document.querySelector('.section-nav [role="tab"][aria-selected="true"]')
            ?.getAttribute("aria-controls") || "panel-summary";
        const view = getViewByPanelId(activeTab);
        if (activeTab === "panel-settings") {
          if (settingsDirty && settingsDraft) {
            await loadSettingsReviews();
            await loadSettingsEnrichmentReviews();
            renderSettingsSummary();
          } else {
            await view.load({ loadSettingsPanel });
          }
          view?.render({ renderSettings });
          apiClient.allowPersistentCache();
          if (revision !== dashboardRevision) return;
          setLoadStatus("Ajustes actualizados", "Configuración y revisiones actualizadas", "ready");
          document.body.classList.remove("is-loading");
          return;
        }
        setPanelBusy(activeTab, true);
        const snapshot = readDashboardSnapshot(activeTab, params, pageSize);
        if (snapshot) {
          try {
            renderSummary(snapshot.summary);
            if (view) {
              view.render({ renderTabData, data: snapshot.tabData, summary: snapshot.summary });
            } else {
              renderTabData(activeTab, snapshot.tabData, snapshot.summary);
            }
            document.body.classList.remove("is-loading");
            setLoadStatus(
              "Datos guardados · actualizando…",
              "Mostrando la última vista guardada mientras se actualizan los datos",
              "loading"
            );
          } catch (error) {
            console.warn("No se pudo restaurar la última vista guardada.", error);
            clearDashboardSnapshot();
          }
        }
        const tabDataPromise = (view?.load({ loadTabData, params, pageSize })
          ?? loadTabData(activeTab, params, pageSize))
          .then(data => ({ data }), error => ({ error }));
        const summaryPromise = tabDataPromise.then(result => {
          if (result.error) throw result.error;
          return result.data?.summary ?? request("summary", params);
        });
        const [summary, tabResult] = await Promise.all([
          summaryPromise,
          tabDataPromise
        ]);
        if (revision !== dashboardRevision) return;
        renderSummary(summary);
        if (tabResult.error) throw tabResult.error;
        if (view) view.render({ renderTabData, data: tabResult.data, summary });
        else renderTabData(activeTab, tabResult.data, summary);
        if (
          activeTab !== "panel-reports" &&
          summary.total_plays != null &&
          Number(summary.total_plays) === 0
        ) {
          showPanelEmpty(activeTab);
        }
        saveDashboardSnapshot(activeTab, params, pageSize, summary, tabResult.data);
        if (refresh) {
          dashboardHasStaleData = false;
          dashboardRevalidationFailed = false;
        }
        setLoadStatus(
          dashboardRevalidationFailed
            ? "Datos guardados"
            : dashboardHasStaleData
              ? "Datos guardados · actualizando…"
              : "Actualizado",
          dashboardRevalidationFailed
            ? "No se pudieron actualizar; siguen visibles los últimos datos guardados"
            : dashboardHasStaleData
              ? "Mostrando datos guardados mientras se revalidan"
              : "Datos actualizados",
          dashboardRevalidationFailed
            ? "error"
            : dashboardHasStaleData
              ? "loading"
              : "ready",
        );
        document.body.classList.remove("is-loading");
        setPanelBusy(activeTab, false);
        apiClient.allowPersistentCache();
        if (activeTab === "panel-reports") {
          loadReportTab({ refresh, bootstrap: tabResult.data });
        }
        scheduleDashboardPrefetch();
      } catch (error) {
        if (revision !== dashboardRevision) return;
        apiClient.allowPersistentCache();
        document.body.classList.remove("is-loading");
        setPanelBusy(activeTab, false);
        const message = error instanceof Error ? error.message : "No se pudieron cargar los datos.";
        showPanelError(activeTab, message);
        setLoadStatus("No actualizado", "No se pudieron actualizar los datos", "error");
      }
    }

    function scheduleDashboardPrefetch() {
      if (dashboardPrefetchScheduled) return;
      dashboardPrefetchScheduled = true;
      const prefetch = () => {
        for (const range of ["7d", "30d", "year", "all"]) {
          apiClient.prefetch(
            "bootstrap/summary",
            new URLSearchParams({
              range,
              by: document.getElementById("timeline-unit").value
            }),
          );
        }
        const params = rangeParams();
        apiClient.prefetch("bootstrap/habits", params);

        const historyParams = new URLSearchParams({ range: "all" });
        historyParams.set("period", document.getElementById("report-period").value);
        historyParams.set(
          "leader_period",
          document.getElementById("leader-period").value,
        );
        const year = document.getElementById("recap-year").value;
        if (year) historyParams.set("year", year);
        apiClient.prefetch("bootstrap/history", historyParams);

        for (const entity of ["artist", "track", "album"]) {
          const topParams = new URLSearchParams(params);
          topParams.set("entity", entity);
          topParams.set("metric", "plays");
          topParams.set("limit", "30");
          topParams.set("offset", "0");
          if (entity === "artist") topParams.set("role", "all");
          apiClient.prefetch("top", topParams);
        }
        const obsessionParams = new URLSearchParams({
          limit: "20",
          period: document.getElementById("obsession-period").value
        });
        apiClient.prefetch("obsessions", obsessionParams);
        apiClient.prefetch("new-artists", params);
        apiClient.prefetch("enrichment", params);
        apiClient.prefetch("collabs", new URLSearchParams({
          ...Object.fromEntries(params),
          limit: "20"
        }));
      };
      if ("requestIdleCallback" in window) {
        window.requestIdleCallback(prefetch, { timeout: 3000 });
      } else {
        window.setTimeout(prefetch, 1200);
      }
    }

    function prefetchPanel(panelId) {
      const params = rangeParams();
      if (panelId === "panel-summary") {
        const summaryParams = new URLSearchParams(params);
        summaryParams.set("by", document.getElementById("timeline-unit").value);
        apiClient.prefetch("bootstrap/summary", summaryParams);
      } else if (panelId === "panel-rhythm") {
        apiClient.prefetch("bootstrap/habits", params);
      } else if (panelId === "panel-reports") {
        const historyParams = new URLSearchParams({ range: "all" });
        historyParams.set("period", document.getElementById("report-period").value);
        historyParams.set("leader_period", document.getElementById("leader-period").value);
        const year = document.getElementById("recap-year").value;
        if (year) historyParams.set("year", year);
        apiClient.prefetch("bootstrap/history", historyParams);
      } else if (panelId === "panel-rankings") {
        for (const entity of ["artist", "track", "album"]) {
          const topParams = new URLSearchParams(params);
          topParams.set("entity", entity);
          topParams.set("metric", "plays");
          topParams.set("limit", "30");
          topParams.set("offset", "0");
          if (entity === "artist") topParams.set("role", "all");
          apiClient.prefetch("top", topParams);
        }
      } else if (panelId === "panel-explore") {
        apiClient.prefetch("new-artists", params);
        apiClient.prefetch("enrichment", params);
        apiClient.prefetch(
          "collabs",
          new URLSearchParams({ ...Object.fromEntries(params), limit: "20" }),
        );
      }
    }

    function settingsRows(listName, fields) {
      return [...document.querySelectorAll(`.settings-rule-row[data-rule-list="${listName}"]`)].map(row => {
        const values = {};
        for (const field of fields) {
          values[field] = row.querySelector(`[data-field="${field}"]`)?.value.trim() || "";
        }
        return values;
      });
    }

    function captureSettingsDraft() {
      const documentCopy = cloneSettings(settingsDraft);
      documentCopy.known_artists = settingsRows("known_artists", ["value"])
        .map(row => row.value);
      documentCopy.artist_aliases = settingsRows(
        "artist_aliases",
        ["alias", "canonical"]
      );
      documentCopy.artist_overrides = settingsRows(
        "artist_overrides",
        ["raw_artist", "artists"]
      ).map(row => ({
        raw_artist: row.raw_artist,
        artists: row.artists.split("|").map(value => value.trim()).filter(Boolean)
      }));
      documentCopy.track_overrides = settingsRows(
        "track_overrides",
        ["raw_artist", "raw_title", "title", "artists", "album"]
      ).map(row => ({
        raw_artist: row.raw_artist,
        raw_title: row.raw_title,
        title: row.title,
        artists: row.artists.split("|").map(value => value.trim()).filter(Boolean),
        album: row.album
      }));
      documentCopy.title_noise = settingsRows(
        "title_noise",
        ["kind", "pattern"]
      );
      return documentCopy;
    }

    function splitSettingsArtists(value) {
      return value.split("|").map(name => name.trim()).filter(Boolean);
    }

    function titleWithFeaturing(title, featuring) {
      const cleanTitle = title.trim();
      return featuring.length
        ? `${cleanTitle} (feat. ${featuring.join(", ")})`
        : cleanTitle;
    }

    function upsertTrackOverride(override) {
      settingsDraft = captureSettingsDraft();
      const key = value => String(value || "").trim().toLocaleLowerCase();
      const index = settingsDraft.track_overrides.findIndex(row =>
        key(row.raw_artist) === key(override.raw_artist)
        && key(row.raw_title) === key(override.raw_title)
      );
      if (index >= 0) settingsDraft.track_overrides[index] = override;
      else settingsDraft.track_overrides.push(override);
      markSettingsDirty();
      renderSettingsRuleLists();
    }

    async function saveSettingsDraft() {
      const rules = captureSettingsDraft();
      const result = await settingsFetch("/rules/draft", {
        method: "PUT",
        body: { draft_version: settingsData.draft_version, rules }
      });
      settingsData.draft_version = result.draft_version;
      settingsData.draft_rules = rules;
      settingsData.draft_rule_counts = {
        known_artists: rules.known_artists.length,
        artist_overrides: rules.artist_overrides.length,
        track_overrides: rules.track_overrides.length,
        artist_aliases: rules.artist_aliases.length,
        title_noise: rules.title_noise.length
      };
      settingsDraft = cloneSettings(rules);
      settingsDirty = false;
      clearSettingsPreview();
      renderSettings();
      setSettingsStatus(`Borrador v${settingsData.draft_version} guardado. Aún no afecta las estadísticas.`, "draft");
    }

    function renderSettingsPreview(result) {
      const container = document.getElementById("settings-preview-result");
      const examples = result.examples.length
        ? `<div class="settings-preview-examples"><h4>Ejemplos de cambios</h4>${result.examples.slice(0, 8).map(example => `
            <div class="settings-preview-example">
              <strong>${escapeHtml(example.raw_artist)} · ${escapeHtml(example.raw_title)}</strong>
              <span>${escapeHtml(example.before.title)} → ${escapeHtml(example.after.title)}</span>
              <small>${escapeHtml(example.before.artists.map(artist => artist.name).join(" · ") || "Sin artista")} → ${escapeHtml(example.after.artists.map(artist => artist.name).join(" · ") || "Sin artista")}</small>
            </div>
          `).join("")}</div>`
        : '<p class="settings-empty">No se detectan cambios en las pistas existentes.</p>';
      container.innerHTML = `
        <div class="panel-header"><div><h3>Vista previa del borrador</h3><p>${formatNumber(result.total_tracks)} canciones revisadas</p></div><span class="settings-preview-badge">Borrador v${result.draft_version}</span></div>
        <div class="settings-preview-stats">
          <div><strong>${formatNumber(result.changed_tracks)}</strong><span>canciones que cambiarían</span></div>
          <div><strong>${formatNumber(result.pending_reviews)}</strong><span>pendientes después de aplicar</span></div>
          <div><strong>${formatNumber(result.unique_artists)}</strong><span>artistas normalizados</span></div>
        </div>
        ${examples}
        <p class="settings-warning">Aplicar reconstruirá los créditos normalizados del historial. Los datos crudos de artista y título no se modifican.</p>
      `;
      container.hidden = false;
      document.getElementById("settings-apply").disabled = false;
    }

    async function previewSettings() {
      if (settingsDirty) await saveSettingsDraft();
      const result = await settingsFetch("/preview", { method: "POST", body: {} });
      settingsPreview = result;
      renderSettingsPreview(result);
      setSettingsStatus(`Vista previa lista: ${formatNumber(result.changed_tracks)} canciones cambiarían.`, "draft");
    }

    async function applySettings() {
      if (!settingsPreview) return;
      const confirmed = window.confirm(
        `Aplicar estas reglas a ${formatNumber(settingsPreview.total_tracks)} canciones?`
      );
      if (!confirmed) return;
      const result = await settingsFetch("/apply", {
        method: "POST",
        body: {
          draft_version: settingsPreview.draft_version,
          preview_token: settingsPreview.preview_token
        }
      });
      apiClient.clearCache({ clearPersistentCache: true });
      clearDashboardSnapshot();
      await loadSettingsPanel();
      setSettingsStatus(
        `Reglas aplicadas (v${result.active_version}); ${formatNumber(result.changed_tracks)} canciones actualizadas.`,
        "ready"
      );
    }

    async function acceptReview(trackId) {
      if (!window.confirm("¿Marcar esta revisión como correcta y dejar de mostrarla como pendiente?")) {
        return;
      }
      await settingsFetch(`/reviews/${trackId}/accept`, {
        method: "POST",
        body: { note: "" }
      });
      settingsEditingReviewId = null;
      const current = await settingsFetch();
      settingsData.pending_reviews = current.pending_reviews;
      renderSettingsSummary();
      await loadSettingsReviews();
      setSettingsStatus("Revisión marcada como aceptada.", "ready");
    }

    async function resolveEnrichmentReview(reviewId, action, candidateIndex) {
      if (action === "accept" && !window.confirm(
        "¿Guardar este MBID como la coincidencia elegida? Los detalles se completan al reanudar el enriquecimiento."
      )) {
        return;
      }
      await settingsFetch(`/enrichment-reviews/${reviewId}/resolve`, {
        method: "POST",
        body: action === "accept"
          ? { action, candidate_index: candidateIndex }
          : { action }
      });
      const current = await settingsFetch();
      settingsData.pending_enrichment_reviews = current.pending_enrichment_reviews;
      renderSettingsSummary();
      await loadSettingsEnrichmentReviews();
      setSettingsStatus(
        action === "accept" ? "Coincidencia MusicBrainz aplicada." : "Coincidencia descartada.",
        "ready"
      );
    }

    function addSearchResultCorrection(index) {
      const item = settingsTrackSearchResults[index];
      if (!item) return;
      const primary = item.artists.filter(artist => artist.role === "primary")
        .map(artist => artist.name);
      const featuring = item.artists.filter(artist => artist.role === "featuring")
        .map(artist => artist.name);
      upsertTrackOverride({
        raw_artist: item.raw_artist,
        raw_title: item.raw_title,
        title: titleWithFeaturing(item.title, featuring),
        artists: primary.length ? primary : [item.raw_artist]
      });
      document.querySelector('[data-settings-view="corrections"]').click();
      document.getElementById("settings-track-overrides").scrollIntoView({
        behavior: "smooth",
        block: "start"
      });
      setSettingsStatus("Corrección añadida al borrador. Puedes editarla antes de guardar.", "draft");
    }

    function addRule(list, value) {
      settingsDraft = captureSettingsDraft();
      settingsDraft[list].push(value);
      markSettingsDirty();
      renderSettingsRuleLists();
    }

    function switchSettingsView(name) {
      document.querySelectorAll("[data-settings-view]").forEach(button => {
        const selected = button.dataset.settingsView === name;
        button.setAttribute("aria-selected", String(selected));
        button.tabIndex = selected ? 0 : -1;
      });
      document.querySelectorAll("[data-settings-panel]").forEach(panel => {
        panel.hidden = panel.dataset.settingsPanel !== name;
      });
    }

    function downloadSettings() {
      const payload = {
ed_at: new Date().toISOString(),
        active_version: settingsData.active_version,
        draft_version: settingsData.draft_version,
        active_rules: settingsData.active_rules,
        draft_rules: captureSettingsDraft()
      };
      const blob = new Blob([JSON.stringify(payload, null, 2)], {
        type: "application/json"
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "mss-normalization-rules.json";
      link.click();
      URL.revokeObjectURL(url);
    }

    async function runSettingsAction(button) {
      const action = button.dataset.settingsAction;
      const index = Number(button.dataset.index);
      const trackId = Number(button.dataset.trackId);
      const enrichmentReviewId = Number(button.dataset.reviewId);
      if (action === "add-known-artist") {
        addRule("known_artists", "");
      } else if (action === "add-alias") {
        addRule("artist_aliases", { alias: "", canonical: "" });
      } else if (action === "add-artist-override") {
        addRule("artist_overrides", { raw_artist: "", artists: [] });
      } else if (action === "add-title-noise") {
        addRule("title_noise", { kind: "noise", pattern: "" });
      } else if (action === "add-track-override") {
        addRule("track_overrides", {
          raw_artist: "",
          raw_title: "",
          title: "",
          artists: [],
          album: ""
        });
        document.getElementById("settings-track-overrides").scrollIntoView({
          behavior: "smooth",
          block: "start"
        });
      } else if (action === "remove-rule") {
        settingsDraft = captureSettingsDraft();
        settingsDraft[button.dataset.ruleList].splice(index, 1);
        markSettingsDirty();
        renderSettingsRuleLists();
      } else if (action === "edit-review") {
        settingsEditingReviewId = settingsEditingReviewId === trackId ? null : trackId;
        renderSettingsReviews();
      } else if (action === "cancel-review-edit") {
        settingsEditingReviewId = null;
        renderSettingsReviews();
      } else if (action === "accept-review") {
        await acceptReview(trackId);
      } else if (action === "reviews-previous") {
        settingsReviewOffset = Math.max(0, settingsReviewOffset - 25);
        await loadSettingsReviews();
      } else if (action === "reviews-next") {
        settingsReviewOffset += 25;
        await loadSettingsReviews();
      } else if (action === "accept-enrichment") {
        await resolveEnrichmentReview(
          enrichmentReviewId,
          "accept",
          Number(button.dataset.candidateIndex)
        );
      } else if (action === "dismiss-enrichment") {
        await resolveEnrichmentReview(enrichmentReviewId, "dismiss");
      } else if (action === "enrichment-previous") {
        settingsEnrichmentReviewOffset = Math.max(0, settingsEnrichmentReviewOffset - 25);
        await loadSettingsEnrichmentReviews();
      } else if (action === "enrichment-next") {
        settingsEnrichmentReviewOffset += 25;
        await loadSettingsEnrichmentReviews();
      } else if (action === "add-search-correction") {
        addSearchResultCorrection(index);
      }
    }

    function submitReviewEdit(form) {
      const item = settingsReviewItems.find(
        review => review.track_id === Number(form.dataset.trackId)
      );
      if (!item) return;
      const primary = splitSettingsArtists(form.elements.primary.value);
      const featuring = splitSettingsArtists(form.elements.featuring.value);
      const title = form.elements.title.value.trim();
      if (!primary.length || !title) {
        setSettingsStatus("Indica un título y al menos un artista principal.", "error");
        return;
      }
      upsertTrackOverride({
        raw_artist: item.raw_artist,
        raw_title: item.raw_title,
        title: titleWithFeaturing(title, featuring),
        artists: primary
      });
      settingsEditingReviewId = null;
      renderSettingsReviews();
      setSettingsStatus("Corrección añadida al borrador. Guárdalo y previsualiza para aplicarla.", "draft");
    }

    async function searchSettingsTracks(term) {
      const query = new URLSearchParams({
        search: term,
        limit: "25",
        offset: "0"
      });
      const result = await settingsFetch("/tracks", { query: query.toString() });
      settingsTrackSearchResults = result.items;
      renderSettingsTrackSearch();
    }

    async function loadReportTab({ refresh = false, bootstrap } = {}) {
      const revision = ++reportRevision;
      const period = bootstrap?.report?.period
        || document.getElementById("report-period").value;
      document.body.classList.add("is-loading");
      setPanelBusy("panel-reports", true);
      showError("");
      document.getElementById("report-history-count").textContent = "Cargando informes…";
      const allParams = new URLSearchParams({ range: "all" });
      const reportParams = new URLSearchParams({
        period,
        limit: String(reportHistoryPageSize),
        offset: "0"
      });
      try {
        let yearRecap;
        let overall;
        let history;
        let year;
        let currentYear;
        let yearHighlights;
        if (bootstrap?.report) {
          yearRecap = bootstrap.recap;
          overall = bootstrap.overallSummary;
          history = bootstrap.report.history;
          yearHighlights = bootstrap.yearHighlights;
          year = updateYearSelect(
            "recap-year",
            yearRecap.map(item => String(item.year)),
            { preferCurrent: true },
          );
          currentYear = bootstrap.report.currentYearSummary;
        } else {
          [yearRecap, overall, history] = await Promise.all([
            request("recap", allParams, { refresh }),
            request("summary", allParams, { refresh }),
            request("report-history", reportParams, { refresh })
          ]);
          const years = [...new Set(yearRecap.map(item => String(item.year)))];
          year = updateYearSelect("recap-year", years, { preferCurrent: true });
          [currentYear, yearHighlights] = await Promise.all([
            request("summary", yearRangeParams(year), { refresh }),
            request("yearly-highlights", yearRangeParams(year), { refresh })
          ]);
        }
        if (revision !== reportRevision) return;
        renderOverallSummary(overall);
        renderCurrentYearRecap(currentYear, year, yearHighlights);
        renderAnnualRecapHighlights(yearHighlights, year);
        renderYearRecap(yearRecap);
        void loadAnnualRankingPage(year);
        tablePageOffsets.set("report-history-table", 0);
        reportHistoryRows = history;
        reportHistoryPeriod = period;
        reportHistoryHasMore = history.length === reportHistoryPageSize;
        renderReportHistory(reportHistoryRows, period, reportHistoryHasMore);
        document.body.classList.remove("is-loading");
        setPanelBusy("panel-reports", false);
        showError("");
      } catch (error) {
        if (revision !== reportRevision) return;
        document.body.classList.remove("is-loading");
        setPanelBusy("panel-reports", false);
        const message = error instanceof Error ? error.message : "No se pudieron cargar los informes.";
        showPanelError("panel-reports", message, () => loadReportTab({ refresh: true }));
      }
    }

    function activateTab(button, { focus = false, load = true, updateHash = true } = {}) {
      leaveEntityProfilePage();
      settingsMode = false;
      document.body.classList.remove("settings-mode");
      const buttons = [...document.querySelectorAll('.section-nav [role="tab"]')];
      document.querySelectorAll(".tab-panel").forEach(panel => {
        panel.setAttribute("aria-busy", "false");
      });
      for (const item of buttons) {
        const selected = item === button;
        item.setAttribute("aria-selected", String(selected));
        item.tabIndex = selected ? 0 : -1;
        document.getElementById(item.getAttribute("aria-controls")).hidden = !selected;
      }
      const panel = document.getElementById(button.getAttribute("aria-controls"));
      const view = getViewByPanelId(panel.id);
      document.getElementById("panel-settings").hidden = true;
      document.getElementById("appbar").hidden = false;
      const scope = view?.scope || panel.dataset.scope || "filtered";
      document.body.dataset.scope = scope;
      const scopeBadge = document.getElementById("scope-badge");
      document.querySelector(".filters").classList.toggle("is-all-scope", scope === "all");
      scopeBadge.textContent = scope === "all"
        ? "Todo el historial"
        : "Sigue el filtro seleccionado";
      panel.classList.remove("active");
      requestAnimationFrame(() => {
        panel.classList.add("active");
        for (const chart of charts.values()) chart.resize();
      });
      dashboardState.activeTabId = button.id;
      const tabKey = button.id.replace("tab-", "");
      if (updateHash && location.hash !== `#${tabKey}`) {
        history.replaceState(null, "", `#${tabKey}`);
      }
      lastHandledLocation = location.href;
      if (focus) button.focus({ preventScroll: true });
      if (load) loadDashboard();
    }

    function openSettings({ load = true, updateHash = true } = {}) {
      leaveEntityProfilePage();
      if (!settingsMode) {
        settingsReturnHash = parseProfileHash(location.hash) ? location.hash : null;
        settingsReturnTab = document.querySelector('.section-nav [role="tab"][aria-selected="true"]')?.id
          || "tab-summary";
      }
      settingsMode = true;
      document.body.classList.add("settings-mode");
      document.querySelectorAll(".tab-panel").forEach(panel => {
        panel.hidden = true;
        panel.classList.remove("active");
      });
      const settingsPanel = document.getElementById("panel-settings");
      settingsPanel.hidden = false;
      settingsPanel.classList.add("active");
      document.getElementById("appbar").hidden = true;
      document.getElementById("settings-back").focus({ preventScroll: true });
      if (updateHash && location.hash !== "#settings") {
        history.pushState(null, "", "#settings");
      }
      lastHandledLocation = location.href;
      document.getElementById("settings-achievement-notifications").checked =
        localStorage.getItem("mss-achievement-notifications") !== "off";
      void loadAchievementSettings();
      if (load) loadDashboard();
    }

    function closeSettings({ load = true, updateHash = true } = {}) {
      if (settingsReturnHash && parseProfileHash(settingsReturnHash)) {
        settingsReturnHash = null;
        if (updateHash) {
          history.back();
        } else {
          history.replaceState(null, "", "#summary");
          lastHandledLocation = "";
          handleLocationChange();
        }
        return;
      }
      settingsReturnHash = null;
      const target = document.getElementById(settingsReturnTab)
        || document.getElementById("tab-summary");
      activateTab(target, { load, focus: false });
      if (updateHash && location.hash !== `#${target.id.replace("tab-", "")}`) {
        history.replaceState(null, "", `#${target.id.replace("tab-", "")}`);
      }
      lastHandledLocation = location.href;
    }

    document.getElementById("settings-admin-key").addEventListener("input", event => {
      settingsAdminKey = event.currentTarget.value.trim();
    });
    document.getElementById("settings-achievement-notifications").addEventListener(
      "change",
      event => {
        localStorage.setItem(
          "mss-achievement-notifications",
          event.currentTarget.checked ? "on" : "off",
        );
      },
    );
    document.getElementById("settings-achievements-recalculate").addEventListener(
      "click",
      () => void recalculateAchievements(),
    );
    document.getElementById("refresh-button").addEventListener("click", () => {
      if (activeEntityProfile) {
        void renderEntityProfile(activeEntityProfile, {
          focus: false,
          refresh: true,
          rangeIsSynced: true,
        });
        return;
      }
      resetTablePages();
      loadDashboard({ refresh: true });
    });
    document.getElementById("settings-button").addEventListener("click", () => openSettings());
    document.getElementById("settings-back").addEventListener("click", () => closeSettings());
    document.getElementById("now-playing-popover").addEventListener("keydown", event => {
      if (event.key === "Escape") {
        event.currentTarget.open = false;
        document.getElementById("now-playing-pill").focus({ preventScroll: true });
      }
    });
    document.addEventListener("pointerdown", event => {
      const popover = document.getElementById("now-playing-popover");
      if (popover.open && !popover.contains(event.target)) popover.open = false;
    });
    document.getElementById("settings-export").addEventListener("click", () => {
      try {
        downloadSettings();
      } catch (error) {
        setSettingsStatus(error instanceof Error ? error.message : "No se pudieron exportar las reglas.", "error");
      }
    });
    document.getElementById("settings-save-draft").addEventListener("click", async () => {
      try {
        await saveSettingsDraft();
      } catch (error) {
        setSettingsStatus(error instanceof Error ? error.message : "No se pudo guardar el borrador.", "error");
      }
    });
    document.getElementById("settings-preview").addEventListener("click", async () => {
      try {
        await previewSettings();
      } catch (error) {
        setSettingsStatus(error instanceof Error ? error.message : "No se pudo preparar la vista previa.", "error");
      }
    });
    document.getElementById("settings-apply").addEventListener("click", async () => {
      try {
        await applySettings();
      } catch (error) {
        setSettingsStatus(error instanceof Error ? error.message : "No se pudieron aplicar las reglas.", "error");
      }
    });
    document.querySelectorAll("[data-settings-view]").forEach(button => {
      button.addEventListener("click", () => switchSettingsView(button.dataset.settingsView));
      button.addEventListener("keydown", event => {
        const tabs = [...document.querySelectorAll("[data-settings-view]")];
        const current = tabs.indexOf(button);
        const next = event.key === "ArrowRight" || event.key === "ArrowDown"
          ? (current + 1) % tabs.length
          : event.key === "ArrowLeft" || event.key === "ArrowUp"
            ? (current - 1 + tabs.length) % tabs.length
            : event.key === "Home"
              ? 0
              : event.key === "End"
                ? tabs.length - 1
                : -1;
        if (next < 0) return;
        event.preventDefault();
        tabs[next].focus();
        switchSettingsView(tabs[next].dataset.settingsView);
      });
    });
    document.getElementById("settings-enrichment-status").addEventListener("change", () => {
      settingsEnrichmentReviewOffset = 0;
      loadSettingsEnrichmentReviews().catch(error => {
        setSettingsStatus(error instanceof Error ? error.message : "No se pudieron cargar las revisiones de metadatos.", "error");
      });
    });
    document.getElementById("panel-settings").addEventListener("click", async event => {
      const button = event.target.closest("[data-settings-action]");
      if (!button || button.disabled) return;
      try {
        await runSettingsAction(button);
      } catch (error) {
        setSettingsStatus(error instanceof Error ? error.message : "No se pudo completar la acción.", "error");
      }
    });
    document.getElementById("panel-settings").addEventListener("input", event => {
      const target = event.target;
      if (target.closest(".settings-rule-row")) {
        markSettingsDirty();
        return;
      }
      if (target.id === "settings-track-search") {
        clearTimeout(settingsTrackSearchTimer);
        const term = target.value.trim();
        settingsTrackSearchTimer = setTimeout(() => {
          if (term.length < 2) {
            settingsTrackSearchResults = [];
            renderSettingsTrackSearch();
            return;
          }
          searchSettingsTracks(term).catch(error => {
            setSettingsStatus(error instanceof Error ? error.message : "No se pudieron buscar canciones.", "error");
          });
        }, 250);
      } else if (target.id === "settings-review-search") {
        clearTimeout(settingsReviewSearchTimer);
        settingsReviewSearchTimer = setTimeout(() => {
          settingsReviewOffset = 0;
          loadSettingsReviews().catch(error => {
            setSettingsStatus(error instanceof Error ? error.message : "No se pudieron buscar revisiones.", "error");
          });
        }, 250);
      } else if (target.id === "settings-enrichment-search") {
        clearTimeout(settingsReviewSearchTimer);
        settingsReviewSearchTimer = setTimeout(() => {
          settingsEnrichmentReviewOffset = 0;
          loadSettingsEnrichmentReviews().catch(error => {
            setSettingsStatus(error instanceof Error ? error.message : "No se pudieron buscar metadatos.", "error");
          });
        }, 250);
      }
    });
    document.getElementById("settings-review-status").addEventListener("change", () => {
      settingsReviewOffset = 0;
      loadSettingsReviews().catch(error => {
        setSettingsStatus(error instanceof Error ? error.message : "No se pudieron cargar las revisiones.", "error");
      });
    });
    document.getElementById("panel-settings").addEventListener("change", event => {
      if (event.target.closest(".settings-rule-row")) markSettingsDirty();
    });
    document.getElementById("panel-settings").addEventListener("submit", event => {
      const form = event.target.closest("[data-review-form]");
      if (!form) return;
      event.preventDefault();
      submitReviewEdit(form);
    });
    window.addEventListener("beforeunload", event => {
      if (!settingsDirty) return;
      event.preventDefault();
      event.returnValue = "";
    });
    document.getElementById("theme-button").addEventListener("click", () => {
      setTheme(themeName() === "dark" ? "light" : "dark");
      if (lastRenderedTab) renderTabData(lastRenderedTab.tabId, lastRenderedTab.data, lastRenderedTab.summary);
      requestAnimationFrame(() => {
        for (const chart of charts.values()) chart.resize();
      });
    });
    document.getElementById("profile-back").addEventListener("click", () => {
      if (history.state?.mssProfileRoute && history.state.canGoBack) {
        history.back();
        return;
      }
      goToProfileDashboard();
    });
    document.getElementById("profile-home").addEventListener("click", goToProfileDashboard);
    document.getElementById("profile-range-select").addEventListener("change", event => {
      const range = event.currentTarget.value;
      if (range === "custom") {
        document.getElementById("profile-custom-range").hidden = false;
        setProfileFeedback("Selecciona las dos fechas y pulsa Aplicar.");
        document.getElementById("profile-from-date").focus();
        return;
      }
      if (activeEntityProfile && range) {
        setProfileRange(activeEntityProfile, { range });
      }
    });
    document.getElementById("profile-apply-dates").addEventListener("click", () => {
      const from = document.getElementById("profile-from-date").value;
      const to = document.getElementById("profile-to-date").value;
      if (!from || !to || from > to) {
        setProfileFeedback("Selecciona una fecha inicial y final válidas.", { error: true });
        return;
      }
      if (activeEntityProfile) {
        setProfileRange(activeEntityProfile, { from, to });
      }
    });
    document.getElementById("entity-profile-page").addEventListener("click", event => {
      const retryButton = event.target.closest('[data-profile-action="retry"]');
      if (retryButton && activeEntityProfile) {
        void renderEntityProfile(activeEntityProfile, {
          focus: false,
          refresh: true,
          rangeIsSynced: true,
        });
      }
    });
    for (const [button, profile, field] of [
      [nowPlayingTrack, "track", "track"],
      [nowPlayingArtist, "artist", "artist"],
      [nowPlayingAlbum, "album", "album"],
      [document.getElementById("now-playing-pill-track"), "track", "track"],
      [document.getElementById("now-playing-pill-artist"), "artist", "artist"],
      [document.getElementById("now-playing-pill-album"), "album", "album"]
    ]) {
      button.addEventListener("click", () => openNowPlayingProfile(profile, field));
    }
    document.getElementById("range-select").addEventListener("change", () => {
      document.getElementById("from-date").value = "";
      document.getElementById("to-date").value = "";
      document.getElementById("from-date").removeAttribute("max");
      document.getElementById("to-date").removeAttribute("min");
      filterFeedback.textContent = "Los filtros se actualizan automáticamente.";
      Object.assign(rankOffsets, { artist: 0, track: 0, album: 0 });
      resetTablePages();
      document.querySelectorAll(".period-chip").forEach(chip => {
        chip.setAttribute(
          "aria-pressed",
          String(chip.dataset.range === document.getElementById("range-select").value),
        );
      });
      loadDashboard();
    });
    for (const chip of document.querySelectorAll(".period-chip")) {
      chip.addEventListener("click", () => {
        document.querySelectorAll(".period-chip").forEach(item => {
          item.setAttribute("aria-pressed", String(item === chip));
        });
        document.getElementById("range-select").value = chip.dataset.range;
        document.getElementById("range-select").dispatchEvent(new Event("change"));
      });
      chip.addEventListener("pointerenter", () => {
        const params = new URLSearchParams({
          range: chip.dataset.range,
          by: document.getElementById("timeline-unit").value
        });
        apiClient.prefetch("bootstrap/summary", params);
      }, { once: true });
    }
    for (const tab of document.querySelectorAll('.section-nav [role="tab"]')) {
      tab.addEventListener(
        "pointerenter",
        () => prefetchPanel(tab.getAttribute("aria-controls")),
        { once: true },
      );
    }
    const fromDate = document.getElementById("from-date");
    const toDate = document.getElementById("to-date");
    const customRange = document.getElementById("custom-range");
    customRange.addEventListener("keydown", event => {
      if (event.key !== "Escape" || !customRange.open) return;
      event.preventDefault();
      customRange.open = false;
      customRange.querySelector("summary").focus({ preventScroll: true });
    });
    document.addEventListener("pointerdown", event => {
      if (customRange.open && !customRange.contains(event.target)) customRange.open = false;
    });
    function updateCustomRange() {
      const from = fromDate.value;
      const to = toDate.value;
      document.getElementById("range-select").value = "all";
      if (from && to && from > to) {
        filterFeedback.textContent = "La fecha inicial debe ser anterior o igual a la fecha final.";
        return;
      }
      if (!from || !to) {
        filterFeedback.textContent = "Selecciona ambas fechas para aplicar el periodo personalizado.";
        return;
      }
      fromDate.max = to;
      toDate.min = from;
      filterFeedback.textContent = "Periodo personalizado actualizado.";
      Object.assign(rankOffsets, { artist: 0, track: 0, album: 0 });
      resetTablePages();
      document.querySelectorAll(".period-chip").forEach(chip => {
        chip.setAttribute("aria-pressed", "false");
      });
      loadDashboard();
    }
    fromDate.addEventListener("change", () => {
      if (fromDate.value) toDate.min = fromDate.value;
      if (toDate.value && fromDate.value && toDate.value < fromDate.value) {
        filterFeedback.textContent = "La fecha final no puede ser anterior a la inicial.";
        return;
      }
      updateCustomRange();
    });
    toDate.addEventListener("change", () => {
      if (toDate.value) fromDate.max = toDate.value;
      if (fromDate.value && toDate.value && toDate.value < fromDate.value) {
        filterFeedback.textContent = "La fecha final no puede ser anterior a la inicial.";
        return;
      }
      updateCustomRange();
    });
    document.getElementById("clear-date-filter").addEventListener("click", () => {
      fromDate.value = "";
      toDate.value = "";
      fromDate.removeAttribute("max");
      toDate.removeAttribute("min");
      document.getElementById("range-select").value = "all";
      filterFeedback.textContent = "Mostrando el historial completo.";
      Object.assign(rankOffsets, { artist: 0, track: 0, album: 0 });
      resetTablePages();
      document.querySelectorAll(".period-chip").forEach(chip => {
        chip.setAttribute("aria-pressed", String(chip.dataset.range === "all"));
      });
      loadDashboard();
    });
    for (const id of ["timeline-unit", "timeline-metric", "artist-metric", "artist-role", "track-metric", "album-metric"]) {
      document.getElementById(id).addEventListener("change", () => {
        if (id === "artist-metric" || id === "artist-role") rankOffsets.artist = 0;
        if (id === "track-metric") rankOffsets.track = 0;
        if (id === "album-metric") rankOffsets.album = 0;
        loadDashboard();
      });
    }
    document.getElementById("artist-search").addEventListener("input", () => {
      window.clearTimeout(artistSearchTimer);
      rankOffsets.artist = 0;
      artistSearchTimer = window.setTimeout(() => loadDashboard(), 250);
    });
    document.getElementById("rank-page-size").addEventListener("change", () => {
      Object.assign(rankOffsets, { artist: 0, track: 0, album: 0 });
      loadDashboard();
    });
    document.getElementById("leader-period").addEventListener("change", () => loadDashboard());
    document.getElementById("obsession-period").addEventListener("change", () => loadDashboard());
    document.getElementById("calendar-year").addEventListener("change", () => {
      if (lastRenderedTab?.tabId === "panel-rhythm") {
        renderCalendar(lastRenderedTab.data.calendar);
      }
    });
    document.getElementById("report-period").addEventListener("change", () => {
      tablePageOffsets.set("report-history-table", 0);
      loadReportTab();
    });
    document.getElementById("recap-year").addEventListener("change", () => loadReportTab());
    const annualRankingTabList = document.getElementById("annual-ranking-tabs");
    attachRovingTabNavigation(annualRankingTabList, activateAnnualRankingTab);
    document.getElementById("annual-ranking-previous").addEventListener("click", () => {
      void loadAnnualRankingPage(
        document.getElementById("recap-year").value,
        Math.max(0, annualRankingOffset - annualRankingPageSize),
      );
    });
    document.getElementById("annual-ranking-next").addEventListener("click", () => {
      void loadAnnualRankingPage(
        document.getElementById("recap-year").value,
        annualRankingOffset + annualRankingPageSize,
      );
    });
    document.getElementById("annual-ranking-retry").addEventListener("click", () => {
      void loadAnnualRankingPage(
        document.getElementById("recap-year").value,
        annualRankingOffset,
      );
    });
    document.getElementById("retry-load").addEventListener("click", () => loadDashboard({ refresh: true }));
    document.getElementById("share-recap").addEventListener("click", async () => {
      const title = document.getElementById("current-year-title").textContent;
      const lines = [...document.querySelectorAll("#current-year-summary .stat-card")]
        .map(card => `${card.querySelector("span").textContent}: ${card.querySelector("strong").textContent}`);
      for (const panel of document.querySelectorAll("#annual-recap-highlights .annual-recap-panel")) {
        const heading = panel.querySelector("h3")?.textContent;
        const rows = [...panel.querySelectorAll(".annual-recap-row")]
          .slice(0, 3)
          .map(row => row.textContent.trim());
        if (heading && rows.length) lines.push(`${heading}: ${rows.join("; ")}`);
      }
      const text = `${title}\n${lines.join("\n")}`;
      try {
        if (navigator.share) {
          await navigator.share({ title, text });
        } else if (navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(text);
          filterFeedback.textContent = "Recap copiado para compartir.";
        } else {
          throw new Error("Este navegador no permite compartir ni copiar el recap.");
        }
      } catch (error) {
        if (error instanceof Error && error.name === "AbortError") return;
        showError(error instanceof Error ? error.message : "No se pudo compartir el recap.");
      }
    });
    const tabButtons = attachRovingTabNavigation(
      document.querySelector(".section-nav"),
      (button, options) => activateTab(button, options)
    );
    const rankingTabButtons = [...document.querySelectorAll('.rank-tabs [role="tab"]')];
    function activateRankingTab(button, { focus = false } = {}) {
      for (const item of rankingTabButtons) {
        const selected = item === button;
        item.setAttribute("aria-selected", String(selected));
        item.tabIndex = selected ? 0 : -1;
        document.getElementById(item.getAttribute("aria-controls")).hidden = !selected;
      }
      if (focus) button.focus({ preventScroll: true });
    }
    for (const button of rankingTabButtons) {
      button.addEventListener("click", () => activateRankingTab(button));
      button.addEventListener("keydown", event => {
        const index = rankingTabButtons.indexOf(button);
        let nextIndex = index;
        if (event.key === "ArrowRight") nextIndex = (index + 1) % rankingTabButtons.length;
        else if (event.key === "ArrowLeft") nextIndex = (index - 1 + rankingTabButtons.length) % rankingTabButtons.length;
        else if (event.key === "Home") nextIndex = 0;
        else if (event.key === "End") nextIndex = rankingTabButtons.length - 1;
        else return;
        event.preventDefault();
        activateRankingTab(rankingTabButtons[nextIndex], { focus: true });
      });
    }
    document.querySelectorAll(".summary-more-link").forEach(button => {
      button.addEventListener("click", () => {
        const targetTab = document.getElementById(button.dataset.tabTarget);
        const rankingTarget = document.getElementById(button.dataset.rankingTarget);
        if (!(targetTab instanceof HTMLButtonElement) || !(rankingTarget instanceof HTMLButtonElement)) {
          throw new Error("El destino del enlace de ranking no existe.");
        }
        activateRankingTab(rankingTarget);
        activateTab(targetTab);
      });
    });
    const historyTabButtons = [...document.querySelectorAll('.history-segments [role="tab"]')];
    function activateHistoryTab(button, { focus = false } = {}) {
      for (const item of historyTabButtons) {
        const selected = item === button;
        item.setAttribute("aria-selected", String(selected));
        item.tabIndex = selected ? 0 : -1;
        document.getElementById(item.getAttribute("aria-controls")).hidden = !selected;
      }
      dashboardState.historyTabId = button.id;
      if (focus) button.focus({ preventScroll: true });
    }
    for (const button of historyTabButtons) {
      button.addEventListener("click", () => activateHistoryTab(button));
      button.addEventListener("keydown", event => {
        const index = historyTabButtons.indexOf(button);
        let nextIndex = index;
        if (event.key === "ArrowRight") nextIndex = (index + 1) % historyTabButtons.length;
        else if (event.key === "ArrowLeft") nextIndex = (index - 1 + historyTabButtons.length) % historyTabButtons.length;
        else if (event.key === "Home") nextIndex = 0;
        else if (event.key === "End") nextIndex = historyTabButtons.length - 1;
        else return;
        event.preventDefault();
        activateHistoryTab(historyTabButtons[nextIndex], { focus: true });
      });
    }
    document.querySelectorAll(".rank-page-size button").forEach(button => {
      button.addEventListener("click", () => {
        const pageSize = document.getElementById("rank-page-size");
        pageSize.value = button.dataset.pageSize;
        document.querySelectorAll(".rank-page-size button").forEach(option => {
          option.setAttribute("aria-pressed", String(option === button));
        });
        pageSize.dispatchEvent(new Event("change", { bubbles: true }));
      });
    });

    setTheme(
      localStorage.getItem("mss-theme")
      || (window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark")
    );
    function tabFromHash() {
      if (parseProfileHash(location.hash)) return null;
      const key = location.hash.slice(1);
      return tabButtons.find(button => button.id === `tab-${key}`) || null;
    }
    function ensureProfileHistoryState() {
      const current = history.state && typeof history.state === "object"
        ? history.state
        : {};
      if (!current.mssProfileRoute) {
        history.replaceState(
          {
            ...current,
            mssProfileRoute: true,
            returnHash: "#summary",
            dashboardHash: "#summary",
            hasDashboardEntry: false,
            profileDepth: 0,
            canGoBack: false,
          },
          "",
          location.href,
        );
        return;
      }
      const returnHash = current.returnHash || "#summary";
      const dashboardHash = current.dashboardHash
        || (parseProfileHash(returnHash) ? "#summary" : returnHash);
      history.replaceState(
        {
          ...current,
          returnHash,
          dashboardHash,
          hasDashboardEntry: Boolean(current.hasDashboardEntry ?? current.canGoBack),
          profileDepth: Math.max(0, Number(current.profileDepth) || (current.canGoBack ? 1 : 0)),
        },
        "",
        location.href,
      );
    }

    function handleLocationChange() {
      if (lastHandledLocation === location.href) return;
      lastHandledLocation = location.href;
      const profileRoute = parseProfileHash(location.hash);
      if (profileRoute) {
        if (pendingProfileHomeHash) {
          const dashboardHash = pendingProfileHomeHash;
          pendingProfileHomeHash = null;
          history.replaceState(null, "", dashboardHash);
          lastHandledLocation = "";
          handleLocationChange();
          return;
        }
        ensureProfileHistoryState();
        void renderEntityProfile(profileRoute);
        return;
      }
      const returningFromProfile = document.body.classList.contains("profile-page-active");
      leaveEntityProfilePage();
      const hashTab = tabFromHash();
      if (location.hash === "#settings") {
        openSettings({ updateHash: false });
      } else if (hashTab) {
        activateTab(hashTab);
        if (returningFromProfile && profileReturnFocus?.isConnected) {
          profileReturnFocus.focus({ preventScroll: true });
          profileReturnFocus = null;
        }
      }
    }

    const savedTab = document.getElementById(dashboardState.activeTabId);
    const initialTab = tabFromHash() || (tabButtons.includes(savedTab) ? savedTab : tabButtons[0]);
    const initialProfileRoute = parseProfileHash(location.hash);
    const initialSettingsRoute = location.hash === "#settings";
    setupAchievementSegments();
    setupAchievementArtistSearch();
    prepareDashboardLayout();
    activateTab(initialTab, {
      load: false,
      updateHash: !initialProfileRoute && !initialSettingsRoute,
    });
    const savedHistoryTab = document.getElementById(dashboardState.historyTabId);
    if (historyTabButtons.includes(savedHistoryTab)) activateHistoryTab(savedHistoryTab);
    if (initialSettingsRoute) openSettings({ load: false, updateHash: false });
    if (initialProfileRoute) ensureProfileHistoryState();
    lastHandledLocation = location.href;
    window.addEventListener("hashchange", handleLocationChange);
    window.addEventListener("popstate", handleLocationChange);
    if (initialProfileRoute) {
      void renderEntityProfile(initialProfileRoute);
    } else {
      loadDashboard();
    }
    startNowPlayingPolling();