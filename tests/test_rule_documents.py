from __future__ import annotations

from pathlib import Path

import pytest

from core.normalize import load_rules_from_contents, normalize_track
from core.rule_documents import (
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


def test_rule_document_rejects_invalid_title_noise_regex() -> None:
    document = rule_document_from_directory(RULES_DIRECTORY)
    document["title_noise"][0]["pattern"] = "["

    with pytest.raises(ValueError, match="Expresión regular inválida"):
        rule_document_to_contents(document)
