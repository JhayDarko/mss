# README para Copilot · Correcciones de datos de mss

Este documento le dice a Copilot **qué corregir, unir o modificar** en la normalización y agrupación de reproducciones de `mss`, con los casos concretos detectados en `reproducciones.csv` (108.932 reproducciones, 15-abr-2023 → 21-dic-2026, 2.753 artistas).

> ## ⚠️ REGLA PRINCIPAL: CONSULTAR ANTES DE CAMBIAR O UNIR
> **Copilot no debe cambiar, unir, renombrar ni borrar nada sin preguntarle antes a Jhojander**, ni siquiera los casos que aparecen aquí como "validados". Esta lista dice *qué* revisar y *qué propuesta* hay; la decisión final de cada caso la toma el usuario. Ver sección 1.

---

## 1. Reglas de trabajo para Copilot

### 1.1 Consulta obligatoria
1. **Pregunta antes de aplicar** cualquier cambio de datos: alias, unión de artistas o canciones, cambio de título, de créditos, de roles, de álbum o de tipo de lanzamiento.
2. **Consulta por lotes pequeños** (máximo **10 casos** por mensaje), ordenados por reproducciones afectadas (de más a menos).
3. **Nunca unas por similitud automática.** La similitud de texto solo sirve para *proponer* candidatos. Hay nombres parecidos que son personas distintas (`Mora` / `Morad` / `Morat`, `Lil Duke` / `Lil Durk`).
4. **No generalices una respuesta.** Que el usuario apruebe un alias no autoriza otros parecidos. Solo aplica una regla a "todos los casos de este tipo" si el usuario lo dice **expresamente**.
5. Si el usuario no responde o duda: **no hagas nada** y deja el caso en "pendiente".

### 1.2 Formato de cada consulta
Para cada caso muestra: **evidencia** (reproducciones, ejemplos reales, fechas), **propuesta**, y estas opciones:

```
Caso 3/10 · Alias de artista
  "The Weekend" (35 plays)  →  "The Weeknd" (220 plays)
  Evidencia: <ejemplos reales de canciones de cada nombre y fechas, calculados con los datos>
  Opciones:  [A] Aplicar la propuesta   [B] Usar otra forma canónica   [C] No unir   [D] Decidir más tarde
```

### 1.3 Cómo aplicar los cambios (cuando haya aprobación)
- **Nunca edites los datos originales** (`artista_original`, `cancion_original`, `album_original`). Todo cambio se expresa como **regla persistente y reversible** en el sistema de reglas de la app (Ajustes: `known_artists`, `artist_aliases`, `artist_overrides`, `title_noise`, `track_overrides`, y los CSV de `core/rules/`).
- Flujo obligatorio: **borrador → previsualizar (conteo de reproducciones afectadas) → mostrar el resumen al usuario → aplicar** solo tras su confirmación.
- Cada decisión se registra en `review/decisiones.json` (ver 7.2) con fecha, caso, opción elegida y reglas generadas.
- Cada regla nueva lleva **test** (entrada → salida esperada) con los casos reales de este README.
- Tras aplicar un lote, ejecuta `scripts/data_audit.py` y muestra **antes / después**.
- Los álbumes que coinciden con el título se omiten por defecto; si la fuente confirma que el álbum debe conservarse, una regla individual de `track_overrides` puede activar `preserve_album_if_same_title`.

---

## 2. Decisiones ya tomadas por el usuario

| Tema | Decisión |
|---|---|
| `Lil Duke` y `Lil Durk` | **Son artistas distintos. No unir.** (Añadir a la lista de "no unir" para que no vuelva a proponerse.) |
| `The Weekend` → `The Weeknd`, `Rony J` → `Ronny J`, `ClubHats` → `Club Hats`, `Damnpablo` / `DAMNPABLO!`, `Yesan` / `Yesan 雪山` | Correcciones **válidas** (siguen requiriendo consulta antes de aplicar, 1.1). |
| `Baby José` / `Baby Jose` | El tema aparece **a veces con acento y a veces sin él**. Hay que unificarlo (ver 3.3). |
| Resto de correcciones propuestas en el análisis (álbumes, featurings, canciones partidas, roles, ediciones, duplicados) | **Válidas** como línea de trabajo; el detalle de cada caso se consulta. |

---

## 3. Casos a corregir, unir o modificar

### 3.1 Alias de artistas

#### 3.1.1 Validados por el usuario (consultar igualmente antes de aplicar)
| Variante a corregir | Canónico propuesto | Plays variante | Plays canónico | Nota |
|---|---|---|---|---|
| The Weekend | The Weeknd | 35 | 220 | Typo evidente. |
| Rony J | Ronny J | 14 | 293 | Typo. |
| ClubHats | Club Hats | 19 | 230 | Mismo artista, distinto espaciado. |
| DAMNPABLO! | Damnpablo | 18 | 345 | Solo cambia el signo `!`; la forma mayoritaria es `Damnpablo`. |
| Yesan | Yesan 雪山 | 26 | 57 | Unificar; **preguntar la forma canónica** (la mayoritaria es `Yesan 雪山`). |

#### 3.1.2 Propuestos (requieren decisión caso por caso)
| Variante a corregir | Canónico propuesto | Plays variante | Plays canónico | Nota |
|---|---|---|---|---|
| D Block Europe | D-Block Europe | 2 | 9 | Nombre oficial con guion. |
| D.Gomez | D. Gomez | 2 | 2 | Solo difiere en el espacio; **preguntar la forma** (en el resto de nombres con inicial se usa `D. Valentino`). |
| Young Cister Remix | Young Cister | 6 | 224 | `Remix` está en el campo artista; revisar los títulos de esas 6 reproducciones antes de unir (probablemente `version_type=remix`). |
| West Dubai | WE$T DUBAI | 60 | 663 | Misma pronunciación; la mayoritaria es `WE$T DUBAI`. |
| Raw Alejandro | Rauw Alejandro | 5 | 22 | Typo probable. |
| 4ever | 4evr | 13 | 69 | Aparecen ambas en la misma canción (`me agobye`): `MDA feat. Jaguarclaw, 4ever` y `…, 4evr`. |

#### 3.1.3 Nombres parecidos por decidir
Sin evidencia suficiente. Mostrar al usuario con ejemplos de canciones de cada nombre y **no unir por defecto**.
| Nombre A | Nombre B | Plays A | Plays B |
|---|---|---|---|
| 1Guilthy | Guilthy | 79 | 23 |
| Jer.AGZ | Jerv.AGZ | 12 | 33 |
| No-One | Noone | 32 | 4 |
| K-Sub | Ksub | 20 | 3 |
| Tade | Tadoe | 5 | 16 |
| ByMonkyd | Bymonkid | 3 | 5 |
| BLNCO | BLANCO | 3 | 53 |
| 3robi | ROBI | 10 | 15 |
| Coscu | Oscu | 11 | 112 |
| Tyga | Tygas | 115 | 74 |
| Impobrediablo | PobreDiablo | 13 | 9 |
| Ambassadors | X Ambassadors | 3 | 5 |

#### 3.1.4 NO unir (decidido)
| Nombre A | Nombre B | Plays A | Plays B | Decisión |
|---|---|---|---|---|
| Lil Duke | Lil Durk | 35 | 760 | **Confirmado por el usuario: son artistas distintos.** |
| Mora | Morad | 848 | 445 | Artistas distintos. |
| Mora | Morat | 848 | 17 | Artistas distintos. |

Añadir estos pares a una lista `no_unir` (por ejemplo `core/rules/never_merge.csv`) para que ni la auditoría ni la cola de revisión vuelvan a proponerlos.

#### 3.1.5 Probablemente artistas distintos (el nombre corto es una parte del largo)
No unir. Solo preguntar si el usuario lo pide.
| Nombre corto | Nombre largo | Plays corto | Plays largo |
|---|---|---|---|
| KIID | Kiid Favelas | 267 | 95 |
| KOKI | Koki LS | 11 | 120 |
| DANI | Dani Ribba | 3 | 114 |
| DANI | Dani Faiv | 3 | 10 |
| Elio | Elio Toffana | 15 | 79 |
| Russ | Russ Millions | 8 | 71 |
| MURDA | Murda Beatz | 29 | 48 |
| Duke | Duke Montana | 48 | 12 |
| Lito | Lito Kirino | 20 | 13 |
| Tommy Lee | Tommy Lee Sparta | 19 | 13 |
| Rojas | Rojas On The Beat | 8 | 19 |
| KYLE | Kyle Richh | 12 | 15 |
| chiello | chiello_fsk | 18 | 8 |
| Quan | Quan The Young | 13 | 10 |
| Blade | Blade Brown | 10 | 9 |
| Melons | Melons el pejor | 4 | 14 |
| Zecca | Zecca.Ramiro | 38 | 4 |

#### 3.1.6 Nombres de artista que arrastran texto de otro campo
| Nombre actual | Plays | Problema | Propuesta (consultar) |
|---|---|---|---|
| `Shiva feat. Sercho` | 1 | `feat.` dentro del nombre | Artista `Shiva`, featuring `Sercho` |
| `Obie Wanshot ft. Duki` | 1 | `ft.` dentro del nombre | Artista `Obie Wanshot`, featuring `Duki` |
| `Young Cister Remix` | 6 | `Remix` dentro del nombre | Artista `Young Cister` y `version_type=remix` en el título |
| `FT Kings` | 362 | **Falso positivo**: es el nombre real | No tocar |

### 3.2 Reglas generales de nombres (para todo alias nuevo)
- Guardar siempre `alias → canónico`, sin cadenas de alias (si `A→B` y `B→C`, resolver a `C`).
- Forma canónica por defecto: la **más frecuente**; en empate, la que tenga la grafía oficial del artista (acentos, signos como `$`, `!`). Si hay duda, **preguntar**.
- La comparación para *detectar* variantes debe usar una clave plegada Unicode (sin acentos ni puntuación, conservando letras de cualquier alfabeto y **nunca vacía**: `何`, `¥$` o `ꉈꀧ꒒` no deben colapsar en una cadena vacía).

### 3.3 Caso `Baby José` / `Baby Jose`
Mismo tema de **Diego 900**, registrado con dos formas (48 reproducciones):

| Plays | Título | Artista original | Canción original | Principal(es) | Featuring | Álbum |
|---:|---|---|---|---|---|---|
| 33 | `Baby José` | `Diego 900` | `Baby José (feat. L'haine & Natalia Lacunza)` | Diego 900 | L'haine · Natalia Lacunza | La Espalda del Sol (33) |
| 15 | `Baby Jose` | `Diego 900 y L'haine` | `Baby Jose (con Natalia Lacunza)` | Diego 900 · L'haine | Natalia Lacunza | vacío en 12; `La Espalda del Sol` en 3 |

Tres problemas en un solo tema: **acento** (`José` / `Jose`), **rol de L'haine** (featuring en 33, co-principal en 15) y **álbum** vacío en parte de las reproducciones.

Propuesta (consultar):
- Título canónico: **`Baby José`** (la forma con acento es la mayoritaria).
- Créditos: Diego 900 principal; L'haine y Natalia Lacunza como featuring (rol de la variante mayoritaria).
- Álbum: `La Espalda del Sol` para las 48.
- Regla general: dos títulos que solo difieren en acentos, mayúsculas o puntuación **son la misma canción**; el título que se muestra es el de **más reproducciones** (en empate, el que tiene más signos diacríticos). Ver también 3.6.

### 3.4 Canciones partidas: mismo título, **distinto conjunto de artistas**
Detectadas **241 canciones / 5.055 reproducciones** (4,6 % del total) en las que la misma canción aparece con otro conjunto de artistas (probablemente por diferencias entre las fuentes de datos). En los rankings pueden contarse por separado.

Criterio de detección: mismo título plegado y al menos un artista en común, con conjuntos de artistas distintos.

Propuesta general (consultar cada caso): unificar al **conjunto de créditos más completo y mayoritario**, y preguntar si hay duda sobre qué artistas pertenecen realmente a la canción. Se implementa con `track_overrides`.

Primeras 60 por reproducciones (la lista completa la genera `scripts/data_audit.py` en `review/canciones_partidas.csv`):

| Canción | Plays | Variantes de créditos (plays) |
|---|---|---|
| 2030 | 68 | `La Pantera feat. Kabasaki` (45); `La Pantera` (19); `La Pantera, Kabasaki` (4) |
| Hurts Me | 57 | `Tory Lanez feat. Trippie Redd` (27); `Tory Lanez feat. Trippie Redd, Yoko Gold` (24); `Tory Lanez, Trippie Redd, Yoko Gold` (4); `Tory Lanez feat. Yoko Gold` (2) |
| THANG FOR YOU SHISHIPLUGG (Remix) | 56 | `Pablo Chill-E feat. Yung Beef` (38); `Shishigang Records, Pablo Chill-E, Yung Beef` (18) · títulos: `THANG FOR YOU (SHISHIPLUGG REMIX)`, `THANG FOR YOU SHISHIPLUGG (Remix)` |
| Lucid Dreams | 52 | `Juice WRLD` (42); `Juice WRLD feat. Lil Uzi Vert` (10) |
| me agobye | 49 | `MDA, Jaguarclaw, 4evr` (28); `MDA feat. Jaguarclaw, 4ever` (13); `MDA feat. Jaguarclaw, 4evr` (8) |
| Oro y Platino | 48 | `Ysy A feat. Club Hats, SPONSOR DIOS` (36); `Ysy A` (12) · títulos: `ORO Y PLATINO`, `Oro y Platino` |
| Whip | 48 | `Shiva feat. YOVNGCHIMI, Finesse` (35); `Shiva, Finesse feat. YOVNGCHIMI` (12); `Shiva feat. YOVNGCHIMI` (1) |
| Guts & Griffith | 45 | `Sticky M.A., Rojuu feat. Fabianni, I-Ace` (26); `Sticky M.A. feat. Rojuu` (19) |
| Reg | 44 | `Sticky M.A. feat. Saramalacara` (42); `Sticky M.A.` (2) |
| Ex Angelo | 43 | `Kid Yugi feat. Sfera Ebbasta, Shablo` (30); `Kid Yugi, Sfera Ebbasta, Shablo` (9); `Kid Yugi` (4) |
| FIELD TRIP | 41 | `Kanye West feat. Ty Dolla $ign, Don Toliver, Playboi Carti, Kodak Black` (38); `¥$, Kanye West, Ty Dolla $ign` (3) |
| POBRE DIABLA | 41 | `Goa feat. Yung Beef, Sar1m, prod. antoac` (23); `Goa, Yung Beef, Sar1m` (18) |
| Five O | 40 | `Hoke feat. Louis Amoeba` (23); `Hoke, Louis Amoeba feat. Atari Hanzo` (17) |
| RELIGION | 40 | `Yung Beef` (35); `Yung Beef, Damnpablo, TommyJ` (5) |
| Castlevania | 39 | `Yung Beef feat. Goa, DP Beats` (23); `Yung Beef, Goa` (16) |
| Desconocidos | 39 | `Beauty Pikete feat. MDA` (35); `Beauty Pikete, MDA, Iagh0st` (2); `Pikete, MDA, Iagh0st` (2) |
| Sprinter | 39 | `Dave, Central Cee` (19); `Central Cee feat. Dave` (18); `Santan Dave, Central Cee` (2) |
| 2XP | 38 | `Sticky M.A., Leïti feat. Nadddot` (20); `Sticky M.A. feat. Leïti` (18) |
| Poli M.A. | 37 | `Sticky M.A. feat. Polimá Westcoast, Steve Lean` (21); `Sticky M.A., Steve Lean feat. Polimá Westcoast` (15); `Sticky M.A. feat. Polimá Westcoast` (1) |
| Ice No Rosin | 36 | `El Bugg feat. Gloosito, GARZI` (27); `El Bugg, Gloosito, GARZI` (8); `El Bugg` (1) |
| IDGAF | 36 | `Goa feat. Pochi, No-One` (32); `Goa, Pochi, Noone` (4) |
| Goteo | 35 | `Duki` (21); `Duki feat. Rony J, Pablo Chill-E, Capo Plaza, C.R.O` (14) |
| 40 GRADI | 34 | `SIMBA LA RUE` (28); `SIMBA LA RUE feat. FT Kings` (6) |
| Look Back At It | 34 | `A Boogie wit da Hoodie feat. Capo Plaza` (26); `A Boogie wit da Hoodie` (8) · títulos: `Look Back At It`, `Look Back at It` |
| Nubes Negras | 34 | `Yung Beef, Goa` (17); `Yung Beef feat. Goa, Damnpablo` (14); `Yung Beef, Goa, Damnpablo` (3) |
| BLOOD ON MY NIKEZ | 33 | `Denzel Curry feat. Juicy J` (19); `Denzel Curry` (14) |
| En La BarriGa | 33 | `yyy891 feat. Virtual Flavor` (31); `yyy891` (2) |
| Humo y Alcohol | 33 | `Sticky M.A. feat. Jerv.AGZ, C. Tangana, Steve Lean` (21); `Sticky M.A. feat. Jerv.AGZ, C. Tangana, Jer.AGZ` (12) |
| ISLAND BOYS | 33 | `WE$T DUBAI feat. Cruzzi, Nake` (31); `West Dubai, Cruzzi, Nake` (2) |
| Ransom | 33 | `Lil Tecca` (29); `Lil Tecca feat. Juice WRLD` (4) |
| Venom | 33 | `Baby Gang` (31); `Baby Gang, Bobo` (2) |
| Claymore | 31 | `Sticky M.A. feat. Velasko, Joven Myke` (28); `Sticky M.A. feat. Joven Myke` (2); `Sticky M.A.` (1) |
| Millionaire | 31 | `Baby Gang feat. Guè` (30); `Baby Gang, Bobo feat. Guè` (1) |
| Un Corazón y Una Flecha | 31 | `Yung Beef` (29); `Yung Beef feat. Saox` (2) |
| Zazafata | 31 | `Gloosito feat. Chucky73, OldPurp` (18); `Gloosito, Chucky73, OldPurp` (12); `Gloosito` (1) |
| BADGYAL | 30 | `Saiko feat. Dei V, JC Reyes` (17); `Saiko feat. JC Reyes` (10); `Saiko, JC Reyes, Dei V` (3) |
| Hiperventilas | 30 | `Sticky M.A. feat. 60k Cvndy, lucigarci` (27); `Sticky M.A.` (3) |
| Il Seme Del Male | 30 | `Emis Killa feat. Jake La Furia, Not Good, Inamos` (17); `Emis Killa feat. Jake La Furia` (13) · títulos: `Il Seme Del Male`, `Il Seme del Male` |
| Intro | 30 | `Yung Beef` (27); `Yung Beef, Steve Lean` (3) |
| Lilo & Stitch | 30 | `Leïti feat. Rojuu` (21); `Leïti, iseekarlo, Rojuu` (9) |
| Normal | 30 | `Sticky M.A. feat. Polimá Westcoast` (18); `Sticky M.A. feat. Polimá Westcoast, DRED BEY` (12) |
| Sol | 30 | `Sticky M.A. feat. Royce Rolo, Fijimacintosh` (26); `Sticky M.A.` (2); `Sticky M.A. feat. Fijimacintosh` (2) |
| 6locc 6a6y | 29 | `Lil Loaded` (24); `Lil Loaded feat. NLE Choppa` (5) |
| Agua | 29 | `Sticky M.A. feat. Wax.dee` (28); `Sticky M.A.` (1) |
| Automático | 29 | `Hoke feat. Louis Amoeba` (22); `Hoke, Louis Amoeba` (6); `Hoke` (1) |
| Casper | 29 | `Sticky M.A. feat. Evar` (27); `Sticky M.A.` (2) |
| COPACABANA | 29 | `SIMBA LA RUE` (26); `SIMBA LA RUE, FT Kings` (3) |
| Kokoro | 29 | `Sticky M.A. feat. Wax.dee` (28); `Sticky M.A.` (1) |
| Parole Vuote (La Solitudine) | 29 | `TEDUA feat. Capo Plaza, SHUNE` (18); `TEDUA feat. Capo Plaza` (11) |
| Rainman | 29 | `Goa feat. Pochi` (16); `Goa` (13) |
| YanoaY | 29 | `Sticky M.A. feat. Royce Rolo` (20); `Sticky M.A.` (9) |
| ANSIEDAD | 28 | `Yung Beef feat. DAMNPABLO!` (18); `Yung Beef` (10) |
| Brujería | 28 | `Leïti feat. Sticky M.A.` (19); `Leïti, Sticky M.A., iseekarlo` (9) |
| Cella 4 | 28 | `Baby Gang` (17); `Baby Gang, 2nd Roof` (11) |
| INTERLUV RCP </3 Ft. Asan | 28 | `Khea` (27); `Khea feat. Asan` (1) |
| L'ultima volta | 28 | `Emis Killa feat. Jake La Furia, Massimo Pericolo` (15); `Emis Killa feat. Jake La Furia, Foreigner.Flp, Speranza` (13) · títulos: `L'Ultima Volta`, `L'ultima volta` |
| Love Me | 28 | `Lil Wayne feat. Drake, Future` (23); `Drake feat. Future` (5) |
| LUNA | 28 | `Duki feat. Asan` (11); `Gallagher feat. Duki` (11); `Duki, Asan` (4); `Gallagher, Duki` (2) |
| Nena Sad (Remix) | 28 | `ORO600 feat. Pablo Chill-E, Duki, Quevedo, Orodembow` (17); `ORO600, Pablo Chill-E, Duki, Quevedo feat. Orodembow, 0-600` (11) |
| Offline | 28 | `MC Buzzz feat. Franux BB, Lucho SSJ, Nickzzy, Israel B, Bhavi` (27); `MC Buzzz` (1) |

### 3.5 Inconsistencia de rol: misma canción, **mismos artistas**, distinto rol
Detectadas **715 canciones / 17.648 reproducciones** (16 % del total) donde un artista figura como **principal** en unas reproducciones y como **featuring** en otras (`Quevedo feat. Yung Beef` frente a `Quevedo, Yung Beef`).

No parte la canción en las estadísticas actuales (agrupan por conjunto de artistas), pero **sí distorsiona** el filtro por créditos (Principales / Featurings) de los rankings de artistas y el texto que se muestra junto a cada canción.

Propuesta (consultar): fijar un **rol canónico por canción** = el de la variante mayoritaria; si hay empate, preguntar. Decidir también la política general para los casos de colaboración "equilibrada": ¿`A, B` (co-principales) o `A feat. B`?

Primeras 40 (lista completa en `review/roles_inconsistentes.csv`):

| Canción | Plays | Variantes de rol (plays) |
|---|---|---|
| tantoo | 74 | `Steve Lean feat. Rojuu, Soto Asa` (41); `Steve Lean, Rojuu, Soto Asa` (33) |
| HOTTEST.YOUNG.MEN.in.BIZNESS | 73 | `Abhir feat. Cruzzi` (46); `Abhir, Cruzzi` (27) |
| Pornstar | 66 | `Bon Calso feat. Harry Bass, MDA` (41); `Bon Calso, MDA feat. Harry Bass` (25) |
| LA 125 | 65 | `Quevedo feat. Yung Beef` (44); `Quevedo, Yung Beef` (21) |
| Parthenope | 64 | `MDA, Danisan47` (35); `MDA feat. Danisan47` (28); `Danisan47, MDA` (1) |
| sin GPS | 63 | `MDA feat. El Bugg` (34); `MDA, El Bugg` (29) |
| Guns N Roses | 62 | `Yung Beef feat. Goa, Pochi` (58); `Yung Beef feat. Pochi, Goa` (4) |
| Lo Que Tiene | 61 | `Morad, Beny Jr, Rvfv` (31); `Morad feat. Beny Jr, Rvfv` (30) |
| 28's | 60 | `Baby Pantera feat. Israel B` (38); `Baby Pantera, Israel B` (22) |
| Olympique | 59 | `Hoke feat. Louis Amoeba, Ébano` (35); `Hoke, Louis Amoeba, Ébano` (24) |
| Bad Boy | 58 | `Juice WRLD feat. Young Thug` (33); `Juice WRLD, Young Thug` (25) |
| Sex Pistols | 58 | `Yung Beef, Goa, Sticky M.A. feat. Damnpablo` (31); `Yung Beef feat. Goa, Sticky M.A., Damnpablo` (27) |
| Hajime Sorayama | 57 | `Enry-K feat. Leïti` (39); `Enry-K, Leïti` (18) |
| MDSAKI | 57 | `Kabasaki feat. MDA` (47); `Kabasaki, MDA` (10) |
| TURISTA | 57 | `Enry-K feat. Recycled J` (34); `Enry-K, Recycled J` (23) |
| Luh Tyger | 56 | `MDA feat. Kaydy Cain, ambeats` (37); `MDA, Kaydy Cain, ambeats` (17); `ambeats, MDA, Kaydy Cain` (2) |
| Practice | 55 | `Cruzzi feat. Hoke` (32); `Cruzzi, Hoke` (23) |
| ABAMA Jr. Suite | 54 | `Cruzzi feat. Leïti` (27); `Cruzzi, Leïti` (27) |
| Choka | 54 | `MDA feat. Kabasaki` (37); `MDA, Kabasaki` (17) |
| 33SAFFIRE | 53 | `Gloosito feat. Melonero, Shynelevell` (36); `Gloosito, Melonero, Shynelevell` (17) |
| Antigua Puta Nueva Casa | 53 | `yyy891 feat. Virtual Flavor` (34); `yyy891, Virtual Flavor` (19) |
| Piensa en Mí | 53 | `Sticky M.A. feat. Duki, Steve Lean` (27); `Sticky M.A., Steve Lean feat. Duki` (25); `Steve Lean, Sticky M.A. feat. Duki` (1) |
| Riquelme & Okocha | 53 | `Ergo Pro feat. Ill Pekeño, Gese da O` (28); `Ergo Pro, Ill Pekeño, Gese da O` (25) |
| Hace Mucho | 52 | `Pimp Flaco feat. Kinder Malo` (34); `Pimp Flaco, Kinder Malo` (18) |
| HOW DOES IT FEEL | 52 | `Baby Pantera feat. Cruzzi` (30); `Baby Pantera, Cruzzi` (22) |
| Jollibee | 52 | `MDA, Zell` (32); `MDA feat. Zell` (19); `Zell, MDA` (1) |
| Chemical Romance | 51 | `Yung Beef, Goa, Damnpablo` (31); `Yung Beef feat. Goa, Damnpablo` (20) |
| Novela Anónima (Regálame una cita) | 51 | `MDA feat. Pipo Beatz` (36); `MDA, Pipo Beatz` (15) |
| ACEITE's | 50 | `MDA feat. Bon Calso` (41); `MDA, Bon Calso` (9) |
| Madame | 50 | `Baby Gang feat. Higashi, Sfera Ebbasta` (33); `Baby Gang, Higashi feat. Sfera Ebbasta` (17) |
| Take Care | 49 | `Dirty Suc, MVRK, Danni Ble` (28); `Dirty Suc feat. MVRK, Danni Ble` (21) |
| Tu Cintura | 49 | `Lucho SSJ feat. Ysy A` (44); `Ysy A, Lucho SSJ` (4); `Lucho SSJ, Ysy A` (1) |
| Ultra Violence | 49 | `Yung Beef, Goa, Damnpablo` (26); `Yung Beef feat. Goa, Damnpablo` (23) |
| We ªre The Universe | 49 | `MDA feat. 1adaaaan` (34); `MDA, 1adaaaan` (15) |
| 150 CANCIONES | 48 | `Recycled J feat. Selecta` (29); `Recycled J, Selecta` (19) |
| Aquí Sigo (Remix) | 48 | `3am feat. Khea` (38); `3am, Khea` (10) |
| Baby José | 48 | `Diego 900 feat. L'haine, Natalia Lacunza` (33); `Diego 900, L'haine feat. Natalia Lacunza` (15) |
| Goyard | 48 | `Love Yi feat. Bon Calso` (38); `Love Yi, Bon Calso` (10) |
| REINA | 48 | `Mora feat. Saiko` (44); `Mora, Saiko` (4) |
| Big Fish | 47 | `MDA feat. Kabasaki` (35); `MDA, Kabasaki` (12) |

### 3.6 Títulos que solo difieren en acentos o puntuación
18 canciones del mismo artista. La clave actual (`lower(btrim(title))`) no las une porque distingue acentos y signos. Usar una **clave plegada** (sin acentos ni puntuación, Unicode, nunca vacía) para agrupar, y mostrar la forma mayoritaria.

| Variantes del título (plays) | Artista principal |
|---|---|
| `No Flockin` (26) / `No Flockin'` (11) | kodak black |
| `Perdóname Si Llego Tarde` (20) / `Perdoname Si Llego Tarde` (17) | lucho ssj |
| `Meh` (24) / `@ MEH` (1) | playboi carti |
| `Primer Día de Clases` (23) / `Primer Dia de Clases` (1) | mora |
| `Y Qué Si No Hay Amor?` (13) / `Y Que Si No Hay Amor?` (9) | kidd keo |
| `Vota X Mi` (11) / `Vota X Mí` (10) | kaydy cain |
| `La Veritá` (19) / `La Verità` (1) | tedua |
| `NoSeSiente Igual...` (18) / `NoSeSiente Igual` (1) | jaycandy |
| `Ramadán 2021` (15) / `Ramadan 2021` (4) | gloosito |
| `Nadie Como Tú` (17) / `Nadie Como Tu` (1) | c r o |
| `oops!!!` (9) / `oops!` (6) | yung gravy |
| `PulluP Kilo / Zott Planet` (14) / `PulluP Kilo - Zott Planet` (1) | gloosito |
| `She's the One` (13) / `She’s The One` (1) | juice wrld |
| `Romªnce d2 Leo’s` (11) / `Romªnce d2 Leo's` (1) | mda |
| `Si No Fue Así` (7) / `Si No Fue Asi` (1) | midel |
| `100pre@Límite` (5) / `100pre@Limite` (1) | duki |
| `What's Crackin` (5) / `What’s Crackin` (1) | pop smoke |
| `Recycled J - Selecta Motorseries #07` (1) / `Recycled J · Selecta Motorseries #07` (1) | selecta·recycled j |

Mantener separados los títulos que difieren en algo más que formato (por ejemplo `Meh` y `@ MEH` son candidatos a revisión, **no** unión automática).

### 3.7 Featurings y productores que no se extraen
**43 títulos / 280 reproducciones** con un featuring (o un productor) que el normalizador deja dentro del título. Patrones sin soporte: `(with X)`, `(con X)` en algunos casos, `ft.`/`feat.` sin paréntesis al final, y `(feat. Prod by X)` / `(con prod. X)`.

Reglas propuestas:
- Soportar `feat.`, `ft.`, `featuring`, `con`, `with`, `w/` dentro de paréntesis o corchetes **y** como sufijo sin paréntesis (`Título ft. A & B`).
- Separadores de nombres: `,`, `&`, ` y `, ` x `, ` and `.
- `prod.`, `prod by`, `produced by` → rol **`producer`**: **no** cuenta como artista en rankings ni en "artistas distintos".
- Si el nombre extraído coincide con un artista de `known_artists`, usar la forma canónica.

Casos y resultado esperado (para los tests):
| Título original | Artista original | Plays | Título esperado | Featuring esperado | Productor esperado |
|---|---|---|---|---|---|
| Mozart (feat. Prod by Ice G) | MDA | 43 | Mozart | — | Ice G |
| INTERLUV RCP </3 Ft. Asan | Khea | 27 | INTERLUV RCP </3 | Asan | — |
| Celine (with Kidd Keo) | Kidd Keo y Ghost Killer Track | 20 | Celine | Kidd Keo | — |
| rMb (feat. prod. antoac) | MDA | 18 | rMb | — | antoac |
| POBRE DIABLA (con prod. antoac) | Goa, Yung Beef y Sar1m | 18 | POBRE DIABLA | — | antoac |
| No Me Importa (With Sticky M.A.) | Bon Calso, Sticky M.A., DRED BEY y Harry Bass | 18 | No Me Importa | Sticky M.A. | — |
| POBRE DIABLA (con prod. antoac) | Goa, Yung Beef y Sar1m | 18 | POBRE DIABLA | — | antoac |
| Kiriku (con Rojuu) | Sticky M.A., Rojuu y DRED BEY | 13 | Kiriku | Rojuu | — |
| SPACEGHOSTPUSSY (RIP YAMS) ft. Lofty305, XXXTENTACION & Ski Mask the Slump God | Denzel Curry | 13 | SPACEGHOSTPUSSY (RIP YAMS) | Lofty305 + XXXTENTACION + Ski Mask the Slump God | — |
| Rap catéchisme (con Freeze Corleone) | Freeze Corleone | 12 | Rap catéchisme | Freeze Corleone | — |
| Boca ft. Muerejoven & Jules | Godo | 8 | Boca | Muerejoven + Jules | — |
| Kripi ft. Agxsh x Knak | Kid Mess | 7 | Kripi | Agxsh + Knak | — |
| Hijo de la Noche Ft. C.R.O. & Ysy A | Duki | 7 | Hijo de la Noche | C.R.O. + Ysy A | — |
| H.I.E.L.O. ft. Obie Wanshot | Duki | 6 | H.I.E.L.O. | Obie Wanshot | — |
| Life Is Good ft. Drake, DaBaby, Lil Baby (Remix) | Future | 6 | Life Is Good | Drake + DaBaby + Lil Baby (Remix) | — |
| TNT ft. Mesita | Blunted Vato | 5 | TNT | Mesita | — |
| No Shame (From SUPERFLY: Original Soundtrack) (con Future) | Future | 4 | No Shame (From SUPERFLY: Original Soundtrack) | Future | — |
| Jalarte el Pelo ft. Keykey | John C | 4 | Jalarte el Pelo | Keykey | — |
| YUNG BEEF FT EL BOYI-200km/.Prod.MIKE VEGAS | Yung Beef y Polimá Westcoast | 4 | YUNG BEEF | EL BOYI-200km/.Prod.MIKE VEGAS | — |
| Scared Of Love (with instrumental by Ghost Loft) | Juice WRLD | 2 | Scared Of Love | instrumental by Ghost Loft | — |
| HOPE (with TALE$) | Kidd Keo y TALE$ | 2 | HOPE | TALE$ | — |
| One Day (with Sick Luke) | Kidd Keo y Sick Luke | 2 | One Day | Sick Luke | — |
| No Me Importa (with Sticky M.A.) | Bon Calso, Sticky M.A., DRED BEY y Harry Bass | 2 | No Me Importa | Sticky M.A. | — |
| MONOPOLIO (con Kid Yugi y Nerissima Serpe) | TY1, Kid Yugi y Nerissima Serpe | 2 | MONOPOLIO | Kid Yugi + Nerissima Serpe | — |
| Dame Solo un Weekend (With Clutchill) | Bon Calso, Clutchill y HARRY BASS | 1 | Dame Solo un Weekend | Clutchill | — |
| 000 (With Albany) | Bon Calso, Albany y DRED BEY | 1 | 000 | Albany | — |
| OOO (with Albany) | Bon Calso, Albany y DRED BEY | 1 | OOO | Albany | — |
| playboi carti - molly (with intro) | mediatoks | 1 | playboi carti - molly | intro | — |
| Soy lo peor que te ha pasado en la vida (con Carzé y Travy Dev) | Rojuu, Carzé y Travy Dev | 1 | Soy lo peor que te ha pasado en la vida | Carzé + Travy Dev | — |
| 9 Times Out Of 10 (con Lil Baby) | Big Havi y Lil Baby | 1 | 9 Times Out Of 10 | Lil Baby | — |
| Pink Toes (con Quavo) | Trippie Redd y Quavo | 1 | Pink Toes | Quavo | — |
| modelle (con Glocky) | Fashion Forty y Glocky | 1 | modelle | Glocky | — |
| Free Melly (con YNW Melly) | Trippie Redd y YNW Melly | 1 | Free Melly | YNW Melly | — |
| problems (con Trippie Redd) | Ekkstacy y Trippie Redd | 1 | problems | Trippie Redd | — |
| After (con Young Miko) | Conep y Young Miko | 1 | After | Young Miko | — |
| Puesto Pa Mí (con C.R.O) | Papi Trujillo, C.R.O y Dred Bey | 1 | Puesto Pa Mí | C.R.O | — |
| Say What (con PARTYNEXTDOOR) | Trippie Redd y PARTYNEXTDOOR | 1 | Say What | PARTYNEXTDOOR | — |
| Karma Ft. Ozuna | J Balvin | 1 | Karma | Ozuna | — |
| Ziak - OPPS ft. Freeze Corleone, Ninho & Gazo | SWANN | 1 | Ziak - OPPS | Freeze Corleone + Ninho + Gazo | — |
| Trippie Redd, XXXTentacion - Ghost Busters ft. Quavo, Ski Mask the Slump God | Alexander Spilde | 1 | Trippie Redd, XXXTentacion - Ghost Busters | Quavo + Ski Mask the Slump God | — |
| Hurricane Wisdom Ft Kodak Black - Drugs Callin Remix [Official Audio] | Kodak Black | 1 | Hurricane Wisdom | Kodak Black - Drugs Callin Remix [Official Audio] | — |
| Kodak Black Ft. Taji Akeil - Really Loved You [Official Audio] | Kodak Black | 1 | Kodak Black | Taji Akeil - Really Loved You [Official Audio] | — |
| Conti YT - Anestesiado ft. Khea | Conti YT | 1 | Conti YT - Anestesiado | Khea | — |

### 3.8 Prefijos `Artista - ` y sufijos dentro del título
59 títulos (98 reproducciones) conservan un guion. En muchos, el título empieza con el nombre del artista (`YUNG BEEF - LA REINA DEL PUNTO`) o arrastra una etiqueta de serie/año. Regla: si el título empieza por `<artista> - `, quitar el prefijo. Si el guion es parte del nombre real, **preguntar**.

| Título normalizado actual | Artista principal | Plays |
|---|---|---|
| Mdb - Dalla$ | Bardero$ | 22 |
| Silbando - #Ysya2020 Vol. 5 | Ysy A | 7 |
| センチメートル - Centimeter | the peggies | 5 |
| SUPREME - L'ego | Marracash · thasup · Sfera Ebbasta | 4 |
| #Ysya2020 Vol. 5 - Silbando | Ysy A | 4 |
| Ｗ●ＲＫ - WORK | ꉈꀧ꒒꒒ꁄꍈꍈꀧ꒦ꉈ ꉣꅔꎡꅔꁕꁄ · Sheena Ringo | 2 |
| Uh! - Babeado Bebe | ognikoo | 2 |
| Chris Brown - Undress You | Majo Breeezy | 1 |
| DESCARTES #3 - ZEBALLOS | Zeballos | 1 |
| Asan, Knak, Tobi, Blagh, Juicy Nise, Dyan - Cadenon | FN | 1 |
| Bonus - Favorite Song (Toxic Version) | Toosii · Future | 1 |
| En el Infierno de Tu Gloria - 2016 | Kaydy Cain · Marko Italia · Yung Beef | 1 |
| Goa - version normal bmth | Pochi · Goa | 1 |
| HADES 66 - VVS Switch “SOLO VERSION” ((AUDIO FILTRADO)) | Best Unrelease Songs | 1 |
| Hurricane Wisdom Ft Kodak Black - Drugs Callin (Remix) | Kodak Black | 1 |
| ILL PEKEÑO - JAZZ DO IT (BOMBONERA BARS) | MG KNOWLEDGE | 1 |
| Juice WRLD - Crying | D̑̈ȏ̈m̑̈ȋ̈n̑̈ȋ̈c̑̈ W̑̈ȋ̈l̑̈l̑̈ȋ̈ȃ̈m̑̈s̑̈ G̑̈ȃ̈m̑̈ȋ̈n̑̈g̑̈ | 1 |
| Juice WRLD - Fable | Jaden's Mind | 1 |
| KHEA, Christian Nodal - Pa Decirte Adios 💔 | StvnDrow | 1 |
| Kodak Black Ft. Taji Akeil - Really Loved You | Kodak Black | 1 |
| Lil Mosey - Oh My (Finer Things) | Lil Mosey Fanpage | 1 |
| DESCARTES #9icfmts - ZEBALLOS | Zeballos | 1 |
| DaBaby - BALLER (Remix) | Patron B.A. | 1 |
| Dalmata - Dile a tu Amiga | Vladimir UwU3 | 1 |
| Dave - Talk Is Cheap (Unreleased) | nemzzz hub | 1 |
| Dheformer Galinier & Manu Beats & Gese Da O (Vietnam 1 9 7 4 ) - M.V.P | Vietnam 1974 | 1 |
| Don Toliver - No Pole (Lovesick Deluxe) | Dj.Fresh | 1 |
| Lil Uzi Vert - Not Hiding | LeakCentral 💜 aka (SongMan6969 | 1 |
| Lil Uzi Vert - No Nintendo *Unreleased* | Unreleased Sensation | 1 |
| Lil Uzi Vert - Dasani | DP Beats | 1 |

### 3.9 Álbumes

#### Tipo de lanzamiento (nuevo campo `release_type`)
- Hoy **23.729 reproducciones (21,8 %)** quedan con el álbum vacío: 22.491 son sencillos implícitos (álbum ≈ título) y 1.238 son `Título (feat. X) - Single`. Vacío mezcla "sencillo" con "sin dato".
- Propuesta (consultar): `release_type ∈ {single, ep, album, unknown}`; dejar `album_normalizado` vacío **solo** cuando no haya dato; mostrar los sencillos en su propia sección ("Sencillos") en el dashboard.
- El sufijo `- Single` se elimina pero `- EP` se mantiene (4.337 reproducciones, 85 álbumes). Unificar: quitar ambos sufijos y guardarlos en `release_type`.

Álbumes con sufijo `- EP` (primeros 25):
| Álbum con sufijo `- EP` | Plays |
|---|---|
| ZIZOU - EP | 185 |
| genre : sadboy - EP | 183 |
| Jet Lag (Atemporal 2) - EP | 169 |
| Romántico Salvaje 24 - EP | 165 |
| PORT AU PRINCE - EP | 153 |
| 1000mg - EP | 146 |
| Porque Puedo - EP | 137 |
| Homenaje - EP | 132 |
| AD HONOREM, Vol. 1 - EP | 132 |
| SAD SUMMER - EP | 131 |
| blu€s - EP | 125 |
| Galerias Deva - EP | 123 |
| Psicopompo - EP | 113 |
| Red & White - EP | 111 |
| Bajo Bajo Mundo - EP | 106 |
| LISTO - EP | 105 |
| PRELUDIO - EP | 105 |
| TSUNAMI - EP | 102 |
| En attendant Corleone - EP | 101 |
| Angels & Demons - EP | 98 |
| Valencia - EP | 91 |
| Círculo Cerrado - EP | 88 |
| RAP 4 HER - EP | 84 |
| Disis Ma Life - EP | 82 |
| THE LIFE OF XULO - EP | 75 |

#### Ediciones del mismo álbum
**127 álbumes** con varias ediciones (`Deluxe`, `Expanded`, variantes tipográficas), **15.074 reproducciones (13,8 %)**. Propuesta: clave de álbum = nombre base plegado **+ artista principal** (para no mezclar álbumes homónimos de artistas distintos), con un campo `album_edition` aparte. Mostrar al usuario si el top de álbumes debe agrupar ediciones o listarlas por separado (decisión de producto). Primeros 40:

| Artista | Ediciones encontradas (plays) | Plays totales |
|---|---|---|
| Capo Plaza | `FERITE` (513); `FERITE (Deluxe Edition)` (168) | 681 |
| The Kid LAROI | `F*CK LOVE 3+: OVER YOU` (531); `F*CK LOVE 3: OVER YOU` (29) | 560 |
| The Kid LAROI | `THE FIRST TIME` (474); `THE FIRST TIME (DELUXE VERSION)` (47) | 521 |
| Ken Carson | `A Great Chaos` (364); `A Great Chaos (Deluxe)` (139) | 503 |
| TEDUA | `La Divina Commedia (Deluxe)` (332); `La Divina Commedia` (154) | 486 |
| Lucho SSJ | `MTFC` (420); `MTFC (Deluxe)` (38) | 458 |
| Gloosito | `EUROSLIME` (333); `EUROSLiME ⚕️` (83); `EUROSLiME ⚕` (1) | 417 |
| Tory Lanez | `Alone At Prom (Deluxe)` (248); `Alone at Prom` (165) | 413 |
| Juice WRLD | `Goodbye & Good Riddance` (372); `Goodbye & Good Riddance (Anniversary Edition)` (28); `Goodbye & Good Riddance (5 Year Anniversary Edition)` (6); `Goodbye & Good Riddance (Anniversary)` (4) | 410 |
| Capo Plaza | `20 (Deluxe Edition)` (362); `20` (28) | 390 |
| Juice WRLD | `Death Race for Love` (303); `Death Race For Love (Bonus Track Version)` (68) | 371 |
| Baby Gang | `INNOCENTE (Deluxe Edition)` (192); `INNOCENTE` (171) | 363 |
| 3am | `Lluvia: Rain City, Vol.2` (294); `Lluvia: Rain City Vol.2` (34) | 328 |
| Duki | `Antes De Ameri` (311); `Antes de Ameri` (16) | 327 |
| Recycled J | `CASANOVA` (260); `CASANOVA (DELUXE)` (32) | 292 |
| Don Toliver | `Love Sick` (272); `Love Sick (Deluxe)` (18) | 290 |
| Juice WRLD | `Legends Never Die` (283); `Legends Never Die (5 Year Anniversary Edition)` (5); `Legends Never Die (Video Version)` (1) | 289 |
| Capo Plaza | `Plaza` (253); `PLAZA (Deluxe Edition)` (16); `PLAZA` (2) | 271 |
| Chief Keef | `Finally Rich` (256); `Finally Rich (Deluxe)` (10); `Finally Rich (Deluxe Version)` (2) | 268 |
| Westside Gunn | `And Then You Pray for Me` (229); `And Then You Pray For Me` (5) | 234 |
| Young Thug | `BUSINESS IS BUSINESS` (203); `BUSINESS IS BUSINESS (Metro's Version)` (26) | 229 |
| Rondodasosa | `Trenches Baby` (213); `TRENCHES BABY` (11) | 224 |
| Mora | `Primer Día de Clases` (218); `Primer Dia de Clases` (2) | 220 |
| Yung Beef | `ADROMICFMS 4` (211); `Adromicfms 4` (1) | 212 |
| City Morgue | `MY BLOODY AMERICA` (160); `My Bloody America` (29) | 189 |
| MDA | `Jet Lag (Atemporal 2) - EP` (169); `Jet Lag (Atemporal 2)` (18) | 187 |
| Lil Uzi Vert | `Luv Is Rage 2` (99); `Luv Is Rage 2 (Deluxe)` (85) | 184 |
| Gloosito | `PORT AU PRINCE - EP` (153); `PORT AU PRINCE` (25) | 178 |
| Sick Luke | `X2 DELUXE` (170); `X2` (1) | 171 |
| Joyner Lucas | `Not Now I'm Busy` (142); `Not Now, I'm Busy` (26) | 168 |
| MDA | `Romántico Salvaje 24 - EP` (165); `Romántico Salvaje 24` (2) | 167 |
| Cruzzi | `blu€s - EP` (125); `blu€s` (41) | 166 |
| A$AP Mob | `Cozy Tapes, Vol. 2: Too Cozy` (164); `Cozy Tapes Vol. 2: Too Cozy` (1) | 165 |
| Gloosito | `Homenaje - EP` (132); `Homenaje` (30) | 162 |
| Polimá Westcoast | `DE CAMINO A HERMES` (92); `DE CAMINO A HERMES: Deluxe` (66) | 158 |
| Irama | `No Stress` (145); `NO STRESS` (4) | 149 |
| Lil Peep | `Come Over When You're Sober, Pt. 2` (127); `Come Over When You're Sober, Pt. 2 (Bonus)` (14); `Come Over When You're Sober, Pt. 2 (OG Version)` (1) | 142 |
| JAY-Z | `Watch the Throne (Deluxe)` (137); `Watch the Throne` (3) | 140 |
| Sfera Ebbasta | `Rockstar (Popstar Edition)` (79); `Rockstar (International Version)` (60) | 139 |
| Astro | `Astro` (136); `ASTRO DELUXE` (2) | 138 |

#### Álbum canónico por canción
Unas 325 canciones aparecen en más de un álbum (sencillo, álbum, deluxe). Elegir un álbum canónico por canción (preferir álbum sobre sencillo/EP; en empate, el más reproducido) y **preguntar** en los casos ambiguos.

### 3.10 Versiones (remix, live, acoustic…)
Hoy forman parte del título: **1.274 remix**, 62 "version", 1 "edit" y 1 acústica. Propuesta (consultar): conservar el título tal cual, pero añadir `version_type` (`remix`, `live`, `acoustic`, `sped_up`, `slowed`, `edit`, `instrumental`) y `base_title`, para poder preguntar "todas las versiones de esta canción" sin fusionar los rankings por defecto.

### 3.11 Duos y colectivos sospechosos
**65 artistas principales** (≥15 reproducciones) no suenan nunca solos y casi siempre con el mismo socio. Pueden ser: un proyecto conjunto dividido por error, un **productor acreditado como principal**, o una colaboración real. Para cada uno, preguntar y resolver como: `known_artists` (nombre conjunto), rol `producer`, o dejar como está. Primeros 30:

| Artista principal | Plays | Socio habitual | Plays con ese socio |
|---|---|---|---|
| Hijos de la Ruina | 228 | Natos y Waor | 228 |
| Fernandezz | 176 | Xiyo | 174 |
| ambeats | 162 | MDA | 161 |
| Lowlight | 124 | Israel B | 112 |
| Damnpablo | 113 | Yung Beef | 101 |
| Cessabit | 92 | MDA | 92 |
| Yung Naik | 83 | MDA | 83 |
| Blssd | 71 | Niky Savage | 71 |
| KIID | 65 | SadTurs | 65 |
| STEREO | 62 | Little Boogie | 62 |
| Carzé | 58 | Rojuu | 53 |
| Higashi | 57 | Baby Gang | 55 |
| Sar1m | 55 | Goa | 54 |
| 17. | 52 | D. Valentino | 52 |
| 17Beats | 44 | D. Valentino | 44 |
| dn.aire | 43 | Xiyo | 39 |
| SWI$h | 42 | MDA | 42 |
| Iagh0st | 40 | MDA | 38 |
| Danisan47 | 38 | MDA | 38 |
| iseekarlo | 38 | Leïti | 38 |
| 4evr | 38 | MDA | 38 |
| 1adaaaan | 37 | MDA | 37 |
| DRED BEY | 37 | Sticky M.A. | 33 |
| Cookin Soul | 36 | Yung Beef | 35 |
| Nightclub20xx | 36 | MDA | 36 |
| SPONSOR DIOS | 35 | Ysy A | 35 |
| JACKBOYS | 34 | Travis Scott | 34 |
| El Bogueto | 33 | Yung Beef | 33 |
| Kilvertz | 33 | El Bugg | 27 |
| Harry Bass | 33 | Bon Calso | 32 |

### 3.12 Nombres con aspecto de sello, canal o archivo
12 nombres (136 reproducciones). Preguntar si son artistas reales o canales de YouTube usados como artista (por ejemplo `Shishigang Records`, `TanGRecords`, `Stars Music Chile`). Puede que algunos sean artistas reales; verificar uno por uno.

| Nombre en el campo artista | Plays |
|---|---|
| Shishigang Records | 21 |
| TanGRecords | 19 |
| Stars Music Chile | 18 |
| Grey Music Family | 18 |
| Dystopic | 17 |
| Spiff TV | 15 |
| FIM Records | 13 |
| La M Records | 7 |
| Bdp Music | 5 |
| f*ck lyrics | 1 |
| CMG The Label | 1 |
| 4jay Archive | 1 |

### 3.13 Posibles reproducciones duplicadas entre fuentes

**Mismo segundo exacto** (parece la misma escucha registrada dos veces con créditos distintos):
| Fecha local | Artista original | Canción original | Créditos normalizados |
|---|---|---|---|
| 2026-01-22T14:39:22-05:00 | Yung Beef | En Verdad (con Goldchains y MARKO LENZ) | Yung Beef feat. Goldchains, Marko Lenz |
| 2026-01-22T14:39:22-05:00 | Yung Beef y OldPurp | En Verdad (con Goldchains y MARKO LENZ) | Yung Beef, OldPurp feat. Goldchains, Marko Lenz |
| 2026-01-22T15:09:38-05:00 | Sticky M.A. | Poli M.A. (con Polimá Westcoast) | Sticky M.A. feat. Polimá Westcoast |
| 2026-01-22T15:09:38-05:00 | Sticky M.A. y Steve Lean | Poli M.A. (con Polimá Westcoast) | Sticky M.A., Steve Lean feat. Polimá Westcoast |
| 2026-01-22T15:31:34-05:00 | Duki | Fvck Luv | Duki |
| 2026-01-22T15:31:34-05:00 | Duki y C.R.O | Fvck Luv | Duki, C.R.O |
| 2026-01-22T15:34:37-05:00 | Yung Beef | Invierno | Yung Beef |
| 2026-01-22T15:34:37-05:00 | Yung Beef, RoyDee y La Vendicion | Invierno | Yung Beef, Roydee, La Vendicion |

**La misma canción a ≤2 segundos de la anterior** (algunas pueden ser repeticiones legítimas):
| Fecha UTC | Canción original | Créditos | Segundos desde la anterior |
|---|---|---|---|
| 2024-04-02 22:55:32 | 008 (feat. T-TRA8, OldPurp & Goldchains) | Kaydy Cain feat. T-TRA8, OldPurp, Goldchains | 2 |
| 2024-06-01 16:27:04 | Bien Chingón (feat. Nightclub20xx) | MDA feat. Nightclub20xx | 1 |
| 2024-06-02 19:06:04 | c!ao (feat. Rondodasosa) | thasup feat. Rondodasosa | 1 |
| 2024-06-05 05:05:19 | Ganamos | Rvfv | 1 |
| 2024-06-05 16:48:21 | Scala Di Milano (feat. Guè) | TEDUA feat. Guè | 2 |
| 2024-06-17 16:49:00 | Outro Purgatorio | TEDUA | 1 |
| 2024-06-18 04:34:15 | Treat Myself | Chief Keef | 1 |
| 2024-08-12 21:03:09 | IDEE CHIARE (feat. Lazza) | Geolier feat. Lazza | 1 |
| 2024-08-13 16:56:41 | A TU LAO | Recycled J | 2 |
| 2025-03-10 16:57:55 | Accidental Twin (feat. MECHAYRXMEO) | Gloosito feat. MECHAYRXMEO | 1 |
| 2026-01-20 03:40:43 | I Don't Like (con Lil Reese) | Chief Keef feat. Lil Reese | 1 |
| 2026-01-22 19:26:07 | KIM | L'haine | 1 |
| 2026-01-22 19:39:22 | En Verdad (con Goldchains y MARKO LENZ) | Yung Beef, OldPurp feat. Goldchains, Marko Lenz | 0 |
| 2026-01-22 20:09:38 | Poli M.A. (con Polimá Westcoast) | Sticky M.A., Steve Lean feat. Polimá Westcoast | 0 |
| 2026-01-22 20:31:34 | Fvck Luv | Duki, C.R.O | 0 |
| 2026-01-22 20:34:37 | Invierno | Yung Beef, Roydee, La Vendicion | 0 |

Propuesta (consultar): guardar `source` (Pano, ListenBrainz, importación) y deduplicar por **título plegado + ventana de ~3 s**, conservando el registro con mejores créditos. **No borrar**: marcar como duplicado y excluir de las estadísticas, de forma reversible.

---

## 4. Cambios técnicos propuestos (cada uno requiere consulta antes de migrar)

| Cambio | Para qué |
|---|---|
| Clave de comparación plegada (Unicode, nunca vacía) para títulos, artistas y álbumes | Unir variantes de acentos, mayúsculas y puntuación (3.3, 3.6) |
| Soporte de `with`, `con`, `w/`, `ft.` sin paréntesis y rol `producer` | 3.7 |
| Quitar prefijo `Artista - ` del título (con confirmación) | 3.8 |
| Columna `release_type` y sufijo `- EP` | 3.9 |
| Columnas `album_edition` y `album_key` (base + artista principal) | 3.9 |
| Columnas `version_type` y `base_title` | 3.10 |
| Columna `source` en cada reproducción y marca de duplicado reversible | 3.13 |
| Rol canónico por canción (`role_canonical`) | 3.5 |
| Lista `never_merge` (pares que no deben proponerse) | 3.1.4, 3.1.5 |
| Cola de revisión por **reproducciones afectadas**, con las decisiones guardadas como reglas | Todo |

Después de cada migración, actualizar las tablas de resumen y las cachés si existen (ver `mss-rendimiento-datos.md`).

---

## 5. Script de auditoría `scripts/data_audit.py`

Debe reproducir estas comprobaciones **sin modificar nada** y escribir `review/*.csv` y un resumen en consola:

1. Perfil general: filas, rango de fechas, vacíos, JSON de artistas válido.
2. Alias candidatos (similitud ≥ 86 **y** relación 5:1 de reproducciones **y** que no coexistan en una misma canción), excluyendo los pares de `never_merge`.
3. Canciones partidas (3.4) y roles inconsistentes (3.5).
4. Variantes por acentos/puntuación (3.6).
5. Featurings/productores sin extraer (3.7) y prefijos `Artista - ` (3.8).
6. Álbumes: vaciados, sufijos, ediciones (3.9).
7. Dúos sospechosos (3.11) y sellos (3.12).
8. Duplicados entre fuentes (3.13).

Salida con **contadores** para comparar antes/después y un `exit code` distinto de 0 si aparece una regresión (por ejemplo, una canción con acento y sin acento que vuelva a partirse).

Línea base actual (108.932 reproducciones): canciones partidas 241 / 5.055 plays · roles inconsistentes 715 / 17.648 plays · featurings sin extraer 43 títulos / 280 plays · álbumes vaciados 23.729 · sufijo `- EP` 4.337 · ediciones de álbum 127 / 15.074 plays · dúos sospechosos 65 · sellos 12.

---

## 6. Orden de trabajo

**Fase 0 · Auditoría (sin cambios de datos)**
- [ ] Crear `scripts/data_audit.py` y `review/` con las listas completas; añadir `core/rules/never_merge.csv` con los pares de 3.1.4.

**Fase 1 · Reglas técnicas con pruebas (sin tocar el historial)**
- [ ] Clave plegada Unicode; `with/con/w/ft.`; rol `producer`; prefijo `Artista - `; sufijo `- EP`.
- [ ] Tests con los casos reales de este README (`Baby José`, `Baby Jose`, `Perdóname/Perdoname`, `Celine (with Kidd Keo)`, `Karma Ft. Ozuna`, `Mozart (feat. Prod by Ice G)`…).
- [ ] **Informe de impacto** (cuántas reproducciones cambiarían) y **consultar** antes de reconstruir.

**Fase 2 · Consultas por lotes al usuario** (orden recomendado)
1. [ ] Alias validados (3.1.1) y propuestos (3.1.2).
2. [ ] `Baby José` (3.3).
3. [ ] Canciones partidas (3.4), de más a menos reproducciones.
4. [ ] Roles inconsistentes (3.5): política general primero, luego excepciones.
5. [ ] Acentos y puntuación (3.6).
6. [ ] Featurings/productores (3.7) y prefijos (3.8).
7. [ ] Álbumes: política de sencillos/EP/ediciones (3.9).
8. [ ] Dúos (3.11) y sellos (3.12).
9. [ ] Duplicados entre fuentes (3.13).

**Fase 3 · Aplicar lo aprobado**
- [ ] Borrador → previsualizar → confirmación → aplicar (1.3); registrar en `review/decisiones.json`.

**Fase 4 · Verificar**
- [ ] `scripts/data_audit.py` antes y después; revisar que los rankings de artistas, canciones y álbumes cambian como se esperaba; que los originales están intactos.

---

## 7. Plantillas

### 7.1 Mensaje de consulta (por lote)
```
Lote 2 · Alias de artistas (4 de 11 pendientes)

1) "ClubHats" (19) → "Club Hats" (230)
   Evidencia: <ejemplos reales de canciones de cada nombre y fechas, calculados con los datos>
   [A] Aplicar  [B] Otra forma  [C] No unir  [D] Más tarde

2) "DAMNPABLO!" (18) → "Damnpablo" (345)
   ...
Responde con el número y la letra (ej.: "1A, 2A, 3C, 4D"). No aplicaré nada hasta tu respuesta.
```

### 7.2 `review/decisiones.json`
```json
[
  {"fecha": "2026-12-22", "tipo": "alias", "caso": "The Weekend → The Weeknd",
    "decision": "aplicar", "regla": {"artist_aliases": {"alias": "The Weekend", "canonical": "The Weeknd"}}, "plays_afectados": 35},
  {"fecha": "2026-12-22", "tipo": "no_unir", "caso": "Lil Duke / Lil Durk", "decision": "no_unir", "nota": "Artistas distintos (confirmado por el usuario)"}
]
```

---

## 8. Criterios de aceptación

| Criterio | Cómo comprobarlo |
|---|---|
| Nada cambió sin consulta | Cada regla nueva tiene su entrada en `review/decisiones.json` con la opción elegida por el usuario |
| Originales intactos | Las columnas `*_original` coinciden con el CSV actual |
| Todo es reversible | Exportar reglas, borrar el borrador y reconstruir reproduce el estado anterior |
| `Baby José` es una sola canción | Una única entrada, título `Baby José`, créditos y álbum unificados |
| Alias aprobados aplicados | `The Weekend`, `Rony J`, `ClubHats`, etc. ya no aparecen como artistas aparte |
| `Lil Duke` y `Lil Durk` siguen separados | Test explícito de que no se funden |
| Sin variantes solo por acentos/puntuación | `data_audit.py` devuelve 0 en 3.6 (salvo excepciones aprobadas) |
| Featurings/productores | 0 títulos con `with/con/ft.` sin extraer; los productores no cuentan como artistas |
| Álbumes | `album_normalizado` vacío solo si no hay dato; `release_type` informado en el 100 % |
| Métricas antes/después | Informe con los contadores de la sección 5 |
| Tests | `pytest` pasa con los casos reales añadidos |

---

## 9. Notas y límites

- Las cifras salen de analizar `reproducciones.csv` (ya normalizado). Las reproducciones del CSV no incluyen identificadores de plataforma ni duración, así que algunas decisiones (duplicados entre fuentes, sellos/canales) necesitan la confirmación del usuario.
- Mi primer análisis contaba menos canciones partidas (~125 / ~2.700 reproducciones) porque exigía el mismo artista principal. Con el criterio de 3.4 (artista en común y conjuntos de artistas distintos) son **241 canciones / 5.055 reproducciones**. Además aparece la inconsistencia de roles de 3.5, que antes no se había cuantificado.
- Las propuestas de forma canónica (por ejemplo `D. Gomez`, `Yesan 雪山`) son sugerencias: la decisión es del usuario.
