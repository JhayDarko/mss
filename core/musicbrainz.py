"""Rate-limited MusicBrainz search helpers."""

from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

MUSICBRAINZ_API = "https://musicbrainz.org/ws/2"
USER_AGENT = "mss-music-enrichment/1.0 (https://github.com/JhayDarko/mss)"
MIN_REQUEST_INTERVAL = 1.1
_last_request_at = 0.0
_request_rate_limiter: Callable[[], None] | None = None


def configure_request_rate_limiter(
    limiter: Callable[[], None] | None,
) -> None:
    global _request_rate_limiter
    _request_rate_limiter = limiter


def _key(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).casefold()
    value = "".join(character for character in value if not unicodedata.combining(character))
    return " ".join(
        "".join(character if character.isalnum() else " " for character in value).split()
    )


def _phrase(value: str) -> str:
    escaped = re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", value.strip())
    return f'"{escaped}"'


def _request_json(path: str, parameters: dict[str, str]) -> dict[str, Any]:
    global _last_request_at
    parameters.setdefault("fmt", "json")
    encoded_parameters = urllib.parse.urlencode(parameters)
    request = urllib.request.Request(
        f"{MUSICBRAINZ_API}/{path}?{encoded_parameters}",
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    )
    for attempt in range(4):
        if _request_rate_limiter is not None:
            _request_rate_limiter()
        else:
            wait = MIN_REQUEST_INTERVAL - (time.monotonic() - _last_request_at)
            if wait > 0:
                time.sleep(wait)
            _last_request_at = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict):
                raise TypeError("MusicBrainz devolvió una respuesta no válida.")
            return payload
        except urllib.error.HTTPError as error:
            if error.code not in {429, 503} or attempt == 3:
                detail = error.read().decode("utf-8", errors="replace")
                raise RuntimeError(
                    f"MusicBrainz respondió HTTP {error.code}: {detail[:300]}"
                ) from None
            retry_after = error.headers.get("Retry-After")
            try:
                delay = float(retry_after) if retry_after else 30 * (attempt + 1)
            except ValueError:
                delay = 30 * (attempt + 1)
            time.sleep(max(delay, 1.0))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if attempt == 3:
                reason = (
                    error.reason
                    if isinstance(error, urllib.error.URLError)
                    else error
                )
                raise RuntimeError(
                    f"No se pudo conectar con MusicBrainz: {reason}"
                ) from None
            time.sleep(5 * (attempt + 1))
    raise RuntimeError("MusicBrainz no respondió después de los reintentos.")


def _search(entity: str, query: str, limit: int = 5) -> list[dict[str, Any]]:
    payload = _request_json(
        f"{entity}/",
        {"query": query, "limit": str(limit)},
    )
    items = payload.get(f"{entity}s", [])
    return [item for item in items if isinstance(item, dict)]


def search_recordings(
    title: str,
    artist_names: list[str],
    *,
    limit: int = 5,
) -> list[dict[str, Any]]:
    query = f"recording:{_phrase(title)}"
    if artist_names:
        query += " AND artist:" + _phrase(" ".join(artist_names))
    return _search("recording", query, limit)


def search_artists(name: str, *, limit: int = 5) -> list[dict[str, Any]]:
    return _search("artist", f"artist:{_phrase(name)}", limit)


def lookup_recording(mbid: str) -> dict[str, Any]:
    return _request_json(
        f"recording/{urllib.parse.quote(mbid, safe='')}",
        {"inc": "artist-credits+releases+release-groups+tags+genres"},
    )


def lookup_artist(mbid: str) -> dict[str, Any]:
    return _request_json(
        f"artist/{urllib.parse.quote(mbid, safe='')}",
        {"inc": "aliases+tags+genres"},
    )


def recording_candidate(
    candidate: dict[str, Any],
    *,
    title: str,
    artist_names: list[str],
    release: str | None,
    search_form: str,
) -> dict[str, Any]:
    credited = []
    artist_credits = candidate.get("artist-credit", [])
    if not isinstance(artist_credits, list):
        artist_credits = []
    artist_mbids = []
    for credit in artist_credits:
        if not isinstance(credit, dict):
            continue
        artist = credit.get("artist")
        name = credit.get("name")
        if not isinstance(name, str) and isinstance(artist, dict):
            name = artist.get("name")
        if isinstance(name, str) and name.strip():
            credited.append(name.strip())
        artist_mbid = artist.get("id") if isinstance(artist, dict) else None
        if isinstance(artist_mbid, str) and artist_mbid:
            artist_mbids.append({"name": name, "mbid": artist_mbid})

    releases = []
    release_items = candidate.get("releases", [])
    if not isinstance(release_items, list):
        release_items = []
    for item in release_items:
        if not isinstance(item, dict):
            continue
        release_group = item.get("release-group")
        releases.append(
            {
                "name": item.get("title"),
                "mbid": item.get("id"),
                "date": item.get("date"),
                "release_group_mbid": (
                    release_group.get("id")
                    if isinstance(release_group, dict)
                    else None
                ),
                "release_type": (
                    release_group.get("primary-type")
                    if isinstance(release_group, dict)
                    else None
                ),
            }
        )

    candidate_title = candidate.get("title")
    title_exact = isinstance(candidate_title, str) and _key(candidate_title) == _key(title)
    credited_keys = {_key(name) for name in credited}
    expected_keys = {_key(name) for name in artist_names if _key(name)}
    artists_exact = bool(expected_keys) and expected_keys.issubset(credited_keys)
    release_exact = bool(release) and any(
        isinstance(item.get("name"), str) and _key(item["name"]) == _key(release)
        for item in releases
    )
    return {
        "mbid": candidate.get("id"),
        "name": candidate_title,
        "artist_credit": credited,
        "artist_mbids": artist_mbids,
        "releases": releases[:5],
        "duration_ms": candidate.get("length"),
        "score": candidate.get("score"),
        "title_exact": title_exact,
        "artists_exact": artists_exact,
        "release_exact": release_exact,
        "search_form": search_form,
    }


def select_unambiguous_recording(
    candidates: list[dict[str, Any]],
) -> dict[str, Any] | None:
    exact = [
        candidate
        for candidate in candidates
        if candidate.get("title_exact")
        and candidate.get("artists_exact")
        and isinstance(candidate.get("mbid"), str)
        and candidate.get("mbid")
    ]
    if len(exact) <= 1:
        return exact[0] if exact else None
    exact_release = [candidate for candidate in exact if candidate.get("release_exact")]
    return exact_release[0] if len(exact_release) == 1 else None


def artist_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    area = candidate.get("area")
    begin = candidate.get("life-span")
    end = begin.get("end") if isinstance(begin, dict) else None
    begin = begin.get("begin") if isinstance(begin, dict) else None
    aliases = candidate.get("aliases")
    tags = candidate.get("tags")
    return {
        "mbid": candidate.get("id"),
        "name": candidate.get("name"),
        "area": area.get("name") if isinstance(area, dict) else None,
        "country": area.get("iso-3166-1-codes", [None])[0]
        if isinstance(area, dict)
        and isinstance(area.get("iso-3166-1-codes"), list)
        and area["iso-3166-1-codes"]
        else None,
        "artist_type": candidate.get("type"),
        "gender": candidate.get("gender"),
        "begin_year": int(begin[:4])
        if isinstance(begin, str) and re.match(r"^\d{4}", begin)
        else None,
        "end_year": int(end[:4])
        if isinstance(end, str) and re.match(r"^\d{4}", end)
        else None,
        "disambiguation": candidate.get("disambiguation"),
        "score": candidate.get("score"),
        "aliases": [
            item.get("name")
            for item in aliases
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        ][:10] if isinstance(aliases, list) else [],
        "tags": [
            {"name": item.get("name"), "count": item.get("count")}
            for item in tags
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        ][:15] if isinstance(tags, list) else [],
    }


def select_unambiguous_artist(
    name: str,
    candidates: list[dict[str, Any]],
) -> dict[str, Any] | None:
    exact = [
        candidate
        for candidate in candidates
        if isinstance(candidate.get("name"), str)
        and _key(candidate["name"]) == _key(name)
        and isinstance(candidate.get("mbid"), str)
        and candidate.get("mbid")
    ]
    return exact[0] if len(exact) == 1 else None
