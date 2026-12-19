# mss · Refactorización de diseño (revisión de v6.0)

Guía para que Copilot aplique, por fases, una refactorización de diseño sobre `JhayDarko/mss` (commit `89b5a7d`, "v6.0", 14-dic-2026). Incluye diagnóstico verificado, nueva arquitectura de información, sistema de diseño, especificación de pantallas y componentes, correcciones concretas y **directrices para añadir contenido en el futuro**.

---

## 0. Cómo usar este documento

- Cada hallazgo tiene un ID (`D-xx` defecto, `IA-xx` estructura, `DS-xx` sistema de diseño, `C-xx` componente, `G-xx` guía de contenido).
- Prioridad: **P0** error visible o de uso, **P1** estructura y coherencia, **P2** pulido.
- Etiquetas de evidencia: **[verificado]** observado al ejecutar la app, **[medido]** calculado en el navegador, **[código]** visto en el código.
- La sección 10 trae el plan por fases con un prompt listo para Copilot por fase; la sección 11, los criterios de aceptación medibles.
- Orden recomendado: Fase 1 (defectos) → Fase 2 (estructura) → Fase 3 (sistema de diseño y componentes) → Fase 4 (contenido y pulido) → Fase 5 (código y pruebas).

---

## 1. Alcance y metodología

- Se clonó el repositorio (`v6.0`: `index.html` 790 líneas, `styles.v1.css` 627, `app.v1.js` 3.152) y se ejecutó la app real en Chromium con una **API simulada**, en 7 configuraciones: escritorio 1440×900 (claro y oscuro), 1280×720, tablet 820×1180, móvil 390×844 (claro y oscuro) y 360×740. Se recorrieron las seis pestañas, incluida **Ajustes**, y se pasó una **auditoría automática** de desbordes, texto cortado, tamaños táctiles y tamaños de fuente (apéndice A).
- **No se usó la clave contra el sitio en vivo.** Los datos son inventados: se juzga estructura, comportamiento y diseño, no tus cifras ni la escala de tus gráficas. La copia del sitio desplegado que obtuve ya incluye Ajustes y "Más métricas (7)", así que parece estar en v6.
- Google Fonts no cargaba en mi entorno; Fraunces e Inter usaron fuentes de respaldo.
- Tests: **210 pasan y 1 falla** (`test_console_output_escapes_characters_unavailable_in_windows_code_page`, compara `\r\n` y falla fuera de Windows; ver `D-21`).
- No se ejecutó `visual_smoke.py` ni se revisó en profundidad el endurecimiento del registro de Pano (solo se comprobó que el endpoint cron exige `CRON_SECRET`). En escritorio no examiné visualmente Descubrir ni Avanzado (sí su auditoría automática; en móvil sí vi Descubrir).

---

## 2. Qué mejoró desde v5.1 (verificado)

| Antes | Ahora |
|---|---|
| Sondeo de "Ahora suena" cada 1 s | **10 s** con retroceso exponencial |
| Caché inmutable sin versión | Enlaces con `?v=5.4` |
| Página saltaba ~570 px al cargar | `scrollY = 0` al cargar en todos los tamaños |
| 7 KPIs ocultos sin acceso | Bloque plegable "Más métricas (7)" |
| Contraste del tema claro | Tokens `--link`, `--gold-ink`, `--focus`, `--emerald-ink` |
| Hash de Chart.js sin verificar | Chart.js servido desde `/vendor/` y **carga correctamente con su `integrity`** |
| Pestañas a 1.085 px (escritorio) | Pestañas a **456 px**, KPIs en una fila de 5, hero de 116 px |
| Filtros de 167 px | Barra fija de 48 px con chips y popover "Personalizado" |
| Récords duplicados | 4 tarjetas de récords |
| Mapa de calor sin color, tablas sin `scope` | Corregido |

La base es buena. Lo que queda es de **coherencia y lógica de pantalla**: la navegación salta de sitio, hay controles duplicados y mal ubicados, hay pantallas de móvil con texto superpuesto y el contenido no está repartido por la pregunta que responde.

---

## 3. Diagnóstico

### 3.1 Defectos visibles (P0)

**D-01 · La barra de pestañas cambia de posición según la pestaña**  [medido]
A 1440×900 la barra de pestañas está en y=456 (Hábitos, Rankings, Descubrir), y=192 (Historial, Ajustes) y y=580 (Avanzado). Al cambiar de pestaña, el siguiente clic cae en otro sitio y la página "salta". Causa: el hero, los KPIs y el filtro aparecen o desaparecen según `data-scope`.

**D-02 · "Más métricas (7)" está debajo de la barra de pestañas**  [verificado]
El `<details class="more-metrics">` está en el HTML después de `<nav class="section-nav">`. Pertenece al grupo de KPIs, pero visualmente parece contenido de la pestaña y empuja el contenido al abrirse. Al desplegarse, 7 tarjetas en 5 columnas dejan una última fila de 2 con huecos, y "Promedio por canción" va en dorado sin razón.

**D-03 · Hero roto en tablet (680–1000 px)**  [verificado]
A 820 px las tres tarjetas del hero quedan apretadas a la derecha en 118 px de ancho y se cortan: "Kendrick La…", "2 mar 2024, …". Las tarjetas tienen alturas distintas y sus bordes superiores no coinciden en escritorio (95 px, 88 px y 95 px); el texto "2 MAR 2024 — 13 DIC 2026" casi toca el borde superior.

**D-04 · Texto superpuesto en tablas apiladas de móvil**  [verificado]
En Descubrir ("La vida de tus artistas"), las etiquetas "REGRESOS ≥30 DÍAS" y "DÍAS DESDE LA ÚLTIMA" se montan sobre sus valores. Causa: `td { grid-template-columns: minmax(88px, .72fr) minmax(0, 1.28fr) }` con etiquetas más anchas que 88 px.

**D-05 · Rankings apilados en móvil ocupan demasiado**  [medido]
Cada puesto del ranking es una tarjeta de ~116 px con tres filas (`#`, `ARTISTA`, `REPRODUCCIONES`). El "#" queda arriba a la izquierda y el número "1" a la derecha. Un top 20 mide ~2.300 px de scroll para 20 nombres y 20 cifras. La página de Rankings en móvil llega a 8.977 px.

**D-06 · Etiquetas del eje X superpuestas en móvil**  [verificado]
En "Quién dominó cada periodo" (Historial) las etiquetas "Semana del 21 dic 2025" y "Semana del 21 jun 2026" se escriben una encima de otra.

**D-07 · Barra fija de filtros demasiado alta en móvil**  [medido]
Mide 125 px (15 % del alto de pantalla) porque los chips envuelven en 2 filas y "Personalizado" en una tercera. Está fija, así que ese espacio se pierde siempre.

**D-08 · Primera pantalla de móvil sin datos**  [medido]
Hero (355 px) + "Ahora suena" (115 px) + filtros (125 px) = 595 px antes de los KPIs; las gráficas empiezan por debajo de 1.100 px. "Ahora suena" ocupa 115 px incluso sin reproducción ("No hay una canción reproduciéndose").

**D-09 · "Ahora suena" mal resuelto**  [verificado]
- La franja de escritorio tiene tres columnas flotantes (título, artista, álbum) sin alineación ni relación con la rejilla.
- El título se corta con puntos suspensivos a 1280 px, 820 px y móvil; en tablet recibe solo 200 px.
- Aparece en **todas** las pestañas, también en Historial y Ajustes, donde no aporta.
- El mismo rótulo "Ahora suena" se usa en la sección 07 ("Lo último que escuchaste"), que es otra cosa.

**D-10 · Ritmo vertical roto en Ajustes**  [verificado]
Las tarjetas resumen tocan el párrafo de la cabecera y la barra de acciones (≈0–1 px de separación); las subpestañas tocan la barra de acciones. No hay un espaciado único entre bloques.

**D-11 · Etiqueta de alcance suelta**  [verificado]
"Todo el historial" / "Sigue el filtro seleccionado" es un chip huérfano entre "Ahora suena" y las pestañas, sin relación con ningún bloque.

**D-12 · Dos controles de periodo en Rankings**  [verificado]
Los chips (Hoy…Siempre) definen el periodo; además Rankings tiene un selector "Año: Periodo seleccionado". Son dos controles para lo mismo.

**D-13 · Controles de Rankings repartidos en tres sitios**  [verificado]
"Año" y "Filas por página" arriba a la derecha del encabezado; las pestañas Artistas/Canciones/Álbumes en la tarjeta; "Por reproducciones" y "Créditos" en la cabecera del panel. Además hay duplicados: el título "Artistas" repite la pestaña activa y "Orden: Reproducciones" repite el valor del selector.

**D-14 · Barras de ranking demasiado separadas del nombre**  [verificado]
La barra proporcional ocupa casi todo el ancho y el valor queda pegado al borde derecho: entre "Kendrick Lamar" y "2.420" hay ~800 px a 1440 px. Hay que recorrer toda la fila con la vista para leer el dato.

**D-15 · Tamaños táctiles y de fuente insuficientes**  [medido]

| Elemento | Medida | Mínimo recomendado |
|---|---|---|
| `summary` de "Más métricas" | 118×16 px | 44 px de alto |
| `summary` de "Ver datos del gráfico" | 248×15 px | 44 px de alto |
| `button.entity-link` en tablas | 187×16 px | 44 px de alto de fila pulsable |
| Etiquetas con 9,76–10,24 px | "Ahora suena", "Día" del mapa, fecha del hero | 12 px |
| Etiquetas con 11–11,2 px | `favorite-label`, `th`, `settings-search label`, `brand-caption`, créditos | 12 px |

**D-16 · Datos de contexto duplicados**  [código]
- Hero "Tu primer scrobble" y "Informe general" (Historial) muestran el primer y último scrobble.
- Hero "Reproducciones", KPIs y "Informe general → Reproducciones totales".
- La tarjeta de Rachas repite "Días activos 825", el mismo valor del KPI "Días con música".
- "Constancia en el #1" y "Quién dominó cada periodo" son dos vistas de lo mismo en pestañas distintas.

**D-17 · Numeración de secciones sin sentido**  [código]
Eyebrows `01 · RITMO…`, `02`, `03`, `04`, `05`, `06`, `07 · AHORA SUENA`, `08` más otras sin número (calendario, informes, informe general). La numeración recorre las pestañas, así que el usuario no puede relacionarla con nada.

**D-18 · Tablas con columnas poco informativas**  [verificado]
En "Constancia en el #1", "Primera vez" y "Última vez" muestran el mismo texto ("Semana del 1 abr 2024", "Semana del 1 oct 2026") en todas las filas.

**D-19 · Vocabulario mixto**  [código]
"Reproducciones" y "scrobbles" (en "Tu primer scrobble", "Tu año en scrobbles").

**D-20 · Anchura máxima de 1.680 px**  [código]
`.shell { max-width: 1680px }`: en monitores anchos las tarjetas se estiran y las líneas de texto y tablas quedan muy largas.

**D-21 · Un test no es portátil**  [verificado]
`tests/test_musicbrainz.py:240` falla fuera de Windows por comparar `\r\n` con `\n`. Hacerlo independiente del sistema operativo.

### 3.2 Problemas de estructura (P1)

**IA-01 · El resumen global no pertenece a ninguna pestaña.** Hero, KPIs y filtro viven encima de las pestañas y se ocultan según el alcance, de ahí el salto de D-01. Si ese bloque fuera una pestaña ("Resumen"), la barra de navegación estaría siempre en el mismo sitio.

**IA-02 · "Avanzado" es un cajón de sastre.** Mezcla (`data-scope="mixed"`) contenido filtrado (sesiones, enriquecimiento) y de todo el historial (comparativas, hitos, maratones, calidad de datos, regresos pendientes, informe general). El usuario no puede predecir qué obedece al filtro.

**IA-03 · "Ajustes" es una herramienta de mantenimiento, no una vista de estadísticas.** Comparte la barra de pestañas con las vistas analíticas, pero no usa periodo, hero ni KPIs. Tiene su propio sistema de pestañas internas, barra de acciones y formularios.

**IA-04 · Contenido donde no se espera.** "Rachas que no se rompen" está en Rankings (es un hábito). "Constancia en el #1" está en Rankings (es historial). "Volumen anual" está en Hábitos pero es un dato anual. "Lo último que escuchaste" está al final de Descubrir. "Calidad de datos" está en Avanzado (es mantenimiento).

**IA-05 · Dos barras fijas apiladas.** `.filters` fija en `top: 0` (48 px) y `.section-nav` fija en `top: 56px` (58 px): en escritorio quedan ~114 px permanentemente ocupados (13 % de 900 px).

**IA-06 · Seis pestañas en la barra inferior de móvil.** Con 390 px de ancho cada pestaña mide ~65 px, con etiquetas de ~11 px muy apretadas ("Descubrir", "Avanzado", "Ajustes"). La recomendación habitual es un máximo de 5.

### 3.3 Problemas del sistema de diseño (P1/P2)

**DS-01 · Sin escala tipográfica.** Hay **más de 45 valores distintos** de `font-size` (de `.62rem` a `3.8rem`, con variantes como `.69`, `.7`, `.72`, `.74`, `.75`, `.76`, `.77`, `.78`, `.79`, `.8`, `.81`, `.82`, `.83`, `.84`...).

**DS-02 · Sin escala de espaciado.** Los márgenes y separaciones son valores sueltos; no existen variables `--space-*`.

**DS-03 · 14 radios de borde distintos** (3, 5, 8, 11, 12, 15, 16, 18, 20, 24 px, 999 px, 50 %…).

**DS-04 · Solo 3 puntos de corte** (680, 1000 y 1100 px). Nada entre 680 y 1000 (tablet) ni por encima de 1100 con control del ancho; los cortes están dispersos y no son semánticos.

**DS-05 · Capas (`z-index`) con números mágicos** (3, 4, 6, 8, 10).

**DS-06 · Código monolítico.** `app.v1.js` tiene 3.153 líneas, 107 funciones y 26 variables de estado en un único cierre; `styles.v1.css`, un solo archivo. Añadir contenido hoy exige tocar HTML, CSS y JS en puntos dispersos.

**Seguridad de la interfaz (comprobado):** de 21 usos de `innerHTML`, todas las interpolaciones de datos externos pasan por `escapeHtml`; las 6 que no lo hacen son numéricas. Mantener esa disciplina (ver `G-09`).

---

## 4. Arquitectura de información propuesta

### 4.1 Estructura general

```
┌ Cabecera (estática) ─────────────────────────────────────────────────┐
│ ◎ mss         [♪ Luther — Kendrick Lamar]*          ●  ☾  ⟳  ⚙  ⎋    │
├ Barra de aplicación (FIJA, una sola, 56 px) ─────────────────────────┤
│ Resumen  Hábitos  Rankings  Historial  Descubrir │ Hoy 7d 30d Mes Año Siempre  Personalizado ▾ │
├ Contenido de la pestaña (ancho máx. 1280 px, centrado) ──────────────┤
└──────────────────────────────────────────────────────────────────────┘
* La píldora "Ahora suena" solo aparece mientras suena algo.
```

Reglas:
1. **Una sola barra fija** que combina pestañas (izquierda) y periodo (derecha). Su posición vertical nunca cambia entre pestañas.
2. En pestañas de alcance **"todo el historial"**, el bloque de periodo sigue ocupando su sitio pero se sustituye por la etiqueta no interactiva `Todo el historial` (mismo ancho, sin saltos).
3. **Ajustes** sale de las pestañas: se abre desde el icono ⚙ de la cabecera (`#settings`), con su propia cabecera ("← Volver a estadísticas") y sin barra de periodo.
4. **Móvil:** barra superior fija de 48 px con chips de periodo en una sola fila desplazable; **navegación inferior fija con 5 pestañas** (sin Ajustes); ⚙ en la cabecera.
5. **"Ahora suena"** deja de ser una tarjeta global: pasa a ser una píldora en la cabecera visible solo si suena algo (al pulsarla, un popover con título, artista, álbum y estado). Su panel de detalle completo vive en **Resumen**.
6. **Cinco pestañas, un solo criterio:** cada una responde a una pregunta (ver tabla). Nada de pestañas "otros" ni "avanzado".

### 4.2 Qué pregunta responde cada pestaña

| Pestaña | Pregunta | Alcance | Nombre del `data-scope` |
|---|---|---|---|
| **Resumen** | ¿Cómo voy en este periodo? | Sigue el filtro | `filtered` |
| **Hábitos** | ¿Cuándo y con qué constancia escucho? | Sigue el filtro | `filtered` |
| **Rankings** | ¿Qué y a quién escucho más? | Sigue el filtro | `filtered` |
| **Historial** | ¿Cómo ha evolucionado todo? | Todo el historial | `all` |
| **Descubrir** | ¿Qué hay nuevo, raro o conectado? | Sigue el filtro | `filtered` |
| *(Ajustes)* | ¿Están bien mis datos? | Fuera del periodo | vista aparte |

**Regla de oro:** una pestaña es **o** `filtered` **o** `all`, nunca `mixed`. Si un dato histórico es necesario en una pestaña filtrada, se enlaza ("Ver en Historial →"), no se mezcla.

### 4.3 Dónde vive cada bloque actual (mapa de migración)

| Bloque actual | Pestaña actual | Destino | Nota |
|---|---|---|---|
| Hero (total, #1 artista, #1 canción) | global | **Resumen** | "Tu primer scrobble" se elimina del hero (ver `D-16`); queda en Historial |
| 5 KPIs + "Más métricas (7)" | global | **Resumen** | El plegable va **debajo de los KPIs**, no de las pestañas |
| Evolución de tus escuchas | Hábitos | **Resumen** | Es la gráfica principal |
| Top 5 artistas / canciones / álbumes | — | **Resumen** (nuevo) | Con "Ver todo →" hacia Rankings (conserva el periodo) |
| Lo último que escuchaste | Descubrir | **Resumen** | Renombrar "Últimas escuchas" |
| Ahora suena (tarjeta) | global | Píldora en cabecera + panel en **Resumen** | Oculto si no suena nada |
| Escuchas por hora, semana, mapa, entre semana vs fin de semana | Hábitos | **Hábitos** | |
| Récords (4 tarjetas), calendario anual | Hábitos | **Hábitos** | El calendario tiene su propio selector de año |
| Rachas que no se rompen | Rankings | **Hábitos** | Es constancia |
| Sesiones, maratones de artista | Avanzado | **Hábitos** | |
| Artistas / Canciones / Álbumes, obsesiones de un día | Rankings | **Rankings** | |
| Constancia en el #1 | Rankings | **Historial** | Junto a "Quién dominó cada periodo" |
| Volumen anual | Hábitos | **Historial** | Es siempre por año; con filtro no tiene sentido |
| Recap anual, informes por periodo, informe general | Historial | **Historial** | Fusionar "informe general" con una franja "Todo el historial" |
| Comparativas (este mes/año), hitos, proyección | Avanzado | **Historial** | |
| La vida de tus artistas, regresos pendientes | Descubrir/Avanzado | **Historial** → "Artistas en el tiempo" | Son históricos |
| Nuevos descubrimientos, meses de descubrimiento | Descubrir | **Descubrir** | |
| Colaboraciones (invitados, dúos, conectados, solo featuring) | Descubrir | **Descubrir** | |
| Duración, décadas, géneros, origen, tipos de lanzamiento | Avanzado | **Descubrir** → "Catálogo" | Vienen del enriquecimiento |
| Calidad de datos | Avanzado | **Ajustes** → subpestaña "Calidad" | Es mantenimiento |

Resultado: desaparece "Avanzado"; Ajustes sale de la barra; cada pestaña es homogénea.

### 4.4 Navegación secundaria (máximo un nivel)

Solo se permite **un nivel** dentro de una pestaña: un control segmentado (`.segmented`) como el que ya usa Rankings.

- **Rankings:** `Artistas | Canciones | Álbumes`.
- **Historial:** `Recap anual | Informes | Hitos y récords | Artistas en el tiempo`.
- **Ajustes:** `Pendientes | Correcciones | Alias | Reglas | Calidad`.

Resumen, Hábitos y Descubrir no llevan segmentado: se leen de arriba abajo en como máximo 3–4 pantallas.

---

## 5. Sistema de diseño (tokens)

### DS-01 a DS-05 · Variables a introducir en `:root`

```css
:root {
  /* Espaciado (base 4 px) */
  --space-1: 4px;  --space-2: 8px;  --space-3: 12px; --space-4: 16px;
  --space-5: 24px; --space-6: 32px; --space-7: 48px; --space-8: 64px;

  /* Tipografía: 7 tamaños, mínimo 12 px */
  --fs-xs: .75rem;      /* 12 px · etiquetas, notas, eyebrows */
  --fs-sm: .8125rem;    /* 13 px · tablas, descripciones secundarias */
  --fs-base: .9375rem;  /* 15 px · texto general */
  --fs-md: 1.0625rem;   /* 17 px · títulos de panel (h3) */
  --fs-lg: 1.375rem;    /* 22 px · títulos de sección (h2) */
  --fs-xl: 1.875rem;    /* 30 px · valores de KPI */
  --fs-display: clamp(2.25rem, 4vw, 3.25rem); /* cifra del hero */
  --lh-tight: 1.1;  --lh-base: 1.45;

  /* Radios: 3 + píldora */
  --radius-sm: 10px; --radius-md: 16px; --radius-lg: 22px; --radius-pill: 999px;

  /* Capas */
  --z-sticky: 20; --z-popover: 30; --z-nav-mobile: 35; --z-modal: 50; --z-gate: 60;

  /* Anchos */
  --content-max: 1280px; --gutter: clamp(16px, 3.5vw, 40px);

  /* Dimensiones fijas de la interfaz */
  --appbar-h: 56px; --touch-min: 44px;
}
```

Reglas de uso:
- **Prohibido** escribir `font-size`, `padding`, `margin`, `gap`, `border-radius` o `z-index` con números sueltos: siempre una variable.
- Los tamaños `.62rem`–`.74rem` desaparecen; las etiquetas en mayúsculas usan `--fs-xs` (12 px) con `letter-spacing: .06em`.
- El texto de datos con cifras usa `font-variant-numeric: tabular-nums`.

### Puntos de corte semánticos

```css
/* móvil      : < 720px    → 1 columna, navegación inferior
   tablet     : 720–1023px → 2 columnas, navegación superior
   escritorio : ≥ 1024px   → rejilla de 12 columnas
   ancho      : ≥ 1440px   → mismos tamaños, contenido centrado a --content-max */
@media (min-width: 720px)  { … }
@media (min-width: 1024px) { … }
```

Escribir mobile-first (`min-width`). Cada componente declara su comportamiento en estos tres tramos; no se crean cortes nuevos sin añadirlos aquí.

### Ritmo vertical (arregla `D-10`)

```css
.tab-content        { display: grid; gap: var(--space-6); }      /* entre secciones */
.section            { display: grid; gap: var(--space-4); }      /* título ↔ contenido */
.section-grid       { display: grid; gap: var(--space-4); grid-template-columns: repeat(12, minmax(0, 1fr)); }
.panel              { padding: var(--space-5); border-radius: var(--radius-md); }
.panel > * + *      { margin-top: var(--space-4); }
```

Ningún bloque lleva `margin-top`/`margin-bottom` propios; solo `gap` del contenedor.

### Color y semántica

- **Verde** (`--emerald`): dato principal, selección activa, serie principal.
- **Dorado** (`--gold`): solo "récord" y "#1" (rango 1, mejor día, racha máxima). Quitar `.metric-card.gold` y `.metric-card.highlight` de las tarjetas de KPI (no significan nada).
- **Gris neutro**: todo lo demás, incluidas las barras de ranking.
- Para **texto pequeño** usa siempre las variantes `-ink` (`--link`, `--gold-ink`, `--emerald-ink`) en ambos temas; los colores base solo para fondos, bordes y gráficas.

### Anchura y centrado (arregla `D-20`)

```css
.shell { max-width: var(--content-max); margin-inline: auto; padding-inline: var(--gutter); }
```

---

## 6. Especificación de pantallas

### 6.1 Escritorio ≥ 1024 px

```
Cabecera                                                       56 px
Barra de aplicación (fija)                                     56 px
────────────────────────────────────────────────────────────────────
RESUMEN
┌ Hero (alto ~104 px) ────────────────────────────────────────────┐
│ 2 MAR 2024 — 13 DIC 2026                  ┌ Artista #1 ┐ ┌ Canción #1 ┐ │
│ 24.977  reproducciones                    └────────────┘ └────────────┘ │
└──────────────────────────────────────────────────────────────────┘
[ KPI ][ KPI ][ KPI ][ KPI ][ KPI ]          ▸ Más métricas (7)
┌ Evolución (8 col) ───────────────┐ ┌ Top 5 artistas (4 col) ┐
└──────────────────────────────────┘ └────────────────────────┘
┌ Top 5 canciones (4) ┐ ┌ Top 5 álbumes (4) ┐ ┌ Últimas escuchas (4) ┐
```

- Hero con solo **dos** favoritos (artista y canción) de igual altura (`align-items: stretch`), ambos con 2 líneas máximo (`-webkit-line-clamp: 2`) y atributo `title` con el texto completo. Rango de fechas en el eyebrow.
- KPI: etiqueta (12 px), valor (`--fs-xl`), nota (12 px, una línea). Altura uniforme de 104 px; si la nota no cabe, recortarla a una línea con `title`.
- "Más métricas (7)" debajo de los KPIs, alineado a la izquierda, `min-height: 44px`. Al abrirse, rejilla `repeat(auto-fit, minmax(200px, 1fr))` (4 + 3 sin huecos raros).

### 6.2 Tablet 720–1023 px

- Hero en dos filas: cifra y favoritos debajo en **2 columnas iguales** (nunca 118 px).
- KPIs: 6 columnas lógicas para evitar la fila huérfana: tres tarjetas de `span 2` y dos de `span 3`.

```css
@media (min-width: 720px) and (max-width: 1023px) {
  .kpi-grid { grid-template-columns: repeat(6, 1fr); }
  .kpi-grid > :nth-child(-n+3) { grid-column: span 2; }
  .kpi-grid > :nth-child(n+4)  { grid-column: span 3; }
}
```

- Paneles de 6/12 columnas según contenido; los selectores de cabecera de panel van **debajo** del título cuando el ancho del panel < 420 px (`flex-wrap: wrap`).

### 6.3 Móvil < 720 px

```
Cabecera (brand · ⚙ ⎋)                      48 px
Chips de periodo (1 fila, scroll horizontal) 48 px  ← fija
[píldora "Ahora suena" 40 px, solo si suena]
Hero compacto: cifra + 2 favoritos en 2 col  ~150 px
KPIs: 2 col, el 5º ocupa las 2 columnas
… contenido …
Navegación inferior fija (5 pestañas)       56 px + safe-area
```

- La barra de periodo pasa a **una sola fila** con `overflow-x: auto; scroll-snap-type: x proximity`, con degradado en el borde derecho; "Personalizado" es el último chip (abre hoja inferior con las fechas y accesos rápidos "2026 · 2025 · 2024").
- Objetivo de primera pantalla: cabecera + periodo + hero + al menos la primera fila de KPIs visibles dentro de 844 px de alto.

### 6.4 Historial (`all`)

Sin hero, sin KPIs, sin chips: la barra de aplicación muestra `Todo el historial`. Franja resumen (primer/último scrobble, totales) arriba; segmentado `Recap anual | Informes | Hitos y récords | Artistas en el tiempo`.

### 6.5 Ajustes (vista aparte, `#settings`)

```
← Volver a estadísticas            Borrador v8 · activa v7   [Exportar] [Guardar borrador] [Previsualizar] [Aplicar]   ← barra fija
Pendientes | Correcciones | Alias | Reglas | Calidad                                                               ← segmentado
```

- La barra de acciones (`Guardar / Previsualizar / Aplicar`) es **fija** bajo la cabecera mientras haya cambios; en móvil, fija abajo.
- Las 5 tarjetas resumen se reducen a una **línea de estado** ("23 pendientes · 5 metadatos por revisar · 1 corrección · 3 alias · reglas activas v7").
- Todo el contenido en una columna de hasta 880 px, con el ritmo vertical de la sección 5.
- Cada formulario de reglas usa `label` visible 12 px, `min-height: 44px`, y los botones de eliminar tienen etiqueta accesible.

---

## 7. Componentes: especificación y correcciones

### C-01 · Barra de aplicación (`.appbar`) — sustituye a `.filters` + `.section-nav`

```html
<div class="appbar" role="banner-like">
  <nav class="tabs" role="tablist" aria-label="Secciones">…5 botones…</nav>
  <div class="period" data-state="filtered">
    <div class="chips" role="group" aria-label="Periodo">…</div>
    <details class="custom-range">…</details>
  </div>
</div>
```

```css
.appbar { position: sticky; top: 0; z-index: var(--z-sticky); display: flex; align-items: center;
  justify-content: space-between; gap: var(--space-4); min-height: var(--appbar-h);
  padding-inline: var(--gutter); background: color-mix(in srgb, var(--bg) 88%, transparent);
  backdrop-filter: blur(10px); border-bottom: 1px solid var(--border); }
.tabs  { display: flex; gap: var(--space-1); overflow-x: auto; scrollbar-width: none; }
.tab   { min-height: 40px; padding-inline: var(--space-4); border-radius: var(--radius-pill); }
.period[data-state="all"] .chips,
.period[data-state="all"] .custom-range { display: none; }
.period[data-state="all"]::after { content: "Todo el historial"; color: var(--muted); font-size: var(--fs-sm); }
@media (max-width: 719px) {
  .appbar { flex-direction: column; align-items: stretch; padding-block: var(--space-2); }
  .tabs   { position: fixed; inset: auto 0 0 0; z-index: var(--z-nav-mobile);
            padding: var(--space-1) var(--space-2) calc(var(--space-1) + env(safe-area-inset-bottom));
            background: var(--surface); border-top: 1px solid var(--border); }
  .tab    { flex: 1; flex-direction: column; font-size: var(--fs-xs); min-height: 52px; }
  .chips  { display: flex; gap: var(--space-2); overflow-x: auto; scroll-snap-type: x proximity; }
}
```

- Mantener los `id` actuales (`tab-*`, `panel-*`, `range-select`) para no reescribir la lógica de `activateTab` ni `rangeParams()`.
- La etiqueta de alcance deja de ser un chip suelto (arregla `D-11`).

### C-02 · Píldora "Ahora suena" (`.now-pill`) — arregla `D-08`, `D-09`

- Oculta (`hidden`) cuando `playing === false`; sin texto de relleno.
- Visible: icono animado (3 barras, respeta `prefers-reduced-motion`), `Título — Artista` a un máximo de `36ch` con elipsis y `title` con el texto completo.
- Al activarla abre un popover (`popover` nativo o `details`) con título, artista, álbum y estado; `aria-live="polite"` con *debounce* para no anunciar cada actualización.
- En Resumen, un panel pequeño `Ahora suena` solo si suena algo.
- Renombrar la sección 07 a **"Últimas escuchas"** para que "Ahora suena" signifique una sola cosa.

### C-03 · Hero (`.hero`) — arregla `D-03`

```css
.hero { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.6fr); gap: var(--space-5);
  align-items: stretch; padding: var(--space-4) var(--space-5); }
.hero-favorites { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3); }
.favorite { display: grid; align-content: center; padding: var(--space-3) var(--space-4); }
.favorite-name { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
@media (max-width: 1023px) { .hero { grid-template-columns: 1fr; } }
```

### C-04 · Tarjeta de KPI (`.stat-card`)

Estructura única, reutilizable también en Ajustes y Historial: `label`, `value`, `note`, `delta` opcional.

```html
<article class="stat-card"><span class="stat-label">Artistas distintos</span>
  <strong class="stat-value">1.843</strong><span class="stat-note">principales y featurings</span></article>
```

Altura mínima uniforme; sin variantes `gold` ni `highlight` (ver sección 5).

### C-05 · Lista de ranking (`.rank-list`) — arregla `D-05`, `D-14`, `D-15`

Sustituye a las tablas de ranking y a las tarjetas apiladas de móvil.

```css
.rank-row { display: grid; align-items: center; gap: var(--space-3); min-height: var(--touch-min);
  grid-template-columns: 2.5ch minmax(0, 1fr) minmax(72px, 28%) 8ch; }
.rank-name  { display: grid; min-width: 0; }
.rank-title { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rank-sub   { color: var(--muted); font-size: var(--fs-xs); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rank-bar   { height: 6px; border-radius: var(--radius-pill); background: color-mix(in srgb, var(--emerald) 22%, transparent); }
.rank-bar > i { display: block; height: 100%; width: var(--w); border-radius: inherit; background: var(--emerald); }
.rank-value { text-align: right; font-variant-numeric: tabular-nums; }
@media (max-width: 719px) {
  .rank-row { grid-template-columns: 2.5ch minmax(0, 1fr) auto; }
  .rank-bar { grid-column: 2 / -1; }          /* la barra pasa debajo */
}
```

- Fila de **44–56 px**; el nombre es el elemento pulsable (`button` que ocupa toda la celda del nombre) y abre el perfil.
- La barra es **relativa al máximo visible** (el #1 llena la barra), no al total.
- Segunda línea (`rank-sub`): artistas de la canción o artista del álbum.
- Reduce un top 20 de móvil de ~2.300 px a ~1.000 px.

### C-06 · Tablas de datos (`.data-table`) — arregla `D-04`, `D-18`

Estrategia única:
- **≤ 3 columnas:** usar `rank-list` o una lista de dos líneas.
- **> 3 columnas:** tabla con **scroll horizontal** y primera columna fija (`position: sticky; left: 0`), `min-width: 560px`. **No** transformar en tarjetas.
- Si se usa el modo apilado (opt-in `.table--stack`, ≤ 4 columnas), arreglar la superposición:

```css
.table--stack td { display: grid; grid-template-columns: minmax(96px, 38%) minmax(0, 1fr); gap: var(--space-2); }
.table--stack td::before { content: attr(data-label); white-space: normal; overflow-wrap: anywhere; font-size: var(--fs-xs); }
.table--stack td > * , .table--stack td { min-width: 0; overflow-wrap: anywhere; }
```

- Cabeceras de columnas numéricas **alineadas a la derecha**, igual que sus celdas.
- Quitar columnas que repiten valor en todas las filas (`Primera vez`/`Última vez` de "Constancia"): sustituir por una sola columna "Periodo" o por "Racha más larga".

### C-07 · Cabecera de panel (`.panel-head`) — arregla `D-13`

```html
<header class="panel-head">
  <div><h3>Evolución de tus escuchas</h3><p>Reproducciones por día</p></div>
  <div class="panel-tools">…máximo 2 controles…</div>
</header>
```

Reglas:
- **Máximo 2 controles** por panel, siempre a la derecha, nunca debajo del título.
- El título nunca repite el valor del control ("Artistas" + pestaña "Artistas"; "Orden: Reproducciones" + selector "Por reproducciones").
- En Rankings: segmentado (`Artistas | Canciones | Álbumes`) como pie de la cabecera del panel; `Métrica` y `Créditos` (solo artistas) a la derecha; "Filas por página" pasa al **pie** de la lista como segmentado `10 · 20 · 50 · 100`.
- Eliminar el selector **"Año"** de Rankings: el periodo lo fija la barra de aplicación. Añadir accesos rápidos de año (`2026 · 2025 · 2024`) dentro del popover "Personalizado" (arregla `D-12`).

### C-08 · Disclosure (`<details>`) accesible

```css
summary { min-height: var(--touch-min); display: flex; align-items: center; gap: var(--space-2);
  padding-inline: var(--space-2); cursor: pointer; }
```

Aplica a "Más métricas" y a todos los "Ver datos del gráfico" (arregla `D-15`).

### C-09 · Gráficas (Chart.js) — arregla `D-06`

Un helper único `chartDefaults()` con:
- Altura por token (`--chart-h: 280px`, `220px` en móvil).
- Eje X: `ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: window.innerWidth < 720 ? 4 : 8 }`.
- Etiquetas **cortas** en móvil y según granularidad (`21 dic 25`, `dic 2025`, `2025`), con la fecha completa solo en el tooltip.
- Serie principal verde; serie secundaria (media móvil) dorada atenuada; barras neutras con la máxima resaltada.
- Tooltip con `--tooltip-bg/--tooltip-fg`; leyenda arriba a la izquierda; sin cuadrícula vertical.
- Título del panel con **conclusión** calculada ("Escuchas más a las 21:00"), como ya se hace en Hábitos.

### C-10 · Estados (carga, vacío, error)

Un componente `state-block` único con tres variantes:
- **Carga:** esqueleto con la forma real del contenido (ya existe el *shimmer*; aplicarlo también a `rank-list`, tablas y gráficas).
- **Vacío:** icono + mensaje + acción ("No hay reproducciones en este periodo. Prueba con **Siempre**").
- **Error:** mensaje + botón **Reintentar** (ya existe a nivel de página; añadirlo por panel).

---

## 8. Correcciones concretas (checklist para Copilot)

### P0 · Defectos

- [ ] **D-01/IA-01** Mover hero + KPIs a la pestaña **Resumen**; barra de aplicación única y estable (`C-01`).
- [ ] **D-02** `<details class="more-metrics">` debajo de los KPIs; rejilla `auto-fit`.
- [ ] **D-03** Hero con 2 favoritos iguales, sin cortar texto (`C-03`); tablet en una columna.
- [ ] **D-04** Corregir tablas apiladas (`C-06`) y comprobar "La vida de tus artistas" en 360 px.
- [ ] **D-05/D-14** Sustituir tablas de ranking por `.rank-list` (`C-05`).
- [ ] **D-06** Etiquetas del eje X cortas y con `maxTicksLimit` (`C-09`).
- [ ] **D-07/D-08** Chips de periodo en una fila desplazable; hero compacto en móvil; "Ahora suena" oculto si no suena.
- [ ] **D-09** Píldora en cabecera (`C-02`); sección 07 → "Últimas escuchas".
- [ ] **D-10** Ritmo vertical con `gap` (sección 5); revisar Ajustes.
- [ ] **D-11** Sustituir el chip suelto por la etiqueta de alcance dentro de la barra.
- [ ] **D-12/D-13** Controles de Rankings reubicados (`C-07`); quitar "Año".
- [ ] **D-15** `min-height: 44px` en `summary`, filas pulsables y botones; fuentes ≥ 12 px.
- [ ] **D-21** Hacer el test de `test_musicbrainz.py` independiente del sistema (comparar con `splitlines()` o `newline=""`).

### P1 · Estructura y coherencia

- [ ] **IA-02/IA-04** Aplicar el mapa de migración de la sección 4.3 y eliminar la pestaña "Avanzado".
- [ ] **IA-03/IA-06** Mover **Ajustes** a ⚙ (`#settings`) y dejar 5 pestañas.
- [ ] **IA-05** Una sola barra fija.
- [ ] **D-16** Quitar duplicados: "Tu primer scrobble" del hero, "Días activos" de Rachas, informe general fusionado.
- [ ] **D-17** Eliminar eyebrows numerados (`01 ·`, `02 ·`…); usar solo `h2` + descripción de una línea.
- [ ] **D-19** Unificar el vocabulario: **reproducciones** en toda la interfaz; "primer scrobble" → "primera escucha"; "Tu año en scrobbles" → "Tu año en reproducciones".
- [ ] **D-18** Revisar columnas redundantes en tablas de Historial y Descubrir.

### P2 · Pulido

- [ ] **DS-01…DS-05** Introducir los tokens (sección 5) y sustituir los valores sueltos por variables.
- [ ] **D-20** `--content-max: 1280px`.
- [ ] Anillo de foco de 3 px visible sobre la barra fija (comprobar que no queda oculto).
- [ ] `prefers-reduced-motion` también en la píldora y el esqueleto.
- [ ] Safari/iOS: probar `color-mix`, `<dialog>`, `100dvh` y `env(safe-area-inset-bottom)`.

---

## 9. Directrices para añadir contenido en el futuro

El objetivo es que cualquier métrica, gráfica o tabla nueva "encaje" sin pensar. Antes de añadir nada, responde en orden:

### G-01 · ¿Qué pregunta responde?

Elige la pestaña por la pregunta, no por el tipo de gráfica (sección 4.2). Si no encaja en ninguna, **no se crea una pestaña nueva**: se replantea la pregunta o se coloca en el segmentado de Historial.

### G-02 · ¿Sigue el filtro de periodo?

- Sí → pestaña `filtered`; usa los mismos parámetros (`rangeParams()`).
- No (todo el historial, o un año propio) → pestaña `all` (Historial) o panel con su propio selector de año **y** etiqueta `Todo el historial` / `Año: 2026`.
- Un dato nunca vive en una pestaña `mixed`.

### G-03 · ¿Qué componente corresponde?

| Dato | Componente |
|---|---|
| Un número | `stat-card` |
| Un número con comparación | `stat-card` + `delta` |
| Ranking de entidades | `rank-list` (nombre, subtítulo, barra, valor) |
| Serie temporal | Línea o barras con selector de métrica (máx. 2 controles) |
| Distribución por hora o día de la semana | Barras con la máxima resaltada, o mapa de calor |
| Más de 3 columnas de datos | `data-table` con scroll horizontal |
| Lista cronológica | Lista de 2 líneas (título, detalle + hora) |
| Algo opcional o secundario | `<details>` con `summary` de 44 px |

### G-04 · Límites por pantalla

- **KPIs visibles:** 5 como máximo; el resto, en un plegable junto a ellos.
- **Paneles por pestaña:** 6–8; si hay más, usar el segmentado (un nivel) o recortar.
- **Altura de una pestaña:** máximo ~4 pantallas en escritorio.
- **Controles por panel:** 2; los que afectan a toda la pestaña van **solo** en la barra de aplicación.
- **Niveles de navegación:** pestañas + un segmentado. Nada más.
- **Listas:** top 5 en vista previa; top 20 por defecto en la vista completa; "Mostrar más" en lugar de selectores de "filas por página" en vistas de vista previa.

### G-05 · Nombres y textos

- Español, *sentence case*, sin numeración. Títulos cortos (≤ 4 palabras) y, si se calcula, **con conclusión** ("Escuchas más a las 21:00").
- Descripción de panel: una línea (≤ 90 caracteres). Si necesita más, va en un `?` con tooltip.
- Una sola palabra para cada concepto: **reproducciones** (no scrobbles), **canciones** (no pistas), **artistas**, **álbumes**.
- Etiquetas de unidades explícitas: "reproducciones", "días", "min".
- No repetir en el título lo que ya dice el control activo.

### G-06 · Formato de datos

| Tipo | Regla | Ejemplo |
|---|---|---|
| Enteros | Siempre con separador de miles (`useGrouping: "always"`) | `1.843` |
| Decimales | Máx. 2; porcentajes con 1 | `30,28`, `61,3 %` |
| Fechas | `d MMM yyyy` | `13 dic 2026` |
| Horas | 24 h | `21:00` |
| Duraciones | `m min s s` | `3 min 21 s` |
| Valores vacíos | `—` con `aria-label="sin datos"` | `—` |

Todos los formateadores viven en un único módulo (`format.js`); nadie crea un `Intl.NumberFormat` suelto.

### G-07 · Estados obligatorios en cada panel nuevo

Carga (esqueleto), vacío (con acción), error (con reintentar), y contenido. Un panel sin los cuatro estados no se fusiona.

### G-08 · Accesibilidad mínima

- Objetivos táctiles ≥ 44 px; texto ≥ 12 px; contraste ≥ 4,5:1 (3:1 en componentes gráficos y anillo de foco), en **ambos temas**.
- Gráficas con `role="img"`, resumen en `aria-label` y alternativa de datos en `<details>`.
- Tablas con `<caption>`, `scope`, y cabeceras numéricas alineadas con sus celdas.
- Navegación completa por teclado; `Escape` cierra popovers y diálogos; foco devuelto al origen **sin desplazar** (`preventScroll: true`).

### G-09 · Seguridad al renderizar

- Datos externos (nombres, títulos, MBID, razones) **siempre** con `escapeHtml` o `textContent`.
- Preferir `textContent` / `createElement` a plantillas con `innerHTML`; si se usan plantillas, una función `html\`\`` etiquetada que escape por defecto.
- Los valores numéricos pasan por un formateador; nunca se interpolan en bruto.

### G-10 · Cómo organizar el código para que añadir sea trivial

Estructura propuesta (sin framework, con módulos ES):

```
public/
  index.html                 ← solo el esqueleto (cabecera, barra de aplicación, <main id="views">)
  css/  tokens.css  base.css  layout.css  components.css  tabs/{resumen,habitos,rankings,historial,descubrir,ajustes}.css
  js/   main.js  api.js  state.js  format.js  charts.js  ui/{tabs,period,states,rank-list,stat-card,dialog}.js
        views/{resumen,habitos,rankings,historial,descubrir,ajustes}.js
```

Registro de vistas (el patrón que hace que añadir contenido sea mecánico):

```js
// views/habitos.js
export default {
  id: "habits", label: "Hábitos", icon: "pulse", scope: "filtered",
  panels: [
    { id: "hour-chart",    span: 4, load: p => api("activity", p), render: renderHourChart },
    { id: "week-chart",    span: 4, load: p => api("activity", p), render: renderWeekChart },
    { id: "heatmap",       span: 12, load: p => api("activity", p), render: renderHeatmap }
  ]
};
```

- `main.js` recorre las vistas y construye pestañas, paneles, estados de carga y alcance; `load` y `render` por panel; las peticiones compartidas se deduplican con la caché existente.
- Cada panel nuevo = **una entrada** en `panels` (+ su función `render`), sin tocar HTML.
- Mantener estable el contrato de `id` de los elementos para no romper las pruebas.

### G-11 · Lista de comprobación antes de fusionar

- [ ] La pregunta que responde está escrita en la descripción de la PR y coincide con la pestaña.
- [ ] El alcance (`filtered` / `all`) es el de la pestaña y está indicado.
- [ ] Usa un componente de `G-03` y tokens de la sección 5 (ningún valor suelto).
- [ ] Tiene los 4 estados.
- [ ] Pasa la auditoría de diseño (apéndice A) en 390, 820 y 1440 px, tema claro y oscuro.
- [ ] Actualiza `visual_smoke.py` y las capturas.
- [ ] Sin duplicar un dato que ya está visible en la misma pestaña.

---

## 10. Plan por fases y prompts para Copilot

### Fase 1 · Defectos (rápida, sin tocar la estructura)

Cubre `D-04`, `D-06`, `D-10`, `D-15`, `D-21` y las partes de `D-03`, `D-07`, `D-09` que no cambian el HTML.

> Lee `mss-refactor-diseno-v6.md`, secciones 3.1, 5 y 8 (P0). Implementa **solo** la Fase 1 en `public/styles.v1.css` y `public/app.v1.js`: 1) arregla las tablas apiladas de móvil (C-06) para que no se superpongan etiquetas y valores; 2) etiquetas cortas y `maxTicksLimit` en gráficas (C-09); 3) `min-height: 44px` en `summary`, `.entity-link` y botones, y fuentes ≥ 12 px; 4) separación consistente con `gap` en Ajustes (sección 5, ritmo vertical); 5) hero a 2 favoritos iguales sin cortar texto y en una columna en tablet (C-03); 6) cambiar el test `test_musicbrainz.py:240` para que no dependa de `\r\n`. No cambies ids ni la estructura de pestañas. Ejecuta `pytest` y `scripts/visual_smoke.py`.

### Fase 2 · Estructura (barra única, Resumen, nuevo mapa)

Cubre `D-01`, `D-02`, `D-07`, `D-08`, `D-09`, `D-11`, `D-12`, `D-13`, `D-16`, `D-17`, `IA-01…IA-06`.

> Implementa la Fase 2 de `mss-refactor-diseno-v6.md`: 1) crea la barra de aplicación única (C-01) con pestañas + periodo, estable entre pestañas; 2) crea la pestaña **Resumen** (hero con 2 favoritos, 5 KPIs, "Más métricas" debajo, evolución, tops de 5, últimas escuchas) y elimina "Avanzado" repartiendo su contenido según la tabla 4.3; 3) mueve Ajustes a un icono ⚙ en la cabecera (`#settings`) con su propia barra y sin hero/KPIs/periodo; 4) píldora "Ahora suena" en cabecera, oculta si no suena nada (C-02); 5) quita el selector "Año" de Rankings y añade accesos rápidos de año al popover "Personalizado"; 6) elimina los eyebrows numerados y renombra la sección 07 a "Últimas escuchas". Mantén los `id` existentes que usa el JS (`range-select`, `tab-*`, `panel-*`) o actualízalos en un solo sitio. Móvil: 5 pestañas en barra inferior y chips en una sola fila. Ejecuta `visual_smoke.py` y añade comprobaciones de que la barra de pestañas no cambia de posición vertical entre pestañas.

### Fase 3 · Sistema de diseño y componentes

Cubre `DS-01…DS-05`, `C-04`, `C-05`, `C-07`, `C-08`, `C-10`.

> Implementa la Fase 3: introduce los tokens de la sección 5 de `mss-refactor-diseno-v6.md` y sustituye valores sueltos de `font-size`, espaciado, radios y `z-index`; reescribe los rankings con `.rank-list` (C-05) y la cabecera de panel con máximo 2 controles (C-07); `stat-card` único (C-04); `summary` de 44 px (C-08); estados de carga/vacío/error por panel (C-10). Escala tipográfica mínima de 12 px. No dejes `font-size` con valores `.6x–.7xrem`.

### Fase 4 · Contenido, textos y pulido

Cubre `D-16`, `D-18`, `D-19`, `D-20`, `IA-04`, P2.

> Implementa la Fase 4: unifica el vocabulario ("reproducciones"), elimina columnas redundantes y datos duplicados (D-16, D-18), `--content-max: 1280px`, títulos con conclusión donde se calculen, y la revisión de contraste en ambos temas. Añade el segmentado de Historial (`Recap anual | Informes | Hitos y récords | Artistas en el tiempo`) y el apartado "Catálogo" en Descubrir con las gráficas de enriquecimiento.

### Fase 5 · Código y pruebas

Cubre `DS-06`, `G-10`, `G-11`.

> Implementa la Fase 5: separa `app.v1.js` en módulos ES (`api`, `state`, `format`, `charts`, `ui/*`, `views/*`) con el registro de vistas de `G-10`, y `styles.v1.css` en `tokens/base/layout/components/tabs`. Actualiza `vercel.json`/`app.py` para servir los nuevos archivos con versión en la URL. Amplía `visual_smoke.py` con la auditoría del apéndice A y datos de ejemplo realistas (no ceros).

---

## 11. Criterios de aceptación

| Criterio | Cómo comprobarlo |
|---|---|
| La barra de pestañas no cambia de posición | La coordenada `y` de `.appbar` es idéntica en las 5 pestañas y en Ajustes (excepto Ajustes, que no la usa) |
| Primera pantalla útil | A 1440×900: barra de aplicación + hero + KPIs + inicio de la primera gráfica visibles. A 390×844: periodo + hero + al menos 2 KPIs |
| Una sola barra fija | Alto fijo total ≤ 56 px en escritorio; ≤ 48 px arriba + 56 px abajo en móvil |
| Sin texto superpuesto ni cortado | Auditoría automática (apéndice A) devuelve 0 en `overlaps` y 0 en `clipped` (excluyendo `.sr-only`) a 360, 390, 820, 1280 y 1440 px |
| Sin desbordamiento horizontal | `scrollWidth <= clientWidth` en todas las pestañas |
| Objetivos táctiles | Todo `button`, `summary`, `select`, `input` y fila pulsable ≥ 44 px de alto en móvil |
| Tamaño de texto | Ningún texto visible < 12 px (excluyendo `.sr-only`) |
| Contraste | ≥ 4,5:1 en texto y ≥ 3:1 en foco y gráficos, en tema claro y oscuro |
| Rankings compactos | Top 20 en móvil ≤ 1.100 px de alto; fila ≤ 56 px |
| Gráficas legibles en móvil | Ninguna etiqueta del eje X se solapa (≤ 4 etiquetas visibles) |
| Pestañas homogéneas | Cada panel tiene `data-scope`; ninguna pestaña es `mixed` |
| Sin duplicados | Ningún dato aparece dos veces en la misma pestaña (revisión manual con la tabla 4.3) |
| Vocabulario | Búsqueda de "scrobble" en textos visibles devuelve 0 |
| Tests | `pytest` pasa en Windows y Linux; `visual_smoke.py` pasa con datos realistas |

---

## 12. Apéndice A · Auditoría de diseño reutilizable

Código usado en esta revisión; adaptarlo a `visual_smoke.py` (Playwright, `page.evaluate`) y exigir 0 en cada lista.

```js
() => {
  const vis = el => { const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== "hidden" && cs.display !== "none" && el.offsetParent !== null; };
  const isSr = el => !!el.closest(".sr-only");
  const out = { clipped: [], small: [], tiny: [], overlaps: [], hscroll: document.documentElement.scrollWidth - document.documentElement.clientWidth };
  const els = [...document.querySelectorAll("main *")].filter(e => vis(e) && !isSr(e));
  const mobile = innerWidth < 720;
  for (const el of els) {
    const cs = getComputedStyle(el), r = el.getBoundingClientRect();
    const hasText = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (hasText && /hidden|clip/.test(cs.overflowX) && el.scrollWidth > el.clientWidth + 2 && cs.textOverflow !== "ellipsis")
      out.clipped.push(el.className + " " + el.textContent.trim().slice(0, 30));
    if (hasText && parseFloat(cs.fontSize) < 12) out.tiny.push(cs.fontSize + " " + el.textContent.trim().slice(0, 24));
    if (mobile && /^(BUTTON|INPUT|SELECT|SUMMARY)$/.test(el.tagName) && r.height < 44) out.small.push(el.tagName + " " + Math.round(r.height) + "px");
  }
  // Solapamiento de texto entre hijos de una misma celda/tarjeta
  for (const box of document.querySelectorAll("td, .stat-card, .favorite, .rank-row, .panel-head")) {
    if (!vis(box)) continue;
    const rects = [];
    const w = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) { if (!w.currentNode.textContent.trim()) continue;
      const range = document.createRange(); range.selectNodeContents(w.currentNode);
      for (const q of range.getClientRects()) if (q.width > 2 && q.height > 2) rects.push(q); }
    for (let i = 0; i < rects.length; i++) for (let j = i + 1; j < rects.length; j++) {
      const a = rects[i], b = rects[j];
      const ix = Math.min(a.right, b.right) - Math.max(a.left, b.left), iy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (ix > 3 && iy > 3) { out.overlaps.push(box.className + " " + box.textContent.trim().slice(0, 30)); break; }
    }
  }
  for (const k of ["clipped", "tiny", "small", "overlaps"]) out[k] = [...new Set(out[k])].slice(0, 10);
  return out;
}
```

Además, en cada pestaña comprobar:

```python
y = {tab: page.evaluate("document.querySelector('.appbar').getBoundingClientRect().top + scrollY") for tab in tabs}
assert len(set(round(v) for v in y.values())) == 1          # la barra no salta
assert page.evaluate("scrollY") == 0                         # al cargar no se desplaza
assert page.evaluate("typeof Chart") == "function"           # Chart.js cargó (hash correcto)
```

Y con datos realistas (no ceros): nombres largos (60+ caracteres), artistas con 4 featurings, picos extremos, periodos sin datos y un `now-playing` con título largo.

---

## 13. Qué no se pudo comprobar

- Aspecto con tus **datos reales** y con las fuentes reales (Fraunces/Inter).
- Comportamiento en **Safari/iOS** (`color-mix`, `<dialog>`, `100dvh`, `safe-area`).
- Descubrir y Avanzado en escritorio por inspección visual (sí con auditoría automática); las listas de Canciones y Álbumes en Rankings.
- El gráfico "Quién dominó cada periodo": en mi simulación el formato de `period-leaders` no coincidió con el real y salió vacío en escritorio (en móvil sí se dibujó).
- El código de endurecimiento del registro de Pano (`28b2097`) más allá del endpoint cron.
- La ejecución de `scripts/visual_smoke.py` del repositorio.

Con capturas del sitio desplegado (escritorio y móvil, tema claro y oscuro) o una respuesta de ejemplo de `period-leaders`, se pueden cerrar estos puntos.
