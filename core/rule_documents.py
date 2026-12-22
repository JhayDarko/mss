"""Editable rule-document serialization and validation."""

from __future__ import annotations

import csv
import io
import unicodedata
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from core.normalize import Rules, load_rules_from_contents, name_key

RULE_FILES = (
    "known_artists.txt",
    "artist_overrides.csv",
    "track_overrides.csv",
    "artist_aliases.csv",
    "title_noise.txt",
)

DEFAULT_COMMENTS = {
    "known_artists": ["# One protected artist name per line; longer names are matched first."],
    "title_noise": [
        "# Lines are tab-separated: kind<TAB>regular expression.",
        "# Kinds: noise, remix, artist_title, artist_separator, featuring, producer, artist_producer, artist_noise.",
    ],
}


def rule_document_from_directory(directory: Path | str) -> dict[str, Any]:
    path = Path(directory)
    contents = {
        filename: (path / filename).read_text(encoding="utf-8-sig")
        for filename in RULE_FILES
    }
    return rule_document_from_contents(contents)


def rule_document_from_contents(contents: dict[str, str]) -> dict[str, Any]:
    load_rules_from_contents(contents)
    known_lines = contents["known_artists.txt"].splitlines()
    pattern_lines = contents["title_noise.txt"].splitlines()
    return {
        "known_artists": [
            line.strip()
            for line in known_lines
            if line.strip() and not line.lstrip().startswith("#")
        ],
        "artist_overrides": [
            {
                "raw_artist": row["raw_artist"],
                "artists": [
                    artist.strip()
                    for artist in row["artists"].split("|")
                    if artist.strip()
                ],
            }
            for row in _read_csv(
                contents["artist_overrides.csv"],
                "artist_overrides.csv",
                ("raw_artist", "artists"),
            )
        ],
        "track_overrides": [
            {
                "raw_artist": row["raw_artist"],
                "raw_title": row["raw_title"],
                "title": row["title"],
                "album": row.get("album", ""),
                "artists": [
                    artist.strip()
                    for artist in row["artists"].split("|")
                    if artist.strip()
                ],
                **(
                    {"preserve_album_if_same_title": True}
                    if row.get("preserve_album_if_same_title", "").casefold()
                    == "true"
                    else {}
                ),
            }
            for row in _read_csv(
                contents["track_overrides.csv"],
                "track_overrides.csv",
                ("raw_artist", "raw_title", "title", "artists"),
                optional=("album", "preserve_album_if_same_title"),
            )
        ],
        "artist_aliases": _read_csv(
            contents["artist_aliases.csv"],
            "artist_aliases.csv",
            ("alias", "canonical"),
        ),
        "title_noise": [
            {"kind": kind, "pattern": expression}
            for line in pattern_lines
            if line.strip() and not line.lstrip().startswith("#")
            for kind, separator, expression in [line.partition("\t")]
            if separator
        ],
        "comments": {
            "known_artists": [
                line for line in known_lines if line.lstrip().startswith("#")
            ],
            "title_noise": [
                line for line in pattern_lines if line.lstrip().startswith("#")
            ],
        },
    }


def rule_document_to_contents(document: dict[str, Any]) -> dict[str, str]:
    if not isinstance(document, dict):
        raise TypeError("El conjunto de reglas debe ser un objeto.")
    expected_keys = {
        "known_artists",
        "artist_overrides",
        "track_overrides",
        "artist_aliases",
        "title_noise",
        "comments",
    }
    if set(document) != expected_keys:
        raise ValueError("El conjunto de reglas tiene campos ausentes o desconocidos.")

    known_artists = _string_list(document["known_artists"], "known_artists")
    artist_overrides = _object_list(
        document["artist_overrides"],
        "artist_overrides",
        ("raw_artist", "artists"),
    )
    track_overrides = _object_list(
        document["track_overrides"],
        "track_overrides",
        ("raw_artist", "raw_title", "title", "artists"),
        optional=("album", "preserve_album_if_same_title"),
    )
    artist_aliases = _object_list(
        document["artist_aliases"], "artist_aliases", ("alias", "canonical")
    )
    title_noise = _object_list(
        document["title_noise"], "title_noise", ("kind", "pattern")
    )
    comments = document["comments"]
    if not isinstance(comments, dict) or set(comments) != {
        "known_artists",
        "title_noise",
    }:
        raise ValueError("Los comentarios del conjunto de reglas no son válidos.")

    known_comments = _string_list(comments["known_artists"], "comments.known_artists")
    noise_comments = _string_list(comments["title_noise"], "comments.title_noise")
    _ensure_unique(
        [name_key(value) for value in known_artists],
        "known_artists contiene nombres duplicados.",
    )
    _ensure_unique(
        [row["raw_artist"].casefold() for row in artist_overrides],
        "artist_overrides contiene artistas duplicados.",
    )
    _ensure_unique(
        [
            (
                unicodedata.normalize("NFC", row["raw_artist"]).strip().casefold(),
                unicodedata.normalize("NFC", row["raw_title"]).strip().casefold(),
            )
            for row in track_overrides
        ],
        "track_overrides contiene canciones duplicadas.",
    )
    _ensure_unique(
        [name_key(row["alias"]) for row in artist_aliases],
        "artist_aliases contiene alias duplicados.",
    )
    _ensure_unique(
        [(row["kind"], row["pattern"]) for row in title_noise],
        "title_noise contiene reglas duplicadas.",
    )

    contents = {
        "known_artists.txt": _with_comments(known_comments, known_artists),
        "artist_overrides.csv": _write_csv(
            ("raw_artist", "artists"),
            [
                {
                    "raw_artist": row["raw_artist"],
                    "artists": "|".join(
                        _string_list(row["artists"], "artist_overrides.artists")
                    ),
                }
                for row in artist_overrides
            ],
        ),
        "track_overrides.csv": _write_csv(
            (
                "raw_artist",
                "raw_title",
                "title",
                "artists",
                "album",
                "preserve_album_if_same_title",
            ),
            [
                {
                    "raw_artist": row["raw_artist"],
                    "raw_title": row["raw_title"],
                    "title": row["title"],
                    "artists": "|".join(
                        _string_list(row["artists"], "track_overrides.artists")
                    ),
                    "album": row["album"],
                    "preserve_album_if_same_title": (
                        "true" if row["preserve_album_if_same_title"] else ""
                    ),
                }
                for row in track_overrides
            ],
        ),
        "artist_aliases.csv": _write_csv(
            ("alias", "canonical"), artist_aliases
        ),
        "title_noise.txt": _with_comments(
            noise_comments,
            [f"{row['kind']}\t{row['pattern']}" for row in title_noise],
        ),
    }
    load_rules_from_contents(contents)
    return contents


def rules_from_document(document: dict[str, Any]) -> Rules:
    return load_rules_from_contents(rule_document_to_contents(document))


def load_active_rule_document(cursor: Any) -> dict[str, Any]:
    cursor.execute(
        """
        select active_rules
        from public.normalization_rule_config
        where singleton_id = 1
        """
    )
    row = cursor.fetchone()
    if row is None:
        raise RuntimeError(
            "La configuración de reglas no está inicializada; ejecuta "
            "scripts\\setup_settings.py."
        )
    document = row["active_rules"] if isinstance(row, Mapping) else row[0]
    if not isinstance(document, dict):
        raise TypeError("La configuración activa de reglas no es válida.")
    return document


def load_active_rules(cursor: Any) -> Rules:
    return rules_from_document(load_active_rule_document(cursor))


def _read_csv(
    content: str,
    filename: str,
    fieldnames: tuple[str, ...],
    *,
    optional: tuple[str, ...] = (),
) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(content, newline=""))
    if reader.fieldnames is None or not set(fieldnames).issubset(reader.fieldnames):
        raise ValueError(
            f"{filename} debe incluir las columnas: {', '.join(fieldnames)}."
        )
    return [
        {
            field: (row.get(field) or "").strip()
            for field in (*fieldnames, *optional)
        }
        for row in reader
    ]


def _string_list(value: Any, field: str) -> list[str]:
    if not isinstance(value, list):
        raise TypeError(f"{field} debe ser una lista.")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{field} solo puede contener textos no vacíos.")
        result.append(item.strip())
    return result


def _object_list(
    value: Any,
    field: str,
    required: tuple[str, ...],
    *,
    optional: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise TypeError(f"{field} debe ser una lista.")
    rows: list[dict[str, Any]] = []
    for row in value:
        if (
            not isinstance(row, dict)
            or not set(required).issubset(row)
            or set(row).difference(required).difference(optional)
        ):
            raise ValueError(f"Una fila de {field} tiene campos ausentes o desconocidos.")
        converted: dict[str, Any] = {}
        for key in (*required, *optional):
            item = row.get(
                key,
                False if key == "preserve_album_if_same_title" else "",
            )
            if key == "artists":
                converted[key] = _string_list(item, f"{field}.{key}")
            elif key == "preserve_album_if_same_title":
                if not isinstance(item, bool):
                    raise ValueError(
                        f"{field}.{key} debe ser un valor booleano."
                    )
                converted[key] = item
            elif key in optional and isinstance(item, str):
                converted[key] = item.strip()
            elif not isinstance(item, str) or not item.strip():
                raise ValueError(f"{field}.{key} debe ser texto no vacío.")
            else:
                converted[key] = item.strip()
        if "artists" in converted and not converted["artists"]:
            raise ValueError(f"{field}.artists no puede estar vacío.")
        rows.append(converted)
    return rows


def _ensure_unique(values: list[Any], message: str) -> None:
    if len(set(values)) != len(values):
        raise ValueError(message)


def _write_csv(fieldnames: tuple[str, ...], rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def _with_comments(comments: list[str], values: list[str]) -> str:
    return "\n".join([*comments, *values]) + "\n"
