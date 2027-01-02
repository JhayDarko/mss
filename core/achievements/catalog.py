"""Approved, fixed-threshold achievement catalog."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

EntityType = Literal["artist", "track", "album", "global"]

LEVELS = (
    "Bronce",
    "Plata",
    "Oro",
    "Platino",
    "Diamante",
    "Leyenda",
)
LEVEL_POINTS = (10, 25, 50, 100, 200, 400)
CATALOG_VERSION = 2
ARTIST_LEVEL_CUTS = (0, 50, 250, 600, 1200, 2400, 4500)
ARTIST_LEVEL_NAMES = (
    "Oyente",
    "Curioso",
    "Aficionado",
    "Fan",
    "Superfán",
    "Devoto",
    "Leyenda",
)
COLLECTOR_LEVELS = (
    (0, "Novato"),
    (100, "Melómano"),
    (400, "Archivista"),
    (900, "Maestro"),
    (1600, "Virtuoso"),
    (2400, "Leyenda"),
)


@dataclass(frozen=True)
class Tier:
    level: int
    threshold: int

    @property
    def name(self) -> str:
        return LEVELS[self.level - 1]

    @property
    def points(self) -> int:
        return LEVEL_POINTS[self.level - 1]


@dataclass(frozen=True)
class Family:
    code: str
    entity: EntityType
    name: str
    metric: str
    description: str
    unit: str
    icon: str
    tiers: tuple[Tier, ...]
    inverse: bool = False
    calibration_required: bool = False


def _family(
    code: str,
    entity: EntityType,
    name: str,
    metric: str,
    description: str,
    unit: str,
    thresholds: tuple[int, ...],
    *,
    levels: tuple[int, ...] | None = None,
    inverse: bool = False,
) -> Family:
    assigned_levels = levels or tuple(range(1, len(thresholds) + 1))
    if len(assigned_levels) != len(thresholds):
        raise ValueError(f"Level mapping does not match thresholds for {code}")
    return Family(
        code=code,
        entity=entity,
        name=name,
        metric=metric,
        description=description,
        unit=unit,
        icon=_icon_for(code),
        tiers=tuple(
            Tier(level, threshold)
            for level, threshold in zip(assigned_levels, thresholds, strict=True)
        ),
        inverse=inverse,
    )


def _icon_for(code: str) -> str:
    icons = {
        "artist_devotion": "music",
        "artist_constancy": "calendar",
        "artist_streak": "flame",
        "artist_presence": "pulse",
        "artist_binge": "rocket",
        "artist_repertoire": "note",
        "artist_hits": "star",
        "artist_weekly_crown": "crown",
        "artist_monthly_crown": "crown",
        "artist_year_elite": "trophy",
        "artist_year_crown": "crown",
        "artist_network": "link",
        "artist_takeoff": "rocket",
        "artist_loyalty": "shield",
        "artist_comeback": "return",
        "track_certification": "disc",
        "track_streak": "flame",
        "track_loop": "repeat",
        "track_longevity": "calendar",
        "track_evergreen": "pulse",
        "track_crown_month": "crown",
        "track_crown_year": "trophy",
        "track_year_hit": "star",
        "album_plays": "disc",
        "album_constancy": "calendar",
        "global_plays": "player",
        "global_artists": "map",
        "global_tracks": "archive",
        "global_days": "calendar",
        "global_streak": "flame",
        "global_binge": "marathon",
        "global_years": "veteran",
        "global_devotees": "heart",
    }
    return icons[code]


FAMILIES = (
    _family(
        "artist_devotion", "artist", "Devoción", "plays",
        "Reproduce a {artista} {umbral} veces.", "reproducciones",
        (25, 100, 250, 500, 1000, 2000),
    ),
    _family(
        "artist_constancy", "artist", "Constancia", "active_days",
        "Escucha a {artista} durante {umbral} días distintos.", "días",
        (15, 30, 60, 100, 200, 365),
    ),
    _family(
        "artist_streak", "artist", "Racha", "longest_streak",
        "Escucha a {artista} durante {umbral} días seguidos.", "días seguidos",
        (3, 5, 7, 14, 21, 30),
    ),
    _family(
        "artist_presence", "artist", "Presencia", "active_months",
        "Escucha a {artista} en {umbral} meses distintos.", "meses",
        (12, 18, 24, 30, 36),
    ),
    _family(
        "artist_binge", "artist", "Obsesión", "peak_day_plays",
        "Reproduce a {artista} {umbral} veces en un día.", "reproducciones en un día",
        (5, 10, 20, 30, 50),
    ),
    _family(
        "artist_repertoire", "artist", "Repertorio", "tracks",
        "Escucha {umbral} canciones distintas de {artista}.", "canciones",
        (5, 10, 20, 50, 80, 150),
    ),
    _family(
        "artist_hits", "artist", "Éxitos", "hit_tracks",
        "Escucha {umbral} canciones de {artista} al menos 25 veces.", "canciones",
        (1, 3, 5, 10, 20, 30),
    ),
    _family(
        "artist_weekly_crown", "artist", "Corona semanal", "week_wins",
        "Haz que {artista} sea el artista #1 durante {umbral} semanas completas.",
        "semanas",
        (1, 3, 5, 10, 20, 40),
    ),
    _family(
        "artist_monthly_crown", "artist", "Corona mensual", "month_wins",
        "Haz que {artista} sea el artista #1 durante {umbral} meses completos.",
        "meses",
        (1, 2, 3, 6, 12, 20),
    ),
    _family(
        "artist_year_elite", "artist", "Élite anual", "year_top10",
        "Incluye a {artista} entre los 10 artistas más escuchados en {umbral} años cerrados.",
        "años",
        (1, 2, 3, 4, 5),
    ),
    _family(
        "artist_year_crown", "artist", "Artista del año", "year_wins",
        "Haz que {artista} sea el artista #1 en {umbral} años cerrados.",
        "años",
        (1, 2, 3),
        levels=(3, 4, 5),
    ),
    _family(
        "artist_network", "artist", "Conexiones", "collaborators",
        "Escucha canciones acreditadas junto a {umbral} artistas distintos de {artista}.",
        "colaboradores",
        (5, 10, 20, 40, 60, 80),
    ),
    _family(
        "artist_takeoff", "artist", "Despegue", "days_to_100",
        "Llega a 100 reproducciones de {artista} en {umbral} días o menos desde la primera escucha.",
        "días o menos",
        (365, 180, 90, 60, 30),
        inverse=True,
    ),
    _family(
        "artist_loyalty", "artist", "Lealtad", "loyalty_years",
        "Mantén a {artista} activo durante {umbral} años desde la primera escucha.",
        "años",
        (1, 2, 3, 4, 5),
    ),
    _family(
        "track_certification", "track", "Disco", "plays",
        "{canción} alcanza {umbral} reproducciones.", "reproducciones",
        (25, 35, 50, 75, 100),
    ),
    _family(
        "track_streak", "track", "Racha de la canción", "longest_streak",
        "Escucha {canción} durante {umbral} días seguidos.", "días seguidos",
        (3, 5, 7, 10, 14),
    ),
    _family(
        "track_loop", "track", "En bucle", "peak_day_plays",
        "Reproduce {canción} {umbral} veces en un día.", "reproducciones en un día",
        (3, 4, 5, 8, 10),
    ),
    _family(
        "track_longevity", "track", "Longevidad", "active_days",
        "Escucha {canción} durante {umbral} días distintos.", "días",
        (20, 30, 40, 60, 80),
    ),
    _family(
        "track_evergreen", "track", "Siempreviva", "active_months",
        "Escucha {canción} en {umbral} meses distintos.", "meses",
        (12, 18, 24, 30, 36),
    ),
    _family(
        "track_crown_month", "track", "Canción del mes", "month_wins",
        "Haz que {canción} sea la canción #1 durante {umbral} meses completos.",
        "meses",
        (1, 3, 6, 12),
    ),
    _family(
        "track_crown_year", "track", "Canción del año", "year_wins",
        "Haz que {canción} sea la canción #1 durante {umbral} años cerrados.",
        "años",
        (1, 2, 3),
        levels=(3, 4, 5),
    ),
    _family(
        "track_year_hit", "track", "Éxito anual", "year_top10",
        "Incluye a {canción} entre las 10 canciones más escuchadas en {umbral} años cerrados.",
        "años",
        (1, 2, 3, 4),
    ),
    _family(
        "album_plays", "album", "Reproducciones del álbum", "plays",
        "Reproduce el álbum {álbum} al menos {umbral} veces.",
        "reproducciones",
        (5, 22, 67, 181, 287, 407),
    ),
    _family(
        "album_constancy", "album", "Constancia del álbum", "active_days",
        "Escucha el álbum {álbum} durante {umbral} días distintos.",
        "días distintos",
        (4, 19, 48, 87, 117, 176),
    ),
    _family(
        "global_plays", "global", "Reproductor", "plays",
        "Alcanza {umbral} reproducciones en total.", "reproducciones",
        (1000, 10000, 25000, 50000, 100000),
    ),
    _family(
        "global_artists", "global", "Explorador", "artists",
        "Escucha a {umbral} artistas distintos.", "artistas",
        (100, 250, 500, 1000, 2500),
    ),
    _family(
        "global_tracks", "global", "Archivista", "tracks",
        "Escucha {umbral} canciones distintas.", "canciones",
        (500, 1000, 2500, 5000, 10000),
    ),
    _family(
        "global_days", "global", "Presente", "active_days",
        "Escucha música en {umbral} días distintos.", "días",
        (100, 250, 500, 1000, 1500),
    ),
    _family(
        "global_streak", "global", "Racha global", "longest_streak",
        "Escucha música durante {umbral} días seguidos.", "días seguidos",
        (7, 30, 100, 365, 730),
    ),
    _family(
        "global_binge", "global", "Maratón", "peak_day_plays",
        "Reproduce {umbral} canciones en un solo día.", "reproducciones en un día",
        (50, 100, 150, 250, 400),
    ),
    _family(
        "global_years", "global", "Veterano", "active_years",
        "Escucha música en {umbral} años calendario distintos.", "años",
        (1, 2, 3, 4, 5),
    ),
    _family(
        "global_devotees", "global", "Corazón grande", "devotees",
        "Escucha a {umbral} artistas al menos 100 veces.", "artistas",
        (10, 25, 50, 100, 250),
    ),
)


PENDING_FAMILIES = (
    Family(
        "artist_comeback", "artist", "Regreso", "comebacks",
        "Vuelve a escuchar a {artista} tras una pausa.", "regresos",
        _icon_for("artist_comeback"), (),
        calibration_required=True,
    ),
)

FAMILY_BY_CODE = {family.code: family for family in FAMILIES}
ALL_FAMILY_BY_CODE = {
    family.code: family for family in (*FAMILIES, *PENDING_FAMILIES)
}
