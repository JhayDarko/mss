"""Enrich the catalog with conservative MusicBrainz matches."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from time import monotonic
from typing import Any

import psycopg
from psycopg.rows import dict_row

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config import load_env_file
from core.musicbrainz import (
    artist_candidate,
    configure_request_rate_limiter,
    lookup_artist,
    lookup_recording,
    recording_candidate,
    search_artists,
    search_recordings,
    select_unambiguous_artist,
    select_unambiguous_recording,
)
from core.musicbrainz_queue import reserve_musicbrainz_request_slot
from core.normalize import name_key, normalize_track
from core.stats_meta import bump_stats_versions
from scripts.enrich_listenbrainz import (
    ListenEnrichment,
    _build_export_enrichment,
    _ensure_schema,
    _load_export_listens,
)


def _review_context(
    *,
    corrected_title: str | None = None,
    corrected_album: str | None = None,
    corrected_artists: list[str] | None = None,
    original_title: str | None = None,
    original_artist: str | None = None,
) -> dict[str, Any]:
    return {
        "corrected_title": corrected_title,
        "corrected_album": corrected_album,
        "corrected_artists": corrected_artists or [],
        "original_title": original_title,
        "original_artist": original_artist,
    }


def _upsert_review(
    cursor: psycopg.Cursor,
    *,
    entity_type: str,
    entity_id: int,
    display_name: str,
    query_context: dict[str, Any],
    candidates: list[dict[str, Any]],
    reason: str,
    status: str,
) -> None:
    cursor.execute(
        """
        insert into public.metadata_enrichment_reviews (
            entity_type, entity_id, display_name, query_context, candidates,
            reason, status
        )
        values (%s, %s, %s, %s::jsonb, %s::jsonb, %s, %s)
        on conflict (entity_type, entity_id) do update set
            display_name = excluded.display_name,
            query_context = excluded.query_context,
            candidates = excluded.candidates,
            reason = excluded.reason,
            status = excluded.status,
            selected_mbid = null,
            updated_at = now(),
            resolved_at = null
        where metadata_enrichment_reviews.status = 'no_match'
        """,
        (
            entity_type,
            entity_id,
            display_name,
            json.dumps(query_context, ensure_ascii=False),
            json.dumps(candidates, ensure_ascii=False),
            reason,
            status,
        ),
    )


def _year(date_value: Any) -> int | None:
    if isinstance(date_value, str) and len(date_value) >= 4:
        year = date_value[:4]
        if year.isdigit():
            return int(year)
    return None


def _recording_releases(
    recording: dict[str, Any],
    expected_album: str | None,
) -> tuple[str | None, str | None, int | None, str | None]:
    releases = recording.get("releases")
    if not isinstance(releases, list):
        return None, None, None, None
    valid_releases = [release for release in releases if isinstance(release, dict)]
    selected: dict[str, Any] | None = None
    if expected_album:
        matches = [
            release
            for release in valid_releases
            if isinstance(release.get("title"), str)
            and name_key(release["title"]) == name_key(expected_album)
        ]
        if len(matches) == 1:
            selected = matches[0]
    elif len(valid_releases) == 1:
        selected = valid_releases[0]
    if selected is None:
        return None, None, None, None

    release_group = selected.get("release-group")
    release_group = release_group if isinstance(release_group, dict) else {}
    release_id = selected.get("id")
    release_group_id = release_group.get("id")
    release_type = release_group.get("primary-type")
    date_value = selected.get("date") or release_group.get("first-release-date")
    return (
        release_id if isinstance(release_id, str) else None,
        release_group_id if isinstance(release_group_id, str) else None,
        _year(date_value),
        release_type if isinstance(release_type, str) else None,
    )


def _recording_tags(recording: dict[str, Any]) -> dict[str, tuple[int, str | None]]:
    tags: dict[str, tuple[int, str | None]] = {}
    for field in ("tags", "genres"):
        items = recording.get(field)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            tag = item.get("name")
            if not isinstance(tag, str) or not tag.strip():
                continue
            count = item.get("count")
            count = (
                count
                if isinstance(count, int) and not isinstance(count, bool) and count > 0
                else 1
            )
            genre_mbid = item.get("id")
            genre_mbid = genre_mbid if isinstance(genre_mbid, str) else None
            clean_tag = tag.strip()
            old_count = tags.get(clean_tag, (0, None))[0]
            tags[clean_tag] = (max(old_count, count), genre_mbid)
    return tags


def _store_recording(
    cursor: psycopg.Cursor,
    track_id: int,
    candidate: dict[str, Any],
    expected_album: str | None,
    recording: dict[str, Any] | None = None,
) -> None:
    mbid = candidate.get("mbid")
    if not isinstance(mbid, str) or not mbid:
        raise ValueError("El candidato MusicBrainz no contiene un MBID válido.")
    if recording is None:
        recording = lookup_recording(mbid)
    if recording.get("id") != mbid:
        raise ValueError("MusicBrainz devolvió un recording distinto al solicitado.")
    release_id, release_group_id, release_year, release_type = _recording_releases(
        recording,
        expected_album,
    )
    duration = recording.get("length")
    if isinstance(duration, bool) or not isinstance(duration, int) or duration < 0:
        duration = None
    cursor.execute(
        """
        insert into public.track_enrichment (
            track_id, recording_mbid, release_mbid, release_group_mbid,
            duration_ms, release_year, release_type, source
        )
        values (%s, %s, %s, %s, %s, %s, %s, 'musicbrainz')
        on conflict (track_id) do update set
            recording_mbid = coalesce(excluded.recording_mbid, track_enrichment.recording_mbid),
            release_mbid = coalesce(excluded.release_mbid, track_enrichment.release_mbid),
            release_group_mbid = coalesce(excluded.release_group_mbid, track_enrichment.release_group_mbid),
            duration_ms = coalesce(excluded.duration_ms, track_enrichment.duration_ms),
            release_year = coalesce(excluded.release_year, track_enrichment.release_year),
            release_type = coalesce(excluded.release_type, track_enrichment.release_type),
            source = 'musicbrainz',
            enriched_at = now()
        """,
        (
            track_id,
            mbid,
            release_id,
            release_group_id,
            duration,
            release_year,
            release_type,
        ),
    )
    cursor.execute("delete from public.track_tags where track_id = %s", (track_id,))
    for tag, (count, genre_mbid) in _recording_tags(recording).items():
        cursor.execute(
            """
            insert into public.track_tags (track_id, tag, genre_mbid, source_count)
            values (%s, %s, %s, %s)
            on conflict (track_id, tag) do update set
                genre_mbid = coalesce(excluded.genre_mbid, track_tags.genre_mbid),
                source_count = greatest(track_tags.source_count, excluded.source_count)
            """,
            (track_id, tag, genre_mbid, count),
        )
    cursor.execute(
        """
        delete from public.metadata_enrichment_reviews
        where entity_type = 'track' and entity_id = %s and status = 'no_match'
        """,
        (track_id,),
    )


def _store_artist(
    cursor: psycopg.Cursor,
    artist_id: int,
    candidate: dict[str, Any],
) -> None:
    mbid = candidate.get("mbid")
    if not isinstance(mbid, str) or not mbid:
        raise ValueError("El candidato MusicBrainz no contiene un MBID válido.")
    artist_details = lookup_artist(mbid)
    if artist_details.get("id") != mbid:
        raise ValueError("MusicBrainz devolvió un artista distinto al solicitado.")
    artist = artist_candidate(artist_details)
    cursor.execute(
        """
        insert into public.artist_enrichment (
            artist_id, artist_mbid, area, artist_type, begin_year, source,
            gender, country, disambiguation, end_year, artist_aliases, artist_tags
        )
        values (%s, %s, %s, %s, %s, 'musicbrainz', %s, %s, %s, %s, %s::jsonb, %s::jsonb)
        on conflict (artist_id) do update set
            artist_mbid = coalesce(excluded.artist_mbid, artist_enrichment.artist_mbid),
            area = coalesce(excluded.area, artist_enrichment.area),
            artist_type = coalesce(excluded.artist_type, artist_enrichment.artist_type),
            begin_year = coalesce(excluded.begin_year, artist_enrichment.begin_year),
            gender = coalesce(excluded.gender, artist_enrichment.gender),
            country = coalesce(excluded.country, artist_enrichment.country),
            disambiguation = coalesce(excluded.disambiguation, artist_enrichment.disambiguation),
            end_year = coalesce(excluded.end_year, artist_enrichment.end_year),
            artist_aliases = case
                when excluded.artist_aliases = '[]'::jsonb then artist_enrichment.artist_aliases
                else excluded.artist_aliases
            end,
            artist_tags = case
                when excluded.artist_tags = '[]'::jsonb then artist_enrichment.artist_tags
                else excluded.artist_tags
            end,
            source = 'musicbrainz',
            enriched_at = now()
        """,
        (
            artist_id,
            artist["mbid"],
            artist["area"],
            artist["artist_type"],
            artist["begin_year"],
            artist["gender"],
            artist["country"],
            artist["disambiguation"],
            artist["end_year"],
            json.dumps(artist["aliases"], ensure_ascii=False),
            json.dumps(artist["tags"], ensure_ascii=False),
        ),
    )
    cursor.execute(
        """
        delete from public.metadata_enrichment_reviews
        where entity_type = 'artist' and entity_id = %s and status = 'no_match'
        """,
        (artist_id,),
    )


def _review_skip_clause(table_alias: str) -> str:
    return (
        "and not exists (select 1 from public.metadata_enrichment_reviews r "
        f"where r.entity_type = %s and r.entity_id = {table_alias}.id "
        "and (r.status in ('pending', 'dismissed') "
        "or (r.status = 'no_match' and not %s)))"
    )


class _EnrichmentProgress:
    def __init__(
        self,
        totals: dict[str, int],
        *,
        output: Any = None,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self.totals = dict(totals)
        self.processed = {"track": 0, "artist": 0}
        self.results = {
            "track": {"enriched": 0, "review": 0, "no_match": 0},
            "artist": {"enriched": 0, "review": 0, "no_match": 0},
        }
        self.total = sum(self.totals.values())
        self._output = output if output is not None else sys.stdout
        self._clock = clock
        self._started_at = clock()
        self._started = False
        self._last_line_length = 0

    def start(self) -> None:
        self._started = True
        self._render(elapsed=0.0)

    def update(
        self,
        entity_type: str,
        current: int,
        total: int,
        outcome: str,
    ) -> None:
        self.totals[entity_type] = total
        self.processed[entity_type] = current
        self.total = max(sum(self.totals.values()), sum(self.processed.values()))
        self.results[entity_type][outcome] += 1
        elapsed = max(self._clock() - self._started_at, 0.0)
        self._render(elapsed=elapsed)

    def finish(self) -> None:
        if self._started:
            print(file=self._output)

    def _render(self, *, elapsed: float) -> None:
        done = sum(self.processed.values())
        percent = 100.0 if self.total == 0 else min(done * 100 / self.total, 100.0)
        if done:
            eta_seconds: float | None = elapsed * max(self.total - done, 0) / done
            eta = _format_duration(eta_seconds)
        else:
            eta = "--:--"
        enriched = sum(result["enriched"] for result in self.results.values())
        reviews = sum(result["review"] for result in self.results.values())
        no_match = sum(result["no_match"] for result in self.results.values())
        line = (
            f"Progreso {done}/{self.total} ({percent:.1f}%)"
            f" | canciones {self.processed['track']}/{self.totals.get('track', 0)}"
            f" | artistas {self.processed['artist']}/{self.totals.get('artist', 0)}"
            f" | enriquecidas {enriched}"
            f" | revisión {reviews}"
            f" | sin coincidencia {no_match}"
            f" | ETA {eta}"
        )
        padding = " " * max(self._last_line_length - len(line), 0)
        print(line + padding, end="\r", file=self._output, flush=True)
        self._last_line_length = len(line)


def _format_duration(seconds: float) -> str:
    remaining = max(int(seconds), 0)
    hours, remainder = divmod(remaining, 3600)
    minutes, seconds_part = divmod(remainder, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{seconds_part:02d}"
    return f"{minutes:02d}:{seconds_part:02d}"


def _count_eligible_entities(
    cursor: psycopg.Cursor,
    retry_no_match: bool,
) -> dict[str, int]:
    queries = {
        "track": """
            select count(*) as pending
            from public.tracks as tracks
            left join public.track_enrichment as enrichment
              on enrichment.track_id = tracks.id
            where (enrichment.recording_mbid is null
                   or enrichment.source = 'musicbrainz-review')
        """,
        "artist": """
            select count(*) as pending
            from public.artists as artists
            left join public.artist_enrichment as enrichment
              on enrichment.artist_id = artists.id
            where (enrichment.artist_mbid is null
                   or enrichment.source in ('listenbrainz', 'musicbrainz-review'))
        """,
    }
    counts: dict[str, int] = {}
    for entity_type, query in queries.items():
        table_alias = "tracks" if entity_type == "track" else "artists"
        cursor.execute(
            query + _review_skip_clause(table_alias),
            (entity_type, retry_no_match),
        )
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError(
                f"No se pudo contar el enriquecimiento pendiente de {entity_type}."
            )
        counts[entity_type] = int(
            row["pending"] if isinstance(row, dict) else row[0]
        )
    return counts


def _count_review_outcomes(cursor: psycopg.Cursor) -> dict[str, dict[str, int]]:
    cursor.execute(
        """
        select entity_type, status, count(*) as total
        from public.metadata_enrichment_reviews
        where status in ('pending', 'no_match')
        group by entity_type, status
        """
    )
    counts = {
        "track": {"pending": 0, "no_match": 0},
        "artist": {"pending": 0, "no_match": 0},
    }
    for row in cursor.fetchall():
        entity_type = row["entity_type"]
        status = row["status"]
        if entity_type in counts and status in counts[entity_type]:
            counts[entity_type][status] = int(row["total"])
    return counts


def _enrich_tracks(
    cursor: psycopg.Cursor,
    rules: Any,
    limit: int,
    retry_no_match: bool,
    export_enrichment: dict[tuple[str | None, str | None, str], ListenEnrichment],
    *,
    entity_id: int | None = None,
    progress: Callable[[int, int, str], None] | None = None,
) -> tuple[int, int, int]:
    entity_filter = "and tracks.id = %s" if entity_id is not None else ""
    parameters: list[Any] = ["track", retry_no_match]
    if entity_id is not None:
        parameters.append(entity_id)
    parameters.append(limit if limit > 0 else 2147483647)
    cursor.execute(
        f"""
        select tracks.id, tracks.raw_artist, tracks.raw_album, tracks.raw_title,
               coalesce(plays.play_count, 0) as play_count,
               accepted_review.selected_mbid
        from public.tracks as tracks
        left join public.track_enrichment as enrichment
          on enrichment.track_id = tracks.id
        left join public.metadata_enrichment_reviews as accepted_review
          on accepted_review.entity_type = 'track'
         and accepted_review.entity_id = tracks.id
         and accepted_review.status = 'accepted'
        left join (
            select track_id, count(*) as play_count
            from public.plays group by track_id
        ) as plays on plays.track_id = tracks.id
        where (enrichment.recording_mbid is null
               or enrichment.source = 'musicbrainz-review')
          {_review_skip_clause('tracks')}
          {entity_filter}
        order by plays.play_count desc nulls last, tracks.id
        limit %s
        """,
        tuple(parameters),
    )
    tracks = cursor.fetchall()
    enriched = pending = no_match = 0
    total = len(tracks)
    for index, track in enumerate(tracks, start=1):
        normalized = normalize_track(
            track["raw_artist"],
            track["raw_album"],
            track["raw_title"],
            rules,
        )
        if isinstance(track["selected_mbid"], str) and track["selected_mbid"]:
            _store_recording(
                cursor,
                int(track["id"]),
                {"mbid": track["selected_mbid"]},
                normalized.album or track["raw_album"],
            )
            enriched += 1
            if progress is None:
                print(f"Pista aprobada enriquecida: {track['raw_title']} — {track['raw_artist']}")
            else:
                progress(index, total, "enriched")
            continue
        corrected_artists = [
            artist
            for artist, role, _ in normalized.artists
            if role == "primary"
        ]
        context = _review_context(
            corrected_title=normalized.title,
            corrected_album=normalized.album,
            corrected_artists=corrected_artists,
            original_title=track["raw_title"],
            original_artist=track["raw_artist"],
        )
        forms: list[tuple[str, list[str], str]] = [
            (normalized.title, corrected_artists, "corrected")
        ]
        if (
            normalized.title.casefold() != track["raw_title"].casefold()
            or corrected_artists != [track["raw_artist"]]
        ):
            forms.append((track["raw_title"], [track["raw_artist"]], "original"))

        candidates_by_mbid: dict[str, dict[str, Any]] = {}
        expected_album = normalized.album or track["raw_album"]
        export_key = (
            track["raw_artist"].strip() or None,
            track["raw_album"].strip()
            if isinstance(track["raw_album"], str) and track["raw_album"].strip()
            else None,
            track["raw_title"].strip(),
        )
        export_item = export_enrichment.get(export_key)
        if export_item is not None and export_item.recording_mbid:
            recording = lookup_recording(export_item.recording_mbid)
            export_candidate = recording_candidate(
                recording,
                title=normalized.title,
                artist_names=corrected_artists,
                release=expected_album,
                search_form="listenbrainz-export",
            )
            candidates_by_mbid[export_item.recording_mbid] = export_candidate
            selected = select_unambiguous_recording([export_candidate])
            if selected is not None:
                _store_recording(
                    cursor,
                    int(track["id"]),
                    selected,
                    expected_album,
                    recording,
                )
                enriched += 1
                if progress is None:
                    print(
                        "Pista enriquecida desde export: "
                        f"{track['raw_title']} — {track['raw_artist']}"
                    )
                else:
                    progress(index, total, "enriched")
                continue
        for title, artists, form_name in forms:
            for result in search_recordings(title, artists):
                candidate = recording_candidate(
                    result,
                    title=title,
                    artist_names=artists,
                    release=expected_album,
                    search_form=form_name,
                )
                mbid = candidate.get("mbid")
                if isinstance(mbid, str) and mbid:
                    candidates_by_mbid.setdefault(mbid, candidate)
        candidates = list(candidates_by_mbid.values())
        selected = select_unambiguous_recording(candidates)
        if selected is not None:
            _store_recording(
                cursor,
                int(track["id"]),
                selected,
                expected_album,
            )
            enriched += 1
            if progress is None:
                print(f"Pista enriquecida: {track['raw_title']} — {track['raw_artist']}")
            outcome = "enriched"
        elif candidates:
            _upsert_review(
                cursor,
                entity_type="track",
                entity_id=int(track["id"]),
                display_name=f"{normalized.title} — {' | '.join(corrected_artists)}",
                query_context=context,
                candidates=candidates,
                reason="Hay resultados MusicBrainz, pero la coincidencia no es única y exacta.",
                status="pending",
            )
            pending += 1
            outcome = "review"
        else:
            _upsert_review(
                cursor,
                entity_type="track",
                entity_id=int(track["id"]),
                display_name=f"{normalized.title} — {' | '.join(corrected_artists)}",
                query_context=context,
                candidates=[],
                reason="MusicBrainz no devolvió resultados para el título normalizado ni el original.",
                status="no_match",
            )
            no_match += 1
            outcome = "no_match"
        if progress is not None:
            progress(index, total, outcome)
    return len(tracks), enriched, pending + no_match


def _enrich_artists(
    cursor: psycopg.Cursor,
    limit: int,
    retry_no_match: bool,
    *,
    entity_id: int | None = None,
    progress: Callable[[int, int, str], None] | None = None,
) -> tuple[int, int, int]:
    entity_filter = "and artists.id = %s" if entity_id is not None else ""
    parameters: list[Any] = ["artist", retry_no_match]
    if entity_id is not None:
        parameters.append(entity_id)
    parameters.append(limit if limit > 0 else 2147483647)
    cursor.execute(
        f"""
        select artists.id, artists.name, coalesce(plays.play_count, 0) as play_count,
               accepted_review.selected_mbid,
               enrichment.artist_mbid as existing_mbid
        from public.artists
        left join public.artist_enrichment as enrichment
          on enrichment.artist_id = artists.id
        left join public.metadata_enrichment_reviews as accepted_review
          on accepted_review.entity_type = 'artist'
         and accepted_review.entity_id = artists.id
         and accepted_review.status = 'accepted'
        left join (
            select links.artist_id, count(plays.id) as play_count
            from public.track_artists as links
            join public.plays on plays.track_id = links.track_id
            group by links.artist_id
        ) as plays on plays.artist_id = artists.id
        where (enrichment.artist_mbid is null
               or enrichment.source in ('listenbrainz', 'musicbrainz-review'))
          {_review_skip_clause('artists')}
          {entity_filter}
        order by plays.play_count desc nulls last, artists.name
        limit %s
        """,
        tuple(parameters),
    )
    artists = cursor.fetchall()
    enriched = pending = no_match = 0
    total = len(artists)
    for index, artist in enumerate(artists, start=1):
        mbid = artist["selected_mbid"] or artist["existing_mbid"]
        if isinstance(mbid, str) and mbid:
            _store_artist(
                cursor,
                int(artist["id"]),
                {"mbid": mbid},
            )
            enriched += 1
            if progress is None:
                print(f"Artista enriquecido desde MBID conocido: {artist['name']}")
            else:
                progress(index, total, "enriched")
            continue
        results = search_artists(artist["name"])
        candidates = [artist_candidate(result) for result in results]
        selected = select_unambiguous_artist(artist["name"], candidates)
        if selected is not None:
            _store_artist(cursor, int(artist["id"]), selected)
            enriched += 1
            if progress is None:
                print(f"Artista enriquecido: {artist['name']}")
            outcome = "enriched"
        elif candidates:
            _upsert_review(
                cursor,
                entity_type="artist",
                entity_id=int(artist["id"]),
                display_name=artist["name"],
                query_context={"original_name": artist["name"]},
                candidates=candidates,
                reason="Hay resultados MusicBrainz, pero el nombre no identifica un artista único.",
                status="pending",
            )
            pending += 1
            outcome = "review"
        else:
            _upsert_review(
                cursor,
                entity_type="artist",
                entity_id=int(artist["id"]),
                display_name=artist["name"],
                query_context={"original_name": artist["name"]},
                candidates=[],
                reason="MusicBrainz no devolvió resultados para este artista.",
                status="no_match",
            )
            no_match += 1
            outcome = "no_match"
        if progress is not None:
            progress(index, total, outcome)
    return len(artists), enriched, pending + no_match


def _configure_console_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(errors="backslashreplace")


def main(argv: list[str] | None = None) -> int:
    _configure_console_output()
    parser = argparse.ArgumentParser(
        description="Enriquece canciones y artistas con MusicBrainz."
    )
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--tracks-only", action="store_true")
    parser.add_argument("--artists-only", action="store_true")
    parser.add_argument("--retry-no-match", action="store_true")
    args = parser.parse_args(argv)
    if args.tracks_only and args.artists_only:
        parser.error("--tracks-only y --artists-only no se pueden usar juntos.")
    if args.limit < 0:
        parser.error("--limit debe ser 0 (sin límite) o un entero positivo.")

    load_env_file(PROJECT_ROOT / ".env")
    database_url = os.environ.get("DATABASE_URL_ADMIN") or os.environ.get(
        "DATABASE_URL"
    )
    if not database_url:
        print("DATABASE_URL no está configurada.", file=sys.stderr)
        return 2
    from core.normalize import load_rules

    rules = load_rules()
    export_enrichment = _build_export_enrichment(_load_export_listens())
    progress: _EnrichmentProgress | None = None
    try:
        with psycopg.connect(
            database_url,
            row_factory=dict_row,
            sslmode="require",
            connect_timeout=10,
            prepare_threshold=None,
            autocommit=True,
        ) as connection, connection.cursor() as cursor:
            _ensure_schema(cursor)
            configure_request_rate_limiter(
                lambda: reserve_musicbrainz_request_slot(connection)
            )
            try:
                eligible = _count_eligible_entities(cursor, args.retry_no_match)
                totals = {
                    "track": 0 if args.artists_only else eligible["track"],
                    "artist": 0 if args.tracks_only else eligible["artist"],
                }
                if args.limit:
                    totals = {
                        entity_type: min(total, args.limit)
                        for entity_type, total in totals.items()
                    }
                print(
                    "Pendientes detectados para esta ejecución: "
                    f"{totals['track']} canciones y {totals['artist']} artistas "
                    f"({sum(totals.values())} en total)."
                )
                reporter = _EnrichmentProgress(totals)
                progress = reporter
                reporter.start()
                track_counts = (0, 0, 0)
                artist_counts = (0, 0, 0)
                if not args.artists_only:
                    track_counts = _enrich_tracks(
                        cursor,
                        rules,
                        args.limit,
                        args.retry_no_match,
                        export_enrichment,
                        progress=lambda current, total, outcome: reporter.update(
                            "track", current, total, outcome
                        ),
                    )
                if not args.tracks_only:
                    artist_counts = _enrich_artists(
                        cursor,
                        args.limit,
                        args.retry_no_match,
                        progress=lambda current, total, outcome: reporter.update(
                            "artist", current, total, outcome
                        ),
                    )
                if track_counts[1] or artist_counts[1]:
                    bump_stats_versions(cursor, data=True)
                remaining = _count_eligible_entities(cursor, retry_no_match=False)
                review_counts = _count_review_outcomes(cursor)
            finally:
                if progress is not None:
                    progress.finish()
                configure_request_rate_limiter(None)
    except RuntimeError as error:
        print(f"Enriquecimiento detenido: {error}", file=sys.stderr)
        return 1

    run_results = reporter.results
    print(
        "Resultado de esta ejecución: "
        f"{track_counts[0]} canciones y {artist_counts[0]} artistas procesados; "
        f"{run_results['track']['enriched'] + run_results['artist']['enriched']} "
        "enriquecidos, "
        f"{run_results['track']['review'] + run_results['artist']['review']} "
        "para revisión y "
        f"{run_results['track']['no_match'] + run_results['artist']['no_match']} "
        "sin coincidencia."
    )
    print(
        "Pendientes procesables restantes (ejecución normal): "
        f"{remaining['track']} canciones y {remaining['artist']} artistas."
    )
    print(
        "Revisión manual acumulada: "
        f"{review_counts['track']['pending']} canciones y "
        f"{review_counts['artist']['pending']} artistas."
    )
    print(
        "Sin coincidencia acumulada: "
        f"{review_counts['track']['no_match']} canciones y "
        f"{review_counts['artist']['no_match']} artistas."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
