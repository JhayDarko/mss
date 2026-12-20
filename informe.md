# Informe de revisión del proyecto

**Fecha:** 20 de diciembre de 2026  
**Alcance:** revisión estática del backend, frontend, base de datos, documentación y pruebas de `mss`. Revisé el estado actual de la rama `main`; el árbol de trabajo contiene cambios locales de tareas anteriores, así que los resultados no representan solo el último commit. No accedí al despliegue ni a la base de datos de producción.

## Resumen ejecutivo

La base técnica está bien encaminada: ya hay conexión PostgreSQL reutilizable, caché con versiones y `ETag`, compresión, agregados diarios y pantallas frontend separadas por módulos. Varias recomendaciones de rendimiento de informes antiguos ya se implementaron; no conviene volver a aplicar esas propuestas sin actualizar primero su estado.

Las prioridades que sí recomiendo son:

1. Aclarar y automatizar la instalación de la base de datos: el esquema y las migraciones no contienen lo mismo, pero las instrucciones no explican el orden completo.
2. Dejar verdes las verificaciones: ahora mismo fallan tres pruebas y Ruff reporta cuatro problemas.
3. Añadir pruebas que ejecuten las migraciones y las funciones de agregados en PostgreSQL real.
4. Actualizar los documentos históricos y limitar el tamaño de las importaciones de Pano.

## Hallazgos priorizados

### P1 — La guía de instalación puede dejar la base sin funciones necesarias

[db/schema.sql](./db/schema.sql) declara las tablas de agregados, pero no define `public.refresh_rollups` ni `public.refresh_days`. Esas funciones están en [002_daily_statistics_rollups.sql](./db/migrations/002_daily_statistics_rollups.sql#L716). Sin embargo, [core/ingest.py](./core/ingest.py#L234) llama a `refresh_days` al recibir reproducciones y [scripts/import_csv.py](./scripts/import_csv.py#L210) llama a `refresh_rollups`.

La guía de despliegue de [PLAN.md](./PLAN.md#L248) indica aplicar `db/schema.sql`, y [PANO_SETUP.md](./PANO_SETUP.md#L42) describe la inicialización de Ajustes, pero no deja explícito que también haya que aplicar las migraciones. Una instalación nueva siguiendo esos pasos podría aceptar la configuración inicial y fallar al importar o recibir reproducciones.

**Recomendación:** documentar una secuencia única y verificable (esquema base, migraciones en orden, inicialización de Ajustes) o incluir las funciones en el esquema de instalación. Añadir una comprobación de arranque que informe claramente qué migración falta.

### P1 — Las verificaciones actuales no están verdes

En esta revisión ejecuté:

- `py -m pytest`: **261 pasaron y 3 fallaron**, de 264.
- `py -m ruff check .`: **4 hallazgos**.
- `node --test tests\api-client.test.mjs tests\entity-links.test.mjs`: **4 pasaron**.

Las tres fallas de Python son:

- [test_preview.py](./tests/test_preview.py#L550) todavía espera que “Stos Demonios” tenga solo Rojuu y Sticky M.A.; las reglas actuales incluyen también a Steve Lean.
- Dos pruebas de assets en [test_stats_api.py](./tests/test_stats_api.py#L1101) esperan CSS `v=6.5` y JavaScript `v=6.11`, pero [index.html](./public/index.html#L12) sirve CSS `v=6.8` y JavaScript `v=6.13`.

Ruff reporta orden de imports en [app.py](./app.py), [enrich_listenbrainz.py](./scripts/enrich_listenbrainz.py) y [test_performance_cache.py](./tests/test_performance_cache.py), además de un import `UTC` sin usar en este último archivo.

**Recomendación:** actualizar las expectativas que quedaron obsoletas, corregir los cuatro hallazgos de Ruff y ejecutar estas tres verificaciones en cada cambio.

### P1 — Las funciones SQL críticas no tienen una prueba de integración visible

La suite prueba varias consultas mediante cursores simulados y comprueba algunas formas de SQL, pero no encontré una prueba que aplique [002_daily_statistics_rollups.sql](./db/migrations/002_daily_statistics_rollups.sql) en PostgreSQL y valide `refresh_rollups` y `refresh_days` contra datos reales.

Estas funciones mantienen los datos que alimentan estadísticas, sesiones e informes. Un error de migración o una diferencia entre una reconstrucción completa y una actualización incremental podría dejar los agregados desincronizados sin que las pruebas actuales lo detecten.

**Recomendación:** crear una prueba de integración con PostgreSQL temporal que cubra instalación desde cero, importación inicial, inserción de reproducciones recientes e históricas, reconstrucción completa, repetición idempotente y comparación de totales entre refresco completo e incremental.

### P2 — Documentación de rendimiento y arquitectura desactualizada

[mss-rendimiento-datos.md](./mss-rendimiento-datos.md#L14) aún afirma que se abre una conexión nueva por petición y sugiere implementar pool, caché y tablas de agregados. En el código actual ya existen `ConnectionPool`, caché con ETag, GZip, endpoints `bootstrap` y agregados diarios. [PLAN.md](./PLAN.md#L233) también describe una conexión directa por petición y no refleja todas las rutas actuales.

Esto puede llevar a repetir trabajo, aplicar prompts antiguos o tomar decisiones con mediciones que ya no representan la arquitectura.

**Recomendación:** marcar esos documentos como históricos y resumir qué fases ya están hechas, cuáles faltan y cuándo se midieron. Mantener un documento de arquitectura vigente como referencia única.

### P2 — Las importaciones de Pano no tienen un límite explícito de lote

[parse_listen_payload](./core/ingest.py#L39) acepta la lista completa y procesa sus elementos en un bucle. Después, una inserción nueva llama a `refresh_days` desde el día afectado más antiguo ([core/ingest.py](./core/ingest.py#L234)). Además, [app.py](./app.py#L548) guarda el payload completo en el registro de ingesta.

Un lote grande o histórico puede ampliar mucho la transacción, el trabajo de reconstrucción y el almacenamiento de logs.

**Recomendación:** definir un tamaño máximo por solicitud y procesar las importaciones mayores en lotes acotados; evaluar guardar en el log solo los campos necesarios en vez del payload completo. Mantener el comportamiento idempotente al reintentar.

### P2 — Falta una puerta automática de calidad antes de integrar cambios

No encontré un workflow de CI rastreado que ejecute las pruebas Python, Ruff y las pruebas Node. La suite contiene las comprobaciones necesarias, pero las fallas actuales muestran que pueden quedar desfasadas respecto al código.

**Recomendación:** añadir un workflow corto que ejecute `py -m pytest`, `py -m ruff check .` y `node --test`; agregar la prueba PostgreSQL de migraciones cuando exista.

### P2 — Algunos módulos concentran todavía mucha lógica

[public/js/main.js](./public/js/main.js) tiene unas 3.800 líneas, [core/stats_sql.py](./core/stats_sql.py) unas 2.500 y [app.py](./app.py) unas 1.800. Ya hay módulos frontend por vistas, por lo que no hace falta reescribir la aplicación; queda espacio para seguir separando el coordinador, los ajustes y los perfiles, y agrupar consultas SQL por dominio.

**Recomendación:** extraer lógica solo al tocarla, conservar interfaces pequeñas y acompañar cada extracción con pruebas de comportamiento. Evitar una refactorización global sin una necesidad concreta.

### P3 — Dependencias de Python sin versiones fijadas

[requirements.txt](./requirements.txt) y [requirements-dev.txt](./requirements-dev.txt) declaran paquetes sin versiones ni archivo de lock. Una instalación posterior puede resolver versiones distintas a las validadas en esta revisión.

**Recomendación:** adoptar un lockfile o constraints reproducibles y automatizar actualizaciones periódicas con pruebas. Esto es especialmente útil antes de desplegar cambios en FastAPI, Psycopg o Playwright.

## Aspectos positivos que conviene conservar

- La pareja `(played_at, track_id)` hace idempotente la ingesta de reproducciones repetidas.
- La configuración separa las credenciales de API, Pano y cron, y las valida con `secrets.compare_digest`; no hice un escaneo dedicado de secretos.
- Los cambios de reglas pasan por borrador y previsualización antes de aplicarse.
- El pool, la caché versionada, las respuestas `ETag`, GZip y los agregados SQL ya atienden varias de las prioridades de rendimiento previas.
- El frontend tiene módulos reutilizables y pruebas para la caché y los enlaces de entidad.

## Alcance y límites

Esta revisión no valida el estado de Vercel, permisos de Supabase, el tamaño real de la base ni tiempos de producción. Las recomendaciones de migraciones e integración deben confirmarse contra la configuración desplegada antes de modificarla. No realicé cambios funcionales durante esta revisión; este informe es el único entregable nuevo.
