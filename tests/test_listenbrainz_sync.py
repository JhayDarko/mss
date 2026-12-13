from __future__ import annotations

from scripts.sync_listenbrainz import _listen_rows


def test_listen_rows_extracts_pano_compatible_metadata() -> None:
    rows = _listen_rows(
        [
            {
                "listened_at": 1700000000,
                "track_metadata": {
                    "artist_name": "Rondodasosa y Nko",
                    "track_name": "MOVIE (con Central Cee)",
                    "release_name": "Trenches Baby",
                },
            },
            {
                "listened_at": 1700000000,
                "track_metadata": {
                    "artist_name": "Rondodasosa y Nko",
                    "track_name": "MOVIE (con Central Cee)",
                    "release_name": "Trenches Baby",
                },
            },
        ]
    )

    assert rows == [
        {
            "uts": "1700000000",
            "utc_time": "",
            "artist": "Rondodasosa y Nko",
            "artist_mbid": "",
            "album": "Trenches Baby",
            "album_mbid": "",
            "track": "MOVIE (con Central Cee)",
            "track_mbid": "",
        }
    ]


def test_listen_rows_ignores_incomplete_listens() -> None:
    rows = _listen_rows(
        [
            {"listened_at": 1700000000, "track_metadata": None},
            {
                "track_metadata": {
                    "artist_name": "Artist",
                    "track_name": "Track",
                }
            },
            {
                "listened_at": 1700000001,
                "track_metadata": {
                    "artist_name": "",
                    "track_name": "Track",
                },
            },
        ]
    )

    assert rows == []


def test_listen_rows_accepts_export_float_timestamp() -> None:
    rows = _listen_rows(
        [
            {
                "listened_at": 1681596920.0,
                "track_metadata": {
                    "artist_name": "OldPurp",
                    "track_name": "Padrino (feat. Yung Beef)",
                    "release_name": "Krazy",
                },
            }
        ]
    )

    assert rows[0]["uts"] == "1681596920"
