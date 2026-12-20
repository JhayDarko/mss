from __future__ import annotations

import csv
import json
from pathlib import Path

from openpyxl import load_workbook

from scripts.preview import main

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


def test_preview_generates_all_outputs_and_counts_repeated_plays(
    tmp_path: Path, capsys
) -> None:
    input_path = tmp_path / "listens.csv"
    output_dir = tmp_path / "out"
    reports_dir = tmp_path / "reports"
    rows = [
        {
            "uts": "1",
            "utc_time": "ignored",
            "artist": "Artist y Guest",
            "album": "",
            "track": "Song (feat. Headliner)",
        },
        {
            "uts": "2",
            "utc_time": "ignored",
            "artist": "Artist y Guest",
            "album": "",
            "track": "Song (feat. Headliner)",
        },
        {
            "uts": "3",
            "utc_time": "ignored",
            "artist": "Solo",
            "album": "Song 2",
            "track": "Song 2",
        },
        {
            "uts": "4",
            "utc_time": "ignored",
            "artist": "Guest y Artist",
            "album": "",
            "track": "Song (feat. Headliner)",
        },
        {
            "uts": "5",
            "utc_time": "ignored",
            "artist": "Artist",
            "album": "",
            "track": "Song (feat. Headliner)",
        },
    ]
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    exit_code = main(
        [
            str(input_path),
            "--output-dir",
            str(output_dir),
            "--reports-dir",
            str(reports_dir),
        ]
    )

    assert exit_code == 0
    expected_files = {
        output_dir / "normalized_preview.csv",
        reports_dir / "review_tracks.csv",
        reports_dir / "artist_splits.csv",
        reports_dir / "artists_all.csv",
        reports_dir / "top_tracks.csv",
        reports_dir / "track_match_review.csv",
        reports_dir / "artist_name_candidates.csv",
        reports_dir / "review_queue_template.csv",
        reports_dir / "review_queue_template.xlsx",
        reports_dir / "pending_title_mismatch_review.xlsx",
        reports_dir / "review_queue_guide.md",
    }
    assert all(path.is_file() for path in expected_files)

    with (output_dir / "normalized_preview.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        preview_rows = list(csv.DictReader(handle))
    assert len(preview_rows) == 5
    assert preview_rows[0]["normalized_title"] == "Song"

    with (reports_dir / "artist_splits.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        split_rows = list(csv.DictReader(handle))
    assert split_rows[0]["raw_artist"] == "Artist y Guest"
    assert split_rows[0]["play_count"] == "2"

    with (reports_dir / "top_tracks.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        top_tracks = list(csv.DictReader(handle))
    assert top_tracks[0]["normalized_title"] == "Song"
    assert top_tracks[0]["play_count"] == "3"
    assert top_tracks[0]["raw_track_variants"] == "2"

    with (reports_dir / "track_match_review.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        match_rows = list(csv.DictReader(handle))
    assert len(match_rows) == 1
    assert match_rows[0]["normalized_title"] == "Song"
    assert (
        match_rows[0]["match_reason"] == "uno de los registros contiene menos artistas"
    )
    assert match_rows[0]["left_raw_artist"] == "Artist y Guest"
    assert match_rows[0]["left_raw_title"] == "Song (feat. Headliner)"
    assert match_rows[0]["left_primary_artists"] == "Artist | Guest"
    assert match_rows[0]["left_featuring_artists"] == "Headliner"
    assert match_rows[0]["right_raw_artist"] == "Artist"

    with (reports_dir / "review_queue_template.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        queue_rows = list(csv.DictReader(handle))
    assert len(queue_rows) == 1
    assert queue_rows[0]["issue_type"] == "possible_merge"
    assert queue_rows[0]["decision_options"] == "merge|keep_separate"
    assert queue_rows[0]["decision"] == ""
    assert queue_rows[0]["left_raw_artist"] == "Artist y Guest"
    assert queue_rows[0]["left_featuring_artists"] == "Headliner"
    assert queue_rows[0]["right_raw_artist"] == "Artist"

    workbook = load_workbook(reports_dir / "review_queue_template.xlsx")
    worksheet = workbook["Revision"]
    headers = [cell.value for cell in worksheet[1]]
    decision_column = headers.index("decision") + 1
    decision_cell = worksheet.cell(row=2, column=decision_column)
    decision_validation = next(
        validation
        for validation in worksheet.data_validations.dataValidation
        if decision_cell.coordinate in str(validation.sqref)
    )
    assert decision_validation.type == "list"
    assert "possible_merge" in decision_validation.formula1
    assert worksheet["B2"].value == "possible_merge"
    assert workbook["Opciones"].sheet_state == "hidden"
    assert workbook["Opciones"]["A2"].value == "merge"
    assert workbook["Opciones"]["A3"].value == "keep_separate"
    workbook.close()

    pending_workbook = load_workbook(
        reports_dir / "pending_title_mismatch_review.xlsx"
    )
    assert pending_workbook["Pendientes"].max_row == 1
    pending_workbook.close()

    output = capsys.readouterr().out
    for summary_line in (
        "Filas leídas: 5",
        "Canciones únicas: 4",
        "Artistas únicos: 4",
        "Canciones separadas en varios artistas: 2",
        "Canciones con featuring: 3",
        "Canciones con review_reason: 0",
        "Artist y Guest: 2",
    ):
        assert summary_line in output


def test_preview_groups_shared_track_mbid_and_reports_artist_credit_difference(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "listens.csv"
    output_dir = tmp_path / "out"
    reports_dir = tmp_path / "reports"
    rows = [
        {
            "uts": "1",
            "artist": "Artist y Guest",
            "track": "Song",
            "track_mbid": "recording-id",
        },
        {
            "uts": "2",
            "artist": "Artist",
            "track": "Song",
            "track_mbid": "recording-id",
        },
    ]
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    assert (
        main(
            [
                str(input_path),
                "--output-dir",
                str(output_dir),
                "--reports-dir",
                str(reports_dir),
            ]
        )
        == 0
    )

    with (reports_dir / "top_tracks.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        top_tracks = list(csv.DictReader(handle))
    with (reports_dir / "track_match_review.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        matches = list(csv.DictReader(handle))

    assert len(top_tracks) == 1
    assert top_tracks[0]["play_count"] == "2"
    assert top_tracks[0]["song_key"] == "mbid:recording-id"
    assert len(matches) == 1
    assert matches[0]["match_reason"] == (
        "mismo track_mbid, pero los artistas registrados difieren"
    )


def test_preview_keeps_different_track_mbids_separate_and_flags_the_candidate(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "listens.csv"
    output_dir = tmp_path / "out"
    reports_dir = tmp_path / "reports"
    rows = [
        {
            "uts": "1",
            "artist": "Artist",
            "track": "Song",
            "track_mbid": "recording-one",
        },
        {
            "uts": "2",
            "artist": "Artist",
            "track": "Song",
            "track_mbid": "recording-two",
        },
    ]
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    assert (
        main(
            [
                str(input_path),
                "--output-dir",
                str(output_dir),
                "--reports-dir",
                str(reports_dir),
            ]
        )
        == 0
    )

    with (reports_dir / "top_tracks.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        top_tracks = list(csv.DictReader(handle))
    with (reports_dir / "track_match_review.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        matches = list(csv.DictReader(handle))

    assert len(top_tracks) == 2
    assert len(matches) == 1
    assert matches[0]["match_reason"] == (
        "mismo título y artistas, pero track_mbid distintos"
    )


def test_preview_reports_different_names_with_the_same_artist_mbid(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "listens.csv"
    output_dir = tmp_path / "out"
    reports_dir = tmp_path / "reports"
    rows = [
        {
            "uts": "1",
            "artist": "John Pollán",
            "artist_mbid": "artist-id",
            "track": "Song One",
        },
        {
            "uts": "2",
            "artist": "John Pollon",
            "artist_mbid": "artist-id",
            "track": "Song Two",
        },
        {
            "uts": "3",
            "artist": "Cecilio G",
            "artist_mbid": "cecilio-one",
            "track": "Song Three",
        },
        {
            "uts": "4",
            "artist": "Cecilio G.",
            "artist_mbid": "cecilio-two",
            "track": "Song Four",
        },
    ]
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    assert (
        main(
            [
                str(input_path),
                "--output-dir",
                str(output_dir),
                "--reports-dir",
                str(reports_dir),
            ]
        )
        == 0
    )

    with (reports_dir / "artist_name_candidates.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        candidates = list(csv.DictReader(handle))

    assert len(candidates) == 2
    assert candidates[0]["candidate_type"] == "same_artist_mbid"
    assert candidates[0]["source_names"] == "John Pollon | John Pollán"
    assert candidates[0]["artist_mbid"] == "artist-id"
    assert candidates[0]["review_status"] == (
        "misma entidad; confirmar nombre canónico"
    )
    assert candidates[1]["candidate_type"] == "already_unified"
    assert candidates[1]["source_names"] == "Cecilio G | Cecilio G."


def test_approved_artist_aliases_are_unified_in_collaboration_fields(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "listens.csv"
    output_dir = tmp_path / "out"
    reports_dir = tmp_path / "reports"
    rows = [
        {
            "uts": "1",
            "artist": "Lil Wayne y Other Artist",
            "track": "Song One",
        },
        {
            "uts": "2",
            "artist": "Lil' Wayne y Another Artist",
            "track": "Song Two",
        },
    ]
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    assert (
        main(
            [
                str(input_path),
                "--output-dir",
                str(output_dir),
                "--reports-dir",
                str(reports_dir),
            ]
        )
        == 0
    )

    with (reports_dir / "artist_name_candidates.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        candidates = list(csv.DictReader(handle))

    assert len(candidates) == 1
    assert candidates[0]["candidate_type"] == "already_unified"
    assert candidates[0]["source_names"] == "Lil Wayne | Lil' Wayne"


def test_review_queue_exposes_raw_and_proposed_values_for_parse_issues(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "listens.csv"
    output_dir = tmp_path / "out"
    reports_dir = tmp_path / "reports"
    rows = [
        {
            "uts": "1",
            "artist": "Freeze Corleone",
            "artist_mbid": "artist-id",
            "track": "Desiigner - A COLORS SHOW",
            "track_mbid": "recording-id",
        }
    ]
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    assert (
        main(
            [
                str(input_path),
                "--output-dir",
                str(output_dir),
                "--reports-dir",
                str(reports_dir),
            ]
        )
        == 0
    )

    with (reports_dir / "review_queue_template.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        queue_rows = list(csv.DictReader(handle))

    assert len(queue_rows) == 1
    assert queue_rows[0]["issue_type"] == "parse_review"
    assert queue_rows[0]["decision_options"] == "confirm|correct|ignore"
    assert queue_rows[0]["left_raw_artist"] == "Freeze Corleone"
    assert queue_rows[0]["left_raw_title"] == "Desiigner - A COLORS SHOW"
    assert queue_rows[0]["left_primary_artists"] == "Freeze Corleone"
    assert queue_rows[0]["left_track_mbids"] == "recording-id"
    assert queue_rows[0]["corrected_title"] == ""

    pending_workbook = load_workbook(
        reports_dir / "pending_title_mismatch_review.xlsx"
    )
    pending_sheet = pending_workbook["Pendientes"]
    pending_headers = [cell.value for cell in pending_sheet[1]]
    pending_row = dict(
        zip(pending_headers, next(pending_sheet.iter_rows(min_row=2, values_only=True)))
    )
    assert pending_sheet.max_row == 2
    assert pending_row["issue_id"] == queue_rows[0]["issue_id"]
    assert pending_row["left_raw_title"] == "Desiigner - A COLORS SHOW"
    assert pending_row["left_primary_artists"] == "Freeze Corleone"
    assert pending_row["corrected_title"] is None
    pending_workbook.close()

    workbook = load_workbook(reports_dir / "review_queue_template.xlsx")
    worksheet = workbook["Revision"]
    headers = [cell.value for cell in worksheet[1]]
    decision_column = headers.index("decision") + 1
    decision_cell = worksheet.cell(row=2, column=decision_column)
    decision_validation = next(
        validation
        for validation in worksheet.data_validations.dataValidation
        if decision_cell.coordinate in str(validation.sqref)
    )
    assert decision_validation.type == "list"
    assert worksheet["B2"].value == "parse_review"
    assert workbook["Opciones"]["B2"].value == "confirm"
    assert workbook["Opciones"]["B3"].value == "correct"
    assert workbook["Opciones"]["B4"].value == "ignore"
    workbook.close()


def test_preview_merges_stos_demonios_repost_with_original_credits(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "listens.csv"
    output_dir = tmp_path / "out"
    reports_dir = tmp_path / "reports"
    rows = [
        {
            "uts": "1",
            "artist": "N W C",
            "track": "Rojuu & Sticky M.A - Stos Demonios 💔 || LETRA",
        },
        {
            "uts": "2",
            "artist": "N W C",
            "track": "Rojuu & Sticky M.A - Stos Demonios 💔 || LETRA",
        },
        {
            "uts": "3",
            "artist": "Rojuu, Steve Lean y Sticky M.A.",
            "track": "Stos Demonios",
        },
        {
            "uts": "4",
            "artist": "Rojuu, Steve Lean y Sticky M.A.",
            "album": "Starina",
            "track": "Stos Demonios",
        },
    ]
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    assert (
        main(
            [
                str(input_path),
                "--output-dir",
                str(output_dir),
                "--reports-dir",
                str(reports_dir),
            ]
        )
        == 0
    )

    with (reports_dir / "top_tracks.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        tracks = [
            row
            for row in csv.DictReader(handle)
            if row["normalized_title"] == "Stos Demonios"
        ]
    with (reports_dir / "track_match_review.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        matches = [
            row
            for row in csv.DictReader(handle)
            if row["normalized_title"] == "Stos Demonios"
        ]

    assert len(tracks) == 1
    assert json.loads(tracks[0]["artists"]) == [
        "Rojuu",
        "Steve Lean",
        "Sticky M.A.",
    ]
    assert tracks[0]["play_count"] == "4"
    assert tracks[0]["raw_track_variants"] == "3"
    assert matches == []
