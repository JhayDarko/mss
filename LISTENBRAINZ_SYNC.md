# Sincronización con ListenBrainz

La sincronización usa el API oficial de ListenBrainz:

1. Una primera ejecución usa el export completo de toda la historia.
2. Las siguientes ejecuciones consultan solo escuchas posteriores al último
   `listened_at` guardado en `.listenbrainz_sync.json`.
3. Las reproducciones pasan por el normalizador existente y se insertan con
   idempotencia; el mismo timestamp y tema crudo no duplica una reproducción.

## Configuración local

Añade al `.env`:

```text
LISTENBRAINZ_USERNAME=JhojanderSsj
LISTENBRAINZ_TOKEN=
```

El token se obtiene en las preferencias de ListenBrainz y solo es necesario
para crear la exportación completa. Las actualizaciones del usuario público
no necesitan token.

## Uso

Primera descarga completa:

```powershell
py -3.13 scripts/sync_listenbrainz.py --full-export
```

Actualizaciones posteriores:

```powershell
py -3.13 scripts/sync_listenbrainz.py
```

La exportación completa puede tardar. El script reutiliza exportes pendientes
desde la API y guarda el cursor incremental al terminar una ejecución exitosa.
