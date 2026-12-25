"""Public Deezer and iTunes Search API helpers for track enrichment."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from core.normalize import Rules, name_key, normalize_track

DEEZER_API = "https://api.deezer.com"
ITUNES_API = "https://itunes.apple.com"
USER_AGENT = "mss-storefront-enrichment/1.0 (https://github.com/JhayDarko/mss)"
MIN_REQUEST_INTERVAL = {"deezer": 0.25, "itunes": 3.1}
_last_request_at = {"deezer": 0.0, "itunes": 0.0}


class StorefrontError(RuntimeError):
    """A storefront request failed and must not be recorded as a no-match."""


def _request_json(provider: str, url: str) -> dict[str, Any] | None:
    for attempt in range(4):
        wait = MIN_REQUEST_INTERVAL[provider] - (
            time.monotonic() - _last_request_at[provider]
        )
        if wait > 0:
            time.sleep(wait)
        _last_request_at[provider] = time.monotonic()
        request = urllib.request.Request(
            url,
            headers={"Accept": "application/json", "User-Agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict):
                raise StorefrontError(f"{provider} devolvió una respuesta no válida.")
            if payload.get("error"):
                raise StorefrontError(f"{provider} devolvió un error de API.")
            return payload
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            if error.code not in {429, 500, 502, 503, 504} or attempt == 3:
                raise StorefrontError(
                    f"{provider} respondió HTTP {error.code}."
                ) from None
            retry_after = error.headers.get("Retry-After")
            try:
                delay = float(retry_after) if retry_after else 5 * (attempt + 1)
            except ValueError:
                delay = 5 * (attempt + 1)
            time.sleep(max(delay, 1.0))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if attempt == 3:
                reason = (
                    error.reason
                    if isinstance(error, urllib.error.URLError)
                    else error
                )
                raise StorefrontError(
                    f"No se pudo conectar con {provider}: {reason}"
                ) from None
            time.sleep(2 * (attempt + 1))
    raise StorefrontError(f"{provider} no respondió después de los reintentos.")


def _deezer_phrase(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').strip()
    return f'"{escaped}"'


def search_deezer(title: str, artist: str, *, limit: int = 25) -> list[dict[str, Any]]:
    query = f"artist:{_deezer_phrase(artist)} track:{_deezer_phrase(title)}"
    url = f"{DEEZER_API}/search/track?{urllib.parse.urlencode({'q': query, 'limit': str(limit)})}"
    payload = _request_json("deezer", url)
    if payload is None:
        return []
    results = payload.get("data")
    if not isinstance(results, list):
        raise StorefrontError("Deezer devolvió una lista de resultados no válida.")
    return [result for result in results if isinstance(result, dict)]


def get_deezer_album(album_id: int) -> dict[str, Any] | None:
    payload = _request_json("deezer", f"{DEEZER_API}/album/{album_id}")
    return payload


def search_itunes(
    title: str,
    artist: str,
    *,
    country: str = "CO",
    limit: int = 25,
) -> list[dict[str, Any]]:
    parameters = urllib.parse.urlencode(
        {
            "term": f"{title} {artist}".strip(),
            "entity": "song",
            "country": country,
            "limit": str(limit),
        }
    )
    payload = _request_json("itunes", f"{ITUNES_API}/search?{parameters}")
    if payload is None:
        return []
    results = payload.get("results")
    if not isinstance(results, list):
        raise StorefrontError("iTunes devolvió una lista de resultados no válida.")
    return [result for result in results if isinstance(result, dict)]


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _release_year(value: Any) -> int | None:
    if not isinstance(value, str) or len(value) < 4 or not value[:4].isdigit():
        return None
    year = int(value[:4])
    return year if 1000 <= year <= 32767 else None


def prepare_candidate(
    provider: str,
    result: dict[str, Any],
    *,
    title: str,
    primary_artists: list[str],
    album: str | None,
    rules: Rules,
) -> dict[str, Any]:
    if provider == "deezer":
        candidate_title = result.get("title")
        artist_item = result.get("artist")
        candidate_artist = (
            artist_item.get("name") if isinstance(artist_item, dict) else None
        )
        album_item = result.get("album")
        candidate_album = (
            album_item.get("title") if isinstance(album_item, dict) else None
        )
        provider_id = _positive_int(result.get("id"))
        album_id = (
            _positive_int(album_item.get("id"))
            if isinstance(album_item, dict)
            else None
        )
        artist_id = (
            _positive_int(artist_item.get("id"))
            if isinstance(artist_item, dict)
            else None
        )
        duration_ms = (
            _positive_int(result.get("duration")) * 1000
            if _positive_int(result.get("duration"))
            else None
        )
        release_date = result.get("release_date")
        score = result.get("rank")
        track_name = result.get("title_short") or candidate_title
        genre = None
        release_type = None
    elif provider == "itunes":
        candidate_title = result.get("trackName")
        candidate_artist = result.get("artistName")
        candidate_album = result.get("collectionName")
        provider_id = _positive_int(result.get("trackId"))
        album_id = _positive_int(result.get("collectionId"))
        artist_id = _positive_int(result.get("artistId"))
        duration_ms = _positive_int(result.get("trackTimeMillis"))
        release_date = result.get("releaseDate")
        score = None
        track_name = candidate_title
        genre = result.get("primaryGenreName")
        release_type = result.get("collectionType")
    else:
        raise ValueError(f"Proveedor no admitido: {provider}")

    if (
        not isinstance(candidate_title, str)
        or not isinstance(candidate_artist, str)
        or not candidate_artist.strip()
    ):
        candidate_normalized_title = ""
        candidate_artist_keys: set[str] = set()
    else:
        normalized = normalize_track(
            candidate_artist,
            candidate_album if isinstance(candidate_album, str) else None,
            candidate_title,
            rules,
        )
        candidate_normalized_title = normalized.title
        candidate_artist_keys = {
            name_key(name)
            for name, role, _ in normalized.artists
            if role == "primary" and name_key(name)
        }

    expected_artist_keys = {
        name_key(name) for name in primary_artists if name_key(name)
    }
    overlap = (
        len(expected_artist_keys & candidate_artist_keys)
        / max(len(expected_artist_keys), len(candidate_artist_keys), 1)
    )
    candidate_album_text = candidate_album if isinstance(candidate_album, str) else ""
    return {
        "provider": provider,
        "provider_id": provider_id,
        "album_id": album_id,
        "artist_id": artist_id,
        "title": str(track_name or ""),
        "artist": candidate_artist or "",
        "album": candidate_album_text,
        "title_exact": bool(candidate_normalized_title)
        and name_key(candidate_normalized_title) == name_key(title),
        "artist_overlap": round(overlap, 4),
        "album_exact": bool(album)
        and bool(candidate_album_text)
        and name_key(candidate_album_text) == name_key(album),
        "duration_ms": duration_ms,
        "release_date": release_date if isinstance(release_date, str) else None,
        "genre": genre if isinstance(genre, str) else None,
        "release_type": release_type if isinstance(release_type, str) else None,
        "score": score if isinstance(score, (int, float)) else None,
    }


def select_unambiguous_candidate(
    candidates: list[dict[str, Any]],
) -> dict[str, Any] | None:
    eligible = [
        candidate
        for candidate in candidates
        if candidate.get("title_exact")
        and candidate.get("artist_overlap", 0) >= 0.5
        and isinstance(candidate.get("provider_id"), int)
    ]
    unique: dict[int, dict[str, Any]] = {
        candidate["provider_id"]: candidate for candidate in eligible
    }
    eligible = list(unique.values())
    if len(eligible) == 1:
        return eligible[0]
    exact_albums = [candidate for candidate in eligible if candidate.get("album_exact")]
    return exact_albums[0] if len(exact_albums) == 1 else None


def candidate_summary(candidate: dict[str, Any]) -> dict[str, Any]:
    return {
        key: candidate.get(key)
        for key in (
            "provider",
            "provider_id",
            "title",
            "artist",
            "album",
            "title_exact",
            "artist_overlap",
            "album_exact",
            "duration_ms",
            "release_date",
            "genre",
            "release_type",
            "score",
        )
    }


def metadata_from_candidate(
    candidate: dict[str, Any],
    *,
    album_details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    provider = candidate["provider"]
    genres: list[str] = []
    release_date = candidate.get("release_date")
    release_type = None
    if provider == "deezer" and album_details is not None:
        if isinstance(album_details.get("release_date"), str):
            release_date = album_details["release_date"]
        release_type = album_details.get("record_type")
        genre_data = album_details.get("genres")
        genre_data = genre_data.get("data") if isinstance(genre_data, dict) else None
        if isinstance(genre_data, list):
            genres = [
                item["name"].strip()
                for item in genre_data
                if isinstance(item, dict)
                and isinstance(item.get("name"), str)
                and item["name"].strip()
            ]
    elif provider == "itunes":
        genre = candidate.get("genre")
        genres = [genre.strip()] if isinstance(genre, str) and genre.strip() else []
        release_type = candidate.get("release_type")

    return {
        "duration_ms": candidate.get("duration_ms"),
        "release_year": _release_year(release_date),
        "release_type": release_type.lower()
        if isinstance(release_type, str) and release_type.strip()
        else None,
        "genres": list(dict.fromkeys(genres)),
    }
