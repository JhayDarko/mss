    "use strict";

    const numberFormat = new Intl.NumberFormat("es-ES", { useGrouping: "always" });
    const decimalFormat = new Intl.NumberFormat("es-ES", { maximumFractionDigits: 2, useGrouping: "always" });
    const dateFormat = new Intl.DateTimeFormat("es-ES", { dateStyle: "medium" });
    const dateTimeFormat = new Intl.DateTimeFormat("es-ES", { dateStyle: "medium", timeStyle: "short" });
    const gate = document.getElementById("key-gate");
    const keyInput = document.getElementById("api-key");
    const keyError = document.getElementById("key-error");
    const pageError = document.getElementById("page-error");
    const pageErrorMessage = document.getElementById("page-error-message");
    const loadStatus = document.getElementById("load-status");
    const filterFeedback = document.getElementById("filter-feedback");
    const nowPlayingCard = document.getElementById("now-playing-card");
    const nowPlayingTrack = document.getElementById("now-playing-track");
    const nowPlayingArtist = document.getElementById("now-playing-artist");
    const nowPlayingAlbum = document.getElementById("now-playing-album");
    const nowPlayingStatus = document.getElementById("now-playing-status");
    const charts = new Map();
    const responseCache = new Map();
    const responseCacheTimes = new Map();
    const inFlightRequests = new Map();
    const responseCacheTtl = 60000;
    const NOW_PLAYING_INTERVAL_MS = 10_000;
    const dashboardSnapshotStorageKey = "mss-dashboard-snapshot-v1";
    const dashboardSnapshotMaxLength = 1000000;
    const rankOffsets = { artist: 0, track: 0, album: 0 };
    const tablePageOffsets = new Map();
    const detailPageSize = 10;
    const reportHistoryPageSize = 120;
    const weekdays = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];
    const shortWeekdays = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"];
    let apiKey = localStorage.getItem("mss-api-key") || "";
    let dashboardRevision = 0;
    let reportRevision = 0;
    let reportHistoryRows = [];
    let reportHistoryPeriod = "";
    let reportHistoryHasMore = false;
    let lastRenderedTab = null;
    let gateReturnFocus = null;
    let nowPlayingTimer = null;
    let nowPlayingFailures = 0;
    let nowPlayingRevision = 0;
    let nowPlayingRequestPending = false;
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

    function showGate(message = "") {
      if (!gate.classList.contains("open")) {
        gateReturnFocus = document.activeElement instanceof HTMLElement
          && document.activeElement !== document.body
          && !gate.contains(document.activeElement)
          ? document.activeElement
          : null;
      }
      gate.classList.add("open");
      document.getElementById("dashboard-main").inert = true;
      document.body.classList.remove("is-loading");
      document.querySelectorAll(".tab-panel[aria-busy='true']").forEach(panel => {
        panel.setAttribute("aria-busy", "false");
      });
      keyError.textContent = message;
      keyInput.focus();
    }

    function hideGate() {
      gate.classList.remove("open");
      document.getElementById("dashboard-main").inert = false;
      keyError.textContent = "";
      const target = gateReturnFocus;
      gateReturnFocus = null;
      if (target) {
        requestAnimationFrame(() => target.focus({ preventScroll: true }));
      }
    }

    function setPanelBusy(panelId, busy) {
      document.getElementById(panelId)?.setAttribute("aria-busy", String(busy));
    }

    gate.addEventListener("keydown", event => {
      if (event.key !== "Tab") return;
      const focusable = [...gate.querySelectorAll('input:not([disabled]), button:not([disabled]), select:not([disabled]), a[href]')];
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable.at(-1);
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    });

    function invalidateKey() {
      apiKey = "";
      localStorage.removeItem("mss-api-key");
      clearDashboardSnapshot();
      responseCache.clear();
      responseCacheTimes.clear();
      inFlightRequests.clear();
      dashboardRevision++;
      reportRevision++;
      stopNowPlayingPolling();
      document.body.classList.remove("is-loading");
      showGate("La clave no es válida o ya no está configurada.");
    }

    async function request(path, params, { refresh = false } = {}) {
      const url = `/api/${path}?${params.toString()}`;
      if (!refresh && responseCache.has(url)) {
        const cachedAt = responseCacheTimes.get(url) || 0;
        if (Date.now() - cachedAt < responseCacheTtl) {
          return responseCache.get(url);
        }
        responseCache.delete(url);
        responseCacheTimes.delete(url);
      }
      if (!refresh && inFlightRequests.has(url)) return inFlightRequests.get(url);
      const pending = (async () => {
        const response = await fetch(url, {
        headers: { "X-API-Key": apiKey }
      });
        if (response.status === 401) {
          invalidateKey();
          throw new Error("La clave no es válida.");
        }
        if (!response.ok) {
          throw new Error(response.status === 503
            ? "El servicio no está disponible. Comprueba la conexión y la configuración."
            : "No se pudieron cargar las estadísticas. Revisa los filtros.");
        }
        const data = await response.json();
        responseCache.set(url, data);
        responseCacheTimes.set(url, Date.now());
        return data;
      })();
      inFlightRequests.set(url, pending);
      try {
        return await pending;
      } finally {
        inFlightRequests.delete(url);
      }
    }

    function rangeParams() {
      const from = document.getElementById("from-date").value;
      const to = document.getElementById("to-date").value;
      const params = new URLSearchParams();
      if (from || to) {
        if (!from || !to) throw new Error("Selecciona las dos fechas del periodo personalizado.");
        params.set("from", from);
        params.set("to", to);
      } else {
        params.set("range", document.getElementById("range-select").value);
      }
      return params;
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
          snapshot.version !== 1
          || snapshot.activeTab !== activeTab
          || snapshot.params !== params.toString()
          || snapshot.pageSize !== pageSize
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
          version: 1,
          activeTab,
          params: params.toString(),
          pageSize,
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
      nowPlayingCard.dataset.state = playing ? "playing" : "idle";
      nowPlayingTrack.textContent = playing
        ? data.track || "Pista sin título"
        : "No hay una canción reproduciéndose";
      nowPlayingArtist.textContent = playing
        ? data.artist || "Artista desconocido"
        : "Pano Scrobbler enviará aquí la pista actual";
      nowPlayingAlbum.textContent = playing ? data.album || "" : "";
      nowPlayingAlbum.hidden = !playing || !data.album;
      nowPlayingStatus.textContent = playing ? "En reproducción" : "Sin reproducción";
    }

    async function loadNowPlaying() {
      if (!apiKey || nowPlayingRequestPending) return;
      nowPlayingRequestPending = true;
      const revision = ++nowPlayingRevision;
      try {
        const data = await request("now-playing", new URLSearchParams(), { refresh: true });
        if (revision !== nowPlayingRevision) return;
        nowPlayingFailures = 0;
        renderNowPlaying(data);
      } catch {
        if (revision !== nowPlayingRevision || !apiKey) return;
        nowPlayingFailures += 1;
        nowPlayingCard.dataset.state = "error";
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
      if (!apiKey || document.hidden) return;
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
      if (apiKey && !document.hidden) {
        void loadNowPlaying().finally(scheduleNowPlaying);
      }
    }

    function stopNowPlayingPolling() {
      if (nowPlayingTimer !== null) window.clearTimeout(nowPlayingTimer);
      nowPlayingTimer = null;
      nowPlayingFailures = 0;
      nowPlayingRevision++;
      renderNowPlaying({ playing: false });
    }

    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        if (nowPlayingTimer !== null) window.clearTimeout(nowPlayingTimer);
        nowPlayingTimer = null;
      } else if (apiKey) {
        void loadNowPlaying().finally(scheduleNowPlaying);
      }
    });

    function showError(message) {
      pageErrorMessage.textContent = message;
      pageError.style.display = message ? "flex" : "none";
    }

    function formatNumber(value) {
      return numberFormat.format(Number(value || 0));
    }

    function formatDecimal(value) {
      return decimalFormat.format(Number(value || 0));
    }

    function formatDays(value) {
      const days = Number(value || 0);
      return `${formatNumber(days)} ${days === 1 ? "día" : "días"}`;
    }

    function formatDate(value) {
      if (!value) return "—";
      const parsed = new Date(`${value}T12:00:00`);
      return Number.isNaN(parsed.getTime()) ? String(value) : dateFormat.format(parsed);
    }

    function formatDateTime(value) {
      if (!value) return "—";
      const parsed = new Date(value);
      return Number.isNaN(parsed.getTime()) ? String(value) : dateTimeFormat.format(parsed);
    }

    function formatArtists(artists) {
      return Array.isArray(artists) ? artists.join(", ") || "—" : "—";
    }

    function metricValue(value, metric) {
      if (metric === "active_days") return `${formatNumber(value)} d`;
      if (metric === "tracks" || metric === "albums") return formatNumber(value);
      return formatNumber(value);
    }

    function metricLabel(metric) {
      return ({
        plays: "Reproducciones",
        active_days: "Días activos",
        tracks: "Canciones distintas",
        albums: "Álbumes distintos"
      })[metric] || "Reproducciones";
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
        const empty = document.createElement("div");
        empty.className = "empty";
        const message = document.createElement("div");
        message.textContent = "No hay datos en este periodo.";
        empty.append(message);
        const showAll = document.createElement("button");
        showAll.type = "button";
        showAll.className = "empty-action subtle-button";
        showAll.textContent = "Ver todo el historial";
        showAll.addEventListener("click", () => {
          document.getElementById("from-date").value = "";
          document.getElementById("to-date").value = "";
          document.getElementById("range-select").value = "all";
          document.getElementById("ranking-year").value = "";
          document.querySelectorAll(".period-chip").forEach(chip => {
            chip.setAttribute("aria-pressed", String(chip.dataset.range === "all"));
          });
          loadDashboard();
        });
        empty.append(showAll);
        container.append(empty);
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
            if (column.profile) {
              const cell = document.createElement("td");
              cell.dataset.label = column.label;
              const button = document.createElement("button");
              button.type = "button";
              button.className = "entity-link";
              button.textContent = value == null ? "—" : String(value);
              button.addEventListener("click", () => openEntityProfile(column.profile, item, value));
              cell.append(button);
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

    async function openEntityProfile(profile, item, value) {
      const dialog = document.getElementById("entity-profile-dialog");
      const kind = { artist: "PERFIL DE ARTISTA", track: "PERFIL DE CANCIÓN", album: "PERFIL DE ÁLBUM" }[profile];
      document.getElementById("profile-kind").textContent = kind;
      document.getElementById("profile-title").textContent = String(value || "Detalle");
      renderStatCards("profile-summary", [["Cargando", "Perfil"]]);
      document.getElementById("profile-primary-list").replaceChildren();
      document.getElementById("profile-recent-list").replaceChildren();
      if (!dialog.open) dialog.showModal();

      const selectedRankingYear = document.getElementById("ranking-year").value;
      const isRankingsActive = document.getElementById("panel-rankings").hidden === false;
      const params = isRankingsActive && selectedRankingYear
        ? yearRangeParams(selectedRankingYear)
        : rangeParams();
      try {
        let data;
        if (profile === "artist") {
          params.set("name", String(value));
          data = await request("artist-profile", params);
          document.getElementById("profile-title").textContent = data.name || value;
          renderStatCards("profile-summary", [
            ["Reproducciones totales", formatNumber(data.plays)],
            ["Días activos", formatNumber(data.activeDays || data.active_days)],
            ["Canciones distintas", formatNumber(data.tracks)],
            ["Álbumes", formatNumber(data.albums)],
            ["Primera escucha", formatDateTime(data.first_play)],
            ["Última escucha", formatDateTime(data.last_play)],
            ["Duración real", "No disponible en el CSV"]
          ]);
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
        } else if (profile === "track") {
          params.set("title", String(item.title || value));
          for (const artist of item.artists || []) params.append("artists", artist);
          data = await request("track-profile", params);
          document.getElementById("profile-title").textContent = data.title || value;
          renderStatCards("profile-summary", [
            ["Reproducciones totales", formatNumber(data.plays)],
            ["Días activos", formatNumber(data.active_days)],
            ["Artistas", formatArtists(data.artists)],
            ["Álbum", data.album || "Sencillo / no identificado"],
            ["Primera escucha", formatDateTime(data.first_play)],
            ["Última escucha", formatDateTime(data.last_play)],
            ["Duración real", "No disponible en el CSV"]
          ]);
          document.getElementById("profile-primary-list-title").textContent = "Créditos";
          renderPaginatedTable("profile-primary-list", (data.artists || []).map(name => ({ name })), [
            { label: "Artista", key: "name", profile: "artist" }
          ]);
          renderPaginatedTable("profile-recent-list", data.recent, [
            { label: "Fecha", key: "played_at", format: formatDateTime },
            { label: "Álbum", key: "album", profile: "album" }
          ]);
        } else {
          params.set("name", String(item.album || value));
          data = await request("album-profile", params);
          document.getElementById("profile-title").textContent = data.album || value;
          renderStatCards("profile-summary", [
            ["Reproducciones totales", formatNumber(data.plays)],
            ["Días activos", formatNumber(data.active_days)],
            ["Canciones distintas", formatNumber(data.tracks)],
            ["Artistas", formatNumber((data.artists || []).length)],
            ["Primera escucha", formatDateTime(data.first_play)],
            ["Última escucha", formatDateTime(data.last_play)],
            ["Duración real", "No disponible en el CSV"]
          ]);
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
      } catch (error) {
        renderStatCards("profile-summary", [["Estado", error instanceof Error ? error.message : "No se pudo cargar el perfil"]]);
      }
    }

    function renderSummary(summary) {
      document.getElementById("hero-plays").textContent = formatNumber(summary.total_plays);
      document.getElementById("hero-artist").textContent = summary.top_artist?.name || "Aún por descubrir";
      document.getElementById("hero-artist-count").textContent = summary.top_artist
        ? `${formatNumber(summary.top_artist.plays)} reproducciones · ${formatDecimal(summary.top_artist_share_percent)}% del total`
        : "";
      document.getElementById("hero-track").textContent = summary.top_track?.title || "Sin reproducciones";
      document.getElementById("hero-track-artists").textContent = summary.top_track
        ? `${formatArtists(summary.top_track.artists)} · ${formatNumber(summary.top_track.plays)} reproducciones · ${formatDecimal(summary.top_track_share_percent)}% del total`
        : "";
      document.getElementById("first-play").textContent = summary.first_play
        ? formatDateTime(summary.first_play)
        : "Sin datos";
      document.getElementById("last-play").textContent = summary.last_play
        ? `Última escucha: ${formatDateTime(summary.last_play)}`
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
      const canvas = document.getElementById(id);
      canvas.setAttribute("role", "img");
      renderChartDataDetails(canvas, id, config.data);
      const existing = charts.get(id);
      if (existing) existing.destroy();
      if (typeof Chart === "undefined") {
        canvas.setAttribute("aria-label", "Gráfico no disponible; consulta la tabla de datos adyacente.");
        return;
      }
      charts.set(id, new Chart(canvas, config));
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
            addCell(row, formatted, "number-cell", dataset.label || "Serie");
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
      if (unit === "week") {
        return `Sem. ${new Intl.DateTimeFormat("es-ES", { day: "2-digit", month: "short" }).format(parsed)}`;
      }
      return dateFormat.format(parsed);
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
      drawChart("timeline-chart", {
        type: "line",
        data: {
          labels,
          datasets
        },
        options: chartOptions()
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
      const weekdayValues = shortWeekdays.map((_, index) => weekdayCounts.get(index + 1) || 0);
      renderBarChart("weekday-chart", shortWeekdays, weekdayValues, "Reproducciones", true);
      const busiestWeekday = weekdayValues.indexOf(Math.max(0, ...weekdayValues));
      document.getElementById("weekday-chart-title").textContent =
        weekdayValues.some(Boolean) ? `Tu día más activo: ${weekdays[busiestWeekday]}` : "Tu semana musical";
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
      for (let weekday = 1; weekday <= 7; weekday++) {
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
      updateYearSelect("ranking-year", years, { includeCurrentScope: true });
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
          ["Artista #1", item.top_artist || "—"],
          ["Canción #1", item.top_track || "—"],
          ["Artistas", formatArtists(item.top_track_artists)],
          ["Álbum #1", item.top_album || "—"]
        ];
        for (const [label, value] of values) {
          const line = document.createElement("div");
          line.className = "year-favorite";
          const term = document.createElement("span");
          term.textContent = label;
          const detail = document.createElement("strong");
          detail.textContent = value;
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

    function renderStatCards(containerId, entries) {
      const container = document.getElementById(containerId);
      container.replaceChildren();
      for (const [label, value] of entries) {
        const card = document.createElement("div");
        card.className = "report-stat";
        const caption = document.createElement("span");
        caption.textContent = label;
        const detail = document.createElement("strong");
        detail.textContent = value == null || value === "" ? "—" : String(value);
        card.append(caption, detail);
        container.append(card);
      }
    }

    function renderCurrentYearRecap(summary, year) {
      document.getElementById("current-year-title").textContent = `Recap ${year}`;
      const entries = [
        ["Reproducciones", formatNumber(summary.total_plays)],
        ["Días activos", formatNumber(summary.active_days)],
        ["Artistas únicos", formatNumber(summary.unique_artists)],
        ["Canciones únicas", formatNumber(summary.unique_tracks)],
        ["Álbumes", formatNumber(summary.unique_albums)],
        ["Media por día activo", `${formatDecimal(summary.average_plays_per_active_day)} reproducciones`]
      ];
      if (!Number(summary.total_plays)) {
        entries.unshift(["Estado del año", "Aún no hay reproducciones"]);
      }
      renderStatCards("current-year-summary", entries);
    }

    function renderOverallSummary(summary) {
      renderStatCards("overall-summary", [
        ["Reproducciones totales", formatNumber(summary.total_plays)],
        ["Artistas únicos", formatNumber(summary.unique_artists)],
        ["Canciones únicas", formatNumber(summary.unique_tracks)],
        ["Álbumes", formatNumber(summary.unique_albums)],
        ["Primer scrobble", formatDateTime(summary.first_play)],
        ["Último scrobble", formatDateTime(summary.last_play)],
        ["Artista más escuchado", summary.top_artist?.name || "—"],
        ["Canción más escuchada", summary.top_track?.title || "—"],
        ["Álbum más escuchado", summary.top_album?.album || "—"]
      ]);
    }

    function formatReportPeriod(value, period) {
      if (!value) return "—";
      const parsed = new Date(`${String(value).slice(0, 10)}T12:00:00`);
      if (Number.isNaN(parsed.getTime())) return String(value);
      if (period === "year") return String(value).slice(0, 4);
      if (period === "month") {
        return new Intl.DateTimeFormat("es-ES", { month: "long", year: "numeric" }).format(parsed);
      }
      if (period === "quarter") return `T${Math.floor(parsed.getMonth() / 3) + 1} ${parsed.getFullYear()}`;
      return `Semana del ${dateFormat.format(parsed)}`;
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
        table.setAttribute("aria-label", "Historial de informes");
        const head = document.createElement("thead");
        const header = document.createElement("tr");
        for (const label of ["Periodo / detalles", "Reproducciones", "Días activos", "Artista #1"]) {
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
          toggle.textContent = formatReportPeriod(rowData.period_start, period);
          toggle.setAttribute("aria-expanded", "false");
          periodCell.dataset.label = "Periodo";
          periodCell.append(toggle);
          row.append(periodCell);
          addCell(row, formatNumber(rowData.plays), "number-cell", "Reproducciones");
          addCell(row, formatNumber(rowData.active_days), "number-cell", "Días activos");
          addCell(row, rowData.top_artist
            ? `${rowData.top_artist} · ${formatNumber(rowData.top_artist_plays)}`
            : "—", "", "Artista #1");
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
              ["Canción #1", rowData.top_track ? `${rowData.top_track} — ${formatArtists(rowData.top_track_artists)} · ${formatNumber(rowData.top_track_plays)}` : "—"],
              ["Álbum #1", rowData.top_album ? `${rowData.top_album} · ${formatNumber(rowData.top_album_plays)}` : "—"],
              ["Artistas", formatNumber(rowData.artists)],
              ["Canciones", formatNumber(rowData.tracks)],
              ["Álbumes", formatNumber(rowData.albums)]
            ];
            for (const [label, value] of details) {
              const item = document.createElement("div");
              const caption = document.createElement("span");
              caption.textContent = label;
              const content = document.createElement("strong");
              content.textContent = value;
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
        const page = await request("report-history", new URLSearchParams({
          period,
          limit: String(reportHistoryPageSize),
          offset: String(offset)
        }));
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
        showError(error instanceof Error ? error.message : "No se pudieron cargar más informes.");
      }
    }

    function renderPeriodLeadersChart(rows, period) {
      const chronological = [...rows.slice(0, 52)].reverse();
      const colors = chartColors();
      drawChart("period-leaders-chart", {
        type: "line",
        data: {
          labels: chronological.map(row => formatReportPeriod(row.period_start, period)),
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
        { label: "Artista", key: "name" },
        { label: `${unit} en el #1`, key: "periods_as_top_artist", numeric: true, format: formatNumber },
        { label: "% de periodos", key: "periods_as_top_artist", numeric: true, format: (value, row) => `${formatDecimal(Number(value) * 100 / Number(row.periods_with_plays || 1))}%` },
        { label: "Primera vez", key: "first_period", format: value => formatReportPeriod(value, period) },
        { label: "Última vez", key: "last_period", format: value => formatReportPeriod(value, period) }
      ]);
    }

    function renderTopTables(data) {
      const artistMetric = document.getElementById("artist-metric").value;
      const trackMetric = document.getElementById("track-metric").value;
      const albumMetric = document.getElementById("album-metric").value;
      const pageSize = Number(document.getElementById("rank-page-size").value);
      const rankingYear = document.getElementById("ranking-year").value;
      const scopeLabel = rankingYear ? `${rankingYear} · ` : "";
      document.getElementById("artist-rank-caption").textContent = `${scopeLabel}Orden: ${metricLabel(artistMetric)}`;
      document.getElementById("track-rank-caption").textContent = `${scopeLabel}Orden: ${metricLabel(trackMetric)}`;
      document.getElementById("album-rank-caption").textContent = `${scopeLabel}Orden: ${metricLabel(albumMetric)}`;
      const artistColumns = [
        { label: "#", rank: true },
        { label: "Artista", key: "name", profile: "artist" },
        { label: metricLabel(artistMetric), key: "rank_value", numeric: true, format: value => metricValue(value, artistMetric) }
      ];
      if (artistMetric !== "plays") {
        artistColumns.push({ label: "Reproducciones", key: "plays", numeric: true, format: formatNumber });
      }
      const trackColumns = [
        { label: "#", rank: true },
        { label: "Canción", key: "title", profile: "track", sub: row => formatArtists(row.artists) },
        { label: metricLabel(trackMetric), key: "rank_value", numeric: true, bar: true, format: value => metricValue(value, trackMetric) }
      ];
      if (trackMetric !== "plays") {
        trackColumns.push({ label: "Reproducciones", key: "plays", numeric: true, format: formatNumber });
      }
      const albumColumns = [
        { label: "#", rank: true },
        { label: "Álbum", key: "album", profile: "album", sub: row => formatArtists(row.artists) },
        { label: "Canciones", key: "tracks", numeric: true, format: formatNumber },
        { label: metricLabel(albumMetric), key: "rank_value", numeric: true, bar: true, format: value => metricValue(value, albumMetric) }
      ];
      artistColumns.find(column => column.key === "rank_value").bar = true;
      if (albumMetric !== "plays") {
        albumColumns.push({ label: "Reproducciones", key: "plays", numeric: true, format: formatNumber });
      }
      renderTable("top-artists-table", data.artists.slice(0, pageSize), artistColumns, rankOffsets.artist);
      renderTable("top-tracks-table", data.tracks.slice(0, pageSize), trackColumns, rankOffsets.track);
      renderTable("top-albums-table", data.albums.slice(0, pageSize), albumColumns, rankOffsets.album);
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
        ["Días activos", formatNumber(longest.active_days)],
        ["Días sin escuchas", formatNumber(longest.inactive_days)],
        ["Pausa máxima", `${formatNumber(longest.longest_inactive_days)} días`]
      ]);
      renderPaginatedTable("artist-streaks-table", data.by_artist, [
        { label: "Artista", key: "name" },
        { label: "Racha máxima", key: "longest_days", numeric: true, format: formatDays }
      ]);
    }

    function formatDuration(seconds) {
      if (seconds == null) return "—";
      const totalMinutes = Math.floor(Number(seconds) / 60);
      const hours = Math.floor(totalMinutes / 60);
      const minutes = totalMinutes % 60;
      return hours ? `${formatNumber(hours)} h ${formatNumber(minutes)} min` : `${formatNumber(minutes)} min`;
    }

    function renderInsights(data, summary) {
      const sessions = data.sessions;
      const longest = sessions.longest;
      const usualStart = sessions.start_hours[0]?.hour;
      renderStatCards("sessions-summary", [
        ["Sesiones", formatNumber(sessions.sessions)],
        ["Media por sesión", `${formatDecimal(sessions.average_plays)} scrobbles`],
        ["Sesión más larga", longest ? formatDuration(longest.span_seconds) : "—"],
        ["Scrobbles en la más larga", formatNumber(longest?.plays)],
        ["Hora de inicio más común", usualStart == null ? "—" : `${String(usualStart).padStart(2, "0")}:00`]
      ]);
      const sessionCounts = new Map(sessions.start_hours.map(row => [Number(row.hour), Number(row.sessions)]));
      renderBarChart(
        "session-start-chart",
        Array.from({ length: 24 }, (_, hour) => `${String(hour).padStart(2, "0")}:00`),
        Array.from({ length: 24 }, (_, hour) => sessionCounts.get(hour) || 0),
        "Sesiones iniciadas"
      );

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

      const milestone = data.milestones.play_10000;
      renderStatCards("milestones-summary", [
        ["Reproducción 10.000", milestone ? formatDateTime(milestone.played_at) : "Aún no alcanzada"],
        ["Canción en el hito", milestone ? `${milestone.title} — ${formatArtists(milestone.artists)}` : "—"]
      ]);
      renderPaginatedTable("artists-to-100-table", data.milestones.artists_to_100, [
        { label: "Artista", key: "name" },
        { label: "Primera escucha", key: "first_play", format: formatDateTime },
        { label: "Escucha #100", key: "hundredth_play", format: formatDateTime },
        { label: "Tiempo hasta 100", key: "time_to_100_seconds", format: formatDuration }
      ]);
      renderPaginatedTable("marathons-table", data.marathons, [
        { label: "Artista", key: "artist" },
        { label: "Scrobbles seguidos", key: "scrobbles", numeric: true, format: formatNumber },
        { label: "Canciones", key: "tracks", numeric: true, format: formatNumber },
        { label: "Desde", key: "started_at", format: formatDateTime },
        { label: "Hasta", key: "ended_at", format: formatDateTime }
      ]);
      renderStatCards("quality-summary", [
        ["Canciones únicas", formatNumber(data.quality.unique_tracks)],
        ["Con revisión pendiente", formatNumber(data.quality.tracks_needing_review)],
        ["Reproducciones afectadas", formatNumber(data.quality.plays_needing_review)],
        ["Canciones con alias aplicado", formatNumber(data.quality.alias_applied_tracks)]
      ]);
      renderPaginatedTable("aliases-table", data.quality.aliases_applied, [
        { label: "Variante", key: "alias" },
        { label: "Nombre canónico", key: "canonical" },
        { label: "Canciones", key: "tracks", numeric: true, format: formatNumber }
      ]);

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
        { label: "Artista", key: "name" },
        { label: "Última escucha", key: "last_day", format: formatDate },
        { label: "Días sin escuchar", key: "days_since_last", numeric: true, format: formatNumber }
      ]);

      const enrichment = data.enrichment || {};
      const duration = enrichment.duration || {};
      renderStatCards("enrichment-duration-summary", [
        ["Pistas con duración", formatNumber(duration.duration_tracks)],
        ["Duración media", formatDuration(Number(duration.average_duration_ms || 0) / 1000)],
        ["Duración máxima", formatDuration(Number(duration.longest_duration_ms || 0) / 1000)],
        ["Duración mínima", formatDuration(Number(duration.shortest_duration_ms || 0) / 1000)]
      ]);
      renderPaginatedTable("enrichment-decades-table", enrichment.decades || [], [
        { label: "Década", key: "decade", format: value => `${formatNumber(value)}s` },
        { label: "Reproducciones", key: "plays", numeric: true, format: formatNumber },
        { label: "Canciones", key: "tracks", numeric: true, format: formatNumber }
      ]);
      renderPaginatedTable("enrichment-genres-table", enrichment.genres || [], [
        { label: "Género / tag", key: "tag" },
        { label: "Reproducciones", key: "plays", numeric: true, format: formatNumber },
        { label: "Canciones", key: "tracks", numeric: true, format: formatNumber }
      ]);
      renderPaginatedTable("enrichment-areas-table", enrichment.areas || [], [
        { label: "Área", key: "area" },
        { label: "Reproducciones", key: "plays", numeric: true, format: formatNumber },
        { label: "Artistas", key: "artists", numeric: true, format: formatNumber }
      ]);
      renderPaginatedTable("enrichment-countries-table", enrichment.countries || [], [
        { label: "País", key: "country" },
        { label: "Reproducciones", key: "plays", numeric: true, format: formatNumber },
        { label: "Artistas", key: "artists", numeric: true, format: formatNumber }
      ]);
      renderPaginatedTable("enrichment-artist-tags-table", enrichment.artist_tags || [], [
        { label: "Tag de artista", key: "tag" },
        { label: "Reproducciones", key: "plays", numeric: true, format: formatNumber },
        { label: "Artistas", key: "artists", numeric: true, format: formatNumber }
      ]);
      renderPaginatedTable("enrichment-types-table", enrichment.release_types || [], [
        { label: "Tipo de lanzamiento", key: "release_type" },
        { label: "Reproducciones", key: "plays", numeric: true, format: formatNumber },
        { label: "Canciones", key: "tracks", numeric: true, format: formatNumber }
      ]);
    }

    function renderTabData(tabId, data, summary = null) {
      if (tabId === "panel-rhythm") {
        renderTimeline(data.timeline);
        renderActivity(data.activity);
        renderRecords(data.records);
        renderYearChart(data.recap);
        renderCalendar(data.calendar);
      } else if (tabId === "panel-rankings") {
        renderTopTables(data);
        renderPeriodLeaders("period-leaders-table", data.periodLeaders, document.getElementById("leader-period").value);
        renderStreaks(data.streaks);
        const weekly = document.getElementById("obsession-period").value === "week";
        document.getElementById("obsessions-title").textContent = weekly ? "Obsesiones de una semana" : "Obsesiones de un día";
        document.getElementById("obsessions-caption").textContent = weekly
          ? "Canciones con más repeticiones dentro de una semana ISO."
          : "Canciones con más repeticiones en un mismo día.";
        renderPaginatedTable("obsessions-table", data.obsessions, [
          { label: weekly ? "Inicio de semana" : "Día", key: "day", format: formatDate },
          { label: "Canción · artistas", key: "title", format: (value, row) => `${value} — ${formatArtists(row.artists)}` },
          { label: "Repeticiones", key: "plays", numeric: true, format: formatNumber }
        ]);
      } else if (tabId === "panel-explore") {
        renderDiscoveries(data.newArtists);
        renderPaginatedTable("artist-lifecycle-table", data.lifecycle, [
          { label: "Artista", key: "name", profile: "artist" },
          { label: "Primera escucha", key: "first_day", format: formatDate },
          { label: "Última escucha", key: "last_day", format: formatDate },
          { label: "Regresos ≥30 días", key: "comebacks", numeric: true, format: formatNumber },
          { label: "Días desde la última", key: "days_since_last", numeric: true, format: formatNumber }
        ]);
        renderPaginatedTable("featured-table", data.collabs.top_featurings, [
          { label: "#", rank: true },
          { label: "Artista invitado", key: "name" },
          { label: "Reproducciones", key: "plays", numeric: true, format: formatNumber }
        ]);
        renderPaginatedTable("pairs-table", data.collabs.top_pairs, [
          { label: "Artista", key: "artist_1" },
          { label: "Artista", key: "artist_2" },
          { label: "Juntos", key: "plays", numeric: true, format: formatNumber }
        ]);
        renderPaginatedTable("connected-table", data.collabs.most_connected, [
          { label: "Artista", key: "name" },
          { label: "Colaboradores distintos", key: "collaborators", numeric: true, format: formatNumber }
        ]);
        renderPaginatedTable("featuring-only-table", data.collabs.featuring_only, [
          { label: "Artista", key: "name" },
          { label: "Reproducciones como invitado", key: "featuring_plays", numeric: true, format: formatNumber }
        ]);
        renderPaginatedTable("recent-table", data.recent, [
          { label: "Fecha", key: "played_at", format: formatDateTime },
          { label: "Canción", key: "title", profile: "track" },
          { label: "Artistas", key: "artists", format: formatArtists },
          { label: "Álbum", key: "album", profile: "album" }
        ]);
      } else if (tabId === "panel-insights") {
        renderInsights(data, summary);
      }
      lastRenderedTab = { tabId, data, summary };
    }

    async function loadTabData(tabId, params, pageSize) {
      if (tabId === "panel-rhythm") {
        const timelineParams = new URLSearchParams(params);
        timelineParams.set("by", document.getElementById("timeline-unit").value);
        const calendarParams = new URLSearchParams(params);
        calendarParams.set("by", "day");
        const [timeline, activity, records, recap, calendar] = await Promise.all([
          request("timeline", timelineParams),
          request("activity", params),
          request("records", params),
          request("recap", params),
          request("timeline", calendarParams)
        ]);
        return { timeline, activity, records, recap, calendar };
      }
      if (tabId === "panel-rankings") {
        const allRecapPromise = request("recap", new URLSearchParams({ range: "all" }));
        const rankingYear = document.getElementById("ranking-year").value;
        const rankingScope = rankingYear ? yearRangeParams(rankingYear) : params;
        const artistParams = new URLSearchParams(rankingScope);
        artistParams.set("entity", "artist");
        artistParams.set("role", document.getElementById("artist-role").value);
        artistParams.set("metric", document.getElementById("artist-metric").value);
        artistParams.set("limit", String(pageSize + 1));
        artistParams.set("offset", String(rankOffsets.artist));
        const trackParams = new URLSearchParams(rankingScope);
        trackParams.set("entity", "track");
        trackParams.set("metric", document.getElementById("track-metric").value);
        trackParams.set("limit", String(pageSize + 1));
        trackParams.set("offset", String(rankOffsets.track));
        const albumParams = new URLSearchParams(rankingScope);
        albumParams.set("entity", "album");
        albumParams.set("metric", document.getElementById("album-metric").value);
        albumParams.set("limit", String(pageSize + 1));
        albumParams.set("offset", String(rankOffsets.album));
        const limitParams = new URLSearchParams(params);
        limitParams.set("limit", "20");
        limitParams.set("period", document.getElementById("obsession-period").value);
        const leaderParams = new URLSearchParams({ period: document.getElementById("leader-period").value });
        const [artists, tracks, albums, obsessions, streaks, periodLeaders, allRecap] =
          await Promise.all([
            request("top", artistParams),
            request("top", trackParams),
            request("top", albumParams),
            request("obsessions", limitParams),
            request("streaks", params),
            request("period-leaders", leaderParams),
            allRecapPromise
          ]);
        updateYearSelect(
          "ranking-year",
          [...new Set(allRecap.map(item => String(item.year)))],
          { includeCurrentScope: true }
        );
        return { artists, tracks, albums, obsessions, streaks, periodLeaders };
      }
      if (tabId === "panel-explore") {
        const [newArtists, collabs, recent, lifecycle] = await Promise.all([
          request("new-artists", params),
          withParams("collabs", params, { limit: "20" }),
          withParams("recent", params, { limit: "20" }),
          withParams("artist-lifecycle", new URLSearchParams(), { limit: "100" })
        ]);
        return { newArtists, collabs, recent, lifecycle };
      }
      if (tabId === "panel-insights") {
        const [sessions, comparisons, milestones, marathons, quality, inactiveArtists, overallSummary, enrichment] =
          await Promise.all([
            request("sessions", params),
            request("comparisons", new URLSearchParams()),
            request("milestones", new URLSearchParams()),
            withParams("marathons", params, { limit: "20" }),
            request("data-quality", new URLSearchParams()),
            withParams("inactive-artists", new URLSearchParams(), { limit: "50" }),
            request("summary", new URLSearchParams({ range: "all" })),
            request("enrichment", params)
          ]);
        return { sessions, comparisons, milestones, marathons, quality, inactiveArtists, overallSummary, enrichment };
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
      const headers = { "X-API-Key": apiKey };
      const options = { method, headers };
      if (body !== undefined) {
        headers["Content-Type"] = "application/json";
        options.body = JSON.stringify(body);
      }
      const response = await fetch(`/api/settings${path}${suffix}`, options);
      if (response.status === 401) {
        invalidateKey();
        throw new Error("La clave no es válida.");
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
      const cards = [
        ["Pendientes", pending],
        ["Metadatos por revisar", settingsData.pending_enrichment_reviews || 0],
        ["Correcciones puntuales", counts.track_overrides],
        ["Alias", counts.artist_aliases],
        ["Reglas activas", settingsData.active_version]
      ];
      document.getElementById("settings-summary").innerHTML = cards.map(([label, value]) => `
        <article class="settings-stat">
          <span>${escapeHtml(label)}</span>
          <strong>${numberFormat.format(value)}</strong>
        </article>
      `).join("");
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
                <div class="settings-review-title">${escapeHtml(item.title)} <span>${numberFormat.format(item.play_count)} reproducciones</span></div>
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
        <span>${numberFormat.format(settingsReviewTotal)} resultados · página ${page} de ${pages}</span>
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
        <span>${numberFormat.format(settingsEnrichmentReviewTotal)} resultados · página ${page} de ${pages}</span>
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
            <span>${escapeHtml(item.raw_artist)} · ${escapeHtml(item.raw_title)} · ${numberFormat.format(item.play_count)} reproducciones</span>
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
        document.getElementById("settings-track-search-results").innerHTML =
          '<p class="settings-empty">Escribe parte del título o artista para buscar.</p>';
      } finally {
        setPanelBusy("panel-settings", false);
      }
    }

    async function loadDashboard({ refresh = false } = {}) {
      if (!apiKey) {
        showGate();
        return;
      }
      if (refresh) {
        responseCache.clear();
        responseCacheTimes.clear();
        inFlightRequests.clear();
      }
      const revision = ++dashboardRevision;
      hideGate();
      showError("");
      document.body.classList.add("is-loading");
      let activeTab = "panel-rhythm";
      loadStatus.textContent = "Cargando…";
      loadStatus.title = "Cargando datos";
      loadStatus.dataset.state = "loading";
      try {
        const params = rangeParams();
        const pageSize = Number(document.getElementById("rank-page-size").value);
        activeTab = document.querySelector('.section-nav [role="tab"][aria-selected="true"]')
          ?.getAttribute("aria-controls") || "panel-rhythm";
        if (activeTab === "panel-settings") {
          if (settingsDirty && settingsDraft) {
            await loadSettingsReviews();
            await loadSettingsEnrichmentReviews();
            renderSettingsSummary();
          } else {
            await loadSettingsPanel();
          }
          if (revision !== dashboardRevision) return;
          loadStatus.textContent = "Ajustes actualizados";
          loadStatus.title = "Configuración y revisiones actualizadas";
          loadStatus.dataset.state = "ready";
          document.body.classList.remove("is-loading");
          return;
        }
        setPanelBusy(activeTab, true);
        const snapshot = readDashboardSnapshot(activeTab, params, pageSize);
        if (snapshot) {
          try {
            renderSummary(snapshot.summary);
            renderTabData(activeTab, snapshot.tabData, snapshot.summary);
            document.body.classList.remove("is-loading");
            loadStatus.textContent = "Datos guardados · actualizando…";
            loadStatus.title = "Mostrando la última vista guardada mientras se actualizan los datos";
            loadStatus.dataset.state = "loading";
          } catch (error) {
            console.warn("No se pudo restaurar la última vista guardada.", error);
            clearDashboardSnapshot();
          }
        }
        const tabDataPromise = loadTabData(activeTab, params, pageSize)
          .then(data => ({ data }), error => ({ error }));
        const summary = await request("summary", params);
        if (revision !== dashboardRevision) return;
        renderSummary(summary);
        const tabResult = await tabDataPromise;
        if (revision !== dashboardRevision) return;
        if (tabResult.error) throw tabResult.error;
        renderTabData(activeTab, tabResult.data, summary);
        saveDashboardSnapshot(activeTab, params, pageSize, summary, tabResult.data);
        loadStatus.textContent = "Actualizado";
        loadStatus.title = "Datos actualizados";
        loadStatus.dataset.state = "ready";
        document.body.classList.remove("is-loading");
        setPanelBusy(activeTab, false);
        if (activeTab === "panel-reports") loadReportTab({ refresh });
      } catch (error) {
        if (revision !== dashboardRevision) return;
        document.body.classList.remove("is-loading");
        setPanelBusy(activeTab, false);
        showError(error instanceof Error ? error.message : "No se pudieron cargar los datos.");
        loadStatus.textContent = "No actualizado";
        loadStatus.title = "No se pudieron actualizar los datos";
        loadStatus.dataset.state = "error";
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
        ["raw_artist", "raw_title", "title", "artists"]
      ).map(row => ({
        raw_artist: row.raw_artist,
        raw_title: row.raw_title,
        title: row.title,
        artists: row.artists.split("|").map(value => value.trim()).filter(Boolean)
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
        <div class="panel-header"><div><h3>Vista previa del borrador</h3><p>${numberFormat.format(result.total_tracks)} canciones revisadas</p></div><span class="settings-preview-badge">Borrador v${result.draft_version}</span></div>
        <div class="settings-preview-stats">
          <div><strong>${numberFormat.format(result.changed_tracks)}</strong><span>canciones que cambiarían</span></div>
          <div><strong>${numberFormat.format(result.pending_reviews)}</strong><span>pendientes después de aplicar</span></div>
          <div><strong>${numberFormat.format(result.unique_artists)}</strong><span>artistas normalizados</span></div>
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
      setSettingsStatus(`Vista previa lista: ${numberFormat.format(result.changed_tracks)} canciones cambiarían.`, "draft");
    }

    async function applySettings() {
      if (!settingsPreview) return;
      const confirmed = window.confirm(
        `Aplicar estas reglas a ${numberFormat.format(settingsPreview.total_tracks)} canciones?`
      );
      if (!confirmed) return;
      const result = await settingsFetch("/apply", {
        method: "POST",
        body: {
          draft_version: settingsPreview.draft_version,
          preview_token: settingsPreview.preview_token
        }
      });
      responseCache.clear();
      responseCacheTimes.clear();
      inFlightRequests.clear();
      clearDashboardSnapshot();
      await loadSettingsPanel();
      setSettingsStatus(
        `Reglas aplicadas (v${result.active_version}); ${numberFormat.format(result.changed_tracks)} canciones actualizadas.`,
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
        exported_at: new Date().toISOString(),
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
          artists: []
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

    async function loadReportTab({ refresh = false } = {}) {
      if (!apiKey) return;
      const revision = ++reportRevision;
      const period = document.getElementById("report-period").value;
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
        const [yearRecap, overall, history] = await Promise.all([
          request("recap", allParams, { refresh }),
          request("summary", allParams, { refresh }),
          request("report-history", reportParams, { refresh })
        ]);
        const years = [...new Set(yearRecap.map(item => String(item.year)))];
        const year = updateYearSelect("recap-year", years, { preferCurrent: true });
        updateYearSelect("ranking-year", years, { includeCurrentScope: true });
        const yearParams = yearRangeParams(year);
        const currentYear = await request("summary", yearParams, { refresh });
        if (revision !== reportRevision) return;
        renderOverallSummary(overall);
        renderCurrentYearRecap(currentYear, year);
        renderYearRecap(yearRecap);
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
        showError(error instanceof Error ? error.message : "No se pudieron cargar los informes.");
      }
    }

    function activateTab(button, { focus = false, load = true } = {}) {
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
      const scope = panel.dataset.scope || "filtered";
      document.body.dataset.scope = scope;
      const scopeBadge = document.getElementById("scope-badge");
      scopeBadge.textContent =
        scope === "all"
          ? "Todo el historial"
          : scope === "mixed"
            ? "Contenido filtrado y de todo el historial"
            : "Sigue el filtro seleccionado";
      panel.classList.remove("active");
      requestAnimationFrame(() => {
        panel.classList.add("active");
        for (const chart of charts.values()) chart.resize();
      });
      localStorage.setItem("mss-active-tab", button.id);
      const tabKey = button.id.replace("tab-", "");
      if (location.hash !== `#${tabKey}`) {
        history.replaceState(null, "", `#${tabKey}`);
      }
      if (focus) button.focus({ preventScroll: true });
      if (apiKey && load) loadDashboard();
    }

    document.getElementById("key-form").addEventListener("submit", event => {
      event.preventDefault();
      apiKey = keyInput.value.trim();
      if (!apiKey) return;
      clearDashboardSnapshot();
      responseCache.clear();
      responseCacheTimes.clear();
      localStorage.setItem("mss-api-key", apiKey);
      loadDashboard();
      startNowPlayingPolling();
    });
    document.getElementById("refresh-button").addEventListener("click", () => {
      resetTablePages();
      loadDashboard({ refresh: true });
    });
    document.getElementById("logout-button").addEventListener("click", () => {
      apiKey = "";
      localStorage.removeItem("mss-api-key");
      clearDashboardSnapshot();
      responseCache.clear();
      responseCacheTimes.clear();
      inFlightRequests.clear();
      stopNowPlayingPolling();
      showGate();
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
    document.getElementById("profile-close").addEventListener("click", () => {
      document.getElementById("entity-profile-dialog").close();
    });
    document.getElementById("entity-profile-dialog").addEventListener("click", event => {
      if (event.target === document.getElementById("entity-profile-dialog")) {
        document.getElementById("entity-profile-dialog").close();
      }
    });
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
    document.getElementById("rank-page-size").addEventListener("change", () => {
      Object.assign(rankOffsets, { artist: 0, track: 0, album: 0 });
      loadDashboard();
    });
    document.getElementById("ranking-year").addEventListener("change", () => {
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
    document.getElementById("retry-load").addEventListener("click", () => loadDashboard({ refresh: true }));
    document.getElementById("share-recap").addEventListener("click", async () => {
      const title = document.getElementById("current-year-title").textContent;
      const lines = [...document.querySelectorAll("#current-year-summary .report-stat")]
        .map(card => `${card.querySelector("span").textContent}: ${card.querySelector("strong").textContent}`);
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
    const tabButtons = [...document.querySelectorAll('.section-nav [role="tab"]')];
    for (const button of tabButtons) {
      button.addEventListener("click", () => activateTab(button));
      button.addEventListener("keydown", event => {
        const currentIndex = tabButtons.indexOf(button);
        let nextIndex = currentIndex;
        if (event.key === "ArrowRight") nextIndex = (currentIndex + 1) % tabButtons.length;
        else if (event.key === "ArrowLeft") nextIndex = (currentIndex - 1 + tabButtons.length) % tabButtons.length;
        else if (event.key === "Home") nextIndex = 0;
        else if (event.key === "End") nextIndex = tabButtons.length - 1;
        else return;
        event.preventDefault();
        activateTab(tabButtons[nextIndex], { focus: true });
      });
    }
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

    setTheme(
      localStorage.getItem("mss-theme")
      || (window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark")
    );
    function tabFromHash() {
      const key = location.hash.slice(1);
      return tabButtons.find(button => button.id === `tab-${key}`) || null;
    }
    const savedTab = document.getElementById(localStorage.getItem("mss-active-tab") || "");
    const initialTab = tabFromHash() || (tabButtons.includes(savedTab) ? savedTab : tabButtons[0]);
    activateTab(initialTab, { load: false });
    window.addEventListener("hashchange", () => {
      const hashTab = tabFromHash();
      if (hashTab) activateTab(hashTab);
    });
    if (apiKey) {
      loadDashboard();
      startNowPlayingPolling();
    } else {
      showGate();
    }