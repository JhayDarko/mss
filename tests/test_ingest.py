from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import app
from core.ingest import parse_listen_payload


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
            assert "delete from public.pano_ingest_log" in query.lower()
            assert "received_at < now() - interval '30 days'" in query.lower()
            assert params == ()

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
