"""Canonical achievement definitions."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

CATALOG_VERSION = 1

EntityType = Literal["artist", "track", "global"]
Direction = Literal["up", "down"]


@dataclass(frozen=True)
class Tier:
    level: int
    threshold: int


@dataclass(frozen=True)
class Family:
    code: str
    entity: EntityType
    name: str
    description: str
    unit: str
    icon: str
    tiers: tuple[Tier, ...]
    direction: Direction = "up"
    secret: bool = False
    category: str = ""


@dataclass(frozen=True)
class Level:
    level: int
    name: str
    points: int


@dataclass(frozen=True)
class PendingCalibration:
    code: str
    entity: EntityType
    name: str
    metric: str
    reason: str


def _family(
    code: str,
    entity: EntityType,
    name: str,
    description: str,
    unit: str,
    icon: str,
    thresholds: tuple[int, ...],
    *,
    levels: tuple[int, ...] | None = None,
    direction: Direction = "up",
    category: str,
) -> Family:
    tier_levels = levels or tuple(range(1, len(thresholds) + 1))
    return Family(
        code=code,
        entity=entity,
        name=name,
        description=description,
        unit=unit,
        icon=icon,
        tiers=tuple(
            Tier(level=level, threshold=threshold)
            for level, threshold in zip(tier_levels, thresholds, strict=True)
        ),
        direction=direction,
        category=category,
    )


ARTIST_FAMILIES = (
    _family(
        "artist_devotion", "artist", "Devoción",
        "Reproduce a {artista} {umbral} veces.", "reproducciones", "play",
        (25, 100, 250, 500, 1_000, 2_000), category="escucha",
    ),
    _family(
        "artist_constancy", "artist", "Constancia",
        "Escucha a {artista} en {umbral} días distintos.", "días", "calendar",
        (15, 30, 60, 100, 200, 365), category="escucha",
    ),
    _family(
        "artist_streak", "artist", "Racha",
        "Escucha a {artista} durante {umbral} días seguidos.", "días seguidos",
        "flame", (3, 5, 7, 14, 21, 30), category="escucha",
    ),
    _family(
        "artist_presence", "artist", "Presencia",
        "Escucha a {artista} durante {umbral} meses distintos.", "meses",
        "pulse", (12, 18, 24, 30, 36), category="escucha",
    ),
    _family(
        "artist_binge", "artist", "Obsesión",
        "Reproduce a {artista} {umbral} veces en un día.", "reproducciones en un día",
        "rocket", (5, 10, 20, 30, 50), category="escucha",
    ),
    _family(
        "artist_repertoire", "artist", "Repertorio",
        "Escucha {umbral} canciones distintas de {artista}.", "canciones",
        "note", (5, 10, 20, 50, 80, 150), category="catálogo",
    ),
    _family(
        "artist_hits", "artist", "Éxitos",
        "Consigue {umbral} canciones de {artista} con 25 reproducciones.",
        "canciones con 25 reproducciones", "star", (1, 3, 5, 10, 20, 30),
        category="catálogo",
    ),
    _family(
        "artist_weekly_crown", "artist", "Corona semanal",
        "Sé el artista #1 de {umbral} semanas completas.", "semanas como #1",
        "crown", (1, 3, 5, 10, 20, 40), category="coronas",
    ),
    _family(
        "artist_monthly_crown", "artist", "Corona mensual",
        "Sé el artista #1 de {umbral} meses completos.", "meses como #1",
        "crown", (1, 2, 3, 6, 12, 20), category="coronas",
    ),
    _family(
        "artist_year_elite", "artist", "Élite anual",
        "Termina {umbral} años cerrados entre los 10 artistas más escuchados.",
        "años en el top 10", "trophy", (1, 2, 3, 4, 5), category="coronas",
    ),
    _family(
        "artist_year_crown", "artist", "Artista del año",
        "Termina {umbral} años cerrados como artista #1.", "años como #1",
        "crown", (1, 2, 3), levels=(3, 4, 5), category="coronas",
    ),
    _family(
        "artist_network", "artist", "Conexiones",
        "Colabora con {umbral} artistas distintos.", "colaboradores",
        "link", (5, 10, 20, 40, 60, 80), category="social",
    ),
    _family(
        "artist_takeoff", "artist", "Despegue",
        "Llega a 100 reproducciones de {artista} en {umbral} días o menos desde la primera escucha.",
        "días hasta 100 reproducciones", "rocket",
        (365, 180, 90, 60, 30), direction="down", category="descubrimiento",
    ),
    _family(
        "artist_loyalty", "artist", "Lealtad",
        "Mantén actividad con {artista} durante {umbral} años.", "años",
        "shield", (1, 2, 3, 4, 5), category="escucha",
    ),
)

TRACK_FAMILIES = (
    _family(
        "track_certification", "track", "Disco",
        "{canción} alcanza {umbral} reproducciones.", "reproducciones", "disc",
        (25, 35, 50, 75, 100), category="certificación",
    ),
    _family(
        "track_streak", "track", "Racha de la canción",
        "Escucha {canción} durante {umbral} días seguidos.", "días seguidos",
        "flame", (3, 5, 7, 10, 14), category="escucha",
    ),
    _family(
        "track_loop", "track", "En bucle",
        "Reproduce {canción} {umbral} veces en un día.",
        "reproducciones en un día", "repeat", (3, 4, 5, 8, 10),
        category="escucha",
    ),
    _family(
        "track_longevity", "track", "Longevidad",
        "Escucha {canción} en {umbral} días distintos.", "días",
        "calendar", (20, 30, 40, 60, 80), category="escucha",
    ),
    _family(
        "track_evergreen", "track", "Siempreviva",
        "Escucha {canción} en {umbral} meses distintos.", "meses",
        "pulse", (12, 18, 24, 30, 36), category="escucha",
    ),
)

GLOBAL_FAMILIES = (
    _family(
        "global_plays", "global", "Reproductor",
        "Alcanza {umbral} reproducciones en total.", "reproducciones",
        "play", (1_000, 10_000, 25_000, 50_000, 100_000),
        category="biblioteca",
    ),
    _family(
        "global_artists", "global", "Explorador",
        "Escucha a {umbral} artistas distintos.", "artistas", "map",
        (100, 250, 500, 1_000, 2_500), category="biblioteca",
    ),
    _family(
        "global_tracks", "global", "Archivista",
        "Escucha {umbral} canciones distintas.", "canciones", "archive",
        (500, 1_000, 2_500, 5_000, 10_000), category="biblioteca",
    ),
    _family(
        "global_days", "global", "Presente",
        "Escucha música en {umbral} días distintos.", "días", "calendar",
        (100, 250, 500, 1_000, 1_500), category="biblioteca",
    ),
    _family(
        "global_streak", "global", "Racha global",
        "Escucha música durante {umbral} días seguidos.", "días seguidos",
        "flame", (7, 30, 100, 365, 730), category="biblioteca",
    ),
    _family(
        "global_binge", "global", "Maratón",
        "Alcanza {umbral} reproducciones en un día.", "reproducciones en un día",
        "marathon", (50, 100, 150, 250, 400), category="biblioteca",
    ),
    _family(
        "global_years", "global", "Veterano",
        "Escucha música en {umbral} años calendario distintos.", "años",
        "veteran", (1, 2, 3, 4, 5), category="biblioteca",
    ),
    _family(
        "global_devotees", "global", "Corazón grande",
        "Escucha a {umbral} artistas al menos 100 veces.", "artistas",
        "heart", (10, 25, 50, 100, 250), category="biblioteca",
    ),
)

FAMILIES = ARTIST_FAMILIES + TRACK_FAMILIES + GLOBAL_FAMILIES
FAMILIES_BY_CODE = MappingProxyType({family.code: family for family in FAMILIES})

MEDAL_TIER_NAMES = ("Bronce", "Plata", "Oro", "Platino", "Diamante", "Leyenda")
MEDAL_TIER_POINTS = (10, 25, 50, 100, 200, 400)
ARTIST_LEVELS = (
    Level(1, "Oyente", 0),
    Level(2, "Curioso", 50),
    Level(3, "Aficionado", 250),
    Level(4, "Fan", 600),
    Level(5, "Superfán", 1_200),
    Level(6, "Devoto", 2_400),
    Level(7, "Leyenda", 4_500),
)
COLLECTOR_LEVELS = (
    Level(1, "Novato", 0),
    Level(2, "Melómano", 100),
    Level(3, "Archivista", 400),
    Level(4, "Maestro", 900),
    Level(5, "Virtuoso", 1_600),
    Level(6, "Leyenda", 2_400),
)
RARITY_THRESHOLDS = (
    (0.30, "Común"),
    (0.10, "Poco común"),
    (0.03, "Raro"),
    (0.01, "Épico"),
    (0.00, "Legendario"),
)
RARITY_TARGET_BANDS = MappingProxyType(
    {
        1: (0.15, 0.50),
        2: (0.05, 0.25),
        3: (0.02, 0.12),
        4: (0.005, 0.06),
        5: (0.001, 0.03),
        6: (0.0, 0.01),
    }
)

PENDING_CALIBRATION = (
    PendingCalibration(
        "artist_comeback", "artist", "Regreso",
        "Regresos tras ≥180 días sin escucharlo y ≥10 reproducciones en los 30 días siguientes",
        "El catálogo pide calibrar sus umbrales con la distribución actual.",
    ),
    PendingCalibration(
        "track_crown_month", "track", "Canción del mes",
        "Meses completos como canción #1 del mes",
        "El catálogo pide calibrar sus umbrales con la distribución actual.",
    ),
    PendingCalibration(
        "track_crown_year", "track", "Canción del año",
        "Años cerrados como canción #1 del año",
        "El catálogo pide calibrar sus umbrales con la distribución actual.",
    ),
    PendingCalibration(
        "track_year_hit", "track", "Éxito anual",
        "Años cerrados en el top 10 de canciones",
        "El catálogo pide calibrar sus umbrales con la distribución actual.",
    ),
    PendingCalibration(
        "tag_early_bird", "artist", "Madrugador",
        "Proporción de reproducciones de 05:00 a 11:59 frente a la proporción global",
        "daily_hour solo agrega reproducciones de toda la biblioteca, no por artista.",
    ),
    PendingCalibration(
        "tag_afternoon", "artist", "Tardeo",
        "Proporción de reproducciones de 12:00 a 18:59 frente a la proporción global",
        "daily_hour solo agrega reproducciones de toda la biblioteca, no por artista.",
    ),
    PendingCalibration(
        "tag_night_owl", "artist", "Búho",
        "Proporción de reproducciones de 00:00 a 04:59 frente a la proporción global",
        "daily_hour solo agrega reproducciones de toda la biblioteca, no por artista.",
    ),
    PendingCalibration(
        "tag_weekend", "artist", "De fin de semana",
        "Proporción de reproducciones en sábado y domingo frente a la proporción global",
        "Se calcula con daily_artist; falta revisar la propuesta de rareza antes de activarlo.",
    ),
    PendingCalibration(
        "secret_first_listen", "artist", "El primero",
        "Ser el artista de la primera reproducción de la historia",
        "daily_artist solo tiene granularidad de día y no conserva el orden intradía.",
    ),
    PendingCalibration(
        "secret_year_opener", "artist", "Abre-años",
        "Sonar en la primera reproducción de un año",
        "daily_artist solo tiene granularidad de día y no conserva el orden intradía.",
    ),
    PendingCalibration(
        "secret_year_closer", "artist", "Cierra-años",
        "Sonar en la última reproducción de un año",
        "daily_artist solo tiene granularidad de día y no conserva el orden intradía.",
    ),
    PendingCalibration(
        "secret_day_soundtrack", "artist", "Banda sonora del día",
        "Al menos 50 % de las reproducciones de un día con 30 o más reproducciones",
        "Se calcula con daily_artist; falta revisar la propuesta de niveles antes de activarlo.",
    ),
)


def validate_catalog() -> None:
    codes = [family.code for family in FAMILIES]
    if len(codes) != len(set(codes)):
        raise ValueError("Achievement family codes must be unique.")
    if len(MEDAL_TIER_NAMES) != len(MEDAL_TIER_POINTS):
        raise ValueError("Each medal tier must define exactly one point value.")
    if any(points <= 0 for points in MEDAL_TIER_POINTS):
        raise ValueError("Medal tier points must be positive.")
    for family in FAMILIES:
        if not family.tiers:
            raise ValueError(f"{family.code} must define at least one tier.")
        levels = [tier.level for tier in family.tiers]
        thresholds = [tier.threshold for tier in family.tiers]
        if any(level < 1 or level > len(MEDAL_TIER_NAMES) for level in levels):
            raise ValueError(f"{family.code} has an unsupported medal level.")
        if levels != sorted(set(levels)):
            raise ValueError(f"{family.code} medal levels must be strictly increasing.")
        if any(threshold <= 0 for threshold in thresholds):
            raise ValueError(f"{family.code} thresholds must be positive.")
        if family.direction == "up" and thresholds != sorted(set(thresholds)):
            raise ValueError(f"{family.code} thresholds must be strictly increasing.")
        if family.direction == "down" and thresholds != sorted(
            set(thresholds), reverse=True
        ):
            raise ValueError(f"{family.code} thresholds must be strictly decreasing.")


validate_catalog()
