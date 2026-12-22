"""Pure track and artist normalization driven by files in ``core/rules``."""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from re import Pattern


@dataclass(frozen=True)
class Rules:
    known_artists: tuple[str, ...]
    overrides: Mapping[str, tuple[str, ...]]
    track_overrides: Mapping[
        tuple[str, str], tuple[str, tuple[str, ...], str | None]
    ]
    preserve_album_if_same_title: frozenset[tuple[str, str]]
    aliases: Mapping[str, str]
    title_noise: tuple[Pattern[str], ...]
    album_noise: tuple[Pattern[str], ...]
    remix_patterns: tuple[Pattern[str], ...]
    title_artist_patterns: tuple[Pattern[str], ...]
    artist_separator_patterns: tuple[Pattern[str], ...]
    featuring_patterns: tuple[Pattern[str], ...]
    featuring_with_patterns: tuple[Pattern[str], ...]
    producer_patterns: tuple[Pattern[str], ...]
    artist_producer_patterns: tuple[Pattern[str], ...]
    artist_noise_patterns: tuple[Pattern[str], ...]
    artist_variants: Mapping[str, str] = field(default_factory=dict)
    _known_patterns: tuple[tuple[Pattern[str], str], ...] = field(
        default=(), repr=False, compare=False
    )


@dataclass(frozen=True)
class NormalizedTrack:
    title: str
    album: str | None
    artists: list[tuple[str, str, int]]
    review_reason: str | None


def name_key(name: str) -> str:
    """Return a case- and accent-insensitive key with collapsed whitespace."""
    decomposed = unicodedata.normalize("NFKD", unicodedata.normalize("NFC", name))
    without_accents = "".join(
        character
        for character in decomposed
        if not unicodedata.category(character).startswith("M")
    )
    return " ".join(without_accents.casefold().split())


def _read_csv_content(
    content: str,
    filename: str,
    expected_headers: tuple[str, ...],
    *,
    optional_headers: tuple[str, ...] = (),
) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(content, newline=""))
    if reader.fieldnames is None or not set(expected_headers).issubset(
        reader.fieldnames
    ):
        raise ValueError(
            f"{filename} debe incluir las columnas: {', '.join(expected_headers)}."
        )
    return [
        {
            key: (row.get(key) or "").strip()
            for key in (*expected_headers, *optional_headers)
        }
        for row in reader
    ]


def _track_override_key(raw_artist: str, raw_title: str) -> tuple[str, str]:
    return (
        unicodedata.normalize("NFC", raw_artist).strip().casefold(),
        unicodedata.normalize("NFC", raw_title).strip().casefold(),
    )


def load_rules(rules_dir: Path | str | None = None) -> Rules:
    directory = (
        Path(rules_dir)
        if rules_dir is not None
        else Path(__file__).resolve().parent / "rules"
    )
    contents = {
        filename: (directory / filename).read_text(encoding="utf-8-sig")
        for filename in (
            "known_artists.txt",
            "artist_overrides.csv",
            "track_overrides.csv",
            "artist_aliases.csv",
            "title_noise.txt",
        )
    }
    return load_rules_from_contents(contents)


def load_rules_from_contents(contents: Mapping[str, str]) -> Rules:
    """Parse and validate a complete ruleset without filesystem access."""
    required_files = (
        "known_artists.txt",
        "artist_overrides.csv",
        "track_overrides.csv",
        "artist_aliases.csv",
        "title_noise.txt",
    )
    missing_files = [filename for filename in required_files if filename not in contents]
    if missing_files:
        raise ValueError("Faltan archivos de reglas: " + ", ".join(missing_files))

    known_artists = tuple(
        line.strip()
        for line in contents["known_artists.txt"].splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )
    overrides = {
        row["raw_artist"].casefold(): tuple(
            artist.strip() for artist in row["artists"].split("|") if artist.strip()
        )
        for row in _read_csv_content(
            contents["artist_overrides.csv"],
            "artist_overrides.csv",
            ("raw_artist", "artists"),
        )
        if row["raw_artist"]
    }
    track_override_rows = _read_csv_content(
        contents["track_overrides.csv"],
        "track_overrides.csv",
        ("raw_artist", "raw_title", "title", "artists"),
        optional_headers=("album", "preserve_album_if_same_title"),
    )
    preserve_album_if_same_title: set[tuple[str, str]] = set()
    for row in track_override_rows:
        preserve_album = row["preserve_album_if_same_title"].casefold()
        if preserve_album not in {"", "true", "false"}:
            raise ValueError(
                "track_overrides.csv contiene un valor inválido en "
                "preserve_album_if_same_title."
            )
        if preserve_album == "true":
            preserve_album_if_same_title.add(
                _track_override_key(row["raw_artist"], row["raw_title"])
            )

    track_overrides = {
        _track_override_key(row["raw_artist"], row["raw_title"]): (
            row["title"],
            tuple(artist.strip() for artist in row["artists"].split("|") if artist.strip()),
            row.get("album", "").strip() or None,
        )
        for row in track_override_rows
        if row["raw_artist"] and row["raw_title"] and row["title"] and row["artists"]
    }
    aliases = {
        name_key(row["alias"]): row["canonical"]
        for row in _read_csv_content(
            contents["artist_aliases.csv"],
            "artist_aliases.csv",
            ("alias", "canonical"),
        )
        if row["alias"] and row["canonical"]
    }

    pattern_groups: dict[str, list[Pattern[str]]] = {
        "noise": [],
        "album_noise": [],
        "remix": [],
        "artist_title": [],
        "artist_separator": [],
        "featuring": [],
        "featuring_with": [],
        "producer": [],
        "artist_producer": [],
        "artist_noise": [],
    }
    pattern_file = "title_noise.txt"
    for line_number, line in enumerate(
        contents[pattern_file].splitlines(), 1
    ):
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        kind, separator, expression = entry.partition("\t")
        if not separator or kind not in pattern_groups or not expression.strip():
            raise ValueError(
                f"Regla inválida en {pattern_file}, línea {line_number}."
            )
        try:
            pattern_groups[kind].append(re.compile(expression, re.IGNORECASE))
        except re.error as error:
            raise ValueError(
                f"Expresión regular inválida en {pattern_file}, línea {line_number}."
            ) from error

    known_patterns = tuple(
        (
            re.compile(r"(?<![\w])" + re.escape(artist) + r"(?![\w])", re.IGNORECASE),
            artist,
        )
        for artist in sorted(known_artists, key=len, reverse=True)
    )
    return Rules(
        known_artists=known_artists,
        overrides=overrides,
        track_overrides=track_overrides,
        preserve_album_if_same_title=frozenset(preserve_album_if_same_title),
        aliases=aliases,
        title_noise=tuple(pattern_groups["noise"]),
        album_noise=tuple(pattern_groups["album_noise"]),
        remix_patterns=tuple(pattern_groups["remix"]),
        title_artist_patterns=tuple(pattern_groups["artist_title"]),
        artist_separator_patterns=tuple(pattern_groups["artist_separator"]),
        featuring_patterns=tuple(pattern_groups["featuring"]),
        featuring_with_patterns=tuple(pattern_groups["featuring_with"]),
        producer_patterns=tuple(pattern_groups["producer"]),
        artist_producer_patterns=tuple(pattern_groups["artist_producer"]),
        artist_noise_patterns=tuple(pattern_groups["artist_noise"]),
        _known_patterns=known_patterns,
    )


def infer_artist_variants(
    track_counts: Mapping[tuple[str | None, str | None, str | None], int],
    rules: Rules,
) -> dict[str, str]:
    """Choose the most frequent source spelling for each normalized artist key."""
    variant_counts: dict[str, Counter[str]] = {}
    for (raw_artist, raw_album, raw_title), play_count in track_counts.items():
        normalized = normalize_track(raw_artist, raw_album, raw_title, rules)
        for artist, _, _ in normalized.artists:
            variants = variant_counts.setdefault(name_key(artist), Counter())
            variants[artist] += play_count
    return {
        key: variants.most_common(1)[0][0]
        for key, variants in variant_counts.items()
        if variants
    }


def song_fingerprint(track: NormalizedTrack) -> tuple[str, tuple[str, ...]]:
    """Build an order-independent exact-match key from a normalized title and artists."""
    return (
        name_key(track.title),
        tuple(
            sorted({name_key(name) for name, _, _ in track.artists if name_key(name)})
        ),
    )


def _clean_text(value: str | None) -> str:
    if not value:
        return ""
    return unicodedata.normalize("NFC", value).strip()


def clean_artist_source(raw_artist: str | None, rules: Rules) -> str:
    """Remove configured channel suffixes while preserving the original elsewhere."""
    return _strip_patterns(_clean_text(raw_artist), rules.artist_noise_patterns).strip()


def _strip_patterns(value: str, patterns: tuple[Pattern[str], ...]) -> str:
    for pattern in patterns:
        value = pattern.sub(" ", value)
    return value


def _tidy_title(value: str) -> str:
    value = re.sub(r"\s+", " ", value).strip()
    value = re.sub(r"^[\s\-–—|,:;]+|[\s\-–—|,:;]+$", "", value)
    return value.strip()


def _normalize_remix_marker(value: str, patterns: tuple[Pattern[str], ...]) -> str:
    original = value
    found_remix = False
    while True:
        match = None
        for pattern in patterns:
            match = pattern.search(value)
            if match is not None:
                break
        if match is None:
            break
        base_title = _tidy_title(value[: match.start()])
        if not base_title:
            break
        value = base_title
        found_remix = True

    if not found_remix:
        return original
    marker = "[Remix]" if re.search(r"\([^)]*\)", value) else "(Remix)"
    return f"{value} {marker}"


def _clean_title(value: str, rules: Rules) -> tuple[str, list[str]]:
    value = _strip_patterns(value, rules.producer_patterns)
    featuring: list[str] = []
    for pattern in rules.featuring_patterns:

        def remove_credit(match: re.Match[str]) -> str:
            groups = match.groupdict()
            names = groups.get("names") or groups.get("dash_names") or ""
            featuring.extend(_split_artist_text(names, rules))
            return " "

        value = pattern.sub(remove_credit, value)
    for pattern in rules.featuring_with_patterns:

        def remove_uncertain_with_credit(match: re.Match[str]) -> str:
            groups = match.groupdict()
            names = groups.get("names") or ""
            candidates = _split_artist_text(names, rules)
            if any(_looks_like_artist_credit(name, rules) for name in candidates):
                featuring.extend(candidates)
            return " "

        value = pattern.sub(remove_uncertain_with_credit, value)
    value = _tidy_title(_strip_patterns(value, rules.title_noise))
    return _normalize_remix_marker(value, rules.remix_patterns), featuring


def _looks_like_artist_credit(name: str, rules: Rules) -> bool:
    key = name_key(name)
    known_keys = {
        *rules.aliases,
        *rules.artist_variants,
        *(name_key(artist) for artist in rules.known_artists),
    }
    if key in known_keys:
        return True
    first_letter = next((character for character in name if character.isalpha()), "")
    return bool(first_letter and first_letter.isupper())


def _split_artist_text(value: str, rules: Rules) -> list[str]:
    protected: list[str] = []
    for pattern, artist in rules._known_patterns:
        marker = f"\x00KNOWN_{len(protected)}\x00"

        def replace_known(
            match: re.Match[str], marker: str = marker, artist: str = artist
        ) -> str:
            protected.append(artist or match.group(0))
            return marker

        value = pattern.sub(replace_known, value)

    separator = re.compile(
        r",\s*|(?<=\s)·(?=\s)|(?<=\s)(?:y|and|x)(?=\s)|(?<=\s)&(?=\s)",
        re.IGNORECASE,
    )
    parts = [value]
    for pattern in (separator, *rules.artist_separator_patterns):
        parts = [
            piece.strip()
            for part in parts
            for piece in pattern.split(part)
            if piece.strip()
        ]
    restored: list[str] = []
    marker_pattern = re.compile(r"\x00KNOWN_(\d+)\x00")
    for part in parts:

        def restore(match: re.Match[str]) -> str:
            return protected[int(match.group(1))]

        artist = marker_pattern.sub(restore, part).strip().lstrip(".").strip()
        restored.extend(rules.overrides.get(artist.casefold(), (artist,)))
    return restored


def _primary_artist_names(raw_artist: str, rules: Rules) -> tuple[list[str], str, bool]:
    normalized_raw = clean_artist_source(raw_artist, rules)
    override = rules.overrides.get(normalized_raw.casefold())
    if override is not None:
        return list(override), normalized_raw, True

    cleaned = _strip_patterns(normalized_raw, rules.artist_producer_patterns)
    return _split_artist_text(cleaned, rules), cleaned, False


def primary_artist_sources(raw_artist: str | None, rules: Rules) -> list[str]:
    """Return parsed primary artist spellings before aliases are applied."""
    names, _, _ = _primary_artist_names(_clean_text(raw_artist), rules)
    return names


def _remove_matching_artist_prefix(title: str, raw_artist: str, rules: Rules) -> str:
    match = re.match(r"^\s*(.+?)\s+[-–—]\s+(.+)$", title)
    if not match:
        return title

    raw_primary, _, _ = _primary_artist_names(raw_artist, rules)
    prefix_names = _split_artist_text(match.group(1), rules)
    primary_keys = {name_key(_canonical_artist(name, rules)) for name in raw_primary}
    prefix_keys = {name_key(_canonical_artist(name, rules)) for name in prefix_names}
    if primary_keys and primary_keys == prefix_keys:
        return _tidy_title(match.group(2))
    return title


def _extract_title_artist_credits(
    title: str,
    primary_artists: list[str],
    rules: Rules,
) -> tuple[list[str], str] | None:
    source_keys = {
        name_key(_canonical_artist(name, rules))
        for name in primary_artists
        if name_key(name)
    }
    if not source_keys:
        return None

    for pattern in rules.title_artist_patterns:
        match = pattern.match(title)
        if not match:
            continue
        title_artists = [
            artist.strip()
            for artist in match.group("artists").split(",")
            if artist.strip()
        ]
        title_keys = {
            name_key(_canonical_artist(name, rules))
            for name in title_artists
            if name_key(name)
        }
        if title_artists and source_keys.issubset(title_keys):
            return title_artists, _tidy_title(match.group("title"))
    return None


def _canonical_artist(name: str, rules: Rules) -> str:
    key = name_key(name)
    return rules.aliases.get(key, rules.artist_variants.get(key, _clean_text(name)))


def _title_comparison_key(value: str) -> str:
    value = value.translate(str.maketrans({"–": "-", "—": "-", "−": "-"}))
    value = re.sub(r"\s*-\s*single\s*$", "", value, flags=re.IGNORECASE)
    value = re.sub(
        r"\s*-\s*(?:remix|rmx)\s*$",
        " (Remix)",
        value,
        flags=re.IGNORECASE,
    )
    return name_key(value)


def _writing_systems(value: str) -> set[str]:
    systems: set[str] = set()
    for character in value:
        if not character.isalpha():
            continue
        character_name = unicodedata.name(character, "")
        if any(
            script in character_name
            for script in ("CJK", "HIRAGANA", "KATAKANA", "HANGUL")
        ):
            systems.add("east_asian")
        elif "LATIN" in character_name:
            systems.add("latin")
    return systems


def _is_romanized_title_pair(left: str, right: str) -> bool:
    left_systems = _writing_systems(left)
    right_systems = _writing_systems(right)
    return ("east_asian" in left_systems and "latin" in right_systems) or (
        "latin" in left_systems and "east_asian" in right_systems
    )


def _review_reasons(
    raw_artist: str,
    album: str | None,
    title: str,
    primary_artists: list[str],
    all_artists: list[tuple[str, str, int]],
    artist_field: str,
    was_overridden: bool,
    rules: Rules,
) -> list[str]:
    reasons: list[str] = []
    if not _clean_text(raw_artist) or not primary_artists:
        reasons.append("artista vacío")
    if not title:
        reasons.append("título vacío")
    if any(len(name.strip()) == 1 for name, _, _ in all_artists):
        reasons.append("artista de un solo carácter")

    title_prefix = re.match(r"^\s*(.+?)\s+[-–—]\s+.+$", title)
    artist_keys = {name_key(name) for name, _, _ in all_artists}
    if title_prefix and name_key(title_prefix.group(1)) not in artist_keys:
        title_suffix = title[title_prefix.end(1) :].lstrip(" -–—")
        has_album_context = bool(
            album and _title_comparison_key(album) != _title_comparison_key(title)
        )
        if not has_album_context and not _is_romanized_title_pair(
            title_prefix.group(1), title_suffix
        ):
            reasons.append("el prefijo del título no coincide con un artista")

    has_separator = re.search(r"(?i)(?:\s+(?:y|and)\s+|\s+&\s+)", artist_field)
    known_keys = {name_key(name) for name in rules.known_artists}
    if (
        has_separator
        and len(primary_artists) == 1
        and not was_overridden
        and name_key(artist_field) not in known_keys
    ):
        reasons.append("posible dúo sin separar")
    return reasons


def normalize_track(
    raw_artist: str | None,
    raw_album: str | None,
    raw_title: str | None,
    rules: Rules,
) -> NormalizedTrack:
    """Normalize one raw track without I/O, database access, or network calls."""
    source_artist = _clean_text(raw_artist)
    source_title = _clean_text(raw_title)
    track_override = rules.track_overrides.get(
        _track_override_key(source_artist, source_title)
    )
    if track_override:
        title, featuring_names = _clean_title(track_override[0], rules)
        primary_artists = list(track_override[1])
        artist_field = source_artist
        was_overridden = True
    else:
        title, featuring_names = _clean_title(source_title, rules)
        primary_artists, artist_field, was_overridden = _primary_artist_names(
            source_artist, rules
        )
        title_credits = _extract_title_artist_credits(
            title, primary_artists, rules
        )
        if title_credits:
            primary_artists, title = title_credits
        else:
            title = _remove_matching_artist_prefix(title, source_artist, rules)
    album_source = track_override[2] if track_override and track_override[2] else raw_album
    album, _ = _clean_title(_clean_text(album_source), rules)
    album = _tidy_title(_strip_patterns(album, rules.album_noise))
    preserve_album = _track_override_key(source_artist, source_title) in (
        rules.preserve_album_if_same_title
    )
    if not album or (
        _title_comparison_key(album) == _title_comparison_key(title)
        and not preserve_album
    ):
        album = ""

    credits: list[tuple[str, str, int]] = []
    seen: set[str] = set()
    for role, names in (
        ("primary", primary_artists),
        ("featuring", featuring_names),
    ):
        for name in names:
            canonical = _canonical_artist(name, rules)
            key = name_key(canonical)
            if not key or key in seen:
                continue
            seen.add(key)
            credits.append((canonical, role, len(credits)))

    reasons = _review_reasons(
        source_artist,
        album or None,
        title,
        primary_artists,
        credits,
        artist_field,
        was_overridden,
        rules,
    )
    return NormalizedTrack(
        title=title,
        album=album or None,
        artists=credits,
        review_reason="; ".join(reasons) or None,
    )
