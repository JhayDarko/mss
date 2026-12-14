"""Normalize a Last.fm export and write preview and review CSV reports."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TextIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.normalize import (
    NormalizedTrack,
    Rules,
    clean_artist_source,
    infer_artist_variants,
    load_rules,
    name_key,
    normalize_track,
    primary_artist_sources,
    song_fingerprint,
)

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
TrackKey = tuple[str | None, str | None, str | None]
RecordingKey = tuple[TrackKey, str | None]
TITLE_MISMATCH_REVIEW_REASON = "el prefijo del título no coincide con un artista"
REVIEW_QUEUE_COLUMNS = (
    "issue_id",
    "issue_type",
    "priority_plays",
    "decision_options",
    "decision",
    "normalized_title",
    "review_reason",
    "left_raw_artist",
    "left_raw_album",
    "left_raw_title",
    "left_primary_artists",
    "left_featuring_artists",
    "left_play_count",
    "left_track_mbids",
    "right_raw_artist",
    "right_raw_album",
    "right_raw_title",
    "right_primary_artists",
    "right_featuring_artists",
    "right_play_count",
    "right_track_mbid",
    "corrected_title",
    "corrected_primary_artists",
    "corrected_featuring_artists",
    "notes",
)


@dataclass(frozen=True)
class PreviewSummary:
    rows_read: int
    unique_tracks: int
    unique_artists: int
    split_tracks: int
    featuring_tracks: int
    review_tracks: int
    top_splits: tuple[tuple[str, int, str], ...]


@dataclass(frozen=True)
class TrackRecord:
    track_key: TrackKey
    track_mbid: str | None
    play_count: int
    normalized: NormalizedTrack
    fingerprint: tuple[str, tuple[str, ...]]


def _raw_value(value: str | None) -> str | None:
    return value if value and value.strip() else None


def _track_key(row: dict[str, str | None]) -> TrackKey:
    return (
        _raw_value(row.get("artist")),
        _raw_value(row.get("album")),
        _raw_value(row.get("track")),
    )


def _read_header(csv_path: Path) -> tuple[str, ...]:
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            headers = tuple(next(reader))
        except StopIteration:
            raise ValueError(f"El CSV está vacío: {csv_path}") from None
    missing = [column for column in CSV_COLUMNS if column not in headers]
    if missing:
        raise ValueError("Faltan columnas requeridas en el CSV: " + ", ".join(missing))
    return headers


def _read_track_counts(
    csv_path: Path,
) -> tuple[int, Counter[TrackKey], Counter[RecordingKey]]:
    rows_read = 0
    track_counts: Counter[TrackKey] = Counter()
    recording_counts: Counter[RecordingKey] = Counter()
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            track_key = _track_key(row)
            track_counts[track_key] += 1
            track_mbid = (row.get("track_mbid") or "").strip().casefold() or None
            recording_counts[(track_key, track_mbid)] += 1
            rows_read += 1
    return rows_read, track_counts, recording_counts


def _format_artists(track: NormalizedTrack) -> str:
    return json.dumps(
        [
            {"name": name, "role": role, "position": position}
            for name, role, position in track.artists
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _artists_by_role(track: NormalizedTrack, role: str) -> str:
    return " | ".join(
        name for name, artist_role, _ in track.artists if artist_role == role
    )


def _review_issue_id(prefix: str, values: object) -> str:
    serialized = json.dumps(values, ensure_ascii=False, sort_keys=True, default=str)
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:12].upper()
    return f"{prefix}-{digest}"


def _write_csv(
    path: Path,
    fieldnames: tuple[str, ...],
    rows: list[dict[str, object]],
) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _write_review_queue_xlsx(
    path: Path,
    rows: list[dict[str, object]],
    sheet_title: str = "Revision",
) -> None:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet_title
    worksheet.append(REVIEW_QUEUE_COLUMNS)
    for row in rows:
        worksheet.append([row[column] for column in REVIEW_QUEUE_COLUMNS])

    header_fill = PatternFill(fill_type="solid", fgColor="1F4E78")
    for cell in worksheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = worksheet.dimensions

    column_widths = {
        "issue_id": 20,
        "issue_type": 20,
        "priority_plays": 15,
        "decision_options": 28,
        "decision": 20,
        "normalized_title": 36,
        "review_reason": 48,
        "left_raw_artist": 30,
        "left_raw_album": 36,
        "left_raw_title": 42,
        "left_primary_artists": 34,
        "left_featuring_artists": 34,
        "left_play_count": 16,
        "left_track_mbids": 32,
        "right_raw_artist": 30,
        "right_raw_album": 36,
        "right_raw_title": 42,
        "right_primary_artists": 34,
        "right_featuring_artists": 34,
        "right_play_count": 16,
        "right_track_mbid": 32,
        "corrected_title": 36,
        "corrected_primary_artists": 34,
        "corrected_featuring_artists": 34,
        "notes": 42,
    }
    for column_index, column_name in enumerate(REVIEW_QUEUE_COLUMNS, start=1):
        worksheet.column_dimensions[
            worksheet.cell(row=1, column=column_index).column_letter
        ].width = column_widths[column_name]
    for row in worksheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    options = workbook.create_sheet("Opciones")
    options.append(("possible_merge", "parse_review"))
    options.append(("merge", "confirm"))
    options.append(("keep_separate", "correct"))
    options.append(("", "ignore"))
    options.sheet_state = "hidden"

    decision_column = REVIEW_QUEUE_COLUMNS.index("decision") + 1
    validation = DataValidation(
        type="list",
        formula1=(
            '=INDIRECT(IF($B2="possible_merge",'
            '"Opciones!$A$2:$A$3","Opciones!$B$2:$B$4"))'
        ),
        allow_blank=True,
    )
    validation.errorTitle = "Opción no válida"
    validation.error = "Selecciona una de las opciones disponibles en la lista."
    validation.promptTitle = "Decisión"
    validation.prompt = "Elige una opción; las disponibles dependen del tipo de caso."
    validation.showErrorMessage = True
    validation.showInputMessage = True
    worksheet.add_data_validation(validation)
    for row_index, _ in enumerate(rows, start=2):
        validation.add(worksheet.cell(row=row_index, column=decision_column))

    workbook.save(path)


def _build_track_records(
    recording_counts: Counter[RecordingKey],
    normalized_tracks: dict[TrackKey, NormalizedTrack],
) -> list[TrackRecord]:
    return [
        TrackRecord(
            track_key=track_key,
            track_mbid=track_mbid,
            play_count=play_count,
            normalized=normalized_tracks[track_key],
            fingerprint=song_fingerprint(normalized_tracks[track_key]),
        )
        for (track_key, track_mbid), play_count in recording_counts.items()
    ]


def _track_report_rows(
    records: list[TrackRecord],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    parents = list(range(len(records)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(left: int, right: int) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parents[right_root] = left_root

    by_mbid: dict[str, list[int]] = {}
    by_fingerprint: dict[tuple[str, tuple[str, ...]], list[int]] = {}
    by_title: dict[str, list[int]] = {}
    for index, record in enumerate(records):
        if record.track_mbid:
            by_mbid.setdefault(record.track_mbid, []).append(index)
        by_fingerprint.setdefault(record.fingerprint, []).append(index)
        by_title.setdefault(record.fingerprint[0], []).append(index)

    for indexes in by_mbid.values():
        for index in indexes[1:]:
            union(indexes[0], index)

    for indexes in by_fingerprint.values():
        mbids = {
            records[index].track_mbid for index in indexes if records[index].track_mbid
        }
        if len(mbids) <= 1:
            for index in indexes[1:]:
                union(indexes[0], index)

    grouped_indexes: dict[int, list[int]] = {}
    for index in range(len(records)):
        grouped_indexes.setdefault(find(index), []).append(index)

    top_tracks: list[dict[str, object]] = []
    for indexes in grouped_indexes.values():
        group = [records[index] for index in indexes]
        title_counts: Counter[str] = Counter()
        artist_display_counts: Counter[tuple[str, ...]] = Counter()
        for record in group:
            title_counts[record.normalized.title] += record.play_count
            artist_names = tuple(
                sorted(
                    {name for name, _, _ in record.normalized.artists},
                    key=lambda name: (name_key(name), name),
                )
            )
            artist_display_counts[artist_names] += record.play_count

        recording_ids = sorted(
            {record.track_mbid for record in group if record.track_mbid}
        )
        if len(recording_ids) == 1:
            song_key = f"mbid:{recording_ids[0]}"
        else:
            title_key, artist_keys = group[0].fingerprint
            song_key = "fingerprint:" + json.dumps(
                [title_key, artist_keys], ensure_ascii=False, separators=(",", ":")
            )
        top_tracks.append(
            {
                "song_key": song_key,
                "normalized_title": title_counts.most_common(1)[0][0],
                "artists": json.dumps(
                    artist_display_counts.most_common(1)[0][0],
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                "play_count": sum(record.play_count for record in group),
                "raw_track_variants": len({record.track_key for record in group}),
                "track_mbids": "|".join(recording_ids),
            }
        )
    top_tracks.sort(
        key=lambda row: (
            -int(row["play_count"]),
            str(row["normalized_title"]).casefold(),
            str(row["song_key"]),
        )
    )

    review_records: list[TrackRecord] = []
    for indexes in by_fingerprint.values():
        mbids = {
            records[index].track_mbid for index in indexes if records[index].track_mbid
        }
        buckets: dict[str | None, list[TrackRecord]] = {}
        if len(mbids) <= 1:
            buckets[next(iter(mbids), None)] = [records[index] for index in indexes]
        else:
            for index in indexes:
                record = records[index]
                buckets.setdefault(record.track_mbid, []).append(record)

        for track_mbid, bucket in buckets.items():
            title_counts: Counter[str] = Counter()
            for record in bucket:
                title_counts[record.normalized.title] += record.play_count
            representative_record = max(bucket, key=lambda record: record.play_count)
            representative = replace(
                representative_record.normalized,
                title=title_counts.most_common(1)[0][0],
            )
            review_records.append(
                TrackRecord(
                    track_key=representative_record.track_key,
                    track_mbid=track_mbid,
                    play_count=sum(record.play_count for record in bucket),
                    normalized=representative,
                    fingerprint=bucket[0].fingerprint,
                )
            )

    review_by_title: dict[str, list[int]] = {}
    for index, record in enumerate(review_records):
        review_by_title.setdefault(record.fingerprint[0], []).append(index)

    match_rows: list[dict[str, object]] = []
    seen_pairs: set[tuple[int, int, str]] = set()
    for indexes in review_by_title.values():
        for offset, left_index in enumerate(indexes):
            left = review_records[left_index]
            left_artists = set(left.fingerprint[1])
            for right_index in indexes[offset + 1 :]:
                right = review_records[right_index]
                right_artists = set(right.fingerprint[1])
                if left.track_mbid and left.track_mbid == right.track_mbid:
                    if left_artists == right_artists:
                        continue
                    reason = "mismo track_mbid, pero los artistas registrados difieren"
                elif left_artists == right_artists:
                    if (
                        left.track_mbid
                        and right.track_mbid
                        and left.track_mbid != right.track_mbid
                    ):
                        reason = "mismo título y artistas, pero track_mbid distintos"
                    else:
                        continue
                elif (
                    left_artists
                    and right_artists
                    and left_artists.intersection(right_artists)
                    and (
                        left_artists.issubset(right_artists)
                        or right_artists.issubset(left_artists)
                    )
                ):
                    reason = "uno de los registros contiene menos artistas"
                else:
                    continue

                pair = (
                    min(left_index, right_index),
                    max(left_index, right_index),
                    reason,
                )
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                match_rows.append(
                    {
                        "normalized_title": left.normalized.title,
                        "left_artists": json.dumps(
                            sorted(left_artists),
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                        "left_play_count": left.play_count,
                        "left_track_mbid": left.track_mbid or "",
                        "left_raw_artist": left.track_key[0] or "",
                        "left_raw_album": left.track_key[1] or "",
                        "left_raw_title": left.track_key[2] or "",
                        "left_primary_artists": _artists_by_role(
                            left.normalized, "primary"
                        ),
                        "left_featuring_artists": _artists_by_role(
                            left.normalized, "featuring"
                        ),
                        "right_artists": json.dumps(
                            sorted(right_artists),
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                        "right_play_count": right.play_count,
                        "right_track_mbid": right.track_mbid or "",
                        "right_raw_artist": right.track_key[0] or "",
                        "right_raw_album": right.track_key[1] or "",
                        "right_raw_title": right.track_key[2] or "",
                        "right_primary_artists": _artists_by_role(
                            right.normalized, "primary"
                        ),
                        "right_featuring_artists": _artists_by_role(
                            right.normalized, "featuring"
                        ),
                        "match_reason": reason,
                    }
                )

    match_rows.sort(
        key=lambda row: (
            -int(row["left_play_count"]) - int(row["right_play_count"]),
            str(row["normalized_title"]).casefold(),
            str(row["left_artists"]),
        )
    )
    return top_tracks, match_rows


def _review_queue_rows(
    review_rows: list[dict[str, object]],
    match_rows: list[dict[str, object]],
) -> list[dict[str, object]]:
    queue_rows: list[dict[str, object]] = []
    for row in review_rows:
        raw_artist = str(row["raw_artist"])
        raw_album = str(row["raw_album"])
        raw_title = str(row["raw_title"])
        artist_credits = json.loads(str(row["normalized_artists"]))
        track_mbids = str(row["track_mbids"])
        issue_id = _review_issue_id(
            "PARSE",
            [
                raw_artist,
                raw_album,
                raw_title,
                str(row["review_reason"]),
            ],
        )
        queue_rows.append(
            {
                "issue_id": issue_id,
                "issue_type": "parse_review",
                "priority_plays": row["play_count"],
                "decision_options": "confirm|correct|ignore",
                "decision": "",
                "normalized_title": row["normalized_title"],
                "review_reason": row["review_reason"],
                "left_raw_artist": raw_artist,
                "left_raw_album": raw_album,
                "left_raw_title": raw_title,
                "left_primary_artists": " | ".join(
                    credit["name"]
                    for credit in artist_credits
                    if credit["role"] == "primary"
                ),
                "left_featuring_artists": " | ".join(
                    credit["name"]
                    for credit in artist_credits
                    if credit["role"] == "featuring"
                ),
                "left_play_count": row["play_count"],
                "left_track_mbids": track_mbids,
                "right_raw_artist": "",
                "right_raw_album": "",
                "right_raw_title": "",
                "right_primary_artists": "",
                "right_featuring_artists": "",
                "right_play_count": "",
                "right_track_mbid": "",
                "corrected_title": "",
                "corrected_primary_artists": "",
                "corrected_featuring_artists": "",
                "notes": "",
            }
        )

    for row in match_rows:
        pair_details = sorted(
            [
                [
                    str(row[f"{side}_raw_artist"]),
                    str(row[f"{side}_raw_album"]),
                    str(row[f"{side}_raw_title"]),
                    str(row[f"{side}_track_mbid"]),
                ]
                for side in ("left", "right")
            ]
        )
        queue_rows.append(
            {
                "issue_id": _review_issue_id("MATCH", pair_details),
                "issue_type": "possible_merge",
                "priority_plays": int(row["left_play_count"])
                + int(row["right_play_count"]),
                "decision_options": "merge|keep_separate",
                "decision": "",
                "normalized_title": row["normalized_title"],
                "review_reason": row["match_reason"],
                "left_raw_artist": row["left_raw_artist"],
                "left_raw_album": row["left_raw_album"],
                "left_raw_title": row["left_raw_title"],
                "left_primary_artists": row["left_primary_artists"],
                "left_featuring_artists": row["left_featuring_artists"],
                "left_play_count": row["left_play_count"],
                "left_track_mbids": row["left_track_mbid"],
                "right_raw_artist": row["right_raw_artist"],
                "right_raw_album": row["right_raw_album"],
                "right_raw_title": row["right_raw_title"],
                "right_primary_artists": row["right_primary_artists"],
                "right_featuring_artists": row["right_featuring_artists"],
                "right_play_count": row["right_play_count"],
                "right_track_mbid": row["right_track_mbid"],
                "corrected_title": "",
                "corrected_primary_artists": "",
                "corrected_featuring_artists": "",
                "notes": "",
            }
        )

    queue_rows.sort(
        key=lambda row: (-int(row["priority_plays"]), str(row["issue_id"]))
    )
    return queue_rows


REVIEW_QUEUE_GUIDE = """# Guía rápida: cola de revisión

1. Abre `review_queue_template.xlsx` en Excel (no el CSV): el libro ya tiene
   columnas, filtros y listas desplegables. Guarda una copia como
   `review_queue_filled.xlsx` para conservar la plantilla original.
2. Ordena o filtra por `priority_plays` para revisar primero los casos con más
   reproducciones. `issue_id` identifica la fila; no lo edites.
3. En `possible_merge`, elige `merge` si ambos lados son la misma canción o
   `keep_separate` si no. Fusionar agrupa estadísticas; no elimina reproducciones.
4. En `parse_review`, elige `confirm` si los datos propuestos son correctos,
   `correct` si vas a editar los campos corregidos, o `ignore` si no hace falta
   actuar. Deja en blanco cualquier caso dudoso.
5. Si corriges datos, completa solo los campos necesarios. Separa artistas con
   ` | ` y usa los campos de artistas principales y featuring por separado.
6. Devuelve `review_queue_filled.xlsx` sin cambiar `issue_id` ni los nombres de
   las columnas. La plantilla registra decisiones; no modifica reglas o datos
   automáticamente.

Los casos cuyo `review_reason` indica que el prefijo del título no coincide con
un artista también aparecen en `pending_title_mismatch_review.xlsx`. El CSV se
conserva para otras herramientas; si Excel lo abre en una sola columna, importa
el archivo indicando coma o usa directamente el libro `.xlsx`.
"""


def _artist_name_candidate_rows(
    csv_path: Path,
    rules: Rules,
    current_artist_names: dict[str, str],
    current_artist_play_counts: Counter[str],
) -> list[dict[str, object]]:
    source_counts: Counter[tuple[str, str | None]] = Counter()
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            raw_artist = row.get("artist") or ""
            source_names = primary_artist_sources(raw_artist, rules)
            if not source_names:
                continue
            artist_mbid = (
                (row.get("artist_mbid") or "").strip().casefold() or None
                if len(source_names) == 1
                else None
            )
            for source_name in dict.fromkeys(source_names):
                source_name = clean_artist_source(source_name, rules)
                if source_name:
                    source_counts[(source_name, artist_mbid)] += 1

    counts_by_name: Counter[str] = Counter()
    mbids_by_name: dict[str, set[str]] = {}
    for (name, artist_mbid), play_count in source_counts.items():
        counts_by_name[name] += play_count
        if artist_mbid:
            mbids_by_name.setdefault(name, set()).add(artist_mbid)

    def format_key(name: str) -> str:
        decomposed = unicodedata.normalize("NFKD", name.casefold())
        return "".join(
            character
            for character in decomposed
            if not unicodedata.category(character).startswith("M")
            and character.isalnum()
        )

    groups: dict[str, list[str]] = {}
    for name in counts_by_name:
        key = format_key(name)
        if key:
            groups.setdefault(key, []).append(name)

    candidate_pairs: set[tuple[str, str]] = set()
    names_by_mbid: dict[str, set[str]] = {}
    for name, mbids in mbids_by_name.items():
        for artist_mbid in mbids:
            names_by_mbid.setdefault(artist_mbid, set()).add(name)

    for names in names_by_mbid.values():
        sorted_names = sorted(names, key=str.casefold)
        for index, left in enumerate(sorted_names):
            for right in sorted_names[index + 1 :]:
                candidate_pairs.add((left, right))
    for names in groups.values():
        if len(names) < 2:
            continue
        for index, left in enumerate(names):
            for right in names[index + 1 :]:
                if left == right:
                    continue
                left_name, right_name = sorted((left, right), key=str.casefold)
                candidate_pairs.add((left_name, right_name))

    candidates: list[dict[str, object]] = []
    for left, right in sorted(
        candidate_pairs, key=lambda pair: (pair[0].casefold(), pair[1].casefold())
    ):
        shared_mbids = mbids_by_name.get(left, set()) & mbids_by_name.get(right, set())
        left_normalized = normalize_track(left, None, "", rules)
        right_normalized = normalize_track(right, None, "", rules)
        left_primary = [
            name for name, role, _ in left_normalized.artists if role == "primary"
        ]
        right_primary = [
            name for name, role, _ in right_normalized.artists if role == "primary"
        ]
        same_canonical = (
            len(left_primary) == 1
            and len(right_primary) == 1
            and name_key(left_primary[0]) == name_key(right_primary[0])
        )
        if shared_mbids:
            candidate_type = "same_artist_mbid"
            evidence = "Ambos nombres aparecen con el mismo artist_mbid."
            status = (
                "misma entidad; ya unificado por las reglas"
                if same_canonical
                else "misma entidad; confirmar nombre canónico"
            )
            artist_mbid = min(shared_mbids)
        elif same_canonical:
            candidate_type = "already_unified"
            evidence = "Las reglas actuales ya producen el mismo nombre canónico."
            status = "ya unificado; no requiere alias"
            artist_mbid = ""
        else:
            candidate_type = "formatting_candidate"
            evidence = (
                "Coinciden al ignorar puntuación, espacios, mayúsculas y acentos."
            )
            status = "candidato; confirmar antes de añadir alias"
            artist_mbid = ""

        candidates.append(
            {
                "candidate_type": candidate_type,
                "source_names": f"{left} | {right}",
                "artist_field_play_counts": (
                    f"{counts_by_name[left]} | {counts_by_name[right]}"
                ),
                "artist_mbid": artist_mbid,
                "evidence": evidence,
                "suggested_canonical": max(
                    (
                        current_artist_names[name_key(name)]
                        for name in (left, right)
                        if name_key(name) in current_artist_names
                    ),
                    key=lambda name: current_artist_play_counts[name_key(name)],
                    default=left_primary[0] if same_canonical else "",
                ),
                "review_status": status,
            }
        )

    candidates.sort(
        key=lambda row: (
            0 if row["candidate_type"] == "same_artist_mbid" else 1,
            -sum(
                int(value)
                for value in str(row["artist_field_play_counts"]).split(" | ")
            ),
            str(row["source_names"]).casefold(),
        )
    )
    return candidates


def generate_preview(
    csv_path: Path,
    output_dir: Path,
    reports_dir: Path,
    *,
    rules: Rules | None = None,
) -> PreviewSummary:
    """Generate normalized output and reports without connecting to a database."""
    csv_path = Path(csv_path)
    output_dir = Path(output_dir)
    reports_dir = Path(reports_dir)
    headers = _read_header(csv_path)
    rules = rules or load_rules()
    rows_read, track_counts, recording_counts = _read_track_counts(csv_path)

    rules = replace(
        rules,
        artist_variants=infer_artist_variants(track_counts, rules),
    )

    normalized_tracks: dict[TrackKey, NormalizedTrack] = {}
    review_rows: list[dict[str, object]] = []
    track_mbids_by_key: dict[TrackKey, set[str]] = {}
    for track_key, track_mbid in recording_counts:
        if track_mbid:
            track_mbids_by_key.setdefault(track_key, set()).add(track_mbid)
    split_play_counts: Counter[str] = Counter()
    split_names: dict[str, str] = {}
    artist_play_counts: Counter[str] = Counter()
    artist_names: dict[str, str] = {}
    unique_artist_keys: set[str] = set()
    split_tracks = 0
    featuring_tracks = 0
    review_tracks = 0

    for key, play_count in track_counts.items():
        raw_artist, raw_album, raw_title = key
        normalized = normalize_track(raw_artist, raw_album, raw_title, rules)
        normalized_tracks[key] = normalized
        primary_artists = [
            name for name, role, _ in normalized.artists if role == "primary"
        ]
        featuring_artists = [
            name for name, role, _ in normalized.artists if role == "featuring"
        ]

        if len(primary_artists) > 1:
            split_tracks += 1
            raw_artist_key = raw_artist or ""
            split_play_counts[raw_artist_key] += play_count
            split_names[raw_artist_key] = " | ".join(primary_artists)
        if featuring_artists:
            featuring_tracks += 1
        if normalized.review_reason:
            review_tracks += 1
            review_rows.append(
                {
                    "raw_artist": raw_artist or "",
                    "raw_album": raw_album or "",
                    "raw_title": raw_title or "",
                    "normalized_title": normalized.title,
                    "normalized_album": normalized.album or "",
                    "normalized_artists": _format_artists(normalized),
                    "track_mbids": "|".join(
                        sorted(track_mbids_by_key.get(key, set()))
                    ),
                    "play_count": play_count,
                    "review_reason": normalized.review_reason,
                }
            )

        for name, _, _ in normalized.artists:
            key_name = name_key(name)
            unique_artist_keys.add(key_name)
            artist_play_counts[key_name] += play_count
            artist_names[key_name] = name

    output_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    preview_fields = (
        *headers,
        "normalized_title",
        "normalized_album",
        "normalized_artists",
        "review_reason",
    )
    preview_path = output_dir / "normalized_preview.csv"
    with csv_path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        with preview_path.open("w", encoding="utf-8-sig", newline="") as destination:
            writer = csv.DictWriter(destination, fieldnames=preview_fields)
            writer.writeheader()
            for row in reader:
                normalized = normalized_tracks[_track_key(row)]
                output_row = dict(row)
                output_row.update(
                    {
                        "normalized_title": normalized.title,
                        "normalized_album": normalized.album or "",
                        "normalized_artists": _format_artists(normalized),
                        "review_reason": normalized.review_reason or "",
                    }
                )
                writer.writerow(output_row)

    split_rows = [
        {
            "raw_artist": raw_artist,
            "proposed_artists": split_names[raw_artist],
            "play_count": play_count,
        }
        for raw_artist, play_count in sorted(
            split_play_counts.items(), key=lambda item: (-item[1], item[0].casefold())
        )
    ]
    _write_csv(
        reports_dir / "review_tracks.csv",
        (
            "raw_artist",
            "raw_album",
            "raw_title",
            "normalized_title",
            "normalized_album",
            "normalized_artists",
            "track_mbids",
            "play_count",
            "review_reason",
        ),
        review_rows,
    )
    _write_csv(
        reports_dir / "artist_splits.csv",
        ("raw_artist", "proposed_artists", "play_count"),
        split_rows,
    )
    artists_rows = [
        {"artist": artist_names[key], "play_count": play_count}
        for key, play_count in sorted(
            artist_play_counts.items(),
            key=lambda item: (-item[1], artist_names[item[0]].casefold()),
        )
    ]
    _write_csv(
        reports_dir / "artists_all.csv",
        ("artist", "play_count"),
        artists_rows,
    )
    track_records = _build_track_records(recording_counts, normalized_tracks)
    top_track_rows, track_match_rows = _track_report_rows(track_records)
    _write_csv(
        reports_dir / "top_tracks.csv",
        (
            "song_key",
            "normalized_title",
            "artists",
            "play_count",
            "raw_track_variants",
            "track_mbids",
        ),
        top_track_rows,
    )
    _write_csv(
        reports_dir / "track_match_review.csv",
        (
            "normalized_title",
            "left_artists",
            "left_play_count",
            "left_track_mbid",
            "left_raw_artist",
            "left_raw_album",
            "left_raw_title",
            "left_primary_artists",
            "left_featuring_artists",
            "right_artists",
            "right_play_count",
            "right_track_mbid",
            "right_raw_artist",
            "right_raw_album",
            "right_raw_title",
            "right_primary_artists",
            "right_featuring_artists",
            "match_reason",
        ),
        track_match_rows,
    )
    _write_csv(
        reports_dir / "artist_name_candidates.csv",
        (
            "candidate_type",
            "source_names",
            "artist_field_play_counts",
            "artist_mbid",
            "evidence",
            "suggested_canonical",
            "review_status",
        ),
        _artist_name_candidate_rows(csv_path, rules, artist_names, artist_play_counts),
    )
    review_queue_rows = _review_queue_rows(review_rows, track_match_rows)
    _write_csv(
        reports_dir / "review_queue_template.csv",
        REVIEW_QUEUE_COLUMNS,
        review_queue_rows,
    )
    _write_review_queue_xlsx(
        reports_dir / "review_queue_template.xlsx",
        review_queue_rows,
    )
    pending_title_mismatch_rows = [
        row
        for row in review_queue_rows
        if row["issue_type"] == "parse_review"
        and TITLE_MISMATCH_REVIEW_REASON in str(row["review_reason"]).split("; ")
    ]
    _write_review_queue_xlsx(
        reports_dir / "pending_title_mismatch_review.xlsx",
        pending_title_mismatch_rows,
        sheet_title="Pendientes",
    )
    (reports_dir / "review_queue_guide.md").write_text(
        REVIEW_QUEUE_GUIDE, encoding="utf-8"
    )

    top_splits = tuple(
        (raw_artist, split_play_counts[raw_artist], split_names[raw_artist])
        for raw_artist in sorted(
            split_play_counts,
            key=lambda artist: (-split_play_counts[artist], artist.casefold()),
        )[:20]
    )
    return PreviewSummary(
        rows_read=rows_read,
        unique_tracks=len(track_counts),
        unique_artists=len(unique_artist_keys),
        split_tracks=split_tracks,
        featuring_tracks=featuring_tracks,
        review_tracks=review_tracks,
        top_splits=top_splits,
    )


def _print_summary(summary: PreviewSummary, stream: TextIO) -> None:
    print(f"Filas leídas: {summary.rows_read}", file=stream)
    print(f"Canciones únicas: {summary.unique_tracks}", file=stream)
    print(f"Artistas únicos: {summary.unique_artists}", file=stream)
    print(
        f"Canciones separadas en varios artistas: {summary.split_tracks}", file=stream
    )
    print(f"Canciones con featuring: {summary.featuring_tracks}", file=stream)
    print(f"Canciones con review_reason: {summary.review_tracks}", file=stream)
    print("Top 20 cadenas de artista separadas (por reproducciones):", file=stream)
    for raw_artist, play_count, proposed_artists in summary.top_splits:
        print(
            f"{raw_artist}: {play_count} reproducciones -> {proposed_artists}",
            file=stream,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Normaliza un export CSV de Last.fm y genera reportes para revisar."
    )
    parser.add_argument("csv", type=Path, help="Ruta al export CSV de Last.fm")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "out")
    parser.add_argument("--reports-dir", type=Path, default=PROJECT_ROOT / "reports")
    args = parser.parse_args(argv)

    try:
        summary = generate_preview(args.csv, args.output_dir, args.reports_dir)
    except (OSError, UnicodeDecodeError, csv.Error, ValueError) as error:
        print(f"No se pudo generar el preview: {error}", file=sys.stderr)
        return 1

    _print_summary(summary, sys.stdout)
    print(f"Preview: {args.output_dir / 'normalized_preview.csv'}")
    print(f"Reportes: {args.reports_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
