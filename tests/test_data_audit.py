from __future__ import annotations

import csv
import json
from pathlib import Path

from scripts.data_audit import _compare_baseline, audit

FIELDS = (
    "fecha_hora_local",
    "fecha_hora_utc",
    "artista_original",
    "album_original",
    "cancion_original",
    "titulo_normalizado",
    "album_normalizado",
    "artistas_normalizados",
    "artistas_principales",
    "featurings",
)


def _row(
    index: int,
    title: str,
    credits: list[tuple[str, str]],
    *,
    artist: str = "Raw artist",
    album: str = "Album",
    local_time: str | None = None,
) -> dict[str, str]:
    timestamp = local_time or f"2026-01-01T00:00:{index:02d}-05:00"
    return {
        "fecha_hora_local": timestamp,
        "fecha_hora_utc": f"2026-01-01T05:00:{index:02d}+00:00",
        "artista_original": artist,
        "album_original": album,
        "cancion_original": title,
        "titulo_normalizado": title,
        "album_normalizado": album,
        "artistas_normalizados": json.dumps(
            [
                {"name": name, "role": role, "position": position}
                for position, (name, role) in enumerate(credits)
            ]
        ),
        "artistas_principales": " | ".join(
            name for name, role in credits if role == "primary"
        ),
        "featurings": " | ".join(
            name for name, role in credits if role == "featuring"
        ),
    }


def test_data_audit_writes_reports_and_applies_candidate_guards(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "listens.csv"
    reports_dir = tmp_path / "review"
    never_merge_path = tmp_path / "never_merge.csv"
    decisions_path = tmp_path / "decisiones.json"
    rows = []
    rows.extend(
        _row(index, f"Song {index}", [("ArtistName", "primary")])
        for index in range(10)
    )
    rows.extend(
        _row(10 + index, f"Other {index}", [("ArtisName", "primary")])
        for index in range(2)
    )
    rows.extend(
        _row(12 + index, f"Excluded {index}", [("ArtistNme", "primary")])
        for index in range(2)
    )
    rows.extend(
        [
            _row(14, "Shared Song", [("Alpha", "primary")]),
            _row(15, "Shared Song", [("Alpha", "primary"), ("Beta", "featuring")]),
            _row(16, "Hold Apart", [("Alpha", "primary")]),
            _row(17, "Hold Apart", [("Alpha", "primary"), ("Beta", "featuring")]),
            _row(18, "Role Song", [("Lead", "primary"), ("Guest", "featuring")]),
            _row(19, "Role Song", [("Lead", "primary"), ("Guest", "primary")]),
            _row(20, "Perdóname", [("Singer", "primary")]),
            _row(21, "Perdoname", [("Singer", "primary")]),
            _row(22, "Song feat. Guest", [("Singer", "primary")]),
            _row(23, "Record - EP", [("Singer", "primary")]),
            _row(24, "Ordinary with You", [("Singer", "primary")]),
            _row(
                25,
                "Celine (with Kidd Keo)",
                [("Ghost Killer Track", "primary"), ("Kidd Keo", "featuring")],
            ),
            _row(
                26,
                "Mozart (feat. Prod by Ice G)",
                [("MDA", "primary"), ("Ice G", "producer")],
            ),
            _row(
                27,
                "Double Song",
                [("Singer", "primary")],
                local_time="2026-01-01T00:00:30-05:00",
            ),
            _row(
                28,
                "Double Song",
                [("Singer", "primary")],
                local_time="2026-01-01T00:00:30-05:00",
            ),
        ]
    )
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    never_merge_path.write_text(
        "artist_a,artist_b,reason\nArtistName,ArtistNme,Do not propose\n",
        encoding="utf-8",
    )
    decisions_path.write_text(
        json.dumps(
            [
                {
                    "tipo": "no_unir_cancion",
                    "decision": "no_unir",
                    "caso": "Hold Apart",
                    "nota": "Keep separate",
                    "regla": {
                        "never_merge_track": {
                            "title": "Hold Apart",
                            "artist_sets": [["Alpha"], ["Alpha", "Beta"]],
                        }
                    },
                }
            ]
        ),
        encoding="utf-8",
    )

    summary = audit(
        input_path,
        reports_dir,
        never_merge_path,
        decisions_path=decisions_path,
    )

    assert summary["profile"]["rows"] == len(rows)
    assert summary["profile"]["invalid_artist_json_rows"] == 0
    expected_artists = {
        credit["name"]
        for row in rows
        for credit in json.loads(row["artistas_normalizados"])
        if credit["role"] != "producer"
    }
    assert summary["profile"]["distinct_normalized_artists"] == len(expected_artists)
    assert summary["metrics"]["accent_punctuation_variant_groups"] == 1
    assert summary["metrics"]["split_song_groups"] == 1
    assert summary["metrics"]["inconsistent_role_groups"] == 1
    assert summary["metrics"]["same_second_duplicate_rows"] == 2
    assert summary["metrics"]["reviewed_no_merge_song_pairs"] == 1
    with (reports_dir / "alias_candidatos.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        aliases = list(csv.DictReader(handle))
    pairs = {
        frozenset((row["artist_a"], row["artist_b"]))
        for row in aliases
    }
    assert frozenset(("ArtistName", "ArtisName")) in pairs
    assert frozenset(("ArtistName", "ArtistNme")) not in pairs
    assert (reports_dir / "canciones_partidas.csv").is_file()
    assert (reports_dir / "roles_inconsistentes.csv").is_file()
    with (reports_dir / "canciones_partidas.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        split_rows = list(csv.DictReader(handle))
    assert all(row["title"] != "Hold Apart" for row in split_rows)
    assert (reports_dir / "data_audit_summary.json").is_file()
    with (reports_dir / "featurings_productores_sin_extraer.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        feature_rows = list(csv.DictReader(handle))
    assert all(row["title"] != "Ordinary with You" for row in feature_rows)
    assert any(row["title"].startswith("Celine") for row in feature_rows)
    mozart = next(row for row in feature_rows if row["title"].startswith("Mozart"))
    assert mozart["has_featuring_marker"] == "False"
    assert mozart["has_producer_marker"] == "True"


def test_data_audit_flags_increased_accent_variant_groups() -> None:
    current = {
        "invalid_artist_json_rows": 0,
        "invalid_timestamp_rows": 0,
        "accent_punctuation_variant_groups": 2,
    }

    regressions = _compare_baseline(
        current,
        {
            "metrics": {
                "invalid_artist_json_rows": 0,
                "invalid_timestamp_rows": 0,
                "accent_punctuation_variant_groups": 1,
            }
        },
    )

    assert regressions == [
        {
            "metric": "accent_punctuation_variant_groups",
            "before": 1,
            "after": 2,
        }
    ]
