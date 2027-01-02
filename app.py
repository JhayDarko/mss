"""FastAPI application for the public Last.fm statistics dashboard."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool, PoolTimeout

from core.achievements.api import (
    get_achievement_album,
    get_achievement_artist,
    get_achievement_catalog,
    get_achievement_leaders,
    get_achievement_overview,
    get_achievement_recent,
    get_achievement_track,
)
from core.achievements.catalog import CATALOG_VERSION
from core.achievements.service import refresh_achievements
from core.config import load_env_file
from core.ingest import ingest_live_listens, parse_listen_payload
from core.musicbrainz_queue import enqueue_artist, enqueue_track
from core.normalize import normalize_track, song_fingerprint
from core.rebuild import apply_database_rebuild, prepare_database_rebuild
from core.rollups import refresh_rollups
from core.rule_documents import (
    load_active_rules,
    rules_from_document,
)
from core.stats_meta import bump_stats_versions
from core.stats_sql import (
    ArtistRole,
    DateRange,
    Entity,
    LeaderPeriod,
    Metric,
    ObsessionsPeriod,
    RangePreset,
    ReportPeriod,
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
    get_yearly_highlights,
    get_yearly_recap,
    resolve_date_range,
)

PROJECT_ROOT = Path(__file__).resolve().parent
NOW_PLAYING_TTL = timedelta(minutes=10)
load_env_file(PROJECT_ROOT / ".env")

app = FastAPI(title="Last.fm Stats Lite", docs_url=None, redoc_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1024)

Result = TypeVar("Result")
_request_timings: ContextVar[dict[str, float] | None] = ContextVar(
    "request_timings", default=None
)
_request_cache_context: ContextVar[dict[str, Any] | None] = ContextVar(
    "request_cache_context", default=None
)
_cache_response_state: ContextVar[dict[str, Any] | None] = ContextVar(
    "cache_response_state", default=None
)
_pool_lock = threading.Lock()
_database_pool: ConnectionPool | None = None
_database_pool_url: str | None = None
_CACHEABLE_API_PATHS = {
    "achievements/album",
    "achievements/artist",
    "achievements/catalog",
    "achievements/leaders",
    "achievements/overview",
    "achievements/recent",
    "achievements/track",
    "activity",
    "artist-lifecycle",
    "bootstrap/habits",
    "bootstrap/history",
    "bootstrap/summary",
    "collabs",
    "comparisons",
    "data-quality",
    "enrichment",
    "inactive-artists",
    "marathons",
    "milestones",
    "new-artists",
    "obsessions",
    "period-leaders",
    "recent",
    "recap",
    "records",
    "report-history",
    "sessions",
    "streaks",
    "summary",
    "timeline",
    "top",
    "yearly-highlights",
}


def _cache_context(request: Request) -> dict[str, Any] | None:
    if request.method != "GET" or not request.url.path.startswith("/api/"):
        return None
    endpoint = request.url.path.removeprefix("/api/")
    if endpoint not in _CACHEABLE_API_PATHS:
        return None

    timezone_name = _timezone_name()
    try:
        today = datetime.now(ZoneInfo(timezone_name)).date()
    except ZoneInfoNotFoundError:
        today = datetime.now(UTC).date()
    params: dict[str, Any] = dict(request.query_params)
    if endpoint.startswith("achievements/"):
        params["_catalog_revision"] = CATALOG_VERSION
    if endpoint == "obsessions":
        params["_cache_revision"] = "historical-windows-v1"
    if any(key in params for key in ("range", "from", "to")):
        try:
            bounds = resolve_date_range(
                params.get("range", "all"),
                date.fromisoformat(params["from"]) if params.get("from") else None,
                date.fromisoformat(params["to"]) if params.get("to") else None,
                timezone_name,
            )
        except (ValueError, ZoneInfoNotFoundError):
            bounds = None
        if bounds is not None:
            today = datetime.now(ZoneInfo(timezone_name)).date()
            params.pop("range", None)
            params.pop("from", None)
            params.pop("to", None)
            params["resolved_range"] = [
                bounds.start.isoformat(),
                bounds.end_exclusive.isoformat(),
            ]

    canonical = {
        "endpoint": endpoint,
        "params": params,
        "timezone": timezone_name,
        "today": today.isoformat(),
    }
    bounds_values = params.get("resolved_range")
    historical = bool(
        bounds_values
        and datetime.fromisoformat(bounds_values[1]).date() <= today
    )
    raw_key = json.dumps(canonical, sort_keys=True, default=str)
    digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    return {
        "cache_key": f"{endpoint}:{digest}",
        "scope": "history" if historical else "data",
        "version_field": "history_version" if historical else "data_version",
        "if_none_match": request.headers.get("if-none-match", ""),
    }


@app.middleware("http")
async def add_server_timing(request: Request, call_next):
    started = time.perf_counter()
    timings = {"connect": 0.0, "query": 0.0}
    timing_token = _request_timings.set(timings)
    cache_token = _request_cache_context.set(_cache_context(request))
    cache_state: dict[str, Any] = {}
    cache_state_token = _cache_response_state.set(cache_state)
    try:
        response = await call_next(request)
        if cache_state.get("etag"):
            headers = {
                "ETag": cache_state["etag"],
                "Cache-Control": "private, no-cache",
            }
            if cache_state["not_modified"]:
                response = Response(status_code=304, headers=headers)
            else:
                response.headers.update(headers)
        total_ms = (time.perf_counter() - started) * 1000
        response.headers["Server-Timing"] = (
            f"connect;dur={timings['connect']:.2f}, "
            f"query;dur={timings['query']:.2f}, total;dur={total_ms:.2f}"
        )
        return response
    finally:
        _cache_response_state.reset(cache_state_token)
        _request_cache_context.reset(cache_token)
        _request_timings.reset(timing_token)


def _record_timing(name: str, started: float) -> None:
    timings = _request_timings.get()
    if timings is not None:
        timings[name] += (time.perf_counter() - started) * 1000


def _cached_query(cursor: Any, operation: Callable[[Any], Result]) -> Result:
    context = _request_cache_context.get()
    if context is None:
        return operation(cursor)

    cursor.execute(
        """
        select data_version, history_version
        from public.stats_meta
        where id = 1
        """
    )
    meta = cursor.fetchone()
    if meta is None:
        raise HTTPException(status_code=503, detail="Servicio no disponible.")
    version = int(meta[context["version_field"]])
    etag = f'W/"{context["scope"]}-{version}-{context["cache_key"].split(":", 1)[1]}"'
    state = _cache_response_state.get()
    if state is not None:
        state.update(etag=etag, not_modified=False)

    if "*" in context["if_none_match"].split(",") or etag in {
        value.strip() for value in context["if_none_match"].split(",")
    }:
        if state is not None:
            state["not_modified"] = True
        return Response(
            status_code=304,
            headers={
                "ETag": etag,
                "Cache-Control": "private, no-cache",
            },
        )

    cursor.execute(
        """
        select payload
        from public.api_cache
        where cache_key = %s and scope = %s and version = %s
        """,
        (context["cache_key"], context["scope"], version),
    )
    hit = cursor.fetchone()
    if hit is not None:
        return hit["payload"]

    payload = jsonable_encoder(operation(cursor))
    cursor.execute(
        """
        insert into public.api_cache (cache_key, scope, version, payload)
        values (%s, %s, %s, %s)
        on conflict (cache_key) do update
        set scope = excluded.scope,
            version = excluded.version,
            payload = excluded.payload,
            computed_at = now()
        """,
        (context["cache_key"], context["scope"], version, Jsonb(payload)),
    )
    return payload


def _get_database_pool() -> ConnectionPool:
    global _database_pool, _database_pool_url
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise HTTPException(status_code=503, detail="Servicio no disponible.")
    if _database_pool is not None and _database_pool_url == database_url:
        return _database_pool

    with _pool_lock:
        if _database_pool is None or _database_pool_url != database_url:
            if _database_pool is not None:
                _database_pool.close()
            _database_pool = ConnectionPool(
                conninfo=database_url,
                min_size=0,
                max_size=3,
                open=False,
                kwargs={
                    "sslmode": "require",
                    "connect_timeout": 10,
                    "prepare_threshold": None,
                    "row_factory": dict_row,
                },
            )
            _database_pool.open(wait=False)
            _database_pool_url = database_url
    return _database_pool


def _run_database_operation(
    operation: Callable[[Any], Result],
    *,
    use_cache: bool,
) -> Result:
    try:
        pool = _get_database_pool()
        connect_started = time.perf_counter()
        connected = False
        try:
            with pool.connection() as connection:
                _record_timing("connect", connect_started)
                connected = True
                query_started = time.perf_counter()
                try:
                    with connection.cursor() as cursor:
                        result = (
                            _cached_query(cursor, operation)
                            if use_cache
                            else operation(cursor)
                        )
                finally:
                    _record_timing("query", query_started)
                return result
        finally:
            if not connected:
                _record_timing("connect", connect_started)
    except (psycopg.Error, PoolTimeout):
        raise HTTPException(
            status_code=503,
            detail="Servicio no disponible.",
        ) from None


def _query_database(operation: Callable[[Any], Result]) -> Result:
    return _run_database_operation(operation, use_cache=True)


def _write_database(operation: Callable[[Any], Result]) -> Result:
    return _run_database_operation(operation, use_cache=False)


def require_admin_key(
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
            timezone_name=_timezone_name(),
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


@app.get("/api/pano-log", dependencies=[Depends(require_admin_key)])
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
        deleted = max(cursor.rowcount, 0)
        cursor.execute(
            """
            delete from public.api_cache
            where computed_at < now() - interval '30 days'
            """
        )
        return {"deleted": deleted}

    return _write_database(delete_expired_logs)


@app.get("/api/now-playing")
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


@app.get("/api/summary")
def summary(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_summary(cursor, date_range, _timezone_name())
    )


@app.get("/api/top")
def top(
    entity: Entity,
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    role: ArtistRole = "all",
    metric: Metric = "plays",
    limit: Annotated[int, Query(ge=1, le=101)] = 10,
    offset: Annotated[int, Query(ge=0, le=1000000)] = 0,
    search: Annotated[str, Query(max_length=100)] = "",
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
    if search.strip() and entity != "artist":
        raise HTTPException(
            status_code=422,
            detail="La búsqueda solo se aplica al ranking de artistas.",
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
            search_term=search.strip(),
        )
    )


@app.get("/api/artist-profile")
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


@app.get("/api/track-profile")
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


@app.get("/api/album-profile")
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


@app.get("/api/timeline")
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


@app.get("/api/activity")
def activity(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_activity(cursor, date_range, _timezone_name())
    )


@app.get("/api/sessions")
def sessions(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_sessions(cursor, date_range, _timezone_name())
    )


@app.get("/api/artist-lifecycle")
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


@app.get("/api/inactive-artists")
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


@app.get("/api/marathons")
def artist_marathons(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_artist_marathons(cursor, date_range, limit)
    )


@app.get("/api/comparisons")
def comparisons() -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_comparisons(cursor, _timezone_name())
    )


@app.get("/api/milestones")
def milestones() -> dict[str, Any]:
    return _query_database(get_milestones)


@app.get("/api/achievements/overview")
def achievements_overview() -> dict[str, Any]:
    return _query_database(get_achievement_overview)


@app.get("/api/achievements/status")
def achievements_status() -> dict[str, Any]:
    def query(cursor: Any) -> dict[str, Any]:
        cursor.execute(
            """
            select catalog_version, computed_for_data_version, computed_at,
                   (select data_version from public.stats_meta where id = 1)
                       as current_data_version
            from public.achievement_state
            where id = 1
            """
        )
        state = cursor.fetchone()
        return {
            "available": True,
            "computed": state is not None,
            "catalog_version": int(state["catalog_version"]) if state else None,
            "current_catalog_version": CATALOG_VERSION,
            "computed_for_data_version": (
                int(state["computed_for_data_version"])
                if state and state["computed_for_data_version"] is not None
                else None
            ),
            "current_data_version": (
                int(state["current_data_version"])
                if state and state["current_data_version"] is not None
                else None
            ),
            "computed_at": state["computed_at"] if state else None,
        }

    return _run_database_operation(query, use_cache=False)


@app.post(
    "/api/achievements/recalculate",
    dependencies=[Depends(require_admin_key)],
)
def achievements_recalculate() -> dict[str, Any]:
    def recalculate(cursor: Any) -> dict[str, Any]:
        refresh_achievements(cursor, timezone_name=_timezone_name())
        bump_stats_versions(cursor, data=True)
        cursor.execute(
            """
            select catalog_version, computed_for_data_version, computed_at
            from public.achievement_state
            where id = 1
            """
        )
        state = cursor.fetchone()
        return {
            "recalculated": True,
            "catalog_version": int(state["catalog_version"]),
            "computed_for_data_version": int(state["computed_for_data_version"]),
            "computed_at": state["computed_at"],
        }

    return _write_database(recalculate)


@app.get("/api/achievements/catalog")
def achievements_catalog(
    entity: Annotated[Literal["artist", "track", "album", "global"] | None, Query()] = None,
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_achievement_catalog(cursor, entity)
    )


@app.get("/api/achievements/artist")
def achievements_artist(
    name: Annotated[str | None, Query(max_length=200)] = None,
    artist_id: Annotated[int | None, Query(ge=1)] = None,
) -> dict[str, Any]:
    today = datetime.now(ZoneInfo(_timezone_name())).date()
    return _query_database(
        lambda cursor: get_achievement_artist(
            cursor,
            name=name,
            artist_id=artist_id,
            today=today,
        )
    )


@app.get("/api/achievements/track")
def achievements_track(
    title: Annotated[str, Query(min_length=1, max_length=300)],
    artists: Annotated[list[str] | None, Query()] = None,
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_achievement_track(
            cursor,
            title=title,
            artists=artists or [],
        )
    )


@app.get("/api/achievements/album")
def achievements_album(
    name: Annotated[str, Query(min_length=1, max_length=300)],
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_achievement_album(cursor, name=name)
    )


@app.get("/api/achievements/leaders")
def achievements_leaders(
    code: Annotated[str | None, Query(max_length=80)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_achievement_leaders(cursor, code=code, limit=limit)
    )


@app.get("/api/achievements/recent")
def achievements_recent(
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=1000)] = None,
    entity: Annotated[Literal["artist", "track", "album", "global"] | None, Query()] = None,
    unseen: bool = False,
) -> dict[str, Any]:
    return _query_database(
        lambda database_cursor: get_achievement_recent(
            database_cursor,
            limit=limit,
            cursor_value=cursor,
            entity=entity,
            unseen=unseen,
        )
    )


@app.post("/api/achievements/seen")
def achievements_seen(payload: dict[str, Any]) -> dict[str, int]:
    ids = payload.get("ids")
    until_value = payload.get("until")
    until: datetime | None = None
    if isinstance(ids, list):
        if not ids:
            raise HTTPException(status_code=422, detail="La lista de logros está vacía.")
        parsed_ids: list[tuple[str, int, str, int]] = []
        for item in ids:
            if not isinstance(item, dict):
                raise HTTPException(status_code=422, detail="El identificador de logro no es válido.")
            entity_type = item.get("entity_type")
            entity_id = item.get("entity_id")
            code = item.get("code")
            tier = item.get("tier")
            if (
                not isinstance(entity_type, str)
                or entity_type not in {"artist", "track", "album", "global"}
                or isinstance(entity_id, bool)
                or not isinstance(entity_id, int)
                or not isinstance(code, str)
                or isinstance(tier, bool)
                or not isinstance(tier, int)
                or not 1 <= tier <= 6
            ):
                raise HTTPException(status_code=422, detail="El identificador de logro no es válido.")
            parsed_ids.append((entity_type, entity_id, code, tier))
    elif isinstance(until_value, str):
        try:
            until = datetime.fromisoformat(until_value)
        except ValueError:
            raise HTTPException(status_code=422, detail="La fecha de logros no es válida.") from None
        if until.tzinfo is None:
            raise HTTPException(status_code=422, detail="La fecha debe incluir zona horaria.")
        parsed_ids = []
    else:
        raise HTTPException(
            status_code=422,
            detail="Indica «until» o una lista de identificadores de logros.",
        )

    def mark_seen(cursor: Any) -> dict[str, int]:
        if until is not None:
            cursor.execute(
                """
                update public.achievement_unlock
                set seen_at = now()
                where seen_at is null and detected_at <= %s
                """,
                (until,),
            )
            return {"marked": max(cursor.rowcount, 0)}
        marked = 0
        for entity_type, entity_id, code, tier in parsed_ids:
            cursor.execute(
                """
                update public.achievement_unlock
                set seen_at = now()
                where entity_type = %s and entity_id = %s
                  and code = %s and tier = %s and seen_at is null
                """,
                (entity_type, entity_id, code, tier),
            )
            marked += max(cursor.rowcount, 0)
        return {"marked": marked}

    return _write_database(mark_seen)


@app.get("/api/enrichment")
def enrichment(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_enrichment_stats(
            cursor,
            date_range,
        )
    )


@app.get("/api/data-quality")
def data_quality() -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_data_quality(cursor, load_active_rules(cursor))
    )


@app.get("/api/bootstrap/{view}")
def bootstrap_view(
    view: Literal["summary", "habits", "history"],
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    by: TimelineUnit = "month",
    period: ReportPeriod = "week",
    leader_period: LeaderPeriod = "week",
    year: Annotated[int | None, Query(ge=1900, le=2200)] = None,
) -> dict[str, Any]:
    timezone_name = _timezone_name()

    def query(cursor: Any) -> dict[str, Any]:
        if view == "summary":
            return {
                "summary": get_summary(cursor, date_range, timezone_name),
                "timeline": get_timeline(cursor, date_range, timezone_name, by),
                "artists": get_top(
                    cursor, date_range, "artist", role="all",
                    timezone_name=timezone_name, limit=5,
                ),
                "tracks": get_top(
                    cursor, date_range, "track",
                    timezone_name=timezone_name, limit=5,
                ),
                "albums": get_top(
                    cursor, date_range, "album",
                    timezone_name=timezone_name, limit=5,
                ),
                "recent": get_recent(cursor, date_range, limit=5),
            }
        if view == "habits":
            calendar_range = date_range
            return {
                "summary": get_summary(cursor, date_range, timezone_name),
                "activity": get_activity(cursor, date_range, timezone_name),
                "records": get_records(cursor, date_range, timezone_name),
                "recap": get_yearly_recap(cursor, date_range, timezone_name),
                "calendar": get_timeline(
                    cursor, calendar_range, timezone_name, "day"
                ),
                "streaks": get_streaks(cursor, date_range, timezone_name),
                "sessions": get_sessions(cursor, date_range, timezone_name),
                "marathons": get_artist_marathons(cursor, date_range, 20),
            }

        all_range = None
        year_recap = get_yearly_recap(cursor, all_range, timezone_name)
        available_years = [int(item["year"]) for item in year_recap]
        current_year = datetime.now(ZoneInfo(timezone_name)).year
        selected_year = year or (
            current_year if current_year in available_years
            else max(available_years, default=current_year)
        )
        selected_year_range = resolve_date_range(
            "all",
            date(selected_year, 1, 1),
            date(selected_year, 12, 31),
            timezone_name,
        )
        assert selected_year_range is not None
        overall_summary = get_summary(cursor, all_range, timezone_name)
        return {
            "summary": overall_summary,
            "recap": year_recap,
            "yearHighlights": get_yearly_highlights(
                cursor,
                selected_year_range,
            ),
            "overallSummary": overall_summary,
            "comparisons": get_comparisons(cursor, timezone_name),
            "milestones": get_milestones(cursor),
            "marathons": get_artist_marathons(cursor, all_range, 20),
            "quality": get_data_quality(cursor, load_active_rules(cursor)),
            "inactiveArtists": get_inactive_artists(cursor, timezone_name, 90, 50),
            "lifecycle": get_artist_lifecycle(cursor, timezone_name, 30, 100),
            "periodLeaders": get_period_leader_wins(
                cursor, timezone_name, leader_period
            ),
            "report": {
                "period": period,
                "history": get_period_reports(
                    cursor, timezone_name, period, 120, 0
                ),
                "currentYear": selected_year,
                "currentYearSummary": get_summary(
                    cursor, selected_year_range, timezone_name
                ),
            },
        }

    if view == "history":
        date_range = None
    return _query_database(query)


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


@app.get("/api/settings")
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
    dependencies=[Depends(require_admin_key)],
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
        bump_stats_versions(cursor, data=True, history=True)
        if action == "accept":
            entity_id = int(review["entity_id"])
            if review["entity_type"] == "track":
                enqueue_track(cursor, entity_id)
            else:
                enqueue_artist(cursor, entity_id)
        return {"status": "accepted" if action == "accept" else "dismissed"}

    return _write_database(resolve)


@app.get("/api/settings/reviews")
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


@app.get("/api/settings/tracks")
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


@app.put("/api/settings/rules/draft", dependencies=[Depends(require_admin_key)])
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


@app.post("/api/settings/preview", dependencies=[Depends(require_admin_key)])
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


@app.post("/api/settings/apply", dependencies=[Depends(require_admin_key)])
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
        refresh_rollups(cursor, _timezone_name())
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
        bump_stats_versions(cursor, data=True, history=True)
        return {
            "active_version": active_version,
            "changed_tracks": len(prepared.changed_track_ids),
            "pending_reviews": prepared.pending_reviews,
            "unique_artists": prepared.unique_artists,
        }

    return _write_database(apply)


@app.post(
    "/api/settings/reviews/{track_id}/accept",
    dependencies=[Depends(require_admin_key)],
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
        bump_stats_versions(cursor, data=True)
        return {"status": "accepted"}

    return _write_database(accept)


@app.get("/api/new-artists")
def new_artists(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_new_artists(cursor, date_range, _timezone_name())
    )


@app.get("/api/streaks")
def streaks(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_streaks(cursor, date_range, _timezone_name())
    )


@app.get("/api/records")
def records(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> dict[str, Any]:
    return _query_database(
        lambda cursor: get_records(cursor, date_range, _timezone_name())
    )


@app.get("/api/recap")
def recap(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_yearly_recap(cursor, date_range, _timezone_name())
    )


@app.get("/api/yearly-highlights")
def yearly_highlights(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
) -> dict[str, Any]:
    if date_range is None:
        raise HTTPException(
            status_code=422,
            detail="Indica un año completo con los parámetros from y to.",
        )
    year = date_range.start.year
    timezone = ZoneInfo(_timezone_name())
    if (
        date_range.start.date() != date(year, 1, 1)
        or date_range.end_exclusive.astimezone(timezone).date()
        != date(year + 1, 1, 1)
    ):
        raise HTTPException(
            status_code=422,
            detail="El rango del recap debe corresponder a un año calendario completo.",
        )
    return _query_database(
        lambda cursor: get_yearly_highlights(cursor, date_range)
    )


@app.get("/api/report-history")
def report_history(
    period: ReportPeriod,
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
        )
    )


@app.get("/api/period-leaders")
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


@app.get("/api/obsessions")
def obsessions(
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    period: ObsessionsPeriod = "day",
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_obsessions(
            cursor,
            _timezone_name(),
            limit,
            period,
        )
    )


@app.get("/api/collabs")
def collaborations(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> dict[str, list[dict[str, Any]]]:
    return _query_database(
        lambda cursor: get_collaborations(cursor, date_range, limit)
    )


@app.get("/api/recent")
def recent(
    date_range: Annotated[DateRange | None, Depends(get_date_range)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_recent(cursor, date_range, limit)
    )
