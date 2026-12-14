# mss · Informe de revisión v5.1

Revisión del repositorio `JhayDarko/mss` en el commit `a545026` ("v5.1", 14-dic-2026), comparado con la versión que revisé antes (`b44e452`). Entre ambas hay 7 commits: correcciones de la fase 1, navegación de la fase 2, mantenimiento, v5.0 y v5.1, más la integración con ListenBrainz y el widget "Ahora suena".

---

## 0. Alcance y límites

- Se clonó el repositorio, se leyó el código nuevo (`index.html` ahora de 661 líneas, `styles.v1.css`, `app.v1.js`, `app.py`, `stats_sql.py`, `vercel.json`, `visual_smoke.py`) y se ejecutó la app en Chromium con una **API simulada** a 1440×900 y 390×844, en tema claro y oscuro.
- **No se usó la clave contra el sitio en vivo.** Los datos son inventados: se juzga estructura, comportamiento y diseño, no tus cifras ni la escala de tus gráficas.
- **No pude comprobar el despliegue.** La copia que devuelve mi herramienta de `https://mss-blond.vercel.app/` es del 13-dic 18:52 UTC y muestra la estructura **anterior** ("Ritmo y récords", "Más métricas"). O es una copia en caché o el despliegue no tiene aún la v5.x; compruébalo abriendo el sitio en una ventana privada.
- Google Fonts no cargaba en mi entorno (Fraunces e Inter usaron fuentes de respaldo).
- No revisé en detalle visual las pestañas **Descubrir** y **Avanzado** (se renderizaron sin errores de JavaScript). El gráfico "Quién dominó cada periodo" salió vacío en mi simulación; lo atribuyo a que mi dato simulado no coincide con el real, no a un fallo.
- Etiquetas: **[verificado]** observado al ejecutar, **[medido]** calculado en el navegador, **[código]** visto en el código.

---

## 1. Resumen ejecutivo

Se aplicó la gran mayoría de lo propuesto y el resultado se nota: mapa de calor con color, números con separador, pestañas con icono y barra inferior en móvil, alcance por pestaña, evolución con una métrica y media móvil, títulos con conclusión, rankings con pestañas internas y barras, esqueletos de carga, tablas accesibles, tema según el sistema y una prueba visual automática.

La revisión encuentra **cuatro problemas que conviene resolver ya**, dos de ellos introducidos por los propios cambios:

| # | Problema | Gravedad |
|---|---|---|
| A1 | "Ahora suena" consulta la API **cada segundo**, sin pausa cuando la pestaña está oculta | Alta |
| A2 | Archivos `app.v1.js` y `styles.v1.css` con caché **inmutable de un año** y el mismo nombre, pero modificados en 3 commits | Alta |
| A3 | Al cargar, la página **salta ~570 px** y deja un anillo de foco sobre la pestaña (escritorio) | Alta |
| A4 | **7 KPIs desaparecieron** (`display: none`) sin alternativa para verlos | Alta |
| A5 | Tema claro: enlaces de ranking y valores dorados con contraste de **1,9–2,0:1** | Alta |

Después vienen defectos visuales menores (título sin espacio, rejilla 3+2, huecos en Rankings, cabeceras desalineadas) y mejoras de backend.

---

## 2. Estado de lo propuesto en el informe anterior

| ID | Tema | Estado | Evidencia |
|---|---|---|---|
| C1 | Color del mapa de calor y leyendas | **Hecho** | [verificado] niveles 1–4 y leyenda de 5 pasos |
| C2 | Filas de ranking infladas | **Hecho** | [verificado] filas de ~40 px en capturas (no remedido) |
| C3 | Separador de miles | **Hecho** | [verificado] "1.843", "6.120", "24.977" |
| C4 | Indicador de carga en móvil | **Hecho** | [medido] el punto de estado se mantiene (`font-size: 0` solo oculta el texto) |
| C5 | Contraste del tema claro | **Parcial** | `--muted` corregido (#56665d); **`--mint` y `--gold` siguen sin corregir** (ver A5) |
| C6 | Colores verdes residuales | **Hecho** | [código] tokens `--overlay`, `--tooltip-bg`, `--tooltip-fg` |
| C7 | Cerrar el modal con clic fuera | **Hecho** | [código] |
| N1 | Pestañas en la primera pantalla | **Parcial** | Móvil: barra inferior fija. Escritorio: siguen en 1.085 px (ver M1) |
| N2 | Alcance de filtros por pestaña | **Hecho** | [verificado] en Historial: filtros y KPIs ocultos, etiqueta "Todo el historial" |
| N3 | Chips y barra compacta | **Parcial** | Chips y granularidad dentro de la gráfica: sí. Barra fija y popover de fechas: no (ver M1) |
| N4 | Pestaña en la URL | **Hecho** | [medido] `#rhythm`, `#rankings`… (con un efecto colateral, ver A3) |
| N5 | Contenido duplicado | **Parcial** | "Ahora suena" subió y es una novedad; siguen "Hora favorita" y "Día favorito" como tarjetas (ver M5) |
| N6 | Nuevo mapa de pestañas | **Distinto** | Hábitos · Rankings · Historial · Descubrir · Avanzado (sin pestaña "Resumen"; el resumen es el hero + KPIs sobre las pestañas) |
| D1 | Reducir a 5 KPIs | **Con regresión** | 5 visibles, 7 ocultos sin forma de verlos (ver A4) |
| D2 | Evolución con una serie | **Hecho** | [verificado] selector de métrica, granularidad en la tarjeta, media móvil de 7 días |
| D3 | Resaltados y títulos con conclusión | **Hecho** | [verificado] "Escuchas más a las 21:00", "+24,68 % en fin de semana", "2026 fue tu año con más reproducciones" |
| D4 | Rankings sin doble scroll y con barras | **Hecho (artistas)** | [verificado] pestañas Artistas/Canciones/Álbumes, selector de año y barras. Canciones y álbumes no revisados visualmente |
| D5 | Recap con selector de año | **Hecho** | [verificado] selector "Año" en Historial y en Rankings |
| D6 | Historial compacto | **Parcial** | Paginación de 120 con "Cargar más"; tabla de 4 columnas; cabeceras desalineadas (ver M6) |
| D7 | Esqueletos y estados de carga | **Hecho** | [código] shimmer y `is-loading` con panel atenuado |
| A1–A4 | Accesibilidad de tablas, gráficas y calendario | **Hecho** | [medido] 51 de 51 `<th>` con `scope`, `<details>` "Ver datos del gráfico", `role="img"` en canvases |
| A7 | Foco atrapado y `inert` en el acceso | **Hecho** | [código] |
| M1 | Navegación inferior en móvil | **Hecho** | [verificado] barra fija con iconos, base en 844 px |
| P1 | Separar CSS y JS | **Hecho** | `styles.v1.css` y `app.v1.js` |
| P2 | Chart.js con integridad | **Hecho, sin verificar** | Hay `integrity`; ver B3 |
| P3 | Cabeceras de caché | **Hecho, con riesgo** | Ver A2 |
| P4 | Paginar informes | **Hecho** | `limit` máx. 120 y `offset` en la API |
| P5 | Prueba visual automática | **Hecho, con límites** | Ver T2 |
| — | Tema según el sistema | **Hecho** | [código] `prefers-color-scheme` |

Novedades que no estaban en el informe y se ven bien: tarjeta "Ahora suena", enriquecimiento con ListenBrainz (duración, décadas, géneros, áreas, tipos) en Avanzado, y la suite de tests creciendo a 170 casos.

---

## 3. Problemas de prioridad alta

### A1. "Ahora suena" consulta la API cada segundo  [código]

**Dónde:** `app.v1.js`, `startNowPlayingPolling()` (línea ~218).

```js
nowPlayingInterval = window.setInterval(() => void loadNowPlaying(), 1000);
```

**Impacto:**
- 3.600 peticiones por hora y ~86.400 al día **por cada pestaña abierta**, cada una una invocación de función en Vercel y una consulta a Supabase.
- Se pide con `refresh: true`, así que se salta la caché del cliente.
- No hay pausa con la pestaña oculta (no existe `visibilitychange`) ni espera creciente si la API falla: en un error sigue reintentando cada segundo.
- La consulta es barata (existe el índice `pano_ingest_log_received_at_idx`), pero el volumen de invocaciones puede acercarte a los límites del plan gratuito.

**Solución:**

```js
const NOW_PLAYING_MS = 10_000;          // 10 s es suficiente: una canción dura ~3 min
let nowPlayingFailures = 0;

function scheduleNowPlaying() {
  window.clearTimeout(nowPlayingTimer);
  const delay = NOW_PLAYING_MS * Math.min(2 ** nowPlayingFailures, 6); // retroceso hasta 1 min
  nowPlayingTimer = window.setTimeout(async () => {
    if (!document.hidden) await loadNowPlaying();   // actualiza nowPlayingFailures
    scheduleNowPlaying();
  }, delay);
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && apiKey) void loadNowPlaying();
});
```

En `loadNowPlaying`: poner `nowPlayingFailures = 0` si la petición sale bien y `nowPlayingFailures++` en el `catch`. En el servidor, responder `now-playing` con `Cache-Control: private, max-age=5`.

---

### A2. Caché inmutable con nombres sin versión  [código]

**Dónde:** `vercel.json`

```json
"source": "/(styles|app)\\.v1\\.(css|js)",
"value": "public, max-age=31536000, immutable"
```

`app.v1.js` y `styles.v1.css` se modificaron en los commits `8045762` (13-dic), `741fc3d` y `a545026` (14-dic), siempre con el mismo nombre. Con `immutable` y un año de caché, un navegador que ya los descargó **no vuelve a pedirlos**. Mientras tanto `index.html` (sin caché) sí se actualiza. Ese desajuste (HTML nuevo con JS antiguo) puede dejar el dashboard en blanco o con errores si el JS busca elementos que ya no existen.

**Solución (elige una):**

1. **Rápida:** añadir la versión como parámetro en `index.html` y subirla en cada despliegue. La caché distingue las URLs con distinta consulta.
   ```html
   <link rel="stylesheet" href="/styles.v1.css?v=5.1">
   <script defer src="/app.v1.js?v=5.1"></script>
   ```
2. **Más segura mientras no haya paso de compilación:** cambiar la cabecera a `public, max-age=0, must-revalidate` para estos dos archivos (el navegador revalida con ETag y solo descarga si cambió).
3. **Definitiva:** nombrar los archivos con un hash del contenido (`app.3f9a1c.js`) mediante un pequeño script de compilación, y entonces sí mantener `immutable`.

Quien ya visitó el sitio tras el 13-dic puede tener la versión vieja en caché: la opción 1 la invalida porque cambia la URL.

---

### A3. La página carga desplazada y con foco sobre la pestaña  [medido]

**Dónde:** `app.v1.js`, `hideGate()` (línea ~89).

```js
requestAnimationFrame(() => target.focus());
```

Al cerrarse el acceso (también cuando ya hay clave guardada), se enfoca la pestaña activa. El navegador desplaza la página hasta ella y dibuja el anillo de foco dorado.

| Situación | `scrollY` tras cargar |
|---|---|
| Escritorio, `/` | **570 px** (se pierden de vista cabecera y hero) |
| Escritorio, `/#rankings` | 552 px |
| Móvil, `/#rankings` | **1.112 px** |

**Solución:**

```js
const target = gateReturnFocus;          // solo devolver el foco si el usuario venía de algún elemento
gateReturnFocus = null;
if (target) requestAnimationFrame(() => target.focus({ preventScroll: true }));
```

Y en `activateTab`, usar siempre `button.focus({ preventScroll: true })`.

---

### A4. Siete KPIs ocultos sin alternativa  [verificado]

**Dónde:** `styles.v1.css` línea 212.

```css
.overview-grid .metric-card:nth-child(n+6) { display: none; }
```

Quedan visibles 5 de 12 tarjetas. Las 7 restantes (promedio por día del periodo, mediana diaria, repeticiones, promedio por canción, descubrimiento de artistas, concentración del top 10 y artistas de un solo tema) se siguen calculando y consultando, pero **no aparecen en ninguna parte** de la interfaz.

**Solución:** mostrarlas en un bloque plegable, no ocultarlas.

```html
<details class="more-metrics">
  <summary>Más métricas <span>(7)</span></summary>
  <div class="overview-grid overview-grid--secondary">
    <!-- las tarjetas 6 a 12 -->
  </div>
</details>
```

Quitar la regla `nth-child(n+6)`. Como el JavaScript localiza cada valor por su `id`, mover las tarjetas dentro del `<details>` no requiere cambios de lógica. Si decides que algunas ya no interesan, elimínalas también de `renderSummary` para no consultarlas en vano.

---

### A5. Contraste en el tema claro  [medido]

`--muted` quedó bien (5,98:1), pero otros colores usados como **texto** no se adaptaron al tema claro:

| Elemento | Color | Fondo | Contraste | Mínimo |
|---|---|---|---|---|
| Nombres en rankings e historial (`.entity-link`) | `--mint` #a7bbb0 | #fffdf7 | **1,99:1** | 4,5:1 |
| Valores de récords, rank #1, año de las tarjetas, anillo de foco | `--gold` #d9b66b | #fffdf7 | **1,90:1** | 4,5:1 (3:1 para el foco) |
| Mismo dorado sobre tarjetas grises | `--gold` | #e4e9e5 | **1,57:1** | 4,5:1 |
| Cifra del hero | `--emerald` #22a66f | #fffdf7 | 3,06:1 | 3:1 (texto grande: cumple, por poco) |

En las capturas se ve: los nombres de la lista de artistas y los "Semana del…" del historial aparecen desvaídos, y "2025" y "2024" en las tarjetas casi no se leen.

**Solución (valores comprobados):**

```css
:root { --link: var(--mint); --gold-ink: var(--gold); --focus: var(--gold); }

:root[data-theme="light"] {
  --link: #0b1f17;        /* 16,89:1 sobre #fffdf7 */
  --gold-ink: #7a5c0f;    /*  6,13:1 sobre #fffdf7 · 5,08:1 sobre #e4e9e5 */
  --focus: #7a5c0f;
  --emerald-ink: #12704a; /*  6,00:1 sobre #fffdf7 · 4,96:1 sobre #e4e9e5 */
}

.entity-link { color: var(--link); }
.record-value, .metric-card.gold .metric-value, .gold-text,
tbody tr:first-child .rank-cell { color: var(--gold-ink); }
:focus-visible, summary:focus-visible { outline-color: var(--focus); }
```

Mantén `--gold` y `--emerald` originales para decoraciones y gráficas, y usa las variantes `-ink` solo para texto pequeño.

---

## 4. Problemas de prioridad media

### M1. Las pestañas siguen bajo el pliegue en escritorio  [medido]

A 1440×900, las pestañas empiezan en **1.085 px**. Antes de ellas hay tres bloques grandes:

| Bloque | Altura |
|---|---|
| Hero | 348 px (antes ~430) |
| "Ahora suena" | ~100 px |
| Barra de filtros | **167 px** (antes 115: creció) |

La barra de filtros creció porque ahora muestra siempre los chips, la fila de fechas personalizadas y la nota "Los filtros se actualizan automáticamente". Además no es fija: al bajar, los filtros desaparecen y para cambiar de periodo hay que volver arriba.

**Propuesta (objetivo: pestañas dentro de los primeros ~450 px):**

1. **Filtros en una sola fila fija** (`position: sticky; top: 0`): solo los chips y un botón "Personalizado" que abre un popover con las dos fechas. Quitar la nota fija, o dejarla como `title`.
2. **"Ahora suena" como franja delgada** (~56 px, una línea: icono, título, artista y estado) o integrado en la cabecera a la derecha.
3. **Hero compacto** (~130 px): número grande, rango de fechas y las tres tarjetas en una fila horizontal. Quitar el título "Tu música, en datos." (ya está en la pantalla de acceso).
4. **KPIs en una sola fila** de 5 (ver M3).

Con esto el orden a 1440×900 sería: cabecera 70 + hero 130 + filtros 56 + KPIs 110 ≈ 370 px antes de las pestañas.

### M2. Título del hero sin espacio  [verificado]

Se ve "Tu música,en datos." porque `.hero h1 br { display: none; }` oculta el salto de línea y el texto no tiene espacio antes de la coma.

```html
<h1>Tu música, <br>en datos.</h1>
```

(Con un espacio antes del `<br>`.)

### M3. Cinco KPIs en una rejilla de tres  [verificado]

`.overview-grid` usa `repeat(3, …)`: 3 tarjetas en la primera fila, 2 en la segunda y un hueco vacío.

```css
@media (min-width: 1100px) { .overview-grid { grid-template-columns: repeat(5, minmax(0, 1fr)); } }
@media (max-width: 680px)  { .overview-grid .metric-card:nth-child(5) { grid-column: 1 / -1; } }
```

### M4. Huecos y alturas desiguales en Rankings  [verificado]

Debajo de la lista principal, "Obsesiones de un día" y "Rachas que no se rompen" tienen alturas distintas, y "Constancia en el #1" queda sola a media anchura con la mitad derecha vacía.

- `align-items: stretch` en esas rejillas.
- "Constancia en el #1" a ancho completo, o emparejada con otra tarjeta de altura similar.

### M5. Récords duplicados  [verificado]

Las tarjetas "Hora favorita" y "Día favorito" repiten lo que ya dicen los títulos de las gráficas ("Escuchas más a las 21:00", "Tu día más activo: Sábado"). Quitarlas deja 4 tarjetas de récords (día, mes, año y día más diverso).

### M6. Cabeceras de la tabla de historial desalineadas  [verificado]

En "Periodo / detalles", las cabeceras "REPRODUCCIONES" y "DÍAS ACTIVOS" están alineadas a la izquierda mientras sus cifras están a la derecha. En la tabla de Rankings sí quedan alineadas: reutiliza el mismo mecanismo (`numeric: true` aplicado también al `<th>`). Lo mismo conviene comprobar en las tablas de Descubrir.

### M7. Espaciado en Historial  [verificado]

Las tarjetas por año ("2026", "2025", "2024") empiezan pegadas al panel "Recap 2026". Añadir un margen superior de ~14 px. Con 3 años quedan 2 + 1 tarjetas: usar `repeat(auto-fit, minmax(280px, 1fr))` para evitar el hueco.

### M8. Chips de periodo cortados en móvil  [verificado]

En 390 px el último chip aparece cortado ("Este a…") sin indicio de que hay más. Opciones: dejar que envuelvan (`flex-wrap: wrap`), o mantener el scroll horizontal y añadir un desvanecido en el borde derecho:

```css
.period-chips { mask-image: linear-gradient(90deg, #000 85%, transparent); }
```

Resolverlo junto con el popover de fechas de M1 libera también ~120 px de alto en móvil.

---

## 5. Backend y seguridad

### B1. `/1/validate-token` escribe en la base de datos con cada llamada, incluso sin credenciales  [código]

```python
except HTTPException as http_error:
    ...
    _write_database(record_validate_failure)   # inserta una fila por cada intento fallido
```

Cualquiera que conozca la URL puede insertar filas ilimitadas en `pano_ingest_log` con peticiones sin autenticar (inflar la tabla, gastar cuota de Supabase). Pendiente comprobar si `/1/submit-listens` hace lo mismo con peticiones no válidas (el commit "Add Pano ingest request audit" apunta a que sí).

**Sugerencias:** limitar el registro de fallos (por ejemplo, máximo N por minuto o solo uno por intervalo), o no guardar los intentos con credenciales inválidas; añadir una retención (borrar registros de más de 30 días); y valorar una regla de límite de peticiones en Vercel para `/1/*` y `/api/*`.

### B2. La clave del dashboard sirve también como token de Pano  [código]

`require_pano_token` acepta `PANO_SCROBBLER_TOKEN` **o** `APP_API_KEY`. Si el token de Pano (guardado en la app del teléfono) se filtra, queda expuesta también la clave que da lectura completa del dashboard, y a la inversa. Los tests incluso fijan este comportamiento ("accepts_app_api_key_fallback").

**Sugerencia:** usar un `PANO_SCROBBLER_TOKEN` propio, retirar el respaldo cuando Pano ya funcione con él y actualizar ese test.

### B3. Verificar el hash de integridad de Chart.js  [código]

`index.html` carga Chart.js con `integrity="sha384-T/4KgSWuZEPozpPz7rnnp/5lDSnpY1VPJCojf1S81uTHS1E38qgLfMgVsAeRCWc4"`. No pude comprobarlo desde mi entorno (no tiene acceso a jsDelivr). **Si el hash no coincide, el navegador bloquea el script y el dashboard se queda sin gráficas.** Comprueba así:

```bash
curl -s https://cdn.jsdelivr.net/npm/chart.js@4.4.8/dist/chart.umd.min.js \
  | openssl dgst -sha384 -binary | openssl base64 -A
```

Debe imprimir exactamente lo que va tras `sha384-`. Para no depender del CDN (y para poder probar con gráficas, ver T2), copia el archivo a `public/vendor/chart.umd.min.js` y sírvelo desde tu propio dominio con su `integrity`.

---

## 6. Pruebas

### T1. Dos tests fallan en mi entorno  [verificado]

Resultado: **168 pasan, 2 fallan** (`test_validate_token_accepts_app_api_key_fallback` y `test_submit_listens_requires_pano_token`), ambos con `503` en lugar de `200`/`401`.

La causa es que esos endpoints escriben en la base de datos (`_write_database`) y mi entorno no tiene una. Esos tests no cambiaron en esta actualización, así que lo más probable es que en tu equipo pasen porque tienes un `.env` con base de datos. Aun así, un test que depende de una base real no es portátil: sustituye `_write_database` con `monkeypatch` en esos casos para que la suite pase en cualquier máquina o en CI.

### T2. La prueba visual no ejercita las gráficas ni datos reales  [código]

`scripts/visual_smoke.py` hace tres cosas que limitan lo que detecta:

1. **Bloquea todo `https://`** (`page.route("https://**/*", abort)`), lo que incluye Chart.js desde jsDelivr: las gráficas nunca se dibujan en la prueba.
2. Usa **datos vacíos** (todos ceros): no habría detectado fallos como el del mapa de calor sin color.
3. Solo comprueba desbordamiento horizontal y la posición de la barra inferior; no hay comparación de capturas.

**Mejoras:**
- Servir Chart.js desde `public/vendor/` (ver B3) y dejarlo pasar en el bloqueo.
- Usar un conjunto de datos de ejemplo realista (artistas con nombres largos, picos, días vacíos).
- Añadir comprobaciones de comportamiento, por ejemplo:
  ```python
  levels = page.eval_on_selector_all(".heat-cell[data-level]", "els => new Set(els.map(e => getComputedStyle(e).backgroundColor)).size")
  assert levels >= 4          # el mapa de calor distingue niveles
  assert page.evaluate("scrollY") == 0   # la página no salta al cargar (A3)
  ```
- Prueba de contraste automática en ambos temas (por ejemplo con `axe-core` vía Playwright).

---

## 7. Plan de trabajo

### Fase A · Urgente
- [ ] A1 Sondeo de "Ahora suena" a 10 s, con pausa oculta y retroceso
- [ ] A2 Versionar `app.v1.js` y `styles.v1.css` (parámetro `?v=` o cabecera `must-revalidate`)
- [ ] A3 `focus({ preventScroll: true })` y no enfocar al cargar
- [ ] A4 Bloque plegable "Más métricas" con las 7 tarjetas
- [ ] A5 Tokens `--link`, `--gold-ink`, `--focus`, `--emerald-ink` en tema claro
- [ ] B3 Verificar el hash de Chart.js (o alojarlo localmente)

### Fase B · Pulido
- [ ] M2 Espacio en el título del hero
- [ ] M3 Rejilla de 5 KPIs
- [ ] M4–M7 Huecos de Rankings, récords duplicados, cabeceras numéricas y espaciado de Historial
- [ ] M8 Chips en móvil
- [ ] M1 Filtros fijos con popover, "Ahora suena" en franja y hero compacto

### Fase C · Robustez
- [ ] B1 Límite y retención del registro de Pano
- [ ] B2 Token propio para Pano
- [ ] T1 Tests independientes de la base de datos
- [ ] T2 Prueba visual con gráficas y datos realistas, con comprobaciones de comportamiento y contraste

---

## 8. Criterios de aceptación

| Criterio | Cómo comprobarlo |
|---|---|
| Sin peticiones constantes | Pestaña de red: `now-playing` cada ≥10 s y ninguna con la pestaña oculta |
| Sin JS obsoleto | Tras un despliegue, una ventana con caché previa carga la versión nueva |
| Sin salto al cargar | `scrollY === 0` al abrir `/` y al abrir `/#rankings` (móvil y escritorio) |
| Ninguna métrica desaparecida | Las 12 métricas son visibles o están en "Más métricas" |
| Contraste AA en ambos temas | Texto ≥ 4,5:1 y anillo de foco ≥ 3:1 (herramienta de contraste o axe) |
| Pestañas visibles de inmediato | A 1440×900, las pestañas empiezan por encima de los ~450 px |
| Títulos y cifras limpios | "Tu música, en datos."; cabeceras numéricas alineadas con sus valores |
| Gráficas funcionando | Chart.js carga con su hash (o desde `public/vendor/`) |
| Suite portátil | `pytest` pasa sin base de datos |

---

## 9. Qué no se pudo comprobar

- El aspecto con tus **datos reales** y el comportamiento en el **despliegue de Vercel** (ver sección 0).
- El hash de integridad de Chart.js (B3).
- Si `/1/submit-listens` sufre el mismo problema que `validate-token` (B1).
- La revisión visual detallada de **Descubrir** y **Avanzado**, y de las listas de canciones y álbumes en Rankings.
- Safari/iOS (por `color-mix`, `<dialog>` y `100dvh`).

Con capturas del sitio desplegado en escritorio y móvil, o con una respuesta de ejemplo de `period-leaders` y `enrichment`, se pueden cerrar estos puntos.
