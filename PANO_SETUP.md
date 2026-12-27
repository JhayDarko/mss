# Pano Scrobbler

Pano Scrobbler es el origen de las reproducciones nuevas. El historial inicial
se carga desde un CSV de Last.fm con `scripts/import_csv.py`; las nuevas
reproducciones llegan directamente a la aplicación desde Pano.

El receptor usa el formato de envío compatible con ListenBrainz, pero no
consulta ListenBrainz para recibir las reproducciones de Pano.

## Variables de entorno

Configura en Vercel:

- `PANO_SCROBBLER_TOKEN`: token secreto que usarás en Pano.
- `CRON_SECRET`: secreto independiente para autorizar el cron de retención.
- `DATABASE_URL`: URL PostgreSQL con permiso de escritura.
- `APP_API_KEY` (opcional): clave para editar Ajustes y consultar el registro técnico de ingesta.
- `APP_TIMEZONE`: zona horaria, por ejemplo `America/Bogota`.

No publiques ninguno de estos secretos en capturas, Git ni en mensajes.
Las estadísticas y el historial del dashboard son públicos y no requieren clave.
No despliegues esta versión si no quieres que esos datos sean visibles para cualquiera.

## Configuración en Pano Scrobbler

1. Añade un servicio ListenBrainz personalizado.
2. Usa la URL base exacta `https://mss-blond.vercel.app/` con la barra final.
3. Introduce el valor de `PANO_SCROBBLER_TOKEN`.
4. Pano usará `/1/validate-token` y `/1/submit-listens`.

## Comportamiento

- Los envíos `single` e `import` se guardan como reproducciones.
- Las notificaciones `playing_now` se aceptan sin guardar una reproducción.
- La tarjeta «Ahora suena» consulta esas notificaciones cada 10 segundos,
  pausa las consultas mientras la pestaña está oculta y aumenta el intervalo
  hasta un minuto si hay errores. Deja de mostrar la canción tras 10 minutos
  sin una actualización; una reproducción `single` o `import` posterior
  también limpia el estado.
- La combinación `(played_at, track_id)` evita duplicados.
- Los títulos y artistas pasan por `core/normalize.py` y los archivos de `core/rules/`.
- Las reglas activas y sus borradores se conservan en `normalization_rule_config`;
  las decisiones de revisión, en `track_review_decisions`.
- Para inicializar estas tablas en una instalación nueva, configura
  `DATABASE_URL_ADMIN` en `.env` y ejecuta `py -3.13 scripts/setup_settings.py`.
  El script no sobrescribe las reglas si la configuración ya existe.
- La pestaña **Ajustes** permite consultar las reglas y revisiones públicamente.
  Para editar, previsualizar o aplicar cambios se requiere `APP_API_KEY`; la clave
  se introduce en Ajustes y no se guarda en el navegador. Las operaciones de
  ingesta y cron mantienen sus propios tokens.
- El CSV no aporta duración real, por lo que el receptor no calcula minutos escuchados.
- Las peticiones sin un `PANO_SCROBBLER_TOKEN` válido se rechazan sin guardarse
  en el registro de ingesta.
- Vercel ejecuta diariamente a las 03:00 UTC la ruta protegida
  `/api/cron/pano-ingest-retention`; elimina entradas de `pano_ingest_log` con
  más de 30 días. Configura `CRON_SECRET` en las variables de entorno de Vercel.

## Revisar lo que recibió el servidor

Ejecuta `py -3.13 scripts/export_pano_log.py` y abre
`reports/pano_requests.csv`.

El archivo incluye cada recepción con el tipo de envío, artista, tema, álbum,
timestamp, payload JSON, autenticación, estado HTTP y resultado de ingesta.
No incluye el token de Pano.
