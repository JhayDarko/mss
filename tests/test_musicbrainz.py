from __future__ import annotations

from email.message import Message
from io import BytesIO, StringIO, TextIOWrapper
from typing import Self
from urllib.error import HTTPError

from core import musicbrainz
from core.musicbrainz import (
    _key,
    _phrase,
    artist_candidate,
    configure_request_rate_limiter,
    recording_candidate,
    select_unambiguous_artist,
    select_unambiguous_recording,
)
from scripts.enrich_musicbrainz import (
    _configure_console_output,
    _count_eligible_entities,
    _count_review_outcomes,
    _EnrichmentProgress,
    _recording_releases,
    _recording_tags,
)


def _recording(
    mbid: str,
    title: str = "Fifty Fifty",
    artist: str = "Duki",
    release: str = "Desde El Fin Del Mundo",
) -> dict[str, object]:
    return {
        "mbid": mbid,
        "name": title,
        "artist_credit": [artist],
        "releases": [{"name": release}],
        "title_exact": True,
        "artists_exact": True,
        "release_exact": release == "Desde El Fin Del Mundo",
    }


def test_recording_candidate_extracts_credit_and_release_details() -> None:
    candidate = recording_candidate(
        {
            "id": "recording-id",
            "score": 100,
            "title": "Fifty Fifty",
            "length": 211000,
            "artist-credit": [
                {"name": "Duki", "artist": {"name": "Duki"}},
                {"joinphrase": " feat. "},
                {"artist": {"name": "Neo Pistea"}},
            ],
            "releases": [
                {
                    "id": "release-id",
                    "title": "Desde El Fin Del Mundo",
                    "date": "2021",
                    "release-group": {
                        "id": "release-group-id",
                        "primary-type": "Album",
                    },
                }
            ],
        },
        title="Fifty Fifty",
        artist_names=["Duki"],
        release="Desde El Fin Del Mundo",
        search_form="corrected",
    )

    assert candidate["mbid"] == "recording-id"
    assert candidate["artist_credit"] == ["Duki", "Neo Pistea"]
    assert candidate["duration_ms"] == 211000
    assert candidate["releases"][0]["release_group_mbid"] == "release-group-id"
    assert candidate["title_exact"] is True
    assert candidate["artists_exact"] is True
    assert candidate["release_exact"] is True


def test_recording_selection_refuses_ambiguous_duplicates() -> None:
    candidates = [
        _recording("recording-1"),
        _recording("recording-2", release="Live"),
    ]

    assert select_unambiguous_recording(candidates) == candidates[0]
    assert select_unambiguous_recording(
        [candidates[0], _recording("recording-3")]
    ) is None


def test_recording_selection_requires_exact_title_and_primary_artists() -> None:
    candidate = _recording("recording-1")
    candidate["artists_exact"] = False

    assert select_unambiguous_recording([candidate]) is None
    title_mismatch = _recording("recording-2", title="Fifty-Fifty")
    title_mismatch["title_exact"] = False
    assert select_unambiguous_recording([title_mismatch]) is None


def test_artist_selection_requires_one_exact_name_match() -> None:
    candidates = [
        {"mbid": "artist-1", "name": "Kanye West", "area": {"name": "US"}},
        {"mbid": "artist-2", "name": "Kanye West", "area": {"name": "US"}},
    ]

    assert select_unambiguous_artist("Kanye West", candidates) is None
    assert select_unambiguous_artist("Kante West", candidates) is None
    assert select_unambiguous_artist("Kanye West", candidates[:1]) == candidates[0]


def test_artist_candidate_extracts_optional_biography_fields() -> None:
    result = artist_candidate(
        {
            "id": "artist-id",
            "name": "Example",
            "area": {"name": "Spain"},
            "type": "Person",
            "life-span": {"begin": "1992-04-15"},
            "aliases": [{"name": "Example Artist"}],
        }
    )

    assert result == {
        "mbid": "artist-id",
        "name": "Example",
        "area": "Spain",
        "country": None,
        "artist_type": "Person",
        "gender": None,
        "begin_year": 1992,
        "end_year": None,
        "disambiguation": None,
        "score": None,
        "aliases": ["Example Artist"],
        "tags": [],
    }


def test_query_helpers_normalize_unicode_and_escape_lucene_syntax() -> None:
    assert _key("Beyoncé") == "beyonce"
    assert _key("Артём") == "артем"
    assert _phrase('AC/DC (Live)') == '"AC\\/DC \\(Live\\)"'


def test_release_metadata_is_not_guessed_when_album_is_ambiguous() -> None:
    recording = {
        "releases": [
            {
                "id": "release-1",
                "title": "Original Album",
                "date": "2022-05-01",
                "release-group": {
                    "id": "group-1",
                    "primary-type": "Album",
                },
            },
            {
                "id": "release-2",
                "title": "Remastered Album",
                "date": "2023",
                "release-group": {
                    "id": "group-2",
                    "primary-type": "Album",
                },
            },
        ]
    }

    assert _recording_releases(recording, "Missing Album") == (None, None, None, None)
    assert _recording_releases(recording, "Original Album") == (
        "release-1",
        "group-1",
        2022,
        "Album",
    )


def test_recording_tags_merge_duplicate_genre_counts() -> None:
    assert _recording_tags(
        {
            "tags": [{"name": "trap", "count": 2}],
            "genres": [{"name": "trap", "count": 5}, {"name": "rap"}],
        }
    ) == {"trap": (5, None), "rap": (1, None)}


def test_musicbrainz_retries_transient_service_errors(monkeypatch) -> None:
    sleeps: list[float] = []
    calls = 0

    class Response:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"recordings":[]}'

    def fake_urlopen(request: object, timeout: int) -> Response:
        nonlocal calls
        del request, timeout
        calls += 1
        if calls == 1:
            headers = Message()
            headers["Retry-After"] = "2"
            raise HTTPError(
                "https://musicbrainz.org",
                503,
                "busy",
                headers,
                BytesIO(b"try later"),
            )
        return Response()

    monkeypatch.setattr(musicbrainz, "_last_request_at", 0.0)
    monkeypatch.setattr(musicbrainz.time, "monotonic", lambda: 100.0)
    monkeypatch.setattr(musicbrainz.time, "sleep", sleeps.append)
    monkeypatch.setattr(musicbrainz.urllib.request, "urlopen", fake_urlopen)

    assert musicbrainz.search_recordings("Song", ["Artist"]) == []
    assert calls == 2
    assert sleeps == [2.0, 1.1]


def test_musicbrainz_retries_transient_network_timeouts(monkeypatch) -> None:
    sleeps: list[float] = []
    calls = 0

    class Response:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"recordings":[]}'

    def fake_urlopen(request: object, timeout: int) -> Response:
        nonlocal calls
        del request, timeout
        calls += 1
        if calls == 1:
            raise TimeoutError("request timed out")
        return Response()

    monkeypatch.setattr(musicbrainz, "_last_request_at", 0.0)
    monkeypatch.setattr(musicbrainz.time, "monotonic", lambda: 100.0)
    monkeypatch.setattr(musicbrainz.time, "sleep", sleeps.append)
    monkeypatch.setattr(musicbrainz.urllib.request, "urlopen", fake_urlopen)

    assert musicbrainz.search_recordings("Song", ["Artist"]) == []
    assert calls == 2
    assert sleeps == [5.0, 1.1]


def test_configured_database_rate_limiter_runs_before_each_request(monkeypatch) -> None:
    calls: list[None] = []

    class Response:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"recordings":[]}'

    monkeypatch.setattr(
        musicbrainz.urllib.request,
        "urlopen",
        lambda request, timeout: Response(),
    )
    configure_request_rate_limiter(lambda: calls.append(None))

    try:
        assert musicbrainz.search_recordings("Song", ["Artist"]) == []
    finally:
        configure_request_rate_limiter(None)

    assert calls == [None]


def test_console_output_escapes_characters_unavailable_in_windows_code_page(
    monkeypatch,
) -> None:
    stream = TextIOWrapper(BytesIO(), encoding="cp1252")
    monkeypatch.setattr("scripts.enrich_musicbrainz.sys.stdout", stream)
    monkeypatch.setattr("scripts.enrich_musicbrainz.sys.stderr", stream)

    _configure_console_output()
    print("Rēnin", file=stream)
    stream.flush()

    assert stream.buffer.getvalue().splitlines() == [b"R\\u0113nin"]


def test_enrichment_progress_reports_percent_eta_and_outcomes() -> None:
    timestamps = iter((10.0, 12.0, 14.0))
    output = StringIO()
    progress = _EnrichmentProgress(
        {"track": 1, "artist": 1},
        output=output,
        clock=lambda: next(timestamps),
    )

    progress.start()
    progress.update("track", 1, 1, "review")
    progress.update("artist", 1, 1, "no_match")
    progress.finish()

    rendered = output.getvalue()
    assert "Progreso 1/2 (50.0%)" in rendered
    assert "ETA 00:02" in rendered
    assert "Progreso 2/2 (100.0%)" in rendered
    assert "revisión 1" in rendered
    assert "sin coincidencia 1" in rendered
    assert progress.results["track"]["review"] == 1
    assert progress.results["artist"]["no_match"] == 1


def test_pending_counts_share_batch_review_filter() -> None:
    class Cursor:
        def __init__(self) -> None:
            self.results = iter(({"pending": 4}, {"pending": 2}))
            self.statements: list[tuple[str, tuple[object, ...]]] = []

        def execute(self, query: str, params: tuple[object, ...]) -> None:
            self.statements.append((query, params))

        def fetchone(self):
            return next(self.results)

    cursor = Cursor()

    assert _count_eligible_entities(cursor, retry_no_match=True) == {
        "track": 4,
        "artist": 2,
    }
    assert [params for _, params in cursor.statements] == [
        ("track", True),
        ("artist", True),
    ]
    assert all(
        "status in ('pending', 'dismissed')" in query
        and "r.status = 'no_match' and not %s" in query
        for query, _ in cursor.statements
    )


def test_review_summary_counts_pending_and_no_match_by_entity() -> None:
    class Cursor:
        def execute(self, query: str) -> None:
            self.query = query

        def fetchall(self):
            return [
                {"entity_type": "track", "status": "pending", "total": 3},
                {"entity_type": "artist", "status": "no_match", "total": 2},
            ]

    counts = _count_review_outcomes(Cursor())

    assert counts == {
        "track": {"pending": 3, "no_match": 0},
        "artist": {"pending": 0, "no_match": 2},
    }
