"""{{NAME}}: todo lo propio de este mapa (plantilla creada por tools/new_map.py).

Los módulos de tools/ lo leen a través de tools/mapcfg.py (mapa activo: --map <id> o maps/active.txt).
Coordenadas: UTM (CRS de abajo), nunca ids de nudo (cambian al regenerar la red).
Ejemplo pequeño y completo: maps/banco_pruebas/config.py.
"""

# ------------------------------------------------------------------------------ identidad
TRACK_ID = "{{ID}}"                     # carpeta en content/tracks de AC
TRACK_NAME = "{{NAME}}"
TRACK_NAME_SHORT = "{{NAME}}"
COUNTRY = "Spain"
CITY = "{{NAME}}"
TAGS = ["freeroam", "mountain", "open world", "spain", "traffic"]
TRAFFIC = False         # traffic.json de CSP (tráfico de la IA de CSP) en cada salida
AI_LINE = False         # línea de IA de AC (fast_lane.ai): solo para correr contra la IA; sin ella, práctica,
                        # contrarreloj y multijugador funcionan y la build es más rápida y sin fallos de la línea
# texto de ui_track.json: "<desc de la salida> Bucle de N km (LOOP_DESC) con línea de IA y tráfico; además EXTRA_DESC..."
LOOP_DESC = ""
EXTRA_DESC = "las carreteras comarcales"

# ------------------------------------------------------------------------------ ventana
CRS = "{{CRS}}"            # UTM ETRS89: 25829 huso 29 (Galicia, oeste), 25830 huso 30, 25831 huso 31 (Cataluña, Baleares)
WINDOW = dict(x0={{X0}}, y0={{Y0}}, w={{W}}, h={{H}})   # esquina SO y tamaño (m)

# ------------------------------------------------------------------------------ modo pasillo (mapa lineal)
# None = mapa de área. Mapa de una carretera concreta: detalle hasta 'detail' m de las vías, calidad media hasta
# 'mid' m, fondo barato más allá (ortofoto a 'far_px' px/km, terreno a 40 m, sin árboles ni casas) y, si 'wall',
# muro invisible a esa distancia. Ver tools/corridor.py.
CORRIDOR = {{CORRIDOR}}
# tramo de una vía entre dos puntos (los extremos quedan como finales con explanada de giro):
# nombre del trazo -> [(x, y) UTM inicio, (x, y) UTM fin]
SEGMENT = {}
# anchos a mano sobre los medidos por tools/road_widths.py (widths.json): ancho fijo (m) entre dos puntos UTM de una
# vía; width=None = el de la clase. P. ej. dict(road="M-501", frm=(x, y), to=(x, y), width=7.0)
WIDTH_OVERRIDES = []
TURN_PAD = 6.0         # m que la explanada de giro de los finales sobresale de la calzada (la IA da la vuelta en ella)

# ------------------------------------------------------------------------------ red vial (network.py)
# ref de OSM -> nombre del trazo (se puede unir una ref a otra: "LR-124": "A-124"). Elegir con candidates_map.py.
# regla A->B (network.py): donde la ruta pasa de una vía a otra en un cruce de OSM, muñón de la que sigue o curva
# fundida según el giro; forzar por sitio con TRANSITIONS = [dict(at=(x, y) UTM, mode="stub"|"merge"|"none")]
TRANSITION_AUTO = True
# rotondas grandes (radio >= ROUNDABOUT_MIN_R) enteras en la red: no se funden con los cruces cercanos
KEEP_ROUNDABOUTS = True
INCLUDE = {}
# vías sin código por id de OSM (nombre -> ids de way) y calles de pueblo que enlazan una vía con la principal
WAY_INCLUDE = {}
# ids de way que no entran (p. ej. un sentido de un tramo desdoblado, para quedarse con una sola calzada)
WAY_EXCLUDE = set()
# vías que se cortan antes del borde: ref -> x local máxima
X_CUT = {}
# caja en m locales a la que se recorta una vía: ref -> dict(x0=, x1=, y0=, y1=) (claves opcionales)
CUT = {}

# limpieza de la red (network.py): cruces en triángulo de OSM -> un nudo (m), ramales sin salida de las vías de
# WAY_INCLUDE, y restos tras un recorte CUT
TRIANGLE_MAX = 100.0
PRUNE_WAY_SPURS = True
PRUNE_CUT_STUBS = True

# ------------------------------------------------------------------------------ marcas viales (markings.py)
# (líneas de borde, línea central) por vía, mirando la ortofoto; vías no listadas: (True, True)
MARKINGS = {}
EDGE_RANGES = {}       # ref -> [(s desde, s hasta)] con líneas de borde solo en esos tramos
CENTER_RANGES = {}     # ref -> [((x, y), (x, y))] UTM: línea central solo entre esos puntos

# ------------------------------------------------------------------------------ IA y salidas (layouts.py)
# bucle de la línea de IA: [(vía, cruce de entrada UTM, cruce de salida UTM), ...] cerrado.
# Mapa lineal: ida y vuelta por el tramo, [(vía, A, B), (vía, B, A)] con A y B los puntos de SEGMENT (la IA da la
# media vuelta en las explanadas de los extremos)
LOOP = []
# salidas: id -> dict(name, utm=centro del pueblo, road=vía de la travesía, toward=punto hacia el que miran, desc)
# con finish=(x, y) UTM la salida es un tramo cronometrado de A a B (puertas AC_AB_START / AC_AB_FINISH; utm = salida)
LAYOUTS = {}
DEFAULT_LAYOUT = ""    # id de la salida que va en la raíz de la pista

# ------------------------------------------------------------------------------ vegetación
# especie -> (modelo de Poly Haven en assets/sprites, tinte RGB, saturación, altura media m).
# Modelos (assets/sprites): Poly Haven searsia_lucida, searsia_burchellii, island_tree_01, island_tree_02, tree_small_02,
# pine_tree_01, fir_tree_01, fir_sapling_medium, shrub_02; procedurales (tools/proc_trees.py) proc_encina, proc_melojo,
# proc_castano, proc_haya, proc_chopo, proc_chopo_lombardo, proc_fresno, proc_olivo, proc_alerce, proc_mata.
# Un 5.º elemento opcional (dict) cambia TREE_VARIATION para esa especie.
TREE_SPECIES = {
    "encina":  ("searsia_lucida", (0.78, 0.86, 0.70), 0.85, 7.0),
    "quejigo": ("island_tree_01", (1.25, 0.95, 0.55), 1.10, 10.0),
    "pino":    ("pine_tree_01",   (0.95, 1.00, 0.92), 1.00, 13.0),
    "chopo":   ("island_tree_02", (1.40, 1.25, 0.50), 1.10, 16.0),
}


def tree_weights(z, umbria, smoothstep):
    """Peso de cada especie según altitud z (m) y umbría (0 solana .. 1 ladera al norte). Ajustar a la zona."""
    lowz = smoothstep((600 - z) / 60)
    return {
        "chopo":   lowz * 0.9,
        "encina":  1.0 - umbria * 0.6,
        "quejigo": 0.6 + umbria * 0.4,
        "pino":    (1 - lowz) * 0.5,
    }


# variación por ejemplar (trees.py): tonos, las dos vistas del modelo, copa vista desde arriba, ancho y espejo.
# None = un solo tono por sprite (el aspecto de los primeros mapas).
TREE_VARIATION = dict()
# sombra de los árboles horneada en la textura del terreno (trees.py, después de terrain_tex.py); None = sin sombra
TREE_SHADOW = dict(strength=0.35, size=0.8)
# estilo de las casas (building_styles.py): castellano, riojano, sierra, mediterraneo, alpino, o dict(base=..., ...)
# para cambiar acabados, colores o tipos; None = las 5 texturas de los primeros mapas
BUILDING_STYLE = "castellano"

# viñedo (vineyards.py): None = sin viñedo; o dict(max_z=cota máxima, south_of=[(x, y) UTM...] o None)
VINEYARDS = None

# ------------------------------------------------------------------------------ carteles de región (region_signs.py)
# Con REGION_SIGNS vacío se ponen solos en cada cruce de límite de país / comunidad / provincia (catálogo común
# region_signs.CATALOG; límites de OSM en data/osm/boundaries.json). A mano: paneles propios (comarca...) en
# REGION_PANELS, con imágenes en maps/<id>/signs/, y su colocación en REGION_SIGNS.
REGION_PANELS = {}
REGION_SIGNS = []      # dict(road, at=(x, y) UTM del límite, toward=(x, y) UTM, panel, after=m tras el límite)

# ------------------------------------------------------------------------------ carteles de dirección (direction_signs.py)
# Poblaciones importantes que salen en los carteles además del pueblo siguiente, en la rama que es el camino más
# corto hacia ellas (capital, puertos, cabeceras). Se eligen con el usuario tras network.py
# (`python tools/direction_signs.py --candidates`); vacía si todos los pueblos son parecidos.
DIRECTION_TOWNS = []
# Carteles de puerto (pass_signs.py): automáticos en los puertos de OSM que son la cima de una vía; ajustes:
# PASS_SIGNS = dict(climb=100, add=[dict(at=(x, y), name="Puerto de X", ele=1234)], remove=[(x, y)]) o None.

# ------------------------------------------------------------------------------ mapas para el usuario
PASSES = {}            # vía -> nombre del puerto (mapa de referencia)
CANDIDATES = dict(proposed={}, skip=set())   # candidates_map.py: ref -> (etiqueta, color); refs a ignorar
