# Pano Scrobbler

Este proyecto expone un receptor compatible con ListenBrainz.

## Variables de entorno

Configura en Vercel:

- `PANO_SCROBBLER_TOKEN`: token secreto que usarás en Pano.
- `DATABASE_URL`: URL PostgreSQL con permiso de escritura.
- `APP_API_KEY`: clave para el dashboard.
- `APP_TIMEZONE`: zona horaria, por ejemplo `America/Bogota`.

No publiques el token en capturas, Git ni en mensajes.

## Configuración en Pano Scrobbler

1. Añade un servicio ListenBrainz personalizado.
2. Usa la URL base `https://mss-blond.vercel.app`.
3. Introduce el valor de `PANO_SCROBBLER_TOKEN`.
4. Pano usará `/1/validate-token` y `/1/submit-listens`.

## Comportamiento

- Los envíos `single` e `import` se guardan como reproducciones.
- Las notificaciones `playing_now` se aceptan sin guardar una reproducción.
- La combinación `(played_at, track_id)` evita duplicados.
- Los títulos y artistas pasan por `core/normalize.py` y los archivos de `core/rules/`.
- El CSV no aporta duración real, por lo que el receptor no calcula minutos escuchados.
