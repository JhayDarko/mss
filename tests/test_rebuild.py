from __future__ import annotations

from core.normalize import load_rules
from core.rebuild import prepare_database_rebuild


class RebuildCursor:
    def __init__(self) -> None:
        self.results = iter(
            [
                [
                    (
                        1,
                        "Artist",
                        None,
                        "Song (Official Audio)",
                        "Song (Official Audio)",
                        None,
                        None,
                        2,
                    )
                ],
                [],
            ]
        )

    def execute(self, query: str) -> None:
        pass

    def fetchall(self):
        return next(self.results)


def test_preview_prepares_changes_without_writing_database_rows() -> None:
    prepared = prepare_database_rebuild(RebuildCursor(), load_rules())

    assert prepared.total_tracks == 1
    assert prepared.changed_track_ids == [1]
    assert prepared.track_updates == [(1, "Song", None, None)]
    assert prepared.artist_links == [(1, "Artist", "artist", "primary", 0)]
    assert prepared.pending_reviews == 0
    assert prepared.unique_artists == 1
