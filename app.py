"""FastAPI application for the private Last.fm statistics dashboard."""

from __future__ import annotations

import os
import secrets
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Annotated, Any, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import HTMLResponse
from psycopg.rows import dict_row

from core.config import load_env_file
from core.ingest import ingest_live_listens, parse_listen_payload
from core.normalize import load_rules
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
    require_pano_token(authorization)
    try:
        listens = parse_listen_payload(payload)
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from None

    listen_type = payload.get("listen_type")
    if listen_type == "playing_now":
        return {"status": "ok"}

    def ingest(cursor: Any) -> dict[str, Any]:
        summary = ingest_live_listens(cursor, listens)
        return {
            "status": "ok",
            "accepted": summary.accepted,
            "duplicate": summary.duplicate_plays,
        }

    return _write_database(ingest)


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
    limit: Annotated[int, Query(ge=1, le=2000)] = 1000,
) -> list[dict[str, Any]]:
    return _query_database(
        lambda cursor: get_period_reports(
            cursor,
            _timezone_name(),
            period,
            limit,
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
