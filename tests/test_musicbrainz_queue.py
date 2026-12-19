from __future__ import annotations

from contextlib import contextmanager
from typing import Self

from core.musicbrainz_queue import (
    claim_next_job,
    enqueue_artist,
    enqueue_track,
    reserve_musicbrainz_request_slot,
    retry_job,
    seed_enrichment_queue,
)


class QueueCursor:
    def __init__(self) -> None:
        self.statements: list[tuple[str, tuple[object, ...]]] = []
        self.rowcount = 3
        self.result: dict[str, object] | None = None

    def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
        self.statements.append((query, params))

    def fetchone(self) -> dict[str, object] | None:
        return self.result


def test_enqueue_track_and_artist_only_if_they_still_need_metadata() -> None:
    cursor = QueueCursor()

    enqueue_track(cursor, 23, priority=1000)
    enqueue_artist(cursor, 41, priority=1000)

    assert len(cursor.statements) == 2
    track_query, track_params = cursor.statements[0]
    artist_query, artist_params = cursor.statements[1]
    assert "insert into public.musicbrainz_enrichment_queue" in track_query.lower()
    assert "public.track_enrichment" in track_query
    assert "metadata_enrichment_reviews" in track_query
    assert track_params == (1000, 23)
    assert "public.artist_enrichment" in artist_query
    assert "metadata_enrichment_reviews" in artist_query
    assert artist_params == (1000, 41)


def test_seed_enrichment_queue_covers_unreviewed_catalog_records() -> None:
    cursor = QueueCursor()

    result = seed_enrichment_queue(cursor)

    assert result == {"tracks": 3, "artists": 3}
    assert len(cursor.statements) == 2
    assert "from public.tracks" in cursor.statements[0][0]
    assert "from public.artists" in cursor.statements[1][0]
    assert all(
        "metadata_enrichment_reviews" in query
        for query, _ in cursor.statements
    )


def test_claim_next_job_uses_a_lease_and_skips_locked_rows() -> None:
    cursor = QueueCursor()
    cursor.result = {
        "id": 7,
        "entity_type": "track",
        "entity_id": 23,
        "attempts": 1,
    }

    job = claim_next_job(cursor)

    assert job == cursor.result
    query = cursor.statements[0][0].lower()
    assert "for update skip locked" in query
    assert "locked_until" in query


def test_retry_job_uses_bounded_exponential_backoff() -> None:
    cursor = QueueCursor()

    delay = retry_job(cursor, queue_id=7, attempts=4, error="HTTP 503")

    assert delay == 480
    query, params = cursor.statements[0]
    assert "available_at" in query
    assert "locked_until = null" in query
    assert params == (delay, "HTTP 503", 7)


def test_request_slot_waits_inside_a_database_transaction(monkeypatch) -> None:
    events: list[object] = []

    class RateCursor:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def execute(
            self,
            query: str,
            params: tuple[object, ...] = (),
        ) -> None:
            events.append((query, params))

        def fetchone(self) -> dict[str, float]:
            return {"wait_seconds": 0.25}

    class RateConnection:
        @contextmanager
        def transaction(self):
            events.append("transaction-start")
            yield
            events.append("transaction-end")

        def cursor(self) -> RateCursor:
            return RateCursor()

    slept: list[float] = []
    monkeypatch.setattr("core.musicbrainz_queue.time.sleep", slept.append)

    reserve_musicbrainz_request_slot(RateConnection())

    assert slept == [0.25]
    assert events[0] == "transaction-start"
    assert events[-1] == "transaction-end"
    assert "for update" in events[1][0].lower()
    assert "update public.musicbrainz_request_state" in events[2][0].lower()
