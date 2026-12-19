"""Continuously process the durable MusicBrainz enrichment queue."""

from __future__ import annotations

import logging
import math
import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config import load_env_file
from core.musicbrainz import configure_request_rate_limiter
from core.musicbrainz_queue import (
    claim_next_job,
    complete_job,
    ensure_musicbrainz_worker_schema,
    reserve_musicbrainz_request_slot,
    retry_job,
    seed_enrichment_queue,
)
from core.rule_documents import load_active_rules
from scripts.enrich_listenbrainz import (
    _build_export_enrichment,
    _load_export_listens,
)
from scripts.enrich_musicbrainz import (
    _configure_console_output,
    _enrich_artists,
    _enrich_tracks,
)

LOGGER = logging.getLogger("musicbrainz_worker")
QUEUE_SCAN_SECONDS = 60.0
IDLE_SECONDS = 10.0


def _positive_seconds(name: str, default: float) -> float:
    value = float(os.environ.get(name, str(default)))
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} debe ser un número finito mayor que cero.")
    return value


def process_job(
    cursor: psycopg.Cursor[Any],
    job: dict[str, Any],
    *,
    rules: Any,
    export_enrichment: dict[tuple[str | None, str | None, str], Any],
) -> tuple[int, int, int]:
    entity_id = int(job["entity_id"])
    if job["entity_type"] == "track":
        outcome = _enrich_tracks(
            cursor,
            rules,
            1,
            False,
            export_enrichment,
            entity_id=entity_id,
        )
    elif job["entity_type"] == "artist":
        outcome = _enrich_artists(
            cursor,
            1,
            False,
            entity_id=entity_id,
        )
    else:
        raise ValueError(f"Tipo de entidad de enriquecimiento no válido: {job['entity_type']}")

    complete_job(cursor, int(job["id"]))
    return outcome


def _run_worker(
    cursor: psycopg.Cursor[Any],
    stop_event: threading.Event,
    *,
    idle_seconds: float,
    scan_seconds: float,
) -> None:
    export_enrichment = _build_export_enrichment(_load_export_listens())
    seeded = seed_enrichment_queue(cursor)
    LOGGER.info(
        "Cola inicializada: %s pistas y %s artistas pendientes.",
        seeded["tracks"],
        seeded["artists"],
    )
    next_scan = time.monotonic() + scan_seconds

    while not stop_event.is_set():
        if time.monotonic() >= next_scan:
            seeded = seed_enrichment_queue(cursor)
            if seeded["tracks"] or seeded["artists"]:
                LOGGER.info(
                    "Nuevas tareas en cola: %s pistas y %s artistas.",
                    seeded["tracks"],
                    seeded["artists"],
                )
            next_scan = time.monotonic() + scan_seconds

        job = claim_next_job(cursor)
        if job is None:
            stop_event.wait(idle_seconds)
            continue

        try:
            outcome = process_job(
                cursor,
                job,
                rules=load_active_rules(cursor),
                export_enrichment=export_enrichment,
            )
        except RuntimeError as error:
            delay = retry_job(
                cursor,
                queue_id=int(job["id"]),
                attempts=int(job["attempts"]),
                error=str(error),
            )
            LOGGER.warning(
                "La tarea %s/%s falló; se reintentará en %s segundos: %s",
                job["entity_type"],
                job["entity_id"],
                delay,
                error,
            )
        else:
            LOGGER.info(
                "Tarea %s/%s: %s procesadas, %s enriquecidas, %s para revisión.",
                job["entity_type"],
                job["entity_id"],
                *outcome,
            )


def main() -> int:
    _configure_console_output()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    load_env_file(PROJECT_ROOT / ".env")
    database_url = os.environ.get("DATABASE_URL_WORKER") or os.environ.get(
        "DATABASE_URL"
    )
    if not database_url:
        LOGGER.error("Configura DATABASE_URL para iniciar el worker.")
        return 2

    stop_event = threading.Event()

    def request_shutdown(_signal_number: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, request_shutdown)
    signal.signal(signal.SIGTERM, request_shutdown)

    idle_seconds = _positive_seconds(
        "MUSICBRAINZ_WORKER_IDLE_SECONDS",
        IDLE_SECONDS,
    )
    scan_seconds = _positive_seconds(
        "MUSICBRAINZ_WORKER_SCAN_SECONDS",
        QUEUE_SCAN_SECONDS,
    )

    with psycopg.connect(
        database_url,
        row_factory=dict_row,
        sslmode="require",
        connect_timeout=10,
        prepare_threshold=None,
        autocommit=True,
    ) as connection, connection.cursor() as cursor:
        ensure_musicbrainz_worker_schema(cursor)
        configure_request_rate_limiter(
            lambda: reserve_musicbrainz_request_slot(connection)
        )
        try:
            _run_worker(
                cursor,
                stop_event,
                idle_seconds=idle_seconds,
                scan_seconds=scan_seconds,
            )
        finally:
            configure_request_rate_limiter(None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
