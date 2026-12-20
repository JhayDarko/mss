"""Capture desktop/mobile screenshots; first run `python -m playwright install chromium`."""

from __future__ import annotations

import re
import socket
import sys
import threading
import time
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import uvicorn
from playwright.sync_api import Route, sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

def _contrast_ratio(foreground: str, background: str) -> float:
    def luminance(color: str) -> float:
        channels = [float(value) / 255 for value in re.findall(r"[\d.]+", color)[:3]]
        if len(channels) != 3:
            raise AssertionError(f"Unsupported computed color: {color}")
        linear = [
            channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
            for channel in channels
        ]
        return sum(weight * channel for weight, channel in zip((0.2126, 0.7152, 0.0722), linear))

    lighter, darker = sorted(
        (luminance(foreground), luminance(background)),
        reverse=True,
    )
    return (lighter + 0.05) / (darker + 0.05)


def _available_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(url: str, server_thread: threading.Thread) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and server_thread.is_alive():
        try:
            with urllib.request.urlopen(url, timeout=1):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("The local dashboard server did not start.")


def _design_audit(page) -> dict[str, Any]:
    return page.evaluate(
        """() => {
          const visible = element => {
            const rect = element.getBoundingClientRect();
            const style = getComputedStyle(element);
            return rect.width > 0 && rect.height > 0
              && style.visibility !== "hidden" && style.display !== "none"
              && element.offsetParent !== null;
          };
          const isScreenReaderOnly = element => Boolean(element.closest(".sr-only, .sr-only-mobile"));
          const result = {
            clipped: [],
            small: [],
            tiny: [],
            overlaps: [],
            hscroll: document.documentElement.scrollWidth
              - document.documentElement.clientWidth
          };
          const elements = [...document.querySelectorAll("main *")]
            .filter(element => visible(element) && !isScreenReaderOnly(element));
          const mobile = innerWidth < 720;
          for (const element of elements) {
            const style = getComputedStyle(element);
            const rect = element.getBoundingClientRect();
            const hasText = [...element.childNodes].some(node =>
              node.nodeType === Node.TEXT_NODE && node.textContent.trim()
            );
            if (hasText && /hidden|clip/.test(style.overflowX)
              && element.scrollWidth > element.clientWidth + 2
              && style.textOverflow !== "ellipsis") {
              result.clipped.push(`${element.className} ${element.textContent.trim().slice(0, 30)}`);
            }
            if (hasText && parseFloat(style.fontSize) < 12) {
              result.tiny.push(`${style.fontSize} ${element.textContent.trim().slice(0, 24)}`);
            }
            if (mobile && /^(BUTTON|INPUT|SELECT|SUMMARY)$/.test(element.tagName)
              && rect.height < 44) {
            result.small.push(
              `${element.tagName} ${rect.height.toFixed(2)}px ${element.id || element.className || ""}`
            );
            }
          }
          for (const box of document.querySelectorAll("td, .stat-card, .favorite, .rank-row, .panel-header")) {
            if (!visible(box)) continue;
            const rects = [];
            const walker = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
            while (walker.nextNode()) {
              if (!walker.currentNode.textContent.trim()) continue;
              if (walker.currentNode.parentElement?.closest(".sr-only, .sr-only-mobile")) continue;
              const range = document.createRange();
              range.selectNodeContents(walker.currentNode);
              for (const rect of range.getClientRects()) {
                const visibleRect = {
                  left: rect.left,
                  right: rect.right,
                  top: rect.top,
                  bottom: rect.bottom
                };
                for (
                  let ancestor = walker.currentNode.parentElement;
                  ancestor && ancestor !== box;
                  ancestor = ancestor.parentElement
                ) {
                  const style = getComputedStyle(ancestor);
                  const bounds = ancestor.getBoundingClientRect();
                  if (/hidden|clip/.test(style.overflowX)) {
                    visibleRect.left = Math.max(visibleRect.left, bounds.left);
                    visibleRect.right = Math.min(visibleRect.right, bounds.right);
                  }
                  if (/hidden|clip/.test(style.overflowY)) {
                    visibleRect.top = Math.max(visibleRect.top, bounds.top);
                    visibleRect.bottom = Math.min(visibleRect.bottom, bounds.bottom);
                  }
                }
                if (
                  visibleRect.right - visibleRect.left > 2
                  && visibleRect.bottom - visibleRect.top > 2
                ) {
                  rects.push({
                    rect: visibleRect,
                    node: walker.currentNode,
                    text: walker.currentNode.textContent.trim()
                  });
                }
              }
            }
            for (let first = 0; first < rects.length; first += 1) {
              for (let second = first + 1; second < rects.length; second += 1) {
                if (rects[first].node === rects[second].node) continue;
                const left = rects[first].rect;
                const right = rects[second].rect;
                const overlapX = Math.min(left.right, right.right) - Math.max(left.left, right.left);
                const overlapY = Math.min(left.bottom, right.bottom) - Math.max(left.top, right.top);
                if (overlapX > 3 && overlapY > 3) {
                  result.overlaps.push(
                    `${box.className} ${JSON.stringify([rects[first].text, rects[second].text])}`
                  );
                  break;
                }
              }
            }
          }
          for (const key of ["clipped", "tiny", "small", "overlaps"]) {
            result[key] = [...new Set(result[key])].slice(0, 10);
          }
          return result;
        }"""
    )


def _mock_summary_payload(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "total_plays": state["total_plays"],
        "unique_artists": 184,
        "unique_tracks": 932,
        "unique_albums": 318,
        "active_days": 247,
        "calendar_span_days": 365,
        "average_plays_per_active_day": 4.99,
        "average_plays_per_calendar_day": 3.38,
        "median_plays_per_active_day": 4.0,
        "repeat_share_percent": 41.2,
        "repeat_plays": 508,
        "plays_per_unique_track": 1.32,
        "discovery_share_percent": 28.4,
        "discovery_plays": 350,
        "repeat_artist_plays": 884,
        "top10_artist_share_percent": 42.6,
        "top10_artist_plays": 525,
        "single_track_artists": 73,
        "first_play": f"{date.today().year - 4}-03-14T18:25:00Z",
        "last_play": f"{date.today().isoformat()}T18:25:00Z",
        "top_artist": {
            "name": "Artista Internacional De Nombre Extraordinariamente Largo",
            "plays": 146,
        },
        "top_artist_share_percent": 11.8,
        "top_track": {
            "title": "Una canción con un título lo bastante largo para probar el diseño",
            "artists": ["Artista Internacional De Nombre Extraordinariamente Largo"],
            "plays": 38,
        },
        "top_track_share_percent": 3.1,
    }


def _mock_api_response(route: Route, state: dict[str, Any]) -> None:
    if state["hold"]:
        state["held_routes"].append(route)
        return
    parsed_url = urlsplit(route.request.url)
    path = parsed_url.path.removeprefix("/api/")
    query = parse_qs(parsed_url.query)
    if state.get("fail_path") == path:
        route.fulfill(
            status=503,
            content_type="application/json",
            json={"detail": "Fallo simulado para probar el estado del panel."},
        )
        return
    if path == "now-playing":
        state["now_playing_calls"] = state.get("now_playing_calls", 0) + 1
        if state.get("now_playing_error"):
            route.fulfill(
                status=503,
                content_type="application/json",
                json={"detail": "Servicio simulado no disponible."},
            )
            return
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "playing": state.get("now_playing_playing", True),
                "artist": "Test Artist",
                "track": "Test Song",
                "album": "Test Album",
            },
        )
        return
    if path == "bootstrap/summary":
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "summary": _mock_summary_payload(state),
                "timeline": [],
                "artists": [],
                "tracks": [],
                "albums": [],
                "recent": [],
            },
        )
        return
    if path == "bootstrap/habits":
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "summary": _mock_summary_payload(state),
                "activity": {
                    "by_hour": [],
                    "by_weekday": [],
                    "heatmap": [],
                    "weekday_comparison": [],
                },
                "records": {
                    "day": None,
                    "month": None,
                    "year": None,
                    "hour": None,
                    "weekday": None,
                    "most_artists_day": None,
                },
                "recap": [],
                "calendar": [],
                "streaks": {"overall": {}, "by_artist": []},
                "sessions": {
                    "sessions": 0,
                    "average_plays": 0,
                    "longest": None,
                    "start_hours": [],
                },
                "marathons": [],
            },
        )
        return
    if path == "bootstrap/history":
        summary = _mock_summary_payload(state)
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "summary": summary,
                "recap": [],
                "overallSummary": summary,
                "marathons": [],
                "inactiveArtists": [],
                "lifecycle": [],
                "periodLeaders": [],
                "report": {
                    "period": query.get("period", ["week"])[0],
                    "history": [],
                    "currentYear": date.today().year,
                    "currentYearSummary": summary,
                },
            },
        )
        return
    if path == "summary":
        route.fulfill(
            status=200,
            content_type="application/json",
            json=_mock_summary_payload(state),
        )
        return
    if path == "timeline":
        today = date.today()
        rows = [
            {"period": (today - timedelta(days=offset)).isoformat(), "plays": plays,
             "artists": 8 + plays // 8, "tracks": 7 + plays // 10, "albums": 5 + plays // 15}
            for offset, plays in ((14, 17), (13, 25), (10, 38), (8, 92), (7, 54),
                                  (4, 33), (2, 71), (1, 21), (0, 46))
        ]
        route.fulfill(status=200, content_type="application/json", json=rows)
        return
    if path == "activity":
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "by_hour": [
                    {"hour": hour, "plays": plays}
                    for hour, plays in ((8, 12), (13, 28), (18, 54), (21, 100), (23, 24))
                ],
                "by_weekday": [
                    {"weekday": weekday, "plays": plays}
                    for weekday, plays in ((1, 34), (2, 51), (3, 42), (5, 68), (6, 100), (7, 77))
                ],
                "heatmap": [
                    {"weekday": weekday, "hour": hour, "plays": plays}
                    for weekday, hour, plays in (
                        (1, 8, 5), (2, 13, 25), (3, 18, 50), (6, 21, 75), (7, 23, 100)
                    )
                ],
                "weekday_comparison": [
                    {"day_type": "entre_semana", "plays": 820, "active_days": 192,
                     "average_plays_per_active_day": 4.27},
                    {"day_type": "fin_de_semana", "plays": 414, "active_days": 55,
                     "average_plays_per_active_day": 7.53},
                ],
            },
        )
        return
    if path == "records":
        today = date.today()
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "day": {"period": (today - timedelta(days=2)).isoformat(), "plays": 92},
                "month": {"period": today.replace(day=1).isoformat(), "plays": 318},
                "year": {"period": today.replace(month=1, day=1).isoformat(), "plays": 2841},
                "hour": {"period": 21, "plays": 100},
                "weekday": {"period": 6, "plays": 414},
                "most_artists_day": {"period": (today - timedelta(days=4)).isoformat(), "artists": 19},
            },
        )
        return
    if path == "recap":
        this_year = date.today().year
        route.fulfill(
            status=200,
            content_type="application/json",
            json=[
                {
                    "year": year,
                    "plays": plays,
                    "active_days": 247 - (this_year - year) * 11,
                    "artists": 184,
                    "tracks": 932,
                    "albums": 318,
                    "top_artist": "Artista Internacional De Nombre Extraordinariamente Largo",
                    "top_track": "Una canción con un título lo bastante largo para probar el diseño",
                    "top_track_artists": ["Artista Internacional De Nombre Extraordinariamente Largo"],
                    "top_track_plays": 38,
                    "top_album": "Un álbum con un nombre largo para comprobar el ajuste",
                    "top_album_plays": 74,
                }
                for year, plays in ((this_year, 2841), (this_year - 1, 4312), (this_year - 2, 3890))
            ],
        )
        return
    if path == "top":
        entity = query.get("entity", [""])[0]
        long_artist = "Artista Internacional De Nombre Extraordinariamente Largo"
        requested_limit = min(int(query.get("limit", ["20"])[0]), 20)
        if entity == "artist":
            rows = [
                {"name": f"{long_artist} {index + 1}", "plays": 146 - index,
                 "rank_value": 146 - index, "active_days": 42, "tracks": 18,
                 "albums": 7}
                for index in range(requested_limit)
            ]
        elif entity == "track":
            rows = [
                {"title": f"Una canción con un título lo bastante largo para probar el diseño {index + 1}",
                 "artists": [long_artist], "plays": 38 - index, "rank_value": 38 - index,
                 "active_days": 19}
                for index in range(requested_limit)
            ]
        else:
            rows = [
                {"album": f"Un álbum con un nombre largo para comprobar el ajuste {index + 1}",
                 "artists": [long_artist], "plays": 74 - index, "rank_value": 74 - index,
                 "tracks": 12}
                for index in range(requested_limit)
            ]
        route.fulfill(status=200, content_type="application/json", json=rows)
        return
    if path == "obsessions":
        route.fulfill(status=200, content_type="application/json", json=[])
        return
    if path == "streaks":
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "overall": {
                    "longest_days": 18,
                    "started_at": f"{date.today().year}-02-01",
                    "ended_at": f"{date.today().year}-02-18",
                    "active_days": 247,
                    "inactive_days": 118,
                    "longest_inactive_days": 4,
                },
                "by_artist": [{"name": "Artista Internacional De Nombre Extraordinariamente Largo",
                               "longest_days": 12}],
            },
        )
        return
    if path == "period-leaders":
        route.fulfill(
            status=200,
            content_type="application/json",
            json=[{
                "period_start": f"{date.today().year}-01-06",
                "top_artist": "Artista Internacional De Nombre Extraordinariamente Largo",
                "top_artist_plays": 42,
                "name": "Artista Internacional De Nombre Extraordinariamente Largo",
                "periods_as_top_artist": 8,
                "periods_with_plays": 12,
                "first_period": f"{date.today().year}-01-06",
                "last_period": f"{date.today().year}-03-17",
            }],
        )
        return
        return
    if path == "new-artists":
        today = date.today()
        route.fulfill(
            status=200,
            content_type="application/json",
            json=[
                {"month": today.replace(day=1).isoformat(), "artists": 12},
                {"month": (today.replace(day=1) - timedelta(days=35)).replace(day=1).isoformat(),
                 "artists": 8},
            ],
        )
        return
    if path == "collabs":
        long_artist = "Artista Internacional De Nombre Extraordinariamente Largo"
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "top_featurings": [{"name": "Artista Invitado", "plays": 26}],
                "top_pairs": [{"artist_1": long_artist, "artist_2": "Colaboradora", "plays": 19}],
                "most_connected": [{"name": long_artist, "collaborators": 7}],
                "featuring_only": [{"name": "Artista Invitado", "featuring_plays": 26}],
            },
        )
        return
    if path == "recent":
        route.fulfill(
            status=200,
            content_type="application/json",
            json=[{
                "played_at": f"{date.today().isoformat()}T18:25:00Z",
                "title": "Una canción con un título lo bastante largo para probar el diseño",
                "artists": ["Artista Internacional De Nombre Extraordinariamente Largo"],
                "album": "Un álbum con un nombre largo para comprobar el ajuste",
            }],
        )
        return
    if path == "artist-lifecycle":
        route.fulfill(
            status=200,
            content_type="application/json",
            json=[{
                "name": "Artista Internacional De Nombre Extraordinariamente Largo",
                "first_day": "2023-02-14",
                "last_day": date.today().isoformat(),
                "comebacks": 3,
                "days_since_last": 0,
            }],
        )
        return
    if path == "sessions":
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "sessions": 156,
                "average_plays": 7.92,
                "longest": {
                    "started_at": f"{date.today().isoformat()}T18:00:00Z",
                    "ended_at": f"{date.today().isoformat()}T22:15:00Z",
                    "plays": 24,
                    "span_seconds": 15300,
                },
                "start_hours": [
                    {"hour": 18, "sessions": 38},
                    {"hour": 21, "sessions": 26},
                    {"hour": 13, "sessions": 19},
                ],
            },
        )
        return
    if path == "comparisons":
        period = {
            "current": {"plays": 318, "average_plays_per_day": 10.6},
            "previous": {"plays": 274, "average_plays_per_day": 9.1},
            "daily_average_change_percent": 16.5,
        }
        route.fulfill(
            status=200,
            content_type="application/json",
            json={"month": period, "year": period},
        )
        return
    if path == "milestones":
        route.fulfill(
            status=200,
            content_type="application/json",
            json={"play_10000": None, "artists_to_100": []},
        )
        return
    if path == "marathons":
        route.fulfill(
            status=200,
            content_type="application/json",
            json=[{
                "artist": "Artista Internacional De Nombre Extraordinariamente Largo",
                "scrobbles": 8,
                "tracks": 5,
                "started_at": f"{date.today().isoformat()}T18:00:00Z",
                "ended_at": f"{date.today().isoformat()}T20:00:00Z",
            }],
        )
        return
    if path == "data-quality":
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "unique_tracks": 932,
                "tracks_needing_review": 4,
                "plays_needing_review": 17,
                "alias_applied_tracks": 21,
                "aliases_applied": [{"alias": "Nombre abreviado", "canonical": "Nombre canónico",
                                     "tracks": 2}],
            },
        )
        return
    if path == "settings":
        empty_rules = {
            "known_artists": [],
            "artist_overrides": [],
            "track_overrides": [],
            "artist_aliases": [],
            "title_noise": [],
        }
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "pending_reviews": 0,
                "pending_enrichment_reviews": 0,
                "draft_version": 1,
                "active_version": 1,
                "draft_rules": empty_rules,
                "active_rules": empty_rules,
                "draft_rule_counts": {
                    "known_artists": 0,
                    "artist_overrides": 0,
                    "track_overrides": 0,
                    "artist_aliases": 0,
                    "title_noise": 0,
                },
            },
        )
        return
    if path in {"settings/reviews", "settings/enrichment-reviews"}:
        route.fulfill(
            status=200,
            content_type="application/json",
            json={"items": [], "total": 0},
        )
        return
    if path == "inactive-artists":
        route.fulfill(
            status=200,
            content_type="application/json",
            json=[{
                "name": "Artista Internacional De Nombre Extraordinariamente Largo",
                "last_day": "2025-01-12",
                "days_since_last": 420,
            }],
        )
        return
    if path == "enrichment":
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "duration": {
                    "duration_tracks": 840,
                    "average_duration_ms": 218000,
                    "longest_duration_ms": 462000,
                    "shortest_duration_ms": 71000,
                },
                "decades": [{"decade": 2020, "plays": 492, "tracks": 184}],
                "genres": [{"tag": "indie pop", "plays": 134, "tracks": 42, "source_count": 8}],
                "areas": [{"area": "Bogotá", "plays": 257, "artists": 6}],
                "countries": [{"country": "Colombia", "plays": 387, "artists": 8}],
                "artist_tags": [{"tag": "alternative", "plays": 201, "artists": 7}],
                "release_types": [{"release_type": "album", "plays": 640, "tracks": 203}],
            },
        )
        return
    if path == "report-history":
        query = parse_qs(urlsplit(route.request.url).query)
        state.setdefault("report_queries", []).append(query)
        offset = int(query.get("offset", ["0"])[0])
        period = query.get("period", ["month"])[0]
        start = date.today().replace(day=1)
        if offset == 0:
            page_size = 120
        elif offset == 120:
            page_size = 2
        else:
            page_size = 0
        rows = []
        for index in range(page_size):
            month_offset = offset + index
            year = start.year - month_offset // 12
            month = (start.month - month_offset - 1) % 12 + 1
            period_start = date(year, month, 1)
            period_label = None
            if period == "quarter":
                period_start = date(year, 1, 1)
                period_label = "Invierno 2026"
            elif period == "season":
                period_start = date(year, 1, 1)
                period_label = "Verano 2025/26"
            rows.append(
                {
                    "period_start": period_start.isoformat(),
                    "period_label": period_label,
                    "plays": 0,
                    "active_days": 0,
                    "artists": 0,
                    "tracks": 0,
                    "albums": 0,
                    "top_artist": None,
                    "top_artist_plays": 0,
                    "top_track": None,
                    "top_track_artists": [],
                    "top_track_plays": 0,
                    "top_album": None,
                    "top_album_plays": 0,
                }
            )
        route.fulfill(status=200, content_type="application/json", json=rows)
        return
    route.fulfill(
        status=503,
        content_type="application/json",
        body='{"detail":"Servicio simulado no disponible."}',
    )


def main() -> None:
    import app

    port = _available_port()
    url = f"http://127.0.0.1:{port}/"
    server = uvicorn.Server(
        uvicorn.Config(
            app.app,
            host="127.0.0.1",
            port=port,
            log_level="error",
            access_log=False,
        )
    )
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()
    output_dir = PROJECT_ROOT / "out" / "visual-smoke"
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        _wait_for_server(url, server_thread)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page()
                page.add_init_script(
                    "localStorage.setItem('mss-api-key', 'visual-smoke-key');"
                    "localStorage.setItem('mss-active-tab', 'tab-summary');"
                )
                mock_state: dict[str, Any] = {
                    "hold": False,
                    "held_routes": [],
                    "total_plays": 1234,
                    "now_playing_calls": 0,
                    "now_playing_playing": True,
                }
                page.route(
                    "**/api/**",
                    lambda route: _mock_api_response(route, mock_state),
                )
                page.route("https://**/*", lambda route: route.abort())
                page_errors: list[str] = []
                page.on("pageerror", lambda error: page_errors.append(str(error)))

                tabs = (
                    "tab-summary",
                    "tab-rhythm",
                    "tab-rankings",
                    "tab-reports",
                    "tab-explore",
                )
                viewports = (
                    ("desktop", 1440, 900),
                    ("desktop-wide", 1280, 720),
                    ("tablet", 820, 1180),
                    ("mobile", 390, 844),
                    ("mobile-small", 360, 740),
                )
                appbar_tops: dict[str, int] = {}
                for label, width, height in viewports:
                    is_mobile = width < 720
                    mock_state["total_plays"] = 1234
                    page.set_viewport_size({"width": width, "height": height})
                    page.goto(url, wait_until="domcontentloaded")
                    page.wait_for_function(
                        "document.querySelector('#now-playing-track')"
                        ".textContent === 'Test Song'"
                    )
                    page.wait_for_function(
                        "document.querySelector('#hero-plays').textContent === '1.234'"
                    )
                    page.wait_for_function("Boolean(window.Chart)")
                    page.wait_for_function(
                        """() => {
                          const chart = window.Chart.getChart("timeline-chart");
                          return chart && chart.data.datasets[0].data.some(value => value > 0);
                        }"""
                    )
                    recent_width_ratio = page.evaluate(
                        """() => {
                          const parent = document.querySelector("#summary-panels").getBoundingClientRect();
                          const recent = document.querySelector("#summary-recent").getBoundingClientRect();
                          return recent.width / parent.width;
                        }"""
                    )
                    if recent_width_ratio < 0.95:
                        raise AssertionError(
                            "Latest listens should use the full summary row; "
                            f"got {recent_width_ratio:.2%}."
                        )
                    if label == "desktop":
                        summary_row_coverage = page.evaluate(
                            """() => {
                              const layout = document.querySelector("#summary-panels").getBoundingClientRect();
                              const width = selector => document.querySelector(selector)
                                .closest(".panel").getBoundingClientRect().width;
                              const bottom = selector => document.querySelector(selector)
                                .closest(".panel").getBoundingClientRect().bottom;
                              return {
                                chartAndArtists: (width("#timeline-chart") + width("#summary-top-artists")) / layout.width,
                                tracksAndAlbums: (width("#summary-top-tracks") + width("#summary-top-albums")) / layout.width,
                                chartRowAlignment: Math.abs(bottom("#timeline-chart") - bottom("#summary-top-artists")),
                                rankingRowAlignment: Math.abs(bottom("#summary-top-tracks") - bottom("#summary-top-albums"))
                              };
                            }"""
                        )
                        if (
                            summary_row_coverage["chartAndArtists"] < 0.95
                            or summary_row_coverage["tracksAndAlbums"] < 0.95
                            or summary_row_coverage["chartRowAlignment"] > 2
                            or summary_row_coverage["rankingRowAlignment"] > 2
                        ):
                            raise AssertionError(
                                "Summary cards should fill both rows; "
                                f"got {summary_row_coverage}."
                            )
                        for ranking_target in (
                            "rank-tab-artists",
                            "rank-tab-tracks",
                            "rank-tab-albums",
                        ):
                            page.locator("#tab-summary").click()
                            page.locator(
                                f'.summary-more-link[data-ranking-target="{ranking_target}"]'
                            ).click()
                            page.wait_for_function(
                                """target => {
                                  const mainTab = document.querySelector("#tab-rankings");
                                  const rankingTab = document.getElementById(target);
                                  return mainTab?.getAttribute("aria-selected") === "true"
                                    && rankingTab?.getAttribute("aria-selected") === "true";
                                }""",
                                arg=ranking_target,
                            )
                        page.wait_for_timeout(350)
                        ranking_panel_width_ratio = page.evaluate(
                            """() => {
                              const layout = document.querySelector(".ranking-layout").getBoundingClientRect();
                              const panel = document.querySelector("#obsessions-table")
                                .closest(".panel").getBoundingClientRect();
                              return panel.width / layout.width;
                            }"""
                        )
                        if ranking_panel_width_ratio < 0.95:
                            raise AssertionError(
                                "The remaining ranking panel should use the full row; "
                                f"got {ranking_panel_width_ratio:.2%}."
                            )
                        ranking_section_gap = page.evaluate(
                            """() => {
                              const panel = document.querySelector("#rankings > article").getBoundingClientRect();
                              const nextLayout = document.querySelector("#rankings > .ranking-layout").getBoundingClientRect();
                              return nextLayout.top - panel.bottom;
                            }"""
                        )
                        if ranking_section_gap < 16:
                            raise AssertionError(
                                "The ranking sections need a visible gap; "
                                f"got {ranking_section_gap:.0f}px."
                            )
                        page.locator("#tab-summary").click()
                    page.locator("#tab-rhythm").click()
                    page.wait_for_function(
                        "document.querySelectorAll('#listening-heatmap .heat-cell').length > 0"
                    )
                    weekday_chart_labels = page.evaluate(
                        """() => Chart.getChart(document.querySelector("#weekday-chart"))
                          .data.labels"""
                    )
                    if weekday_chart_labels != ["Vie", "Sáb", "Dom", "Lun", "Mar", "Mié", "Jue"]:
                        raise AssertionError(
                            "Weekday chart should follow Friday-to-Thursday order; "
                            f"got {weekday_chart_labels}."
                        )
                    heatmap_levels = page.evaluate(
                        """() => new Set(
                          [...document.querySelectorAll("#listening-heatmap .heat-cell")]
                            .map(cell => getComputedStyle(cell).backgroundColor)
                        ).size"""
                    )
                    if heatmap_levels < 5:
                        raise AssertionError(
                            f"The heatmap does not distinguish all intensity levels: {heatmap_levels}."
                        )
                    if label == "desktop":
                        habit_row_coverage = page.evaluate(
                            """() => {
                              const layout = document.querySelector("#habits > .layout").getBoundingClientRect();
                              const width = selector => document.querySelector(selector)
                                .closest(".panel").getBoundingClientRect().width;
                              const bottom = selector => document.querySelector(selector)
                                .closest(".panel").getBoundingClientRect().bottom;
                              const extra = document.querySelector("#habits-extra-grid");
                              const calendar = document.querySelector("#activity-calendar-section").getBoundingClientRect();
                              const extraRect = extra.getBoundingClientRect();
                              return {
                                hourAndWeekday: (width("#hour-chart") + width("#weekday-chart")) / layout.width,
                                heatmapAndComparison: (width("#listening-heatmap") + width("#weekday-comparison")) / layout.width,
                                hourAndWeekdayAlignment: Math.abs(bottom("#hour-chart") - bottom("#weekday-chart")),
                                heatmapAndComparisonAlignment: Math.abs(bottom("#listening-heatmap") - bottom("#weekday-comparison")),
                                extraRowAlignment: Math.abs(
                                  extra.querySelector(".panel").getBoundingClientRect().bottom
                                  - extra.querySelectorAll(".panel")[1].getBoundingClientRect().bottom
                                ),
                                finalExtra: extra.lastElementChild.getBoundingClientRect().width / extraRect.width,
                                calendarGap: extraRect.top - calendar.bottom
                              };
                            }"""
                        )
                        if (
                            habit_row_coverage["hourAndWeekday"] < 0.95
                            or habit_row_coverage["heatmapAndComparison"] < 0.95
                            or habit_row_coverage["finalExtra"] < 0.95
                            or habit_row_coverage["calendarGap"] < 16
                            or any(
                                habit_row_coverage[key] > 2
                                for key in (
                                    "hourAndWeekdayAlignment",
                                    "heatmapAndComparisonAlignment",
                                    "extraRowAlignment",
                                )
                            )
                        ):
                            raise AssertionError(
                                "Habit cards should align, use their row width, and keep section spacing; "
                                f"got {habit_row_coverage}."
                            )
                    if page.locator("#records-grid .record-card").count() != 4:
                        raise AssertionError("The four non-duplicated listening records should render.")
                    page.locator("#tab-summary").click()
                    page.wait_for_function(
                        "document.querySelector('#hero-plays').textContent === '1.234'"
                    )
                    if page.evaluate("window.scrollY") != 0:
                        raise AssertionError(
                            f"The dashboard scrolled while loading at {label}."
                        )
                    if page.locator(
                        ".overview-grid:not(.overview-grid--secondary) > .metric-card"
                    ).count() != 5:
                        raise AssertionError("The dashboard should show five primary metrics.")
                    if page.locator("#custom-range").count() != 1:
                        raise AssertionError("Custom date filters should use one popover.")
                    if is_mobile:
                        mobile_chart = page.evaluate(
                            """() => ({
                              summaryHeight: document.querySelector(
                                ".chart-data-details summary"
                              ).getBoundingClientRect().height,
                              xTickLimit: Chart.getChart("timeline-chart")
                                .options.scales.x.ticks.maxTicksLimit
                            })"""
                        )
                        if mobile_chart["summaryHeight"] < 44:
                            raise AssertionError(
                                f"Chart data disclosures are too small to tap: {mobile_chart}."
                            )
                        if mobile_chart["xTickLimit"] != 4:
                            raise AssertionError(
                                f"Mobile charts should show at most four X labels: {mobile_chart}."
                            )
                    custom_range = page.locator("#custom-range")
                    custom_range.locator("summary").evaluate(
                        "(summary) => { summary.click(); summary.focus(); }"
                    )
                    if not page.locator("#from-date").is_visible():
                        raise AssertionError("The custom date popover did not open.")
                    page.keyboard.press("Escape")
                    if custom_range.evaluate("(details) => details.open"):
                        raise AssertionError("Escape did not close the custom date popover.")
                    if page.locator("#from-date").is_visible():
                        raise AssertionError("The closed custom date popover remains visible.")
                    page.locator("#custom-range-toggle").evaluate("(summary) => summary.blur()")
                    if label == "desktop":
                        first_screen = page.evaluate(
                            """() => ({
                              tabsTop: document.querySelector(".section-nav")
                                .getBoundingClientRect().top,
                              heroHeight: document.querySelector(".hero")
                                .getBoundingClientRect().height,
                              nowPlayingHeight: document.querySelector(".now-playing-card")
                                .getBoundingClientRect().height,
                              appbarPosition: getComputedStyle(
                                document.querySelector(".appbar")
                              ).position,
                              primaryMetricColumns: getComputedStyle(
                                document.querySelector(
                                  ".overview-grid:not(.overview-grid--secondary)"
                                )
                              ).gridTemplateColumns.split(" ").length
                            })"""
                        )
                        if (
                            first_screen["tabsTop"] > 450
                            or first_screen["heroHeight"] > 140
                            or first_screen["nowPlayingHeight"] > 64
                            or first_screen["appbarPosition"] != "sticky"
                            or first_screen["primaryMetricColumns"] != 5
                        ):
                            raise AssertionError(
                                f"The desktop first-screen layout is too tall: {first_screen}"
                            )
                    page.screenshot(
                        path=str(output_dir / f"{label}-first-screen.png"),
                    )
                    more_metrics = page.locator(".more-metrics")
                    more_metrics.locator("summary").click()
                    if more_metrics.locator(".metric-card").count() != 7:
                        raise AssertionError("The expandable section should contain seven metrics.")
                    if not all(
                        more_metrics.locator(".metric-card").nth(index).is_visible()
                        for index in range(7)
                    ):
                        raise AssertionError("A secondary metric is hidden when expanded.")
                    more_metrics.locator("summary").click()
                    if label == "desktop":
                        page.wait_for_function(
                            "document.querySelector('#load-status').textContent === 'Actualizado'"
                        )
                        if not page.evaluate(
                            "localStorage.getItem('mss-dashboard-snapshot-v1')"
                        ):
                            raise AssertionError("The completed dashboard view was not saved.")
                        mock_state["hold"] = True
                        mock_state["total_plays"] = 4567
                        page.reload(wait_until="domcontentloaded")
                        page.wait_for_timeout(100)
                        loading_state = page.locator("#panel-summary .panel-state--loading")
                        loading_state.wait_for(state="visible")
                        if loading_state.locator(".panel-skeleton i").count() != 3:
                            raise AssertionError("Panel loading state did not render its skeleton.")
                        cached_text = page.locator("#hero-plays").text_content()
                        if cached_text != "1.234":
                            raise AssertionError(
                                "The previous dashboard snapshot was not shown while "
                                f"refreshing; current value: {cached_text!r}."
                            )
                        mock_state["hold"] = False
                        for held_route in mock_state["held_routes"]:
                            _mock_api_response(held_route, mock_state)
                        mock_state["held_routes"].clear()
                        page.wait_for_function(
                            "document.querySelector('#hero-plays').textContent === '4.567'"
                        )
                        if page.locator("#panel-summary .panel-state--loading").count():
                            raise AssertionError("The loading state remained after refreshing.")
                    for tab_id in tabs:
                        tab = page.locator(f"#{tab_id}")
                        tab.click()
                        tab.wait_for(state="visible")
                        if tab_id == "tab-explore":
                            page.wait_for_function(
                                """() => {
                                  const chart = window.Chart.getChart("enrichment-genres-chart");
                                  return chart && chart.data.datasets[0].data.some(value => value > 0);
                                }"""
                            )
                            if label == "desktop":
                                catalog_layout_coverage = page.evaluate(
                                    """() => {
                                      const layout = document.querySelector("#catalog-layout").getBoundingClientRect();
                                      const panels = [...document.querySelectorAll("#catalog-layout > .panel")];
                                      const bounds = panels.map(panel => panel.getBoundingClientRect());
                                      return {
                                        duration: bounds[0].width / layout.width,
                                        chartRows: [1, 3, 5].map(index =>
                                          (bounds[index].width + bounds[index + 1].width) / layout.width
                                        ),
                                        chartRowAlignment: [1, 3, 5].map(index =>
                                          Math.abs(bounds[index].bottom - bounds[index + 1].bottom)
                                        )
                                      };
                                    }"""
                                )
                                if (
                                    catalog_layout_coverage["duration"] < 0.95
                                    or any(ratio < 0.95 for ratio in catalog_layout_coverage["chartRows"])
                                    or any(delta > 2 for delta in catalog_layout_coverage["chartRowAlignment"])
                                ):
                                    raise AssertionError(
                                        "Catalog panels should fill and align their rows; "
                                        f"got {catalog_layout_coverage}."
                                    )
                                section_gaps = page.evaluate(
                                    """() => {
                                      const gap = (first, next) => {
                                        const a = document.querySelector(first).getBoundingClientRect();
                                        const b = document.querySelector(next).getBoundingClientRect();
                                        return b.top - a.bottom;
                                      };
                                      return {
                                        discoveryToCommunity: gap("#discovery", "#community"),
                                        communityToCatalog: gap("#community", "#catalog")
                                      };
                                    }"""
                                )
                                if any(gap < 16 for gap in section_gaps.values()):
                                    raise AssertionError(
                                        "Explore sections need consistent separation; "
                                        f"got {section_gaps}."
                                    )
                            discovery_width_ratio = page.locator(
                                "#new-artists-table"
                            ).evaluate(
                                """element => element.closest(".panel").getBoundingClientRect().width
                                  / document.querySelector("#panel-explore").getBoundingClientRect().width"""
                            )
                            if discovery_width_ratio < 0.95:
                                raise AssertionError(
                                    "The discovery table should use the full row; "
                                    f"got {discovery_width_ratio:.2%}."
                                )
                        if tab_id == "tab-reports":
                            page.locator("#history-tab-reports").click()
                            load_more = page.locator("#load-more-reports")
                            load_more.wait_for(state="visible", timeout=10_000)
                            load_more.evaluate("(button) => button.click()")
                            page.wait_for_function(
                                "document.querySelector('#report-history-count')"
                                ".textContent.includes('122 periodos cargados')"
                            )
                            report_column_layout = page.locator(
                                "#report-history-table"
                            ).evaluate(
                                """table => {
                                  const headers = [...table.querySelectorAll("thead th")];
                                  const cells = [...table.querySelector("tbody tr").children];
                                  const tableWidth = table.getBoundingClientRect().width;
                                  return {
                                    headerAlignment: headers.slice(1, 3)
                                      .map(cell => getComputedStyle(cell).textAlign),
                                    valueAlignment: cells.slice(1, 3)
                                      .map(cell => getComputedStyle(cell).textAlign),
                                    headerLeft: headers.slice(1, 3)
                                      .map(cell => cell.getBoundingClientRect().left),
                                    valueLeft: cells.slice(1, 3)
                                      .map(cell => cell.getBoundingClientRect().left),
                                    columnShares: cells.map(cell =>
                                      cell.getBoundingClientRect().width / tableWidth)
                                  };
                                }"""
                            )
                            if (
                                report_column_layout["headerAlignment"] != ["left", "left"]
                                or report_column_layout["valueAlignment"] != ["left", "left"]
                                or (
                                    width >= 720
                                    and (
                                        any(
                                            abs(header - value) > 1
                                            for header, value in zip(
                                                report_column_layout["headerLeft"],
                                                report_column_layout["valueLeft"],
                                            )
                                        )
                                        or any(
                                            not 0.15 <= share <= 0.35
                                            for share in report_column_layout["columnShares"][1:]
                                        )
                                    )
                                )
                            ):
                                raise AssertionError(
                                    "Report number content should start below its left-aligned "
                                    "heading with room between columns; "
                                    f"got {report_column_layout}."
                                )
                            report_requests: list[str] = []
                            page.on(
                                "request",
                                lambda request, queries=report_requests: queries.append(
                                    request.url
                                )
                                if "report-history" in request.url
                                else None,
                            )
                            page.locator("#report-period").select_option("quarter")
                            page.wait_for_function(
                                "document.querySelector('#report-history-count')"
                                ".textContent.includes('120 periodos cargados')"
                            )
                            if page.locator("#report-season-system").count():
                                raise AssertionError("Season definition selector should no longer be present.")
                            page.wait_for_function(
                                "document.querySelector('#report-history-table')"
                                ".textContent.includes('Invierno 2026')"
                            )
                            page.locator("#report-period").select_option("season")
                            page.wait_for_function(
                                "document.querySelector('#report-history-table')"
                                ".textContent.includes('Verano 2025/26')"
                            )
                            load_more.evaluate("(button) => button.click()")
                            page.wait_for_function(
                                "document.querySelector('#report-history-count')"
                                ".textContent.includes('122 periodos cargados')"
                            )
                            if (
                                not report_requests
                                or "period=season" not in report_requests[-1]
                                or "offset=120" not in report_requests[-1]
                                or "season_system" in report_requests[-1]
                            ):
                                raise AssertionError(
                                    "Astronomical season reports must paginate without a season-system selector."
                                )
                            mock_state["fail_path"] = "report-history"
                            page.locator("#report-period").select_option("year")
                            report_error = page.locator(
                                "#panel-reports .panel-state--error"
                            )
                            report_error.wait_for(state="visible", timeout=10_000)
                            if page.locator("#page-error").is_visible():
                                raise AssertionError(
                                    "Report failures should not be duplicated in the global error banner."
                                )
                            mock_state.pop("fail_path")
                            report_error.get_by_role(
                                "button", name="Reintentar"
                            ).click()
                            page.wait_for_function(
                                "document.querySelector('#report-history-count')"
                                ".textContent.includes('120 periodos cargados')"
                            )
                            if page.locator("#panel-reports .panel-state--error").count():
                                raise AssertionError(
                                    "The report error state remained after a successful retry."
                                )
                        page.wait_for_timeout(100)
                        page.evaluate("window.scrollTo(0, 0)")
                        page.wait_for_timeout(50)
                        layout = page.evaluate(
                            """() => {
                              const nav = document.querySelector(".section-nav").getBoundingClientRect();
                              const chips = document.querySelector(".period-chips");
                              const chipHeights = [...chips.children]
                                .map(chip => chip.getBoundingClientRect().height);
                              const tabButtonMinHeight = Math.min(
                                ...[...document.querySelectorAll(".tab-button")]
                                  .map((button) => button.getBoundingClientRect().height)
                              );
                              return {
                              width: document.documentElement.clientWidth,
                              scrollWidth: document.documentElement.scrollWidth,
                              navTop: nav.top,
                              navBottom: nav.bottom,
                              appbarTop: document.querySelector(".appbar").getBoundingClientRect().top,
                              scope: document.body.dataset.scope,
                              scopeBadgeVisible: getComputedStyle(
                                document.querySelector(".scope-badge")
                              ).display !== "none",
                              chipRowHeight: Math.max(...chipHeights),
                              chipCount: chips.children.length,
                              tabButtonMinHeight
                              };
                            }"""
                        )
                        if layout["scrollWidth"] > layout["width"]:
                            raise AssertionError(
                                f"Horizontal overflow at {label} {width}px: {layout}"
                            )
                        audit = _design_audit(page)
                        audit_failures = {
                            key: audit[key]
                            for key in ("clipped", "small", "tiny", "overlaps")
                            if audit[key]
                        }
                        if audit["hscroll"] > 0 or audit_failures:
                            raise AssertionError(
                                f"Design audit failed at {label} {width}px on {tab_id}: "
                                f"{audit}"
                            )
                        if is_mobile and (
                            layout["navTop"] < height - 120
                            or layout["navBottom"] > height
                        ):
                            raise AssertionError(
                                f"Mobile navigation is not anchored to the bottom: {layout}"
                            )
                        if is_mobile and (
                            layout["tabButtonMinHeight"] < 44
                            or (
                                layout["scope"] == "all"
                                and not layout["scopeBadgeVisible"]
                            )
                            or (
                                layout["scope"] != "all"
                                and (
                                    layout["chipCount"] != 8
                                    or layout["chipRowHeight"] < 34
                                )
                            )
                        ):
                            raise AssertionError(
                                f"Mobile controls are clipped or too small to tap: {layout}"
                            )
                        if is_mobile and tab_id == "tab-rankings":
                            rank_list = page.locator("#top-artists-table .rank-list")
                            rank_metrics = rank_list.evaluate(
                                """list => ({
                                  rows: list.children.length,
                                  height: list.getBoundingClientRect().height,
                                  maxRowHeight: Math.max(...[...list.children]
                                    .map(row => row.getBoundingClientRect().height))
                                })"""
                            )
                            rank_link_height = page.locator(
                                "#top-artists-table .entity-link"
                            ).first.evaluate(
                                "element => element.getBoundingClientRect().height"
                            )
                            if rank_link_height < 44:
                                raise AssertionError(
                                    "Ranking names must have a 44px touch target; "
                                    f"measured {rank_link_height}px."
                                )
                            if (
                                rank_metrics["rows"] != 20
                                or rank_metrics["height"] > 1100
                                or rank_metrics["maxRowHeight"] > 56
                            ):
                                raise AssertionError(
                                    "Mobile top-20 rankings must fit within 1,100px "
                                    f"with rows no taller than 56px: {rank_metrics}."
                                )
                        if custom_range.evaluate("(details) => details.open"):
                            raise AssertionError(
                                f"The custom date popover reopened unexpectedly at {label}."
                            )
                        page.screenshot(
                            path=str(output_dir / f"{label}-{tab_id.removeprefix('tab-')}.png"),
                        )
                        if width >= 720:
                            current_top = layout["appbarTop"]
                            expected_top = appbar_tops.setdefault(label, current_top)
                            if current_top != expected_top:
                                raise AssertionError(
                                    "The application bar moved vertically between tabs: "
                                    f"{expected_top}px vs {current_top}px at {width}px."
                                )

                    page.locator("#settings-button").click()
                    page.locator("#panel-settings").wait_for(state="visible")
                    if page.locator(".appbar").is_visible():
                        raise AssertionError("The application bar should be replaced by the settings toolbar.")
                    if page.locator("#panel-settings .settings-toolbar").count() != 1:
                        raise AssertionError("Settings should show its own action toolbar.")
                    page.locator("#settings-tab-quality").click()
                    if not page.locator("#settings-view-quality").is_visible():
                        raise AssertionError("The settings quality view did not open.")
                    page.locator("#settings-back").click()
                    page.locator("#panel-settings").wait_for(state="hidden")
                    if not page.locator(".appbar").is_visible():
                        raise AssertionError("The application bar did not return after leaving settings.")
                    mock_state["now_playing_playing"] = False
                    page.wait_for_function(
                        """() => document.querySelector("#now-playing-card").hidden
                          && document.querySelector("#now-playing-popover").hidden""",
                        timeout=5_000,
                    )
                    mock_state["now_playing_playing"] = True
                    page.wait_for_function(
                        """() => !document.querySelector("#now-playing-card").hidden
                          && !document.querySelector("#now-playing-popover").hidden""",
                        timeout=5_000,
                    )

                page.set_viewport_size({"width": 1440, "height": 900})
                page.locator("#tab-rankings").click()
                page.locator("#top-artists-table .entity-link").first.wait_for(state="visible")
                for theme in ("dark", "light"):
                    if page.locator("html").get_attribute("data-theme") != theme:
                        page.locator("#theme-button").click()
                        page.wait_for_timeout(250)
                    page.locator("#tab-rhythm").click()
                    page.locator("#records-grid .record-value").first.wait_for(state="visible")
                    record_contrast = page.locator("#records-grid .record-value").first.evaluate(
                        """element => ({
                          foreground: getComputedStyle(element).color,
                          background: getComputedStyle(element.closest(".record-card")).backgroundColor
                        })"""
                    )
                    if _contrast_ratio(
                        record_contrast["foreground"],
                        record_contrast["background"],
                    ) < 4.5:
                        raise AssertionError(f"Record text contrast is below 4.5:1 in {theme} mode.")
                    page.locator("#tab-rankings").click()
                    page.locator("#top-artists-table .entity-link").first.wait_for(state="visible")
                    page.locator("#custom-range-toggle").evaluate(
                        "(summary) => { summary.click(); summary.focus(); }"
                    )
                    page.keyboard.press("Escape")
                    contrast_samples = page.evaluate(
                        """() => {
                          const selectors = [
                            ".metric-label", ".metric-note", ".record-label",
                            ".record-value", ".entity-link", ".rank-cell",
                            ".tab-button", ".custom-range > summary"
                          ];
                          function effectiveBackground(element) {
                            const layers = [];
                            for (let node = element; node; node = node.parentElement) {
                              const color = getComputedStyle(node).backgroundColor;
                              const values = color.match(/[\\d.]+/g)?.map(Number);
                              if (!values || values.length < 3) continue;
                              const alpha = values.length > 3 ? values[3] : 1;
                              const channels = values.slice(0, 3).map(value =>
                                color.startsWith("color(srgb") ? value * 255 : value
                              );
                              if (alpha > 0) layers.push([...channels, alpha]);
                              if (alpha === 1) break;
                            }
                            let color = [0, 0, 0];
                            for (const [red, green, blue, alpha] of layers.reverse()) {
                              color = [
                                red * alpha + color[0] * (1 - alpha),
                                green * alpha + color[1] * (1 - alpha),
                                blue * alpha + color[2] * (1 - alpha)
                              ];
                            }
                            return `rgb(${color.map(Math.round).join(", ")})`;
                          }
                          const text = selectors.flatMap(selector =>
                            [...document.querySelectorAll(selector)]
                              .filter(element => element.getClientRects().length)
                              .map(element => ({
                                selector,
                                foreground: getComputedStyle(element).color,
                                background: effectiveBackground(element)
                              }))
                          );
                          const focus = document.querySelector("#custom-range-toggle");
                          const focusStyle = getComputedStyle(focus);
                          return {
                            text,
                            focus: {
                              style: focusStyle.outlineStyle,
                              foreground: focusStyle.outlineColor,
                              background: effectiveBackground(focus)
                            }
                          };
                        }"""
                    )
                    if not contrast_samples["text"]:
                        raise AssertionError(f"No visible text was checked in {theme} mode.")
                    low_contrast = [
                        sample
                        for sample in contrast_samples["text"]
                        if _contrast_ratio(sample["foreground"], sample["background"]) < 4.5
                    ]
                    if low_contrast:
                        theme_debug = page.evaluate(
                            """() => ({
                              theme: document.documentElement.dataset.theme,
                              rootBackground: getComputedStyle(document.documentElement)
                                .getPropertyValue("--bg").trim(),
                              rootSurface: getComputedStyle(document.documentElement)
                                .getPropertyValue("--surface").trim(),
                              bodyBackground: getComputedStyle(document.body).backgroundColor,
                              navBackground: getComputedStyle(
                                document.querySelector(".section-nav")
                              ).backgroundColor
                            })"""
                        )
                        raise AssertionError(
                            f"Text contrast below 4.5:1 in {theme} mode: "
                            f"{low_contrast[:5]} ({theme_debug})"
                        )
                    focus_sample = contrast_samples["focus"]
                    if (
                        focus_sample["style"] == "none"
                        or _contrast_ratio(
                            focus_sample["foreground"],
                            focus_sample["background"],
                        ) < 3
                    ):
                        raise AssertionError(f"Focus ring contrast is below 3:1 in {theme} mode.")
                    page.locator("#custom-range-toggle").evaluate("(summary) => summary.blur()")

                page.locator("#tab-rhythm").click()
                page.wait_for_function(
                    "document.querySelector('#load-status').textContent === 'Actualizado'"
                )
                mock_state["fail_path"] = "summary"
                page.locator("#refresh-button").click()
                error_state = page.locator("#panel-rhythm .panel-state--error")
                error_state.wait_for(state="visible")
                if not error_state.get_attribute("role") == "alert":
                    raise AssertionError("Panel errors must be announced to assistive technology.")
                if page.locator("#page-error").is_visible():
                    raise AssertionError(
                        "Panel failures should not be duplicated in the global error banner."
                    )
                mock_state.pop("fail_path")
                error_state.get_by_role("button", name="Reintentar").click()
                page.wait_for_function(
                    "document.querySelector('#load-status').textContent === 'Actualizado'"
                )
                if page.locator("#panel-rhythm .panel-state--error").count():
                    raise AssertionError("The error state remained after a successful retry.")

                if page_errors:
                    raise AssertionError(
                        "Uncaught browser errors: " + "; ".join(page_errors)
                    )

                poll_page = browser.new_page()
                poll_page.add_init_script(
                    "localStorage.setItem('mss-api-key', 'visual-smoke-key');"
                )
                poll_state: dict[str, Any] = {
                    "hold": False,
                    "held_routes": [],
                    "total_plays": 1234,
                    "now_playing_calls": 0,
                }
                poll_page.route(
                    "**/api/**",
                    lambda route: _mock_api_response(route, poll_state),
                )
                poll_page.route("https://**/*", lambda route: route.abort())
                poll_page.clock.install()
                poll_page.goto(url, wait_until="domcontentloaded")
                poll_page.wait_for_function(
                    "document.querySelector('#now-playing-track')"
                    ".textContent === 'Test Song'"
                )
                if poll_state["now_playing_calls"] != 1:
                    raise AssertionError("Now playing should load once when the dashboard opens.")
                poll_page.wait_for_timeout(50)
                poll_page.clock.fast_forward(900)
                if poll_state["now_playing_calls"] != 1:
                    raise AssertionError(
                        "Now playing refreshed before one second elapsed: "
                        f"{poll_state['now_playing_calls']} requests."
                    )
                with poll_page.expect_request("**/api/now-playing*"):
                    poll_page.clock.fast_forward(100)
                poll_page.wait_for_timeout(20)
                if poll_state["now_playing_calls"] != 2:
                    raise AssertionError(
                        "Now playing did not refresh after one second: "
                        f"{poll_state['now_playing_calls']} requests."
                    )
                poll_page.evaluate(
                    """() => {
                      Object.defineProperty(document, "hidden", {
                        configurable: true,
                        get: () => true
                      });
                      document.dispatchEvent(new Event("visibilitychange"));
                    }"""
                )
                poll_page.clock.fast_forward(60_000)
                if poll_state["now_playing_calls"] != 2:
                    raise AssertionError("Now playing polled while the tab was hidden.")
                with poll_page.expect_request("**/api/now-playing*"):
                    poll_page.evaluate(
                        """() => {
                          Object.defineProperty(document, "hidden", {
                            configurable: true,
                            get: () => false
                          });
                          document.dispatchEvent(new Event("visibilitychange"));
                        }"""
                    )
                poll_page.wait_for_timeout(20)
                if poll_state["now_playing_calls"] != 3:
                    raise AssertionError(
                        "Now playing did not refresh when the tab became visible: "
                        f"{poll_state['now_playing_calls']} requests."
                    )
                poll_state["now_playing_error"] = True
                with poll_page.expect_request("**/api/now-playing*"):
                    poll_page.evaluate(
                        'document.dispatchEvent(new Event("visibilitychange"))'
                    )
                poll_page.wait_for_function(
                    "document.querySelector('#now-playing-status')"
                    ".textContent === 'No se pudo actualizar'"
                )
                for failure_number, delay in enumerate(
                    (2_000, 4_000, 6_000, 6_000),
                    start=1,
                ):
                    expected_calls = 3 + failure_number
                    poll_page.clock.fast_forward(delay - 100)
                    if poll_state["now_playing_calls"] != expected_calls:
                        raise AssertionError(
                            "Now playing retried before its backoff elapsed: "
                            f"{poll_state['now_playing_calls']} requests."
                        )
                    with poll_page.expect_request("**/api/now-playing*"):
                        poll_page.clock.fast_forward(100)
                    poll_page.wait_for_timeout(20)
                    if poll_state["now_playing_calls"] != expected_calls + 1:
                        raise AssertionError(
                            "Now playing did not follow its capped exponential backoff."
                        )
                page.locator("#logout-button").click()
                if page.evaluate(
                    "localStorage.getItem('mss-dashboard-snapshot-v1') !== null"
                ):
                    raise AssertionError("Logging out did not clear the local dashboard snapshot.")
            finally:
                browser.close()
    finally:
        server.should_exit = True
        server_thread.join(timeout=10)
        if server_thread.is_alive():
            raise RuntimeError("The local dashboard server did not stop.")
    print(f"Saved {len(tabs) * len(viewports) + len(viewports)} screenshots to {output_dir}")


if __name__ == "__main__":
    main()
