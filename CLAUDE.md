# AssettoMapper — guía del toolkit

Genera mapas de Assetto Corsa (Content Manager + CSP) a partir de geografía real: MDT IGN, OSM, ortofoto
PNOA. El proceso completo, los criterios y todos los fallos conocidos de AC/CSP se documentarán en `docs/`; este fichero es la guía del
código. Comunicar con el usuario en español.

## Estructura: un mapa por carpeta
```
tools/            código común a todos los mapas (no lleva datos de ningún mapa)
maps/active.txt   mapa activo por defecto (local de cada copia, fuera de git)
maps/_template/   config.py de partida para mapas nuevos (lo usa new_map.py)
maps/<id>/        config.py (todo lo propio del mapa), network.json, covers/, PLAN.md
                  data/ (osm, dem, pnoa), build/ (tex, trees, vines, villages, track/), out/  -> fuera de git
assets/           compartido: cc0/ (texturas ambientCG), sprites/ (renders de árboles), procedural/ y polyhaven/
                  (modelos, opcionales); fuera de git: lo descarga tools/fetch_assets.py según assets.json
fonts/            letra de señales y carteles: Liberation Sans Bold (SIL OFL 1.1, en git)
signs/regions/    escudos del catálogo común de carteles de región (en git; solo Ávila y Álava, de dominio público)
settings.json     ajustes de este PC: ac_root (AC), blender (opcional); copia de settings.example.json, fuera de git
```
- Espacio de trabajo opcional: con `ASSETTOMAPPER_WORKSPACE=<carpeta>` los mapas se buscan (y `new_map.py` los crea) en
  `<carpeta>/maps/`; `assets/` sigue siendo el del mapper.
- Todos los scripts aceptan `--map <id>`; sin él usan `maps/active.txt` (o la variable `ASSETTOMAPPER_MAP`).
- `tools/mapcfg.py` resuelve el mapa activo y todas las rutas (`M.OSM`, `M.PNOA`, `M.DEM_NPY`, `M.BUILD`,
  `M.OUT`, `M.COVERS`, `M.TRACK_BUILD`, `M.AC_TRACKS`…) y carga la config como `M.C`. Ningún módulo debe
  escribir rutas a mano ni datos de un mapa concreto: lo nuevo que sea propio de un mapa va a su `config.py`
  (con un valor por defecto en el módulo vía `getattr(M.C, ..., default)` si es opcional).
- Git: el código, la plantilla y `banco_pruebas`. Los datos se regeneran.

## Compilar mapas: solo los de prueba (regla del usuario)
Cada build tarda 10–30 min y ralentiza el PC y el trabajo de todos. Los agentes **no recompilan mapas por su
cuenta**:
- Para probar cambios del mapper (`tools/`), usar el mapa de prueba `banco_pruebas` (~1 min,
  `maps/banco_pruebas/chain.ps1`) y, para vías, cruces, terreno y señales, un mapa de prueba pequeño propio.
- Si hace falta un mapa concreto (uno de los del usuario), **preguntar antes al usuario** diciendo cuál y para qué.
- No recompilar mapas reales para comprobar que «siguen funcionando» tras un cambio: los recompila el usuario
  con `tools\rebuild.ps1 <id>` cuando quiere probar los cambios.
- Comprobar sin build siempre que se pueda: `network.py`, `build_track.py --check` (solo rasantes y cruces),
  `rebuild.ps1 -DryRun`, vistas previas.
- Recompilar el mapa en el que el usuario ha pedido trabajar, como parte de esa tarea, sí está permitido.

## Mapas incluidos
- **banco_pruebas** — mapa inventado y plano de 2 × 2 km para probar cambios visuales (árboles, casas) en ~1 min: datos de
  `tools/synth_map.py`, cadena `maps/banco_pruebas/chain.ps1`, vistas previas `tools/kn5_preview.py`.
- Los demás mapas de `maps/` son de cada usuario y no van a git (`.gitignore`).

## Cruces y paso de una vía a otra (regla A→B)
- En un nudo donde el mapa solo usa dos vías (A llega, B sigue) pero en OSM es un cruce, `network.py` (`transitions`)
  elige: **muñón** (A —o B si es la que «viene de atrás»— sigue `TRANSITION_STUB` = 40 m en su dirección de OSM y acaba
  en explanada con barrera: se ve que la carretera continúa) o **curva** (A y B se funden en una curva continua de radio
  `MERGE_R` por clase —60/45/30/20 m— y la otra rama no se pinta). Criterio automático: curva si el giro de A a B es
  < `MERGE_ANGLE` (45°) o si ninguna rama de OSM sigue recta (± 35°) a A o a B; si la que sigue recta es una carretera
  (con código o terciaria o mayor) y el giro es ≥ 45°, muñón; si es solo una calle, la esquina se deja como está.
  Codos sin cruce en OSM y la misma vía casi recta (< 20°) no se tocan. El muñón acaba en el cruce: nunca es la
  continuación del trazo. El log lista cada caso (`paso A -> B (UTM …): giro …°, muñón de … m` / `fundidas en una curva`).
- **Activa con `TRANSITION_AUTO = True`** (lo lleva la plantilla de mapas nuevos; los mapas anteriores no la
  tienen y su red no cambia). Forzar en un sitio, con o sin el automático:
  `TRANSITIONS = [dict(at=(x, y) UTM, mode="stub"|"merge"|"none", len=m, radius=m)]` (± 40 m). En una vía fundida, ancho y
  marcas siguen al trazo: medirlo con `road_widths.py` y, si cambian, `CENTER_RANGES`/`EDGE_RANGES`.
- Rasantes (`build_track.solve_profiles`): las rotondas primero (≤ 4 %, la primera mitad con los dos extremos a la misma
  cota); una vía que acaba en mitad de otra de igual o mayor rango se resuelve después de ella; en un cruce oblicuo la
  secundaria se ancla a la cota de la principal mientras va pegada a ella; si los dos extremos de un tramo están a más
  desnivel del que da la pendiente de la clase, se repite con más pendiente (hasta 20 %, `no llega a sus dos extremos`
  en el log); el empalme se alarga si queda desnivel (`empalme largo` en el log, ≤ 4 % añadido).
- Validación: `surface_kinks` mide la 2.ª diferencia cada 2 m de toda la calzada final (cruces incluidos): aviso
  > 0,08 m, **la build para** con > 0,25 m (`quiebro X m en REF a S m (UTM …)`). `junction_report` da lo mismo por
  cruce (`<-- revisar`).
- Superficie del cruce (`build_track.py`, comunes a todos los mapas):
  - el extremo de una vía que se queda corto o pasado del eje de la que cruza se lleva a su eje (`network.snap_ends`,
    log `extremo de X llevado al eje…`);
  - la malla de la secundaria entra `JUNCTION_OVERLAP` m bajo la principal (`mesh_keep`), sin franjas sin asfalto;
  - rellenos de esquina (`_fill`) desde donde el borde de la secundaria corta de verdad el de la principal, siguiendo
    los bordes curvos. Son una triangulación de su contorno y la cota de cada vértice sale de las dos calzadas
    (`_blend_z`): un abanico con cotas interpoladas se pisaba a sí mismo y quedaba hasta 40 cm bajo el asfalto;
  - un disco en los nudos donde acaban dos vías sin principal (`elbow_fills`);
  - el borde libre de cada relleno lleva arcén verde (`fillet_edges`, `fillet_verge_mesh`, sin pliegues en lo cóncavo)
    y el terreno tiende su talud hacia él como hacia el borde de una vía;
  - arcén de contorno (`apron_edges`, mallas `1GRASS_verge_apron_*`): alrededor de cada cruce se traza el contorno de la
    unión de asfaltos (máscara de 25 cm, contourpy) y lleva arcén donde no hay ni el de una vía ni el de un relleno
    (anillo + ramal, picos de las Y, esquinas de relleno); el terreno tiende su talud hacia él (log `contorno de los
    cruces: N m de arcén añadido`);
  - arcén saltado por lado (solo mientras ese lado va dentro de la otra vía; en una Y tangente se quitaban los dos) y
    `verge_conflicts` recorta solo lo que pisa asfalto (tolerancia 0,15 m, antes 0,4);
  - **arcén hundido** (`verge_sunk`, mallas `1GRASS_verge_sunk_*`): donde el arcén de una vía se quita junto a un cruce
    (ese lado va aún dentro de otra calzada, o pisa un relleno o una vía a la misma cota ±0,5 m), se malla igual pero
    `VERGE_SUNK` = 4 cm más bajo: queda tapado por ese asfalto y asoma en la punta del relleno, donde acaba el arcén
    del relleno y antes no había nada (el terreno, de rejilla de 2,5 m, quedaba hasta 45 cm bajo el borde). Fue lo
    que más bajó los escalones (de 20–40 cm a ≤ 12 cm en 19 de los 24 cruces de un mapa de prueba de cruces);
  - el borde de un disco de codo delante del final de las vías no cuenta como asfalto (`_on_asphalt` mira si el punto
    está pasado el final de la malla): antes se quedaba sin arcén;
  - el borde exterior de los arcenes se apoya en el terreno ya hecho (`drape_verge`, +4 cm; antes volaba hasta 1 m en
    las esquinas empinadas);
  - arcenes, guardarraíles, señales y marcas siguen a la calzada también en el tramo de empalme (`Stroke.lat_z`
    usa `zover`; antes, hasta 40 cm de diferencia);
  - el terreno sigue la cota real de cada borde de la calzada (`cols_z`: las 5 columnas con `zover`); antes tomaba la
    mínima de la fila y, donde el plano de la principal inclina la secundaria de lado, el borde alto quedaba hasta
    0,6 m sobre el terreno;
  - el terreno queda a 8 cm bajo el borde donde no hay arcén (antes 25 cm hasta 0,5 m fuera), el techo del talud es el
    del borde más cercano (la vía baja ya no aplasta el talud de la alta en la esquina) y la red de seguridad
    `clamp_under_roads` baja el terreno solo 8 cm bajo el vértice.
  - Comprobar con `tools/junction_views.py --check`: por cruce, huecos (m² sin asfalto rodeados de asfalto), escalón
    máx en el asfalto y en el suelo (salto entre puntos a 25 cm menos la pendiente de al lado), en
    `out/cruces_check.txt` y `out/cruces_check/<n>.png`.
- Esquinas cerradas (`build_track.py`, todos los mapas): el eje se redondea donde es más cerrado que el semiancho de la
  clase + `CORNER_MARGIN` = 1,5 m (`round_corners`, extremos fijos; esquinas de calle de OSM de radio 1–4 m). Antes el
  lado de dentro se doblaba sobre sí mismo (pico de asfalto, escalones de 30–40 cm) y las dos ramas se tocaban en un
  punto separadas 4 m de eje (pliegue de 20–40 cm si la calle sube). Como red de seguridad, los bordes de calzada y
  arcén se calculan sin bucles (`untangle`, `Stroke.edge_xy`) y el vértice interior lleva una sola cota (`cusp_z`).
  Mueve el eje 0,1–4 m solo en esas esquinas (en muchos mapas, ninguna). `junction_views.py --curves` mide las curvas de radio < 60 m.
- Señales (`signs.py`, todos los mapas): ningún poste a menos de 0,9 m del asfalto de cualquier vía o relleno, ni el
  extremo de una placa a menos de 0,4 m (`Clearance`). Antes iban siempre a semiancho + 1,5 m del eje: por dentro de
  una curva más cerrada caían en mitad de la calzada (o en la otra rama de una horquilla). Una señal que pisa asfalto
  se mueve hasta 20 m a lo largo de la vía, por el mismo lado, o se quita; un panel direccional, se quita; los paneles
  de población, anchos, se apartan del borde lo que pide su placa. Nunca encima de otra señal o panel
  (`Clearance.take`), y la placa entera queda delante de un muro de contención; donde no cabe la de 1,35 m va la
  pequeña (90 / 60 cm) y, si tampoco, colgada a 2 m de la cara del muro con una ménsula (o con la placa alta volando
  sobre el borde, `_spot_tight`). En túneles, galerías y viaductos cubiertos van pequeñas y colgadas del hastial sobre
  la acera (ménsula; el hito km, pegado a la pared); en puentes y viaductos, con poste corto sobre la imposta
  (`_spot_struct`). Solo los paneles de curva y los carteles de población / región se quitan en las estructuras.
  `senales.json` (en `out/`) lista cada señal con su montaje; `tools/sign_views.py [--kinds ...] [--mount wall,deck]`
  las renderiza de cerca desde el KN5 (`out/senales_3d.png`). Log: `señales que pisaban la calzada, otra señal
  o un túnel / puente: N movidas, K de tamaño pequeño, M quitadas (motivo: n, ...)`.

## Señales: estilos por país y carteles de región
- Dibujo en `sign_art.py` (atlas de 4096 px de ancho, alto según lo que haga falta): pictogramas comunes con las
  proporciones de los dibujos oficiales (triángulo de 1,35 m con esquinas redondeadas, disco y STOP de 0,9 m, STOP
  con letras de 1/3 del alto) y piezas por estilo en `STYLES`: `es` (TB-1 azul, S-500 blanco con orla negra, S-510 con
  raya roja de arriba-izquierda a abajo-derecha, hito km), `it` (módulo de curva negro con chevrón blanco, centro
  abitato con marco redondeado, barra de fin de abajo-izquierda a arriba-derecha), `ch` (cartel de población azul,
  paneles de curva blancos con chevrones negros, sin hitos). Cada celda guarda su tamaño en m y su reverso (silueta
  gris). Muestrario: `python tools/sign_art.py` → `out/senales_atlas.png`. El atlas se empaqueta al cerrar (piezas de
  la más alta a la más baja) con un alto de como mucho `SIGN_ATLAS_MAXH` = 8192 px (DirectX 11 no carga más de 16384:
  con 32768 las placas salían sin textura); si no cabe, los carteles grandes (preavisos, flechas, población,
  puerto) bajan de resolución todos por igual (p. ej. al 44 %: la letra de 17 cm queda en ~22 px). Log: `atlas de señales`.
- Estilo de cada punto (`signs.style_at`): `SIGN_STYLE = "auto"` (por defecto) toma el país del límite de nivel 4 de
  OSM que lo contiene (ISO3166-2 de `boundaries.json`; un mapa en una frontera lleva dos estilos); un estilo
  fijo (`"it"`) vale para todo el mapa. Las claves de las piezas de estilo lo llevan: `town:es:Nombre`,
  `townend:it:Nombre`, `km:es:REF:N`, `chev_l:ch`.
- Población: cartel de entrada y, en el mismo sitio para el que sale (a su derecha), el de fin de población. Por vía,
  la travesía de cada pueblo es la unión de sus polígonos `landuse=residential` (cada uno toma el nombre del
  `place` más cercano a < 900 m) con los huecos de menos de `TOWN_GAP` = 500 m rellenos; si en un tramo urbano seguido
  vuelve a salir un nombre (polígonos de dos pueblos vecinos intercalados), todo el tramo lleva el que más ocupa; los
  trozos de menos de `TOWN_MIN` = 100 m pasan al vecino (`signs._town_labels`). Antes iba un par de carteles en cada
  borde de cada polígono: en un mapa grande, 226 pares (49 de un mismo pueblo en una vía); ahora 71.
- Postes siempre detrás de la placa (antes, en el centro: asomaban 1,5 cm por delante).
- Curvas peligrosas (`signs.curve_signs`), por perfil de velocidades legales y por sentido:
  - curva = tramo seguido con R < 250 m que gira ≥ 20° (curvatura suavizada ~10 m: un vértice de OSM no cuenta);
    las del mismo lado a < 20 m, una sola. Velocidad de la curva v_c = √(g·R·0,2) ≈ 5·√R km/h (30 m → 28, 100 m → 50);
  - llegada: acelerando a 0,8 m/s² desde la curva anterior (o desde el extremo: 30 km/h si la vía llega a un cruce
    como secundaria), con tope en la máxima legal: `VMAX` por estilo (es/it 90, ch 80; `SIGN_VMAX` en la config) y
    50 en travesía (los polígonos de pueblo de `_town_rows`);
  - P-13 (`curve_r`/`curve_l`) si llegada − v_c ≥ 20 km/h; ≥ 10 si la curva no se ve desde donde hay que empezar a
    frenar (cambio de rasante, ladera: línea de vista sobre el terreno), y entonces 50 m antes. Bajo ella, velocidad
    aconsejada S-7 (`adv:40`) si v_c ≤ 60;
  - sucesión P-14 (`curves_r`/`curves_l`, del lado de la primera): ≥ 3 curvas a < 500 m entre sí, todas ≥ 15 km/h
    más lentas que la llegada al tramo (no a cada una) y alguna ≥ 20; panel de longitud (`len:1,5`, S-860) y se repite
    cada 5 km con lo que queda. Dentro, P-13 solo donde la llegada desde la curva anterior da ≥ 20 km/h y la curva
    es ≥ 10 km/h más lenta que la mediana del grupo (en una sucesión de horquillas, ninguna);
  - preaviso = reacción 2 s + frenada a 2,5 m/s² de la llegada a v_c, entre `CURVE_ADV_MIN` = 60 m (40 en travesía)
    y 250 m (con `ADVANCE` de la clase de mínimo, 150 m en una primary, quedaban lejos de la curva). Log: `curvas: N señales de curva (A con velocidad aconsejada, H de curva escondida), S de sucesión`.
- Paneles de chevrones (`chevron_panels`): en el exterior de las curvas con R < 90 m, a lo largo de todo el tramo
  cerrado y cada 0,25·R m (5–20 m, hasta 6 por sentido; si no caben, más separados): una horquilla de 30 m lleva 6
  a ~9 m. Cada curva es un tramo cerrado que gira siempre al mismo lado: en una S cada curva lleva los suyos en su
  exterior (antes una S era un grupo con el lado y la flecha de la más cerrada: chevrones sobre la curva anterior o
  apuntando al revés).
- Paneles complementarios (`sub` de cada señal): bajo la placa, en el mismo poste; el de abajo a 1,2 m. La S-7 mide lo
  mismo que la base del triángulo. P-1, P-13 y P-14 son el contorno de los dibujos oficiales (`P1_SHAPE`...).
- Carteles de dirección (`direction_signs.py`): preaviso (esquema del cruce o de la glorieta con flechas a cada rama
  en su ángulo real, código de vía en su cajita de color y destinos) y flechas en el cruce (destino y km); sin
  confirmación. Solo en nudos de la red renderizada (rotonda = un nudo) con ≥ 3 ramas que llevan a algún pueblo: las
  vías que no se renderizan no cuentan y una rama sin pueblos (muñón, final de mapa) no lleva cartel. Destino de cada
  rama: el pueblo más cercano por la red de los que se alcanzan antes por ella (una aldea, `hamlet`, solo si no hay
  pueblo) y las poblaciones de `DIRECTION_TOWNS` (lista corta por mapa, vacía por defecto; p. ej. la capital y los
  puertos de una isla) a las que esa rama es el camino más corto; como mucho 3. Una importante sin travesía en la
  red se ancla en el punto de la red más cercano (≤ 3 km) más el resto ×1,3; un pueblo (no aldea) sin travesía (nodo
  place sin polígono residencial) a ≤ 300 m de una vía, en el punto de la vía más cercano. Preaviso a 1,6 × `ADVANCE` de la clase,
  antes que la P-1 (60 m en travesía, ≤ la mitad del tramo). Flechas (`_arrow_layout`): una por rama con destinos, de doble
  cara, en postes de esquina (hueco entre dos brazos), a lo largo de su rama y girada 30° hacia dentro de la esquina;
  se prueban todos los repartos entre esquinas contiguas y gana el que menos falla (cada conductor que llega ve todas
  menos la de su brazo: ni de canto ni tapada) y luego el de menos esquinas (4 brazos: dos opuestas; T: enfrente del
  pie y una esquina). Log: `N flechas en E esquinas (F que algún conductor no ve bien)`. Rotondas: solo preaviso. Colores: es blanco y negro (código: N- rojo, primary naranja,
  secondary verde, el resto amarillo), it y ch azul. Letra de 17 cm de mayúscula en preavisos y flechas (`PRE_CAP`,
  `ARR_CAP`; con 9–10 cm no se leía desde el coche): un preaviso de tres ramas mide ~6 × 2,5 m. `python tools/direction_signs.py` lista cruces y destinos sobre
  network.json. Log: `carteles de dirección: N cruces, P preavisos, F postes de flechas`.
- Carteles de puerto (`pass_signs.py`): «Puerto del Collado Alto / 1.773 m», uno por sentido, 12 m pasada la cima.
  Salen de los nodos de OSM `mountain_pass=yes` o `natural=saddle` con nombre a ≤ 40 m de una vía renderizada, solo
  si son la cima de esa vía (lo más alto a ± 300 m) y la vía sube ≥ 100 m hasta ella en 3 km por algún lado (no hace
  falta si el puerto está en `PASSES`, el del mapa de referencia). Altitud: `ele` de OSM, si no la rasante. Nombre:
  en estilo es, «name:es / name» si son distintos (Puerto de Peñarrubia / Harrigorriko mendatea). Sin cartel oficial en
  ES / IT / CH: en España el S-500 en marrón con letra blanca, como los de puentes, ríos y ferrocarriles (sin
  pictograma, nombre largo en dos líneas); Italia
  marrón y Suiza azul, con pictograma de montaña («616 m s.l.m.», «2469 m»). Si un cartel de región cae en la
  cima (puerto en la frontera), el de puerto va 35 m después. Config: `PASS_SIGNS = dict(climb=, add=[dict(at=UTM,
  name=, ele=)], remove=[UTM])` o `None`. Log: `puertos: N con cartel (…); descartados: … (motivo)` y las cimas con
  mucha subida sin puerto en OSM. `python tools/pass_signs.py` lo comprueba sin build (rasante = MDT suavizado).
- Carteles de región (`region_signs.py`): catálogo común por código ISO3166-2, un fichero `signs/regions/<código>.json`
  por panel (comunidades y provincias españolas con escudo, países de la UE, Suiza; `maps/<id>/signs/<código>.json`
  añade o sustituye uno en ese mapa; formato en `signs/regions/README.md`; escudos en `signs/regions/`, con `ATTRIBUTION.txt`; los que no están ahí van en `maps/<id>/signs/` del mapa que los use: sin la imagen no se pone el cartel y el log lo dice). Con
  `REGION_AUTO` (por defecto si el mapa no tiene `REGION_SIGNS` a mano) va un cartel en cada cruce de límite de nivel 4
  o 6, en los dos sentidos, con el panel de lo que se entra (país; comunidad + provincia; o provincia sola). Con
  histéresis: la región vigente solo cambia al seguir `REGION_MIN_RUN` = 400 m dentro de la nueva (o hasta el final
  del trazo), y el cartel va en ese cruce definitivo comparando con la vigente; un límite pegado a la vía que se
  cruza varias veces da un solo cartel, y ninguno si se vuelve a la misma región. Sin cartel si falta en el catálogo
  (lo dice el log: añadirlo a `CATALOG` con su escudo). `REGION_SIGNS_REMOVE = [UTM]` quita automáticos. Los mapas con
  `REGION_SIGNS` a mano siguen igual; sus paneles pueden usar claves del catálogo.
  `python tools/region_signs.py` lista los automáticos sobre network.json y dibuja el atlas.
- Revisar: `tools/sign_views.py [--kinds curve_r,town,chev_l:it,italia] [--n 2]` renderiza cada señal de frente y por
  detrás desde el KN5 (`out/senales.json` → `out/senales_3d.png`).

## Estructuras, agua y miradores (activos por defecto en todos los mapas)
`structures.py` (puentes, caños, viaductos, túneles, galerías, viaductos cubiertos, pasos a distinto nivel), `slopes.py`
(caras de talud, muros de contención / sostenimiento, muro pegado al borde donde la plataforma vuela sobre otra vía),
`water.py` (lagos, ríos, torrentes, presas), `viewpoints.py` (miradores sobre los aparcamientos de OSM junto a la vía).
Se apagan con `STRUCTURES`/`TALUD`/`WALLS`/`WATER`/`VIEWPOINTS = None` en la config; ajustes por UTM en `STRUCTURES`
(`kind="none"` / forzar tipo / añadir), `WALLS` (`add`/`remove`), `VIEWPOINTS` (`add`/`remove`). Revisar tras cada build
`out/estructuras.png` y las líneas `estructuras:`, `paso a distinto nivel`, `muros:`, `agua:`, `miradores:` del log.
Datos extra que se descargan solos la primera vez: `data/osm/dams.json` (presas, ríos) y `data/osm/viewpoints.json`.

## Mapa lineal (modo pasillo)
Un mapa de una carretera concreta (tramo de A a B) en vez de un área:
```
.venv\Scripts\python.exe tools\new_map.py <id> --route <lat> <lon> <lat> <lon> [...] --margin 2 --name "..."
```
crea la ventana que encierra los puntos (+ margen) con `CORRIDOR` activado: detalle completo hasta `detail` m de
las vías, calidad media hasta `mid` m, fondo barato más allá (ortofoto/textura a `far_px` px/km, terreno a 40 m,
sin casas) y muro invisible opcional (`wall`). La red se recorta con `SEGMENT` (ref → [inicio, puntos de paso…,
fin] en UTM; un extremo en un cruce no se corta; los cortes son finales con explanada de giro de `TURN_PAD` m).
Recorridos largos: `ROUTE = dict(points=[UTM...], prefer=[refs])` (network.py busca el camino en OSM respetando los
sentidos únicos —rotondas y calzadas de autovía en su sentido— y prefiriendo esas refs y las travesías; no poner
puntos de paso en enlaces de autovía: se enganchan a la calzada contraria). Los trazos de una ruta se funden y
toman el nombre de una de sus carreteras; las salidas buscan la vía más cercana a su punto. Rotondas grandes de
OSM por las que pasa la vía (`roundabouts.py`, `ROUNDABOUT_MIN_R`): bordillo, matorral, P-4, R-1 + R-402 y ceda
pintado; para elegir el lado del anillo, un punto de paso en `SEGMENT`/`ROUTE`.
Ruta que vuelve a pasar por un punto propio (bucle): `ROUTE` con `pad_end=False` (el final es un cruce, no una
explanada) y `split_refs=True` (un trazo por carretera; un trazo no puede acabar en un cruce consigo mismo).
Fondo visible desde los puertos: `CORRIDOR["mid"]` grande (toda la ventana a calidad media), `HORIZON` (anillo de
relieve de baja resolución alrededor del terreno, `tools/horizon.py`) y `TREES_FAR` (árboles sueltos hasta `dist` m).
IA de ida y vuelta: `LOOP = [(vía, A, B), (vía, B, A)]` (media vuelta automática en las explanadas). Salida
cronometrada: `finish=(x, y)` (y `finish_toward`) en `LAYOUTS` → puertas `AC_AB_START`/`AC_AB_FINISH`; `via=[UTM...]` si el
tramo no va por el camino más corto (bucles: solo afecta a la longitud que muestra CM). Como
`fetch_pnoa.py` reparte la resolución por distancia a la red, ejecutar `network.py` antes de la ortofoto.

## Mapa nuevo
```
.venv\Scripts\python.exe tools\new_map.py <id> --center <lat> <lon> --size <ancho_km> <alto_km> --name "Nombre" --activate
.venv\Scripts\python.exe tools\fetch_osm.py          # OSM: vías, usos, pueblos (+3 km) y edificios
.venv\Scripts\python.exe tools\fetch_mdt05.py        # MDT05 IGN de la ventana + 1 km
.venv\Scripts\python.exe tools\candidates_map.py     # vías con código de la ventana -> elegir con el usuario
```
Luego rellenar en `maps/<id>/config.py`: `INCLUDE`/`WAY_INCLUDE`, `network.py`, `MARKINGS` (ortofoto),
`LOOP`/`LAYOUTS`, especies, viñedo… y seguir con la cadena de abajo. El CRS sale de la longitud (huso UTM).

## Ejecutar (siempre con el venv; añadir `--map <id>` si no es el activo)
```
.venv\Scripts\python.exe tools\network.py            # red vial -> maps/<id>/network.json (+ out/network.png)
.venv\Scripts\python.exe tools\fetch_pnoa.py         # ortofoto por bloques de 1 km (~40 min)
.venv\Scripts\python.exe tools\fetch_catastro.py     # OPCIONAL (solo si se pide; por defecto, edificios de OSM): Catastro (~30 min)
.venv\Scripts\python.exe tools\horizon.py           # anillo de horizonte (si config.HORIZON): MDT25 + ortofoto barata
.venv\Scripts\python.exe tools\road_widths.py        # ancho del asfalto medido en la ortofoto -> maps/<id>/widths.json
.venv\Scripts\python.exe tools\terrain_tex.py        # texturas de terreno
.venv\Scripts\python.exe tools\trees.py              # árboles
.venv\Scripts\python.exe tools\vineyards.py          # viñedo (si config.VINEYARDS)
.venv\Scripts\python.exe tools\build_track.py --install   # pista completa (~15 min) e instala en AC
.venv\Scripts\python.exe tools\relayout.py --install      # solo salidas/IA/tráfico/mapas/ui (~2 min)
.venv\Scripts\python.exe tools\reference_map.py      # mapa de referencia para el usuario (out/)
.venv\Scripts\python.exe tools\candidates_map.py     # carreteras candidatas a añadir (out/)
```
Recompilar un mapa existente con el código actual, en un solo comando (árboles + build + instalar + mapa de referencia, que si falla solo avisa; `-From refmap` hace solo el mapa; con `TREE_SHADOW`
empieza en terrain_tex; `-Full` desde network; `-From <paso>` para seguir tras un fallo; `-DryRun` solo dice qué haría;
avisa y para si alguna rama tiene cambios de ese mapa que esta copia no tiene; log en `maps/<id>/rebuild_<fecha>.log`):
`powershell -ExecutionPolicy Bypass -File tools\rebuild.ps1 <id>`.
Al acabar reescribe `MAPAS_VERSIONES.txt` (raíz de la copia principal, fuera de git; `tools/build_registry.py`): por
mapa, última build, versión = último commit de master que lleva, rama propia (+N commits), lo que le falta de master y
fecha en AC. Lo saca de los logs de rebuild de todas las worktrees (sin log, estimado por la build instalada en AC).
`rebuild.ps1 -Registro` lo refresca sin compilar.
Cambio de red o ventana ⇒ re-ejecutar road_widths, terrain_tex, trees, vineyards y build. Ventanas muy grandes
(> ~500 km²): `vineyards.py` y la máscara de edificios trabajan con rejillas de toda la ventana (vineyards pidió
> 16 GB con 42 × 27 km): poner `VINEYARDS = None` si no hay viña en el recorrido. `AI_LINE = False` en la
config: sin línea de IA (no se puede correr contra la IA de AC; práctica, contrarreloj y multijugador funcionan, y
la build no tiene que encajar el bucle en el asfalto). Es lo que lleva la plantilla de mapas nuevos. Cadena larga: lanzarla en
segundo plano en PowerShell con log, con prioridad BelowNormal (si no, el PC deja de responder), y parar en
el primer fallo; reanudar desde el paso que falló.

## Módulos
| Módulo | Qué hace |
|---|---|
| `mapcfg.py` | Mapa activo, rutas, `C` = config del mapa, transformadores al CRS del mapa. |
| `new_map.py`, `fetch_osm.py`, `fetch_mdt05.py`, `fetch_pnoa.py` | Crear mapa y descargar datos de su ventana. |
| `fetch_assets.py` | Assets compartidos de `assets.json` en `assets/` (una vez por copia): texturas CC0 de ambientCG (solo `*_Color.jpg`, con sha256), paquete de sprites (zip de una release; hasta publicarla, `--pack sprites=<zip>`), opcionales `--procedural` y `--models` (Poly Haven, solo para volver a renderizar sprites). Reanudable; `--check` solo verifica; `--make-packs <dir>` hace los zips (siempre iguales para los mismos ficheros) y escribe su hash en `assets.json`. |
| `fetch_catastro.py` | Edificios del Catastro (WFS INSPIRE, cajas de 500 m, reanudable) cerca de las vías → `data/catastro/buildings.json`; los usa `villages.py` con `BUILDINGS_SOURCE = "catastro"` y `BUILDINGS_MAX_DIST`. Territorios forales: el estatal no tiene datos; `CATASTRO_SOURCE = "araba"` usa el de la Diputación de Álava (geo.araba.eus) y `"navarra"` el del Gobierno de Navarra (inspire.navarra.es); los dos dan plantas, altura, uso y año por edificio. Cualquier otro WFS INSPIRE de edificios (bu-core2d, que sirva el CRS del mapa), sin tocar código: `CATASTRO_SOURCE = dict(name=, url=, layer="BU:Building")`. `CATASTRO_AREAS` limita la descarga y el uso a unas cajas UTM (dentro, todo del catastro y nada de OSM); con `CATASTRO_NEAR_ROADS = True`, esas cajas además de lo cercano a las vías. `CATASTRO_SOURCE` puede ser una lista de fuentes, y una fuente `(fuente, "límite de OSM")` solo se pide en las cuadrículas que tocan ese límite (p. ej. `["araba", ("dgc", "La Rioja"), ("navarra", "Navarra / Nafarroa")]`). El Catastro estatal corta con 403 durante horas si se le pide mucho: la caché por cuadrícula permite reanudar. |
| `road_widths.py`, `widthmap.py` | Ancho real del asfalto medido en la ortofoto (perfiles transversales alineados por cada ~500 m; con líneas de borde, de línea a línea más el arcén asfaltado) → tramos de ancho constante en `maps/<id>/widths.json` (`out/anchos.png` para comprobarlo). Correcciones a mano en la config con `WIDTH_OVERRIDES` (no se pierden al volver a medir). `WIDTH_CLAMP = (min, max)` limita la medida a ese factor del ancho de la clase (p. ej. 0.75-1.15 en zonas de viñedo, porque en verano los arcenes de tierra y los caminos de la viña se confunden con el asfalto). `widthmap.halfwidths` da el semiancho por punto del eje: `Stroke.hwv` (por punto), `hw` (máximo de la vía) y `q = hwv / hw`; la calzada se genera con `hw` y se escala fila a fila. Sin `widths.json`, ancho de la clase. |
| `roundabouts.py` | Rotondas de OSM (`junction=roundabout`, radio ≥ `ROUNDABOUT_MIN_R`) por las que pasa una vía: bordillo de isleta, matorral (trees.py), señales P-4 / R-1 / R-402 (signs.py) y marca de ceda (markings). Las pequeñas quedan como cruce o paso recto. Cada rotonda es el grupo de ways que comparten nodos (no por cercanía: juntaba ways de rotondas distintas) con su forma real (radio por ángulo, `r_osm`); una vía va por el anillo si va a ± 6 m de esa forma. El bordillo y el matorral siguen el borde interior real de la calzada del anillo (0,3 m dentro; donde la red no va por el anillo, la forma de OSM menos el semiancho) y nunca pisan asfalto de otra vía; antes era un círculo y en un anillo ovalado cruzaba el carril. Los arcos del anillo no llevan ceda pintado, y el ceda / STOP de cualquier vía que llega a otra acaba donde sale entera de la principal (`Stroke.exit_s`; en una entrada oblicua quedaba pintado dentro del carril de la principal). |
| `horizon.py` | Anillo de horizonte (`HORIZON = dict(km, res, px)`): descarga MDT25 del IGN y ortofoto barata alrededor del terreno (`data/dem/horizon.npy`, `data/pnoa/horizon/`); `terrain_tex.py` les da el mismo color (`hz_*_d.dds`) y `build_track.py` pone las mallas `HORIZON_*` (sin física ni sombras, faldón en la junta). Ejecutar tras `fetch_mdt05.py`. |
| `corridor.py` | Modo pasillo (`CORRIDOR`): resolución de ortofoto/texturas/terreno por distancia a las vías, muro del pasillo. |
| `network.py` | OSM → trazos y cruces con `INCLUDE`, `WAY_INCLUDE` (id o `(id, UTM, UTM)` = solo ese tramo del way), `WAY_EXCLUDE`, `X_CUT`/`CUT`, `SEGMENT` de la config; `prune_stubs`, `bridge_gaps`. Limpiezas opcionales por mapa (apagadas por defecto para no cambiar la red de mapas anteriores): `TRIANGLE_MAX` (cruces en triángulo → un nudo), `PRUNE_WAY_SPURS`, `PRUNE_CUT_STUBS`. Paso de una vía a otra (`transitions`, regla A→B: muñón o curva, ver arriba); rotondas enteras (`junction=roundabout`) partidas en dos arcos lejos de las salidas y nunca fundidas como triángulo. |
| `build_track.py` | Rasantes (orden de dependencia, ver «Cruces»), cruces (`zover`, rellenos), validación de quiebros (`surface_kinks`), arcenes, terreno, mallas, validación, KN5 por sectores, layouts, `install()` (pista + fondos de carga de CSP). |
| `structures.py` | Puentes y túneles desde las etiquetas `bridge=*` / `tunnel=*` de OSM (por geometría, sin tocar network.json) y `STRUCTURES` de la config (añadir, quitar o forzar tipo/estilo por UTM). Tipo por luz y hueco bajo la rasante: `culvert` (terraplén + pretiles), `bridge` (tablero, pretiles con colisión, estribos, pilas cada ≤ 25 m), `viaduct` (pilas cada ≤ 50 m), `tunnel` (tubo con bóveda y aceras, luces CSP siempre encendidas, boca con muro frontal y agujero en el terreno), `open` (túnel corto sin monte: a cielo abierto). Pasos a distinto nivel falsos (bifurcaciones que se solapan en planta lejos del nudo): `GRADE_SEP_REMOVE = [UTM]`. Rasante en recta entre extremos; `st.free` (1 tablero: terreno natural bajo él con cono de tierras en los estribos; 2 túnel: terreno natural que cubre el tubo). `BRIDGE_STYLE` = `hormigon` / `piedra`. Galería de aludes (`tunnel=avalanche_protector`): pared al monte y pilares al valle; vía cubierta (`covered=yes`): como el viaducto cubierto (paneles y pilares a los dos lados), sin pilas sobre el terreno; las dos con losa bajo la calzada (su fondo se ve desde abajo). Informe: `out/estructuras.png` (perfiles). |
| `slopes.py` | Caras de talud: triángulos empinados del terreno junto a la vía en malla propia con UV a lo largo de la vía (tierra / roca CC0, sin hierba CSP); `TALUD = dict(...)` o `None`. Muros de contención (arriba) y sostenimiento (abajo) donde el MDT es casi vertical junto al borde, o a mano: `WALLS = dict(auto, rise, min_len, style, add=[dict(start, end, side="up"/"down")], remove=[UTM])` o `None`. |
| `junction_views.py` | Vistas 3D numeradas de cada cruce sacadas del KN5 compilado: `out/cruces.png` (plano con números) y `out/cruces_3d/<n>.png` (planta, oblicua y rasante con relieve x3), para que el usuario diga «el 4 está mal». `--check`: huecos y escalones medidos por cruce (`out/cruces_check.txt`); `--curves`: lo mismo en las curvas cerradas (`out/curvas_check.txt`). |
| `synth_roads.py` | Vías inventadas (`SYNTH_ROADS`: puntos de control UTM por vía, rotondas por centro y radio, puentes) que se añaden a OSM en `data/osm/osm_synth.json` (`M.OSM` lo usa si la config las tiene); `auto=[i]` traza el tramo i por el terreno (camino de mínimo coste). `SYNTH_TERRAIN` suaviza el relieve de una caja (el MDT real queda en `mdt05_real.npy`). Para mapas de prueba. |
| `struct_views.py` | Vistas 3D de cada estructura sacadas del KN5 compilado (`out/estructuras_3d/`), para revisar sin abrir AC. |
| `surface.py` | Irregularidades del firme y peralte (`section`, `superelevation`). |
| `decals.py` | Grietas, parches y baches dibujados sobre los vértices de la calzada. |
| `markings.py` | Líneas por vía (`MARKINGS`, `EDGE_RANGES`, `CENTER_RANGES` de la config), visibilidad de adelantamiento, STOP, flechas, captafaros. |
| `road_props.py` | Guardarraíles (colisión maciza, `RoadSpace` para no invadir otras vías), hitos de arista. |
| `signs.py`, `sign_art.py`, `sign_views.py` | Colocación de señales, carteles de pueblo (entrada y fin), hitos km, paneles direccionales; dibujo del atlas con estilos por país; vistas 3D de cerca (ver «Señales: estilos por país»). |
| `direction_signs.py` | Carteles de dirección: grafo de la red, destinos por rama (siguiente pueblo y `DIRECTION_TOWNS`), preavisos y flechas en los cruces que llevan a algún sitio. Dibujo en `sign_art.draw_preavis` / `draw_arrow`. |
| `pass_signs.py` | Carteles de puerto de montaña en la cima (nodos de OSM que son de verdad la cima de la vía), uno por sentido. Dibujo en `sign_art.draw_pass`. |
| `region_signs.py` | Carteles grandes de entrada a país/comunidad/provincia/comarca: catálogo común (`signs/regions/<código>.json`) colocado solo en los cruces de límites, o `REGION_PANELS`/`REGION_SIGNS` de la config (escudos e ilustraciones propios en `maps/<id>/signs/`). `python tools/region_signs.py` lista los automáticos y dibuja el atlas en `out/`. `border_map.py` lista los cruces de las vías con los límites de OSM (`data/osm/boundaries.json`) y dibuja `out/carteles_frontera.png` para elegir con el usuario. |
| `layouts.py` | Línea de IA del `LOOP` (encajada al asfalto con `fit_to_road`), salidas `LAYOUTS`, fast_lane.ai, traffic.json, farolas, luces CSP. |
| `villages.py`, `building_styles.py` | Casas e iglesias sobre huellas OSM o del Catastro (plantas reales); `footprint_mask` quita los árboles dentro de las casas. `BUILDING_STYLE` (`castellano`, `riojano`, `sierra`, `mediterraneo`, `alpino`, o `dict(base=..., ...)` que lo cambia): acabado y color por casa (piedra, revoco, ladrillo, madera, chapa, bloque; teja, losa, pizarra, chapa, azotea), tipos de edificio por etiquetas y planta (casa, chalé, pisos, nave, garaje, cobertizo, comercio, granja, iglesia con torre), zócalo, cubiertas a dos aguas, a cuatro, a un agua y planas con peto. Sin él, lo de siempre (5 texturas). Cada color es un material (≈ 25–35 por estilo, 1024 px DXT1). |
| `roadside.py` | Vallados (`FENCES`: madera y alambre, murete con malla) y puertas de urbanización (`GATES`: pilares, muretes, garita, barreras, paneles, balizas). La maleza de los vallados y las alineaciones (`TREE_ROWS`) las pone `trees.py`. |
| `trees.py`, `tree_mesh.py`, `blender_sprites.py` | Árboles: especies y pesos por altitud/umbría en la config; sprites de Poly Haven renderizados en Blender (`assets/sprites`, `tools
ender_sprites.ps1 <modelo> [-TopOnly]`, GPU). Bosque lejano opcional: `TREES_FAR = dict(dist=m, dens=)`. `TREE_VARIATION = dict()` (o con `tints`, `bright`, `hue`, `wh`, `mirror`, `top`, `paired`, `max_variants`; por especie, 5.º elemento dict en `TREE_SPECIES`): 3 tonos por sprite, las dos vistas reales en los planos cruzados, copa vista desde arriba (plano horizontal con el render cenital), ancho ±15 % y espejo por ejemplar. `TREE_SHADOW = dict(strength=0.35, size=0.8)`: sombra de cada árbol horneada en las texturas `blk_*_d.dds` del terreno (copia `_d0` intacta; trees.py tras terrain_tex.py). Sin las dos claves, lo de siempre. Alfa del atlas nítido por defecto (todo o nada, y los mipmaps conservan la parte cubierta: sin copas semitransparentes ni que se aclaran de lejos); `TREE_ALPHA = "soft"` vuelve al de antes. El tinte de la especie solo tiñe la copa: máscara de hojas por sprite (`<sprite>_leaf.png`, `tools
ender_sprites.ps1 -LeafMask <modelo>`; tronco y ramas con su color; un modelo nuevo sin máscara se tiñe entero). Las normales de la copa se inclinan con la ladera (a 12 m): en la umbría los árboles quedan tan oscuros como el suelo. |
| `proc_trees.py`, `blender_proc_trees.py` | Árboles procedurales (colonización del espacio; alerce por verticilos) → `assets/procedural/<modelo>/` y sprites `assets/sprites/proc_*` como los de Poly Haven: `proc_encina`, `proc_melojo`, `proc_castano`, `proc_haya`, `proc_chopo`, `proc_chopo_lombardo`, `proc_fresno`, `proc_olivo`, `proc_alerce`, `proc_mata`. `proc_trees.py [modelo ...] [--variants 3]`; especies nuevas = preset en `SPECIES`. |
| `synth_map.py`, `kn5_preview.py`, `blender_preview.py` | Banco de pruebas: `synth_map.py --map banco_pruebas` inventa los datos de un mapa de 2 × 2 km (MDT, OSM con 3 vías, rodales de 12 especies, pueblo con todos los tipos de edificio, ortofoto) y `maps/banco_pruebas/chain.ps1 [paso]` lo compila en ~1 min; `kn5_preview.py [--tag x] [--only vista,vista]` renderiza en Blender las cámaras `PREVIEW_VIEWS` de la config (o `--views <json>`) desde el KN5 compilado (`out/preview/`), para comparar antes/después sin abrir AC. Las caras se pasan sin invertir (antes se invertían: el terreno no salía y las placas se veían del revés). |
| `vineyards.py` | Viñedo detectado por FFT en la ortofoto, limitado por `VINEYARDS` (cota, línea de cresta). |
| `terrain_tex.py`, `dds.py`, `kn5.py`, `meshutil.py` | Texturas de terreno, DDS, lector/escritor KN5, utilidades de malla. |
| `relayout.py` | Regenera layouts desde `build/profiles.npz` (reconstruye cruces). |

## Convenciones
- Coordenadas locales = m desde la esquina SO de la ventana (x este, y norte). KN5: X = x − W/2,
  Y = altura, Z = H/2 − y (**Z hacia el sur**).
- Nada de ids de nudo en configuración (cambian al regenerar la red): usar coordenadas UTM.
- Las portadas de las salidas están en `maps/<id>/covers/<layout>.jpg` (UI de CM y pantalla de carga de CSP).
- Antes de dar algo por hecho: leer en el log de build la validación (terreno sobre calzada ≈ 0,
  escalones en cruces, datos de vértice OK, línea IA "0 sin asfalto") y, si hay crash en AC,
  `Documents/Assetto Corsa/logs/`.
