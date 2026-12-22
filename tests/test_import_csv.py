from __future__ import annotations

import csv
from pathlib import Path

import pytest

from scripts.import_csv import read_import_csv

CSV_COLUMNS = (
    "uts",
    "utc_time",
    "artist",
    "artist_mbid",
    "album",
    "album_mbid",
    "track",
    "track_mbid",
)


def write_export(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def export_row(uts: str, artist: str, track: str, album: str = "") -> dict[str, str]:
    return {
        "uts": uts,
        "utc_time": "",
        "artist": artist,
        "artist_mbid": "",
        "album": album,
        "album_mbid": "",
        "track": track,
        "track_mbid": "",
    }


def test_read_import_csv_preserves_repeated_plays_at_distinct_times(
    tmp_path: Path,
) -> None:
    csv_path = tmp_path / "listens.csv"
    write_export(
        csv_path,
        [
            export_row("100", "Artist", "Song"),
            export_row("200", "Artist", "Song"),
            export_row("300", "Other", "Other song"),
        ],
    )

    import_data = read_import_csv(csv_path)

    assert import_data.rows_read == 3
    assert import_data.track_counts == {
        ("Artist", None, "Song"): 2,
        ("Other", None, "Other song"): 1,
    }


def test_read_import_csv_preserves_subsecond_utc_times(tmp_path: Path) -> None:
    csv_path = tmp_path / "fractional-times.csv"
    first = export_row("1700000000", "Artist", "Song")
    first["utc_time"] = "2023-11-14T22:13:20.100000+00:00"
    second = export_row("1700000000", "Artist", "Song")
    second["utc_time"] = "2023-11-14T22:13:20.900000+00:00"
    write_export(csv_path, [first, second])

    import_data = read_import_csv(csv_path)

    assert import_data.rows_read == 2
    assert import_data.track_counts == {("Artist", None, "Song"): 2}


def test_read_import_csv_accepts_legacy_naive_utc_time(tmp_path: Path) -> None:
    row = export_row("1700000000", "Artist", "Song")
    row["utc_time"] = "2023-11-14 22:13:20"
    csv_path = tmp_path / "naive-utc-time.csv"
    write_export(csv_path, [row])

    import_data = read_import_csv(csv_path)

    assert import_data.rows_read == 1


def test_read_import_csv_rejects_duplicate_play_timestamp_and_raw_track(
    tmp_path: Path,
) -> None:
    csv_path = tmp_path / "duplicates.csv"
    write_export(
        csv_path,
        [
            export_row("100", "Artist", "Song"),
            export_row("100", "Artist", "Song"),
        ],
    )

    with pytest.raises(ValueError, match="repite una reproducción"):
        read_import_csv(csv_path)


def test_read_import_csv_rejects_utc_time_that_disagrees_with_uts(
    tmp_path: Path,
) -> None:
    row = export_row("1700000000", "Artist", "Song")
    row["utc_time"] = "2023-11-14T22:13:21+00:00"
    csv_path = tmp_path / "inconsistent-times.csv"
    write_export(csv_path, [row])

    with pytest.raises(ValueError, match="utc_time inválido o no coincide"):
        read_import_csv(csv_path)


def test_read_import_csv_rejects_invalid_timestamp_before_database_work(
    tmp_path: Path,
) -> None:
    csv_path = tmp_path / "invalid.csv"
    write_export(csv_path, [export_row("not-an-epoch", "Artist", "Song")])

    with pytest.raises(ValueError, match="uts inválido"):
        read_import_csv(csv_path)


def test_read_import_csv_rejects_missing_required_columns(tmp_path: Path) -> None:
    csv_path = tmp_path / "missing-columns.csv"
    csv_path.write_text("uts,artist,track\n100,Artist,Song\n", encoding="utf-8")

    with pytest.raises(ValueError, match="Faltan columnas requeridas"):
        read_import_csv(csv_path)
