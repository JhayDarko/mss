from __future__ import annotations

from pathlib import Path

import pytest

from core.normalize import load_rules, normalize_track

RULES = load_rules(Path(__file__).resolve().parents[1] / "core" / "rules")


@pytest.mark.parametrize(
    ("raw_artist", "raw_title", "expected_title", "expected_artists"),
    [
        (
            "Duki y Khea",
            "Super Gotenks",
            "Super Gotenks",
            [("Duki", "primary", 0), ("Khea", "primary", 1)],
        ),
        (
            "KHEA, Recycled J y Fuego",
            "PIDEMELO",
            "PIDEMELO",
            [
                ("KHEA", "primary", 0),
                ("Recycled J", "primary", 1),
                ("Fuego", "primary", 2),
            ],
        ),
        (
            "Natos y Waor, Recycled J y Hijos de la Ruina",
            "Nosotros",
            "Nosotros",
            [
                ("Natos y Waor", "primary", 0),
                ("Recycled J", "primary", 1),
                ("Hijos de la Ruina", "primary", 2),
            ],
        ),
        (
            "Gloosito",
            "Homenaje (con Baby Pantera)",
            "Homenaje",
            [("Gloosito", "primary", 0), ("Baby Pantera", "featuring", 1)],
        ),
        (
            "Escomar",
            "Fratello mio (con Baby Gang y Simba La Rue)",
            "Fratello mio",
            [
                ("Escomar", "primary", 0),
                ("Baby Gang", "featuring", 1),
                ("Simba La Rue", "featuring", 2),
            ],
        ),
        (
            "Rondodasosa y Nko",
            "MOVIE (con Central Cee)",
            "MOVIE",
            [
                ("Rondodasosa", "primary", 0),
                ("Nko", "primary", 1),
                ("Central Cee", "featuring", 2),
            ],
        ),
        (
            "Goa, Yung Beef y Sar1m",
            "POBRE DIABLA (con prod. antoac)",
            "POBRE DIABLA",
            [
                ("Goa", "primary", 0),
                ("Yung Beef", "featuring", 1),
                ("Sar1m", "featuring", 2),
                ("prod. antoac", "featuring", 3),
            ],
        ),
        (
            "Mda y Prod by Ice G",
            "Mozart",
            "Mozart",
            [("Mda", "primary", 0)],
        ),
        (
            "The Kid LAROI",
            "SLEEP (Official Audio)",
            "SLEEP",
            [("The Kid LAROI", "primary", 0)],
        ),
        (
            "Mda y Yung Naik",
            "QUE /\\/\\AL",
            "QUE /\\/\\AL",
            [("Mda", "primary", 0), ("Yung Naik", "primary", 1)],
        ),
        (
            "Duki Y Neo Pistea",
            "Diabla Soy Tu Fanático",
            "Diabla Soy Tu Fanático",
            [("Duki", "primary", 0), ("Neo Pistea", "primary", 1)],
        ),
        (
            "Freeze Corleone",
            "Desiigner - A COLORS SHOW",
            "Desiigner - A COLORS SHOW",
            [("Freeze Corleone", "primary", 0)],
        ),
        (
            "Future",
            "Life Is Good (con Drake)",
            "Life Is Good",
            [("Future", "primary", 0), ("Drake", "featuring", 1)],
        ),
        (
            "Offset y Future",
            "BROAD DAY",
            "BROAD DAY",
            [("Offset", "primary", 0), ("Future", "primary", 1)],
        ),
    ],
)
def test_required_normalization_cases(
    raw_artist: str,
    raw_title: str,
    expected_title: str,
    expected_artists: list[tuple[str, str, int]],
) -> None:
    album = "SLEEP (Official Audio)" if raw_artist == "The Kid LAROI" else None

    result = normalize_track(raw_artist, album, raw_title, RULES)

    assert result.title == expected_title
    assert result.artists == expected_artists
    assert result.album is None
    if raw_title == "Desiigner - A COLORS SHOW":
        assert result.review_reason
    else:
        assert result.review_reason is None


def test_normalizes_unicode_to_nfc_without_dropping_symbols() -> None:
    result = normalize_track("Cafe\u0301 🎵 y 東京", None, "Cafe\u0301 🎧", RULES)

    assert result.title == "Café 🎧"
    assert result.artists == [
        ("Café 🎵", "primary", 0),
        ("東京", "primary", 1),
    ]


def test_splits_semicolon_separated_artist_credits_and_preserves_known_names() -> None:
    result = normalize_track(
        "Simon & Garfunkel; 21 Savage; Young Nudy", None, "STEPBROTHERS", RULES
    )

    assert result.artists == [
        ("Simon & Garfunkel", "primary", 0),
        ("21 Savage", "primary", 1),
        ("Young Nudy", "primary", 2),
    ]


def test_repairs_replacement_characters_in_el_cartel_title() -> None:
    result = normalize_track("Gloosito", "Rich Til Gone", "El Cartel ��", RULES)

    assert result.title == "El Cartel"
    assert result.album == "Rich Til Gone"
    assert result.artists == [("Gloosito", "primary", 0)]


def test_normalizes_leading_dot_before_oniria_featuring_credit() -> None:
    result = normalize_track(
        "Ysy A",
        "YSYSMO",
        "24/7 6.5 (feat .ONIRIA & JERE KLEIN)",
        RULES,
    )

    assert result.title == "24/7 6.5"
    assert result.artists == [
        ("Ysy A", "primary", 0),
        ("ONIRIA", "featuring", 1),
        ("JERE KLEIN", "featuring", 2),
    ]


def test_keeps_rose_villain_nko_and_guali_as_separate_features() -> None:
    result = normalize_track(
        "Rondodasosa",
        "Trenches Baby",
        "CELL (feat. Nko, Rose Villain & Ghali)",
        RULES,
    )

    assert result.title == "CELL"
    assert result.artists == [
        ("Rondodasosa", "primary", 0),
        ("Nko", "featuring", 1),
        ("Rose Villain", "featuring", 2),
        ("Ghali", "featuring", 3),
    ]


def test_repairs_malformed_cell_rose_nko_credit() -> None:
    result = normalize_track(
        "Rondodasosa",
        "Trenches Baby",
        "CELL (feat. Rose Nko, Villain & Ghali)",
        RULES,
    )

    assert result.title == "CELL"
    assert result.artists == [
        ("Rondodasosa", "primary", 0),
        ("Nko", "featuring", 1),
        ("Rose Villain", "featuring", 2),
        ("Ghali", "featuring", 3),
    ]


def test_removes_title_noise_but_preserves_version_words() -> None:
    result = normalize_track(
        "Artist", None, "Song (Official Music Video) - Remix 4K", RULES
    )

    assert result.title == "Song (Remix)"


@pytest.mark.parametrize(
    ("raw_title", "expected_title"),
    [
        ("Song Remix", "Song (Remix)"),
        ("Song - remix", "Song (Remix)"),
        ("Song rmx", "Song (Remix)"),
        ("Song (RMX)", "Song (Remix)"),
        ("Song (Live) Remix", "Song (Live) [Remix]"),
        ("Song (Radio Edit) - rmx", "Song (Radio Edit) [Remix]"),
        ("Song Remix (Official Audio)", "Song (Remix)"),
        ("Koro-sensei - RMX", "Koro-sensei (Remix)"),
        ("Song", "Song"),
        ("Remix", "Remix"),
    ],
)
def test_normalizes_remix_spelling_and_keeps_version_distinct(
    raw_title: str, expected_title: str
) -> None:
    result = normalize_track("Artist", None, raw_title, RULES)

    assert result.title == expected_title


def test_remix_variants_share_a_title_but_not_the_original_song() -> None:
    from core.normalize import song_fingerprint

    remix = normalize_track("Artist", None, "Song - remix", RULES)
    abbreviated = normalize_track("Artist", None, "Song RMX", RULES)
    original = normalize_track("Artist", None, "Song", RULES)

    assert song_fingerprint(remix) == song_fingerprint(abbreviated)
    assert song_fingerprint(remix) != song_fingerprint(original)


def test_extracts_featuring_after_dash_and_removes_duplicate_credit() -> None:
    result = normalize_track(
        "Future y Drake", None, "Life Is Good - feat. Drake", RULES
    )

    assert result.title == "Life Is Good"
    assert result.artists == [("Future", "primary", 0), ("Drake", "primary", 1)]


def test_album_matching_clean_title_is_null() -> None:
    result = normalize_track(
        "Artist", "Song [Official Audio]", "Song (official audio)", RULES
    )

    assert result.album is None


def test_alias_rule_selects_canonical_artist_name() -> None:
    result = normalize_track("GOA", None, "Song", RULES)

    assert result.artists == [("Goa", "primary", 0)]


@pytest.mark.parametrize(
    ("raw_artist", "canonical_name"),
    [
        ("Leïti Sene", "Leïti"),
        ("LEÏTI", "Leïti"),
        ("Cruz Cafuné", "Cruzzi"),
        ("Cruzzi", "Cruzzi"),
        ("D.Valentino", "D. Valentino"),
        ("D. Valentino", "D. Valentino"),
        ("Abhir Hathi", "Abhir"),
        ("ABHIR", "Abhir"),
    ],
)
def test_rebranded_artist_aliases_use_the_canonical_name(
    raw_artist: str, canonical_name: str
) -> None:
    result = normalize_track(raw_artist, None, "Song", RULES)

    assert result.artists == [(canonical_name, "primary", 0)]


@pytest.mark.parametrize(
    ("raw_artist", "canonical_name"),
    [
        ("Machine Gun Kelly", "MGK"),
        ("mgk", "MGK"),
        ("Cecilio G.", "Cecilio G"),
        ("Cecilio G", "Cecilio G"),
        ("Lil' Wayne", "Lil Wayne"),
        ("Lil’ Wayne", "Lil Wayne"),
        ("Digital Astro", "Astro"),
        ("C.R.O.", "C.R.O"),
        ("Rusher King", "Rusherking"),
        ("Saramalacara", "Saramalacara"),
        ("saramalacara", "Saramalacara"),
        ("YungBeef", "Yung Beef"),
        ("YUNG BEEF", "Yung Beef"),
        ("Old Purp", "OldPurp"),
        ("Oldpurp", "OldPurp"),
        ("luckra", "Luck Ra"),
        ("G. Lesson", "G.Lesson"),
        ("Pi’erre Bourne", "Pi'erre Bourne"),
        ("Tito El Bambino", 'Tito "El Bambino"'),
        ("L1am", "L1am!"),
        ("MR. WORTH", "Mr Worth"),
        ("KHEA - Tema", "KHEA"),
        ("KHEA - Topic", "KHEA"),
    ],
)
def test_normalizes_rebranded_and_topic_artist_names(
    raw_artist: str, canonical_name: str
) -> None:
    result = normalize_track(raw_artist, None, "Song", RULES)

    assert result.artists == [(canonical_name, "primary", 0)]


def test_protects_k_y_b_as_a_single_known_artist() -> None:
    result = normalize_track("Beny Jr, Morad y K y B", None, "Sigue", RULES)

    assert result.artists == [
        ("Beny Jr", "primary", 0),
        ("Morad", "primary", 1),
        ("K y B", "primary", 2),
    ]
    assert result.review_reason is None


def test_protects_takagi_and_ketra_as_one_duo_in_artist_and_featuring_fields() -> None:
    collaboration = normalize_track(
        "Takagi & Ketra, Shiva y ANNA",
        None,
        "EVERYDAY",
        RULES,
    )
    featuring = normalize_track(
        "Artist",
        None,
        "Song (feat. Takagi & Ketra)",
        RULES,
    )

    assert collaboration.artists == [
        ("Takagi & Ketra", "primary", 0),
        ("Shiva", "primary", 1),
        ("ANNA", "primary", 2),
    ]
    assert featuring.artists == [
        ("Artist", "primary", 0),
        ("Takagi & Ketra", "featuring", 1),
    ]


def test_drops_producer_mislabeled_as_a_featuring_in_the_title() -> None:
    result = normalize_track("MDA", None, "Mozart (feat. Prod by Ice G)", RULES)

    assert result.title == "Mozart"
    assert result.artists == [("MDA", "primary", 0)]


def test_removes_youtube_artist_prefix_only_when_it_matches_all_primary_artists() -> (
    None
):
    matching = normalize_track(
        "Duki y Khea",
        None,
        "Duki, Khea - Remember Me (Video Oficial)",
        RULES,
    )
    mismatching = normalize_track(
        "Duki y Khea",
        None,
        "Duki - Remember Me (Video Oficial)",
        RULES,
    )

    assert matching.title == "Remember Me"
    assert mismatching.title == "Duki - Remember Me"


@pytest.mark.parametrize(
    ("raw_title", "expected_title", "expected_artists"),
    [
        (
            "Abhir, AKRIILA - Balasera Santana",
            "Balasera Santana",
            [("Abhir", "primary", 0), ("AKRIILA", "primary", 1)],
        ),
        (
            "Abhir, Ralphie Choo - Baby baby",
            "Baby baby",
            [("Abhir", "primary", 0), ("Ralphie Choo", "primary", 1)],
        ),
        (
            "Abhir, ShakeDaBlock! - Boostamante",
            "Boostamante",
            [("Abhir", "primary", 0), ("ShakeDaBlock!", "primary", 1)],
        ),
        ("ABHIR - Acapulco", "Acapulco", [("Abhir", "primary", 0)]),
        ("Abhir - Hermes", "Hermes", [("Abhir", "primary", 0)]),
    ],
)
def test_extracts_abhir_artist_credits_from_title_prefix(
    raw_title: str,
    expected_title: str,
    expected_artists: list[tuple[str, str, int]],
) -> None:
    result = normalize_track("Abhir Hathi", None, raw_title, RULES)

    assert result.title == expected_title
    assert result.artists == expected_artists
    assert result.review_reason is None


def test_comma_separated_title_credits_match_duki_and_salastakbron() -> None:
    result = normalize_track(
        "Duki",
        None,
        "Duki, Salastakbron - Test Track",
        RULES,
    )

    assert result.title == "Test Track"
    assert result.artists == [
        ("Duki", "primary", 0),
        ("Salastakbron", "primary", 1),
    ]


def test_global_comma_separated_artist_title_prefix_is_extracted() -> None:
    result = normalize_track(
        "Artist One",
        None,
        "Artist One, Artist Two - Track Name",
        RULES,
    )

    assert result.title == "Track Name"
    assert result.artists == [
        ("Artist One", "primary", 0),
        ("Artist Two", "primary", 1),
    ]


def test_global_artist_title_pattern_requires_a_source_credit_match() -> None:
    result = normalize_track(
        "Uploader",
        None,
        "Artist One, Artist Two - Track Name",
        RULES,
    )

    assert result.title == "Artist One, Artist Two - Track Name"
    assert result.artists == [("Uploader", "primary", 0)]
    assert result.review_reason


def test_exact_track_override_uses_title_credits_without_repost_channel_or_emoji() -> None:
    result = normalize_track(
        "N W C",
        None,
        "Rojuu & Sticky M.A - Stos Demonios 💔 || LETRA",
        RULES,
    )

    assert result.title == "Stos Demonios"
    assert result.artists == [
        ("Rojuu", "primary", 0),
        ("Steve Lean", "primary", 1),
        ("Sticky M.A.", "primary", 2),
    ]
    assert result.review_reason is None


def test_stos_demonios_repost_and_original_credits_have_same_track_fingerprint() -> None:
    from core.normalize import song_fingerprint

    repost = normalize_track(
        "N W C",
        None,
        "Rojuu & Sticky M.A - Stos Demonios 💔 || LETRA",
        RULES,
    )
    original_credits = normalize_track(
        "Rojuu, Steve Lean y Sticky M.A.",
        "Starina",
        "Stos Demonios",
        RULES,
    )
    repost_with_variant_artist = normalize_track(
        "Rojuu & Sticky M.A",
        None,
        "Stos Demonios 💔",
        RULES,
    )

    assert repost.title == original_credits.title == "Stos Demonios"
    assert repost.artists == original_credits.artists == [
        ("Rojuu", "primary", 0),
        ("Steve Lean", "primary", 1),
        ("Sticky M.A.", "primary", 2),
    ]
    assert repost_with_variant_artist.title == "Stos Demonios"
    assert repost_with_variant_artist.artists == repost.artists
    assert song_fingerprint(repost) == song_fingerprint(original_credits)
    assert song_fingerprint(repost_with_variant_artist) == song_fingerprint(repost)


@pytest.mark.parametrize(
    ("variants", "expected_title", "expected_artists"),
    [
        (
            [
                ("Central Cee", "Eurovision (con A2 Anti, Ashe 22, Baby Gang y Benny Jr)"),
                (
                    "Central Cee",
                    "Eurovision (feat. Rondodasosa, Baby Gang, A2 Anti, Morad, Beny Jr, Ashe 22 & Freeze corleone)",
                ),
            ],
            "Eurovision",
            [
                ("Central Cee", "primary", 0),
                ("Rondodasosa", "featuring", 1),
                ("Baby Gang", "featuring", 2),
                ("A2 Anti", "featuring", 3),
                ("Morad", "featuring", 4),
                ("Beny Jr", "featuring", 5),
                ("ASHE 22", "featuring", 6),
                ("Freeze Corleone", "featuring", 7),
            ],
        ),
        (
            [
                ("Bhavi, Seven Kayne, Milo j y Tiago PZK", "BESAME REMIX"),
                (
                    "Bhavi, Seven Kayne y Milo j",
                    "BESAME [Remix] (con Tiago PZK, Khea y Neo Pistea)",
                ),
                (
                    "Bhavi",
                    "BESAME (feat. Seven Kayne, Milo j, Tiago PZK, Khea & Neo Pistea) [Remix]",
                ),
            ],
            "BESAME (Remix)",
            [
                ("Bhavi", "primary", 0),
                ("Seven Kayne", "featuring", 1),
                ("Milo j", "featuring", 2),
                ("Tiago PZK", "featuring", 3),
                ("Khea", "featuring", 4),
                ("Neo Pistea", "featuring", 5),
            ],
        ),
        (
            [
                ("oscu y Luck Ra", "Santa (remix)"),
                ("Gsaias", "Santa - Remix (feat. Lau G, Oscu & Luck Ra)"),
            ],
            "Santa (Remix)",
            [
                ("Gsaias", "primary", 0),
                ("Lau G", "featuring", 1),
                ("Oscu", "featuring", 2),
                ("Luck Ra", "featuring", 3),
            ],
        ),
        (
            [
                ("Sticky M.A.", "Diablo (Remix)"),
                ("Sticky M.A.", "Diablo (Remix) (con Yung Beef)"),
                ("Sticky M.A.", "Diablo (feat. Yung Beef) [Remix]"),
            ],
            "Diablo (Remix)",
            [
                ("Sticky M.A.", "primary", 0),
                ("Yung Beef", "featuring", 1),
            ],
        ),
    ],
)
def test_manual_track_overrides_unify_song_variants(
    variants: list[tuple[str, str]],
    expected_title: str,
    expected_artists: list[tuple[str, str, int]],
) -> None:
    from core.normalize import song_fingerprint

    results = [
        normalize_track(raw_artist, None, raw_title, RULES)
        for raw_artist, raw_title in variants
    ]

    assert {result.title for result in results} == {expected_title}
    assert all(result.artists == expected_artists for result in results)
    assert len({song_fingerprint(result) for result in results}) == 1


@pytest.mark.parametrize(
    ("raw_artist", "raw_title", "expected_title", "expected_artists"),
    [
        (
            "Young Cister; Taiko",
            "DEBI LLEVARTE FLORES",
            "DEBÍ LLEVARTE FLORES",
            [("Young Cister", "primary", 0), ("Taiko", "primary", 1)],
        ),
        (
            "MDA y Jay Cas",
            "dirty Diªnª",
            "dirty Diªanª",
            [("MDA", "primary", 0), ("Jay Cas", "primary", 1)],
        ),
        (
            "MDA; Jay Cas",
            "\u200edirty Diªnª",
            "dirty Diªanª",
            [("MDA", "primary", 0), ("Jay Cas", "primary", 1)],
        ),
        (
            "Ill Quentin; Leston; 0-600",
            "pobreniñarica.",
            "pobreniñarica",
            [
                ("ill quentin", "primary", 0),
                ("Leston", "primary", 1),
                ("0-600", "primary", 2),
            ],
        ),
        (
            "D. Valentino; 17Beats",
            "Rosa & Rojo",
            "Rosa&Rojo",
            [("D. Valentino", "primary", 0), ("17Beats", "primary", 1)],
        ),
        (
            "D. Valentino; Sneaky wh",
            "[otra] noche +",
            "(otra) noche +",
            [("D. Valentino", "primary", 0), ("Sneaky wh", "primary", 1)],
        ),
        (
            "Joe Arroyo",
            "LA NOCHE 🌙",
            "LA NOCHE",
            [("Joe Arroyo", "primary", 0)],
        ),
        (
            "3AM; KHEA",
            "Aqui Sigo (Remix)",
            "Aquí Sigo (Remix)",
            [("3am", "primary", 0), ("Khea", "primary", 1)],
        ),
        (
            "Artie 5ive; Rondodasosa",
            "RED & BLUE",
            "RED&BLUE",
            [("Artie 5ive", "primary", 0), ("Rondodasosa", "primary", 1)],
        ),
        (
            "Playboi Carti",
            '"2024"',
            "2024",
            [("Playboi Carti", "primary", 0)],
        ),
        (
            "Yung Beef; Goa; Papi Trujillo; La Zowi; Kiid Favelas; Paul Marmota; Faberoa; Albany",
            "Matame",
            "Mátame",
            [
                ("Yung Beef", "primary", 0),
                ("Goa", "primary", 1),
                ("Papi Trujillo", "primary", 2),
                ("La Zowi", "primary", 3),
                ("Kiid Favelas", "primary", 4),
                ("Paul Marmota", "primary", 5),
                ("Faberoa", "primary", 6),
                ("Albany", "primary", 7),
            ],
        ),
    ],
)
def test_approved_youtube_title_corrections_preserve_credits(
    raw_artist: str,
    raw_title: str,
    expected_title: str,
    expected_artists: list[tuple[str, str, int]],
) -> None:
    result = normalize_track(raw_artist, None, raw_title, RULES)

    assert result.title == expected_title
    assert result.artists == expected_artists


@pytest.mark.parametrize(
    ("raw_artist", "raw_album", "raw_title", "expected_title", "expected_album"),
    [
        (
            "D. Valentino; 17Beats",
            "Rosa&Rojo",
            "Rosa & Rojo",
            "Rosa&Rojo",
            "Rosa&Rojo",
        ),
        (
            "Ill Quentin; Leston; 0-600",
            "pobreniñarica",
            "pobreniñarica.",
            "pobreniñarica",
            "pobreniñarica",
        ),
    ],
)
def test_approved_title_corrections_preserve_same_named_albums(
    raw_artist: str,
    raw_album: str,
    raw_title: str,
    expected_title: str,
    expected_album: str,
) -> None:
    result = normalize_track(raw_artist, raw_album, raw_title, RULES)

    assert result.title == expected_title
    assert result.album == expected_album


def test_baby_jose_override_sets_the_approved_album_and_credits() -> None:
    from core.normalize import song_fingerprint

    accented_title = normalize_track(
        "Diego 900",
        "La Espalda del Sol",
        "Baby José (feat. L'haine & Natalia Lacunza)",
        RULES,
    )
    unaccented_title = normalize_track(
        "Diego 900 y L'haine",
        "Baby Jose",
        "Baby Jose (con Natalia Lacunza)",
        RULES,
    )
    expected_artists = [
        ("Diego 900", "primary", 0),
        ("L'haine", "featuring", 1),
        ("Natalia Lacunza", "featuring", 2),
    ]

    assert accented_title.title == "Baby Jose"
    assert unaccented_title.title == "Baby Jose"
    assert accented_title.album == "La Espalda del Sol"
    assert unaccented_title.album == "La Espalda del Sol"
    assert accented_title.artists == expected_artists
    assert unaccented_title.artists == expected_artists
    assert song_fingerprint(accented_title) == song_fingerprint(unaccented_title)


def test_approved_split_song_proposals_normalize_every_raw_variant() -> None:
    cases = [
        ("La Pantera", "2030", "2030 (feat. Kabasaki)", ["La Pantera", "Kabasaki"], ["primary", "featuring"]),
        ("La Pantera", "2030 (feat. Kabasaki)", "2030 (feat. Kabasaki)", ["La Pantera", "Kabasaki"], ["primary", "featuring"]),
        ("La Pantera y Kabasaki", "2030", "2030 (feat. Kabasaki)", ["La Pantera", "Kabasaki"], ["primary", "featuring"]),
        ("Tory Lanez", "Hurts Me (feat. Trippie Redd & Yoko Gold)", "Hurts Me (feat. Trippie Redd & Yoko Gold)", ["Tory Lanez", "Trippie Redd", "Yoko Gold"], ["primary", "featuring", "featuring"]),
        ("Tory Lanez", "Hurts Me (feat. Trippie Redd)", "Hurts Me (feat. Trippie Redd & Yoko Gold)", ["Tory Lanez", "Trippie Redd", "Yoko Gold"], ["primary", "featuring", "featuring"]),
        ("Tory Lanez", "Hurts Me (feat. Yoko Gold)", "Hurts Me (feat. Trippie Redd & Yoko Gold)", ["Tory Lanez", "Trippie Redd", "Yoko Gold"], ["primary", "featuring", "featuring"]),
        ("Tory Lanez, Trippie Redd y Yoko Gold", "Hurts Me", "Hurts Me (feat. Trippie Redd & Yoko Gold)", ["Tory Lanez", "Trippie Redd", "Yoko Gold"], ["primary", "featuring", "featuring"]),
        ("Ysy A", "ORO Y PLATINO", "Oro y Platino (feat. Club Hats & SPONSOR DIOS)", ["Ysy A", "Club Hats", "SPONSOR DIOS"], ["primary", "featuring", "featuring"]),
        ("Ysy A", "Oro y Platino (feat. Club Hats & SPONSOR DIOS)", "Oro y Platino (feat. Club Hats & SPONSOR DIOS)", ["Ysy A", "Club Hats", "SPONSOR DIOS"], ["primary", "featuring", "featuring"]),
        ("Shiva", "Whip (feat. YOVNGCHIMI & Finesse)", "Whip (feat. YOVNGCHIMI & Finesse)", ["Shiva", "YOVNGCHIMI", "Finesse"], ["primary", "featuring", "featuring"]),
        ("Shiva", "Whip (feat. YOVNGCHIMI)", "Whip (feat. YOVNGCHIMI & Finesse)", ["Shiva", "YOVNGCHIMI", "Finesse"], ["primary", "featuring", "featuring"]),
        ("Shiva y Finesse", "Whip (con YOVNGCHIMI)", "Whip (feat. YOVNGCHIMI & Finesse)", ["Shiva", "YOVNGCHIMI", "Finesse"], ["primary", "featuring", "featuring"]),
        ("Sticky M.A.", "Guts & Griffith (feat. Rojuu)", "Guts & Griffith (feat. Fabianni & I-Ace)", ["Sticky M.A.", "Rojuu", "Fabianni", "I-Ace"], ["primary", "primary", "featuring", "featuring"]),
        ("Sticky M.A. y Rojuu", "Guts & Griffith (con Rojuu, Fabianni y I-Ace)", "Guts & Griffith (feat. Fabianni & I-Ace)", ["Sticky M.A.", "Rojuu", "Fabianni", "I-Ace"], ["primary", "primary", "featuring", "featuring"]),
        ("Sticky M.A.", "Reg", "Reg (feat. Saramalacara)", ["Sticky M.A.", "Saramalacara"], ["primary", "featuring"]),
        ("Sticky M.A.", "Reg (Feat. Saramalacara)", "Reg (feat. Saramalacara)", ["Sticky M.A.", "Saramalacara"], ["primary", "featuring"]),
        ("Kid Yugi", "Ex Angelo", "Ex Angelo (feat. Sfera Ebbasta & Shablo)", ["Kid Yugi", "Sfera Ebbasta", "Shablo"], ["primary", "featuring", "featuring"]),
        ("Kid Yugi", "Ex Angelo (feat. Sfera Ebbasta & Shablo)", "Ex Angelo (feat. Sfera Ebbasta & Shablo)", ["Kid Yugi", "Sfera Ebbasta", "Shablo"], ["primary", "featuring", "featuring"]),
        ("Kid Yugi, Sfera Ebbasta y Shablo", "Ex Angelo", "Ex Angelo (feat. Sfera Ebbasta & Shablo)", ["Kid Yugi", "Sfera Ebbasta", "Shablo"], ["primary", "featuring", "featuring"]),
        ("Kanye West", "FIELD TRIP (feat. Ty Dolla $ign, Don Toliver, Playboi Carti & Kodak Black)", "FIELD TRIP (feat. Ty Dolla $ign, Don Toliver, Playboi Carti & Kodak Black)", ["Kanye West", "Ty Dolla $ign", "Don Toliver", "Playboi Carti", "Kodak Black"], ["primary", "featuring", "featuring", "featuring", "featuring"]),
        ("¥$, Kanye West y Ty Dolla $ign", "FIELD TRIP", "FIELD TRIP (feat. Ty Dolla $ign, Don Toliver, Playboi Carti & Kodak Black)", ["Kanye West", "Ty Dolla $ign", "Don Toliver", "Playboi Carti", "Kodak Black"], ["primary", "featuring", "featuring", "featuring", "featuring"]),
        ("Hoke", "Five O (feat. Louis Amoeba)", "Five O (feat. Atari Hanzo)", ["Hoke", "Louis Amoeba", "Atari Hanzo"], ["primary", "primary", "featuring"]),
        ("Hoke y Louis Amoeba", "Five O (con Atari Hanzo)", "Five O (feat. Atari Hanzo)", ["Hoke", "Louis Amoeba", "Atari Hanzo"], ["primary", "primary", "featuring"]),
    ]
    for raw_artist, raw_title, canonical, expected_names, expected_roles in cases:
        result = normalize_track(raw_artist, None, raw_title, RULES)
        assert result.title == canonical.split(" (feat.", 1)[0]
        assert result.artists == [
            (name, role, position)
            for position, (name, role) in enumerate(
                zip(expected_names, expected_roles, strict=True)
            )
        ]


@pytest.mark.parametrize(
    ("raw_artist", "raw_title", "expected_title", "expected_artists"),
    [
        (
            "Yung Beef",
            "Nubes Negras (feat. Goa & damnpablo)",
            "Nubes Negras",
            [
                ("Yung Beef", "primary", 0),
                ("Goa", "primary", 1),
                ("Damnpablo", "featuring", 2),
            ],
        ),
        (
            "Yung Beef, Goa y Damnpablo",
            "Nubes Negras",
            "Nubes Negras",
            [
                ("Yung Beef", "primary", 0),
                ("Goa", "primary", 1),
                ("Damnpablo", "featuring", 2),
            ],
        ),
        (
            "Yung Beef y GOA",
            "Nubes Negras",
            "Nubes Negras",
            [
                ("Yung Beef", "primary", 0),
                ("Goa", "primary", 1),
                ("Damnpablo", "featuring", 2),
            ],
        ),
        (
            "yyy891",
            "En La BarriGa",
            "En La BarriGa",
            [
                ("yyy891", "primary", 0),
                ("Virtual Flavor", "featuring", 1),
            ],
        ),
        (
            "yyy891",
            "En La BarriGa (feat. Virtual Flavor)",
            "En La BarriGa",
            [
                ("yyy891", "primary", 0),
                ("Virtual Flavor", "featuring", 1),
            ],
        ),
        (
            "Sticky M.A.",
            "Humo y Alcohol - Feat. Jerv.AGZ, C.Tangana & Steve Lean",
            "Humo y Alcohol",
            [
                ("Sticky M.A.", "primary", 0),
                ("Jerv.AGZ", "featuring", 1),
                ("C. Tangana", "featuring", 2),
                ("Steve Lean", "featuring", 3),
                ("Jer.AGZ", "featuring", 4),
            ],
        ),
        (
            "Sticky M.A.",
            "Humo y Alcohol (con Jerv.Agz, C. Tangana y Jer.AGZ)",
            "Humo y Alcohol",
            [
                ("Sticky M.A.", "primary", 0),
                ("Jerv.AGZ", "featuring", 1),
                ("C. Tangana", "featuring", 2),
                ("Steve Lean", "featuring", 3),
                ("Jer.AGZ", "featuring", 4),
            ],
        ),
        (
            "Baby Gang",
            "Venom",
            "Venom",
            [("Baby Gang", "primary", 0), ("Bobo", "featuring", 1)],
        ),
        (
            "Baby Gang y Bobo",
            "Venom",
            "Venom",
            [("Baby Gang", "primary", 0), ("Bobo", "featuring", 1)],
        ),
        (
            "Sticky M.A.",
            "Claymore",
            "Claymore",
            [
                ("Sticky M.A.", "primary", 0),
                ("Velasko", "featuring", 1),
                ("Joven Myke", "featuring", 2),
            ],
        ),
        (
            "Sticky M.A.",
            "Claymore (feat. Velasko & Joven Myke)",
            "Claymore",
            [
                ("Sticky M.A.", "primary", 0),
                ("Velasko", "featuring", 1),
                ("Joven Myke", "featuring", 2),
            ],
        ),
        (
            "Sticky M.A.",
            "Claymore (Feat. Joven Myke)",
            "Claymore",
            [
                ("Sticky M.A.", "primary", 0),
                ("Velasko", "featuring", 1),
                ("Joven Myke", "featuring", 2),
            ],
        ),
        (
            "Baby Gang",
            "Millionaire (feat. Guè)",
            "Millionaire",
            [
                ("Baby Gang", "primary", 0),
                ("Bobo", "primary", 1),
                ("Guè", "featuring", 2),
            ],
        ),
        (
            "Baby Gang y Bobo",
            "Millionaire (con Guè)",
            "Millionaire",
            [
                ("Baby Gang", "primary", 0),
                ("Bobo", "primary", 1),
                ("Guè", "featuring", 2),
            ],
        ),
        (
            "Yung Beef",
            "Un Corazón y Una Flecha",
            "Un Corazón y Una Flecha",
            [("Yung Beef", "primary", 0), ("Saox", "featuring", 1)],
        ),
        (
            "Yung Beef",
            "Un Corazón y Una Flecha (con Saox)",
            "Un Corazón y Una Flecha",
            [("Yung Beef", "primary", 0), ("Saox", "featuring", 1)],
        ),
    ],
)
def test_latest_approved_split_song_proposals_normalize_every_raw_variant(
    raw_artist: str,
    raw_title: str,
    expected_title: str,
    expected_artists: list[tuple[str, str, int]],
) -> None:
    result = normalize_track(raw_artist, None, raw_title, RULES)

    assert result.title == expected_title
    assert result.artists == expected_artists


def test_venom_override_does_not_change_other_artists() -> None:
    assert normalize_track("Al Safir", None, "Venom", RULES).artists == [
        ("Al Safir", "primary", 0)
    ]
    assert normalize_track("Ghostemane", None, "Venom", RULES).artists == [
        ("Ghostemane", "primary", 0)
    ]


@pytest.mark.parametrize(
    ("raw_artist", "raw_title", "expected_title", "expected_artists"),
    [
        (
            "Goa",
            "POBRE DIABLA (feat. Yung Beef, Sar1m & prod. antoac)",
            "POBRE DIABLA",
            [
                ("Goa", "primary", 0),
                ("Yung Beef", "featuring", 1),
                ("Sar1m", "featuring", 2),
                ("prod. antoac", "featuring", 3),
            ],
        ),
        (
            "Goa, Yung Beef y Sar1m",
            "POBRE DIABLA (con prod. antoac)",
            "POBRE DIABLA",
            [
                ("Goa", "primary", 0),
                ("Yung Beef", "featuring", 1),
                ("Sar1m", "featuring", 2),
                ("prod. antoac", "featuring", 3),
            ],
        ),
        (
            "Yung Beef",
            "RELIGION",
            "RELIGION",
            [
                ("Yung Beef", "primary", 0),
                ("Damnpablo", "primary", 1),
                ("TommyJ", "primary", 2),
            ],
        ),
        (
            "Yung Beef, Damnpablo y TommyJ",
            "RELIGION",
            "RELIGION",
            [
                ("Yung Beef", "primary", 0),
                ("Damnpablo", "primary", 1),
                ("TommyJ", "primary", 2),
            ],
        ),
        (
            "Yung Beef",
            "Castlevania (feat. Goa & DP Beats)",
            "Castlevania",
            [
                ("Yung Beef", "primary", 0),
                ("Goa", "featuring", 1),
                ("DP Beats", "featuring", 2),
            ],
        ),
        (
            "Yung Beef y GOA",
            "Castlevania",
            "Castlevania",
            [
                ("Yung Beef", "primary", 0),
                ("Goa", "featuring", 1),
                ("DP Beats", "featuring", 2),
            ],
        ),
        (
            "Beauty Pikete",
            "Desconocidos (feat. Mda)",
            "Desconocidos",
            [
                ("Beauty Pikete", "primary", 0),
                ("MDA", "featuring", 1),
                ("Iagh0st", "featuring", 2),
            ],
        ),
        (
            "Beauty Pikete, Mda y Iagh0st",
            "Desconocidos",
            "Desconocidos",
            [
                ("Beauty Pikete", "primary", 0),
                ("MDA", "featuring", 1),
                ("Iagh0st", "featuring", 2),
            ],
        ),
        (
            "Pikete, Mda y Iagh0st",
            "Desconocidos",
            "Desconocidos",
            [
                ("Beauty Pikete", "primary", 0),
                ("MDA", "featuring", 1),
                ("Iagh0st", "featuring", 2),
            ],
        ),
        (
            "Dave y Central Cee",
            "Sprinter",
            "Sprinter",
            [("Central Cee", "primary", 0), ("Dave", "featuring", 1)],
        ),
        (
            "Central Cee",
            "Sprinter (feat. Dave)",
            "Sprinter",
            [("Central Cee", "primary", 0), ("Dave", "featuring", 1)],
        ),
        (
            "Santan Dave y Central Cee",
            "Sprinter",
            "Sprinter",
            [("Central Cee", "primary", 0), ("Dave", "featuring", 1)],
        ),
        (
            "Sticky M.A. y Leïti Sene",
            "2XP (con Leïti Sene y Nadddot)",
            "2XP",
            [
                ("Sticky M.A.", "primary", 0),
                ("Leïti", "primary", 1),
                ("Nadddot", "featuring", 2),
            ],
        ),
        (
            "Sticky M.A.",
            "2XP (Feat. Leïti)",
            "2XP",
            [
                ("Sticky M.A.", "primary", 0),
                ("Leïti", "primary", 1),
                ("Nadddot", "featuring", 2),
            ],
        ),
        (
            "Sticky M.A.",
            "2XP (Feat. Leïti Sene)",
            "2XP",
            [
                ("Sticky M.A.", "primary", 0),
                ("Leïti", "primary", 1),
                ("Nadddot", "featuring", 2),
            ],
        ),
        (
            "Sticky M.A.",
            "Poli M.A. (feat. Polimá Westcoast & Steve Lean)",
            "Poli M.A.",
            [
                ("Sticky M.A.", "primary", 0),
                ("Polimá Westcoast", "featuring", 1),
                ("Steve Lean", "featuring", 2),
            ],
        ),
        (
            "Sticky M.A. y Steve Lean",
            "Poli M.A. (con Polimá Westcoast)",
            "Poli M.A.",
            [
                ("Sticky M.A.", "primary", 0),
                ("Polimá Westcoast", "featuring", 1),
                ("Steve Lean", "featuring", 2),
            ],
        ),
        (
            "Sticky M.A.",
            "Poli M.A. (con Polimá Westcoast)",
            "Poli M.A.",
            [
                ("Sticky M.A.", "primary", 0),
                ("Polimá Westcoast", "featuring", 1),
                ("Steve Lean", "featuring", 2),
            ],
        ),
        (
            "El Bugg",
            "Ice No Rosin (feat. Gloosito & GARZI)",
            "Ice No Rosin",
            [
                ("El Bugg", "primary", 0),
                ("Gloosito", "featuring", 1),
                ("GARZI", "featuring", 2),
            ],
        ),
        (
            "El Bugg, Gloosito y GARZI",
            "Ice No Rosin",
            "Ice No Rosin",
            [
                ("El Bugg", "primary", 0),
                ("Gloosito", "featuring", 1),
                ("GARZI", "featuring", 2),
            ],
        ),
        (
            "El Bugg - Tema",
            "Ice No Rosin",
            "Ice No Rosin",
            [
                ("El Bugg", "primary", 0),
                ("Gloosito", "featuring", 1),
                ("GARZI", "featuring", 2),
            ],
        ),
        (
            "SIMBA LA RUE",
            "40 GRADI",
            "40 GRADI",
            [("SIMBA LA RUE", "primary", 0), ("FT Kings", "featuring", 1)],
        ),
        (
            "SIMBA LA RUE",
            "40 GRADI (con FT Kings)",
            "40 GRADI",
            [("SIMBA LA RUE", "primary", 0), ("FT Kings", "featuring", 1)],
        ),
        (
            "Simba La Rue",
            "40 GRADI (con FT Kings)",
            "40 GRADI",
            [("SIMBA LA RUE", "primary", 0), ("FT Kings", "featuring", 1)],
        ),
    ],
)
def test_approved_song_merges_normalize_every_source_variant(
    raw_artist: str,
    raw_title: str,
    expected_title: str,
    expected_artists: list[tuple[str, str, int]],
) -> None:
    result = normalize_track(raw_artist, None, raw_title, RULES)

    assert result.title == expected_title
    assert result.artists == expected_artists


def test_track_override_does_not_change_other_titles_from_the_same_channel() -> None:
    result = normalize_track("N W C", None, "Another Upload", RULES)

    assert result.title == "Another Upload"
    assert result.artists == [("N W C", "primary", 0)]


def test_otro_hotel_mvrk_solo_credit_matches_mvrk_and_quevedo() -> None:
    from core.normalize import song_fingerprint

    solo_credit = normalize_track("MVRK", None, "Otro hotel", RULES)
    collaboration_credit = normalize_track(
        "mvrk y Quevedo",
        None,
        "Otro hotel",
        RULES,
    )

    assert solo_credit.artists == [
        ("MVRK", "primary", 0),
        ("Quevedo", "primary", 1),
    ]
    assert song_fingerprint(solo_credit) == song_fingerprint(collaboration_credit)


def test_ft_kings_punctuation_variant_uses_canonical_artist_credit() -> None:
    from core.normalize import song_fingerprint

    dotted_name = normalize_track("F.T. Kings", None, "Song", RULES)
    undotted_name = normalize_track("FT Kings", None, "Song", RULES)

    assert dotted_name.artists == [("FT Kings", "primary", 0)]
    assert song_fingerprint(dotted_name) == song_fingerprint(undotted_name)


@pytest.mark.parametrize(
    ("variant", "canonical"),
    [
        ("West Dubai", "WE$T DUBAI"),
        ("The Weekend", "The Weeknd"),
        ("Yesan", "Yesan 雪山"),
        ("ClubHats", "Club Hats"),
        ("DAMNPABLO!", "Damnpablo"),
        ("Rony J", "Ronny J"),
        ("4ever", "4evr"),
        ("Young Cister Remix", "Young Cister"),
        ("Raw Alejandro", "Rauw Alejandro"),
        ("D Block Europe", "D-Block Europe"),
        ("D.Gomez", "D. Gomez"),
    ],
)
def test_approved_artist_aliases_use_the_canonical_credit(
    variant: str,
    canonical: str,
) -> None:
    from core.normalize import song_fingerprint

    variant_track = normalize_track(variant, None, "Example track", RULES)
    canonical_track = normalize_track(canonical, None, "Example track", RULES)

    assert variant_track.artists == [(canonical, "primary", 0)]
    assert song_fingerprint(variant_track) == song_fingerprint(canonical_track)


def test_lil_duke_and_lil_durk_remain_distinct_artists() -> None:
    from core.normalize import song_fingerprint

    lil_duke = normalize_track("Lil Duke", None, "Example track", RULES)
    lil_durk = normalize_track("Lil Durk", None, "Example track", RULES)

    assert lil_duke.artists == [("Lil Duke", "primary", 0)]
    assert lil_durk.artists == [("Lil Durk", "primary", 0)]
    assert song_fingerprint(lil_duke) != song_fingerprint(lil_durk)


@pytest.mark.parametrize(
    ("raw_title", "expected_title"),
    [
        ("A la tumba (feat. Recycled J)", "A la tumba"),
        ("Cuestión de Fe (feat. Recycled J)", "Cuestión de Fe"),
        ("Dime que sí (feat. Recycled J)", "Dime que sí"),
        ("Fuego, Fuego (feat. Recycled J)", "Fuego, Fuego"),
        ("Más Alcohol (feat. Recycled J)", "Más Alcohol"),
        ("Nosotros (feat. Recycled J)", "Nosotros"),
        ("Sudores fríos (feat. Recycled J)", "Sudores fríos"),
    ],
)
def test_hijos_de_la_ruina_vol_3_tracks_include_group_credit(
    raw_title: str,
    expected_title: str,
) -> None:
    result = normalize_track("Natos y Waor", "Hijos de la ruina, vol. 3", raw_title, RULES)

    assert result.title == expected_title
    assert result.artists == [
        ("Natos y Waor", "primary", 0),
        ("Hijos de la Ruina", "primary", 1),
        ("Recycled J", "featuring", 2),
    ]


@pytest.mark.parametrize(
    "title",
    ["Dime que sí", "Nosotros"],
)
def test_hijos_de_la_ruina_album_variants_share_song_fingerprint(title: str) -> None:
    from core.normalize import song_fingerprint

    release_metadata = normalize_track(
        "Natos y Waor",
        "Hijos de la ruina, vol. 3",
        f"{title} (feat. Recycled J)",
        RULES,
    )
    group_credit = normalize_track(
        "Natos y Waor, Recycled J y Hijos de la Ruina",
        "Hijos de la ruina, Vol. 3",
        title,
        RULES,
    )

    assert song_fingerprint(release_metadata) == song_fingerprint(group_credit)


def test_yung_beef_title_override_merges_and_removes_polima_credit() -> None:
    from core.normalize import song_fingerprint

    collab_source = normalize_track(
        "Yung Beef y Polimá Westcoast",
        None,
        "Title",
        RULES,
    )
    solo_source = normalize_track("Yung Beef", None, "Title", RULES)

    assert collab_source.title == "Title"
    assert collab_source.artists == [("Yung Beef", "primary", 0)]
    assert song_fingerprint(collab_source) == song_fingerprint(solo_source)


def test_title_hyphen_inside_word_is_not_a_youtube_artist_prefix() -> None:
    result = normalize_track("Artist", None, "Koro-sensei", RULES)

    assert result.title == "Koro-sensei"


def test_song_fingerprint_ignores_artist_order_but_preserves_title_hyphens() -> None:
    from core.normalize import song_fingerprint

    forward = normalize_track("Duki y Khea", None, "Remember Me", RULES)
    reversed_order = normalize_track("Khea y Duki", None, "Remember Me", RULES)
    hyphenated = normalize_track("Duki y Khea", None, "Koro-sensei", RULES)

    assert song_fingerprint(forward) == song_fingerprint(reversed_order)
    assert song_fingerprint(forward) != song_fingerprint(hyphenated)


def test_override_rule_is_loaded_from_csv(tmp_path: Path) -> None:
    (tmp_path / "known_artists.txt").write_text("", encoding="utf-8")
    (tmp_path / "artist_overrides.csv").write_text(
        "raw_artist,artists\nRaw Act,Override One|Override Two\n",
        encoding="utf-8",
    )
    (tmp_path / "artist_aliases.csv").write_text(
        "alias,canonical\n",
        encoding="utf-8",
    )
    (tmp_path / "track_overrides.csv").write_text(
        "raw_artist,raw_title,title,artists\n",
        encoding="utf-8",
    )
    (tmp_path / "title_noise.txt").write_text("", encoding="utf-8")

    rules = load_rules(tmp_path)
    result = normalize_track("raw act", None, "Song", rules)

    assert result.artists == [
        ("Override One", "primary", 0),
        ("Override Two", "primary", 1),
    ]


def test_flags_single_character_artist_for_review() -> None:
    result = normalize_track("x", None, "Song", RULES)

    assert result.review_reason
    assert "un solo carácter" in result.review_reason


@pytest.mark.parametrize(
    ("raw_artist", "raw_title"),
    [
        ("", "Song"),
        ("Artist", ""),
        ("Artist", "Producer (prod by Someone)"),
    ],
)
def test_marks_missing_data_or_drops_producer_credits(
    raw_artist: str, raw_title: str
) -> None:
    result = normalize_track(raw_artist, None, raw_title, RULES)

    if raw_artist and raw_title:
        assert result.title == "Producer"
        assert result.review_reason is None
    else:
        assert result.review_reason


def test_splits_spanish_e_separator_without_splitting_names() -> None:
    result = normalize_track("Mda e iagh0st", None, "Song", RULES)

    assert result.artists == [
        ("Mda", "primary", 0),
        ("iagh0st", "primary", 1),
    ]


def test_applies_documented_natos_and_waor_credit_override() -> None:
    result = normalize_track(
        "Natos, Waor y Kutxi Romero",
        None,
        "Song",
        RULES,
    )

    assert result.artists == [
        ("Natos y Waor", "primary", 0),
        ("Kutxi Romero", "primary", 1),
    ]


def test_removes_unparenthesized_producer_before_featuring() -> None:
    result = normalize_track(
        "Artist",
        None,
        "Song prod by. Carzé & Evar (feat. Saramalacara)",
        RULES,
    )

    assert result.title == "Song"
    assert result.artists == [
        ("Artist", "primary", 0),
        ("Saramalacara", "featuring", 1),
    ]


def test_does_not_treat_lowercase_with_parenthetical_as_an_artist() -> None:
    result = normalize_track("Artist", None, "molly (with intro)", RULES)

    assert result.title == "molly"
    assert result.artists == [("Artist", "primary", 0)]


def test_removes_additional_documented_video_lyric_noise() -> None:
    result = normalize_track(
        "Artist",
        None,
        "Song || LETRA (Official Karaoke Lyric Video)",
        RULES,
    )

    assert result.title == "Song"


def test_does_not_flag_title_prefix_when_album_provides_context() -> None:
    result = normalize_track(
        "Freeze Corleone",
        "A COLORS SHOW",
        "Desiigner - A COLORS SHOW",
        RULES,
    )

    assert result.review_reason is None


def test_does_not_flag_a_title_and_romanization_pair_for_review() -> None:
    result = normalize_track(
        "The Peggies",
        None,
        "センチメートル - Centimeter",
        RULES,
    )

    assert result.review_reason is None


def test_album_single_suffix_is_removed_before_comparison() -> None:
    result = normalize_track("Artist", "Song - Single", "Song", RULES)

    assert result.album is None


@pytest.mark.parametrize(
    ("raw_artist", "expected_artist"),
    [
        ("C.Tangana", "C. Tangana"),
        ("Luchč", "Luchè"),
        ("Pablo Chil-E", "Pablo Chill-E"),
        ("StickyMAVEVO", "Sticky M.A."),
        ("Kante West", "Kanye West"),
        ("Benny Jr", "Beny Jr"),
        ("Fernandezzz", "Fernandezz"),
    ],
)
def test_applies_documented_safe_artist_aliases(
    raw_artist: str, expected_artist: str
) -> None:
    result = normalize_track(raw_artist, None, "Song", RULES)

    assert result.artists == [(expected_artist, "primary", 0)]


def test_artist_override_splits_a_combined_featuring_credit() -> None:
    result = normalize_track(
        "Kris R.",
        "CARAS VEMOS (feat. Julianno Sosa, Pekeño 77 & Marconi Impara) [Remix] - Single",
        "CARAS VEMOS (feat. Pablo Chill-E, Anonimus, Quimico Ultra Mega, Brray & Neo Pistea Julianno Sosa, Pekeño 77 & Marconi Impara)",
        RULES,
    )

    assert ("Neo Pistea", "featuring", 5) in result.artists
    assert ("Julianno Sosa", "featuring", 6) in result.artists
    assert ("Neo Pistea Julianno Sosa", "featuring", 5) not in result.artists


@pytest.mark.parametrize(
    ("raw_artist", "raw_title", "expected_artists"),
    [
        (
            "Travi$ Scott",
            "Antidote",
            [("Travis Scott", "primary", 0)],
        ),
        (
            "LiI Mosey",
            "Walking On a Dream",
            [("Lil Mosey", "primary", 0)],
        ),
        (
            "Travis Scott",
            "TOPIA TWINS (feat. 21 Savage & Rob94)",
            [
                ("Travis Scott", "primary", 0),
                ("21 Savage", "featuring", 1),
                ("Rob49", "featuring", 2),
            ],
        ),
        (
            "MDA",
            "JFK (feat. damnpabo)",
            [
                ("MDA", "primary", 0),
                ("Damnpablo", "featuring", 1),
            ],
        ),
        (
            "damnpablo",
            "Song",
            [("Damnpablo", "primary", 0)],
        ),
        (
            "Travis Scott",
            "No Bystanders (Feat. Juice WRLD & Sheck West)",
            [
                ("Travis Scott", "primary", 0),
                ("Juice WRLD", "featuring", 1),
                ("Sheck Wes", "featuring", 2),
            ],
        ),
        (
            "XXXTENTACION",
            "RIP Roach (con $ki Mask The Slump God)",
            [
                ("XXXTENTACION", "primary", 0),
                ("Ski Mask the Slump God", "featuring", 1),
            ],
        ),
        (
            "Blunted Vato",
            "Pikete Cabrón (ft. Kid Keo, Neelo)",
            [
                ("Blunted Vato", "primary", 0),
                ("Kidd Keo", "featuring", 1),
                ("Neelo", "featuring", 2),
            ],
        ),
        (
            "G.W.A",
            "Blackheart (con Kodack Black)",
            [
                ("G.W.A", "primary", 0),
                ("Kodak Black", "featuring", 1),
            ],
        ),
        (
            "Moonkey",
            "LAMBO (Ft. C.R.O, We$t Dubay)",
            [
                ("Moonkey", "primary", 0),
                ("C.R.O", "featuring", 1),
                ("WE$T DUBAI", "featuring", 2),
            ],
        ),
    ],
)
def test_corrects_confirmed_misspelled_artist_credits(
    raw_artist: str,
    raw_title: str,
    expected_artists: list[tuple[str, str, int]],
) -> None:
    result = normalize_track(raw_artist, None, raw_title, RULES)

    assert result.artists == expected_artists
