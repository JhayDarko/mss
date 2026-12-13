"""Synchronize ListenBrainz history into the local Supabase database."""

from __future__ import annotations

import argparse
import csv
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config import load_env_file
from scripts.import_csv import import_csv

LISTENBRAINZ_API = "https://api.listenbrainz.org"
STATE_PATH = PROJECT_ROOT / ".listenbrainz_sync.json"
SYNC_CSV_PATH = PROJECT_ROOT / "out" / "listenbrainz_sync.csv"
USER_AGENT = "mss-listenbrainz-sync/1.0"


def _request(
    method: str,
    path: str,
    token: str | None = None,
    *,
    body: dict[str, Any] | None = None,
) -> Any:
    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if token:
        headers["Authorization"] = f"Token {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        LISTENBRAINZ_API + path,
        data=data,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            content_type = response.headers.get("Content-Type", "")
            payload = response.read()
            if "application/zip" in content_type:
                return payload
            return json.loads(payload.decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"ListenBrainz respondió HTTP {error.code}: {detail[:500]}"
        ) from None
    except urllib.error.URLError as error:
        raise RuntimeError(f"No se pudo conectar con ListenBrainz: {error.reason}") from None


def _load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {}
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _save_state(state: dict[str, Any]) -> None:
    STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, sort_keys=True),
        encoding="utf-8",
    )


def _download_archive(path: str, token: str, destination: Path) -> bytes:
    headers = {
        "Accept": "application/zip",
        "Authorization": f"Token {token}",
        "User-Agent": USER_AGENT,
    }
    last_error: Exception | None = None
    for attempt in range(3):
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix(destination.suffix + f".part{attempt}")
        if temporary.exists():
            temporary.unlink()
        try:
            request = urllib.request.Request(
                LISTENBRAINZ_API + path,
                headers=headers,
                method="GET",
            )
            with (
                urllib.request.urlopen(request, timeout=180) as response,
                temporary.open("wb") as handle,
            ):
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
            with zipfile.ZipFile(temporary, "r") as archive:
                bad_member = archive.testzip()
                if bad_member is not None:
                    raise zipfile.BadZipFile(
                        f"Archivo ZIP incompleto: {bad_member}"
                    )
            if temporary.exists():
                temporary.replace(destination)
            return destination.read_bytes()
        except (urllib.error.URLError, http.client.IncompleteRead, zipfile.BadZipFile, OSError) as error:
            last_error = error
            if temporary.exists():
                temporary.unlink(missing_ok=True)
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(
        f"No se pudo descargar el ZIP completo: {last_error}"
    ) from None


def _download_full_export(token: str) -> list[dict[str, Any]]:
    export = _request("POST", "/1/export/", token)
    export_id = export.get("export_id")
    if export_id is None:
        raise RuntimeError("ListenBrainz no devolvió un export_id.")
    state = _load_state()
    state["export_id"] = export_id
    _save_state(state)

    while True:
        status = _request("GET", f"/1/export/{export_id}", token)
        export_status = status.get("status")
        if export_status == "completed":
            break
        if export_status == "failed":
            raise RuntimeError(
                status.get("progress") or "El export de ListenBrainz falló."
            )
        time.sleep(30)

    archive_path = PROJECT_ROOT / "out" / f"listenbrainz_export_{export_id}.zip"
    _download_archive(
        f"/1/export/{export_id}/download",
        token,
        archive_path,
    )

    listens: list[dict[str, Any]] = []
    with zipfile.ZipFile(archive_path, "r") as zip_file:
        listen_files = [
            name
            for name in zip_file.namelist()
            if name.startswith("listens/") and name.endswith(".jsonl")
        ]
        if not listen_files:
            raise RuntimeError("El ZIP no contiene listens/<year>/<month>.jsonl.")
        for name in listen_files:
            with zip_file.open(name) as handle:
                for raw_line in handle:
                    if raw_line.strip():
                        listens.append(json.loads(raw_line.decode("utf-8")))
    return listens


def _resume_existing_export(token: str) -> list[dict[str, Any]] | None:
    exports = _request("GET", "/1/export/list", token)
    if not isinstance(exports, list):
        return None
    for export in exports:
        if export.get("status") not in {"waiting", "in_progress", "completed"}:
            continue
        if export.get("start_time") is not None or export.get("end_time") is not None:
            continue
        export_id = export.get("export_id")
        if export_id is not None:
            state = _load_state()
            state["export_id"] = export_id
            _save_state(state)
            return _download_full_export_status(token, export_id)
    return None


def _download_full_export_status(
    token: str,
    export_id: int,
) -> list[dict[str, Any]]:
    state = _load_state()
    state["export_id"] = export_id
    _save_state(state)
    while True:
        status = _request("GET", f"/1/export/{export_id}", token)
        export_status = status.get("status")
        if export_status == "completed":
            break
        if export_status == "failed":
            raise RuntimeError(status.get("progress") or "El export falló.")
        time.sleep(30)
    archive_path = PROJECT_ROOT / "out" / f"listenbrainz_export_{export_id}.zip"
    _download_archive(
        f"/1/export/{export_id}/download",
        token,
        archive_path,
    )
    listens: list[dict[str, Any]] = []
    with zipfile.ZipFile(archive_path, "r") as zip_file:
        for name in zip_file.namelist():
            if name.startswith("listens/") and name.endswith(".jsonl"):
                with zip_file.open(name) as handle:
                    for raw_line in handle:
                        if raw_line.strip():
                            listens.append(json.loads(raw_line.decode("utf-8")))
    return listens


def _fetch_incremental(username: str, cursor: int) -> list[dict[str, Any]]:
    listens: list[dict[str, Any]] = []
    max_ts: int | None = None
    while True:
        params: dict[str, Any] = {"count": 1000}
        if max_ts is None:
            params["min_ts"] = cursor
        else:
            params["max_ts"] = max_ts
        path = (
            f"/1/user/{urllib.parse.quote(username)}/listens?"
            + urllib.parse.urlencode(params)
        )
        response = _request("GET", path)
        payload = response.get("payload", {})
        batch = payload.get("listens", [])
        if not batch:
            break
        for listen in batch:
            listened_at = listen.get("listened_at")
            if isinstance(listened_at, int) and listened_at > cursor:
                listens.append(listen)
        oldest = min(
            (
                listen["listened_at"]
                for listen in batch
                if isinstance(listen.get("listened_at"), int)
            ),
            default=None,
        )
        if len(batch) < 1000 or oldest is None or oldest <= cursor:
            break
        max_ts = oldest - 1
    return listens


def _listen_rows(listens: Iterable[dict[str, Any]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    seen: set[tuple[int, str, str | None, str]] = set()
    for listen in listens:
        listened_at = listen.get("listened_at")
        metadata = listen.get("track_metadata")
        if not isinstance(metadata, dict):
            continue
        artist = metadata.get("artist_name")
        track = metadata.get("track_name")
        if isinstance(listened_at, bool) or not isinstance(listened_at, (int, float)):
            continue
        if not float(listened_at).is_integer():
            continue
        listened_at = int(listened_at)
        if not isinstance(artist, str) or not artist.strip():
            continue
        if not isinstance(track, str) or not track.strip():
            continue
        release = metadata.get("release_name")
        album = release.strip() if isinstance(release, str) and release.strip() else ""
        key = (listened_at, artist, album or None, track)
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "uts": str(listened_at),
                "utc_time": "",
                "artist": artist,
                "artist_mbid": "",
                "album": album,
                "album_mbid": "",
                "track": track,
                "track_mbid": "",
            }
        )
    return rows


def _write_sync_csv(rows: Iterable[dict[str, str]]) -> None:
    SYNC_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = (
        "uts",
        "utc_time",
        "artist",
        "artist_mbid",
        "album",
        "album_mbid",
        "track",
        "track_mbid",
    )
    with SYNC_CSV_PATH.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sincroniza el historial de ListenBrainz con Supabase."
    )
    parser.add_argument("--username", default=None)
    parser.add_argument("--token", default=None)
    parser.add_argument(
        "--full-export",
        action="store_true",
        help="Descarga el historial completo mediante el export API.",
    )
    args = parser.parse_args(argv)

    load_env_file(PROJECT_ROOT / ".env")
    username = args.username or os.environ.get("LISTENBRAINZ_USERNAME")
    token = args.token or os.environ.get("LISTENBRAINZ_TOKEN")
    database_url = os.environ.get("DATABASE_URL_ADMIN")
    if not username:
        print("LISTENBRAINZ_USERNAME no está configurada.", file=sys.stderr)
        return 2
    if not database_url:
        print("DATABASE_URL_ADMIN no está configurada.", file=sys.stderr)
        return 2

    state = _load_state()
    if args.full_export:
        if not token:
            print("LISTENBRAINZ_TOKEN no está configurada.", file=sys.stderr)
            return 2
        existing = _resume_existing_export(token)
        listens = existing if existing is not None else _download_full_export(token)
        mode = "export completo"
    else:
        cursor = int(state.get("latest_listened_at") or 0)
        listens = _fetch_incremental(username, cursor)
        mode = "actualizaciones"

    rows = _listen_rows(listens)
    if not rows:
        print(f"Sin nuevas escuchas ({mode}).")
        return 0

    _write_sync_csv(rows)
    summary = import_csv(SYNC_CSV_PATH, database_url)
    latest = max(int(row["uts"]) for row in rows)
    state["latest_listened_at"] = max(
        latest,
        int(state.get("latest_listened_at") or 0),
    )
    state["last_sync"] = int(time.time())
    state["username"] = username
    state["export_id"] = state.get("export_id")
    _save_state(state)

    print(f"Modo: {mode}")
    print(f"Escuchas recibidas: {len(rows)}")
    print(f"Reproducciones nuevas: {summary.new_plays}")
    print(f"Reproducciones duplicadas: {summary.duplicate_plays}")
    print(f"Última escuchada: {latest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
