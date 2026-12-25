# Enriquecimiento de ListenBrainz/MusicBrainz

El proceso de enriquecimiento amplía el catálogo con metadatos confirmados por
ListenBrainz/MusicBrainz:

- Identificadores: recording MBID, release MBID y release-group MBID.
- Año de lanzamiento.
- Tipo de lanzamiento.
- Géneros y tags.
- Área, tipo y año de inicio del artista.
- País, género, fecha final, desambiguación y tags del artista.
- Portada mediante CAA ID.
- Duración real solamente si ListenBrainz ofrece `duration_ms`; nunca se calcula
  ni se estima.

## Ejecución

## Enriquecimiento MusicBrainz

El proceso nuevo es reanudable y prioriza las canciones y artistas con más
reproducciones. Para canciones usa, en este orden:

1. El MBID del export de ListenBrainz, si coincide con los datos crudos de la
   pista y la consulta detallada confirma título y artista.
2. Búsqueda MusicBrainz con título y artistas normalizados.
3. Búsqueda con título y artista originales si la forma corregida no produce
   una coincidencia automática confiable.

Solo se aplican automáticamente coincidencias exactas y no ambiguas. Los
resultados dudosos se guardan en `metadata_enrichment_reviews` y se pueden
aceptar o descartar desde Ajustes. Los casos sin resultados quedan marcados
como `no_match` para no repetir consultas en cada ejecución; se pueden reintentar
explícitamente.

MusicBrainz limita el uso a aproximadamente una solicitud por segundo. Para
continuar localmente en lotes de hasta 100 canciones y 100 artistas:

```powershell
py -3.13 scripts/enrich_musicbrainz.py --limit 100
```

El comando reanuda el trabajo pendiente y muestra el porcentaje, la ETA y los
contadores de canciones y artistas mientras procesa. Al finalizar informa lo
que queda procesable, las coincidencias que requieren revisión manual y los
casos sin resultados. Cada ejecución salta los registros ya enriquecidos o
pendientes de decisión. Ejecuta el mismo comando otra vez para seguir. El
límite se aplica por separado a canciones y artistas. Sin `--limit`, procesa
todos los candidatos elegibles en una sola ejecución.

```powershell
py -3.13 scripts/enrich_musicbrainz.py
```

`--limit` se aplica por separado a canciones y artistas. Para ejecutar solo una
clase de entidad, usa `--tracks-only` o `--artists-only`. Para volver a consultar
registros marcados sin resultados, añade `--retry-no-match`. Un fallo HTTP o de
red detiene el proceso sin registrar falsamente el caso como “sin resultados”;
vuelve a ejecutar el comando para continuar.

## Enriquecimiento de Deezer e iTunes

Para completar los metadatos que falten, el proceso reanudable consulta primero
Deezer y usa iTunes Search como alternativa cuando Deezer no ofrece una
coincidencia exacta y no ambigua. Solo completa duración, año, tipo de
lanzamiento y géneros ausentes; conserva los valores existentes. Las
coincidencias dudosas y los casos sin resultados quedan registrados para evitar
repetir búsquedas. Los errores de red detienen la ejecución y no se guardan como
“sin resultados”.

La tabla de estado se crea automáticamente al ejecutar el script. También se
puede aplicar la migración `db/migrations/003_storefront_track_enrichment.sql`
por adelantado. Para probar en un lote pequeño y continuar hasta completar el
catálogo:

```powershell
py -3.13 scripts/enrich_storefronts.py --limit 100
py -3.13 scripts/enrich_storefronts.py
```

La búsqueda de iTunes usa Colombia (`CO`) por defecto; `--itunes-country` permite
indicar otro código de país de dos letras. `--retry-final` vuelve a consultar
casos previamente marcados sin resultados o para revisión. Las coincidencias
automáticas exitosas se excluyen de la cola futura de MusicBrainz para evitar
que se sobrescriba su enriquecimiento.

## Worker automático

Para mantener el enriquecimiento activo sin bloquear la app, ejecuta el worker
como un proceso persistente separado (por ejemplo, un Background Worker). No
intentes mantenerlo en `app.py`: Vercel ejecuta funciones efímeras.

Antes de desplegar la versión de la app que encola escuchas nuevas, aplica una
vez la migración idempotente al Supabase existente:

```powershell
py -3.13 scripts/migrate_musicbrainz_worker.py
```

La migración necesita `DATABASE_URL_ADMIN` o un `DATABASE_URL` con permisos para
crear tablas e índices y habilitar RLS.

Configura `DATABASE_URL` en el servicio del worker y usa este comando de inicio:

```text
python -u scripts/musicbrainz_worker.py
```

Al arrancar, el worker añade a la cola el catálogo pendiente. Las escuchas
entrantes de Pano encolan canciones y artistas que necesiten enriquecimiento;
además, se vuelve a explorar el catálogo periódicamente para detectar cambios
hechos por otras vías. El proceso es reanudable: un reinicio no pierde las
tareas pendientes.

La cola es compartida y los trabajos se reclaman con leases para evitar
duplicados. Un límite guardado en Postgres serializa las solicitudes MusicBrainz
a través de varios procesos y del script manual. Los errores temporales se
reintentan con espera exponencial; un fallo externo no se registra como
`no_match`. Ajusta opcionalmente `MUSICBRAINZ_WORKER_IDLE_SECONDS` y
`MUSICBRAINZ_WORKER_SCAN_SECONDS` para cambiar el sondeo de cola.

## Enriquecimiento por export de ListenBrainz

El proceso previo sigue disponible cuando se desea cargar tags y perfiles
mediante los endpoints de ListenBrainz:

```powershell
py -3.13 scripts/enrich_listenbrainz.py --limit 100
```

La exportación completa debe existir en `out/` como
`listenbrainz_export_<id>.zip`.
