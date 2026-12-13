# Enriquecimiento de ListenBrainz/MusicBrainz

El enriquecimiento usa metadatos confirmados por ListenBrainz/MusicBrainz:

- Identificadores: recording MBID, release MBID y release-group MBID.
- Año de lanzamiento.
- Tipo de lanzamiento.
- Géneros y tags.
- Área, tipo y año de inicio del artista.
- Portada mediante CAA ID.
- Duración real solamente si ListenBrainz ofrece `duration_ms`; nunca se calcula
  ni se estima.

## Ejecución

Primera prueba limitada:

```powershell
py -3.13 scripts/enrich_listenbrainz.py --limit 100
```

Continuar por bloques:

```powershell
py -3.13 scripts/enrich_listenbrainz.py --limit 500
```

Ejecutar todo el catálogo no marca cada pista automáticamente si no existe
un MBID confirmado. El script:

1. Usa solo coincidencias exactas entre el export de ListenBrainz y las pistas
   crudas almacenadas.
2. Consulta metadatos en lotes de 25 MBIDs.
3. Reintenta respuestas 429 y errores transitorios.
4. Reutiliza y completa datos existentes sin duplicarlos.

La exportación completa debe existir en `out/` como
`listenbrainz_export_<id>.zip`.
