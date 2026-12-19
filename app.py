"""FastAPI application for the private Last.fm statistics dashboard."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import FileResponse, HTMLResponse
from psycopg.rows import dict_row

from core.config import load_env_file
from core.ingest import ingest_live_listens, parse_listen_payload
from core.musicbrainz_queue import enqueue_artist, enqueue_track
from core.normalize import normalize_track, song_fingerprint
from core.rebuild import apply_database_rebuild, prepare_database_rebuild
from core.rule_documents import (
    load_active_rules,
    rules_from_document,
)
from core.stats_sql import (
    ArtistRole,
    DateRange,
    Entity,
    LeaderPeriod,
    Metric,
    ObsessionsPeriod,
    RangePreset,
    ReportPeriod,
    SeasonSystem,
    TimelineUnit,
    get_activity,
    get_album_profile,
    get_artist_lifecycle,
    get_artist_marathons,
    get_artist_profile,
    get_collaborations,
    get_comparisons,
    get_data_quality,
    get_enrichment_stats,
    get_inactive_artists,
    get_milestones,
    get_new_artists,
    get_obsessions,
    get_period_leader_wins,
    get_period_reports,
    get_recent,
    get_records,
    get_sessions,
    get_streaks,
    get_summary,
    get_timeline,
    get_top,
    get_track_profile,
    get_yearly_recap,
    resolve_date_range,
)

PROJECT_ROOT = Path(__file__).resolve().parent
NOW_PLAYING_TTL = timedelta(minutes=10)
load_env_file(PROJECT_ROOT / ".env")

app = FastAPI(title="Last.fm Stats Lite", docs_url=None, redoc_url=None)

Result = TypeVar("Result")


def _query_database(operation: Callable[[Any], Result]) -> Result:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise HTTPException(status_code=503, detail="Servicio no disponible.")

    try:
        with (
            psycopg.connect(
                database_url,
                sslmode="require",
                connect_timeout=10,
                prepare_threshold=None,
            ) as connection,
            connection.cursor(row_factory=dict_row) as cursor,
        ):
            return operation(cursor)
    except psycopg.Error:
        raise HTTPException(
            status_code=503,
            detail="Servicio no disponible.",
        ) from None


def _write_database(operation: Callable[[Any], Result]) -> Result:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise HTTPException(status_code=503, detail="Servicio no disponible.")

    try:
        with (
            psycopg.connect(
                database_url,
                sslmode="require",
                connect_timeout=10,
                prepare_threshold=None,
            ) as connection,
            connection.cursor(row_factory=dict_row) as cursor,
        ):
            return operation(cursor)
    except psycopg.Error:
        raise HTTPException(
            status_code=503,
            detail="Servicio no disponible.",
        ) from None


def require_api_key(
    api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> None:
    configured_key = os.environ.get("APP_API_KEY")
    if not configured_key:
        raise HTTPException(status_code=503, detail="Servicio no disponible.")
    if api_key is None or not secrets.compare_digest(api_key, configured_key):
        raise HTTPException(status_code=401, detail="Credenciales no válidas.")


def require_pano_token(
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> None:
    configured_token = os.environ.get("PANO_SCROBBLER_TOKEN")
    if not configured_token:
        raise HTTPException(status_code=503, detail="Servicio no disponible.")

    token: str | None = None
    if authorization:
        scheme, separator, value = authorization.partition(" ")
        if separator and scheme.casefold() in {"token", "bearer"}:
            token = value.strip()
    if token is None or not secrets.compare_digest(token, configured_token):
        raise HTTPException(status_code=401, detail="Credenciales no válidas.")


def require_cron_secret(
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> None:
    configured_secret = os.environ.get("CRON_SECRET")
    if not configured_secret:
        raise HTTPException(status_code=503, detail="Servicio no disponible.")

    scheme, separator, value = (authorization or "").partition(" ")
    if (
        not separator
        or scheme.casefold() != "bearer"
        or not secrets.compare_digest(value.strip(), configured_secret)
    ):
        raise HTTPException(status_code=401, detail="Credenciales no válidas.")


def get_date_range(
    preset: Annotated[RangePreset, Query(alias="range")] = "all",
    start_date: Annotated[date | None, Query(alias="from")] = None,
    end_date: Annotated[date | None, Query(alias="to")] = None,
) -> DateRange | None:
    timezone_name = os.environ.get("APP_TIMEZONE", "America/Bogota")
    try:
        ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        raise HTTPException(
            status_code=503,
            detail="Servicio no disponible.",
        ) from None

    try:
        return resolve_date_range(
            preset,
            start_date,
            end_date,
            timezone_name,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


def _timezone_name() -> str:
    return os.environ.get("APP_TIMEZONE", "America/Bogota")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def dashboard() -> str:
    return (PROJECT_ROOT / "public" / "index.html").read_text(encoding="utf-8")


@app.get("/styles.v1.css", include_in_schema=False)
def dashboard_styles() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "public" / "styles.v1.css")


@app.get("/app.v1.js", include_in_schema=False)
def dashboard_script() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "public" / "js" / "main.js")


@app.get("/js/{asset_path:path}", include_in_schema=False)
def dashboard_js_asset(asset_path: str) -> FileResponse:
    asset_root = (PROJECT_ROOT / "public" / "js").resolve()
    asset_path = (asset_root / asset_path).resolve()
    if asset_root not in asset_path.parents or asset_path.suffix != ".js" or not asset_path.is_file():
        raise HTTPException(status_code=404, detail="Asset not found")
    return FileResponse(asset_path, media_type="text/javascript")


@app.get("/css/{asset_path:path}", include_in_schema=False)
def dashboard_css_asset(asset_path: str) -> FileResponse:
    asset_root = (PROJECT_ROOT / "public" / "css").resolve()
    asset_path = (asset_root / asset_path).resolve()
    if asset_root not in asset_path.parents or asset_path.suffix != ".css" or not asset_path.is_file():
        raise HTTPException(status_code=404, detail="Asset not found")
    return FileResponse(asset_path, media_type="text/css")


@app.get("/vendor/chart.umd.min.js", include_in_schema=False)
def chart_script() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "public" / "vendor" / "chart.umd.min.js")


@app.get("/api/health")
def health() -> dict[str, str]:
    def check(cursor: Any) -> dict[str, str]:
        cursor.execute("select 1")
        cursor.fetchone()
        return {"status": "ok"}

    return _query_database(check)


@app.get("/1/validate-token")
def pano_validate_token(
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> dict[str, Any]:
    require_pano_token(authorization)

    def record_validate_success(cursor: Any) -> None:
        cursor.execute(
            """
            insert into public.pano_ingest_log (
                listen_type, payload, auth_valid, status_code
            )
            values (%s, %s::jsonb, %s, %s)
            """,
            ("validate-token", "{}", True, 200),
        )

    _write_database(record_validate_success)
    return {
        "valid": True,
        "token": "",
        "user_name": "Pano Scrobbler",
    }


@app.post("/1/submit-listens")
def pano_submit_listens(
    payload: dict[str, Any],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> dict[str, Any]:
    listen_type = payload.get("listen_type")
    entries = payload.get("payload")
    first_entry = entries[0] if isinstance(entries, list) and entries else {}
    metadata = (
        first_entry.get("track_metadata")
        if isinstance(first_entry, dict)
        else None
    )
    metadata = metadata if isinstance(metadata, dict) else {}
    artist_name = metadata.get("artist_name")
    track_name = metadata.get("track_name")
    release_name = metadata.get("release_name")
    listened_at_value = (
        first_entry.get("listened_at")
        if isinstance(first_entry, dict)
        else None
    )

    def log_request(
        cursor: Any,
        *,
        auth_valid: bool,
        status_code: int,
        accepted: int = 0,
        duplicate_plays: int = 0,
        error: str | None = None,
    ) -> None:
        listened_at = None
        if isinstance(listened_at_value, int) and not isinstance(
            listened_at_value, bool
        ):
            try:
                listened_at = datetime.fromtimestamp(listened_at_value, tz=UTC)
            except (OverflowError, OSError, ValueError):
                listened_at = None
        cursor.execute(
            """
            insert into public.pano_ingest_log (
                listen_type, artist_name, track_name, release_name,
                listened_at, payload, auth_valid, status_code,
                accepted, duplicate_plays, error
            )
            values (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s)
            """,
            (
                listen_type if isinstance(listen_type, str) else None,
                artist_name if isinstance(artist_name, str) else None,
                track_name if isinstance(track_name, str) else None,
                release_name if isinstance(release_name, str) else None,
                listened_at,
                json.dumps(payload, ensure_ascii=False),
                auth_valid,
                status_code,
                accepted,
                duplicate_plays,
                error,
            ),
        )

    require_pano_token(authorization)

    try:
        listens = parse_listen_payload(payload)
    except (TypeError, ValueError) as payload_error:
        payload_error_message = str(payload_error)

        def record_bad_payload(cursor: Any) -> None:
            log_request(
                cursor,
                auth_valid=True,
                status_code=422,
                error=payload_error_message,
            )

        _write_database(record_bad_payload)
        raise HTTPException(
            status_code=422,
            detail=payload_error_message,
        ) from None

    if listen_type == "playing_now":
        def record_playing_now(cursor: Any) -> None:
            log_request(
                cursor,
                auth_valid=True,
                status_code=200,
            )

        _write_database(record_playing_now)
        return {"status": "ok"}

    def ingest(cursor: Any) -> dict[str, Any]:
        summary = ingest_live_listens(
            cursor,
            listens,
            rules=load_active_rules(cursor),
        )
        log_request(
            cursor,
            auth_valid=True,
            status_code=200,
            accepted=summary.accepted,
            duplicate_plays=summary.duplicate_plays,
        )
        return {
            "status": "ok",
            "accepted": summary.accepted,
            "duplicate": summary.duplicate_plays,
        }

    return _write_database(ingest)


@app.get("/api/pano-log", dependencies=[Depends(require_api_key)])
def pano_log(limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[dict[str, Any]]:
    def query(cursor: Any) -> list[dict[str, Any]]:
        cursor.execute(
            """
            select received_at, listen_type, artist_name, track_name,
                   release_name, listened_at, payload, auth_valid,
                   status_code, accepted, duplicate_plays, error
            from public.pano_ingest_log
            order by received_at desc
            limit %s
            """,
            (limit,),
        )
        return list(cursor.fetchall())

    return _query_database(query)


@app.get("/api/cron/pano-ingest-retention")
def cleanup_pano_ingest_log(
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> dict[str, int]:
    require_cron_secret(authorization)

    def delete_expired_logs(cursor: Any) -> dict[str, int]:
        cursor.execute(
            """
            delete from public.pano_ingest_log
            where received_at < now() - interval '30 days'
            """
        )
        return {"deleted": max(cursor.rowcount, 0)}

    return _write_database(delete_expired_logs)


@app.get("/api/now-playing", dependencies=[Depends(require_api_key)])
def now_playing(response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, max-age=5"

    def query(cursor: Any) -> dict[str, Any]:
        cursor.execute(
            """
            with latest_playing as (
                select received_at, listen_type, artist_name, track_name, release_name
                from public.pano_ingest_log
                where auth_valid = true
                  and status_code = 200
                  and listen_type = 'playing_now'
                order by received_at desc, id desc
                limit 1
            ),
            latest_completed as (
                select received_at, listen_type, artist_name, track_name, release_name
                from public.pano_ingest_log
                where auth_valid = true
                  and status_code = 200
                  and listen_type in ('single', 'import')
                order by received_at desc, id desc
                limit 1
            )
            select * from latest_playing
            union all
            select * from latest_completed
            """
        )
        events = cursor.fetchall()
        playing_event = next(
            (event for event in events if event["listen_type"] == "playing_now"),
            None,
        )
        completed_event = next(
            (event for event in events if event["listen_type"] in {"single", "import"}),
            None,
        )
        if (
            playing_event is None
            or datetime.now(UTC) - playing_event["received_at"] >= NOW_PLAYING_TTL
        ):
            return {"playing": False}

        if (
            completed_event is not None
            and completed_event["received_at"] > playing_event["received_at"]
        ):
            if not all(
                (
                    playing_event["artist_name"],
                    playing_event["track_name"],
                    completed_event["artist_name"],
                    completed_event["track_name"],
                )
            ):
                return {"playing": False}
            active_rules = load_active_rules(cursor)
            playing_fingerprint = song_fingerprint(
                normalize_track(
                    playing_event["artist_name"],
                    playing_event["release_name"],
                    playing_event["track_name"],
                    active_rules,
                )
            )
            completed_fingerprint = song_fingerprint(
                normalize_track(
                    completed_event["artist_name"],
                    completed_event["release_name"],
                    completed_event["track_name"],
                    active_rules,
                )
            )
            if playing_fingerprint != completed_fingerprint:
                return {"playing": False}

        return {
            "playing": True,
            "artist": playing_event["artist_name"],
            "track": playing_event["track_name"],
            "album": playing_event["release_name"],
        }

    return _query_database(query)


@app.get("/api/summary", dependencies=[Depends(require_api_key)])
def summary(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_summary(cursor, date_range, _timezone_name())
    )


@app.get("/api/top", dependencies=[Depends(require_api_key)])
def top(
    entity: Entity,
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    role: ArtistRole = "all",
    metric: Metric = "plays",
    limit: Annotated[int, Query(ge=1, le=101)] = 10,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> list[dict[str, Any]]:
    allowed_metrics = {
        "artist": {"plays", "active_days", "tracks", "albums"},
        "track": {"plays", "active_days"},
        "album": {"plays", "active_days"},
    }
    if metric not in allowed_metrics[entity]:
        raise HTTPException(
            status_code=422,
            detail=f"La métrica {metric} no está disponible para {entity}.",
        )
    if entity != "artist" and role != "all":
        raise HTTPException(
            status_code=422,
            detail="El filtro de rol solo se aplica al ranking de artistas.",
        )
    return _query_database(
        lambda cursor: get_top(
            cursor,
            date_range,
            entity,
            role=role,
            metric=metric,
            timezone_name=_timezone_name(),
            limit=limit,
            offset=offset,
        )
    )


@app.get("/api/artist-profile", dependencies=[Depends(require_api_key)])
def artist_profile(
    name: str,
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_artist_profile(
            cursor,
            date_range,
            name,
            _timezone_name(),
            limit,
        )
    )


@app.get("/api/track-profile", dependencies=[Depends(require_api_key)])
def track_profile(
    title: str,
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    artists: Annotated[list[str] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_track_profile(
            cursor,
            date_range,
            title,
            artists or [],
            _timezone_name(),
            limit,
        )
    )


@app.get("/api/album-profile", dependencies=[Depends(require_api_key)])
def album_profile(
    name: str,
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_album_profile(
            cursor,
            date_range,
            name,
            _timezone_name(),
            limit,
        )
    )


@app.get("/api/timeline", dependencies=[Depends(require_api_key)])
def timeline(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    by: TimelineUnit = "day",
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_timeline(
            cursor,
            date_range,
            _timezone_name(),
            by,
        )
    )


@app.get("/api/activity", dependencies=[Depends(require_api_key)])
def activity(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_activity(cursor, date_range, _timezone_name())
    )


@app.get("/api/sessions", dependencies=[Depends(require_api_key)])
def sessions(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_sessions(cursor, date_range, _timezone_name())
    )


@app.get("/api/artist-lifecycle", dependencies=[Depends(require_api_key)])
def artist_lifecycle(
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_artist_lifecycle(
            cursor,
            _timezone_name(),
            comeback_gap_days=30,
            limit=limit,
        )
    )


@app.get("/api/inactive-artists", dependencies=[Depends(require_api_key)])
def inactive_artists(
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_inactive_artists(
            cursor,
            _timezone_name(),
            inactive_days=90,
            limit=limit,
        )
    )


@app.get("/api/marathons", dependencies=[Depends(require_api_key)])
def artist_marathons(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_artist_marathons(cursor, date_range, limit)
    )


@app.get("/api/comparisons", dependencies=[Depends(require_api_key)])
def comparisons() -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_comparisons(cursor, _timezone_name())
    )


@app.get("/api/milestones", dependencies=[Depends(require_api_key)])
def milestones() -> dict[str, Any]:
    return _query_database(get_milestones)


@app.get("/api/enrichment", dependencies=[Depends(require_api_key)])
def enrichment(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_enrichment_stats(
            cursor,
            date_range,
        )
    )


@app.get("/api/data-quality", dependencies=[Depends(require_api_key)])
def data_quality() -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_data_quality(cursor, load_active_rules(cursor))
    )


def _settings_preview_token(version: int, document: dict[str, Any]) -> str:
    payload = json.dumps(
        {"version": version, "rules": document},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _settings_rule_counts(document: dict[str, Any]) -> dict[str, int]:
    return {
        "known_artists": len(document["known_artists"]),
        "artist_overrides": len(document["artist_overrides"]),
        "track_overrides": len(document["track_overrides"]),
        "artist_aliases": len(document["artist_aliases"]),
        "title_noise": len(document["title_noise"]),
    }


@app.get("/api/settings", dependencies=[Depends(require_api_key)])
def settings() -> dict[str, Any]:
    def query(cursor: Any) -> dict[str, Any]:
        cursor.execute(
            """
            select active_rules, draft_rules, active_version, draft_version,
                   updated_at, applied_at
            from public.normalization_rule_config
            where singleton_id = 1
            """
        )
        config = cursor.fetchone()
        if config is None:
            raise HTTPException(
                status_code=503,
                detail="La configuración de Ajustes no está inicializada.",
            )
        cursor.execute(
            """
            select count(*) as count
            from public.tracks as tracks
            left join public.track_review_decisions as decisions
              on decisions.track_id = tracks.id
            where tracks.review_reason is not null
              and decisions.track_id is null
            """
        )
        pending_count = cursor.fetchone()["count"]
        cursor.execute(
            """
            select count(*) as count
            from public.metadata_enrichment_reviews
            where status = 'pending'
            """
        )
        pending_enrichment_count = cursor.fetchone()["count"]
        return {
            "active_rules": config["active_rules"],
            "draft_rules": config["draft_rules"],
            "active_version": config["active_version"],
            "draft_version": config["draft_version"],
            "updated_at": config["updated_at"],
            "applied_at": config["applied_at"],
            "pending_reviews": pending_count,
            "pending_enrichment_reviews": pending_enrichment_count,
            "active_rule_counts": _settings_rule_counts(config["active_rules"]),
            "draft_rule_counts": _settings_rule_counts(config["draft_rules"]),
        }

    return _query_database(query)


@app.get(
    "/api/settings/enrichment-reviews",
    dependencies=[Depends(require_api_key)],
)
def settings_enrichment_reviews(
    status: Annotated[
        str, Query(pattern="^(pending|accepted|dismissed|no_match|all)$")
    ] = "pending",
    search: Annotated[str, Query(max_length=120)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> dict[str, Any]:
    search_pattern = f"%{search.strip()}%"

    def query(cursor: Any) -> dict[str, Any]:
        cursor.execute(
            """
            select id, entity_type, entity_id, display_name, query_context,
                   candidates, reason, status, selected_mbid, created_at,
                   count(*) over() as total_count
            from public.metadata_enrichment_reviews
            where (%s = 'all' or status = %s)
              and (
                  %s = ''
                  or display_name ilike %s
                  or reason ilike %s
                  or query_context::text ilike %s
              )
            order by case status when 'pending' then 0 when 'no_match' then 1
                     when 'accepted' then 2 else 3 end,
                     created_at desc, id
            limit %s offset %s
            """,
            (
                status,
                status,
                search.strip(),
                search_pattern,
                search_pattern,
                search_pattern,
                limit,
                offset,
            ),
        )
        rows = list(cursor.fetchall())
        total = rows[0]["total_count"] if rows else 0
        for row in rows:
            row.pop("total_count", None)
        return {"items": rows, "total": total, "limit": limit, "offset": offset}

    return _query_database(query)


@app.post(
    "/api/settings/enrichment-reviews/{review_id}/resolve",
    dependencies=[Depends(require_api_key)],
)
def resolve_enrichment_review(
    review_id: int,
    payload: dict[str, Any],
) -> dict[str, str]:
    action = payload.get("action")
    candidate_index = payload.get("candidate_index")
    if action not in {"accept", "dismiss"}:
        raise HTTPException(status_code=422, detail="La acción de revisión no es válida.")
    if action == "accept" and (
        isinstance(candidate_index, bool)
        or not isinstance(candidate_index, int)
        or candidate_index < 0
    ):
        raise HTTPException(
            status_code=422,
            detail="Selecciona una coincidencia MusicBrainz válida.",
        )

    def resolve(cursor: Any) -> dict[str, str]:
        cursor.execute(
            """
            select id, entity_type, entity_id, candidates, status
            from public.metadata_enrichment_reviews
            where id = %s
            for update
            """,
            (review_id,),
        )
        review = cursor.fetchone()
        if review is None or review["status"] != "pending":
            raise HTTPException(
                status_code=404,
                detail="La revisión ya no está pendiente.",
            )
        if action == "accept":
            candidates = review["candidates"]
            if (
                not isinstance(candidates, list)
                or candidate_index >= len(candidates)
                or not isinstance(candidates[candidate_index], dict)
            ):
                raise HTTPException(
                    status_code=422,
                    detail="La coincidencia seleccionada ya no está disponible.",
                )
            candidate = candidates[candidate_index]
            mbid = candidate.get("mbid")
            if not isinstance(mbid, str) or not mbid:
                raise HTTPException(
                    status_code=422,
                    detail="La coincidencia no contiene un MBID válido.",
                )
            selected_mbid = mbid
            if review["entity_type"] == "track":
                duration = candidate.get("duration_ms")
                if isinstance(duration, bool) or not isinstance(duration, int) or duration < 0:
                    duration = None
                releases = candidate.get("releases")
                releases = releases if isinstance(releases, list) else []
                exact_releases = (
                    [item for item in releases if isinstance(item, dict)]
                    if candidate.get("release_exact") and len(releases) == 1
                    else []
                )
                release = exact_releases[0] if len(exact_releases) == 1 else {}
                release_id = release.get("mbid")
                release_id = release_id if isinstance(release_id, str) else None
                release_group_id = release.get("release_group_mbid")
                release_group_id = (
                    release_group_id if isinstance(release_group_id, str) else None
                )
                release_type = release.get("release_type")
                release_type = release_type if isinstance(release_type, str) else None
                date_value = release.get("date")
                release_year = None
                if isinstance(date_value, str) and len(date_value) >= 4:
                    try:
                        release_year = int(date_value[:4])
                    except ValueError:
                        release_year = None
                cursor.execute(
                    """
                    insert into public.track_enrichment (
                        track_id, recording_mbid, release_mbid, release_group_mbid,
                        duration_ms, release_year, release_type, source
                    )
                    values (%s, %s, %s, %s, %s, %s, %s, 'musicbrainz-review')
                    on conflict (track_id) do update set
                        recording_mbid = excluded.recording_mbid,
                        release_mbid = coalesce(excluded.release_mbid, track_enrichment.release_mbid),
                        release_group_mbid = coalesce(excluded.release_group_mbid, track_enrichment.release_group_mbid),
                        duration_ms = coalesce(excluded.duration_ms, track_enrichment.duration_ms),
                        release_year = coalesce(excluded.release_year, track_enrichment.release_year),
                        release_type = coalesce(excluded.release_type, track_enrichment.release_type),
                        source = 'musicbrainz-review',
                        enriched_at = now()
                    """,
                    (
                        review["entity_id"],
                        mbid,
                        release_id,
                        release_group_id,
                        duration,
                        release_year,
                        release_type,
                    ),
                )
            else:
                area = candidate.get("area")
                artist_type = candidate.get("artist_type")
                gender = candidate.get("gender")
                country = candidate.get("country")
                disambiguation = candidate.get("disambiguation")
                begin_year = candidate.get("begin_year")
                end_year = candidate.get("end_year")
                begin_year = begin_year if isinstance(begin_year, int) and not isinstance(begin_year, bool) else None
                end_year = end_year if isinstance(end_year, int) and not isinstance(end_year, bool) else None
                aliases = candidate.get("aliases")
                tags = candidate.get("tags")
                cursor.execute(
                    """
                    insert into public.artist_enrichment (
                        artist_id, artist_mbid, area, artist_type, begin_year,
                        end_year, gender, country, disambiguation, artist_aliases,
                        artist_tags, source
                    )
                    values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, 'musicbrainz-review')
                    on conflict (artist_id) do update set
                        artist_mbid = excluded.artist_mbid,
                        area = coalesce(excluded.area, artist_enrichment.area),
                        artist_type = coalesce(excluded.artist_type, artist_enrichment.artist_type),
                        begin_year = coalesce(excluded.begin_year, artist_enrichment.begin_year),
                        end_year = coalesce(excluded.end_year, artist_enrichment.end_year),
                        gender = coalesce(excluded.gender, artist_enrichment.gender),
                        country = coalesce(excluded.country, artist_enrichment.country),
                        disambiguation = coalesce(excluded.disambiguation, artist_enrichment.disambiguation),
                        artist_aliases = case
                            when excluded.artist_aliases = '[]'::jsonb then artist_enrichment.artist_aliases
                            else excluded.artist_aliases
                        end,
                        artist_tags = case
                            when excluded.artist_tags = '[]'::jsonb then artist_enrichment.artist_tags
                            else excluded.artist_tags
                        end,
                        source = 'musicbrainz-review',
                        enriched_at = now()
                    """,
                    (
                        review["entity_id"],
                        mbid,
                        area if isinstance(area, str) else None,
                        artist_type if isinstance(artist_type, str) else None,
                        begin_year,
                        end_year,
                        gender if isinstance(gender, str) else None,
                        country if isinstance(country, str) else None,
                        disambiguation if isinstance(disambiguation, str) else None,
                        json.dumps(
                            aliases if isinstance(aliases, list) else [],
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            tags if isinstance(tags, list) else [],
                            ensure_ascii=False,
                        ),
                    ),
                )
        else:
            selected_mbid = None
        cursor.execute(
            """
            update public.metadata_enrichment_reviews
            set status = %s,
                selected_mbid = %s,
                updated_at = now(),
                resolved_at = now()
            where id = %s
            """,
            (
                "accepted" if action == "accept" else "dismissed",
                selected_mbid,
                review_id,
            ),
        )
        if action == "accept":
            entity_id = int(review["entity_id"])
            if review["entity_type"] == "track":
                enqueue_track(cursor, entity_id)
            else:
                enqueue_artist(cursor, entity_id)
        return {"status": "accepted" if action == "accept" else "dismissed"}

    return _write_database(resolve)


@app.get("/api/settings/reviews", dependencies=[Depends(require_api_key)])
def settings_reviews(
    status: Annotated[str, Query(pattern="^(pending|accepted|all)$")] = "pending",
    search: Annotated[str, Query(max_length=120)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> dict[str, Any]:
    search_pattern = f"%{search.strip()}%"

    def query(cursor: Any) -> dict[str, Any]:
        cursor.execute(
            """
            select tracks.id as track_id,
                   tracks.raw_artist,
                   tracks.raw_album,
                   tracks.raw_title,
                   tracks.title,
                   tracks.album,
                   tracks.review_reason,
                   coalesce(plays.play_count, 0) as play_count,
                   decisions.status as review_status,
                   decisions.note as review_note,
                   coalesce(credits.artists, '[]'::jsonb) as artists,
                   count(*) over() as total_count
            from public.tracks as tracks
            left join (
                select track_id, count(*) as play_count
                from public.plays
                group by track_id
            ) as plays on plays.track_id = tracks.id
            left join public.track_review_decisions as decisions
              on decisions.track_id = tracks.id
            left join (
                select links.track_id,
                       jsonb_agg(
                           jsonb_build_object(
                               'name', artists.name,
                               'role', links.role,
                               'position', links.position
                           )
                           order by links.position
                       ) as artists,
                       string_agg(artists.name, ' ') as searchable_names
                from public.track_artists as links
                join public.artists as artists on artists.id = links.artist_id
                group by links.track_id
            ) as credits on credits.track_id = tracks.id
            where tracks.review_reason is not null
              and (
                  %s = 'all'
                  or (%s = 'pending' and decisions.track_id is null)
                  or (%s = 'accepted' and decisions.status = 'accepted')
              )
              and (
                  %s = ''
                  or tracks.raw_artist ilike %s
                  or tracks.raw_title ilike %s
                  or tracks.title ilike %s
                  or coalesce(credits.searchable_names, '') ilike %s
              )
            order by case when decisions.status = 'accepted' then 1 else 0 end,
                     plays.play_count desc nulls last,
                     tracks.raw_title,
                     tracks.id
            limit %s offset %s
            """,
            (
                status,
                status,
                status,
                search.strip(),
                search_pattern,
                search_pattern,
                search_pattern,
                search_pattern,
                limit,
                offset,
            ),
        )
        rows = list(cursor.fetchall())
        total = rows[0]["total_count"] if rows else 0
        for row in rows:
            row.pop("total_count", None)
        return {
            "items": rows,
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    return _query_database(query)


@app.get("/api/settings/tracks", dependencies=[Depends(require_api_key)])
def settings_tracks(
    search: Annotated[str, Query(max_length=120)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> dict[str, Any]:
    term = search.strip()
    if len(term) < 2:
        return {"items": [], "total": 0, "limit": limit, "offset": offset}
    pattern = f"%{term}%"

    def query(cursor: Any) -> dict[str, Any]:
        cursor.execute(
            """
            select tracks.id as track_id,
                   tracks.raw_artist,
                   tracks.raw_album,
                   tracks.raw_title,
                   tracks.title,
                   tracks.album,
                   tracks.review_reason,
                   coalesce(plays.play_count, 0) as play_count,
                   coalesce(credits.artists, '[]'::jsonb) as artists,
                   count(*) over() as total_count
            from public.tracks as tracks
            left join (
                select track_id, count(*) as play_count
                from public.plays
                group by track_id
            ) as plays on plays.track_id = tracks.id
            left join (
                select links.track_id,
                       jsonb_agg(
                           jsonb_build_object(
                               'name', artists.name,
                               'role', links.role,
                               'position', links.position
                           )
                           order by links.position
                       ) as artists,
                       string_agg(artists.name, ' ') as searchable_names
                from public.track_artists as links
                join public.artists as artists on artists.id = links.artist_id
                group by links.track_id
            ) as credits on credits.track_id = tracks.id
            where tracks.raw_artist ilike %s
               or tracks.raw_title ilike %s
               or tracks.title ilike %s
               or coalesce(credits.searchable_names, '') ilike %s
            order by plays.play_count desc nulls last, tracks.raw_title, tracks.id
            limit %s offset %s
            """,
            (pattern, pattern, pattern, pattern, limit, offset),
        )
        rows = list(cursor.fetchall())
        total = rows[0]["total_count"] if rows else 0
        for row in rows:
            row.pop("total_count", None)
        return {
            "items": rows,
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    return _query_database(query)


@app.put("/api/settings/rules/draft", dependencies=[Depends(require_api_key)])
def save_settings_draft(payload: dict[str, Any]) -> dict[str, int]:
    version = payload.get("draft_version")
    document = payload.get("rules")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise HTTPException(status_code=422, detail="La versión de reglas no es válida.")
    try:
        rules_from_document(document)
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    serialized_document = json.dumps(document, ensure_ascii=False)

    def update(cursor: Any) -> dict[str, int]:
        cursor.execute(
            """
            select draft_version
            from public.normalization_rule_config
            where singleton_id = 1
            for update
            """
        )
        config = cursor.fetchone()
        if config is None:
            raise HTTPException(
                status_code=503,
                detail="La configuración de Ajustes no está inicializada.",
            )
        if config["draft_version"] != version:
            raise HTTPException(
                status_code=409,
                detail="Las reglas cambiaron en otra sesión. Recarga Ajustes.",
            )
        next_version = version + 1
        cursor.execute(
            """
            update public.normalization_rule_config
            set draft_rules = %s::jsonb,
                draft_version = %s,
                updated_at = now()
            where singleton_id = 1
            """,
            (serialized_document, next_version),
        )
        return {"draft_version": next_version}

    return _write_database(update)


@app.post("/api/settings/preview", dependencies=[Depends(require_api_key)])
def preview_settings() -> dict[str, Any]:
    def preview(cursor: Any) -> dict[str, Any]:
        cursor.execute(
            """
            select draft_rules, draft_version
            from public.normalization_rule_config
            where singleton_id = 1
            """
        )
        config = cursor.fetchone()
        if config is None:
            raise HTTPException(
                status_code=503,
                detail="La configuración de Ajustes no está inicializada.",
            )
        document = config["draft_rules"]
        try:
            rules = rules_from_document(document)
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from None
        prepared = prepare_database_rebuild(cursor, rules)
        return {
            "draft_version": config["draft_version"],
            "preview_token": _settings_preview_token(
                config["draft_version"], document
            ),
            "total_tracks": prepared.total_tracks,
            "changed_tracks": len(prepared.changed_track_ids),
            "pending_reviews": prepared.pending_reviews,
            "unique_artists": prepared.unique_artists,
            "examples": prepared.changed_examples,
        }

    return _query_database(preview)


@app.post("/api/settings/apply", dependencies=[Depends(require_api_key)])
def apply_settings(payload: dict[str, Any]) -> dict[str, int]:
    version = payload.get("draft_version")
    preview_token = payload.get("preview_token")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise HTTPException(status_code=422, detail="La versión de reglas no es válida.")
    if not isinstance(preview_token, str) or not preview_token:
        raise HTTPException(status_code=422, detail="Debes previsualizar las reglas.")

    def apply(cursor: Any) -> dict[str, int]:
        cursor.execute(
            """
            select draft_rules, draft_version, active_version
            from public.normalization_rule_config
            where singleton_id = 1
            for update
            """
        )
        config = cursor.fetchone()
        if config is None:
            raise HTTPException(
                status_code=503,
                detail="La configuración de Ajustes no está inicializada.",
            )
        if config["draft_version"] != version:
            raise HTTPException(
                status_code=409,
                detail="Las reglas cambiaron después de la vista previa. Vuelve a previsualizar.",
            )
        expected_token = _settings_preview_token(version, config["draft_rules"])
        if not secrets.compare_digest(preview_token, expected_token):
            raise HTTPException(
                status_code=409,
                detail="La vista previa no corresponde a estas reglas.",
            )
        try:
            rules = rules_from_document(config["draft_rules"])
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from None
        prepared = prepare_database_rebuild(cursor, rules)
        apply_database_rebuild(cursor, prepared)
        if prepared.changed_track_ids:
            cursor.execute(
                """
                delete from public.track_review_decisions
                where track_id = any(%s)
                """,
                (prepared.changed_track_ids,),
            )
        active_version = int(config["active_version"]) + 1
        cursor.execute(
            """
            update public.normalization_rule_config
            set active_rules = draft_rules,
                active_version = %s,
                applied_at = now()
            where singleton_id = 1
            """,
            (active_version,),
        )
        return {
            "active_version": active_version,
            "changed_tracks": len(prepared.changed_track_ids),
            "pending_reviews": prepared.pending_reviews,
            "unique_artists": prepared.unique_artists,
        }

    return _write_database(apply)


@app.post(
    "/api/settings/reviews/{track_id}/accept",
    dependencies=[Depends(require_api_key)],
)
def accept_settings_review(
    track_id: int,
    payload: dict[str, Any],
) -> dict[str, str]:
    note = payload.get("note", "")
    if not isinstance(note, str) or len(note) > 1000:
        raise HTTPException(
            status_code=422,
            detail="La nota debe ser texto de hasta 1000 caracteres.",
        )

    def accept(cursor: Any) -> dict[str, str]:
        cursor.execute(
            """
            insert into public.track_review_decisions (track_id, status, note)
            select id, 'accepted', %s
            from public.tracks
            where id = %s and review_reason is not null
            on conflict (track_id) do update
            set status = excluded.status,
                note = excluded.note,
                updated_at = now()
            """,
            (note.strip(), track_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(
                status_code=404,
                detail="La pista pendiente no existe o ya fue corregida.",
            )
        return {"status": "accepted"}

    return _write_database(accept)


@app.get("/api/new-artists", dependencies=[Depends(require_api_key)])
def new_artists(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_new_artists(cursor, date_range, _timezone_name())
    )


@app.get("/api/streaks", dependencies=[Depends(require_api_key)])
def streaks(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_streaks(cursor, date_range, _timezone_name())
    )


@app.get("/api/records", dependencies=[Depends(require_api_key)])
def records(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_records(cursor, date_range, _timezone_name())
    )


@app.get("/api/recap", dependencies=[Depends(require_api_key)])
def recap(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_yearly_recap(cursor, date_range, _timezone_name())
    )


@app.get("/api/report-history", dependencies=[Depends(require_api_key)])
def report_history(
    period: ReportPeriod,
    season_system: SeasonSystem = "anime",
    limit: Annotated[int, Query(ge=1, le=120)] = 120,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_period_reports(
            cursor,
            _timezone_name(),
            period,
            limit,
            offset,
            season_system,
        )
    )


@app.get("/api/period-leaders", dependencies=[Depends(require_api_key)])
def period_leaders(
    period: LeaderPeriod,
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_period_leader_wins(
            cursor,
            _timezone_name(),
            period,
        )
    )


@app.get("/api/obsessions", dependencies=[Depends(require_api_key)])
def obsessions(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    period: ObsessionsPeriod = "day",
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_obsessions(
            cursor,
            date_range,
            _timezone_name(),
            limit,
            period,
        )
    )


@app.get("/api/collabs", dependencies=[Depends(require_api_key)])
def collaborations(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> dict[str, list[dict[str, Any]]]:
    return _query_database(
        lambda cursor: get_collaborations(cursor, date_range, limit)
    )


@app.get("/api/recent", dependencies=[Depends(require_api_key)])
def recent(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_recent(cursor, date_range, limit)
    )
