"""Enrich incomplete tracks with Deezer, then iTunes Search when needed."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config import load_env_file
from core.normalize import load_rules
from core.stats_meta import bump_stats_versions
from core.storefronts import (
    StorefrontError,
    candidate_summary,
    get_deezer_album,
    metadata_from_candidate,
    prepare_candidate,
    search_deezer,
    search_itunes,
    select_unambiguous_candidate,
)


def _ensure_schema(cursor: psycopg.Cursor[Any]) -> None:
    cursor.execute(
        """
        create table if not exists public.track_storefront_enrichment (
            track_id bigint primary key references public.tracks(id) on delete cascade,
            status text not null check (
                status in ('deezer_no_match', 'matched', 'no_match', 'review')
            ),
            provider text check (provider in ('deezer', 'itunes')),
            deezer_track_id bigint,
            deezer_album_id bigint,
            deezer_artist_id bigint,
            itunes_track_id bigint,
            itunes_collection_id bigint,
            itunes_artist_id bigint,
            candidates jsonb not null default '[]'::jsonb,
            reason text not null default '',
            deezer_checked_at timestamptz,
            itunes_checked_at timestamptz,
            updated_at timestamptz not null default now(),
            check (status <> 'matched' or provider is not null)
        )
        """
    )
    cursor.execute(
        """
        create index if not exists track_storefront_enrichment_status_idx
        on public.track_storefront_enrichment(status, updated_at)
        """
    )
    cursor.execute(
        "alter table public.track_storefront_enrichment enable row level security"
    )


def _load_targets(
    cursor: psycopg.Cursor[Any],
    *,
    limit: int,
    retry_final: bool,
) -> list[dict[str, Any]]:
    cursor.execute(
        """
        select tracks.id, tracks.title, tracks.album,
               tracks.raw_title, tracks.raw_artist, tracks.raw_album,
               coalesce(plays.play_count, 0) as play_count,
               coalesce(primary_artists.names, '{}'::text[]) as primary_artists,
               coalesce(all_artists.names, '{}'::text[]) as all_artists,
               exists (
                   select 1 from public.track_tags as tags
                   where tags.track_id = tracks.id
               ) as has_tags,
               storefront.status as storefront_status,
               storefront.candidates as storefront_candidates
        from public.tracks
        left join (
            select track_id, count(*) as play_count
            from public.plays group by track_id
        ) as plays on plays.track_id = tracks.id
        left join (
            select links.track_id,
                   array_agg(artists.name order by links.position) as names
            from public.track_artists as links
            join public.artists as artists on artists.id = links.artist_id
            where links.role = 'primary'
            group by links.track_id
        ) as primary_artists on primary_artists.track_id = tracks.id
        left join (
            select links.track_id,
                   array_agg(artists.name order by links.position) as names
            from public.track_artists as links
            join public.artists as artists on artists.id = links.artist_id
            where links.role in ('primary', 'featuring')
            group by links.track_id
        ) as all_artists on all_artists.track_id = tracks.id
        left join public.track_enrichment as enrichment
          on enrichment.track_id = tracks.id
        left join public.track_storefront_enrichment as storefront
          on storefront.track_id = tracks.id
        where coalesce(plays.play_count, 0) > 0
          and (
              enrichment.track_id is null
              or enrichment.duration_ms is null
              or enrichment.release_year is null
              or not exists (
                  select 1 from public.track_tags as tags
                  where tags.track_id = tracks.id
              )
          )
          and (
              storefront.track_id is null
              or storefront.status = 'deezer_no_match'
              or (%s and storefront.status in ('no_match', 'review'))
          )
          and not exists (
              select 1 from public.metadata_enrichment_reviews as reviews
              where reviews.entity_type = 'track'
                and reviews.entity_id = tracks.id
                and reviews.status in ('pending', 'dismissed')
          )
        order by case when storefront.status = 'deezer_no_match' then 0 else 1 end,
                 plays.play_count desc nulls last, tracks.id
        limit %s
        """,
        (retry_final, limit if limit > 0 else 2147483647),
    )
    return list(cursor.fetchall())


def _save_search_state(
    cursor: psycopg.Cursor[Any],
    track_id: int,
    *,
    status: str,
    provider: str | None,
    candidates: list[dict[str, Any]],
    reason: str,
    deezer: dict[str, Any] | None = None,
    itunes: dict[str, Any] | None = None,
    deezer_checked: bool = False,
    itunes_checked: bool = False,
) -> None:
    cursor.execute(
        """
        insert into public.track_storefront_enrichment (
            track_id, status, provider, deezer_track_id, deezer_album_id,
            deezer_artist_id, itunes_track_id, itunes_collection_id,
            itunes_artist_id, candidates, reason, deezer_checked_at,
            itunes_checked_at
        )
        values (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s,
            case when %s then now() else null end,
            case when %s then now() else null end
        )
        on conflict (track_id) do update set
            status = excluded.status,
            provider = excluded.provider,
            deezer_track_id = coalesce(excluded.deezer_track_id,
                                       track_storefront_enrichment.deezer_track_id),
            deezer_album_id = coalesce(excluded.deezer_album_id,
                                       track_storefront_enrichment.deezer_album_id),
            deezer_artist_id = coalesce(excluded.deezer_artist_id,
                                        track_storefront_enrichment.deezer_artist_id),
            itunes_track_id = coalesce(excluded.itunes_track_id,
                                       track_storefront_enrichment.itunes_track_id),
            itunes_collection_id = coalesce(excluded.itunes_collection_id,
                                            track_storefront_enrichment.itunes_collection_id),
            itunes_artist_id = coalesce(excluded.itunes_artist_id,
                                        track_storefront_enrichment.itunes_artist_id),
            candidates = excluded.candidates,
            reason = excluded.reason,
            deezer_checked_at = coalesce(excluded.deezer_checked_at,
                                         track_storefront_enrichment.deezer_checked_at),
            itunes_checked_at = coalesce(excluded.itunes_checked_at,
                                         track_storefront_enrichment.itunes_checked_at),
            updated_at = now()
        """,
        (
            track_id,
            status,
            provider,
            deezer.get("provider_id") if deezer else None,
            deezer.get("album_id") if deezer else None,
            deezer.get("artist_id") if deezer else None,
            itunes.get("provider_id") if itunes else None,
            itunes.get("album_id") if itunes else None,
            itunes.get("artist_id") if itunes else None,
            json.dumps(candidates, ensure_ascii=False),
            reason,
            deezer_checked,
            itunes_checked,
        ),
    )


def _store_metadata(
    cursor: psycopg.Cursor[Any],
    track_id: int,
    provider: str,
    metadata: dict[str, Any],
    *,
    save_tags: bool,
) -> None:
    cursor.execute(
        """
        insert into public.track_enrichment (
            track_id, duration_ms, release_year, release_type, source
        )
        values (%s, %s, %s, %s, %s)
        on conflict (track_id) do update set
            duration_ms = coalesce(track_enrichment.duration_ms,
                                   excluded.duration_ms),
            release_year = coalesce(track_enrichment.release_year,
                                    excluded.release_year),
            release_type = coalesce(track_enrichment.release_type,
                                    excluded.release_type),
            enriched_at = now()
        """,
        (
            track_id,
            metadata.get("duration_ms"),
            metadata.get("release_year"),
            metadata.get("release_type"),
            provider,
        ),
    )
    if save_tags:
        for tag in metadata.get("genres", []):
            if isinstance(tag, str) and tag.strip():
                cursor.execute(
                    """
                    insert into public.track_tags (track_id, tag, source_count)
                    values (%s, %s, 1)
                    on conflict (track_id, tag) do nothing
                    """,
                    (track_id, tag.strip()),
                )
    bump_stats_versions(cursor, data=True)


def _candidate_results(
    provider: str,
    results: list[dict[str, Any]],
    track: dict[str, Any],
    rules: Any,
) -> list[dict[str, Any]]:
    artists = track["primary_artists"] or track["all_artists"]
    candidates_by_id: dict[int, dict[str, Any]] = {}
    for result in results:
        candidate = prepare_candidate(
            provider,
            result,
            title=track["title"],
            primary_artists=list(artists),
            album=track["album"],
            rules=rules,
        )
        provider_id = candidate.get("provider_id")
        if isinstance(provider_id, int):
            candidates_by_id[provider_id] = candidate
    return list(candidates_by_id.values())


def _handle_track(
    cursor: psycopg.Cursor[Any],
    track: dict[str, Any],
    rules: Any,
    album_cache: dict[int, dict[str, Any] | None],
    *,
    itunes_country: str,
) -> str:
    track_id = int(track["id"])
    title = str(track["title"] or "")
    artists = list(track["primary_artists"] or track["all_artists"] or [])
    if not title or not artists:
        _save_search_state(
            cursor,
            track_id,
            status="review",
            provider=None,
            candidates=[],
            reason="Falta título o artista normalizado para buscar con seguridad.",
        )
        return "review"

    prior_candidates = track.get("storefront_candidates")
    prior_candidates = prior_candidates if isinstance(prior_candidates, list) else []
    deezer_candidates: list[dict[str, Any]] = []
    deezer_match: dict[str, Any] | None = None
    deezer_already_checked = track.get("storefront_status") == "deezer_no_match"

    if not deezer_already_checked:
        deezer_results = search_deezer(title, artists[0])
        deezer_candidates = _candidate_results("deezer", deezer_results, track, rules)
        deezer_match = select_unambiguous_candidate(deezer_candidates)
        if deezer_match is not None:
            album_id = deezer_match.get("album_id")
            album_details = None
            if isinstance(album_id, int):
                if album_id not in album_cache:
                    album_cache[album_id] = get_deezer_album(album_id)
                album_details = album_cache[album_id]
            metadata = metadata_from_candidate(
                deezer_match,
                album_details=album_details,
            )
            with cursor.connection.transaction():
                _store_metadata(
                    cursor,
                    track_id,
                    "deezer",
                    metadata,
                    save_tags=not bool(track["has_tags"]),
                )
                _save_search_state(
                    cursor,
                    track_id,
                    status="matched",
                    provider="deezer",
                    candidates=[],
                    reason="Coincidencia exacta y no ambigua en Deezer.",
                    deezer=deezer_match,
                    deezer_checked=True,
                )
            return "deezer"
        deezer_candidates = [candidate_summary(item) for item in deezer_candidates]
        with cursor.connection.transaction():
            _save_search_state(
                cursor,
                track_id,
                status="deezer_no_match",
                provider="deezer",
                candidates=deezer_candidates,
                reason="Deezer no devolvió una coincidencia exacta y no ambigua.",
                deezer_checked=True,
            )
    else:
        deezer_candidates = prior_candidates

    itunes_results = search_itunes(title, artists[0], country=itunes_country)
    itunes_candidates = _candidate_results("itunes", itunes_results, track, rules)
    itunes_match = select_unambiguous_candidate(itunes_candidates)
    if itunes_match is not None:
        metadata = metadata_from_candidate(itunes_match)
        with cursor.connection.transaction():
            _store_metadata(
                cursor,
                track_id,
                "itunes",
                metadata,
                save_tags=not bool(track["has_tags"]),
            )
            _save_search_state(
                cursor,
                track_id,
                status="matched",
                provider="itunes",
                candidates=[],
                reason="Deezer sin coincidencia confiable; coincidencia exacta en iTunes.",
                deezer_checked=True,
                itunes=itunes_match,
                itunes_checked=True,
            )
        return "itunes"

    itunes_candidates = [candidate_summary(item) for item in itunes_candidates]
    all_candidates = deezer_candidates + itunes_candidates
    status = "review" if all_candidates else "no_match"
    reason = (
        "Hay resultados en Deezer o iTunes, pero no se puede elegir una coincidencia exacta y única."
        if all_candidates
        else "No se encontró una coincidencia en Deezer ni en iTunes."
    )
    with cursor.connection.transaction():
        _save_search_state(
            cursor,
            track_id,
            status=status,
            provider=None,
            candidates=all_candidates,
            reason=reason,
            deezer_checked=True,
            itunes_checked=True,
        )
    return status


def _remaining_count(
    cursor: psycopg.Cursor[Any],
    *,
    retry_final: bool,
) -> int:
    cursor.execute(
        """
        select count(*) as total
        from public.tracks as tracks
        left join public.track_enrichment as enrichment
          on enrichment.track_id = tracks.id
        where exists (
            select 1 from public.plays where plays.track_id = tracks.id
        )
          and (
              enrichment.track_id is null
              or enrichment.duration_ms is null
              or enrichment.release_year is null
              or not exists (
                  select 1 from public.track_tags where track_tags.track_id = tracks.id
              )
          )
          and (
              not exists (
                  select 1 from public.track_storefront_enrichment as storefront
                  where storefront.track_id = tracks.id
              )
              or exists (
                  select 1 from public.track_storefront_enrichment as storefront
                  where storefront.track_id = tracks.id
                    and storefront.status = 'deezer_no_match'
              )
              or (
                  %s and exists (
                      select 1 from public.track_storefront_enrichment as storefront
                      where storefront.track_id = tracks.id
                        and storefront.status in ('no_match', 'review')
                  )
              )
          )
          and not exists (
              select 1 from public.metadata_enrichment_reviews as reviews
              where reviews.entity_type = 'track'
                and reviews.entity_id = tracks.id
                and reviews.status in ('pending', 'dismissed')
          )
        """,
        (retry_final,),
    )
    row = cursor.fetchone()
    return int(row["total"])


def _configure_console_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(errors="backslashreplace")


def main(argv: list[str] | None = None) -> int:
    _configure_console_output()
    parser = argparse.ArgumentParser(
        description="Enriquece canciones primero con Deezer y luego con iTunes."
    )
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--retry-final", action="store_true")
    parser.add_argument("--itunes-country", default="CO")
    args = parser.parse_args(argv)
    if args.limit < 0:
        parser.error("--limit debe ser 0 (sin límite) o un entero positivo.")
    if len(args.itunes_country) != 2 or not args.itunes_country.isalpha():
        parser.error("--itunes-country debe ser un código de país de dos letras.")

    load_env_file(PROJECT_ROOT / ".env")
    database_url = os.environ.get("DATABASE_URL_ADMIN") or os.environ.get(
        "DATABASE_URL"
    )
    if not database_url:
        print("DATABASE_URL no está configurada.", file=sys.stderr)
        return 2

    album_cache: dict[int, dict[str, Any] | None] = {}
    outcomes = {"deezer": 0, "itunes": 0, "no_match": 0, "review": 0}
    rules = load_rules()
    retry_delay = 5
    while True:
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
                targets = _load_targets(
                    cursor,
                    limit=args.limit,
                    retry_final=args.retry_final,
                )
                print(f"Pendientes en este lote: {len(targets)} canciones.", flush=True)
                total = len(targets)
                for index, track in enumerate(targets, start=1):
                    outcome = _handle_track(
                        cursor,
                        track,
                        rules,
                        album_cache,
                        itunes_country=args.itunes_country.upper(),
                    )
                    outcomes[outcome] += 1
                    if index == total or index % 25 == 0:
                        percentage = index / total * 100 if total else 100
                        print(
                            f"Progreso: {index}/{total} ({percentage:.1f}%); "
                            f"Deezer {outcomes['deezer']}, "
                            f"iTunes {outcomes['itunes']}, revisión {outcomes['review']}, "
                            f"sin coincidencia {outcomes['no_match']}.",
                            flush=True,
                        )
                remaining = _remaining_count(cursor, retry_final=args.retry_final)
            break
        except StorefrontError as error:
            print(f"Enriquecimiento detenido: {error}", file=sys.stderr, flush=True)
            return 1
        except psycopg.OperationalError as error:
            print(
                f"Conexión con la base de datos interrumpida: {error}. "
                f"Reanudando en {retry_delay} segundos; los avances confirmados "
                "se conservan.",
                file=sys.stderr,
                flush=True,
            )
            time.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, 60)

    print(
        "Resultado: "
        f"{outcomes['deezer']} desde Deezer, {outcomes['itunes']} desde iTunes, "
        f"{outcomes['review']} para revisión y {outcomes['no_match']} sin coincidencia.",
        flush=True,
    )
    print(
        f"Canciones incompletas aún sin búsqueda concluyente: {remaining}.",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
