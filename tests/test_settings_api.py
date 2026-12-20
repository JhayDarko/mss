from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app import app
from core.rule_documents import rule_document_from_directory


class SettingsReadCursor:
    def __init__(self, results: list[dict[str, object]]) -> None:
        self.results = iter(results)

    def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
        del query, params

    def fetchone(self) -> dict[str, object]:
        return next(self.results)


class SettingsWriteCursor:
    def __init__(self, draft_version: int) -> None:
        self.draft_version = draft_version
        self.statements: list[tuple[str, tuple[object, ...]]] = []

    def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
        self.statements.append((query, params))

    def fetchone(self) -> dict[str, int]:
        return {"draft_version": self.draft_version}


def _initial_rules() -> dict[str, object]:
    return rule_document_from_directory(
        Path(__file__).resolve().parents[1] / "core" / "rules"
    )


def test_settings_api_returns_active_and_draft_rules(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")
    rules = _initial_rules()
    cursor = SettingsReadCursor(
        [
            {
                "active_rules": rules,
                "draft_rules": rules,
                "active_version": 3,
                "draft_version": 4,
                "updated_at": "updated",
                "applied_at": "applied",
            },
            {"count": 7},
            {"count": 3},
        ]
    )
    monkeypatch.setattr("app._query_database", lambda operation: operation(cursor))

    with TestClient(app) as client:
        response = client.get(
            "/api/settings",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 200
    assert response.json()["active_rules"] == rules
    assert response.json()["draft_rules"] == rules
    assert response.json()["active_version"] == 3
    assert response.json()["pending_reviews"] == 7
    assert response.json()["pending_enrichment_reviews"] == 3


def test_settings_api_rejects_missing_api_key(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    with TestClient(app) as client:
        response = client.get("/api/settings")

    assert response.status_code == 401


def test_save_settings_draft_updates_only_the_expected_version(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")
    cursor = SettingsWriteCursor(draft_version=4)
    monkeypatch.setattr("app._write_database", lambda operation: operation(cursor))

    with TestClient(app) as client:
        response = client.put(
            "/api/settings/rules/draft",
            headers={"X-API-Key": "expected-secret"},
            json={"draft_version": 4, "rules": _initial_rules()},
        )

    assert response.status_code == 200
    assert response.json() == {"draft_version": 5}
    assert len(cursor.statements) == 2
    assert "update public.normalization_rule_config" in cursor.statements[1][0]


def test_save_settings_draft_rejects_stale_version(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")
    cursor = SettingsWriteCursor(draft_version=5)
    monkeypatch.setattr("app._write_database", lambda operation: operation(cursor))

    with TestClient(app) as client:
        response = client.put(
            "/api/settings/rules/draft",
            headers={"X-API-Key": "expected-secret"},
            json={"draft_version": 4, "rules": _initial_rules()},
        )

    assert response.status_code == 409


def test_settings_track_merge_suggestions_returns_pairs_and_total(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    class SuggestionsCursor:
        def __init__(self) -> None:
            self.statements: list[tuple[str, tuple[object, ...]]] = []

        def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
            self.statements.append((query, params))

        def fetchall(self) -> list[dict[str, object]]:
            return [
                {
                    "base": {"track_id": 1, "title": "Song"},
                    "variant": {"track_id": 2, "title": "Song"},
                    "match_reason": "Un registro contiene menos artistas",
                    "combined_play_count": 12,
                    "total_count": 3,
                }
            ]

    cursor = SuggestionsCursor()
    monkeypatch.setattr("app._query_database", lambda operation: operation(cursor))

    with TestClient(app) as client:
        response = client.get(
            "/api/settings/track-merge-suggestions?limit=1&offset=2",
            headers={"X-API-Key": "expected-secret"},
        )

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "base": {"track_id": 1, "title": "Song"},
                "variant": {"track_id": 2, "title": "Song"},
                "match_reason": "Un registro contiene menos artistas",
                "combined_play_count": 12,
            }
        ],
        "total": 3,
        "limit": 1,
        "offset": 2,
    }
    query, params = cursor.statements[0]
    assert "recording_mbid" in query
    assert "artist_keys <@ variant.artist_keys" in query
    assert params == (1, 2)


def test_accept_enrichment_candidate_persists_selected_recording(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    class ResolveCursor:
        def __init__(self) -> None:
            self.statements: list[tuple[str, tuple[object, ...]]] = []

        def execute(self, query: str, params: tuple[object, ...] = ()) -> None:
            self.statements.append((query, params))

        def fetchone(self) -> dict[str, object]:
            return {
                "id": 14,
                "entity_type": "track",
                "entity_id": 25,
                "status": "pending",
                "candidates": [
                    {
                        "mbid": "recording-mbid",
                        "duration_ms": 180000,
                        "release_exact": True,
                        "releases": [
                            {
                                "name": "Album",
                                "mbid": "release-mbid",
                                "release_group_mbid": "group-mbid",
                                "date": "2021",
                                "release_type": "Album",
                            }
                        ],
                    }
                ],
            }

    cursor = ResolveCursor()
    monkeypatch.setattr("app._write_database", lambda operation: operation(cursor))

    with TestClient(app) as client:
        response = client.post(
            "/api/settings/enrichment-reviews/14/resolve",
            headers={"X-API-Key": "expected-secret"},
            json={"action": "accept", "candidate_index": 0},
        )

    assert response.status_code == 200
    assert response.json() == {"status": "accepted"}
    assert len(cursor.statements) == 5
    assert "insert into public.track_enrichment" in cursor.statements[1][0]
    assert "update public.metadata_enrichment_reviews" in cursor.statements[2][0]
    assert cursor.statements[2][1] == ("accepted", "recording-mbid", 14)
    assert "update public.stats_meta" in cursor.statements[3][0]
    assert "insert into public.musicbrainz_enrichment_queue" in cursor.statements[4][0]


def test_accept_enrichment_candidate_rejects_invalid_index(monkeypatch) -> None:
    monkeypatch.setenv("APP_API_KEY", "expected-secret")

    with TestClient(app) as client:
        response = client.post(
            "/api/settings/enrichment-reviews/14/resolve",
            headers={"X-API-Key": "expected-secret"},
            json={"action": "accept", "candidate_index": -1},
        )

    assert response.status_code == 422
