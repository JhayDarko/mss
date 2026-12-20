# mss · Cómo hacer que los datos carguen casi al instante

Informe de rendimiento para `JhayDarko/mss` (commit `89b5a7d`, v6.0), pensado para que Copilot lo aplique por fases. Todo lo marcado como **[medido]** sale de ejecutar tu código real (`core/stats_sql.py`) contra un PostgreSQL local con datos sintéticos; lo marcado como **[código]** se deduce de leer el repositorio; lo marcado como **[a comprobar]** depende de tu proyecto en Vercel/Supabase y no pude verlo desde aquí.

---

## 0. Resumen

**El problema principal no es Vercel ni Supabase: es que cada petición vuelve a calcular todo tu historial desde cero.** Con 150.000 reproducciones, tu propio código tarda (solo la consulta, sin red) **3,2 s** en el resumen, **3,7 s** en los informes semanales, **4,1 s** en los mensuales y **3,2 s** en el recap anual. Y crece con cada año de datos que añades. A eso se le suman costes de infraestructura que multiplican cada petición.

| Capa | Qué ocurre hoy | Qué hacer | Efecto esperado |
|---|---|---|---|
| **SQL** | Recalcula todo el historial en cada petición | Tablas de resumen + caché por versión de datos | De segundos a **decenas de ms** [medido] |
| **Conexión** | Abre una conexión nueva a Postgres por petición (TCP + TLS + autenticación) | Pool reutilizable, región alineada con Supabase | −100 a −600 ms por petición [a comprobar] |
| **Peticiones** | Cada pestaña lanza 5–8 peticiones, cada una con su conexión | Un endpoint "bootstrap" por pestaña | Menos viajes y menos arranques en frío |
| **Navegador** | Caché en memoria de 60 s que se pierde al recargar | Caché persistente con revalidación + precarga | Pantallas que se pintan al instante |

Con las cuatro capas, el objetivo realista es: **cambiar de filtro o de pestaña en < 150 ms la primera vez y ~0 ms las siguientes** (pintando desde caché y revalidando en segundo plano).

---

## 1. Qué medí y cómo (para que sepas cuánto fiarte)

- Instalé PostgreSQL 16 en el entorno de revisión y cargué el esquema real de `db/schema.sql` (tablas `tracks`, `plays`, `artists`, `track_artists`).
- Generé datos sintéticos con la forma de tu modelo: **30.000** reproducciones (6.000 canciones, 1.500 artistas) y **150.000** (25.000 canciones, 5.000 artistas), con popularidad sesgada, ~30 % de canciones con featuring y fechas repartidas en tres años.
- Ejecuté **tus funciones reales** (`get_summary`, `get_top`, `get_period_reports`, etc.) con `psycopg`, tres veces cada una, y tomé la mediana.
- **Límites:** es una base local (sin latencia de red, sin CPU compartida como la de Supabase). Los milisegundos absolutos en Supabase serán distintos (probablemente mayores); lo que importa es la **proporción** y cómo **escala** con el tamaño. Mis datos aleatorios repiten menos las canciones que un oyente real, así que las tablas de resumen comprimen algo peor que en tu caso real (escenario pesimista para esa mejora).
- No usé tu clave ni toqué tu base de datos.

### 1.1 Tiempos del código actual [medido]

| Consulta (todo el historial) | 30.000 reproducciones | 150.000 reproducciones | Escala |
|---|---:|---:|---|
| Resumen (`/api/summary`) | 556 ms | **3.204 ms** | ×5,8 |
| Informes semanales, 120 periodos | 396 ms | **3.664 ms** | ×9,3 |
| Informes mensuales | 490 ms | **4.130 ms** | ×8,4 |
| Recap anual | 365 ms | **3.204 ms** | ×8,8 |
| Top canciones 20 | 83 ms | 662 ms | ×8,0 |
| Timeline diaria | 104 ms | 678 ms | ×6,5 |
| Récords | 111 ms | 662 ms | ×6,0 |
| Constancia en el #1 | 112 ms | 617 ms | ×5,5 |
| Obsesiones | 64 ms | 618 ms | ×9,7 |
| Hitos | 68 ms | 572 ms | ×8,4 |
| Sesiones | 99 ms | 487 ms | ×4,9 |
| Rachas | 73 ms | 433 ms | ×5,9 |
| Top artistas 20 | 89 ms | 567 ms | ×6,4 |
| Actividad (mapa de calor) | 67 ms | 420 ms | ×6,3 |
| **Suma de 17 consultas** | **2,8 s** | **20,6 s** | **×7,4** |

Con 5 veces más datos, el tiempo crece más de 7 veces: **el coste es superlineal**. Cada mes que escuchas música, la página se vuelve más lenta.

También [medido]: aplicar un filtro de **30 días** no lo arregla. El resumen de 30 días sigue costando **463 ms** (con 150.000 reproducciones), porque dos de sus consultas recorren todo el historial por dentro (`artist_first_plays` agrupa todas las reproducciones de la tabla).

---

## 2. Diagnóstico: de dónde sale cada segundo

### P1 · Recalcular el historial completo en cada petición  [medido + código]

`core/stats_sql.py` calcula todo desde la tabla `plays` en cada llamada, con `count(distinct …)` sobre uniones de `plays × track_artists`:

- `get_summary` lanza **al menos 4 consultas** encadenadas sobre el mismo `filtered_plays`.
- `artist_first_plays` agrupa **todo** `plays` para saber cuándo escuchaste por primera vez a cada artista, incluso si el filtro es de 30 días.
- Cada `count(distinct p.id)` obliga a deduplicar millones de filas intermedias (una reproducción aparece una vez por artista acreditado).
- `timezone('America/Bogota', played_at)::date` se recalcula fila a fila en cada consulta.

### P2 · Los informes calculan todos los periodos para devolver 120  [código + medido]

`get_period_reports` construye las estadísticas de **todas** las semanas del historial (más cuatro `row_number() over (partition by period_start …)`) y solo al final aplica `limit 120 offset N`. Es lo que cuesta 3,7 s con 150.000 reproducciones. Otros endpoints históricos (`period-leaders`, `recap`, `streaks`, `sessions`, `lifecycle`, `milestones`) tienen el mismo patrón.

### P3 · Una conexión nueva por petición  [código]

`_query_database` hace `psycopg.connect(...)` en cada llamada y la cierra al terminar. Cada conexión nueva exige TCP + TLS + autenticación (**unas 4–5 idas y vueltas** a la red) antes de ejecutar la primera consulta, y cada `cursor.execute` posterior es otra ida y vuelta. Orden de magnitud: con 20 ms de latencia entre Vercel y Supabase son ~100 ms por conexión; con 150 ms (regiones distintas) son **~600 ms por petición**, antes de ejecutar nada. `get_summary` hace 5 sentencias: +5 idas y vueltas.

### P4 · Región y arranque en frío  [a comprobar]

- `vercel.json` no declara `regions`, así que las funciones corren en la región por defecto de Vercel (normalmente `iad1`, Washington). Si tu proyecto de Supabase está en otra región, **cada una de esas idas y vueltas cruza el océano**.
- Las funciones Python de Vercel tienen **arranque en frío** de 1–3 s tras un periodo sin tráfico; si una pestaña lanza 6 peticiones en paralelo y Vercel crea varias instancias, varias pagan ese arranque.

### P5 · Muchas peticiones y sin caché que sobreviva  [código]

- Cada pestaña dispara 5–8 peticiones independientes (cada una con su conexión).
- La respuesta se guarda 60 s en un `Map` en memoria: al recargar o cambiar de dispositivo se pierde.
- El servidor no envía `Cache-Control` ni `ETag` en `/api/*` (salvo 5 s en `now-playing`), así que el navegador no puede revalidar con una respuesta `304`.

---

## 3. Estrategia por niveles

Orden recomendado: **N0 → N1 → N2 → N3 → N4**. Cada nivel mejora por sí solo; los números de la última columna son aproximados.

| Nivel | Qué | Esfuerzo | Mejora aproximada |
|---|---|---|---|
| **N0** | Medir en producción (`Server-Timing`) | 30 min | Dice dónde está el tiempo real |
| **N1** | Región, pool de conexiones, gzip, endpoint de arranque por pestaña | 2–4 h | −0,1 a −0,8 s por petición |
| **N2** | Caché en Postgres con "versión de datos" | 0,5–1 día | Cada consulta pesada se calcula **una vez por cambio** de datos |
| **N3** | Tablas de resumen (agregados por día, informes precalculados) | 1–2 días | Consultas de 3 s → **< 150 ms**, informes → **~15 ms** |
| **N4** | Caché persistente + precarga en el navegador | 0,5–1 día | Pantallas que se pintan al instante |
| *(opcional)* | Modo "local-first" (agregados en el navegador) | 1–3 días | Filtros realmente instantáneos, sin red |

> **Si solo haces dos cosas:** N1 (región + pool) y N2 (caché por versión). Eso ataca la red y el recálculo con poco código, y no cambia ninguna consulta existente.

---

## 4. Implementación

### N0 · Medir en producción (hazlo primero)

**Server-Timing** para ver en las herramientas de desarrollo cuánto tarda la conexión, la consulta y el total de cada petición:

```python
# app.py
import contextvars, time
from fastapi import Request

_timing: contextvars.ContextVar[dict | None] = contextvars.ContextVar("timing", default=None)

@app.middleware("http")
async def server_timing(request: Request, call_next):
    bag: dict[str, float] = {}
    token = _timing.set(bag)
    start = time.perf_counter()
    response = await call_next(request)
    bag["total"] = (time.perf_counter() - start) * 1000
    response.headers["Server-Timing"] = ", ".join(f"{k};dur={v:.0f}" for k, v in bag.items())
    _timing.reset(token)
    return response

def _mark(name: str, started: float) -> None:
    bag = _timing.get()
    if bag is not None:
        bag[name] = bag.get(name, 0) + (time.perf_counter() - started) * 1000
```

Y en `_query_database`: medir `connect` (al abrir la conexión) y `query` (al ejecutar `operation`) con `_mark`. En el navegador: pestaña **Red → una petición → Tiempos**, o `performance.getEntriesByType("resource")[i].serverTiming`.

**En Supabase** (Panel → *Reports → Query Performance*, o SQL Editor):

```sql
select query, calls, round(mean_exec_time) as mean_ms, round(total_exec_time) as total_ms
from pg_stat_statements order by total_exec_time desc limit 15;
```

Y para una consulta concreta: `EXPLAIN (ANALYZE, BUFFERS) <consulta>`.

**Comprobar la región:** Supabase → *Project Settings → Infrastructure* (región del proyecto) y Vercel → *Settings → Functions* (región de las funciones).

### N1 · Región, conexiones y menos peticiones

**1) Alinear la región de las funciones con la de Supabase** [a comprobar]. Correspondencias habituales:

| Región de Supabase | Región de Vercel |
|---|---|
| `us-east-1` (N. Virginia) | `iad1` |
| `us-east-2` (Ohio) | `cle1` |
| `us-west-1` (N. California) | `sfo1` |
| `sa-east-1` (São Paulo) | `gru1` |
| `eu-central-1` (Fráncfort) | `fra1` |
| `eu-west-2` (Londres) | `lhr1` |

```json
// vercel.json
{ "regions": ["iad1"] }
```

Para ti (Colombia), quedar en `us-east-1` + `iad1` suele ser el mejor equilibrio si Supabase está ahí; lo importante es que **funciones y base de datos estén en la misma región**, no que estén cerca de ti (la interfaz solo recibe JSON ya calculado).

**2) Usar el pooler de Supabase y reutilizar conexiones.** `DATABASE_URL` debería ser la cadena del *pooler* (`…pooler.supabase.com:6543`, modo transacción); tu código ya usa `prepare_threshold=None`, que es lo correcto para ese modo. En lugar de abrir y cerrar una conexión por petición, usa un pool a nivel de módulo (se reutiliza mientras la instancia siga "caliente"):

```python
# requirements.txt: añadir  psycopg_pool
from psycopg_pool import ConnectionPool

_pool: ConnectionPool | None = None

def _get_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            conninfo=os.environ["DATABASE_URL"],
            kwargs={"sslmode": "require", "connect_timeout": 10,
                    "prepare_threshold": None, "row_factory": dict_row},
            min_size=0, max_size=3, max_idle=60, max_lifetime=600,
            check=ConnectionPool.check_connection, open=False,
        )
        _pool.open()
    return _pool

def _query_database(operation):
    try:
        with _get_pool().connection() as connection, connection.cursor() as cursor:
            return operation(cursor)
    except psycopg.Error:
        raise HTTPException(status_code=503, detail="Servicio no disponible.") from None
```

Aplica lo mismo a `_write_database`. `max_size=3` evita agotar las conexiones del pooler cuando hay varias instancias. Comprueba que en Vercel esté activado **Fluid compute** (permite que una instancia atienda varias peticiones y reutilice el pool).

**3) Menos viajes: un endpoint por pestaña.** Hoy el navegador pide por separado `summary`, `timeline`, `activity`, `records`, `top`… Un solo endpoint abre **una** conexión y devuelve todo lo que necesita la pestaña:

```python
@app.get("/api/bootstrap/{view}", dependencies=[Depends(require_api_key)])
def bootstrap(view: Literal["summary", "habits", "history"], ...range params...):
    date_range, tz = _resolve(...)
    def op(cursor):
        if view == "summary":
            return {
                "summary":  get_summary(cursor, date_range, tz),
                "timeline": get_timeline(cursor, date_range, tz, "day"),
                "top_artists": get_top(cursor, date_range, "artist", limit=5),
                "top_tracks":  get_top(cursor, date_range, "track", limit=5),
                "top_albums":  get_top(cursor, date_range, "album", limit=5),
                "recent": get_recent(cursor, date_range, 5),
            }
        ...
    return cached(f"bootstrap:{view}", params, lambda c: op(c))   # ver N2
```

El frontend guarda cada trozo en su caché habitual, así que el resto del código no cambia.

**4) Compresión.**

```python
from fastapi.middleware.gzip import GZipMiddleware
app.add_middleware(GZipMiddleware, minimum_size=1024)
```

**5) Arranque en frío.** Mantén `requirements.txt` mínimo (ya lo es: `fastapi`, `psycopg[binary]`, `uvicorn`), importa módulos pesados solo cuando se usen, y considera un *ping* externo gratuito a `/api/health` cada 5 minutos si el primer acceso del día se nota lento (los *cron jobs* del plan Hobby solo corren una vez al día).

### N2 · Caché en Postgres por versión de datos

Idea: tus datos cambian **poco** (cuando llegan scrobbles nuevos o cuando aplicas reglas). Mientras no cambien, el resultado de `/api/summary?range=all` es siempre el mismo. Se guarda el resultado en una tabla, marcado con la "versión" de los datos con la que se calculó; si la versión sigue igual, se devuelve en **un solo viaje** de ~10 ms.

```sql
create table stats_meta (
  id int primary key default 1 check (id = 1),
  data_version    bigint not null default 1,   -- sube con cada scrobble nuevo o importación
  history_version bigint not null default 1    -- sube al aplicar reglas, reconstruir o aceptar metadatos
);
insert into stats_meta default values;

create table api_cache (
  cache_key   text primary key,
  scope       text not null check (scope in ('data', 'history')),
  version     bigint not null,
  payload     jsonb not null,
  computed_at timestamptz not null default now()
);
alter table stats_meta enable row level security;
alter table api_cache  enable row level security;
```

**Envoltorio genérico** (cualquier endpoint, actual o futuro, lo usa en una línea):

```python
import hashlib, json
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb

def cached(endpoint: str, params: dict, compute, *, scope: str = "data"):
    raw = json.dumps(params, sort_keys=True, default=str)
    key = f"{endpoint}:{hashlib.sha1(raw.encode()).hexdigest()}"

    def operation(cursor):
        cursor.execute("select data_version, history_version from public.stats_meta")
        meta = cursor.fetchone()
        version = meta["history_version" if scope == "history" else "data_version"]
        cursor.execute(
            "select payload from public.api_cache where cache_key = %s and scope = %s and version = %s",
            (key, scope, version),
        )
        hit = cursor.fetchone()
        if hit:
            return hit["payload"]
        payload = jsonable_encoder(compute(cursor))
        cursor.execute(
            """insert into public.api_cache (cache_key, scope, version, payload)
               values (%s, %s, %s, %s)
               on conflict (cache_key) do update
               set scope = excluded.scope, version = excluded.version,
                   payload = excluded.payload, computed_at = now()""",
            (key, scope, version, Jsonb(payload)),
        )
        return payload

    return _write_database(operation)
```

Detalles que evitan errores sutiles:
- **Se lee la versión *antes* de calcular** y se guarda con esa versión: si llega un scrobble mientras se calcula, el resultado queda marcado como antiguo y se recalcula en la siguiente petición (nunca se sirve un dato "adelantado" con versión nueva).
- **La clave incluye los parámetros ya resueltos**: límites de fechas (no "7d"), zona horaria, `entity`, `metric`, `role`, `limit`, `offset`. Si un endpoint depende de "hoy" (`comparisons`, `period-leaders`, `inactive-artists`), añade `today` a `params`, para que cambie solo a medianoche.
- **Dos alcances**: `scope="data"` para lo que cambia con cada scrobble (resumen, tops, timeline) y `scope="history"` para periodos **cerrados** (informes semanales/mensuales, recap de años pasados, constancia): solo cambian al aplicar reglas o importar historia, así que se mantienen válidos aunque sigas escuchando.

**Dónde subir las versiones** [código]:

| Evento | Dónde | Qué subir |
|---|---|---|
| Llegan scrobbles (Pano) | `core/ingest.py` → `ingest_live_listens`, tras el `insert into public.plays`, solo si se insertó alguna fila | `data_version + 1` |
| Importar CSV / sincronizar ListenBrainz | `scripts/import_csv.py`, `scripts/sync_listenbrainz.py` | `data_version + 1` y `history_version + 1` |
| Aplicar reglas | `app.py` → `apply_settings` (donde se llama a `apply_database_rebuild`) | ambas |
| Aceptar/descartar metadatos de MusicBrainz | endpoints de `enrichment-reviews` | ambas |

```sql
update public.stats_meta set data_version = data_version + 1;                       -- scrobble
update public.stats_meta set data_version = data_version + 1, history_version = history_version + 1;  -- reglas/importación
```

**Cabeceras HTTP** (para que el navegador no vuelva a descargar lo que no cambió):

```python
response.headers["ETag"] = f'W/"{version}-{key_hash}"'
response.headers["Cache-Control"] = "private, no-cache"    # siempre revalida, pero con 304 si coincide
```

Si llega `If-None-Match` igual al ETag, responde `304` leyendo solo `stats_meta` (1 consulta barata).

> **No uses `s-maxage` ni caché de CDN para `/api/*`.** La API se autentica con la cabecera `X-API-Key`; una caché compartida de Vercel guardaría la respuesta por URL y podría servirla a alguien sin clave. Usa solo `private` (caché del navegador) y la tabla `api_cache` del servidor.

**Pérdida de efectividad por scrobbles:** si escuchas música, `data_version` sube cada ~3 minutos y las respuestas con `scope="data"` se recalculan tras cada canción. Por eso N3 es el complemento natural: con tablas de resumen, el recálculo cuesta decenas de milisegundos en vez de segundos.

### N3 · Tablas de resumen (el arreglo de fondo)

En lugar de recorrer `plays` completo, mantén **agregados por día** ya calculados (con el día local de `America/Bogota` precalculado). Cualquier rango de fechas se resuelve sumando como mucho unos cientos o miles de filas diarias.

```sql
-- Grupos de canciones (misma canción = mismo título normalizado + mismo conjunto de artistas)
create table track_group (
  id bigserial primary key,
  title_key text not null,
  artist_keys text[] not null,
  title text not null,
  artist_names text[] not null,
  unique (title_key, artist_keys)
);
create table track_group_map (
  track_id bigint primary key references tracks(id) on delete cascade,
  group_id bigint not null references track_group(id)
);

-- Agregados por día local
create table daily_total  (day date primary key, plays int not null);
create table daily_artist (day date, artist_id bigint, plays int not null, primary key (day, artist_id));
create table daily_group  (day date, group_id  bigint, plays int not null, primary key (day, group_id));
create table daily_album  (day date, album_key text,   plays int not null, primary key (day, album_key));
create index daily_artist_artist_idx on daily_artist (artist_id, day);

alter table track_group      enable row level security;
alter table track_group_map  enable row level security;
alter table daily_total      enable row level security;
alter table daily_artist     enable row level security;
alter table daily_group      enable row level security;
alter table daily_album      enable row level security;
```

**Carga completa** (la probé como script sobre 150.000 reproducciones: **2,1 s** en total; úsala tras importar historia o aplicar reglas). Resumen de lo que hace, en el orden correcto:

```sql
-- 1) grupos y mapa (misma lógica que el CTE _TRACK_CTES, pero guardada)
with credit_sets as (
  select ta.track_id, array_agg(a.name_key order by a.name_key) as artist_keys,
         array_agg(a.name order by a.name_key, a.name) as artist_names
  from track_artists ta join artists a on a.id = ta.artist_id group by ta.track_id),
tg as (
  select t.id as track_id, t.title, lower(btrim(t.title)) as title_key,
         coalesce(c.artist_keys, array[]::text[]) as artist_keys,
         coalesce(c.artist_names, array[]::text[]) as artist_names
  from tracks t left join credit_sets c on c.track_id = t.id)
insert into track_group (title_key, artist_keys, title, artist_names)
select title_key, artist_keys, min(title), (array_agg(artist_names))[1]
from tg group by title_key, artist_keys on conflict do nothing;
-- (luego, insertar track_group_map: track_id → id del grupo por (title_key, artist_keys))

-- 2) agregados por día local (tz = APP_TIMEZONE)
create temp table play_day as
select p.id as play_id, p.track_id, (p.played_at at time zone 'America/Bogota')::date as day from plays p;

insert into daily_total  select day, count(*) from play_day group by day;
insert into daily_artist select pd.day, ta.artist_id, count(*) from play_day pd join track_artists ta using (track_id) group by 1, 2;
insert into daily_group  select pd.day, m.group_id, count(*) from play_day pd join track_group_map m using (track_id) group by 1, 2;
insert into daily_album  select pd.day, lower(btrim(t.album)), count(*)
  from play_day pd join tracks t on t.id = pd.track_id where t.album is not null and btrim(t.album) <> '' group by 1, 2;
```

(Empaquétalo en una función `refresh_rollups(tz text)` que haga `truncate` + estos inserts, y llámala desde `apply_settings`/scripts de importación.)

**Mantenimiento incremental al llegar un scrobble** (rápido y robusto): tras insertar plays nuevos, recalcula solo los días afectados (normalmente "hoy"):

```sql
-- función refresh_days(from_day date): borra y reconstruye filas de daily_* con day >= from_day
-- (nuevas canciones: insertar su grupo en track_group / track_group_map antes de agregar)
```

Es más simple que sumar deltas y no puede desincronizarse. Llámala en `ingest_live_listens` con `from_day = día local del scrobble más antiguo del lote`.

**Consultas reescritas** (las que probé; el resultado es el mismo, con la misma semántica de "distintos"):

```sql
-- Resumen para el rango [%(a)s, %(b)s]  (días locales, inclusive)
select (select coalesce(sum(plays), 0)          from daily_total  where day between %(a)s and %(b)s) as total_plays,
       (select count(*)                          from daily_total  where day between %(a)s and %(b)s) as active_days,
       (select count(distinct group_id)          from daily_group  where day between %(a)s and %(b)s) as unique_tracks,
       (select count(distinct artist_id)         from daily_artist where day between %(a)s and %(b)s) as unique_artists,
       (select count(distinct album_key)         from daily_album  where day between %(a)s and %(b)s) as unique_albums;

-- Top 20 artistas del rango
select a.name, sum(d.plays) as plays
from daily_artist d join artists a on a.id = d.artist_id
where d.day between %(a)s and %(b)s
group by a.id, a.name order by plays desc, a.name_key limit 20;
```

**Informes por periodo precalculados** (el caso más lento de todos):

```sql
create table period_report (
  period text not null check (period in ('week','month','quarter','year')),
  period_start date not null,
  plays int not null, active_days int not null, artists int not null, tracks int not null, albums int not null,
  top_artist_id bigint, top_artist_plays int,
  top_group_id bigint,  top_group_plays int,
  top_album_key text,   top_album_plays int,
  primary key (period, period_start)
);
```

- **Relleno completo** (tras reglas/importación): la consulta de informes sobre las tablas diarias (1,2 s con 150.000 reproducciones; antes 3,7 s por *cada petición*).
- **Actualización incremental** (cada scrobble): recalcular solo el periodo en curso: **15 ms** [medido].
- **Lectura** (lo que ve el usuario): `select … from period_report where period = 'week' order by period_start desc limit 120 offset N` → **0,3 ms** [medido]. Paginación gratis.

### Resultados medidos con las tablas de resumen (150.000 reproducciones, local)

| Consulta | Código actual | Con tablas de resumen | Mejora |
|---|---:|---:|---:|
| Resumen, todo el historial | 3.204 ms | **144 ms** | ×22 |
| Resumen, últimos 30 días | 463 ms | **5 ms** | ×90 |
| Top 20 artistas, todo | 567 ms | **93 ms** | ×6 |
| Top 20 artistas, 30 días | 50 ms | **8 ms** | ×6 |
| Informes semanales (120) | 3.664 ms | **1.206 ms** recalculando todo · **15 ms** solo el periodo actual · **0,3 ms** leyendo la tabla | ×3 / ×240 / ×12.000 |

Y una **alternativa sin tablas nuevas** para un primer paso rápido: agregar por canción **antes** de unir con artistas, y contar días activos directamente sobre `plays`. El resumen (todo el historial) baja de **3.204 ms a 262 ms** [medido] reescribiendo solo la consulta:

```sql
with tp as (select track_id, count(*) as plays from public.plays group by track_id)
select sum(tp.plays) as total_plays,
       count(distinct (t.title_key, t.artist_keys)) as unique_tracks,
       count(distinct nullif(btrim(t.album), '')) as unique_albums,
       (select count(distinct ta.artist_id) from tp join public.track_artists ta using (track_id)) as unique_artists,
       (select count(distinct (played_at at time zone 'America/Bogota')::date) from public.plays) as active_days
from tp join track_groups t using (track_id);   -- track_groups = CTE actual
```

Es buena como solución puente, pero **escala igual de mal** a medida que crecen los datos (sigue recorriendo `plays` entero); las tablas de resumen no.

### N4 · Que el navegador pinte al instante

**1) Caché persistente con revalidación (stale-while-revalidate).** Hoy `request()` guarda en un `Map` 60 s. Cámbialo por: *pintar enseguida lo último guardado (IndexedDB) y revalidar en segundo plano*:

```js
async function requestSWR(name, params, render) {
  const key = `${name}?${new URLSearchParams(params)}`;
  const cached = await store.get(key);                       // { etag, payload }
  if (cached) render(cached.payload, { stale: true });       // pinta al instante (atenuado)
  const response = await fetch(`/api/${name}?${new URLSearchParams(params)}`, {
    headers: { "X-API-Key": apiKey, ...(cached ? { "If-None-Match": cached.etag } : {}) },
  });
  if (response.status === 304) { render(cached.payload, { stale: false }); return; }
  const payload = await response.json();
  await store.set(key, { etag: response.headers.get("ETag"), payload });
  render(payload, { stale: false });
}
```

`store` puede ser una envoltura mínima de IndexedDB (o `localStorage` si el tamaño lo permite). Así, al volver a abrir la app o cambiar de chip a un periodo ya visto, la pantalla aparece **sin esperar red**, y se corrige si hubo cambios.

**2) Precarga.** Tras el primer pintado, en tiempo ocioso:

```js
requestIdleCallback(() => {
  for (const range of ["7d", "30d", "year", "all"]) prefetch("bootstrap/summary", { range });
  for (const view of ["habits", "rankings", "history"]) prefetch(`bootstrap/${view}`, currentParams());
});
// y al pasar el ratón / tocar un chip o pestaña:
chip.addEventListener("pointerenter", () => prefetch("bootstrap/summary", { range: chip.dataset.range }), { once: true });
```

Con N2/N3, cada precarga es una lectura barata del servidor.

**3) Evitar saltos visuales.** Mantener los datos anteriores atenuados mientras llegan los nuevos (ya lo haces con `is-loading`) y usar esqueletos solo cuando no haya nada en caché.

**4) Opcional — modo "local-first" (filtros realmente instantáneos).** Descargar una sola vez los agregados diarios (`daily_total`, y los de artistas/canciones/álbumes) y calcular en el navegador los KPIs, la línea de tiempo, el mapa de calor, el calendario y los tops de cualquier rango. Cambiar de filtro sería < 50 ms y sin red. Tamaño orientativo con mis datos sintéticos (pesimistas): ~180.000 filas en `daily_artist` ≈ 0,9 MB sin comprimir (~0,3 MB con gzip); con tu historial real será probablemente menor, pero **mídelo**. Costes: duplicas lógica de agregación en JavaScript (riesgo de que difiera de SQL) y necesitas sincronización incremental (`/api/daily?since=<versión>`). Solo compensa si, tras N1–N4, aún quieres eliminar los últimos 50–100 ms.

---

## 5. Plan por fases y prompts para Copilot

### Fase A · Medir y quitar la latencia de infraestructura (N0 + N1)

> Lee `mss-rendimiento-datos.md`, secciones N0 y N1. 1) Añade el middleware `Server-Timing` y marca `connect`/`query` en `_query_database` y `_write_database`. 2) Sustituye `psycopg.connect` por un `ConnectionPool` a nivel de módulo (`psycopg_pool`, `min_size=0`, `max_size=3`, `prepare_threshold=None`, `row_factory=dict_row`) y añade `psycopg_pool` a `requirements.txt`. 3) Añade `GZipMiddleware`. 4) Crea `GET /api/bootstrap/{view}` (`summary`, `habits`, `history`) que reúna en una sola conexión las consultas que esa pestaña necesita hoy, y haz que el frontend lo use rellenando su caché actual. 5) Añade `"regions": [...]` a `vercel.json` con la región que te indique (te diré cuál es la de Supabase). No cambies el SQL. Ejecuta `pytest`.

**Hecho cuando:** `Server-Timing` muestra `connect` < 15 ms en peticiones calientes, y cada pestaña hace 1–2 peticiones en vez de 5–8.

### Fase B · Caché por versión de datos (N2)

> Implementa la sección N2: tablas `stats_meta` y `api_cache` (con RLS), el envoltorio `cached(...)`, y envuelve **todos** los endpoints de lectura (`summary`, `top`, `timeline`, `activity`, `records`, `recap`, `report-history`, `period-leaders`, `streaks`, `sessions`, etc.). Usa `scope="history"` para informes de periodos cerrados, recap de años pasados y constancia; `scope="data"` para el resto. La clave debe incluir los límites de fecha resueltos, zona horaria y todos los parámetros; añade `today` a los endpoints que dependen de la fecha actual. Sube `data_version` en `ingest_live_listens` (solo si se insertó algo) y ambas versiones en `apply_settings`, importaciones y aceptación de metadatos. Añade `ETag` y soporte de `If-None-Match` con respuesta 304. **No** pongas `s-maxage`. Añade tests: acierto/fallo de caché, invalidación al insertar un scrobble, y que dos parámetros distintos no compartan clave.

**Hecho cuando:** una segunda petición idéntica tarda < 30 ms en la base de datos y devuelve el mismo JSON; un scrobble nuevo invalida los datos `data` pero no los informes cerrados.

### Fase C · Tablas de resumen (N3)

> Implementa la sección N3: crea `track_group`, `track_group_map`, `daily_total`, `daily_artist`, `daily_group`, `daily_album` y `period_report` (con RLS) en `db/schema.sql` y una migración. Escribe `refresh_rollups(tz)` (reconstrucción completa) y `refresh_days(from_day)` (incremental) y llámalas desde `ingest_live_listens`, `apply_settings` y los scripts de importación. Reescribe `get_summary`, `get_top`, `get_timeline`, `get_activity`, `get_records`, `get_yearly_recap` y `get_period_reports` para leer de esas tablas manteniendo **exactamente** la misma salida; añade pruebas que comparen cada función nueva con la antigua sobre un conjunto de datos de ejemplo. Deja las funciones antiguas como referencia en un módulo de pruebas. Después reescribe sesiones, rachas, obsesiones y ciclo de vida de artistas.

**Hecho cuando:** `get_summary` sobre 150.000 reproducciones tarda < 200 ms y los informes se leen de `period_report` en < 5 ms; las pruebas de equivalencia pasan.

### Fase D · Navegador (N4)

> Implementa la sección N4: caché persistente en IndexedDB con revalidación por `ETag`, pintado inmediato desde caché con indicador de "datos anteriores", precarga en tiempo ocioso de los periodos 7d/30d/año/todo y de las demás pestañas, y precarga al pasar el cursor sobre chips y pestañas.

**Hecho cuando:** al recargar la página y al cambiar entre periodos ya visitados, las gráficas aparecen en < 100 ms sin esperar red.

### Fase E (opcional) · Local-first

Solo si tras A–D quieres eliminar los últimos milisegundos. Ver "N4 · 4)".

---

## 6. Riesgos y cosas a vigilar

- **Equivalencia de resultados:** las tablas de resumen deben reproducir la semántica actual (artistas con featuring, grupos de canciones por título normalizado + conjunto de artistas, álbumes normalizados). Hazlo con pruebas que comparen **antigua vs nueva** antes de sustituir nada.
- **Cambios de reglas:** al aplicar reglas cambian los grupos de canciones y los créditos: reconstruye `track_group*`, `daily_*` y `period_report` en la misma operación y sube `history_version`.
- **Zona horaria:** el "día" depende de `APP_TIMEZONE`. Si la cambias, reconstruye los agregados diarios.
- **Duración de la función:** la reconstrucción completa (2,1 s con 150.000 reproducciones en local) puede ser varias veces más lenta en Supabase; comprueba el límite de duración de tu plan de Vercel antes de ejecutarla dentro de `apply_settings`, o muévela a una función SQL.
- **Pooler y transacciones:** con el pooler en modo transacción no uses `SET` de sesión, `LISTEN/NOTIFY` ni sentencias preparadas (ya usas `prepare_threshold=None`).
- **Tamaño de `api_cache`:** hay una fila por combinación de parámetros; añade una limpieza periódica (`delete from api_cache where computed_at < now() - interval '30 days'`) en el cron existente.
- **Seguridad:** las tablas nuevas con RLS activado y sin políticas (igual que las existentes) no son accesibles por la API pública de Supabase; la app accede con `DATABASE_URL`.

---

## 7. Apéndice · Reproducir las mediciones

Entorno: PostgreSQL 16 local, esquema núcleo de `db/schema.sql`, zona `America/Bogota`.

```bash
# datos sintéticos (150.000 reproducciones)
psql -d mss -v A=5000 -v AL=9000 -v T=25000 -v N=150000 -f gen.sql

# tu código real, mediana de 3 ejecuciones
python bench_current.py   # llama a core.stats_sql.get_summary, get_top, get_period_reports, …
```

`gen.sql` crea artistas, canciones (con popularidad sesgada `1 + floor(T * random()^3)`), créditos (principal + featuring en ~30 %) y reproducciones con fechas uniformes en ~3 años. Para medir **en tu Supabase**, ejecuta en el SQL Editor `EXPLAIN (ANALYZE, BUFFERS)` de las consultas de `get_summary` y `get_period_reports`, o consulta `pg_stat_statements` (sección N0). Con esas cifras reales se puede reajustar la prioridad de las fases.

---

## 8. Lo que no pude comprobar

- La **latencia real** entre tu función de Vercel y tu base de Supabase, la región de ambos y el tamaño de tu instancia de Supabase.
- El **tamaño real** de tu historial (usé 30.000 y 150.000 reproducciones sintéticas).
- Los tiempos de **arranque en frío** de tu despliegue y si tienes activado Fluid compute.
- El comportamiento de las funciones que no cronometré (`recap` sí; `lifecycle`, `inactive-artists` y `data-quality` con detalle limitado).

Pásame la región de Supabase y de Vercel, el número aproximado de reproducciones (`select count(*) from plays`) y un par de capturas de la pestaña **Red** con los tiempos de `summary` y `report-history`, y afino las prioridades con datos reales.
