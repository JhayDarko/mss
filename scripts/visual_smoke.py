"""Capture desktop/mobile screenshots; first run `python -m playwright install chromium`."""

from __future__ import annotations

import socket
import sys
import threading
import time
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import uvicorn
from playwright.sync_api import Route, sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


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
    path = urlsplit(route.request.url).path.removeprefix("/api/")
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
        summary_body = (
            '{"total_plays":0,"unique_artists":0,"unique_tracks":0,'
            '"unique_albums":0,"active_days":0,"calendar_span_days":0,'
            '"average_plays_per_active_day":0,"average_plays_per_calendar_day":0,'
            '"median_plays_per_active_day":0,"repeat_share_percent":0,'
            '"repeat_plays":0,"plays_per_unique_track":0,"discovery_share_percent":0,'
            '"discovery_plays":0,"repeat_artist_plays":0,"top10_artist_share_percent":0,'
            '"top10_artist_plays":0,"single_track_artists":0}'
        ).replace('"total_plays":0', f'"total_plays":{state["total_plays"]}', 1)
        route.fulfill(
            status=200,
            content_type="application/json",
            body=summary_body,
        )
        return
    if path == "timeline":
        route.fulfill(status=200, content_type="application/json", json=[])
        return
    if path == "activity":
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "by_hour": [],
                "by_weekday": [],
                "heatmap": [],
                "weekday_comparison": [],
            },
        )
        return
    if path == "records":
        route.fulfill(
            status=200,
            content_type="application/json",
            json={
                "day": None,
                "month": None,
                "year": None,
                "hour": None,
                "weekday": None,
                "most_artists_day": None,
            },
        )
        return
    if path == "recap":
        route.fulfill(status=200, content_type="application/json", body="[]")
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
