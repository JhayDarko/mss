# README para Copilot · Sistema de logros y medallas de mss

Este documento define, con todo detalle, el **sistema de logros** de `mss`: medallas por niveles para **artistas** (foco principal), **canciones** (en menor medida) y la **biblioteca completa**, con puntos, niveles, rarezas, progreso, fechas de desbloqueo retroactivas y avisos. Incluye el catálogo con umbrales calibrados con los datos reales (`reproducciones.csv`, 108.932 reproducciones, 2.753 artistas), el **SQL ya probado** contra el esquema real, el modelo de datos, la API, la interfaz, las mejoras colaterales y un plan por fases con criterios de aceptación.

Archivos de referencia (copiar al repositorio):
- `mss-logros-maqueta.html` → `docs/mockups/logros.html`. Maqueta visual (tema claro/oscuro) con datos reales. **Es la referencia de estilo**: medallas hexagonales por nivel, anillo de nivel, tarjetas de progreso, rarezas, avisos.
- `README-DATOS-COPILOT.md` y `mss-rendimiento-datos.md`: los logros dependen de la unificación de canciones y alias, y de los resúmenes (`rollups`) y la caché por versión ya implementados.

> ## ⚠️ Consultar antes de cambiar
> Copilot **debe preguntar a Jhojander antes de**: (1) cambiar nombres, umbrales, puntos o niveles de este catálogo; (2) borrar o reemplazar el bloque actual "Logros y posiciones" del perfil; (3) migrar o recalcular datos de producción; (4) añadir logros que no estén aquí. Lo que está en este documento es la **propuesta aprobada para implementar**; cualquier desviación se consulta. Las decisiones pendientes están en la sección 14.

---

## 1. Estado actual (v15.6) y por qué rediseñar

**Qué existe hoy** [verificado en el código y ejecutando la app]:
- `core/stats_sql.py::_get_artist_achievements` (línea ~950) calcula **en cada petición** el bloque "Logros y posiciones" del perfil de artista (`/api/artist-profile`): posición actual (siempre/semana/mes/año), semanas/meses/años como artista #1, canción #1 del periodo, puestos anuales del artista (top 5/10/50/100), canciones en tops anuales, **certificaciones** de canciones (Oro ≥50, Platino ≥75, Diamante ≥100 reproducciones) y canciones en el top histórico.
- La interfaz (`public/js/main.js`, sección `#profile-achievements`) lo muestra como **7 recuadros de números** más **21 listas desplegables** que repiten el mismo dato ("Semanas como artista #1 · 62" debajo de la tarjeta "Semanas 62"). Con datos de prueba mide **~2.180 px en escritorio y ~2.880 px en móvil**.

**Problemas:**
1. No hay **niveles de logro**, iconos, progreso hacia el siguiente, rareza ni fecha de desbloqueo. Es un contador, no un sistema de logros.
2. Es **redundante**: cada dato aparece dos veces.
3. Se calcula en vivo para cada perfil (consultas por perfil), en vez de usar tablas precalculadas.
4. Las certificaciones son muy escasas con los datos actuales: con el agrupamiento actual de canciones hay **48** canciones con ≥50 reproducciones (Oro), **0** con ≥75 y **0** con ≥100; por título serían 103 / 10 / 2. Sin escalones inferiores no hay sensación de avance. (Ver 6.3: depende de la unificación de canciones.)
5. No hay una vista global de logros, ni avisos al desbloquear, ni "próximos logros".
6. Los logros de canciones y de la biblioteca (por ejemplo, los hitos de Historial) no están conectados entre sí.

**Qué se conserva:** los datos que ya se calculan para posiciones (`period_leader_wins`, `top_track_wins`, rankings anuales, posiciones actuales) siguen siendo la **fuente** de las coronas (8.8–8.11) y del panel compacto "Posiciones". No se pierde información.

---

## 2. Principios de diseño (la lógica del sistema)

1. **Objetivo y explicable.** Cada logro es una métrica calculable desde los datos, con una frase que dice exactamente cómo se consigue y **evidencia** (fechas, valores).
2. **Escalonado.** Cada familia tiene hasta **6 niveles**: I Bronce · II Plata · III Oro · IV Platino · V Diamante · VI Leyenda. Siempre hay un "siguiente" visible.
3. **Calibrado con tus datos.** Los umbrales salen de la distribución real de tu biblioteca para que Bronce sea alcanzable por muchos y Diamante/Leyenda sean raros (ver 5).
4. **Retroactivo y estable.** Se calcula la **fecha exacta** en que se cruzó cada umbral ("100 reproducciones el 28-abr-2023"). Un logro desbloqueado no parpadea: solo desaparece si cambian los datos de base (reglas aplicadas) y entonces se recalcula todo con aviso en el resumen.
5. **Periodos cerrados.** Las coronas (semana/mes/año #1) solo cuentan periodos **completos**. Los datos en curso aparecen como "en progreso", nunca como desbloqueo.
6. **Rareza relativa a tu biblioteca.** Se muestra qué porcentaje de tus artistas tiene cada nivel (Común, Poco común, Raro, Épico, Legendario), como en Xbox o Steam pero con tu propia colección.
7. **Pocos números, mucha claridad.** Una medalla = una idea. Sin listas duplicadas; el detalle aparece al pulsar.
8. **Una sola verdad.** Todo se calcula en el servidor, al refrescar resúmenes, y se guarda en tablas. La API solo lee. Las pantallas no recalculan nada.
9. **Coherencia con lo que ya existe.** Mismos créditos que el resto de la app (**todos los créditos**: principal + featuring, rol `all`), mismos resúmenes (`daily_artist`, `daily_artist_group`, `total_artist`, `period_report`), misma caché por versión (`api_cache`, `stats_meta`), mismo sistema de vistas (`public/js/views/registry.js`) y mismos tokens de diseño.
10. **Inspiración usada.** Trofeos de PlayStation/Xbox (niveles y rareza %), logros de Steam (progreso y rareza global, logros ocultos), Duolingo (rachas y ligas/niveles), Strava (sala de trofeos y récords personales), anillos de actividad de Apple (progreso circular), insignias de Last.fm (hitos de reproducciones) y Spotify Wrapped (identidades/sellos).

---

## 3. Vocabulario

| Concepto | Definición |
|---|---|
| **Familia** | Un tipo de logro con su métrica (p. ej. `artist_devotion` "Devoción": reproducciones). |
| **Nivel** (tier) | Escalón dentro de una familia: 1 Bronce, 2 Plata, 3 Oro, 4 Platino, 5 Diamante, 6 Leyenda. |
| **Medalla** | Un nivel desbloqueado de una familia para una entidad (artista, canción, álbum o biblioteca). |
| **Puntos** | Cada nivel da puntos: Bronce 10 · Plata 25 · Oro 50 · Platino 100 · Diamante 200 · Leyenda 400. Se **acumulan** (un Platino suma 10+25+50+100). |
| **Nivel del artista** | Según los puntos acumulados (ver 4.2). Oyente → Leyenda. |
| **Rareza** | % de entidades que tienen ese nivel (ver 4.3). |
| **Sello** | Etiqueta de identidad **dinámica** (no es medalla): "Madrugador", "Búho", "Fin de semana"… |
| **Logro secreto** | Se muestra como "???" hasta desbloquearlo. |
| **Entidad** | `artist`, `track` (grupo de canción), `album` o `global` (la biblioteca). |

---

## 4. Puntos, niveles y rareza

### 4.1 Puntos por nivel
`[10, 25, 50, 100, 200, 400]` (acumulados). Familia completa hasta Diamante = 385 puntos; con Leyenda = 785.

### 4.2 Nivel del artista (por puntos acumulados de todas sus familias)

| Nivel | Nombre | Puntos mínimos | Artistas hoy (CSV) |
|---|---|---:|---:|
| 1 | Oyente | 0 | 2.033 |
| 2 | Curioso | 50 | 307 |
| 3 | Aficionado | 250 | 151 |
| 4 | Fan | 600 | 144 |
| 5 | Superfán | 1.200 | 84 |
| 6 | Devoto | 2.400 | 30 |
| 7 | Leyenda | 4.500 | 4 |

Color de la insignia de nivel: Oyente gris · Curioso bronce · Aficionado plata · Fan oro · Superfán platino · Devoto diamante · Leyenda holográfico (mismos tokens que los niveles de medalla).

### 4.3 Rareza
Para cada `(familia, nivel)`: `pct = poseedores / población`. Población = artistas con ≥1 reproducción (artistas), grupos de canción con ≥1 reproducción (canciones) o álbumes con ≥1 reproducción (álbumes). Etiquetas:

| Rareza | % de poseedores | Color de la etiqueta |
|---|---|---|
| Común | ≥ 30 % | gris |
| Poco común | 10 – 30 % | azul |
| Raro | 3 – 10 % | verde |
| Épico | 1 – 3 % | violeta |
| Legendario | < 1 % | dorado |

La rareza se **recalcula** en cada refresco y se guarda en `achievement_stat`. Los logros globales no llevan rareza (solo hay una biblioteca).

### 4.4 Nivel del coleccionista (biblioteca completa)
Puntos = suma de los puntos de las medallas **globales** (familias G-xx). Niveles: 1 Novato 0 · 2 Melómano 100 · 3 Archivista 400 · 4 Maestro 900 · 5 Virtuoso 1.600 · 6 Leyenda 2.400. Con tus datos: **2.280 puntos → Virtuoso** (36 de 40 medallas globales posibles hoy; 3.080 puntos máximos con las 8 familias globales actuales).

---

## 5. Catálogo

Convenciones: umbral = "mayor o igual" (salvo "Despegue", que es "menor o igual"). Los conteos de la última columna son los **valores de referencia con tus datos** (`reproducciones.csv` cargado en el esquema real v15.6, periodos y años cerrados al 27-dic-2026) y sirven para pruebas y para comprobar la calibración. Orden: nivel I → VI.

### 5.1 Artistas (14 familias con niveles + 1 pendiente)

| Código | Nombre | Métrica | Umbrales I→VI | Poseedores hoy por nivel |
|---|---|---|---|---|
| `artist_devotion` | Devoción | Reproducciones (todos los créditos) | 25 · 100 · 250 · 500 · 1.000 · 2.000 | 811 · 354 · 205 · 103 · 36 · 9 |
| `artist_constancy` | Constancia | Días distintos con escuchas del artista | 15 · 30 · 60 · 100 · 200 · 365 | 1.173 · 670 · 432 · 300 · 161 · 62 |
| `artist_streak` | Racha | Días **consecutivos** escuchando al artista | 3 · 5 · 7 · 14 · 21 · 30 | 677 · 319 · 190 · 48 · 14 · 2 |
| `artist_presence` | Presencia | Meses distintos con escuchas | 12 · 18 · 24 · 30 · 36 | 812 · 578 · 414 · 313 · 202 |
| `artist_binge` | Obsesión | Máximo de reproducciones en un solo día | 5 · 10 · 20 · 30 · 50 | 291 · 169 · 77 · 25 · 1 |
| `artist_repertoire` | Repertorio | Canciones distintas escuchadas | 5 · 10 · 20 · 50 · 80 · 150 | 557 · 345 · 218 · 79 · 33 · 8 |
| `artist_hits` | Éxitos | Canciones con ≥ 25 reproducciones | 1 · 3 · 5 · 10 · 20 · 30 | 488 · 165 · 105 · 38 · 19 · 9 |
| `artist_weekly_crown` | Corona semanal | Semanas **completas** como artista #1 | 1 · 3 · 5 · 10 · 20 · 40 | 53 · 12 · 7 · 3 · 2 · 1 |
| `artist_monthly_crown` | Corona mensual | Meses completos como artista #1 | 1 · 2 · 3 · 6 · 12 · 20 | 18 · 4 · 3 · 1 · 1 · 1 |
| `artist_year_elite` | Élite anual | Años **cerrados** en el top 10 del año | 1 · 2 · 3 · 4 · 5 | 21 · 7 · 2 · 0 · 0 |
| `artist_year_crown` | Artista del año | Años cerrados como #1 (niveles III-V: Oro, Platino, Diamante) | 1 · 2 · 3 | 2 · 1 · 0 |
| `artist_network` | Conexiones | Colaboradores distintos (artistas acreditados con él) | 5 · 10 · 20 · 40 · 60 · 80 | 757 · 388 · 176 · 51 · 15 · 3 |
| `artist_takeoff` | Despegue | Llegar a 100 reproducciones en **≤ N días** desde la primera escucha (inverso) | ≤365 · ≤180 · ≤90 · ≤60 · ≤30 | 67 · 41 · 25 · 19 · 11 (con guarda 7.4) |
| `artist_loyalty` | Lealtad | Años desde la primera escucha manteniendo actividad (≥50 reproducciones y última escucha ≤180 días) | 1 · 2 · 3 · 4 · 5 | 196 · 186 · 143 · 0 · 0 (con guarda 7.4) |
| `artist_comeback` | Regreso | Regresos tras ≥180 días sin escucharlo y ≥10 reproducciones en los 30 días siguientes | 1 · 2 · 3 · 5 · 8 | **calibrar** (script de 12.1) |

Notas:
- Las familias con 5 umbrales llegan hasta Diamante; las de 6, hasta Leyenda. "Élite anual" y "Lealtad" tienen niveles altos aún vacíos porque el historial cubre 4 años: se mantienen para que crezcan con el tiempo.
- **"Éxitos"** cuenta canciones por grupo de canción actual. Hoy hay 78 vs 85 si se agruparan por título (ver 6.3): mejorará al unificar canciones partidas.

### 5.2 Sellos de artista (dinámicos, sin niveles)
Chips de identidad en el perfil. Se recalculan en cada refresco y **no suman puntos**:

| Código | Sello | Regla |
|---|---|---|
| `tag_early_bird` | Madrugador | Proporción de reproducciones entre 05:00 y 11:59 ≥ k × la proporción global, con ≥ 50 reproducciones |
| `tag_afternoon` | Tardeo | Idem 12:00–18:59 |
| `tag_night_owl` | Búho | Idem 00:00–04:59 (la proporción global es ~5 %) |
| `tag_weekend` | De fin de semana | Proporción en sábado/domingo ≥ k × la global |

`k` se fija con `scripts/achievements_calibrate.py` para que **≤ 2 %** de los artistas con ≥ 50 reproducciones reciban cada sello (referencia: en tus datos las franjas no son muy polarizadas; la franja de madrugada llega a ~16 % frente a ~5 % global). Fuente: `daily_hour` (o el resumen horario disponible).

### 5.3 Logros secretos de artista
Se muestran como "???" hasta desbloquearlos. Todos **calibrar** con el script antes de fijar niveles.

| Código | Nombre | Regla |
|---|---|---|
| `secret_first_listen` | El primero | Fue el artista de la primera reproducción de la historia |
| `secret_year_opener` | Abre-años | Sonó en la primera reproducción de un año (niveles por n.º de años) |
| `secret_year_closer` | Cierra-años | Sonó en la última reproducción de un año |
| `secret_day_soundtrack` | Banda sonora del día | ≥ 50 % de las reproducciones de un día con ≥ 30 reproducciones (niveles por n.º de días) |

### 5.4 Canciones (en menor medida; entidad = grupo de canción)

| Código | Nombre | Métrica | Umbrales I→V | Poseedores hoy |
|---|---|---|---|---|
| `track_certification` | Disco | Reproducciones totales (Disco de Bronce/Plata/Oro/Platino/Diamante) | 25 · 35 · 50 · 75 · 100 | **1.009 · 274 · 48 · 0 · 0** (por título: ≈1.152 · – · 103 · 10 · 2) |
| `track_streak` | Racha de la canción | Días consecutivos con la canción | 3 · 5 · 7 · 10 · 14 | 1.033 · 142 · 24 · 1 · 0 |
| `track_loop` | En bucle | Máximo de reproducciones en un día | 3 · 4 · 5 · 8 · 10 | 110 · 27 · 9 · 2 · 1 |
| `track_longevity` | Longevidad | Días distintos en que se escuchó | 20 · 30 · 40 · 60 · 80 | 2.064 · 424 · 123 · 8 · ≤8 |
| `track_evergreen` | Siempreviva | Meses distintos en que se escuchó | 12 · 18 · 24 · 30 · 36 | 1.105 · 274 · 45 · 5 · 0 |
| `track_crown_month` | Canción del mes | Meses completos como canción #1 del mes | 1 · 3 · 6 · 12 | 42 · 0 · 0 · 0 |
| `track_crown_year` | Canción del año | Años cerrados como canción #1 del año (III-V) | 1 · 2 · 3 | 4 · 0 · 0 |
| `track_year_hit` | Éxito anual | Años cerrados en el top 10 de canciones | 1 · 2 · 3 · 4 | 38 · 2 · 0 · 0 |

Las certificaciones conservan los nombres actuales (Oro 50, Platino 75, Diamante 100) y añaden **Bronce 25 y Plata 35** para dar escalones. Nota de calibración: el número de poseedores de Oro/Platino/Diamante **sube** al unificar canciones partidas (ver 6.3).

Las coronas y posiciones anuales se calibraron con periodos cerrados al 2-ene-2027: 42 canciones ganaron al menos un mes, 4 ganaron un año y 38 entraron al top 10 anual. Se mantienen los umbrales escalonados para que puedan crecer con el historial; los ganadores actuales desbloquean únicamente los niveles que ya alcanzan.

### 5.5 Álbumes (entidad `album`)

Las métricas se calibraron con 2.707 álbumes en `total_album`, usando los percentiles objetivo de poseedores del 50 %, 25 %, 12 %, 6 %, 3 % y 1 %.

| Código | Nombre | Métrica | Umbrales I→VI | Poseedores hoy por nivel |
|---|---|---|---|---|
| `album_plays` | Reproducciones del álbum | Reproducciones totales | 5 · 22 · 67 · 181 · 287 · 407 | 1.371 · 683 · 328 · 164 · 82 · 29 |
| `album_constancy` | Constancia del álbum | Días distintos con escuchas | 4 · 19 · 48 · 87 · 117 · 176 | 1.425 · 695 · 327 · 166 · 85 · 29 |

### 5.6 Biblioteca completa (entidad `global`, "Sala de trofeos")

| Código | Nombre | Métrica | Umbrales I→V | Tu estado hoy |
|---|---|---|---|---|
| `global_plays` | Reproductor | Reproducciones totales | 1.000 · 10.000 · 25.000 · 50.000 · 100.000 | 108.932 → V Diamante |
| `global_artists` | Explorador | Artistas distintos | 100 · 250 · 500 · 1.000 · 2.500 | 2.753 → V Diamante |
| `global_tracks` | Archivista | Canciones distintas | 500 · 1.000 · 2.500 · 5.000 · 10.000 | 9.728 → IV Platino |
| `global_days` | Presente | Días con escuchas | 100 · 250 · 500 · 1.000 · 1.500 | 1.321 → IV Platino |
| `global_streak` | Racha global | Días consecutivos con escuchas | 7 · 30 · 100 · 365 · 730 | 747 → V Diamante |
| `global_binge` | Maratón | Máximo de reproducciones en un día | 50 · 100 · 150 · 250 · 400 | 276 → IV Platino |
| `global_years` | Veterano | Años calendario con escuchas | 1 · 2 · 3 · 4 · 5 | 4 → IV Platino |
| `global_devotees` | Corazón grande | Artistas con ≥ 100 reproducciones | 10 · 25 · 50 · 100 · 250 | 354 → V Diamante |

Total de puntos hoy: **2.280** (36 de 40 medallas posibles). Sustituye y absorbe los "Hitos" actuales de la pestaña Historial (ver 11).

### 5.7 Textos (copy) por defecto (español)
Cada familia tiene: `name`, `description` con plantilla y `unit`. Ejemplos (el resto sigue el mismo patrón):

| Código | Descripción (plantilla) |
|---|---|
| `artist_devotion` | «Reproduce a {artista} {umbral} veces.» |
| `artist_streak` | «Escucha a {artista} durante {umbral} días seguidos.» |
| `artist_weekly_crown` | «Sé el artista #1 de {umbral} semanas completas.» |
| `artist_takeoff` | «Llega a 100 reproducciones de {artista} en {umbral} días o menos desde la primera escucha.» |
| `track_certification` | «{canción} alcanza {umbral} reproducciones.» |
| `album_plays` | «Reproduce el álbum {álbum} al menos {umbral} veces.» |
| `global_streak` | «Escucha música {umbral} días seguidos.» |

---

## 6. Definición exacta de las métricas

### 6.1 Reglas generales
- **Créditos:** se cuentan **todos los créditos** (principal + featuring), igual que `total_artist` con `role='all'`. Una reproducción cuenta una vez por artista acreditado.
- **Día local:** el `day` de los resúmenes ya está en la zona `APP_TIMEZONE` (America/Bogota).
- **Periodos cerrados:** semana cerrada ⇔ `period_start + 7 <= hoy_local`; mes cerrado ⇔ `period_start + 1 mes <= hoy_local`; año cerrado ⇔ año < año actual.
- **Fecha de desbloqueo** (`unlocked_on`): el día en que se cruzó el umbral. Cumulativas: primer día con acumulado ≥ umbral. Días activos: el día número N. Racha: inicio de la racha + (N − 1). Récord diario: primer día con ≥ N. Coronas: último día del periodo cerrado en que se logró la n-ésima corona. Éxitos/colaboradores: la fecha en que el n-ésimo elemento cruzó su umbral / apareció por primera vez.
- **Días de "Despegue"** = diferencia de fechas del calendario (fecha de la reproducción nº 100 − fecha de la primera), no diferencia de horas.

### 6.2 Fuentes (ya existen en el esquema v15.6)
`daily_artist(day, artist_id, role, plays)` · `daily_artist_group(day, artist_id, role, group_id, plays)` · `daily_group` · `daily_album(day, album_key, album_name, plays)` · `total_album` · `total_artist(role='all')` · `period_report(period, period_start, top_artist_id, …)` · `play_session` · `daily_total`. **No se consulta `plays` directamente.**

### 6.3 Dependencia con la limpieza de datos
- **Canciones partidas** (`README-DATOS-COPILOT.md` 3.4): hoy una misma canción con distintos créditos se cuenta como grupos distintos → baja "Éxitos", "Repertorio" y las certificaciones. Tras aplicar las uniones aprobadas, **todo el sistema se recalcula** (ver 8.4) y los poseedores de Oro/Platino/Diamante aumentan.
- **Alias** de artistas: al unir artistas cambian sus métricas; los desbloqueos de los artistas fusionados se recalculan y se conserva `seen_at` de los que coinciden.
- **Guarda de inicio de historial** (7.4): los logros basados en la fecha de descubrimiento no se otorgan a artistas cuya primera escucha cae en el arranque del historial.

### 6.4 SQL de métricas por artista (**probado en PostgreSQL 16 sobre tu CSV cargado en el esquema real**)

Calcula, para **todos** los artistas en ~1 s (local), las métricas de las familias de 5.1. Parámetro `:'today'` = fecha local de hoy. Persistir el resultado en `artist_metric` (8.1).

```sql
-- Métricas por artista calculadas SOLO desde los resúmenes (rollups). Parámetro: :today (fecha local actual)
create table artist_metric as
with d as (            -- jugadas por artista y día (suma de roles)
  select artist_id, day, sum(plays)::int as plays from public.daily_artist group by 1, 2),
ord as (
  select artist_id, day, plays,
         row_number() over (partition by artist_id order by day) as rn,
         sum(plays) over (partition by artist_id order by day) as cum
  from d),
islands as (           -- rachas de días consecutivos (gaps and islands)
  select artist_id, (day - rn::int) as grp, min(day) as s, max(day) as e, count(*)::int as len
  from ord group by 1, 2),
streak as (
  select distinct on (artist_id) artist_id, len as longest_streak, s as streak_start, e as streak_end
  from islands order by artist_id, len desc, s),
peak as (
  select distinct on (artist_id) artist_id, plays as peak_day_plays, day as peak_day
  from d order by artist_id, plays desc, day),
agg as (
  select artist_id, sum(plays)::bigint as plays, count(*)::int as active_days,
         count(distinct date_trunc('month', day))::int as active_months,
         min(day) as first_day, max(day) as last_day,
         (min(day) filter (where cum >= 100) - min(day))::int as days_to_100
  from ord group by 1),
per_track as (
  select artist_id, group_id, sum(plays)::int as p from public.daily_artist_group group by 1, 2),
hits as (
  select artist_id, count(*)::int as tracks,
         count(*) filter (where p >= 25)::int as hit_tracks,
         count(*) filter (where p >= 50)::int as gold_tracks
  from per_track group by 1),
coll as (
  select a.artist_id, count(distinct b.artist_id)::int as collaborators
  from public.track_artists a
  join public.track_artists b on b.track_id = a.track_id and b.artist_id <> a.artist_id
  where exists (select 1 from public.plays p where p.track_id = a.track_id)
  group by 1),
wk as (  -- semanas completas como artista #1 (solo periodos cerrados)
  select top_artist_id as artist_id, count(*)::int as week_wins
  from public.period_report
  where period = 'week' and period_start + 7 <= :'today'::date and top_artist_id is not null group by 1),
mo as (
  select top_artist_id as artist_id, count(*)::int as month_wins
  from public.period_report
  where period = 'month' and (period_start + interval '1 month')::date <= :'today'::date and top_artist_id is not null group by 1),
yr as (  -- ranking anual (años cerrados)
  select artist_id, y, rank() over (partition by y order by p desc, artist_id) as rk
  from (select artist_id, extract(year from day)::int as y, sum(plays) as p from d
        where extract(year from day) < extract(year from :'today'::date) group by 1, 2) t),
yrs as (
  select artist_id, count(*) filter (where rk <= 10)::int as year_top10, count(*) filter (where rk = 1)::int as year_wins
  from yr group by 1)
select a.artist_id, ar.name, a.plays, a.active_days, a.active_months, a.first_day, a.last_day, a.days_to_100,
       s.longest_streak, s.streak_start, s.streak_end, p.peak_day_plays, p.peak_day,
       h.tracks, h.hit_tracks, h.gold_tracks, coalesce(c.collaborators, 0) as collaborators,
       coalesce(w.week_wins, 0) as week_wins, coalesce(m.month_wins, 0) as month_wins,
       coalesce(y.year_top10, 0) as year_top10, coalesce(y.year_wins, 0) as year_wins
from agg a
join public.artists ar on ar.id = a.artist_id
join streak s using (artist_id) join peak p using (artist_id) left join hits h using (artist_id)
left join coll c using (artist_id) left join wk w using (artist_id) left join mo m using (artist_id) left join yrs y using (artist_id);
```

Resultados de comprobación (coinciden con el cálculo independiente con pandas sobre el CSV, salvo lo indicado):

| Artista | plays | días | meses | racha | récord día | canciones (grupos) | éxitos | colab. | sem. #1 | mes #1 | años top10 | años #1 | días a 100 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Yung Beef | 5.076 | 1.043 | 45 | 48 | 38 | 322 | 78 | 164 | 60 | 21 | 3 | 2 | 13 |
| Duki | 2.882 | 951 | 45 | 47 | 31 | 285 | 21 | 181 | 26 | 3 | 2 | 0 | 28 |
| Kidd Keo | 950 | 530 | 44 | 9 | 12 | 95 | 5 | 29 | 0 | 0 | 0 | 0 | 89 |
| Lil Durk | 760 | 427 | 44 | 8 | 19 | 65 | 4 | 46 | 1 | 0 | 0 | 0 | 26 |
| Damnpablo | 345 | 208 | 33 | 7 | 9 | 11 | 7 | 6 | 0 | 0 | 0 | 0 | 429 |

Diferencias esperadas respecto a un cálculo "por título": canciones/éxitos (agrupa por título + artistas), semanas/meses/años (solo periodos cerrados) y días a 100 (diferencia de fechas).

### 6.5 SQL de fechas de desbloqueo (**probado**; las fechas coinciden con el cálculo independiente)

Ejemplo para un artista (`-v artist='Yung Beef'`). Genera una fila por (familia, umbral) con la fecha. Para la implementación, hacerlo para **todos** los artistas y umbrales del catálogo (usar `lateral` + `unnest` de los umbrales de cada familia) y escribir en `achievement_unlock`.

```sql
-- Fechas de desbloqueo retroactivas por umbral. Entrada: umbrales por familia.
with d as (select artist_id, day, sum(plays)::int as plays from public.daily_artist group by 1, 2),
ord as (select artist_id, day, plays, row_number() over (partition by artist_id order by day) as rn,
               sum(plays) over (partition by artist_id order by day) as cum from d),
th_plays(t) as (values (25),(100),(250),(500),(1000),(2000)),
th_days(t)  as (values (15),(30),(60),(100),(200),(365)),
th_streak(t) as (values (3),(5),(7),(14),(21),(30)),
th_peak(t)  as (values (5),(10),(20),(30),(50)),
islands as (select artist_id, (day - rn::int) as grp, min(day) as s, count(*)::int as len from ord group by 1, 2),
art as (select id from public.artists where name = :'artist')
select 'plays' as fam, t as threshold, (select min(day) from ord o where o.artist_id = a.id and o.cum >= t) as unlocked_on from art a, th_plays
union all select 'days', t, (select day from ord o where o.artist_id = a.id and o.rn = t) from art a, th_days
union all select 'streak', t, (select min(s + (t - 1)) from islands i where i.artist_id = a.id and i.len >= t) from art a, th_streak
union all select 'peak', t, (select min(day) from d x where x.artist_id = a.id and x.plays >= t) from art a, th_peak
union all select 'hits25', t, (select (array_agg(cd order by cd))[t] from (
    select min(g.day) as cd from (select group_id, day, sum(plays) over (partition by group_id order by day) as cum
                                  from (select group_id, day, sum(plays) as plays from public.daily_artist_group where artist_id = a.id group by 1, 2) q) g
    where g.cum >= 25 group by g.group_id) z) from art a, (values (1),(3),(5),(10)) as th(t)
order by 1, 2;
```

Fechas de referencia de Yung Beef: 100 reproducciones el **2023-04-28**, 250 el 2023-05-15, 500 el 2023-09-14, 1.000 el 2023-11-26, 2.000 el 2025-01-28; día activo nº 365 el 2024-09-20; racha de 30 días alcanzada el 2023-09-28; primera canción con ≥25 reproducciones el 2024-04-12.

Para las familias restantes (meses, colaboradores, éxitos con 20+, coronas, élite anual, despegue, lealtad) aplicar la misma idea: **ordenar los eventos por fecha y tomar el n-ésimo**.

---

## 7. Reglas de calidad de datos para los logros

### 7.1 Guarda de inicio de historial (descubrimiento)
`first_day` es la fecha de la primera escucha **registrada**. Si cae dentro de los **primeros 30 días del historial** (`min(day) + 30`), no es un descubrimiento real: puede que ya lo escuchara antes de que empezaran los datos. Hoy afecta a **462 artistas** (entre ellos Yung Beef y Kidd Keo, cuya primera escucha es el 15-abr-2023, el primer día del historial). Para ellos **no** se otorgan `artist_takeoff` ni `artist_loyalty`; sí el resto.

### 7.2 Aviso de cobertura
Hay un salto de artistas "nuevos" por año (96 en 2025 frente a 1.196 en 2026): puede indicar cambios en las fuentes de datos. Antes de activar logros de descubrimiento, **consultar** con el usuario si la cobertura histórica es completa.

### 7.3 Duplicados entre fuentes
Si se aplica la deduplicación de reproducciones propuesta en `README-DATOS-COPILOT.md` (3.13), las métricas se recalculan solas con el resto.

### 7.4 Idempotencia y reversibilidad
Recalcular dos veces con los mismos datos produce exactamente el mismo resultado. El sistema **nunca edita** datos originales ni resúmenes.

---

## 8. Modelo de datos

El esquema base está en `db/migrations/005_achievements.sql`; la expansión de métricas de canciones y álbumes está en `db/migrations/006_album_achievements.sql`. Ambos cambios se reflejan en `db/schema.sql`. Activar RLS en todas las tablas (sin políticas), como en las demás.

### 8.1 Tablas

```sql
-- Métricas por artista (resultado de 6.4, una fila por artista con escuchas)
create table artist_metric (
  artist_id bigint primary key references artists(id) on delete cascade,
  name text not null,
  plays bigint not null, active_days int not null, active_months int not null,
  first_day date not null, last_day date not null, days_to_100 int,
  longest_streak int not null, streak_start date, streak_end date,
  peak_day_plays int not null, peak_day date,
  tracks int not null, hit_tracks int not null, gold_tracks int not null,
  collaborators int not null default 0,
  week_wins int not null default 0, month_wins int not null default 0,
  year_top10 int not null default 0, year_wins int not null default 0,
  computed_at timestamptz not null default now()
);

-- Métricas por grupo de canción (análogo; ver 5.4)
create table track_metric (
  group_id bigint primary key references track_group(id) on delete cascade,
  title text not null, artist_names text[] not null,
  plays bigint not null, active_days int not null, active_months int not null,
  longest_streak int not null, streak_start date, streak_end date,
  peak_day_plays int not null, peak_day date, first_day date not null, last_day date not null,
  month_wins int not null default 0, year_wins int not null default 0, year_top10 int not null default 0,
  computed_at timestamptz not null default now()
);

-- Métricas de álbum, identificadas por album_key estable de los rollups
create table album_metric (
  album_id bigint generated by default as identity primary key,
  album_key text primary key, album_name text not null,
  plays bigint not null, active_days int not null,
  first_day date not null, last_day date not null,
  computed_at timestamptz not null default now()
);

-- Una fila por medalla desbloqueada
create table achievement_unlock (
  entity_type text not null check (entity_type in ('artist', 'track', 'album', 'global')),
  entity_id bigint not null,                -- artists.id | track_group.id | album_metric.album_id | 0
  code text not null,                       -- p. ej. 'artist_devotion'
  tier smallint not null check (tier between 1 and 6),
  value numeric not null,                   -- valor de la métrica en el momento del cálculo
  unlocked_on date not null,                -- día local en que se cruzó el umbral
  evidence jsonb not null default '{}'::jsonb,  -- p. ej. {"streak_start":"2023-04-15","streak_end":"2023-06-01"}
  catalog_version int not null,
  detected_at timestamptz not null default now(),
  seen_at timestamptz,                      -- null = aún no mostrado en un aviso
  primary key (entity_type, entity_id, code, tier)
);
create index achievement_unlock_recent_idx on achievement_unlock (detected_at desc);
create index achievement_unlock_entity_idx on achievement_unlock (entity_type, entity_id);
create index achievement_unlock_unseen_idx on achievement_unlock (seen_at) where seen_at is null;

-- Rareza, poseedores y récord por (código, nivel)
create table achievement_stat (
  code text not null, tier smallint not null,
  holders int not null, population int not null, pct numeric(6,3) not null, rarity text not null,
  record_entity_id bigint, record_value numeric,     -- quién tiene el valor máximo
  primary key (code, tier)
);

-- Puntos y nivel por entidad
create table achievement_score (
  entity_type text not null, entity_id bigint not null,
  points int not null, level smallint not null, medals int not null,
  primary key (entity_type, entity_id)
);
create index achievement_score_rank_idx on achievement_score (entity_type, points desc);

-- Estado del cálculo
create table achievement_state (
  id int primary key default 1 check (id = 1),
  catalog_version int not null, computed_for_data_version bigint, computed_at timestamptz
);
```

### 8.2 Catálogo en código (no en la base)
Las **definiciones** (códigos, nombres, umbrales, puntos, textos, iconos, secretos) viven en `core/achievements/catalog.py` como estructuras inmutables y con una constante `CATALOG_VERSION`. Así los umbrales no se desincronizan de la lógica y se pueden probar. Cambiar un umbral ⇒ subir `CATALOG_VERSION` ⇒ recálculo completo (se conservan `seen_at` y `detected_at` de los desbloqueos que siguen vigentes).

```python
@dataclass(frozen=True)
class Tier: level: int; threshold: float          # level 1..6
@dataclass(frozen=True)
class Family:
    code: str; entity: str; name: str; description: str; unit: str; icon: str
    tiers: tuple[Tier, ...]; direction: str = "up"     # "down" para Despegue (≤)
    secret: bool = False; category: str = ""
```

### 8.3 Módulos

```
core/achievements/
  __init__.py
  catalog.py        # familias, umbrales, textos, niveles de artista y de coleccionista
  metrics.py        # SQL de métricas de artistas, canciones, álbumes y biblioteca
  unlocks.py        # SQL de 6.5 para todas las entidades → achievement_unlock
  scoring.py        # puntos, niveles, rareza, récords → achievement_score / achievement_stat
  service.py        # refresh_achievements(cursor, from_day=None), lecturas para la API
scripts/achievements_calibrate.py   # reporte de distribución y propuesta de umbrales (12.1)
```

### 8.4 Cuándo se calcula
- **Completo:** tras `refresh_rollups(...)` (ver `app.py`, aplicar reglas / reconstrucción; `core/rollups.py`) y tras importaciones. Ejecuta metrics → unlocks → scoring en una transacción. Local: las métricas de artistas tardan ~1 s con 108.932 reproducciones; el refresco de resúmenes actual tarda ~19 s, así que **el cálculo de logros no es el cuello de botella**.
- **Incremental:** tras `refresh_days(from_day, tz)` en la ingesta (`core/ingest.py`). Recalcular métricas y desbloqueos solo de artistas, canciones y álbumes afectados desde `from_day`, más las coronas (leen `period_report`, que tiene pocas filas) y siempre `scoring.py` completo (barato: agrupaciones sobre `achievement_unlock`).
- **Tras cada refresco**: `bump_stats_versions(cursor, data=True)` (o `history=True` si hubo reglas) para invalidar la caché de la API.
- **Primer despliegue (relleno inicial):** insertar todos los desbloqueos con `detected_at = unlocked_on` y `seen_at = now()` para **no inundar de avisos**. A partir de ahí, los nuevos llevan `seen_at = null`.
- **Recálculo por cambio de datos o de catálogo:** calcular el conjunto deseado y hacer *diff*: insertar nuevos, borrar los que ya no cumplan (sin aviso), conservar `seen_at`/`detected_at` de los que siguen.

---

## 9. API

Todas bajo `/api/achievements/*`, con la misma autenticación y el mismo patrón de caché por versión (`_cached_query` / `api_cache`, alcance `data`; `history` si dependen solo de periodos cerrados). La clave de caché también incluye la versión del catálogo para no servir una lista de familias obsoleta después de un despliegue. **Solo leen tablas**.

| Endpoint | Para qué | Parámetros |
|---|---|---|
| `GET /api/achievements/overview` | Resumen global: nivel del coleccionista, puntos, medallas, próximos logros (top 6 por cercanía), recientes (últimos 10), medalla más rara | — |
| `GET /api/achievements/catalog` | Catálogo con estadísticas (poseedores, rareza, récord) | `entity=artist\|track\|album\|global` |
| `GET /api/achievements/artist` | Vitrina de un artista: nivel, puntos, familias con nivel/valor/siguiente umbral/progreso/fechas, sellos | `name` (o `artist_id`) |
| `GET /api/achievements/track` | Medallas de una canción | `title`, `artists` |
| `GET /api/achievements/album` | Medallas y progreso de un álbum | `name` |
| `GET /api/achievements/leaders` | Salón de la fama: quién lidera cada familia | `code`, `limit` |
| `GET /api/achievements/recent` | Cronología de desbloqueos | `limit`, `cursor`, `entity` |
| `POST /api/achievements/seen` | Marca avisos como vistos | `{ "until": "2026-12-27T10:00:00Z" }` o `{ "ids": [...] }` |

### 9.1 Ejemplo de respuesta `GET /api/achievements/artist?name=Kidd Keo`

```json
{
  "artist": {"id": 123, "name": "Kidd Keo"},
  "level": {"level": 5, "name": "Superfán", "points": 2030, "next": {"name": "Devoto", "at": 2400, "remaining": 370}, "progress_pct": 69},
  "medals": 31, "families_with_medals": 8,
  "tags": [],
  "families": [
    {"code": "artist_devotion", "name": "Devoción", "unit": "reproducciones", "value": 950,
     "tier": 4, "tier_name": "Platino", "max_tier": 6,
     "next": {"tier": 5, "name": "Diamante", "threshold": 1000, "remaining": 50, "progress_pct": 95},
     "unlocked": [{"tier": 1, "on": "2023-04-17"}, {"tier": 2, "on": "2023-04-28"}],
     "rarity": {"label": "Raro", "pct": 3.7}, "evidence": {}},
    {"code": "artist_streak", "name": "Racha", "unit": "días seguidos", "value": 9, "tier": 3, "tier_name": "Oro",
     "next": {"tier": 4, "name": "Platino", "threshold": 14, "remaining": 5, "progress_pct": 64},
     "evidence": {"streak_start": "…", "streak_end": "…"}}
  ],
  "locked": [{"code": "artist_weekly_crown", "name": "Corona semanal", "value": 0, "next": {"threshold": 1}}],
  "positions": {"all_time": 31, "year": 29, "month": 40, "week": null}
}
```

### 9.2 Reglas
- Las respuestas **no recalculan**; usan `artist_metric`, `achievement_unlock`, `achievement_score`, `achievement_stat`.
- Paginación en `recent` y `leaders`; `catalog` es pequeño (≈ 40 familias).
- Todos los textos del catálogo (nombres, descripciones, unidades) llegan **desde la API** (fuente única en `catalog.py`).
- `positions` reutiliza lo que ya calcula `get_artist_profile` (posiciones actuales); mantener ese cálculo.

---

## 10. Interfaz

Referencia visual: `mss-logros-maqueta.html`. Reutilizar tokens, tipografías y componentes existentes (`public/css/tokens.css`, `components.css`; `public/js/ui/stat-card.js`, `rank-list.js`, `states.js`; 12 px mínimo de texto; 44 px de zonas táctiles; tema claro/oscuro).

### 10.1 Nueva vista «Logros» (pestaña)
- Registrar `public/js/views/achievements.js` en `public/js/views/registry.js` con `id: "achievements"`, `tabId: "tab-achievements"`, `panelId: "panel-achievements"`, `label: "Logros"`, **`scope: "all"`** (los logros son acumulados: no obedecen al filtro de periodo; se muestra la etiqueta "Todo el historial", igual que Historial).
- Añadir pestaña e icono (trofeo/medalla) en `public/index.html`, y navegación inferior en móvil (ya existe para 5 pestañas: **revisar que 6 no se apelmaza**; si no cabe, mover "Descubrir" o usar "Más"; consultar).

Estructura (de arriba abajo):
1. **Resumen del coleccionista:** anillo de nivel (progreso al siguiente), puntos, medallas globales `n/N`, mejor racha.
2. **Próximos logros:** 6 tarjetas con barra de progreso, ordenadas por cercanía (`progress_pct` desc, `remaining` asc). Pulsar abre el detalle.
3. **Segmentado:** `Artistas | Canciones | Sala de trofeos | Secretos`.
   - *Artistas:* salón de la fama por familia (quién lidera cada logro, con su valor) + buscador de artista para abrir su vitrina.
   - *Canciones:* certificaciones y demás familias con las canciones líderes.
   - *Sala de trofeos:* las 8 familias globales con medalla, nivel y fecha.
   - *Secretos:* "???" hasta desbloquear.
4. **Recientes:** cronología de desbloqueos con fecha retroactiva y enlace a la vitrina del artista.

### 10.2 Vitrina en el perfil de artista (sustituye al bloque actual)
En `public/js/main.js` (sección `#profile-achievements`) y la API de perfil:
- **Cabecera:** insignia de nivel, nombre del nivel, puntos, barra hacia el siguiente nivel, sellos (chips).
- **Rejilla de medallas por familia** (una tarjeta por familia): medalla hexagonal del nivel actual, nombre, **escalera de niveles** (6 marcas), valor actual, siguiente umbral con barra de progreso, etiqueta de rareza. Familias sin desbloquear: medalla en gris con la meta del nivel I.
- **Detalle al pulsar:** panel con "cómo se consigue", la **línea de tiempo de cada nivel** (fecha), la evidencia (p. ej. "racha del 15-abr al 1-jun-2023") y los poseedores del récord.
- **Posiciones** (compacto): chips con la posición actual (siempre/año/mes/semana).
- **"Historial de posiciones"** (años top N, canciones en tops anuales, discos): **plegado** al final, sin duplicar lo que ya muestran las medallas. **No borrar** las consultas existentes sin consultar; reducir el recuadro duplicado.
- Altura objetivo en móvil: **≤ 1.400 px** (hoy ~2.880).

### 10.3 Otras integraciones
- **Resumen:** widget "Último logro" y "Próximo logro" (una tarjeta cada uno).
- **Rankings de artistas:** pequeña **insignia de nivel** junto al nombre (solo icono + nivel; tooltip con nombre y puntos). Filtro opcional por nivel.
- **Perfil de canción:** fila de medallas de la canción (certificación primero).
- **Aviso (toast) al desbloquear:** al cargar la app y tras cada sincronización, si hay desbloqueos con `seen_at null`, mostrar un aviso breve (máx. 3 a la vez, el resto agrupado: "+4 logros más") con `role="status"`, sin robar el foco; botón "Ver" lleva a la vitrina. Marcar como vistos con `POST /api/achievements/seen`.
- **Ajustes:** interruptor "Mostrar avisos de logros", botón "Recalcular logros" (con confirmación y estimación de tiempo), versión del catálogo y fecha del último cálculo.

### 10.4 Especificación visual
- **Forma:** medalla hexagonal (SVG o `clip-path`), 56×64 px en tarjeta, 84×96 px en cabecera, 44×50 px en listas. Icono de 26 px en el centro (6 familias → 6 iconos base, ver 10.5).
- **Colores por nivel** (tokens `--tier-1..6-a/-b`, degradado diagonal): Bronce `#c98a56→#7a4a26` · Plata `#d7dde3→#7d8791` · Oro `#f2cf6b→#a8741a` · Platino `#8be8e0→#2b8f9a` · Diamante `#9bbcff→#5b3fd0` · Leyenda `#ff9bd8→#7b2cff` con **brillo animado** (respetar `prefers-reduced-motion`).
- **Estados:** *bloqueada* (gris, 35 % de opacidad, meta visible), *en progreso* (barra + porcentaje), *desbloqueada* (color del nivel + fecha), *récord* (marca de corona si es el máximo de la biblioteca).
- **Nunca solo color:** el nombre del nivel y el valor siempre en texto; la rareza en texto + color; formas de icono distintas por familia.
- **Barra de progreso** con `role="progressbar"`, `aria-valuenow` y texto "950 / 1.000".
- **Tema claro:** usar la variante oscura del degradado para el icono (ver la maqueta) y las etiquetas de rareza con contraste ≥ 4,5:1.
- **Tamaños y espaciado:** rejilla de tarjetas `repeat(auto-fit, minmax(230px, 1fr))`; separación con los tokens `--space-*` de `tokens.css`.
- **Rendimiento:** sin librerías nuevas; SVG inline reutilizable (`<symbol>` + `<use>`); la vitrina de un artista ≤ 14 tarjetas sin imágenes externas.

### 10.5 Iconos sugeridos (SVG propios, trazo 1,8 px)
Devoción ▶ · Constancia calendario · Racha llama · Presencia pulso · Obsesión cohete · Repertorio nota · Éxitos estrella · Coronas corona · Élite anual trofeo · Conexiones eslabón · Despegue cohete/flecha · Lealtad escudo · Regreso flecha circular · Canciones disco · Globales: reproductor, mapa, archivo, calendario, llama, maratón, veterano, corazón.

### 10.6 Accesibilidad
Nombre accesible por medalla: «Devoción, nivel Platino, 950 de 1.000 para Diamante»; lista semántica de tarjetas; foco visible; detalle con `Escape`; avisos con `aria-live="polite"`; ningún significado solo por color; animación desactivable; objetivos táctiles ≥ 44 px.

---

## 11. Mejoras colaterales (sinergia con lo existente)

1. **Absorber "Hitos"** (Historial / `get_milestones`): los hitos de reproducciones/artistas/días pasan a ser medallas globales con fecha retroactiva; mantener el endpoint hasta migrar la interfaz y **consultar** antes de retirar el bloque.
2. **Nivel visible en toda la app:** insignia de nivel en rankings, perfil, búsqueda y listas de colaboraciones.
3. **"Cronología de logros"** en Historial (opcional): enlaza cada desbloqueo con su fecha.
4. **Retos mensuales (fase opcional):** 3 retos al mes generados con plantillas (p. ej. «Descubre 10 artistas nuevos», «Escucha 7 días seguidos a un artista», «Lleva una canción a 25 reproducciones»), con progreso, y un **punto extra** al cumplirlos. No cuentan para el nivel del artista; sí para el del coleccionista. Persistir en `achievement_challenge` (código, periodo, objetivo, progreso, completado_en).
5. **Tarjeta compartible (opcional):** imagen del artista (nivel + 6 medallas principales) generada en el navegador (canvas) para descargar.
6. **Resumen semanal:** «Esta semana desbloqueaste 4 medallas» en la pestaña Resumen.
7. **Búsqueda/filtros:** en "Artistas", filtrar por familia, nivel, rareza, y "más cerca de desbloquear".
8. **Exportar logros** (JSON/CSV) desde Ajustes.
9. **Coherencia con la limpieza de datos:** el panel de revisión de Ajustes puede mostrar el **impacto en logros** de cada unión de alias o de canciones antes de aplicarla («esta unión desbloquearía 3 medallas de X»).
10. **Pruebas visuales:** extender `scripts/visual_smoke.py` con la vista Logros y la vitrina.

---

## 12. Calibración y pruebas

### 12.1 Script de calibración `scripts/achievements_calibrate.py`
Solo lectura. Para cada familia imprime: distribución (percentiles), poseedores por nivel, % de la población, rareza resultante, y avisa si algún nivel queda **fuera de la banda objetivo**:

| Nivel | Banda de rareza objetivo |
|---|---|
| I Bronce | 15 – 50 % |
| II Plata | 5 – 25 % |
| III Oro | 2 – 12 % |
| IV Platino | 0,5 – 6 % |
| V Diamante | 0,1 – 3 % |
| VI Leyenda | < 1 % |

(Algunas familias —coronas, Despegue, Lealtad— son raras por naturaleza y pueden salirse de la banda; se marcan "excepción documentada".) Debe proponer umbrales para `artist_comeback`, los sellos y los secretos antes de fijarlos. **Consultar** antes de cambiar umbrales.

### 12.2 Valores de referencia (tests de oro)
Cargar el CSV en una base de prueba (como hice con `/tmp/load_csv.py`: `artists`, `tracks`, `track_artists`, `plays` + `refresh_rollups('America/Bogota')`) y comprobar, **con tolerancia ±2 %** (los datos cambian al limpiar), estos valores. Los tests de oro se **omiten** (`skip`) si el CSV no está.

- Artistas por nivel: Oyente 2.033 · Curioso 307 · Aficionado 151 · Fan 144 · Superfán 84 · Devoto 30 · Leyenda 4.
- Top por puntos: Yung Beef 7.120 · Duki 5.385 · Capo Plaza 4.695 · MDA 4.600 · Shiva 4.335 · Gloosito 4.110 · Cruzzi 3.885 · Lil Uzi Vert 3.435.
- Kidd Keo: 2.030 puntos, nivel Superfán, 31 niveles de medalla en 8 familias.
- Medallas de artistas desbloqueadas en total: **12.733**; artistas con al menos una: **1.396**.
- Poseedores por familia y nivel: la columna "Poseedores hoy" de 5.1 y 5.4.
- Globales: 2.280 puntos, nivel Virtuoso.

### 12.3 Pruebas unitarias e integración (`tests/test_achievements.py`, `tests/*.test.mjs`)
- Catálogo: umbrales estrictamente crecientes (decrecientes en `down`), niveles 1–6, códigos únicos, puntos.
- Métricas con un conjunto pequeño y conocido (rachas, huecos, récord diario, periodos cerrados, año en curso excluido).
- Fechas de desbloqueo (umbral cruzado el día correcto; racha = inicio + N − 1).
- **Idempotencia**: dos refrescos seguidos no cambian nada ni duplican `detected_at`.
- **Incremental ≡ completo:** tras ingerir un lote, el resultado equivale a un recálculo completo.
- **Diff:** al unir dos artistas se conservan `seen_at` de lo que sigue vigente.
- **Relleno inicial** con `seen_at` informado (sin avisos).
- Puntos/niveles/rareza (bordes de cada banda).
- **Guarda** de inicio de historial (7.1).
- API: forma del JSON, caché por versión (se invalida con `data_version`), `POST seen`.
- JS: render de medalla/tarjeta/escalera, progreso, estados bloqueado/en progreso/desbloqueado, accesibilidad (nombre accesible), toast agrupado.
- Humo visual: vista Logros y vitrina en 390, 820 y 1440 px, claro y oscuro, sin desbordes ni textos superpuestos (usar la auditoría de `visual_smoke.py`).

---

## 13. Plan por fases (prompts listos)

### Fase 0 · Catálogo y calibración (sin cambios de datos)
> Lee `README-LOGROS-COPILOT.md`. Crea `core/achievements/catalog.py` con las familias, umbrales, puntos, niveles y textos de la sección 5 y `CATALOG_VERSION = 1`. Crea `scripts/achievements_calibrate.py` (solo lectura) que imprima distribuciones, poseedores por nivel y rarezas y marque lo que salga de las bandas de 12.1. Añade tests del catálogo. **No toques la base de datos ni la interfaz.** Pregúntame antes de cambiar cualquier umbral.

### Fase 1 · Backend: métricas, desbloqueos y puntuación
> Implementa la sección 8: migración `004_achievements.sql` (+ `schema.sql`) con RLS; `metrics.py` con el SQL de 6.4 (artistas) y su equivalente para canciones y globales; `unlocks.py` con el SQL de 6.5 generalizado a todas las familias; `scoring.py` (puntos, niveles, rareza, récords); `service.refresh_achievements`. Engánchalo tras `refresh_rollups` (completo) y tras `refresh_days` (incremental) y haz el **relleno inicial** con `seen_at = now()`. Aplica la guarda de 7.1. Tests: 12.3. Verifica con los valores de 12.2. **Pregúntame antes de ejecutar nada contra producción.**

### Fase 2 · API
> Implementa la sección 9 con caché por versión y las pruebas de contrato. Añade `GET /api/achievements/artist` leyendo solo tablas. No cambies todavía `artist-profile`.

### Fase 3 · Interfaz: componentes y vitrina
> Implementa `public/js/ui/medal.js`, `achievement-card.js`, `level-badge.js`, `tier-ladder.js`, `toast.js` y `public/css/achievements.css` con los tokens de 10.4 siguiendo `mss-logros-maqueta.html`. Reemplaza el bloque "Logros y posiciones" del perfil de artista por la vitrina de 10.2, **conservando** las posiciones en formato compacto. **Pregúntame antes de eliminar las consultas o listas antiguas.**

### Fase 4 · Vista «Logros» e integraciones
> Crea la vista `achievements` (10.1) con "Próximos logros", salón de la fama, sala de trofeos, secretos y recientes; widget en Resumen; insignia de nivel en rankings; avisos al desbloquear y su opción en Ajustes (10.3).

### Fase 5 · Canciones, globales, sellos y secretos
> Completa `track_*`, `global_*`, sellos (5.2) y secretos (5.3), usando el script de calibración para fijar los umbrales pendientes. Consúltame los umbrales propuestos antes de activarlos.

### Fase 6 (opcional) · Retos mensuales, tarjeta compartible y exportación
> Implementa los puntos 4, 5 y 8 de la sección 11 si lo apruebo.

---

## 14. Decisiones pendientes (consultar al usuario)

1. ¿La pestaña se llama **«Logros»**? ¿Añadirla como sexta pestaña o reorganizar la navegación móvil?
2. ¿Nombres de niveles de medalla (Bronce…Leyenda) y de **niveles de artista** (Oyente…Leyenda) tal como están?
3. ¿Puntos por nivel y cortes de nivel (4.1, 4.2, 4.4)? ¿Se acumulan o cuenta solo el nivel más alto?
4. ¿Contar **todos los créditos** (principal + featuring) o solo principales para las medallas de artista? (propuesta: todos, como el resto de la app)
5. ¿Mostrar **rareza** (porcentaje de tu biblioteca)?
6. Umbrales marcados como *calibrar* (Regreso, sellos, secretos, canciones del mes/año).
7. ¿Retirar el bloque antiguo del perfil o mantener "Historial de posiciones" plegado?
8. ¿Los **Hitos** de Historial se migran a logros globales?
9. ¿Activar retos mensuales, tarjeta compartible y exportación (fase 6)?
10. Logros de **descubrimiento**: confirmar si la cobertura histórica es completa (7.2).

---

## 15. Criterios de aceptación

| Criterio | Cómo comprobarlo |
|---|---|
| Un solo cálculo de verdad | Las pantallas no consultan `plays`; solo leen `achievement_*` y `artist_metric` |
| Resultados de referencia | Los valores de 12.2 se cumplen (±2 %) con el CSV |
| Retroactivo | Cada medalla muestra fecha de desbloqueo coincidente con el SQL de 6.5 |
| Estable | Dos refrescos seguidos no cambian nada; incremental ≡ completo |
| Sin avisos masivos | El relleno inicial no produce avisos; solo los desbloqueos nuevos |
| Rareza coherente | Cada (familia, nivel) cae en su banda o está documentado como excepción |
| Rápido | Vitrina de artista < 100 ms de API en caché; < 300 ms sin caché; refresco incremental < 2 s |
| Vitrina compacta | Altura en móvil ≤ 1.400 px (hoy ~2.880); sin listas duplicadas |
| Accesible | Nombre accesible por medalla, contraste ≥ 4,5:1 en claro y oscuro, objetivos ≥ 44 px, `prefers-reduced-motion` |
| Visual | Coincide con `mss-logros-maqueta.html` (forma, colores por nivel, progreso, rareza) |
| Consultado | Ningún umbral, nombre o borrado se cambió sin aprobación del usuario |

---

## 16. Notas y límites

- Los números salen de analizar `reproducciones.csv` (108.932 reproducciones) cargado en el esquema real v15.6 de PostgreSQL 16 y comparados con un cálculo independiente en pandas. Con datos reales de producción pueden variar ligeramente (limpieza de alias y canciones).
- **No probado:** el rendimiento en Supabase, los sellos horarios, los secretos, "Regreso", las coronas de canciones y la vista en Safari/iOS.
- La maqueta es una referencia visual estática; los textos "¡Nuevo logro!" y los porcentajes de rareza de ejemplo son ilustrativos salvo los marcados con datos reales.
- Las fechas de desbloqueo usan el día local; si se cambia `APP_TIMEZONE`, hay que recalcular todo.
