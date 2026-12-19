from __future__ import annotations

from scripts import musicbrainz_worker


class WorkerCursor:
    def __init__(self) -> None:
        self.statements: list[tuple[str, tuple[object, ...]]] = []

    def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
        self.statements.append((query, params))


def test_process_job_dispatches_track_and_removes_completed_queue_item(
    monkeypatch,
) -> None:
    cursor = WorkerCursor()
    calls: list[tuple[object, ...]] = []

    def enrich_track(*args, **kwargs):
        calls.append((*args, kwargs))
        return 1, 1, 0

    monkeypatch.setattr(musicbrainz_worker, "_enrich_tracks", enrich_track)

    outcome = musicbrainz_worker.process_job(
        cursor,
        {"id": 7, "entity_type": "track", "entity_id": 23, "attempts": 1},
        rules=object(),
        export_enrichment={},
    )

    assert outcome == (1, 1, 0)
    assert calls[0][0] is cursor
    assert calls[0][-1]["entity_id"] == 23
    assert "delete from public.musicbrainz_enrichment_queue" in (
        cursor.statements[-1][0].lower()
    )


def test_process_job_dispatches_artist_and_removes_completed_queue_item(
    monkeypatch,
) -> None:
    cursor = WorkerCursor()
    calls: list[tuple[object, ...]] = []

    def enrich_artist(*args, **kwargs):
        calls.append((*args, kwargs))
        return 1, 1, 0

    monkeypatch.setattr(musicbrainz_worker, "_enrich_artists", enrich_artist)

    outcome = musicbrainz_worker.process_job(
        cursor,
        {"id": 8, "entity_type": "artist", "entity_id": 41, "attempts": 1},
        rules=object(),
        export_enrichment={},
    )

    assert outcome == (1, 1, 0)
    assert calls[0][0] is cursor
    assert calls[0][-1]["entity_id"] == 41
    assert "delete from public.musicbrainz_enrichment_queue" in (
        cursor.statements[-1][0].lower()
    )
