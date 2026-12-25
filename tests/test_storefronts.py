from core.normalize import load_rules
from core.storefronts import (
    metadata_from_candidate,
    prepare_candidate,
    select_unambiguous_candidate,
)


def test_deezer_candidate_normalizes_title_artist_and_duration() -> None:
    candidate = prepare_candidate(
        "deezer",
        {
            "id": 101,
            "title": "Dáme",
            "title_short": "Dáme",
            "duration": 215,
            "artist": {"id": 201, "name": "Zoe"},
            "album": {"id": 301, "title": "Dáme"},
        },
        title="Dame",
        primary_artists=["Zoé"],
        album="Dame",
        rules=load_rules(),
    )

    assert candidate["title_exact"] is True
    assert candidate["artist_overlap"] == 1.0
    assert candidate["duration_ms"] == 215_000
    assert select_unambiguous_candidate([candidate]) == candidate


def test_candidate_selection_rejects_ambiguous_matches_without_album_match() -> None:
    candidates = [
        {
            "provider_id": 1,
            "title_exact": True,
            "artist_overlap": 1.0,
            "album_exact": False,
        },
        {
            "provider_id": 2,
            "title_exact": True,
            "artist_overlap": 1.0,
            "album_exact": False,
        },
    ]

    assert select_unambiguous_candidate(candidates) is None


def test_itunes_candidate_supplies_release_year_and_genre() -> None:
    candidate = prepare_candidate(
        "itunes",
        {
            "trackId": 11,
            "artistId": 12,
            "collectionId": 13,
            "trackName": "Volver",
            "artistName": "Carlos Gardel",
            "collectionName": "El Día Que Me Quieras",
            "trackTimeMillis": 180_000,
            "releaseDate": "1935-01-01T00:00:00Z",
            "primaryGenreName": "Tango",
            "collectionType": "Album",
        },
        title="Volver",
        primary_artists=["Carlos Gardel"],
        album="El Día Que Me Quieras",
        rules=load_rules(),
    )

    metadata = metadata_from_candidate(candidate)
    assert metadata == {
        "duration_ms": 180_000,
        "release_year": 1935,
        "release_type": "album",
        "genres": ["Tango"],
    }
