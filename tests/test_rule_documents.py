from __future__ import annotations

from pathlib import Path

import pytest

from core.normalize import load_rules_from_contents, normalize_track
from core.rule_documents import (
    rule_document_from_contents,
    rule_document_from_directory,
    rule_document_to_contents,
)

RULES_DIRECTORY = Path(__file__).resolve().parents[1] / "core" / "rules"


def test_rule_document_round_trips_into_a_valid_normalizer() -> None:
    document = rule_document_from_directory(RULES_DIRECTORY)
    contents = rule_document_to_contents(document)
    rules = load_rules_from_contents(contents)

    result = normalize_track(
        "MDA",
        None,
        "JFK (feat. damnpabo)",
        rules,
    )

    assert result.title == "JFK"
    assert result.artists == [
        ("MDA", "primary", 0),
        ("Damnpablo", "featuring", 1),
    ]


def test_rule_document_rejects_duplicate_alias_keys() -> None:
    document = rule_document_from_directory(RULES_DIRECTORY)
    document["artist_aliases"].append({"alias": "MVRK", "canonical": "MVRK"})

    with pytest.raises(ValueError, match="artist_aliases contiene alias duplicados"):
        rule_document_to_contents(document)


def test_track_override_album_round_trips_and_legacy_documents_remain_valid() -> None:
    document = rule_document_from_directory(RULES_DIRECTORY)
    baby_jose = next(
        row
        for row in document["track_overrides"]
        if row["raw_artist"] == "Diego 900"
    )

    assert baby_jose["album"] == "La Espalda del Sol"
    contents = rule_document_to_contents(document)
    rules = load_rules_from_contents(contents)
    result = normalize_track(
        "Diego 900",
        None,
        "Baby José (feat. L'haine & Natalia Lacunza)",
        rules,
    )
    assert result.album == "La Espalda del Sol"

    for row in document["track_overrides"]:
        row.pop("album", None)
    legacy_contents = rule_document_to_contents(document)
    assert "album" in legacy_contents["track_overrides.csv"].splitlines()[0]


def test_track_override_can_preserve_album_when_it_matches_the_title() -> None:
    document = rule_document_from_directory(RULES_DIRECTORY)
    rosa_rojo = next(
        row
        for row in document["track_overrides"]
        if row["raw_artist"] == "D. Valentino; 17Beats"
        and row["raw_title"] == "Rosa & Rojo"
    )
    rosa_rojo["album"] = "Rosa&Rojo"
    rosa_rojo["preserve_album_if_same_title"] = True

    contents = rule_document_to_contents(document)
    rules = load_rules_from_contents(contents)
    result = normalize_track(
        "D. Valentino; 17Beats",
        "Rosa&Rojo",
        "Rosa & Rojo",
        rules,
    )

    assert result.title == "Rosa&Rojo"
    assert result.album == "Rosa&Rojo"
    round_trip = rule_document_from_contents(contents)
    preserved = next(
        row
        for row in round_trip["track_overrides"]
        if row["raw_title"] == "Rosa & Rojo"
    )
    assert preserved["preserve_album_if_same_title"] is True


def test_rule_document_rejects_invalid_title_noise_regex() -> None:
    document = rule_document_from_directory(RULES_DIRECTORY)
    document["title_noise"][0]["pattern"] = "["

    with pytest.raises(ValueError, match="Expresión regular inválida"):
        rule_document_to_contents(document)
