# mss · Informe de correcciones y mejoras

Revisión del dashboard `public/index.html` del repositorio `JhayDarko/mss` (commit `b44e452`, "Add ListenBrainz sync and darker dashboard").

---

## 0. Cómo se hizo esta revisión (y sus límites)

- Se clonó el repositorio y se leyó el frontend completo (CSS, HTML y JavaScript, 2.375 líneas en un solo archivo) y el listado de endpoints de `app.py`.
- Se ejecutó el `index.html` **real** en Chromium con una **API simulada** que imita las respuestas de `/api/*`, en dos tamaños: escritorio (1440×900) y móvil (390×844). Se recorrieron las cinco pestañas, el tema claro y el modal de detalle.
- **No se usó la clave contra el sitio en vivo.** Los datos son inventados: este informe juzga estructura, comportamiento y diseño, **no** tus cifras reales ni la escala de las gráficas con tus datos.
- En el entorno de revisión no cargaban Google Fonts, así que Fraunces e Inter se sustituyeron por fuentes de respaldo. La valoración tipográfica es aproximada.
- Se miden tres tipos de hallazgo y se marcan así: **[verificado]** (observado al ejecutar), **[medido]** (calculado con el navegador) y **[código]** (visto en el código, no reproducido visualmente).

### Correcciones a la primera revisión (hecha solo con el texto de la página)

| Afirmación inicial | Realidad tras leer el código |
|---|---|
| "Las pestañas no separan realmente el contenido" | Sí lo hacen: paneles `hidden` con carga por pestaña (`loadTabData`). Se veían juntos porque los paneles ocultos también están en el HTML. |
| "Falta numerar las secciones 03–05" | La numeración 01–08 recorre las pestañas con coherencia. Solo faltan números en el calendario, el historial de informes y el informe general. |
| "Añadir carga diferida, ARIA y teclado en pestañas" | Ya existen (flechas, Home/End, `aria-selected`, `tabindex` rotativo). |

---

## 1. Resumen ejecutivo

El dashboard es sólido en lo técnico y se ve bien en general: tema claro y oscuro, caché de 60 s con deduplicación de peticiones, control de carreras con contadores de revisión, `textContent` en vez de `innerHTML` para datos, estados vacíos y `prefers-reduced-motion`.

Lo que lo separa de un acabado "super profesional" son tres cosas:

1. **Algunos fallos concretos** (mapa de calor sin color, filas de ranking infladas, números sin separador, sin indicador de carga en móvil, contraste en tema claro).
2. **La jerarquía y la navegación**: las pestañas quedan a ~1.260 px del inicio en escritorio y ~1.780 px en móvil, bajo un hero grande y 12 KPIs; los filtros globales no afectan a todas las pestañas.
3. **La densidad de información**: demasiadas métricas parecidas, tablas con doble scroll y controles repetidos.

### Prioridades

| ID | Cambio | Impacto | Esfuerzo |
|---|---|---|---|
| C1 | Color del mapa de calor y leyendas | Alto | Muy bajo |
| C2 | Altura de filas de ranking | Alto | Muy bajo |
| C3 | Separador de miles en 4 cifras | Medio | Muy bajo |
| C4 | Indicador de carga en móvil | Medio | Muy bajo |
| C5 | Contraste del tema claro | Alto | Bajo |
| C6 | Paleta residual verde | Bajo | Bajo |
| C7 | Cierre del modal con clic fuera | Bajo | Muy bajo |
| N1 | Pestañas visibles en la primera pantalla | Muy alto | Medio |
| N2 | Alcance de los filtros por pestaña | Muy alto | Medio |
| N3 | Barra de filtros compacta con chips | Alto | Medio |
| N4 | Pestaña activa en la URL | Medio | Bajo |
| D1 | Reducir de 12 a 5 KPIs | Muy alto | Bajo |
| D2 | Evolución con una sola serie y etiquetas por granularidad | Alto | Bajo |
| D3 | Rankings sin doble scroll y con jerarquía en las filas | Alto | Medio |
| D4 | Recap con selector de año | Medio | Medio |
| D5 | Historial de informes más compacto | Medio | Medio |
| A1 | Accesibilidad de tablas, gráficas y calendario | Medio | Medio |
| M1 | Navegación inferior en móvil | Alto | Medio |
| P1 | Separar CSS/JS, SRI para Chart.js, cabeceras de caché | Medio | Medio |

---

## 2. Correcciones de errores

### C1. El "Mapa de escucha" no tiene color  [verificado]

**Dónde:** CSS líneas ~243–245 y HTML de las leyendas (líneas ~566 y ~608).

**Síntoma:** todas las celdas del mapa (7 días × 24 horas) se ven del mismo gris oscuro, sin importar cuántas reproducciones tengan. Las leyendas "Menos … Más" del mapa y del calendario anual también se ven sin gradiente. El mapa es, hoy, una cuadrícula vacía.

**Causa:** el JavaScript asigna `data-level` de 0 a 4 a cada celda (`renderHeatmap`), pero solo existen reglas `[data-level]` para `.activity-day` (el calendario). Para `.heat-cell` no hay ninguna.

**Solución:** añadir las reglas, con la misma escala que el calendario para que ambos se lean igual.

```css
.heat-cell[data-level="1"] { border-color: transparent; background: color-mix(in srgb, var(--emerald) 28%, var(--surface-raised)); }
.heat-cell[data-level="2"] { border-color: transparent; background: color-mix(in srgb, var(--emerald) 48%, var(--surface-raised)); }
.heat-cell[data-level="3"] { border-color: transparent; background: color-mix(in srgb, var(--emerald) 70%, var(--surface-raised)); }
.heat-cell[data-level="4"] { border-color: transparent; background: var(--emerald); }
```

**Detalle adicional:** la leyenda del mapa muestra solo niveles 0–3 pero el código genera hasta el nivel 4. Añadir el quinto cuadrito a la leyenda de la línea ~566.

**Verificación:** con datos reales, las horas de más escucha se ven en verde intenso y las vacías siguen neutras.

---

### C2. Las filas de los rankings miden 65 px y las cifras quedan desalineadas  [medido]

**Dónde:** CSS líneas 51–57 (`button, input, select { min-height: 42px }`) y 216 (`.entity-link`).

**Síntoma:** cada fila de artistas, canciones y álbumes mide 65 px (debería rondar 40 px). Con 20 filas, la tabla mide 1.336 px, y las cifras de la derecha aparecen alineadas arriba mientras el nombre queda más abajo.

**Causa:** los nombres son `<button class="entity-link">` y heredan el `min-height: 42px` pensado para botones de formulario. Además `td` usa `vertical-align: top`.

**Solución:**

```css
.entity-link { min-height: 0; }
td { vertical-align: middle; }
```

Con esto las filas bajan a unos 44 px (incluido el padding). Si se quiere un objetivo táctil de 44 px en móvil, se consigue con `padding` de la fila en lugar de `min-height` del botón.

**Efecto colateral positivo:** a igual altura de contenedor se ven más filas sin hacer scroll, lo que ayuda a resolver D3.

---

### C3. Números de 4 cifras sin separador de miles  [verificado]

**Dónde:** `numberFormat` (línea ~935) y `formatDecimal` (línea ~1072).

**Síntoma:** "1843 artistas", "2841 reproducciones" conviven con "24.977". El mismo dashboard muestra 4 cifras sin punto y 5 cifras con punto.

**Causa:** en español (`es-ES`), `Intl.NumberFormat` por defecto no agrupa los números de 4 cifras (regla de la RAE para `minimumGroupingDigits`).

**Solución:** forzar la agrupación y reutilizar las instancias (hoy `formatDecimal` crea una nueva en cada llamada):

```js
const numberFormat = new Intl.NumberFormat("es-ES", { useGrouping: "always" });
const decimalFormat = new Intl.NumberFormat("es-ES", { maximumFractionDigits: 2, useGrouping: "always" });
function formatNumber(value)  { return numberFormat.format(Number(value || 0)); }
function formatDecimal(value) { return decimalFormat.format(Number(value || 0)); }
```

Decisión de estilo a tomar: si prefieres el estilo sin separador en 4 cifras, entonces hay que **quitarlo** también de 5 en adelante; lo importante es que sea uniforme.

---

### C4. En móvil no hay ningún indicador de carga  [medido]

**Dónde:** CSS línea ~343 (`@media (max-width: 680px) { .load-status { display: none; } }`).

**Síntoma:** en móvil, "Cargando…", "Actualizado" y "No actualizado" desaparecen. Si la API tarda o falla, el usuario solo ve "—" sin explicación.

**Solución:** mostrar solo el punto de estado y ocultar el texto:

```css
@media (max-width: 680px) {
  .load-status { font-size: 0; }                       /* oculta el texto */
  .load-status::before { width: 10px; height: 10px; } /* punto más visible */
}
```

Mantener el texto accesible: añadir `aria-live` (ya está) y un `title` con el estado. Complementar con esqueletos de carga (ver V6).

---

### C5. Contraste insuficiente en el tema claro  [medido]

**Dónde:** CSS líneas 35–45 (`:root[data-theme="light"]`).

| Par de colores | Contraste actual | Mínimo AA (texto pequeño) |
|---|---|---|
| `--muted` `#7d8d84` sobre `#fffdf7` | **3,43:1** | 4,5:1 |
| `--muted` `#7d8d84` sobre `#d1d9d4` (selects, inputs, `surface-raised`) | **2,43:1** | 4,5:1 |
| Tema oscuro: `#a7bbb0` sobre `#111412` | 9,16:1 | OK |
| Botón primario: `#080a09` sobre `#22a66f` | 6,38:1 | OK |
| Cifra héroe `#22a66f` sobre `#111412` | 5,96:1 | OK |

**Solución propuesta (valores comprobados):**

```css
:root[data-theme="light"] {
  --muted: #56665d;            /* 5,98:1 sobre #fffdf7 · 4,95:1 sobre #e4e9e5 */
  --surface-raised: #e4e9e5;   /* en lugar de var(--sage) #d1d9d4, más limpio */
}
```

Con `--surface-raised` más claro, los selects e inputs del tema claro dejan de verse "sucios" (en la captura de revisión tienen un tono verde grisáceo pesado).

---

### C6. Restos de la paleta verde anterior  [código]

El último commit oscureció el dashboard (`--forest: #080a09`), pero quedan colores del verde antiguo codificados a mano:

| Ubicación | Valor | Problema |
|---|---|---|
| `.key-gate` (línea ~290) | `rgb(11 31 23 / 86%)` | Overlay verde sobre una app ahora casi negra |
| `.entity-profile-dialog::backdrop` (línea ~219) | `rgb(11 31 23 / 78%)` | Idem |
| `.favorite` (línea ~139) | `rgb(11 31 23 / 26%)` | Tarjetas del hero con tinte verde |
| `chartOptions()` tooltip (línea ~1360) | `#14382A` / `#0B1F17` | Tooltips verdes |

**Solución:** definir tokens y usarlos en todos lados.

```css
:root { --overlay: rgb(0 0 0 / 80%); --tooltip-bg: #1b201d; --tooltip-fg: #f2f0e8; }
:root[data-theme="light"] { --overlay: rgb(11 31 23 / 55%); --tooltip-bg: #0b1f17; }
```

En JS, leer `--tooltip-bg` con `getComputedStyle` como ya se hace con `chartColors()`.

---

### C7. El modal de detalle no se cierra al hacer clic fuera  [código]

**Dónde:** `<dialog id="entity-profile-dialog">`.

Se cierra con el botón "Cerrar" y con Escape (comportamiento nativo del `<dialog>`), pero no con clic en el fondo, que es lo que la mayoría espera, sobre todo en móvil.

```js
const profileDialog = document.getElementById("entity-profile-dialog");
profileDialog.addEventListener("click", event => {
  if (event.target === profileDialog) profileDialog.close();
});
```

Como el `<dialog>` tiene `padding: 0` y el contenido ocupa todo, `event.target === dialog` solo ocurre al pulsar el fondo.

---

## 3. Navegación y estructura

### N1. Las pestañas no se ven en la primera pantalla  [medido]

| | Escritorio (viewport 900 px) | Móvil (viewport 844 px) |
|---|---|---|
| Posición de las pestañas desde el inicio de la página | ~1.260 px | ~1.780 px |
| Altura total de la página (pestaña Rankings) | 3.957 px | 7.266 px |

Antes de llegar a las pestañas hay: cabecera, hero de ~430 px, barra de filtros y **12 tarjetas de KPIs** en 4 filas. La primera pantalla no contiene ninguna gráfica ni ranking; contiene títulos y números.

**Propuesta de estructura de página:**

```
┌ Barra superior fija ───────────────────────────────────────────┐
│ mss   [Hoy][7d][30d][Año][Siempre][Personalizado]   ◐  ⟳  ⎋    │
├ Hero compacto (franja) ────────────────────────────────────────┤
│ 24.977 reproducciones · Artista #1 · Canción #1 · Primera vez  │
├ 5 KPIs ────────────────────────────────────────────────────────┤
├ Pestañas: Resumen · Hábitos · Rankings · Historial · Descubrir ┤
└ Contenido de la pestaña ───────────────────────────────────────┘
```

Objetivo medible: las pestañas y el inicio del contenido visibles dentro de los primeros ~600 px en escritorio y ~700 px en móvil.

**Cómo llegar sin reescribir todo:**
1. Reducir el hero: quitar `min-height: 270px`, bajar `padding` a `clamp(18px, 2.5vw, 28px)`, pasar el título "Tu música, en datos." a una línea pequeña o eliminarlo (ya aparece en la pantalla de acceso).
2. Reducir los KPIs (ver D1).
3. Mover los KPIs y el hero **dentro** de la pestaña "Resumen" en lugar de encima de todas. Las demás pestañas arrancan directamente con su contenido.

---

### N2. Los filtros globales no afectan a todas las pestañas  [código + verificado]

El hero, los KPIs y las pestañas "Ritmo", "Rankings" y "Descubrimientos" responden al filtro de periodo. Pero:

- **"Informes y recap"** consulta siempre `range=all` y `range=year` (`loadReportTab`).
- **"Más métricas"** usa parámetros vacíos en `comparisons`, `milestones`, `data-quality`, `inactive-artists` y `range=all` para el resumen general.
- Los propios textos lo confirman ("La vista completa no depende del periodo seleccionado arriba"), pero el usuario cambia el filtro y la mitad de la pantalla no se mueve.

**Propuesta:**

1. Cada pestaña declara su alcance:

```html
<div class="tab-panel" id="panel-reports" data-scope="all" ...>
```

2. `activateTab` copia el alcance al `<body>`:

```js
document.body.dataset.scope = panel.dataset.scope || "filtered";
```

3. CSS:

```css
body[data-scope="all"] .filters,
body[data-scope="all"] .overview-grid { display: none; }
```

4. Etiqueta pequeña en la cabecera de cada sección: `Sigue el filtro` o `Todo el historial` (clase `.scope-badge`).

En "Más métricas", que mezcla ambos tipos de contenido, la etiqueta por tarjeta es obligatoria.

---

### N3. La barra de filtros es grande y mezcla responsabilidades  [verificado]

Hoy ocupa ~115 px con cuatro controles: Periodo (select), Fechas personalizadas (dos inputs), Evolución (select) y "Acciones" (un único botón "Limpiar fechas"), más una línea "Los filtros se actualizan automáticamente".

**Problemas:**
- "Evolución: Diaria/Semanal/Mensual/Anual" no es un filtro global: solo afecta a la gráfica de evolución.
- "Acciones" como etiqueta de un único botón es ruido.
- El mensaje "se actualizan automáticamente" ocupa una línea fija que casi nunca cambia.
- Un `<select>` obliga a abrir un menú para algo que se cambia constantemente.

**Propuesta:**
- Chips de periodo: `Hoy · 7 días · 30 días · Este mes · Este año · Siempre`, más un botón "Personalizado" que abre un popover con los dos inputs de fecha.
- La granularidad pasa al encabezado de la gráfica de evolución.
- "Limpiar fechas" se convierte en un botón "Restablecer" que solo aparece cuando hay un filtro distinto del predeterminado.
- Barra fija (sticky) y delgada, con un resumen: `Últimos 30 días · 1.284 reproducciones`.
- Mantener el `<select id="range-select">` oculto como fuente de verdad para no reescribir `rangeParams()`; los chips solo cambian su valor y disparan `change`.

```js
chips.forEach(chip => chip.addEventListener("click", () => {
  rangeSelect.value = chip.dataset.range;
  rangeSelect.dispatchEvent(new Event("change"));
  chips.forEach(c => c.setAttribute("aria-pressed", String(c === chip)));
}));
```

---

### N4. La pestaña activa no está en la URL  [código]

Hoy se guarda en `localStorage` (`mss-active-tab`). Esto impide compartir un enlace a "Rankings", usar el botón atrás o abrir una pestaña concreta desde un marcador.

```js
function tabFromHash() {
  const key = location.hash.slice(1);
  return tabButtons.find(b => b.id === `tab-${key}`);
}
// en activateTab:
history.replaceState(null, "", `#${button.id.replace("tab-", "")}`);
// al iniciar y en hashchange:
const initial = tabFromHash() || savedTab || tabButtons[0];
window.addEventListener("hashchange", () => { const t = tabFromHash(); if (t) activateTab(t); });
```

Reglas: solo `#nombre` simple, sin claves ni datos en el hash; conservar el `localStorage` como respaldo cuando no hay hash.

---

### N5. Contenido mal ubicado o duplicado  [verificado]

| Tema | Dónde aparece | Qué hacer |
|---|---|---|
| Hora favorita y día favorito | Tarjetas de "Récords" **y** gráficas "Tu hora favorita" / "Tu semana musical" | Quitar las dos tarjetas de récords (quedan 4) y resaltar la barra máxima en cada gráfica |
| Artistas/canciones/álbumes del año | "Recap" (Informes) **y** Rankings con filtro "Este año" | Unificar: selector de año en Rankings; Recap queda como resumen compartible |
| "Todo tu historial, de un vistazo" | Pestaña Informes, repite 9 datos que ya están en hero y KPIs | Fusionar con el hero cuando el alcance es "Siempre" |
| "Lo último que escuchaste" (sección 07, "Ahora suena") | Al final de "Descubrimientos y más" | Subirla al Resumen en formato de franja con las 5 últimas reproducciones |
| Secciones sin número | Calendario, Informes · historial, Informe general | Numerar todas o ninguna |

---

### N6. Nuevo mapa de pestañas

| Pestaña | Contenido |
|---|---|
| **Resumen** | Hero compacto, 5 KPIs, evolución, top 5 de artistas / canciones / álbumes (con "Ver todo"), últimas 5 reproducciones |
| **Hábitos** | Hora favorita, semana, mapa de escucha, entre semana/finde, calendario anual, sesiones, hora de inicio de sesión |
| **Rankings** | Artistas / Canciones / Álbumes (pestañas internas), obsesiones, rachas, constancia en el #1 |
| **Historial** | Recap por año, informes por periodo, volumen anual, quién dominó cada periodo (alcance: todo el historial) |
| **Descubrir** | Nuevos artistas, vida de los artistas, colaboraciones y featurings, hitos, maratones, regresos pendientes, calidad de datos (bloque "Avanzado" plegado) |

Esto reemplaza "Ritmo y récords / Rankings / Informes y recap / Descubrimientos y más / Más métricas". "Más métricas" desaparece como cajón de sastre.

---

## 4. Visualización de datos

### D1. Reducir de 12 a 5 KPIs  [medido]

Hoy hay 12 tarjetas (`kpiCards: 12`) en una rejilla de 3 columnas. Varias miden casi lo mismo.

**Propuesta, visibles:**

| KPI | Dato |
|---|---|
| Reproducciones | `total_plays` (ya está en el hero; puede ser el primero) |
| Artistas distintos | `unique_artists` |
| Canciones únicas | `unique_tracks` |
| Días con música | `active_days` |
| Racha actual o máxima | de `/api/streaks` |

Cada KPI con **variación frente al periodo anterior** (▲ 12 %) cuando el filtro lo permita. Un número aislado dice poco; con comparación cuenta una historia.

**Fusiones (tarjeta única "Ritmo diario"):** `Promedio en día activo`, `Promedio por día del periodo` y `Mediana diaria` pasan a una sola tarjeta con tres valores pequeños.

**Fusión "Repetición":** `Repeticiones` y `Promedio por canción` en una tarjeta.

**Pasan a un bloque plegable "Más métricas" (dentro de Resumen):** Álbumes, Descubrimiento de artistas, Concentración del top 10, Artistas de una canción.

**Renombrados para que se entiendan sin leer la nota:**
- "Artistas de una canción" → "Artistas de un solo tema".
- "Concentración del top 10" → "% de tu escucha en el top 10".
- "Descubrimiento de artistas" → "% de reproducciones que fueron un artista nuevo".

---

### D2. La gráfica de evolución es ilegible y sus etiquetas no respetan la granularidad  [verificado + código]

**Problemas:**
- Tres series (Reproducciones, Canciones, Artistas) comparten el mismo eje Y. En vista diaria con muchos puntos, las líneas se amontonan.
- Las etiquetas del eje X usan `formatDate(row.period)` siempre: aunque elijas "Mensual" o "Anual", se muestra una fecha completa del tipo "1 mar 2024" en lugar de "mar 2024" o "2024".
- `pointRadius: 1.5` con cientos de puntos añade ruido.

**Propuesta:**

1. Una sola serie visible, con selector en el encabezado de la tarjeta:

```html
<select class="panel-control" id="timeline-metric" aria-label="Métrica de la evolución">
  <option value="plays">Reproducciones</option>
  <option value="artists">Artistas</option>
  <option value="tracks">Canciones</option>
</select>
```

2. Etiquetas por granularidad:

```js
function formatPeriodLabel(value, unit) {
  const d = new Date(`${String(value).slice(0, 10)}T12:00:00`);
  if (Number.isNaN(d.getTime())) return String(value);
  if (unit === "year")  return String(d.getFullYear());
  if (unit === "month") return new Intl.DateTimeFormat("es-ES", { month: "short", year: "numeric" }).format(d);
  return dateFormat.format(d);
}
```

3. Sin puntos cuando hay más de ~60 datos (`pointRadius: rows.length > 60 ? 0 : 3`) y `pointHoverRadius: 4`.
4. Si hay más de ~180 puntos diarios, sugerir o aplicar una media móvil de 7 días como segunda línea suave.
5. Mover el selector "Evolución" (granularidad) desde la barra de filtros a esta tarjeta.

---

### D3. Más gráficas: mejoras puntuales  [verificado]

| Gráfica | Mejora |
|---|---|
| Tu hora favorita | Resaltar la barra máxima con el color de acento y dejar el resto atenuado. Mostrar en el título la conclusión: "Escuchas más a las 22:00". |
| Tu semana musical | Idem: resaltar el día máximo. |
| Entre semana o finde | Mostrar la diferencia porcentual ("+25 % en fin de semana"). |
| Volumen anual | Etiquetar el valor encima de cada barra (hay pocos años). |
| Mapa de escucha | Aplicar C1. Resaltar al pasar (`hover`) la fila y la columna. Añadir una versión compacta en móvil (hoy exige 720 px de ancho con scroll horizontal). |
| Calendario anual | Etiquetas de meses sobre la cuadrícula, resumen en `aria-label` y celdas más grandes en móvil (ver A1). |
| Todas | Tooltips con tokens (`--tooltip-bg`), ejes con menos líneas de cuadrícula y formato numérico unificado (C3). |

**Títulos con conclusión** (patrón de las apps de datos más cuidadas): generar el título a partir del dato. Ejemplos: "Escuchas más a las 22:00", "Los sábados escuchas un 28 % más que los lunes", "2026 es tu año con más reproducciones". Se calculan en el cliente con los datos ya cargados.

---

### D4. Rankings: doble scroll y poca jerarquía  [medido]

**Problema de scroll:** cada tabla (`.rank-table`) tiene `max-height: min(66vh, 720px)` con scroll interno (en la medición: 594 px visibles de 1.336 px en escritorio, 557 de 1.336 en móvil), y además un paginador y un selector global "Filas por página". En móvil es una trampa de scroll: el dedo cae dentro de la tabla y no desplaza la página.

**Problema de jerarquía:** en canciones, el título y los artistas son **un solo enlace** ("Título — A, B, C") con el mismo peso visual. Los álbumes no muestran su artista. Las cifras no tienen contexto relativo.

**Propuesta:**

1. Quitar `max-height` y `overflow` de `.rank-table`; dejar solo la paginación.
2. Una sola barra de controles para el ranking (métrica, créditos, filas por página) y pestañas internas **Artistas | Canciones | Álbumes** en lugar de tres tarjetas apiladas.
3. Fila con dos líneas y barra proporcional (reutilizando la clase `.rank-subline` que ya existe en el CSS):

```
 1  Not Like Us                              802  ████████████
    Kendrick Lamar, Travis Scott            reprod.
```

```js
// extensión de renderTable: columna con subtítulo
{ label: "Canción", key: "title", profile: "track", sub: row => formatArtists(row.artists) }
// dentro del renderizado de la celda:
if (column.sub) {
  const sub = document.createElement("span");
  sub.className = "rank-subline";
  sub.textContent = column.sub(item);
  cell.append(sub);
}
```

4. Barra proporcional detrás o debajo de la cifra: `width: calc(var(--value) / var(--max) * 100%)`, con `--value` y `--max` calculados al renderizar.
5. Álbumes: añadir el artista principal como subtítulo (necesita que `/api/top?entity=album` lo devuelva; si no lo hace, es un cambio pequeño en `stats_sql.py`).
6. Resumen: un **top 5** con "Ver todo →" que lleve a Rankings.

---

### D5. Recap: el año está fijo  [código]

`loadReportTab` usa `const year = new Date().getFullYear()` y consulta `range=year`. El título dice "Recap de este año y de los anteriores", pero solo se puede ver el año en curso; los anteriores aparecen como tarjetas resumen sin sus rankings.

**Propuesta:** selector de año (a partir de las filas de `/api/recap`) y consultas con `from=YYYY-01-01&to=YYYY-12-31` (la API ya acepta `from`/`to` por el `rangeParams()` actual). Mover los tres rankings anuales a la pestaña Rankings (con ese selector) y dejar en Historial el resumen compartible + las tarjetas por año.

---

### D6. Historial de informes con 9 columnas  [código]

La tabla de informes muestra Periodo, Reproducciones, Días activos, Artistas, Canciones, Álbumes, Artista #1, Canción #1 y Álbum #1, con celdas largas del estilo "Título — Artistas · 12".

**Propuesta:** columnas visibles: Periodo, Reproducciones, Días activos, Artista #1. Al tocar una fila, se despliega el detalle (canción y álbum #1, artistas, canciones, álbumes). En móvil, cada fila es una tarjeta apilada. Mantener la gráfica "Quién dominó cada periodo" encima.

---

### D7. Estados de carga, vacíos y error  [verificado + código]

- **Esqueletos (skeletons):** hoy las cifras muestran "—" hasta que llega la respuesta. Sustituir por bloques con shimmer de la forma real de cada tarjeta.

```css
.is-loading .metric-value,
.is-loading .record-value { color: transparent; border-radius: 6px;
  background: linear-gradient(90deg, var(--surface-raised) 25%, var(--border) 50%, var(--surface-raised) 75%);
  background-size: 200% 100%; animation: shimmer 1.2s linear infinite; }
@keyframes shimmer { to { background-position: -200% 0; } }
```

- **Vacíos con acción:** "Sin datos en este periodo." → "No hay reproducciones en este periodo. Prueba con **Siempre**" con un botón que cambie el filtro.
- **Errores:** el banner de error está bien; añadir un botón "Reintentar" que llame a `loadDashboard({ refresh: true })`.
- **Datos obsoletos al cambiar de filtro:** mantener el contenido anterior atenuado (`opacity: .5`) mientras carga el nuevo, en lugar de mostrarlo igual que si estuviera actualizado.

---

## 5. Diseño visual y pulido

| Aspecto | Observación | Propuesta |
|---|---|---|
| Tipografía de datos | Cifras de tablas en Inter, pero KPIs y rangos en Fraunces (serif, cifras no tabulares) | `font-variant-numeric: tabular-nums` en `td.number-cell`, `.compare-value` y `.report-stat strong`; mantener Fraunces solo para titulares y cifras héroe |
| Escala tipográfica | Tamaños sueltos (`.69rem`, `.72rem`, `.75rem`, `.76rem`, `.77rem`, `.78rem`, `.79rem`, `.8rem`, …) | Definir 5–6 tokens (`--fs-xs: .75rem`, `--fs-sm: .875rem`, `--fs-md: 1rem`, `--fs-lg: 1.25rem`, `--fs-xl: 1.75rem`, `--fs-hero: clamp(3rem,7vw,5.7rem)`) y sustituir |
| Espaciado | Valores sueltos (7, 9, 11, 13, 14, 15, 17 px) | Escala de 4/8 px (`--space-1…--space-8`) |
| Radios | 5, 8, 12, 15, 16, 18, 20, 24, 28 px | Reducir a 3 tokens: `--r-sm: 8px`, `--r-md: 14px`, `--r-lg: 22px` |
| Sombras | Todas las tarjetas llevan `box-shadow`; en fondo casi negro apenas se aprecian | Quitar la sombra en tema oscuro y usar borde sutil; mantenerla solo en el claro |
| Hero | Muy alto, con un título que repite la pantalla de acceso | Franja compacta (ver N1); mantener el número grande en verde como único elemento protagonista |
| Color de acento | Verde para todo + dorado para récords/rachas | Verde = dato principal; dorado = solo "récords". Evitar un tercer color en gráficas |
| Animaciones | Cada panel/tarjeta entra con `panel-arrive` en cada render | Mantener solo en cambio de pestaña; quitar de las tarjetas individuales para evitar parpadeo al cambiar filtros |
| Tarjetas con alturas desiguales | `align-items: start` en la rejilla deja tarjetas de distinta altura lado a lado | Usar `align-items: stretch` en pares y definir alturas mínimas coherentes de gráfica |
| Inputs de fecha | El formato depende del navegador (en la prueba se vio `mm/dd/yyyy`) | Con el popover de "Personalizado", mostrar el rango elegido como texto formateado con `Intl` |
| Pantalla de acceso | Placeholder `APP_API_KEY` (lenguaje de desarrollador) | Placeholder "Clave de acceso", botón mostrar/ocultar y mensaje de error claro |

---

## 6. Móvil

### M1. Navegación inferior  [medido]

En móvil solo caben **3 de las 5 pestañas** sin desplazar la barra (`tabsVisibleWithoutScroll: 3`), y la barra está a ~1.780 px del inicio.

**Propuesta:** con 5 pestañas, convertir la `nav.section-nav` en barra inferior fija en pantallas ≤ 680 px:

```css
@media (max-width: 680px) {
  .section-nav {
    position: fixed; inset: auto 0 0 0; margin: 0; border-radius: 18px 18px 0 0;
    padding: 6px 6px calc(6px + env(safe-area-inset-bottom));
    justify-content: space-around; overflow: visible;
  }
  .tab-button { flex: 1; flex-direction: column; font-size: .68rem; padding: 0 4px; }
  .shell { padding-bottom: calc(76px + env(safe-area-inset-bottom)); }
}
```

Añadir un ícono SVG pequeño a cada pestaña para que quepan los cinco nombres cortos (Resumen, Hábitos, Rankings, Historial, Descubrir).

### Otros puntos móviles

- **Filtros:** panel colapsable detrás de un botón, o chips con scroll horizontal; hoy ocupan unos 330 px antes del primer dato.
- **Tablas anchas** (historial, vida de artistas, pares): convertir cada fila en tarjeta apilada ≤ 680 px.
- **Mapa de escucha:** `min-width: 720px` fuerza scroll horizontal. Alternativa: mostrar 4 franjas horarias (madrugada, mañana, tarde, noche) × 7 días.
- **Modal de detalle:** a pantalla completa (`width: 100vw; max-height: 100dvh; border-radius: 0`) y cierre con clic fuera (C7).
- **Calendario:** celdas de 10 px → imposibles de pulsar. Aumentar a 14 px con scroll horizontal y mes actual visible por defecto.
- **Tema:** usar `prefers-color-scheme` como valor inicial cuando no haya preferencia guardada (hoy siempre arranca en oscuro).

---

## 7. Accesibilidad

| ID | Hallazgo | Solución |
|---|---|---|
| A1 | 0 de 21 `<th>` con `scope` | En `renderTable`: `th.scope = "col"` |
| A2 | Tablas sin título accesible | Añadir `aria-label` o `<caption class="sr-only">` con el título de la tarjeta |
| A3 | 7 `<canvas>` solo con `aria-label` genérico | Añadir `role="img"` y un resumen dinámico ("Pico a las 22:00 con 1.551 reproducciones"); ofrecer `<details>` "Ver datos" con una tabla |
| A4 | Calendario con `role="grid"` pero sin filas/celdas ARIA | Usar `role="img"` con resumen o implementar la semántica completa de grid |
| A5 | Celdas del calendario de 10–12 px | Objetivos táctiles ≥ 24 px o alternativa de lista por mes |
| A6 | Contraste del tema claro (C5) | Ver C5 |
| A7 | Pantalla de acceso: `aria-modal` sin atrapar el foco; el fondo sigue enfocable | Marcar `<main>` con `inert` mientras el acceso está abierto |
| A8 | Botones solo con ícono (tema, actualizar, salir) | Ya tienen `aria-label`; añadir `title` para ratón |
| A9 | Estado de carga solo visual | `aria-busy="true"` en el panel mientras carga |
| A10 | Orden de foco y foco visible | Ya hay `:focus-visible` dorado; comprobar que no queda oculto bajo la barra fija |

---

## 8. Rendimiento y mantenimiento

### P1. Un solo archivo de 2.375 líneas

- Separar en `public/styles.css`, `public/app.js` (y opcionalmente módulos por pestaña). Beneficios: caché independiente en el navegador, diffs legibles y más fácil dar instrucciones a Copilot por archivo.
- No requiere framework; basta con `<link rel="stylesheet">` y `<script src="app.js" defer>`.

### P2. Dependencias externas

- Chart.js se carga desde jsDelivr sin comprobación de integridad. Añadir `integrity` y `crossorigin="anonymous"`, o copiarlo a `public/vendor/chart.umd.min.js`. Con esto el dashboard no depende de un CDN y funciona offline.
- Fuentes de Google: ya usan `display=swap`. Considerar alojarlas en el proyecto (evita una petición de terceros y el parpadeo de fuente).

### P3. Caché y Vercel

- `vercel.json` usa el esquema antiguo (`builds` + `routes`). Funciona, pero conviene probar en una rama la migración al formato actual (`rewrites`, `headers`).
- Añadir cabeceras de caché largas para `/vendor/*`, `/styles.css` y `/app.js` con nombre versionado, y `no-cache` para `/`.

### P4. Peticiones

- La pestaña "Informes" pide `report-history` con `limit=2000` en una sola respuesta y el resumen general se vuelve a pedir en varias pestañas (`range=all` en Informes y Más métricas). La caché de 60 s ayuda, pero conviene: paginar en servidor o limitar a 120 periodos con "cargar más".
- El modal de perfil ya carga bajo demanda; mantenerlo así.

### P5. Pruebas visuales

Añadir una prueba de humo con Playwright que levante la página con una API simulada (similar a la usada en esta revisión), recorra las cinco pestañas en 1440 px y 390 px y guarde capturas. Sirve para detectar regresiones como C1 (mapa de calor sin color) antes de desplegar. El script de esta revisión puede adaptarse.

---

## 9. Plan de trabajo por fases

### Fase 1 · Correcciones (rápido)
- [ ] C1 Color del mapa de calor y leyendas (con nivel 4)
- [ ] C2 `min-height` del `.entity-link` y `vertical-align: middle`
- [ ] C3 `useGrouping: "always"` y reutilizar `Intl.NumberFormat`
- [ ] C4 Estado de carga visible en móvil
- [ ] C5 Tokens del tema claro con contraste ≥ 4,5:1
- [ ] C6 Tokens de overlay y tooltip
- [ ] C7 Cerrar el modal con clic fuera

**Resultado esperado:** ningún fallo visible; los rankings pasan de 65 a ~44 px por fila.

### Fase 2 · Estructura y navegación
- [ ] N1 Hero compacto y KPIs dentro de "Resumen"
- [ ] D1 5 KPIs visibles + bloque "Más métricas"
- [ ] N3 Chips de periodo y barra sticky
- [ ] N2 Alcance por pestaña (`data-scope`) y etiquetas
- [ ] N4 Pestaña en la URL
- [ ] N6 Nuevo mapa de pestañas

**Resultado esperado:** pestañas visibles en la primera pantalla; ningún filtro "engaña".

### Fase 3 · Datos y visualización
- [ ] D2 Evolución con una serie y etiquetas por granularidad
- [ ] D3 Resaltados y títulos con conclusión
- [ ] D4 Rankings sin doble scroll, filas de dos líneas, pestañas internas
- [ ] D5 Recap con selector de año
- [ ] D6 Historial compacto
- [ ] D7 Esqueletos, vacíos con acción y reintento

### Fase 4 · Móvil y accesibilidad
- [ ] M1 Navegación inferior
- [ ] Tablas a tarjetas ≤ 680 px, modal a pantalla completa, calendario táctil
- [ ] A1–A10

### Fase 5 · Mantenimiento
- [ ] P1 Separar CSS/JS
- [ ] P2 Chart.js con integridad o local; fuentes locales
- [ ] P3 Cabeceras de caché; revisar `vercel.json`
- [ ] P4 Paginación de informes
- [ ] P5 Prueba visual con Playwright

---

## 10. Criterios de aceptación

| Criterio | Cómo comprobarlo |
|---|---|
| Pestañas visibles sin hacer scroll | A 1440×900 y 390×844, la barra de pestañas está dentro del viewport |
| Mapa de calor con 5 niveles de color | Con datos reales, se distinguen horas altas y bajas; la leyenda tiene 5 niveles |
| Filas de ranking ≤ 48 px | Medir `tbody tr` en `#top-artists-table` |
| Números consistentes | "1.843" y "24.977" con el mismo criterio de agrupación |
| Contraste AA | Texto tenue ≥ 4,5:1 en ambos temas (herramienta de contraste del navegador) |
| Sin doble scroll en rankings | En móvil, un gesto vertical sobre la tabla desplaza la página |
| Indicador de carga en móvil | Visible con red lenta simulada |
| Alcance de filtros claro | En Historial, la barra de filtros no aparece o está atenuada; cada sección indica su alcance |
| Enlace a pestaña | `…/#rankings` abre Rankings directamente |
| Teclado | Tab recorre filtros, pestañas y filas; Escape cierra el modal |
| Sin regresiones visuales | Capturas de las 5 pestañas en 2 tamaños coinciden con las de referencia |

---

## 11. Sugerencia para aplicar los cambios con Copilot

Dado que usas `PLAN.md` y Copilot por fases, un mensaje por fase funciona mejor que un prompt gigante:

```text
Lee mss-informe-mejoras.md. Implementa SOLO la Fase 1 (C1–C7) en public/index.html.
No cambies la estructura HTML ni la API. Después de cada cambio, ejecuta los tests
existentes (pytest) y describe qué línea modificaste. No avances a la Fase 2.
```

Y para la Fase 2:

```text
Implementa N1, D1, N3, N2 y N4 de mss-informe-mejoras.md. Mantén el <select id="range-select">
como fuente de verdad (oculto) para no reescribir rangeParams(). Conserva todos los id de los
elementos que usa el JavaScript. Verifica con capturas a 1440 px y 390 px.
```

---

## 12. Qué no se pudo comprobar

- El aspecto con tus **datos reales** (escalas, nombres largos, picos atípicos, artistas con muchos featurings).
- La tipografía real (Fraunces e Inter) en el entorno de revisión.
- El comportamiento del dashboard sobre el despliegue real en Vercel (latencias, errores 503).
- Los endpoints de la API más allá de la forma de datos que consume el frontend; los cambios D4 (artista en álbumes) y D6 (paginación) podrían requerir ajustes en `app.py` y `core/stats_sql.py`.
- Navegadores distintos de Chromium (Safari iOS en particular, por `color-mix`, `<dialog>` y `100dvh`).

Con capturas del sitio real en escritorio y móvil, o con una respuesta de ejemplo de cada endpoint, se pueden cerrar estos puntos.
