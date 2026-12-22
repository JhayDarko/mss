"""Audit a normalized listening-history CSV and write review reports."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REQUIRED_FIELDS = (
    "fecha_hora_local",
    "fecha_hora_utc",
    "artista_original",
    "album_original",
    "cancion_original",
    "titulo_normalizado",
    "album_normalizado",
    "artistas_normalizados",
)

NEVER_MERGE_FILE = PROJECT_ROOT / "core" / "rules" / "never_merge.csv"
DEFAULT_INPUT = PROJECT_ROOT / "reports" / "reproducciones.csv"
DEFAULT_REPORTS = PROJECT_ROOT / "review"
DEFAULT_BASELINE = DEFAULT_REPORTS / "data_audit_baseline.json"
DEFAULT_DECISIONS = DEFAULT_REPORTS / "decisiones.json"

FEATURE_PATTERN = re.compile(
    r"\b(?P<marker>feat(?:uring)?\.?|ft\.?|with|w/|con)\s+"
    r"(?P<name>[^)\]]+)",
    re.IGNORECASE,
)
PRODUCER_PATTERN = re.compile(
    r"\b(?:produced\s+by|prod\.?(?:\s+by)?)\s*[:.]?\s*[^)\]]+",
    re.IGNORECASE,
)
PREFIX_PATTERN = re.compile(r"^\s*(.+?)\s[-–—]\s+(.+)$")
EP_PATTERN = re.compile(r"\s*[-–—]\s*EP\s*$", re.IGNORECASE)
EDITION_PATTERN = re.compile(
    r"\s*[\[(]?\s*(?:deluxe|expanded|anniversary|bonus|remaster(?:ed)?|"
    r"special|international|video)\b[^)\]]*[\])]?\s*$",
    re.IGNORECASE,
)
LABEL_NAMES = (
    "Shishigang Records",
    "TanGRecords",
    "Stars Music Chile",
    "Grey Music Family",
    "Dystopic",
    "Spiff TV",
    "FIM Records",
    "La M Records",
    "Bdp Music",
    "f*ck lyrics",
    "CMG The Label",
    "4jay Archive",
)


@dataclass(frozen=True, slots=True)
class Credit:
    name: str
    role: str
    key: str


@dataclass(frozen=True, slots=True)
class Listen:
    index: int
    local_time: datetime | None
    utc_time: datetime | None
    raw_artist: str
    raw_album: str
    raw_title: str
    title: str
    album: str
    credits: tuple[Credit, ...]

    @property
    def artist_keys(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                {
                    credit.key
                    for credit in self.credits
                    if credit.role != "producer"
                }
            )
        )

    @property
    def primary_keys(self) -> tuple[str, ...]:
        return tuple(
            sorted({credit.key for credit in self.credits if credit.role == "primary"})
        )

    @property
    def role_key(self) -> tuple[tuple[str, str], ...]:
        return tuple(
            sorted(
                (credit.key, credit.role)
                for credit in self.credits
                if credit.role != "producer"
            )
        )


def _fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", unicodedata.normalize("NFC", value))
    folded = "".join(
        character.casefold()
        for character in decomposed
        if unicodedata.category(character)[0] in {"L", "N"}
    )
    if folded:
        return folded
    # Punctuation-only names must remain distinct instead of collapsing to "".
    return "raw:" + " ".join(value.casefold().split())


def _exact_name_key(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def _title_key(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def _parse_datetime(value: str) -> datetime | None:
    if not value.strip():
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _parse_credits(value: str) -> tuple[Credit, ...] | None:
    try:
        decoded = json.loads(value)
    except json.JSONDecodeError:
        return None
    if not isinstance(decoded, list):
        return None
    credits: list[Credit] = []
    for row in decoded:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("name"), str)
            or not row["name"].strip()
            or not isinstance(row.get("role"), str)
            or not row["role"].strip()
        ):
            return None
        name = row["name"].strip()
        credits.append(Credit(name, row["role"].strip().casefold(), _fold(name)))
    return tuple(credits)


def _load_listens(
    csv_path: Path,
) -> tuple[list[Listen], dict[str, Any]]:
    listens: list[Listen] = []
    missing = Counter()
    invalid_artist_json = 0
    invalid_timestamps = 0
    release_type_available = False
    source_available = False
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"El CSV está vacío: {csv_path}")
        release_type_available = "release_type" in reader.fieldnames
        source_available = any(
            field in reader.fieldnames for field in ("source", "fuente", "data_source")
        )
        missing_headers = [field for field in REQUIRED_FIELDS if field not in reader.fieldnames]
        if missing_headers:
            raise ValueError(
                "Faltan columnas requeridas: " + ", ".join(missing_headers)
            )
        for index, row in enumerate(reader, 1):
            for field in REQUIRED_FIELDS:
                if not (row.get(field) or "").strip():
                    missing[field] += 1
            credits = _parse_credits(row.get("artistas_normalizados") or "")
            if credits is None:
                invalid_artist_json += 1
                credits = ()
            local_time = _parse_datetime(row.get("fecha_hora_local") or "")
            utc_time = _parse_datetime(row.get("fecha_hora_utc") or "")
            if local_time is None or utc_time is None:
                invalid_timestamps += 1
            listens.append(
                Listen(
                    index=index,
                    local_time=local_time,
                    utc_time=utc_time,
                    raw_artist=row.get("artista_original") or "",
                    raw_album=row.get("album_original") or "",
                    raw_title=row.get("cancion_original") or "",
                    title=row.get("titulo_normalizado") or "",
                    album=row.get("album_normalizado") or "",
                    credits=credits,
                )
            )

    local_times = [listen.local_time for listen in listens if listen.local_time]
    profile = {
        "rows": len(listens),
        "date_min_local": min(local_times).isoformat() if local_times else None,
        "date_max_local": max(local_times).isoformat() if local_times else None,
        "missing_values": dict(sorted(missing.items())),
        "invalid_artist_json_rows": invalid_artist_json,
        "invalid_timestamp_rows": invalid_timestamps,
        "rows_without_credits": sum(not listen.credits for listen in listens),
        "distinct_normalized_artists": len(
            {
                credit.name
                for listen in listens
                for credit in listen.credits
                if credit.role != "producer"
            }
        ),
        "release_type_field_available": release_type_available,
        "source_field_available": source_available,
    }
    return listens, profile


def _read_never_merge(path: Path) -> set[tuple[str, str]]:
    if not path.exists():
        return set()
    pairs: set[tuple[str, str]] = set()
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"artist_a", "artist_b"}
        if reader.fieldnames is None or not required.issubset(reader.fieldnames):
            raise ValueError(
                f"{path} debe incluir las columnas artist_a y artist_b."
            )
        for row in reader:
            left = _fold((row.get("artist_a") or "").strip())
            right = _fold((row.get("artist_b") or "").strip())
            if left and right:
                pairs.add(tuple(sorted((left, right))))
    return pairs


def _read_never_merge_song_pairs(
    path: Path,
) -> tuple[set[tuple[str, tuple[str, ...], tuple[str, ...]]], list[dict[str, str]]]:
    if not path.exists():
        return set(), []
    decisions = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(decisions, list):
        raise TypeError("El registro de decisiones debe ser una lista.")
    pairs: set[tuple[str, tuple[str, ...], tuple[str, ...]]] = set()
    rows = []
    for decision in decisions:
        if not isinstance(decision, dict) or decision.get("tipo") != "no_unir_cancion":
            continue
        decision_rule = decision.get("regla", {})
        if not isinstance(decision_rule, dict):
            raise TypeError("Una decisión no_unir_cancion requiere un objeto regla.")
        rule = decision_rule.get("never_merge_track")
        if not isinstance(rule, dict) or not isinstance(rule.get("artist_sets"), list):
            raise TypeError("Una decisión no_unir_cancion tiene una regla inválida.")
        artist_sets = rule["artist_sets"]
        if len(artist_sets) != 2 or not all(
            isinstance(artist_set, list)
            and all(isinstance(name, str) and name.strip() for name in artist_set)
            for artist_set in artist_sets
        ):
            raise ValueError("Una decisión no_unir_cancion requiere dos listas de artistas.")
        left, right = (
            tuple(sorted({_fold(name) for name in artist_set}))
            for artist_set in artist_sets
        )
        title = rule.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Una decisión no_unir_cancion requiere un título.")
        title_key = _title_key(title)
        pairs.add((title_key, *sorted((left, right))))
        rows.append(
            {
                "title": title,
                "artist_set_a": " | ".join(artist_sets[0]),
                "artist_set_b": " | ".join(artist_sets[1]),
                "decision": str(decision.get("decision", "no_unir")),
                "reason": str(decision.get("nota", "")),
            }
        )
    return pairs, rows


def _write_csv(
    path: Path,
    fieldnames: tuple[str, ...],
    rows: Iterable[dict[str, Any]],
) -> int:
    count = 0
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
            count += 1
    return count


def _credits_display(listen: Listen) -> str:
    return " | ".join(
        f"{credit.name} ({credit.role})" for credit in listen.credits
    )


def _find_root(parents: list[int], index: int) -> int:
    while parents[index] != index:
        parents[index] = parents[parents[index]]
        index = parents[index]
    return index


def _split_song_rows(
    listens: list[Listen],
    never_merge_songs: set[tuple[str, tuple[str, ...], tuple[str, ...]]],
) -> list[dict[str, Any]]:
    by_title: dict[str, dict[tuple[str, ...], dict[str, Any]]] = defaultdict(dict)
    for listen in listens:
        if not listen.title or not listen.artist_keys:
            continue
        variants = by_title[_title_key(listen.title)]
        variant = variants.setdefault(
            listen.artist_keys,
            {
                "plays": 0,
                "titles": Counter(),
                "credits": Counter(),
                "artist_names": {},
                "examples": set(),
            },
        )
        variant["plays"] += 1
        variant["titles"][listen.title] += 1
        variant["credits"][_credits_display(listen)] += 1
        for credit in listen.credits:
            if credit.role != "producer":
                variant["artist_names"].setdefault(credit.key, credit.name)
        if len(variant["examples"]) < 5:
            played_on = listen.local_time.date().isoformat() if listen.local_time else ""
            variant["examples"].add(
                f"{listen.raw_artist} — {listen.raw_title} — {played_on}"
            )

    rows: list[dict[str, Any]] = []
    for title_key, variants in by_title.items():
        keys = list(variants)
        parents = list(range(len(keys)))

        for left in range(len(keys)):
            for right in range(left + 1, len(keys)):
                song_pair = (title_key, *sorted((keys[left], keys[right])))
                if (
                    set(keys[left]).intersection(keys[right])
                    and song_pair not in never_merge_songs
                ):
                    root_left = _find_root(parents, left)
                    root_right = _find_root(parents, right)
                    parents[root_right] = root_left

        components: dict[int, list[tuple[str, ...]]] = defaultdict(list)
        for index, key in enumerate(keys):
            components[_find_root(parents, index)].append(key)
        for component_number, component in enumerate(components.values(), 1):
            if len(component) < 2:
                continue
            component_id = f"{title_key}:{component_number}"
            total_plays = sum(variants[key]["plays"] for key in component)
            titles = Counter()
            for key in component:
                titles.update(variants[key]["titles"])
            display_title = titles.most_common(1)[0][0]
            for key in sorted(component):
                variant = variants[key]
                rows.append(
                    {
                        "song_key": title_key,
                        "component_id": component_id,
                        "title": display_title,
                        "title_variants": " | ".join(
                            title for title, _ in variant["titles"].most_common()
                        ),
                        "artists": " | ".join(
                            variant["artist_names"][artist_key]
                            for artist_key in key
                            if artist_key in variant["artist_names"]
                        ),
                        "credit_role_variants": " || ".join(
                            f"{credits} ({plays})"
                            for credits, plays in variant["credits"].most_common()
                        ),
                        "artist_keys": " | ".join(key),
                        "plays": variant["plays"],
                        "song_plays": total_plays,
                        "examples": " || ".join(sorted(variant["examples"])),
                    }
                )
    return sorted(rows, key=lambda row: (-row["song_plays"], row["title"].casefold()))


def _role_rows(
    listens: list[Listen],
) -> list[dict[str, Any]]:
    groups: dict[
        tuple[str, tuple[str, ...]],
        dict[tuple[tuple[str, str], ...], dict[str, Any]],
    ] = defaultdict(dict)
    for listen in listens:
        if not listen.title or not listen.artist_keys:
            continue
        variants = groups[(_title_key(listen.title), listen.artist_keys)]
        variant = variants.setdefault(
            listen.role_key,
            {"plays": 0, "titles": Counter(), "credits": Counter()},
        )
        variant["plays"] += 1
        variant["titles"][listen.title] += 1
        variant["credits"][_credits_display(listen)] += 1
    rows = []
    for (song_key, artist_keys), variants in groups.items():
        if len(variants) < 2:
            continue
        total_plays = sum(variant["plays"] for variant in variants.values())
        title_counts = Counter()
        for variant in variants.values():
            title_counts.update(variant["titles"])
        for variant in variants.values():
            rows.append(
                {
                    "song_key": song_key,
                    "artist_keys": " | ".join(artist_keys),
                    "title": title_counts.most_common(1)[0][0],
                    "credits": " | ".join(
                        name for name, _ in variant["credits"].most_common()
                    ),
                    "plays": variant["plays"],
                    "song_plays": total_plays,
                }
            )
    return sorted(rows, key=lambda row: (-row["song_plays"], row["title"].casefold()))


def _title_variant_rows(
    listens: list[Listen],
) -> list[dict[str, Any]]:
    groups: dict[
        tuple[str, tuple[str, ...]], dict[str, Any]
    ] = defaultdict(lambda: {"plays": 0, "titles": Counter()})
    for listen in listens:
        if not listen.title:
            continue
        key = (_fold(listen.title), listen.artist_keys)
        groups[key]["plays"] += 1
        groups[key]["titles"][listen.title] += 1
    rows: list[dict[str, Any]] = []
    for (folded_title, artist_keys), group in groups.items():
        variants = group["titles"]
        casefolded_variants = {
            " ".join(unicodedata.normalize("NFC", title).casefold().split())
            for title in variants
        }
        if len(casefolded_variants) < 2:
            continue
        for title, plays in variants.most_common():
            rows.append(
                {
                    "folded_title": folded_title,
                    "artist_keys": " | ".join(artist_keys),
                    "title": title,
                    "plays": plays,
                    "group_plays": group["plays"],
                }
            )
    return sorted(rows, key=lambda row: (-row["group_plays"], row["title"].casefold()))


def _alias_rows(
    listens: list[Listen],
    never_merge: set[tuple[str, str]],
) -> list[dict[str, Any]]:
    play_counts: Counter[str] = Counter()
    names: dict[str, str] = {}
    examples: dict[str, set[str]] = defaultdict(set)
    coexisting: set[tuple[str, str]] = set()
    for listen in listens:
        keys = set()
        for credit in listen.credits:
            if credit.role == "producer":
                continue
            exact_key = _exact_name_key(credit.name)
            play_counts[exact_key] += 1
            names.setdefault(exact_key, credit.name)
            if len(examples[exact_key]) < 4 and listen.title:
                examples[exact_key].add(listen.title)
            keys.add(exact_key)
        ordered = sorted(keys)
        for index, left in enumerate(ordered):
            for right in ordered[index + 1 :]:
                coexisting.add((left, right))

    folded_names = {key: _fold(names[key]) for key in play_counts}
    keys = sorted(
        play_counts,
        key=lambda key: (len(folded_names[key]), folded_names[key], key),
    )
    rows: list[dict[str, Any]] = []
    for index, left in enumerate(keys):
        left_folded = folded_names[left]
        for right_index in range(index + 1, len(keys)):
            right = keys[right_index]
            right_folded = folded_names[right]
            if (
                2 * len(left_folded) / (len(left_folded) + len(right_folded))
                < 0.86
            ):
                break
            exact_pair = tuple(sorted((left, right)))
            folded_pair = tuple(sorted((left_folded, right_folded)))
            if exact_pair in coexisting or folded_pair in never_merge:
                continue
            similarity = SequenceMatcher(None, left_folded, right_folded).ratio()
            if similarity < 0.86:
                continue
            left_plays, right_plays = play_counts[left], play_counts[right]
            if min(left_plays, right_plays) == 0:
                continue
            ratio = max(left_plays, right_plays) / min(left_plays, right_plays)
            if ratio < 5:
                continue
            rows.append(
                {
                    "artist_a": names[left],
                    "artist_a_plays": left_plays,
                    "artist_a_examples": " | ".join(sorted(examples[left])),
                    "artist_b": names[right],
                    "artist_b_plays": right_plays,
                    "artist_b_examples": " | ".join(sorted(examples[right])),
                    "similarity": round(similarity, 4),
                    "plays_ratio": round(ratio, 2),
                    "excluded_if_coexisting": "yes",
                }
            )
    return sorted(
        rows,
        key=lambda row: (
            -row["similarity"],
            -max(row["artist_a_plays"], row["artist_b_plays"]),
        ),
    )


def _unextracted_rows(
    listens: list[Listen],
) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    known_artist_keys = {
        credit.key
        for listen in listens
        for credit in listen.credits
        if credit.role != "producer"
    }
    for listen in listens:
        feature = False
        for match in FEATURE_PATTERN.finditer(listen.title):
            if match.start() == 0:
                continue
            target = match.group("name").strip()
            if PRODUCER_PATTERN.match(target):
                continue
            marker = match.group("marker").casefold().rstrip(".")
            suffix = listen.title[match.start() :].strip()
            parenthetical = (
                listen.title[: match.start()].rstrip().endswith(("(", "["))
                and suffix.endswith((")", "]"))
            )
            explicit_marker = marker in {"feat", "ft", "featuring"}
            target_key = _fold(target)
            known_target = any(
                len(artist_key) >= 4 and artist_key in target_key
                for artist_key in known_artist_keys
            )
            if explicit_marker or parenthetical or known_target:
                feature = True
                break
        producer = bool(
            (producer_match := PRODUCER_PATTERN.search(listen.title))
            and producer_match.start() > 0
        )
        if not (feature or producer):
            continue
        key = (listen.title, listen.raw_artist)
        group = groups.setdefault(
            key,
            {
                "title": listen.title,
                "raw_artist": listen.raw_artist,
                "plays": 0,
                "has_featuring_marker": feature,
                "has_producer_marker": producer,
            },
        )
        group["plays"] += 1
    return sorted(groups.values(), key=lambda row: (-row["plays"], row["title"].casefold()))


def _prefix_rows(listens: list[Listen]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], int] = Counter()
    for listen in listens:
        match = PREFIX_PATTERN.match(listen.title)
        if not match:
            continue
        prefix = _fold(match.group(1))
        if prefix in listen.primary_keys:
            groups[(listen.title, match.group(1))] += 1
    return [
        {"title": title, "artist_prefix": artist, "plays": plays}
        for (title, artist), plays in sorted(
            groups.items(), key=lambda item: (-item[1], item[0][0].casefold())
        )
    ]


def _album_reports(
    listens: list[Listen],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    empty_count = 0
    empty_single_like = 0
    ep_counts: Counter[str] = Counter()
    editions: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    songs: dict[tuple[str, tuple[str, ...]], Counter[str]] = defaultdict(Counter)
    for listen in listens:
        if not listen.album:
            empty_count += 1
            if listen.title and _fold(listen.title) == _fold(listen.raw_title):
                empty_single_like += 1
            continue
        if EP_PATTERN.search(listen.album):
            ep_counts[listen.album] += 1
        base = EDITION_PATTERN.sub("", listen.album).strip(" -–—:()[]")
        base_key = _fold(base)
        if base_key:
            main_artist = listen.primary_keys[0] if listen.primary_keys else ""
            editions[(main_artist, base_key)][listen.album] += 1
        if listen.title:
            songs[(_title_key(listen.title), listen.artist_keys)][listen.album] += 1

    album_overview = [
        {"metric": "empty_album_plays", "value": empty_count},
        {"metric": "empty_album_single_like_plays", "value": empty_single_like},
        {"metric": "ep_suffix_plays", "value": sum(ep_counts.values())},
        {"metric": "distinct_ep_albums", "value": len(ep_counts)},
    ]
    ep_rows = [
        {"album": album, "plays": plays}
        for album, plays in sorted(
            ep_counts.items(), key=lambda item: (-item[1], item[0].casefold())
        )
    ]
    edition_rows = []
    for (artist_key, base_key), variants in editions.items():
        if len(variants) < 2:
            continue
        for album, plays in variants.most_common():
            edition_rows.append(
                {
                    "artist_key": artist_key,
                    "album_base_key": base_key,
                    "album": album,
                    "plays": plays,
                    "group_plays": sum(variants.values()),
                }
            )
    edition_rows.sort(key=lambda row: (-row["group_plays"], row["album"].casefold()))
    song_album_rows = []
    for (title_key, artist_keys), albums in songs.items():
        if len(albums) < 2:
            continue
        for album, plays in albums.most_common():
            song_album_rows.append(
                {
                    "title_key": title_key,
                    "artist_keys": " | ".join(artist_keys),
                    "album": album,
                    "plays": plays,
                    "group_plays": sum(albums.values()),
                }
            )
    song_album_rows.sort(
        key=lambda row: (-row["group_plays"], row["title_key"])
    )
    return album_overview + [
        {"metric": "edition_groups", "value": len(edition_rows) and len({(row["artist_key"], row["album_base_key"]) for row in edition_rows})},
        {"metric": "edition_plays", "value": sum(row["plays"] for row in edition_rows)},
        {"metric": "songs_with_multiple_albums", "value": len({(row["title_key"], row["artist_keys"]) for row in song_album_rows})},
    ], ep_rows, edition_rows + song_album_rows


def _duo_rows(listens: list[Listen]) -> list[dict[str, Any]]:
    artist_total: Counter[str] = Counter()
    solo: Counter[str] = Counter()
    partners: dict[str, Counter[str]] = defaultdict(Counter)
    artist_names: dict[str, str] = {}
    for listen in listens:
        primary = set(listen.primary_keys)
        all_artists = set(listen.artist_keys)
        for credit in listen.credits:
            if credit.role == "primary":
                artist_names.setdefault(credit.key, credit.name)
        for artist in primary:
            artist_total[artist] += 1
            if len(all_artists) == 1:
                solo[artist] += 1
            for partner in all_artists - {artist}:
                partners[artist][partner] += 1

    rows = []
    for artist, plays in artist_total.items():
        if plays < 15 or solo[artist] > 0 or not partners[artist]:
            continue
        partner, partner_plays = partners[artist].most_common(1)[0]
        ratio = partner_plays / plays
        if ratio < 0.8:
            continue
        rows.append(
            {
                "artist": artist_names.get(artist, artist),
                "plays": plays,
                "partner": artist_names.get(partner, partner),
                "plays_with_partner": partner_plays,
                "partner_ratio": round(ratio, 4),
                "solo_plays": solo[artist],
            }
        )
    return sorted(rows, key=lambda row: (-row["plays"], row["artist"].casefold()))


def _label_rows(listens: list[Listen]) -> list[dict[str, Any]]:
    known = {_fold(label): label for label in LABEL_NAMES}
    counts: Counter[str] = Counter()
    for listen in listens:
        for artist in set(listen.artist_keys):
            if artist in known:
                counts[artist] += 1
    return [
        {"name": known[key], "plays": count}
        for key, count in sorted(counts.items(), key=lambda item: (-item[1], known[item[0]].casefold()))
    ]


def _duplicate_rows(
    listens: list[Listen],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    by_second: dict[str, list[Listen]] = defaultdict(list)
    by_title: dict[str, list[Listen]] = defaultdict(list)
    for listen in listens:
        if listen.local_time:
            by_second[listen.local_time.replace(microsecond=0).isoformat()].append(listen)
        if listen.title:
            by_title[_fold(listen.title)].append(listen)

    same_second: list[dict[str, Any]] = []
    for timestamp, group in by_second.items():
        if len(group) < 2:
            continue
        matching: set[int] = set()
        for index, left in enumerate(group):
            for right in group[index + 1 :]:
                same_title = (
                    _fold(left.title) == _fold(right.title)
                    or _fold(left.raw_title) == _fold(right.raw_title)
                )
                share_artist = bool(set(left.artist_keys).intersection(right.artist_keys))
                if same_title and share_artist:
                    matching.update((left.index, right.index))
        for listen in group:
            if listen.index not in matching:
                continue
            same_second.append(
                {
                    "local_timestamp": timestamp,
                    "raw_artist": listen.raw_artist,
                    "raw_title": listen.raw_title,
                    "normalized_title": listen.title,
                    "normalized_credits": _credits_display(listen),
                    "source": "not available in export",
                    "timestamp_records": len(matching),
                }
            )

    close: list[dict[str, Any]] = []
    seen_pairs: set[tuple[int, int]] = set()
    for title_key, group in by_title.items():
        ordered = sorted(
            (listen for listen in group if listen.utc_time),
            key=lambda listen: (
                _as_utc(listen.utc_time).timestamp(),
                listen.index,
            ),
        )
        for left_index, left in enumerate(ordered):
            left_time = _as_utc(left.utc_time)
            for right in ordered[left_index + 1 :]:
                right_time = _as_utc(right.utc_time)
                seconds = (right_time - left_time).total_seconds()
                if seconds > 2:
                    break
                if seconds < 0 or not set(left.artist_keys).intersection(right.artist_keys):
                    continue
                pair = (min(left.index, right.index), max(left.index, right.index))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                close.append(
                    {
                        "title_key": title_key,
                        "left_utc": left.utc_time.isoformat(),
                        "right_utc": right.utc_time.isoformat(),
                        "seconds_between": round(seconds, 3),
                        "left_title": left.raw_title,
                        "left_credits": _credits_display(left),
                        "right_title": right.raw_title,
                        "right_credits": _credits_display(right),
                        "source": "not available in export",
                    }
                )
    close.sort(key=lambda row: (row["left_utc"], row["title_key"]))
    return same_second, close


def _as_utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.min.replace(tzinfo=UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _metrics(
    profile: dict[str, Any],
    alias_rows: list[dict[str, Any]],
    split_rows: list[dict[str, Any]],
    role_rows: list[dict[str, Any]],
    title_rows: list[dict[str, Any]],
    feature_rows: list[dict[str, Any]],
    prefix_rows: list[dict[str, Any]],
    ep_rows: list[dict[str, Any]],
    album_rows: list[dict[str, Any]],
    duo_rows: list[dict[str, Any]],
    label_rows: list[dict[str, Any]],
    exact_duplicates: list[dict[str, Any]],
    close_duplicates: list[dict[str, Any]],
    never_merge_song_pairs: int,
) -> dict[str, int]:
    return {
        "rows": int(profile["rows"]),
        "invalid_artist_json_rows": int(profile["invalid_artist_json_rows"]),
        "invalid_timestamp_rows": int(profile["invalid_timestamp_rows"]),
        "release_type_field_available": int(profile["release_type_field_available"]),
        "distinct_normalized_artists": int(profile["distinct_normalized_artists"]),
        "alias_candidates": len(alias_rows),
        "reviewed_no_merge_song_pairs": never_merge_song_pairs,
        "split_song_groups": len({row["component_id"] for row in split_rows}),
        "split_song_plays": sum(
            max(
                row["song_plays"]
                for row in split_rows
                if row["component_id"] == component_id
            )
            for component_id in {row["component_id"] for row in split_rows}
        ),
        "inconsistent_role_groups": len(
            {(row["song_key"], row["artist_keys"]) for row in role_rows}
        ),
        "inconsistent_role_plays": sum(
            max(
                row["song_plays"]
                for row in role_rows
                if (row["song_key"], row["artist_keys"]) == key
            )
            for key in {(row["song_key"], row["artist_keys"]) for row in role_rows}
        ),
        "accent_punctuation_variant_groups": len(
            {(row["folded_title"], row["artist_keys"]) for row in title_rows}
        ),
        "unextracted_featuring_titles": len(
            {row["title"] for row in feature_rows if row["has_featuring_marker"]}
        ),
        "unextracted_featuring_plays": sum(
            row["plays"] for row in feature_rows if row["has_featuring_marker"]
        ),
        "unextracted_producer_titles": len(
            {row["title"] for row in feature_rows if row["has_producer_marker"]}
        ),
        "unextracted_producer_plays": sum(
            row["plays"] for row in feature_rows if row["has_producer_marker"]
        ),
        "artist_title_prefix_titles": len({row["title"] for row in prefix_rows}),
        "artist_title_prefix_plays": sum(row["plays"] for row in prefix_rows),
        "empty_album_plays": profile.get("empty_album_plays", 0),
        "ep_suffix_plays": sum(row["plays"] for row in ep_rows),
        "edition_groups": len({(row["artist_key"], row["album_base_key"]) for row in album_rows if "artist_key" in row}),
        "edition_plays": sum(row["plays"] for row in album_rows if "artist_key" in row),
        "suspicious_duos": len(duo_rows),
        "label_candidates": len(label_rows),
        "same_second_duplicate_rows": len(exact_duplicates),
        "close_duplicate_pairs": len(close_duplicates),
    }


def _compare_baseline(
    metrics: dict[str, int], baseline: dict[str, Any]
) -> list[dict[str, Any]]:
    baseline_metrics = baseline.get("metrics")
    if not isinstance(baseline_metrics, dict):
        raise TypeError("El baseline debe incluir un objeto metrics.")
    regressions = []
    for metric in ("invalid_artist_json_rows", "invalid_timestamp_rows", "accent_punctuation_variant_groups"):
        previous = baseline_metrics.get(metric)
        current = metrics[metric]
        if isinstance(previous, int) and current > previous:
            regressions.append(
                {"metric": metric, "before": previous, "after": current}
            )
    return regressions


def audit(
    input_path: Path,
    reports_dir: Path,
    never_merge_path: Path = NEVER_MERGE_FILE,
    baseline_path: Path | None = None,
    save_baseline_path: Path | None = None,
    decisions_path: Path = DEFAULT_DECISIONS,
) -> dict[str, Any]:
    listens, profile = _load_listens(input_path)
    never_merge = _read_never_merge(never_merge_path)
    never_merge_songs, no_merge_song_rows = _read_never_merge_song_pairs(decisions_path)
    aliases = _alias_rows(listens, never_merge)
    splits = _split_song_rows(listens, never_merge_songs)
    roles = _role_rows(listens)
    title_variants = _title_variant_rows(listens)
    feature_rows = _unextracted_rows(listens)
    prefixes = _prefix_rows(listens)
    album_overview, ep_rows, album_rows = _album_reports(listens)
    album_overview.append(
        {
            "metric": "release_type_field_available",
            "value": int(profile["release_type_field_available"]),
        }
    )
    duos = _duo_rows(listens)
    labels = _label_rows(listens)
    exact_duplicates, close_duplicates = _duplicate_rows(listens)
    profile["empty_album_plays"] = sum(not listen.album for listen in listens)
    metrics = _metrics(
        profile,
        aliases,
        splits,
        roles,
        title_variants,
        feature_rows,
        prefixes,
        ep_rows,
        album_rows,
        duos,
        labels,
        exact_duplicates,
        close_duplicates,
        len(no_merge_song_rows),
    )

    reports_dir.mkdir(parents=True, exist_ok=True)
    report_counts = {
        "perfil.csv": _write_csv(
            reports_dir / "perfil.csv",
            ("metric", "value"),
            [
                {"metric": "rows", "value": profile["rows"]},
                {"metric": "date_min_local", "value": profile["date_min_local"] or ""},
                {"metric": "date_max_local", "value": profile["date_max_local"] or ""},
                {"metric": "invalid_artist_json_rows", "value": profile["invalid_artist_json_rows"]},
                {"metric": "invalid_timestamp_rows", "value": profile["invalid_timestamp_rows"]},
                {"metric": "rows_without_credits", "value": profile["rows_without_credits"]},
                {"metric": "distinct_normalized_artists", "value": profile["distinct_normalized_artists"]},
                {"metric": "release_type_field_available", "value": int(profile["release_type_field_available"])},
                {"metric": "source_field_available", "value": int(profile["source_field_available"])},
                *(
                    {"metric": f"missing:{field}", "value": count}
                    for field, count in profile["missing_values"].items()
                ),
            ],
        ),
        "alias_candidatos.csv": _write_csv(
            reports_dir / "alias_candidatos.csv",
            ("artist_a", "artist_a_plays", "artist_a_examples", "artist_b", "artist_b_plays", "artist_b_examples", "similarity", "plays_ratio", "excluded_if_coexisting"),
            aliases,
        ),
        "canciones_partidas.csv": _write_csv(
            reports_dir / "canciones_partidas.csv",
            ("song_key", "component_id", "title", "title_variants", "artists", "credit_role_variants", "artist_keys", "plays", "song_plays", "examples"),
            splits,
        ),
        "canciones_no_unir.csv": _write_csv(
            reports_dir / "canciones_no_unir.csv",
            ("title", "artist_set_a", "artist_set_b", "decision", "reason"),
            no_merge_song_rows,
        ),
        "roles_inconsistentes.csv": _write_csv(
            reports_dir / "roles_inconsistentes.csv",
            ("song_key", "artist_keys", "title", "credits", "plays", "song_plays"),
            roles,
        ),
        "variantes_titulo.csv": _write_csv(
            reports_dir / "variantes_titulo.csv",
            ("folded_title", "artist_keys", "title", "plays", "group_plays"),
            title_variants,
        ),
        "featurings_productores_sin_extraer.csv": _write_csv(
            reports_dir / "featurings_productores_sin_extraer.csv",
            ("title", "raw_artist", "plays", "has_featuring_marker", "has_producer_marker"),
            feature_rows,
        ),
        "prefijos_artista.csv": _write_csv(
            reports_dir / "prefijos_artista.csv",
            ("title", "artist_prefix", "plays"),
            prefixes,
        ),
        "albumes.csv": _write_csv(
            reports_dir / "albumes.csv",
            ("metric", "value"),
            album_overview,
        ),
        "albumes_ep.csv": _write_csv(
            reports_dir / "albumes_ep.csv",
            ("album", "plays"),
            ep_rows,
        ),
        "ediciones_album.csv": _write_csv(
            reports_dir / "ediciones_album.csv",
            ("artist_key", "album_base_key", "album", "plays", "group_plays"),
            [row for row in album_rows if "artist_key" in row],
        ),
        "albumes_por_cancion.csv": _write_csv(
            reports_dir / "albumes_por_cancion.csv",
            ("title_key", "artist_keys", "album", "plays", "group_plays"),
            [row for row in album_rows if "title_key" in row],
        ),
        "duos_sospechosos.csv": _write_csv(
            reports_dir / "duos_sospechosos.csv",
            ("artist", "plays", "partner", "plays_with_partner", "partner_ratio", "solo_plays"),
            duos,
        ),
        "sellos_candidatos.csv": _write_csv(
            reports_dir / "sellos_candidatos.csv",
            ("name", "plays"),
            labels,
        ),
        "duplicados_mismo_segundo.csv": _write_csv(
            reports_dir / "duplicados_mismo_segundo.csv",
            ("local_timestamp", "raw_artist", "raw_title", "normalized_title", "normalized_credits", "source", "timestamp_records"),
            exact_duplicates,
        ),
        "duplicados_cercanos.csv": _write_csv(
            reports_dir / "duplicados_cercanos.csv",
            ("title_key", "left_utc", "right_utc", "seconds_between", "left_title", "left_credits", "right_title", "right_credits", "source"),
            close_duplicates,
        ),
    }

    regressions: list[dict[str, Any]] = []
    if baseline_path is not None and baseline_path.exists():
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        regressions = _compare_baseline(metrics, baseline)
    summary = {
        "input": str(input_path),
        "profile": profile,
        "metrics": metrics,
        "reports": report_counts,
        "baseline": str(baseline_path) if baseline_path and baseline_path.exists() else None,
        "regressions": regressions,
        "duplicate_source_limitation": (
            "El CSV incluye una fuente; los candidatos temporales deben revisarse."
            if profile["source_field_available"]
            else "El CSV no incluye identificador de fuente; los candidatos temporales "
            "no prueban que dos escuchas procedan de fuentes distintas."
        ),
    }
    (reports_dir / "data_audit_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    if save_baseline_path is not None:
        save_baseline_path.parent.mkdir(parents=True, exist_ok=True)
        save_baseline_path.write_text(
            json.dumps({"metrics": metrics}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return summary


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--reports-dir", type=Path, default=DEFAULT_REPORTS)
    parser.add_argument("--never-merge", type=Path, default=NEVER_MERGE_FILE)
    parser.add_argument("--decisions", type=Path, default=DEFAULT_DECISIONS)
    parser.add_argument(
        "--baseline",
        type=Path,
        default=DEFAULT_BASELINE if DEFAULT_BASELINE.exists() else None,
        help="Compara métricas con este baseline; informa regresiones.",
    )
    parser.add_argument(
        "--save-baseline",
        type=Path,
        help="Guarda explícitamente las métricas actuales como nuevo baseline.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if not args.input.is_file():
        print(f"No existe el CSV de entrada: {args.input}", file=sys.stderr)
        return 2
    if args.baseline is not None and not args.baseline.is_file():
        print(f"No existe el baseline: {args.baseline}", file=sys.stderr)
        return 2
    try:
        summary = audit(
            args.input,
            args.reports_dir,
            args.never_merge,
            args.baseline,
            args.save_baseline,
            args.decisions,
        )
    except (OSError, ValueError, csv.Error) as error:
        print(f"No se pudo completar la auditoría: {error}", file=sys.stderr)
        return 2

    profile = summary["profile"]
    for metric, value in summary["metrics"].items():
        print(f"{metric}: {value}")
    print(
        f"perfil: {profile['rows']} reproducciones; "
        f"{profile['date_min_local']} hasta {profile['date_max_local']}; "
        f"invalid_artist_json_rows={profile['invalid_artist_json_rows']}"
    )
    if summary["baseline"]:
        print(f"baseline: {summary['baseline']}")
    else:
        print("baseline: no configurado; comparación de regresiones omitida")
    if summary["regressions"]:
        for regression in summary["regressions"]:
            print(
                f"REGRESIÓN {regression['metric']}: "
                f"{regression['before']} → {regression['after']}",
                file=sys.stderr,
            )
    print(f"Informes CSV: {args.reports_dir}")
    if args.save_baseline:
        print(f"Baseline guardado: {args.save_baseline}")
    if summary["regressions"]:
        return 1
    if profile["invalid_artist_json_rows"] or profile["invalid_timestamp_rows"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
