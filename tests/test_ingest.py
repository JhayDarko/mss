from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import app
from core.ingest import LiveListen, ingest_live_listens, parse_listen_payload


def _capture_database_writes(monkeypatch):
    writes = []
    monkeypatch.setattr(
        "app._write_database",
        lambda operation: writes.append(operation),
    )
    return writes


def test_parse_import_payload_normalizes_listen_fields() -> None:
    listens = parse_listen_payload(
        {
            "listen_type": "import",
            "payload": [
                {
                    "listened_at": 1700000000,
                    "track_metadata": {
                        "artist_name": "Rondodasosa y Nko",
                        "track_name": "MOVIE (con Central Cee)",
                        "release_name": "Trenches Baby",
                    },
                }
            ],
        }
    )

    assert len(listens) == 1
    assert listens[0].raw_artist == "Rondodasosa y Nko"
    assert listens[0].raw_title == "MOVIE (con Central Cee)"
    assert listens[0].raw_album == "Trenches Baby"
    assert listens[0].listened_at == 1700000000


@pytest.mark.parametrize("listen_type", ["single", "import"])
def test_parse_payload_requires_listened_at_for_completed_listens(
    listen_type: str,
) -> None:
    with pytest.raises((TypeError, ValueError), match="listened_at"):
        parse_listen_payload(
            {
                "listen_type": listen_type,
                "payload": [
                    {
                        "track_metadata": {
                            "artist_name": "Artist",
                            "track_name": "Song",
                        }
                    }
                ],
            }
        )


def test_parse_playing_now_payload_does_not_require_timestamp() -> None:
    listens = parse_listen_payload(
        {
            "listen_type": "playing_now",
            "payload": [
                {
                    "track_metadata": {
                        "artist_name": "Artist",
                        "track_name": "Song",
                    }
                }
            ],
        }
    )

    assert listens == []


def test_live_ingest_queues_missing_track_and_artist_metadata() -> None:
    class IngestCursor:
        def __init__(self, *, inserted_play: bool = True) -> None:
            self.statements: list[tuple[str, tuple[object, ...]]] = []
            self.rowcount = 0
            self._next_id_result: dict[str, int] | None = None
            self.inserted_play = inserted_play

        def execute(
            self,
            query: str,
            params: tuple[object, ...] = (),
        ) -> None:
            self.statements.append((query, params))
            normalized_query = " ".join(query.lower().split())
            if "select name, name_key from public.artists" in normalized_query:
                self.rowcount = 0
                self._next_id_result = None
            elif "insert into public.tracks" in normalized_query:
                self._next_id_result = {"id": 23}
            elif "insert into public.artists" in normalized_query:
                self._next_id_result = {"id": 41}
            elif "insert into public.plays" in normalized_query:
                self.rowcount = int(self.inserted_play)
            else:
                self.rowcount = 0

        def fetchall(self) -> list[dict[str, object]]:
            return []

        def fetchone(self) -> dict[str, int] | None:
            return self._next_id_result

    cursor = IngestCursor()
    summary = ingest_live_listens(
        cursor,
        [LiveListen("Duki", None, "Song", 1700000000)],
    )

    assert summary.accepted == 1
    queued = [
        (query.lower(), params)
        for query, params in cursor.statements
        if "insert into public.musicbrainz_enrichment_queue" in query.lower()
    ]
    assert len(queued) == 2
    assert any("'track'" in query and params == (1000, 23) for query, params in queued)
    assert any("'artist'" in query and params == (1000, 41) for query, params in queued)
    assert any("update public.stats_meta" in query.lower() for query, _ in cursor.statements)
    assert any(
        "select public.refresh_days" in query.lower()
        and params == (date(2023, 11, 14), "America/Bogota")
        for query, params in cursor.statements
    )

    duplicate_cursor = IngestCursor(inserted_play=False)
    duplicate_summary = ingest_live_listens(
        duplicate_cursor,
        [LiveListen("Duki", None, "Song", 1700000000)],
    )
    assert duplicate_summary.accepted == 0
    assert not any(
        "update public.stats_meta" in query.lower()
        for query, _ in duplicate_cursor.statements
    )
    assert not any(
        "select public.refresh_days" in query.lower()
        for query, _ in duplicate_cursor.statements
    )


def test_validate_token_requires_pano_token(monkeypatch) -> None:
    monkeypatch.delenv("PANO_SCROBBLER_TOKEN", raising=False)
    monkeypatch.delenv("APP_API_KEY", raising=False)
    writes = _capture_database_writes(monkeypatch)

    with TestClient(app) as client:
        response = client.get(
            "/1/validate-token",
            headers={"Authorization": "Token anything"},
        )

    assert response.status_code == 503
    assert not writes


def test_validate_token_rejects_unauthorized_requests_without_logging(
    monkeypatch,
) -> None:
    monkeypatch.setenv("PANO_SCROBBLER_TOKEN", "expected-pano-token")
    writes = _capture_database_writes(monkeypatch)

    with TestClient(app) as client:
        response = client.get(
            "/1/validate-token",
            headers={"Authorization": "Token wrong-token"},
        )

    assert response.status_code == 401
    assert not writes


def test_validate_token_accepts_matching_token(monkeypatch) -> None:
    monkeypatch.setenv("PANO_SCROBBLER_TOKEN", "expected-pano-token")

    class AuditCursor:
        def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
            assert "pano_ingest_log" in query

    with TestClient(app) as client:
        monkeypatch.setattr("app._write_database", lambda operation: operation(AuditCursor()))
        response = client.get(
            "/1/validate-token",
            headers={"Authorization": "Token expected-pano-token"},
        )

    assert response.status_code == 200
    assert response.json()["valid"] is True


def test_validate_token_rejects_dashboard_api_key(monkeypatch) -> None:
    monkeypatch.setenv("PANO_SCROBBLER_TOKEN", "expected-pano-token")
    monkeypatch.setenv("APP_API_KEY", "fallback-dashboard-key")
    writes = _capture_database_writes(monkeypatch)

    with TestClient(app) as client:
        response = client.get(
            "/1/validate-token",
            headers={"Authorization": "token fallback-dashboard-key"},
        )

    assert response.status_code == 401
    assert not writes


def test_submit_listens_requires_pano_token(monkeypatch) -> None:
    monkeypatch.setenv("PANO_SCROBBLER_TOKEN", "expected-pano-token")
    writes = _capture_database_writes(monkeypatch)

    with TestClient(app) as client:
        response = client.post(
            "/1/submit-listens",
            json={
                "listen_type": "single",
                "payload": [
                    {
                        "listened_at": 1700000000,
                        "track_metadata": {
                            "artist_name": "Artist",
                            "track_name": "Song",
                        },
                    }
                ],
            },
            headers={"Authorization": "Token wrong-token"},
        )

    assert response.status_code == 401
    assert not writes


def test_pano_log_retention_requires_cron_secret(monkeypatch) -> None:
    monkeypatch.delenv("CRON_SECRET", raising=False)
    writes = _capture_database_writes(monkeypatch)

    with TestClient(app) as client:
        response = client.get("/api/cron/pano-ingest-retention")

    assert response.status_code == 503
    assert not writes


def test_pano_log_retention_rejects_invalid_cron_secret(monkeypatch) -> None:
    monkeypatch.setenv("CRON_SECRET", "expected-cron-secret")
    writes = _capture_database_writes(monkeypatch)

    with TestClient(app) as client:
        response = client.get(
            "/api/cron/pano-ingest-retention",
            headers={"Authorization": "Bearer wrong-secret"},
        )

    assert response.status_code == 401
    assert not writes


def test_pano_log_retention_deletes_entries_older_than_30_days(
    monkeypatch,
) -> None:
    monkeypatch.setenv("CRON_SECRET", "expected-cron-secret")

    class RetentionCursor:
        rowcount = 7

        def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
            assert params == ()
            normalized = " ".join(query.lower().split())
            if "delete from public.pano_ingest_log" in normalized:
                assert "received_at < now() - interval '30 days'" in normalized
            else:
                assert "delete from public.api_cache" in normalized
                assert "computed_at < now() - interval '30 days'" in normalized

    monkeypatch.setattr(
        "app._write_database",
        lambda operation: operation(RetentionCursor()),
    )

    with TestClient(app) as client:
        response = client.get(
            "/api/cron/pano-ingest-retention",
            headers={"Authorization": "Bearer expected-cron-secret"},
        )

    assert response.status_code == 200
    assert response.json() == {"deleted": 7}


def test_submit_playing_now_never_opens_database(monkeypatch) -> None:
    monkeypatch.setenv("PANO_SCROBBLER_TOKEN", "expected-pano-token")

    class AuditCursor:
        def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
            assert "pano_ingest_log" in query

    def audit_write(operation):
        operation(AuditCursor())

    monkeypatch.setattr("app._write_database", audit_write)

    with TestClient(app) as client:
        response = client.post(
            "/1/submit-listens",
            json={
                "listen_type": "playing_now",
                "payload": [
                    {
                        "track_metadata": {
                            "artist_name": "Artist",
                            "track_name": "Song",
                        }
                    }
                ],
            },
            headers={"Authorization": "Token expected-pano-token"},
        )

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_database_variant_lookup_supports_dict_rows(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "fallback-dashboard-key")

    class DictRecordingCursor:
        def execute(self, query: str) -> None:
            assert "public.artists" in query

        def fetchall(self):
            return [
                {"name": "Rose Villain", "name_key": "rose villain"},
                {"name": "Nko", "name_key": "nko"},
            ]

    from core.ingest import _rules_with_database_variants
    from core.normalize import load_rules

    rules = _rules_with_database_variants(DictRecordingCursor(), load_rules())

    assert rules.artist_variants["rose villain"] == "Rose Villain"
    assert rules.artist_variants["nko"] == "Nko"


def test_submit_listens_logs_error_when_ingest_fails(monkeypatch) -> None:
    monkeypatch.setenv("PANO_SCROBBLER_TOKEN", "expected-pano-token")
    logged: list[tuple[str, tuple[object, ...]]] = []
    calls = 0

    class AuditCursor:
        def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
            logged.append((query, params))

    def fake_write(operation):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise HTTPException(status_code=503, detail="Servicio no disponible.")
        return operation(AuditCursor())

    from fastapi import HTTPException

    monkeypatch.setattr("app._write_database", fake_write)

    with TestClient(app) as client:
        response = client.post(
            "/1/submit-listens",
            json={
                "listen_type": "single",
                "payload": [
                    {
                        "listened_at": 1700000000,
                        "track_metadata": {
                            "artist_name": "Artist",
                            "track_name": "Song",
                        },
                    }
                ],
            },
            headers={"Authorization": "Token expected-pano-token"},
        )

    assert response.status_code == 503
    assert len(logged) == 1
    query, params = logged[0]
    assert "pano_ingest_log" in query
    assert params[6] is True
    assert params[7] == 503
    assert params[10] == "Servicio no disponible."
