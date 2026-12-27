# PLAN.md — Last.fm Stats Lite (uso personal)

> **Copilot:** este archivo reemplaza cualquier plan anterior (`PLAN.md` viejo y `PLAN_ENMIENDA_1.md`, ya descartados). Léelo completo antes de cada tarea y vuelve a consultarlo si hay dudas. Trabaja **un hito a la vez** (sección 9), sin adelantarte. Si falta información, pídela; no la inventes. Al terminar un hito: resume qué hiciste, cómo probarlo, y marca su casilla en la sección 11 **solo si se cumplió su criterio de aceptación**.

---

## 1. Qué es y qué NO es

**Es:** una app personal y sencilla que toma mi export de Last.fm (CSV), **normaliza títulos y artistas**, guarda el resultado en **Supabase (Postgres)** y muestra **estadísticas** en un dashboard desplegado en **Vercel**.

**Un solo usuario (yo).** Prioridad: MVP funcionando pronto, con lo mínimo necesario.

**Fuera del MVP (no implementar todavía):** Pano Scrobbler en vivo, MusicBrainz/Genius/Discogs, duraciones reales, países/idiomas/géneros, cola de revisión interactiva, app móvil, IA local, tareas programadas (cron), Alembic/ORM, multiusuario.

---

## 2. Arquitectura (simple)

```
CSV (export de Last.fm, en data/, fuera de Git)
   │  python local: normaliza + carga
   ▼
Supabase Postgres  ◄── lectura ── Vercel (FastAPI: JSON + una página HTML con gráficos)
```

- **Todo el procesamiento pesado y la normalización corren en mi PC** con scripts Python. Vercel solo **lee** y muestra.
- Para actualizar datos: bajo un export nuevo y vuelvo a correr el script de carga (es idempotente).
- Python 3.12, sin ORM: `psycopg` (v3) con SQL directo. Un único lenguaje para todo.

### Estructura del repositorio (plana, a propósito)

```
/
├─ PLAN.md
├─ README.md
├─ app.py                  # FastAPI. DEBE estar en la raíz con este nombre (Vercel lo detecta solo)
├─ public/index.html       # dashboard (HTML + JS + Chart.js)
├─ core/
│  ├─ __init__.py
│  ├─ normalize.py         # lógica pura: sin base de datos, sin red
│  ├─ stats_sql.py         # consultas SQL de estadísticas
│  └─ rules/
│     ├─ known_artists.txt     # nombres que contienen separadores (dúos reales)
│     ├─ artist_overrides.csv  # raw_artist -> artistas exactos (separados por |)
│     ├─ track_overrides.csv   # raw_artist + raw_title -> título y artistas exactos
│     ├─ artist_aliases.csv    # alias -> nombre canónico
│     └─ title_noise.txt       # regex de ruido a quitar de títulos/álbumes
├─ scripts/
│  ├─ preview.py           # normaliza el CSV y escribe out/ (sin tocar la base)
│  ├─ import_csv.py        # carga a Supabase (idempotente)
│  └─ check_db.py
├─ db/schema.sql
├─ data/                   # el CSV vive aquí (en .gitignore y .vercelignore)
├─ out/ y reports/         # salidas generadas (en .gitignore)
├─ tests/
├─ requirements.txt        # SOLO lo que corre en Vercel: fastapi, psycopg[binary], uvicorn
├─ requirements-dev.txt    # pytest, ruff
├─ .env.example
├─ .gitignore
└─ .vercelignore           # data/, tests/, scripts/, out/, reports/
```

Importante: **layout plano** (sin `src/`), y el módulo `core/` se importa desde `app.py` y desde los scripts.

---

## 3. Reglas de diseño

1. **Lo crudo nunca se pierde:** `plays` guarda el texto original; lo normalizado vive en tablas derivadas que se pueden reconstruir.
2. **Todo reprocesable e idempotente:** correr `import_csv.py` dos veces no duplica nada; cambiar reglas y volver a correr actualiza lo derivado.
3. **Las correcciones manuales son archivos** en `core/rules/` (texto/CSV versionados), no una interfaz. Mi flujo de corrección: miro los reportes, edito un archivo de reglas, reejecuto.
4. **Conteo:** un tema con varios artistas cuenta **una reproducción completa para cada artista** (principales y featurings).
5. **Zona horaria:** guardar en UTC; agrupar por día/semana/mes con `APP_TIMEZONE` (por defecto `America/Bogota`). Semana de viernes a jueves, siguiendo el calendario de Billboard.
6. Unicode intacto: leer UTF-8 (tolerar BOM), normalizar a NFC, no eliminar emoji, kana ni símbolos.
7. **Acceso público de solo lectura:** el dashboard y los endpoints GET de estadísticas exponen el historial públicamente, sin clave. Los cambios en Ajustes y el registro técnico de ingesta siguen protegidos por `APP_API_KEY`; la ingesta de Pano y el cron usan sus tokens separados. **RLS activado** en todas las tablas sin políticas. Ningún secreto en Git ni en logs; errores genéricos (sin cadenas de conexión).

---

## 4. Esquema de base de datos (`db/schema.sql`)

```sql
create table tracks (
  id          bigserial primary key,
  raw_artist  text not null,
  raw_album   text,
  raw_title   text not null,
  title       text not null,          -- título limpio
  album       text,                   -- álbum limpio (null si es sencillo/vacío)
  review_reason text,                 -- null si todo bien
  unique nulls not distinct (raw_artist, raw_album, raw_title)
);

create table plays (
  id          bigserial primary key,
  played_at   timestamptz not null,   -- desde `uts` (epoch segundos, UTC)
  track_id    bigint not null references tracks(id),
  unique (played_at, track_id)
);
create index plays_played_at_idx on plays (played_at);
create index plays_track_idx on plays (track_id);

create table artists (
  id        bigserial primary key,
  name      text not null,            -- nombre canónico
  name_key  text not null unique      -- minúsculas, sin acentos, espacios colapsados
);

create table track_artists (
  track_id  bigint not null references tracks(id) on delete cascade,
  artist_id bigint not null references artists(id),
  role      text not null check (role in ('primary','featuring')),
  position  smallint not null,
  primary key (track_id, artist_id)
);
create index track_artists_artist_idx on track_artists (artist_id);

alter table tracks enable row level security;
alter table plays enable row level security;
alter table artists enable row level security;
alter table track_artists enable row level security;
```

`tracks`, `artists` y `track_artists` son **derivadas** (se recalculan en cada carga). `plays` es el registro de verdad (un `played_at` + la canción cruda a la que apunta).

---

## 5. Normalización (`core/normalize.py`)

Función pública, pura y testeable:

```python
normalize_track(raw_artist, raw_album, raw_title, rules) -> NormalizedTrack
# NormalizedTrack: title, album, artists=[(name, role, position)], review_reason
```

### 5.1 Título y álbum
1. Quitar ruido con las expresiones de `title_noise.txt`: *Official Video / Official Music Video / Official Audio / Lyric Video / Lyrics / Visualizer / Video Oficial / Audio Oficial / Letra / Official Karaoke Lyric Video*, en paréntesis o corchetes; también `HD` y `4K` sueltos al final, `|| LETRA`, y sufijos de lyric video configurados.
2. **No** quitar: `Remix`, `Live`, `Sped Up`, `Slowed`, `Acoustic`, `Remaster`, `Deluxe`, etc. Normalizar `Remix`/`RMX` al sufijo `(Remix)`; si el título ya contiene paréntesis, usar `[Remix]`. La versión remix debe seguir siendo distinta del original.
3. **Featurings en el título:** `(con X)`, `(Con X y Y)`, `(feat. X)`, `(ft. X)`, `(featuring X)`, `(with X)` (también entre corchetes o tras un guion). Sacar los nombres, separarlos con los mismos separadores de artistas y quitarlos del título.
4. **Productores (no son artistas):** `(con prod. X)`, `(prod. X)`, `(prod by X)`, `(produced by X)`. Quitarlos del título y descartarlos, incluso si un dato los etiqueta erróneamente como `(feat. Prod by X)`.
5. Álbum: aplicar la misma limpieza; vacío → `NULL`; si el álbum es igual al título (sin distinguir mayúsculas, tras limpiar) es un sencillo → `NULL`.
6. Quitar un prefijo `artistas - ` de estilo YouTube solo cuando los artistas del prefijo coincidan exactamente (sin importar el orden) con los artistas principales del campo artista. No eliminar guiones dentro de palabras ni títulos como `Koro-sensei`.
7. Para el formato `artista, artista, ... - título`, extraer como artistas principales los nombres separados por coma y el texto tras el guion como título, solo si los artistas del campo crudo están incluidos en esa lista.

### 5.2 Artistas (algoritmo)
Antes del algoritmo, una coincidencia exacta de `raw_artist` + `raw_title` en `track_overrides.csv` puede sustituir el título y los artistas de una pista puntual; usarlo para correcciones de canales que re-suben canciones, no como regla global del artista.
1. Si `raw_artist` coincide (sin distinguir mayúsculas) con una entrada de `artist_overrides.csv` → usar exactamente esa lista y terminar el paso.
2. Quitar créditos de productor dentro del campo artista (`Prod by X`, `prod. X`).
3. **Proteger nombres conocidos:** sustituir por marcadores temporales los nombres de `known_artists.txt` (más largos primero, sin distinguir mayúsculas). Ejemplos: `Natos y Waor`, `K y B`, `Takagi & Ketra`, `Simon & Garfunkel`, `Tyler, The Creator`, `Earth, Wind & Fire`, `AC/DC`.
4. **Separar** por: `, ` · ` y ` · ` Y ` · ` e ` · ` & ` · ` x ` · ` and `. **No** separar por `/`.
5. Recortar espacios, descartar vacíos, restaurar los nombres protegidos.
6. Añadir los featurings del título (rol `featuring`) si no están ya (comparar por `name_key`).
7. **Nombre canónico:** si el alias está en `artist_aliases.csv`, usar ese; si no, la variante de mayúsculas más frecuente en todo el CSV para ese `name_key`.
8. Primer artista del campo = posición 0; el orden se conserva.
9. Quitar sufijos de canal `- Tema` y `- Topic` según las reglas de `title_noise.txt`, antes de resolver el nombre canónico.

### 5.3 Marcas de revisión (`review_reason`)
Marcar (sin bloquear la carga) cuando: el título tiene forma `X - Y` y `X` no coincide con ningún artista de la fila (caso `Freeze Corleone` / `Desiigner - A COLORS SHOW`); artista o título quedan vacíos; algún artista resultante tiene un solo carácter; el artista original contiene ` y `/`&` y el resultado es un único nombre desconocido.

### 5.4 Reportes (los genera `scripts/preview.py` y `import_csv.py`)
- `reports/review_tracks.csv`: canciones con `review_reason`.
- `reports/artist_splits.csv`: cada `raw_artist` que se separó, con su resultado propuesto y nº de reproducciones, ordenado de mayor a menor. **Es la herramienta principal de corrección:** reviso la lista, y para cada error añado una línea a `known_artists.txt` o `artist_overrides.csv`.
- `reports/artists_all.csv`: artistas finales con nº de reproducciones.
- `reports/top_tracks.csv`: canciones agrupadas por `track_mbid` cuando existe; si no, por título normalizado y conjunto de artistas, ignorando el orden.
- `reports/track_match_review.csv`: coincidencias posibles no fusionadas automáticamente, como créditos de artista incompletos o `track_mbid` en conflicto.
- `reports/artist_name_candidates.csv`: variantes extraídas de todos los campos de artista, incluso colaboraciones. `artist_mbid` solo se usa como evidencia cuando el campo tiene un artista principal; las similitudes de formato son pistas, no fusiones automáticas.

### 5.5 Qué traen mis datos reales (el CSV exportado)
Columnas: `uts, utc_time, artist, artist_mbid, album, album_mbid, track, track_mbid`. Usar **`uts`** como `played_at`; ignorar `utc_time`. Texto entre comillas; vacíos → `NULL`.

Patrones observados que las reglas deben cubrir: artistas unidos con `, `, `y`/`Y` y `e`, dúos reales con `y` en el nombre (`Natos y Waor`, `K y B`), featurings como `(con X)` y `(with X)` (conservador), productores aunque estén mal rotulados como featuring, álbum igual al título o vacío, ruido de YouTube en título y álbum, variantes de mayúsculas del mismo artista, nombres estilizados (`QUE /\/\AL`, `M&M's`, emoji, kana) y repeticiones legítimas de la misma canción con distinto `uts`.

### 5.6 Casos de prueba obligatorios (`tests/test_normalize.py`)

| artista crudo | título crudo | título limpio | artistas | featuring / notas |
|---|---|---|---|---|
| `Duki y Khea` | `Super Gotenks` | `Super Gotenks` | Duki, Khea | |
| `KHEA, Recycled J y Fuego` | `PIDEMELO` | `PIDEMELO` | KHEA, Recycled J, Fuego | |
| `Natos y Waor, Recycled J y Hijos de la Ruina` | `Nosotros` | `Nosotros` | Natos y Waor, Recycled J, Hijos de la Ruina | dúo real, vía `known_artists.txt` |
| `Beny Jr, Morad y K y B` | `Sigue` | `Sigue` | Beny Jr, Morad, K y B | proteger el dúo real, no separar K y B |
| `Gloosito` | `Homenaje (con Baby Pantera)` | `Homenaje` | Gloosito | Baby Pantera |
| `Escomar` | `Fratello mio (con Baby Gang y Simba La Rue)` | `Fratello mio` | Escomar | Baby Gang, Simba La Rue |
| `Rondodasosa y Nko` | `MOVIE (con Central Cee)` | `MOVIE` | Rondodasosa, Nko | Central Cee |
| `Goa, Yung Beef y Sar1m` | `POBRE DIABLA (con prod. antoac)` | `POBRE DIABLA` | Goa, Yung Beef, Sar1m | antoac descartado |
| `Mda y Prod by Ice G` | `Mozart` | `Mozart` | Mda | Ice G descartado |
| `The Kid LAROI` (álbum `SLEEP (Official Audio)`) | `SLEEP (Official Audio)` | `SLEEP` | The Kid LAROI | álbum → NULL |
| `Mda y Yung Naik` | `QUE /\/\AL` | `QUE /\/\AL` | Mda, Yung Naik | no separar por `/` |
| `Duki Y Neo Pistea` | `Diabla Soy Tu Fanático` | igual | Duki, Neo Pistea | `Y` mayúscula |
| `Freeze Corleone` | `Desiigner - A COLORS SHOW` | igual | Freeze Corleone | `review_reason` no nulo |
| `Future` | `Life Is Good (con Drake)` | `Life Is Good` | Future | Drake |
| `Offset y Future` | `BROAD DAY` | igual | Offset, Future | |

Cada bug nuevo que encuentre se convierte primero en un caso de prueba.

Casos adicionales del refinamiento del normalizador: alias explícitos para rebrands aprobados; sufijos `- Tema`/`- Topic`; eliminación cautelosa de prefijos YouTube solo con coincidencia exacta de artistas; huellas de canción insensibles al orden; reglas seguras aprobadas del documento de propuestas (sin aplicar casos marcados para confirmar); e informes para variantes/conflictos de `track_mbid` y posibles nombres alternativos.

---

## 6. Estadísticas del MVP (`core/stats_sql.py`)

Todas aceptan un rango: `from`/`to` (fechas inclusivas en `APP_TIMEZONE`) o un preset `range=today|week|7d|30d|month|year|all`. Por defecto `all`.

1. **Resumen:** reproducciones, canciones/artistas/álbumes únicos, fechas de primera y última escucha, días activos, duración del historial en días, promedios por día activo y por día del historial, mediana diaria, repeticiones posteriores a la primera escucha y top 1 de artista/canción/álbum.
2. **Rankings:** artistas por reproducciones, días escuchados, canciones y álbumes; canciones y álbumes por reproducciones o días escuchados. Para artistas, filtro `role=all|primary|featuring`. Todos los resultados se pueden recorrer con paginación y tamaño de página ajustable.
3. **Línea de tiempo:** reproducciones, artistas, canciones y álbumes por día, semana, mes o año.
4. **Actividad:** reproducciones por hora y día de semana, mapa hora × día, y comparación de promedios diarios activos entre semana y fin de semana.
5. **Artistas nuevos por mes** (primer mes en que aparece cada artista).
6. **Rachas:** mayor racha de días consecutivos con reproducciones y top 10 de rachas por artista.
7. **Récords:** día, mes, año, hora y día de semana con más actividad; día con más artistas distintos.
8. **Recap anual:** reproducciones, días activos y diversidad de artistas/canciones/álbumes, más artista, canción y álbum top de cada año.
9. **Obsesiones:** canciones con más reproducciones en un solo día (top).
10. **Colaboraciones:** artistas con más featurings y los pares de artistas que más aparecen juntos.
11. **Recientes:** últimas N reproducciones con título, álbum y artistas normalizados.
12. **Tiempo escuchado real:** no calcularlo; el CSV no incluye duraciones. La duración de una sesión solo expresa el intervalo entre el primer y último scrobble de esa sesión, no minutos reales de música.
13. **Informes históricos:** resumen por semana (viernes a jueves), mes, trimestre y año, con reproducciones, días activos, variedad y artistas/canciones/álbumes principales. Se calculan desde el historial existente y no se guardan snapshots.
14. **Consistencia por periodo:** artistas ordenados por cuántas semanas completas de viernes a jueves o meses completos lideraron en reproducciones; se excluye el periodo en curso y los empates se resuelven de forma determinista por nombre.
15. **Calendario de actividad:** actividad diaria, días sin escuchas y rachas dentro del intervalo cubierto por el rango seleccionado; no se cuentan días anteriores a la primera ni posteriores a la última escucha como inactividad.
16. **Sesiones:** agrupar scrobbles separados por menos de 30 minutos; mostrar cantidad, promedio, sesión más larga por intervalo entre scrobbles y hora de inicio habitual. El intervalo no se presenta como tiempo real escuchado.
17. **Descubrimiento, repetición y concentración:** porcentaje de reproducciones que coincide con la primera escucha registrada de al menos un artista, repeticiones posteriores, proporción de escuchas con artistas del top 10 y artistas con una sola canción distinta.
18. **Vida de artistas:** primera/última escucha y regresos tras una pausa de 30 días; lista de alertas para artistas sin escuchar durante 90 días.
19. **Eras y obsesiones:** líder por semana (viernes a jueves), mes y trimestre; rankings de semanas/meses liderados; canción más repetida en un día o ventana móvil, y maratones de reproducciones consecutivas de un artista.
20. **Red de colaboraciones:** featurings, pares más frecuentes, artistas con más colaboradores distintos y artistas escuchados solo como invitados.
21. **Comparativas y hitos:** mes/año actual frente al mismo tramo anterior, reproducción 10.000 y tiempo hasta la reproducción 100 de cada artista.
22. **Álbumes y calidad:** canciones distintas por álbum, canciones/reproducciones pendientes de revisión y alias aplicados a nombres canónicos.
23. **Proyección:** fecha lineal estimada para llegar a 100.000 reproducciones, basada en el promedio histórico; se etiqueta como proyección, no como predicción.

Estas métricas usan únicamente los scrobbles normalizados ya disponibles. No se consultan APIs externas ni se inventan duraciones, géneros, países u otros datos ausentes.

### API (solo lectura, `app.py`)
`GET /api/health` (abierto; responde 200 si la base responde y 503 con mensaje genérico si no) · `/api/summary` · `/api/top?entity=artist|track|album&role=&metric=&limit=&offset=` · `/api/timeline?by=day|week|month|year` · `/api/activity` · `/api/records` · `/api/recap` · `/api/report-history?period=week|month|quarter|year` · `/api/period-leaders?period=week|month` · `/api/new-artists` · `/api/streaks` · `/api/obsessions?period=day|week` · `/api/collabs` · `/api/recent?limit=` · `/api/sessions` · `/api/artist-lifecycle` · `/api/inactive-artists` · `/api/marathons` · `/api/comparisons` · `/api/milestones` · `/api/data-quality`.
Los endpoints GET de estadísticas son públicos y de solo lectura. Las mutaciones de Ajustes y el registro técnico de ingesta requieren `X-API-Key: <APP_API_KEY>`. Respuestas JSON, errores uniformes, parámetros validados.

### Conexión a la base desde Vercel
`psycopg.connect(DATABASE_URL, prepare_threshold=None)` con la URL del **pooler en modo transacción**, `sslmode=require`, una conexión por petición (sin pools grandes). Los scripts locales usan la URL del **pooler en modo sesión** o la directa (`DATABASE_URL_ADMIN`).

---

## 7. Dashboard (`public/index.html`)

Una sola página, HTML + JS sin build, con Chart.js desde un CDN (cdnjs o jsdelivr, versión fija). Seguir el manual de identidad visual: bosque `#0B1F17`, pino `#14382A`, esmeralda `#17B26A`, menta `#8FE3B2`, marfil `#F4F1E8` y oro `#D9B66B` solo para récords/favoritos; Fraunces en titulares/cifras, Inter en interfaz, logo de ecualizador circular, radios de 20 px en tarjetas y botones tipo píldora. Ofrecer modos oscuro y claro.

La consulta no requiere clave; el contenido de estadísticas e historial es público. Organizar el contenido en pestañas; selector de rango (presets + fechas personalizadas) y controles de ranking se actualizan automáticamente. Permitir navegar rankings completos por páginas, alternar entre tamaños 10/20/50/100 y consultar el recap del año en curso, informes históricos semanal/mensual/trimestral/anual y el informe general. Incluir calendario de actividad, gráficos de evolución y hábitos, mapa horario, récords, descubrimientos, rachas, obsesiones, colaboraciones, sesiones, comparativas, hitos, calidad y recientes. El recap se puede compartir como texto desde el navegador. Evitar truncar nombres y títulos; debe verse bien en laptop y celular, con animaciones discretas y respeto por `prefers-reduced-motion`. Toda cifra debe llevar nombre/unidad y periodo; no inventar duración real, géneros ni datos que el esquema no contiene.

---

## 8. Despliegue

1. **Supabase:** proyecto nuevo (o limpiar las tablas del intento anterior: la base está vacía). Ejecutar `db/schema.sql` en el SQL Editor. Copiar: *Transaction pooler* (para Vercel) y *Session pooler* o *Direct* (para scripts locales). El usuario del pooler es `postgres.[PROJECT-REF]`.
2. **Variables** (`.env` local; en Vercel: Settings → Environment Variables): `DATABASE_URL` (pooler transacción), `DATABASE_URL_ADMIN` (solo local), `APP_API_KEY` (solo para operaciones administrativas), `APP_TIMEZONE`.
3. **Vercel:** importar el repo de GitHub (privado). `app.py` en la raíz con `app = FastAPI()` es el entrypoint por defecto. `requirements.txt` solo con dependencias de runtime. `.vercelignore` excluye `data/`, `tests/`, `scripts/`, `out/`, `reports/`.
4. La app **no ejecuta migraciones** ni importaciones: eso se hace desde mi PC.
5. Probar `GET /api/health` en el dominio de producción (en el plan Hobby los previews piden login de Vercel).

---

## 9. Hitos (en este orden)

### M0 — Base del repo y base de datos
Estructura de la sección 2, `.gitignore` (incluir `data/`, `.env`, `out/`, `reports/`), `.env.example`, `db/schema.sql` aplicado en Supabase, `scripts/check_db.py`.
**Aceptación:** `check_db.py` conecta y lista las 4 tablas vacías con RLS activo.

### M1 — Normalizador sin base de datos (el hito más importante)
`core/normalize.py` + reglas iniciales en `core/rules/` + `scripts/preview.py <csv>` que genera `out/normalized_preview.csv` y los reportes de la sección 5.4. Pruebas de la sección 5.6.
**Aceptación:** las pruebas pasan; el preview corre sobre mi CSV completo en segundos; revisaré los reportes y ajustaremos reglas hasta que los errores restantes sean pocos.

### M2 — Carga a Supabase
`scripts/import_csv.py <csv>`: lee el CSV, inserta/actualiza `tracks` y `plays` por lotes (`on conflict do nothing`/`do update`), recalcula `artists` y `track_artists` en una transacción, imprime un resumen (filas del CSV, reproducciones nuevas, duplicadas, canciones únicas, artistas únicos).
**Aceptación:** el total de `plays` = filas del CSV; ejecutarlo dos veces no cambia los conteos; las repeticiones reales de una canción se conservan.

### M3 — Estadísticas, API y dashboard desplegados
`core/stats_sql.py`, `app.py`, `public/index.html`; probar local con `uvicorn app:app --reload` y luego desplegar.
**Aceptación:** en Vercel, `/api/health` da 200; el dashboard y los endpoints GET de estadísticas funcionan sin clave y muestran todas las estadísticas de la sección 6 con rangos personalizados; las operaciones administrativas y el registro técnico de ingesta siguen respondiendo 401 sin `APP_API_KEY`.

### M4 — Cierre del MVP
`README.md` con: cómo actualizar datos (bajar export nuevo → `import_csv.py`), cómo editar reglas, cómo desplegar.

---

## 10. Después del MVP (en este orden, solo cuando lo pida)

1. Ingesta en vivo desde Pano Scrobbler (endpoint compatible con ListenBrainz reutilizando `core.normalize`).
2. Enriquecer con MusicBrainz (duraciones reales, país del artista, géneros).
3. Cola de revisión en el dashboard.
4. App móvil sobre la misma API.
5. Créditos reales (Genius/Discogs), idioma, país de residencia.
6. IA local para preguntas sobre las reproducciones.

---

## 11. Progreso

- [x] M0 — Base del repo y base de datos
- [x] M1 — Normalizador sin base de datos
- [x] M2 — Carga a Supabase
- [ ] M3 — Estadísticas, API y dashboard desplegados
- [ ] M4 — Cierre del MVP

## 12. Registro de decisiones

- Proyecto reiniciado como versión ligera de uso personal (reemplaza el plan anterior).
- Normalización y carga se ejecutan localmente; Vercel solo lee de Supabase.
- Layout plano con `app.py` en la raíz para evitar problemas de entrypoint en Vercel.
- Correcciones manuales mediante archivos de reglas, sin interfaz.
- Un tema con varios artistas cuenta completo para cada artista.
- Alias aprobados por el usuario se mantienen en `artist_aliases.csv`; dúos como `K y B` y `Takagi & Ketra` se protegen en `known_artists.txt`.
- Del documento de propuestas solo se aplican reglas marcadas como seguras; las que requieren confirmación no se automatizan.
- Las métricas se calculan solo con el historial disponible, sin APIs de enriquecimiento. Una pausa de 30 días cuenta como regreso; una sesión se corta al llegar a una pausa de 30 minutos.
