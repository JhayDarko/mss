from __future__ import annotations

from scripts.enrich_listenbrainz import extract_listen_enrichment


def test_extract_listen_enrichment_prefers_mbid_mapping() -> None:
    listen = {
        "listened_at": 1700000000,
        "track_metadata": {
            "artist_name": "Quevedo",
            "track_name": "KASSANDRA",
            "release_name": "Buenas Noches",
            "additional_info": {
                "duration_ms": 222000,
                "recording_mbid": "wrong-submitted-id",
                "lastfm_track_mbid": "wrong-lastfm-id",
            },
            "mbid_mapping": {
                "recording_mbid": "c1588d62-892f-416b-aa21-3cef2ef06121",
                "release_mbid": "231c72c0-5404-42ec-9b52-bc7974dadc15",
                "release_group_mbid": "8fd07036-604c-4fba-a72e-a77d4cd75bbc",
                "artist_mbids": ["ef9bb29f-f466-4e28-8064-32558f4bb2df"],
            },
        },
    }

    result = extract_listen_enrichment(listen)

    assert result.recording_mbid == "c1588d62-892f-416b-aa21-3cef2ef06121"
    assert result.release_mbid == "231c72c0-5404-42ec-9b52-bc7974dadc15"
    assert result.release_group_mbid == "8fd07036-604c-4fba-a72e-a77d4cd75bbc"
    assert result.duration_ms == 222000


def test_extract_listen_enrichment_falls_back_to_user_submitted_ids() -> None:
    listen = {
        "track_metadata": {
            "artist_name": "Artist",
            "track_name": "Track",
            "additional_info": {
                "recording_mbid": "recording-id",
                "release_mbid": "release-id",
                "artist_mbids": ["artist-id"],
            },
        }
    }

    result = extract_listen_enrichment(listen)

    assert result.recording_mbid == "recording-id"
    assert result.release_mbid == "release-id"
    assert result.artist_mbid == "artist-id"
