"""FastAPI application for the private Last.fm statistics dashboard."""

from __future__ import annotations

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
from core.normalize import load_rules, normalize_track, song_fingerprint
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
    get_yearly_recap,
    resolve_date_range,
)

PROJECT_ROOT = Path(__file__).resolve().parent
NOW_PLAYING_TTL = timedelta(minutes=10)
NOW_PLAYING_RULES = load_rules()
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
    configured_tokens = (
        os.environ.get("PANO_SCROBBLER_TOKEN"),
        os.environ.get("APP_API_KEY"),
    )
    valid_tokens = tuple(
        token for token in configured_tokens if token
    )
    if not valid_tokens:
        raise HTTPException(status_code=503, detail="Servicio no disponible.")

    token: str | None = None
    if authorization:
        scheme, separator, value = authorization.partition(" ")
        if separator and scheme.casefold() in {"token", "bearer"}:
            token = value.strip()
    if token is None or not any(
        secrets.compare_digest(token, configured_token)
        for configured_token in valid_tokens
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
    return FileResponse(PROJECT_ROOT / "public" / "app.v1.js")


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
    try:
        require_pano_token(authorization)
    except HTTPException as http_error:
        validate_status = http_error.status_code
        validate_detail = str(http_error.detail)

        def record_validate_failure(cursor: Any) -> None:
            cursor.execute(
                """
                insert into public.pano_ingest_log (
                    listen_type, payload, auth_valid, status_code, error
                )
                values (%s, %s::jsonb, %s, %s, %s)
                """,
                (
                    "validate-token",
                    "{}",
                    False,
                    validate_status,
                    validate_detail,
                ),
            )

        _write_database(record_validate_failure)
        raise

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

    try:
        require_pano_token(authorization)
    except HTTPException as http_error:
        unauthorized_status = http_error.status_code
        unauthorized_detail = str(http_error.detail)

        def record_unauthorized(cursor: Any) -> None:
            log_request(
                cursor,
                auth_valid=False,
                status_code=unauthorized_status,
                error=unauthorized_detail,
            )

        _write_database(record_unauthorized)
        raise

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
        summary = ingest_live_listens(cursor, listens)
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
            playing_fingerprint = song_fingerprint(
                normalize_track(
                    playing_event["artist_name"],
                    playing_event["release_name"],
                    playing_event["track_name"],
                    NOW_PLAYING_RULES,
                )
            )
            completed_fingerprint = song_fingerprint(
                normalize_track(
                    completed_event["artist_name"],
                    completed_event["release_name"],
                    completed_event["track_name"],
                    NOW_PLAYING_RULES,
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
    return _query_database(lambda cursor: get_data_quality(cursor, load_rules()))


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
