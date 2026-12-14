"""Capture desktop/mobile screenshots; first run `python -m playwright install chromium`."""

from __future__ import annotations

import socket
import sys
import threading
import time
import urllib.request
from datetime import date
from pathlib import Path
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


def _mock_api_response(route: Route) -> None:
    path = urlsplit(route.request.url).path.removeprefix("/api/")
    if path == "now-playing":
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
            body=(
                '{"total_plays":0,"unique_artists":0,"unique_tracks":0,'
                '"unique_albums":0,"active_days":0,"calendar_span_days":0,'
                '"average_plays_per_active_day":0,"average_plays_per_calendar_day":0,'
                '"median_plays_per_active_day":0,"repeat_share_percent":0,'
                '"repeat_plays":0,"plays_per_unique_track":0,"discovery_share_percent":0,'
                '"discovery_plays":0,"repeat_artist_plays":0,"top10_artist_share_percent":0,'
                '"top10_artist_plays":0,"single_track_artists":0}'
            ),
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
                )
                page.route("**/api/**", _mock_api_response)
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
                    ("mobile", 390, 844),
                ):
                    page.set_viewport_size({"width": width, "height": height})
                    page.goto(url, wait_until="domcontentloaded")
                    page.wait_for_function(
                        "document.querySelector('#now-playing-track')"
                        ".textContent === 'Test Song'"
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
                              return {
                              width: document.documentElement.clientWidth,
                              scrollWidth: document.documentElement.scrollWidth,
                              navTop: nav.top,
                              navBottom: nav.bottom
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
                        page.screenshot(
                            path=str(output_dir / f"{label}-{tab_id.removeprefix('tab-')}.png"),
                        )

                if page_errors:
                    raise AssertionError(
                        "Uncaught browser errors: " + "; ".join(page_errors)
                    )
            finally:
                browser.close()
    finally:
        server.should_exit = True
        server_thread.join(timeout=10)
        if server_thread.is_alive():
            raise RuntimeError("The local dashboard server did not stop.")
    print(f"Saved 10 screenshots to {output_dir}")


if __name__ == "__main__":
    main()
