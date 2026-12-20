from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import app as application
from fastapi.testclient import TestClient
from starlette.requests import Request


class CacheCursor:
    def __init__(self, *, data_version: int = 1) -> None:
        self.data_version = data_version
        self.cache: dict[tuple[str, str, int], Any] = {}
        self._result: dict[str, Any] | None = None
        self.statements: list[str] = []

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> None:
        normalized = " ".join(query.lower().split())
        self.statements.append(normalized)
        if "from public.stats_meta" in normalized:
            self._result = {
                "data_version": self.data_version,
                "history_version": 1,
            }
        elif normalized.startswith("select payload"):
            self._result = self.cache.get((params[0], params[1], params[2]))
            self._result = (
                {"payload": self._result} if self._result is not None else None
            )
        elif normalized.startswith("insert into public.api_cache"):
            cache_key, scope, version, payload = params
            self.cache[(cache_key, scope, version)] = payload.obj
            self._result = None

    def fetchone(self) -> dict[str, Any] | None:
        return self._result


def _cache_context(cache_key: str, *, if_none_match: str = "") -> dict[str, str]:
    return {
        "cache_key": cache_key,
        "scope": "data",
        "version_field": "data_version",
        "if_none_match": if_none_match,
    }


def test_database_pool_is_lazily_created_and_reused(monkeypatch) -> None:
    created = []

    class FakePool:
        def __init__(self, **options) -> None:
            self.options = options
            self.opened = False
            created.append(self)

        def open(self, *, wait: bool) -> None:
            self.opened = not wait

    monkeypatch.setenv("DATABASE_URL", "postgresql://db.example/mss")
    monkeypatch.setattr(application, "_database_pool", None)
    monkeypatch.setattr(application, "_database_pool_url", None)
    monkeypatch.setattr(application, "ConnectionPool", FakePool)

    first = application._get_database_pool()
    second = application._get_database_pool()

    assert first is second
    assert first.opened
    assert first.options["min_size"] == 0
    assert first.options["max_size"] == 3
    assert first.options["kwargs"]["prepare_threshold"] is None
    assert len(created) == 1


def test_cached_query_hits_by_key_and_invalidates_by_version() -> None:
    cursor = CacheCursor()
    token = application._request_cache_context.set(_cache_context("summary:first"))
    state_token = application._cache_response_state.set({})
    calls = 0

    def compute(_cursor):
        nonlocal calls
        calls += 1
        return {"result": calls}

    try:
        assert application._cached_query(cursor, compute) == {"result": 1}
        assert application._cached_query(cursor, compute) == {"result": 1}
        assert calls == 1

        application._request_cache_context.set(_cache_context("summary:other"))
        assert application._cached_query(cursor, compute) == {"result": 2}

        cursor.data_version = 2
        application._request_cache_context.set(_cache_context("summary:first"))
        assert application._cached_query(cursor, compute) == {"result": 3}
    finally:
        application._cache_response_state.reset(state_token)
        application._request_cache_context.reset(token)


def test_matching_etag_skips_payload_lookup() -> None:
    cursor = CacheCursor()
    context = _cache_context("summary:first")
    token = application._request_cache_context.set(context)
    state_token = application._cache_response_state.set({})
    try:
        application._cached_query(cursor, lambda _cursor: {"result": "cached"})
        etag = application._cache_response_state.get()["etag"]
        application._request_cache_context.set(
            _cache_context("summary:first", if_none_match=etag)
        )
        cursor.statements.clear()

        response = application._cached_query(cursor, lambda _cursor: None)
        assert response.status_code == 304
        assert cursor.statements == [
            "select data_version, history_version from public.stats_meta where id = 1"
        ]
        assert application._cache_response_state.get()["not_modified"] is True
    finally:
        application._cache_response_state.reset(state_token)
        application._request_cache_context.reset(token)


def test_cache_key_resolves_ranges_and_marks_closed_history(monkeypatch) -> None:
    monkeypatch.setenv("APP_TIMEZONE", "UTC")

    def request(query: str) -> Request:
        return Request({
            "type": "http",
            "method": "GET",
            "path": "/api/summary",
            "query_string": query.encode(),
            "headers": [],
            "scheme": "http",
            "server": ("test", 80),
            "client": ("test", 100),
        })

    first = application._cache_context(
        request("range=all&from=2020-01-01&to=2020-01-31")
    )
    reordered = application._cache_context(
        request("to=2020-01-31&from=2020-01-01&range=all")
    )
    different = application._cache_context(
        request("range=all&from=2020-01-01&to=2020-02-01")
    )

    assert first["scope"] == "history"
    assert first["version_field"] == "history_version"
    assert first["cache_key"] == reordered["cache_key"]
    assert first["cache_key"] != different["cache_key"]


def test_obsessions_cache_key_invalidates_previous_window_payloads(
    monkeypatch,
) -> None:
    monkeypatch.setenv("APP_TIMEZONE", "UTC")
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/api/obsessions",
        "query_string": b"period=7d&limit=20",
        "headers": [],
        "scheme": "http",
        "server": ("test", 80),
        "client": ("test", 100),
    })

    context = application._cache_context(request)
    assert context is not None
    today = datetime.now(ZoneInfo("UTC")).date()
    legacy_key = "obsessions:" + hashlib.sha256(
        json.dumps(
            {
                "endpoint": "obsessions",
                "params": {"period": "7d", "limit": "20"},
                "timezone": "UTC",
                "today": today.isoformat(),
            },
            sort_keys=True,
            default=str,
        ).encode("utf-8")
    ).hexdigest()

    assert context["cache_key"] != legacy_key


def test_api_etag_returns_private_304_on_a_cached_match(monkeypatch) -> None:
    class DatabaseSession(CacheCursor):
        def connection(self):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def cursor(self):
            return self

    session = DatabaseSession()
    monkeypatch.setenv("APP_API_KEY", "test-key")
    monkeypatch.setattr(application, "_get_database_pool", lambda: session)
    computations = 0

    def summary(_cursor, _date_range, _timezone):
        nonlocal computations
        computations += 1
        return {"total_plays": computations}

    monkeypatch.setattr(application, "get_summary", summary)

    with TestClient(application.app) as client:
        first = client.get(
            "/api/summary?range=all",
            headers={"X-API-Key": "test-key"},
        )
        second = client.get(
            "/api/summary?range=all",
            headers={
                "X-API-Key": "test-key",
                "If-None-Match": first.headers["etag"],
            },
        )

    assert first.status_code == 200
    assert first.json() == {"total_plays": 1}
    assert first.headers["cache-control"] == "private, no-cache"
    assert "s-maxage" not in first.headers["cache-control"]
    assert second.status_code == 304
    assert second.headers["etag"] == first.headers["etag"]
    assert computations == 1
