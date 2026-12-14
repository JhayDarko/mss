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


def _mock_api_response(route: Route, state: dict[str, Any]) -> None:
    if state["hold"]:
        state["held_routes"].append(route)
        return
    parsed_url = urlsplit(route.request.url)
    path = parsed_url.path.removeprefix("/api/")
    query = parse_qs(parsed_url.query)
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
                "playing": True,
                "artist": "Test Artist",
                "track": "Test Song",
                "album": "Test Album",
            },
        )
        return
    if path == "summary":
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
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
            },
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
        if entity == "artist":
            rows = [{"name": long_artist, "plays": 146, "rank_value": 146,
                     "active_days": 42, "tracks": 18, "albums": 7}]
        elif entity == "track":
            rows = [{"title": "Una canción con un título lo bastante largo para probar el diseño",
                     "artists": [long_artist], "plays": 38, "rank_value": 38,
                     "active_days": 19}]
        else:
            rows = [{"album": "Un álbum con un nombre largo para comprobar el ajuste",
                     "artists": [long_artist], "plays": 74, "rank_value": 74, "tracks": 12}]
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
                "release_types": [{"release_type": "album", "plays": 640, "tracks": 203}],
            },
        )
        return
    if path == "report-history":
        offset = int(parse_qs(urlsplit(route.request.url).query).get("offset", ["0"])[0])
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
            rows.append(
                {
                    "period_start": date(year, month, 1).isoformat(),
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
                    "localStorage.setItem('mss-active-tab', 'tab-rhythm');"
                )
                mock_state: dict[str, Any] = {
                    "hold": False,
                    "held_routes": [],
                    "total_plays": 1234,
                    "now_playing_calls": 0,
                }
                page.route(
                    "**/api/**",
                    lambda route: _mock_api_response(route, mock_state),
                )
                page.route("https://**/*", lambda route: route.abort())
                page_errors: list[str] = []
                page.on("pageerror", lambda error: page_errors.append(str(error)))

                tabs = (
                    "tab-rhythm",
                    "tab-rankings",
                    "tab-reports",
                    "tab-explore",
                    "tab-insights",
                )
                for label, width, height in (
                    ("desktop", 1440, 900),
                    ("mobile", 393, 873),
                ):
                    if label == "mobile":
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
                    if page.locator("#records-grid .record-card").count() != 4:
                        raise AssertionError("The four non-duplicated listening records should render.")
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
                    custom_range = page.locator("#custom-range")
                    custom_range.locator("summary").click()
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
                              filterPosition: getComputedStyle(
                                document.querySelector(".filters")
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
                            or first_screen["filterPosition"] != "sticky"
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
                    for tab_id in tabs:
                        tab = page.locator(f"#{tab_id}")
                        tab.click()
                        tab.wait_for(state="visible")
                        if tab_id == "tab-reports":
                            load_more = page.locator("#load-more-reports")
                            load_more.wait_for(state="visible", timeout=10_000)
                            load_more.evaluate("(button) => button.click()")
                            page.wait_for_function(
                                "document.querySelector('#report-history-count')"
                                ".textContent.includes('122 periodos cargados')"
                            )
                        page.wait_for_timeout(100)
                        layout = page.evaluate(
                            """() => {
                              const nav = document.querySelector(".section-nav").getBoundingClientRect();
                              const chips = document.querySelector(".period-chips");
                              const chipsRect = chips.getBoundingClientRect();
                              const quickPeriodsVisible = [...chips.children].every((chip) => {
                                const rect = chip.getBoundingClientRect();
                                return rect.left >= chipsRect.left && rect.right <= chipsRect.right;
                              });
                              const tabButtonMinHeight = Math.min(
                                ...[...document.querySelectorAll(".tab-button")]
                                  .map((button) => button.getBoundingClientRect().height)
                              );
                              return {
                              width: document.documentElement.clientWidth,
                              scrollWidth: document.documentElement.scrollWidth,
                              navTop: nav.top,
                              navBottom: nav.bottom,
                              quickPeriodsVisible,
                              tabButtonMinHeight
                              };
                            }"""
                        )
                        if layout["scrollWidth"] > layout["width"]:
                            raise AssertionError(
                                f"Horizontal overflow at {label} {width}px: {layout}"
                            )
                        if label == "mobile" and (
                            layout["navTop"] < height - 120
                            or layout["navBottom"] > height
                        ):
                            raise AssertionError(
                                f"Mobile navigation is not anchored to the bottom: {layout}"
                            )
                        if label == "mobile" and (
                            not layout["quickPeriodsVisible"]
                            or layout["tabButtonMinHeight"] < 44
                        ):
                            raise AssertionError(
                                f"Mobile controls are clipped or too small to tap: {layout}"
                            )
                        if custom_range.evaluate("(details) => details.open"):
                            raise AssertionError(
                                f"The custom date popover reopened unexpectedly at {label}."
                            )
                        page.screenshot(
                            path=str(output_dir / f"{label}-{tab_id.removeprefix('tab-')}.png"),
                        )

                page.set_viewport_size({"width": 1440, "height": 900})
                page.locator("#tab-rankings").click()
                page.locator("#top-artists-table .entity-link").wait_for(state="visible")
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
                    page.locator("#top-artists-table .entity-link").wait_for(state="visible")
                    page.locator("#custom-range-toggle").click()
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
                poll_page.clock.fast_forward(9_000)
                if poll_state["now_playing_calls"] != 1:
                    raise AssertionError(
                        "Now playing refreshed before ten seconds elapsed: "
                        f"{poll_state['now_playing_calls']} requests."
                    )
                with poll_page.expect_request("**/api/now-playing*"):
                    poll_page.clock.fast_forward(1_000)
                poll_page.wait_for_timeout(20)
                if poll_state["now_playing_calls"] != 2:
                    raise AssertionError(
                        "Now playing did not refresh after ten seconds: "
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
                    (20_000, 40_000, 60_000, 60_000),
                    start=1,
                ):
                    expected_calls = 3 + failure_number
                    poll_page.clock.fast_forward(delay - 1_000)
                    if poll_state["now_playing_calls"] != expected_calls:
                        raise AssertionError(
                            "Now playing retried before its backoff elapsed: "
                            f"{poll_state['now_playing_calls']} requests."
                        )
                    with poll_page.expect_request("**/api/now-playing*"):
                        poll_page.clock.fast_forward(1_000)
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
    print(f"Saved {len(tabs) * 2 + 2} screenshots to {output_dir}")


if __name__ == "__main__":
    main()
