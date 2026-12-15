"""Procedural trees and shrubs (CC0 by construction: the shapes come from this code and the photos are CC0).

Usage:  .venv\\Scripts\\python.exe tools\\proc_trees.py [species ...] [--variants 2] [--forms open,old] [--no-render]
           ... --quick: only a small view 0 of each variant, in assets/procedural/<species>/quick (while making a model)
Generates assets/procedural/<species>/v<k>.npz (trunk and branches, leaf cards) and their textures, builds
assets/procedural/<species>.blend in Blender (tools/blender_proc_trees.py) and renders its sprites into assets/sprites
(tools/blender_sprites.py) like the Poly Haven models: in TREE_SPECIES they are used by name (e.g. "proc_chopo").

The trees (tools/tree_grow.py) have a crown made of masses of foliage with gaps, and each species comes out in several
forms: open (alone), forest (tall clean trunk), edge (leaves down to the ground), young and old. Palms, shrubs and the
clumps of the edge of a wood (proc_borde_*) are "open" (and young, some palms). Leaves and barks are photos
(assets/foliage, tools/fetch_assets.py --foliage); needles, palm leaves and the bark of the birch are drawn. The sprite's
JSON says the form, the trunk and the profile of each variant (see finish_sprites()); the deciduous ones also have views
without leaves. assets/ can be a copy: nothing else is written.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import tree_grow

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "procedural"
FOLIAGE = ROOT / "assets" / "foliage"
SPRITES = ROOT / "assets" / "sprites"
RENDER_H, SPRITE_H = 1024, 640                  # px: the sprites are rendered at the first height and kept at the second
_SETTINGS = ROOT / "settings.json"              # "blender": Blender 4.2 executable (see settings.example.json)
BLENDER = (json.loads(_SETTINGS.read_text(encoding="utf-8")) if _SETTINGS.exists() else {}).get(
    "blender", r"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe")

# Species. Every one has "forms" (what each one changes over "common"; the parameters are those of tree_grow.FORM, or PALM),
# a leaf texture and one or two barks (photos of assets/foliage with their mean colour moved to rgb):
#   leaf      one dict, or a list of four for the four twigs of the texture (see sprig_texture())
#   bark_top  a second bark: z = fractions of H where it starts and where it is the only one (a form can have its own,
#             "bark_z"), or thin = (r0, r1): on the branches thinner than r1, the only one under r0 (m)
#   tones     how much the green changes from one variant to the next (1 = TONES)
#   deciduous there is also a view without leaves; shrub = no trunk to collide with
# and in a form, n = variants (default 1) and each = what changes from one variant to the next.
_BROAD = dict(env="dome", gnarl=0.28, lean=0.04, size=0.42, flat=0.75, s=0.33, up=0.13, clumps=8, clump_r=0.42)
_PINE = dict(env="oval", gnarl=0.2, lean=0.015, size=0.40, flat=0.40, s=0.34, up=0.10, sprig=True, leafy=2, lead=0.95, clumps=9,
             clump_r=0.34, fill=1.2)
_SHRUB = dict(env="dome", gnarl=0.3, lean=0.1, flat=0.8, s=0.10, up=0.25, stems=5, spread=0.22, lead=0.5, hb=0.02, low=0.45, R=0.7,
              masses=24, mass_r=0.36, r0=0.016, tip=0.003, angle=45, size=0.20, cards=7000, clumps=6, bark_size=0.5)
_PINE_BARK = "pine_bark/pine_bark_diff_1k.jpg"
_OAK_BARK = "Bark001/Bark001_1K-JPG_Color.jpg"
_SMOOTH_BARK = "Bark007/Bark007_1K-JPG_Color.jpg"
_WILLOW_BARK = "bark_willow_02/bark_willow_02_diff_1k.jpg"
_FIBROUS_BARK = "chinese_cedar_bark/chinese_cedar_bark_diff_1k.jpg"
_HAZEL = dict(photo=("LeafSet014", "2K"), rgb=(0.385, 0.465, 0.22), var=0.15, n=44, length=0.21)
_BRAMBLE = dict(photo=("LeafSet001", "2K"), rgb=(0.27, 0.37, 0.15), var=0.17, n=70, length=0.15)
_HEATH = dict(needles=0.045, rgb=(0.33, 0.38, 0.22), var=0.2, shoots=12, n=900, upright=True)
_LENTISK = dict(photo=("LeafSet013", "2K"), rgb=(0.30, 0.38, 0.17), var=0.16, n=95, length=0.12, wide=1.3)
_WILLOW = dict(photo=("LeafSet013", "2K"), rgb=(0.43, 0.50, 0.29), var=0.14, n=80, length=0.19, wide=0.8)
_TAMARISK = dict(needles=0.032, rgb=(0.46, 0.515, 0.37), var=0.15, shoots=14, n=800)

SPECIES = {
    # ---------------------------------------------------------------- pines
    "proc_pino_silvestre": dict(  # Pinus sylvestris (Scots pine): straight, bare, orange in the upper half, small crown
        leaf=dict(needles=0.13, rgb=(0.45, 0.515, 0.305), var=0.18, tufts=14, n=75),
        bark=dict(photo=_PINE_BARK, rgb=(0.34, 0.27, 0.22)),
        bark_top=dict(photo="japanese_zelkova_bark/japanese_zelkova_bark_diff_1k.jpg", rgb=(0.66, 0.37, 0.18), z=(0.30, 0.50)),
        common=dict(env="oval", gnarl=0.20, lean=0.012, size=0.38, flat=0.36, s=0.32, up=0.10, sprig=True, leafy=2, lead=0.96,
                    clumps=10, clump_r=0.32, fill=1.3, n=2),
        forms=dict(
            open=dict(H=18, dh=1.5, hb=0.36, R=0.22, masses=26, mass_r=0.34, r0=0.21, angle=14, cards=12000, stubs=8),
            forest=dict(H=28, dh=2, hb=0.66, R=0.115, masses=19, mass_r=0.40, r0=0.21, angle=20, cards=9000, stubs=16),
            edge=dict(H=16, dh=1.5, hb=0.02, R=0.23, masses=44, mass_r=0.34, r0=0.18, angle=8, cards=21000, env="dome"),
            young=dict(H=7, dh=0.8, hb=0.05, R=0.26, masses=50, mass_r=0.32, env="cone", r0=0.07, angle=28, s=0.2,
                       size=0.28, cards=9500, lean=0.02, clumps=5, clump_r=0.42, flat=0.5, lead=0.92),
            old=dict(H=30, dh=2, hb=0.54, R=0.225, masses=20, mass_r=0.34, env="flat", r0=0.37, angle=16, gnarl=0.45,
                     lead=0.86, lean=0.03, cards=20000, stubs=14, flat=0.32))),
    "proc_pino_pinonero": dict(   # Pinus pinea (stone pine): a wide dome on a short thick trunk that opens into big limbs, hollow underneath
        leaf=dict(needles=0.15, rgb=(0.545, 0.61, 0.24), var=0.19, tufts=13, n=75),
        bark=dict(photo=_PINE_BARK, rgb=(0.46, 0.34, 0.26)),
        common=dict(_PINE, lead=0.5, flat=0.62, up=0.2, angle=42, gnarl=0.25, lean=0.04, clumps=9, clump_r=0.40),
        forms=dict(
            open=dict(H=11, dh=1.2, hb=0.34, R=0.60, env="umbrella", masses=34, mass_r=0.31, flat=0.72, shell=0.88, r0=0.30, cards=30000, lead=0.36,
                      angle=36, gnarl=0.35, clumps=8, clump_r=0.46, n=2),
            forest=dict(H=12, dh=1, hb=0.52, R=0.28, masses=14, mass_r=0.42, r0=0.18, lead=0.62, cards=11000, stubs=8),
            edge=dict(H=8, dh=0.8, hb=0.06, R=0.46, masses=30, mass_r=0.36, low=0.3, r0=0.18, cards=22000),
            young=dict(H=4, dh=0.4, hb=0.06, R=0.40, masses=18, mass_r=0.42, r0=0.07, s=0.18, size=0.30, cards=8000, low=0.2),
            old=dict(H=17, dh=1, hb=0.36, R=0.64, env="umbrella", masses=46, mass_r=0.26, flat=0.78, shell=0.88, r0=0.58, lead=0.36, angle=34,
                     gnarl=0.45, clumps=8, clump_r=0.46, cards=42000, n=2))),
    "proc_pino_resinero": dict(   # Pinus pinaster (maritime pine): dark cracked trunk, clean to the middle, open crown
        leaf=dict(needles=0.18, rgb=(0.38, 0.45, 0.23), var=0.17, tufts=11, n=80),
        bark=dict(photo=_PINE_BARK, rgb=(0.24, 0.185, 0.155)),
        common=dict(_PINE, gnarl=0.35, lean=0.035, flat=0.50, size=0.44, clump_r=0.36, clumps=8),
        forms=dict(
            open=dict(H=16, dh=1.5, hb=0.38, R=0.26, masses=17, mass_r=0.36, r0=0.22, angle=28, cards=12000, stubs=8,
                      lead=0.88, n=2),
            forest=dict(H=22, dh=1.5, hb=0.62, R=0.15, masses=13, mass_r=0.42, r0=0.20, angle=32, cards=8500, stubs=14, n=2),
            edge=dict(H=13, dh=1, hb=0.05, R=0.27, masses=36, mass_r=0.34, r0=0.17, angle=15, cards=19000, env="dome"),
            young=dict(H=6, dh=0.6, hb=0.05, R=0.27, masses=34, mass_r=0.34, env="cone", r0=0.07, angle=34, s=0.2, size=0.32,
                       cards=8500, clumps=5, clump_r=0.42, lead=0.9, gnarl=0.1, lean=0.008, taper=0.3),
            old=dict(H=23, dh=1.5, hb=0.55, R=0.26, masses=16, mass_r=0.32, env="flat", r0=0.36, angle=26, gnarl=0.6, lead=0.8,
                     lean=0.05, cards=15000, stubs=12))),
    "proc_pino_negro": dict(      # Pinus uncinata (mountain pine): narrow and dense, dark green
        leaf=dict(needles=0.11, rgb=(0.32, 0.41, 0.235), var=0.17, tufts=18, n=70),
        bark=dict(photo=_PINE_BARK, rgb=(0.31, 0.275, 0.25)),
        common=dict(_PINE, env="cone", flat=0.40, angle=12, clumps=6, clump_r=0.40, size=0.36),
        forms=dict(
            open=dict(H=12, dh=1.5, hb=0.10, R=0.185, masses=62, mass_r=0.34, r0=0.17, cards=17000, n=2),
            forest=dict(H=16, dh=1.5, hb=0.38, R=0.115, masses=42, mass_r=0.38, r0=0.16, cards=11500, stubs=12, n=2),
            edge=dict(H=11, dh=1, hb=0.01, R=0.20, masses=70, mass_r=0.33, r0=0.15, cards=20000, angle=6),
            young=dict(H=4.5, dh=0.5, hb=0.03, R=0.24, masses=34, mass_r=0.36, env="cone", r0=0.05, s=0.16, size=0.24,
                       cards=8000, angle=26, clumps=5, flat=0.55, lead=0.92),
            old=dict(H=14, dh=1, hb=0.20, R=0.22, masses=26, mass_r=0.36, env="oval", r0=0.30, gnarl=0.6, cards=14000, stubs=12,
                     lean=0.04, lead=0.9))),
    # ---------------------------------------------------------------- other conifers
    "proc_alerce": dict(          # Larix decidua (larch): narrow cone, level branches with hanging twigs, light green
        leaf=dict(needles=0.07, rgb=(0.45, 0.56, 0.26), var=0.14, shoots=9, n=420), deciduous=True,
        bark=dict(photo=_PINE_BARK, rgb=(0.40, 0.31, 0.26)),
        common=dict(_PINE, env="spire", flat=0.40, angle=2, rise=-0.35, up=-0.05, clumps=6, clump_r=0.42, size=0.40, leafy=3),
        forms=dict(
            open=dict(H=21, dh=2, hb=0.12, R=0.19, masses=46, mass_r=0.34, r0=0.26, cards=13000, n=2),
            forest=dict(H=26, dh=2, hb=0.42, R=0.115, masses=32, mass_r=0.40, r0=0.21, cards=9000, stubs=14),
            edge=dict(H=18, dh=1.5, hb=0.02, R=0.20, masses=56, mass_r=0.34, r0=0.21, cards=17000),
            young=dict(H=7, dh=0.6, hb=0.05, R=0.21, masses=34, mass_r=0.34, r0=0.06, s=0.2, size=0.28, cards=6500))),
    "proc_cipres": dict(          # Cupressus sempervirens (cypress): a dark green column down to the ground
        leaf=dict(needles=0.035, rgb=(0.28, 0.37, 0.22), var=0.18, shoots=14, n=1100, upright=True),
        bark=dict(photo=_FIBROUS_BARK, rgb=(0.38, 0.32, 0.27)),
        common=dict(env="spindle", gnarl=0.04, lean=0.006, size=0.40, flat=1.5, s=0.28, up=0.7, sprig=True, rise=1.5, leafy=3,
                    lead=0.94, taper=0.35, angle=70, clumps=7, clump_r=0.45),
        forms=dict(
            open=dict(H=12, dh=2, hb=0.02, R=0.08, masses=90, mass_r=0.50, r0=0.15, cards=17000, n=2),
            young=dict(H=5.5, dh=0.5, hb=0.02, R=0.095, masses=55, mass_r=0.5, r0=0.06, s=0.18, size=0.28, cards=8500))),
    # ---------------------------------------------------------------- oaks, beech, chestnut
    "proc_encina": dict(          # Quercus ilex (holm oak): crown wider than tall, in masses with gaps, thick dark trunk
        leaf=dict(photo=("LeafSet001", "2K"), rgb=(0.43, 0.475, 0.27), var=0.16, n=64, length=0.17), tones=1.5,
        bark=dict(photo=_OAK_BARK, rgb=(0.36, 0.335, 0.30)),
        common=dict(env="dome", gnarl=0.35, lean=0.06, size=0.42, flat=0.72, s=0.3, up=0.12, n=2),
        forms=dict(
            open=dict(H=8.5, dh=0.8, hb=0.17, R=0.62, masses=13, mass_r=0.40, lead=0.40, r0=0.30, angle=32, cards=26000),
            forest=dict(H=11, dh=1, hb=0.30, R=0.34, masses=14, mass_r=0.40, lead=0.7, r0=0.17, angle=50, cards=17000,
                        env="oval", stems=2, spread=0.09),
            edge=dict(H=7.5, dh=0.8, hb=0.10, R=0.52, masses=22, mass_r=0.40, low=0.33, lead=0.6, r0=0.18, stems=2,
                      spread=0.10, angle=35, cards=26000),
            young=dict(H=3.4, dh=0.4, hb=0.20, R=0.50, masses=11, mass_r=0.46, lead=0.5, r0=0.06, stems=2,
                       spread=0.12, angle=40, s=0.16, size=0.25, cards=8500, env="oval"),
            old=dict(H=13, dh=0.8, hb=0.20, R=0.68, masses=15, mass_r=0.33, flat=0.62, lead=0.30, r0=0.58, angle=28,
                     gnarl=0.6, s=0.4, cards=42000, size=0.45, clumps=8))),
    "proc_alcornoque": dict(      # Quercus suber (cork oak): twisted trunk that forks early, red where the cork was cut
        leaf=dict(photo=("LeafSet001", "2K"), rgb=(0.37, 0.44, 0.23), var=0.16, n=54, length=0.18),
        bark=dict(photo="metasequoia_bark/metasequoia_bark_diff_1k.jpg", rgb=(0.36, 0.21, 0.15)),
        bark_top=dict(photo="Bark004/Bark004_1K-JPG_Color.jpg", rgb=(0.47, 0.43, 0.38), z=(0.27, 0.285)),
        common=dict(_BROAD, gnarl=0.65, lean=0.10, flat=0.62),
        forms=dict(
            open=dict(H=10, dh=1, hb=0.30, R=0.50, masses=13, mass_r=0.36, lead=0.36, r0=0.30, angle=36, cards=19000, n=2),
            forest=dict(H=13, dh=1, hb=0.45, R=0.30, masses=12, mass_r=0.40, lead=0.6, r0=0.22, angle=48, cards=13000,
                        bark_z=(0.20, 0.215)),
            edge=dict(H=8.5, dh=0.8, hb=0.12, R=0.50, masses=20, mass_r=0.38, low=0.28, lead=0.5, r0=0.20, cards=22000,
                      bark_z=(-1, -0.5)),
            young=dict(H=4, dh=0.4, hb=0.28, R=0.40, masses=9, mass_r=0.46, lead=0.6, r0=0.07, s=0.17, size=0.27, cards=6000,
                       bark_z=(-1, -0.5)),
            old=dict(H=14, dh=1, hb=0.28, R=0.56, masses=14, mass_r=0.31, lead=0.28, r0=0.52, angle=32, s=0.4, cards=28000,
                     gnarl=0.9, bark_z=(0.22, 0.235)))),
    "proc_melojo": dict(          # Quercus pyrenaica, robur, faginea (oaks): broken crown of lobes, lobed leaves
        leaf=dict(photo=("LeafSet016", "2K"), rgb=(0.38, 0.45, 0.22), var=0.15, n=48, length=0.21), deciduous=True,
        bark=dict(photo=_OAK_BARK, rgb=(0.36, 0.335, 0.30)),
        common=dict(_BROAD, gnarl=0.45, lean=0.05, flat=0.68),
        forms=dict(
            open=dict(H=13, dh=1.5, hb=0.20, R=0.42, masses=17, mass_r=0.35, lead=0.5, r0=0.27, angle=32, cards=23000, n=2),
            forest=dict(H=17, dh=1.5, hb=0.45, R=0.19, masses=14, mass_r=0.42, lead=0.8, r0=0.17, angle=45, cards=13000,
                        env="oval", stubs=6, n=2),
            edge=dict(H=11, dh=1, hb=0.08, R=0.40, masses=26, mass_r=0.36, low=0.28, lead=0.6, r0=0.18, cards=25000),
            young=dict(H=5, dh=0.5, hb=0.16, R=0.32, masses=14, mass_r=0.42, lead=0.75, r0=0.06, s=0.2, size=0.30, cards=7500,
                       env="oval", angle=45),
            old=dict(H=19, dh=1.5, hb=0.20, R=0.50, masses=19, mass_r=0.30, lead=0.38, r0=0.60, angle=28, s=0.45, size=0.48,
                     cards=38000, gnarl=0.7))),
    "proc_castano": dict(         # Castanea sativa (sweet chestnut): broad and low alone; thin poles, several per foot, in a wood
        leaf=dict(photo=("LeafSet014", "2K"), rgb=(0.43, 0.51, 0.235), var=0.15, n=46, length=0.28, wide=0.55), deciduous=True,
        bark=dict(photo=_OAK_BARK, rgb=(0.40, 0.36, 0.31)),
        common=dict(_BROAD, flat=0.75, size=0.46),
        forms=dict(
            open=dict(H=13, dh=1.5, hb=0.14, R=0.48, masses=20, mass_r=0.36, lead=0.42, r0=0.42, angle=30, cards=26000, n=2),
            forest=dict(H=18, dh=2, hb=0.58, R=0.22, masses=14, mass_r=0.38, lead=0.82, r0=0.14, angle=52, cards=14000,
                        stubs=8, gnarl=0.15, n=2, each=[dict(stems=3, spread=0.085), dict(stems=1, R=0.17, masses=12)]),
            edge=dict(H=12, dh=1, hb=0.05, R=0.42, masses=28, mass_r=0.36, low=0.3, lead=0.6, r0=0.20, stems=2, spread=0.10,
                      cards=27000),
            young=dict(H=5.5, dh=0.5, hb=0.10, R=0.32, masses=20, mass_r=0.42, lead=0.75, r0=0.06, s=0.2, size=0.32, cards=7500,
                       stems=3, spread=0.12, angle=50, env="oval"),
            old=dict(H=16, dh=1, hb=0.20, R=0.54, masses=18, mass_r=0.31, lead=0.30, r0=0.85, angle=32, s=0.45, size=0.5,
                     cards=36000, gnarl=0.6))),
    "proc_haya": dict(            # Fagus sylvatica (beech): smooth grey trunk, rising limbs, dense crown in layers
        leaf=dict(photo=("LeafSet014", "2K"), rgb=(0.38, 0.465, 0.215), var=0.14, n=74, length=0.16), deciduous=True,
        bark=dict(photo=_SMOOTH_BARK, rgb=(0.52, 0.53, 0.50)),
        common=dict(_BROAD, gnarl=0.2, flat=0.55, angle=42, bark_size=1.6),
        forms=dict(
            open=dict(H=19, dh=2, hb=0.13, R=0.36, masses=26, mass_r=0.34, lead=0.6, r0=0.36, cards=30000, n=2),
            forest=dict(H=25, dh=2, hb=0.52, R=0.17, masses=18, mass_r=0.42, lead=0.82, r0=0.21, angle=52, cards=15000,
                        env="oval", n=2),
            edge=dict(H=16, dh=1.5, hb=0.03, R=0.33, masses=36, mass_r=0.34, low=0.25, lead=0.75, r0=0.24, angle=25, cards=32000),
            young=dict(H=6, dh=0.6, hb=0.06, R=0.28, masses=24, mass_r=0.38, lead=0.85, r0=0.06, s=0.2, size=0.30, cards=9000,
                       env="oval", angle=40),
            old=dict(H=25, dh=1.5, hb=0.20, R=0.42, masses=26, mass_r=0.29, lead=0.42, r0=0.68, angle=45, s=0.5, size=0.5,
                     cards=40000, gnarl=0.35))),
    # ---------------------------------------------------------------- river banks
    "proc_fresno": dict(          # Fraxinus angustifolia, excelsior (ash): tall lobes with gaps, branches from low down
        leaf=dict(photo=("LeafSet013", "2K"), rgb=(0.42, 0.49, 0.25), var=0.14, n=100, length=0.15), deciduous=True,
        bark=dict(photo=_WILLOW_BARK, rgb=(0.45, 0.43, 0.38)),
        common=dict(_BROAD, flat=0.95, env="oval", angle=52),
        forms=dict(
            open=dict(H=16, dh=2, hb=0.12, R=0.30, masses=19, mass_r=0.37, lead=0.55, r0=0.28, cards=21000, n=2),
            forest=dict(H=19, dh=1.5, hb=0.45, R=0.17, masses=12, mass_r=0.46, lead=0.75, r0=0.18, cards=11000),
            edge=dict(H=13, dh=1, hb=0.04, R=0.33, masses=26, mass_r=0.36, low=0.25, lead=0.6, r0=0.20, cards=23000),
            young=dict(H=5.5, dh=0.5, hb=0.15, R=0.24, masses=13, mass_r=0.46, lead=0.8, r0=0.05, s=0.2, size=0.30,
                       cards=5500))),
    "proc_chopo": dict(           # Populus nigra, x canadensis (poplar): tall, rising branches, light and loose crown
        leaf=dict(photo=("LeafSet023", "2K"), turn=90, rgb=(0.45, 0.53, 0.27), var=0.15, n=60, length=0.15), deciduous=True,
        bark=dict(photo=_OAK_BARK, rgb=(0.47, 0.45, 0.40)),
        common=dict(_BROAD, flat=1.15, env="oval", angle=62, gnarl=0.18, lean=0.025, up=0.3),
        forms=dict(
            open=dict(H=21, dh=2, hb=0.16, R=0.22, masses=24, mass_r=0.38, lead=0.8, r0=0.30, cards=20000, n=2),
            forest=dict(H=25, dh=1.5, hb=0.45, R=0.125, masses=16, mass_r=0.48, lead=0.88, r0=0.20, cards=11500, lean=0.012),
            edge=dict(H=16, dh=1.5, hb=0.03, R=0.25, masses=30, mass_r=0.38, low=0.2, lead=0.75, r0=0.20, cards=22000),
            young=dict(H=7, dh=0.7, hb=0.14, R=0.18, masses=16, mass_r=0.5, lead=0.88, r0=0.06, s=0.2, size=0.30,
                       cards=5500))),
    "proc_chopo_lombardo": dict(  # Populus nigra 'Italica' (Lombardy poplar): a narrow plume, almost vertical branches
        leaf=dict(photo=("LeafSet023", "2K"), turn=90, rgb=(0.40, 0.485, 0.235), var=0.15, n=60, length=0.15), deciduous=True,
        bark=dict(photo=_OAK_BARK, rgb=(0.43, 0.41, 0.36)),
        common=dict(_BROAD, env="spindle", flat=1.6, angle=76, gnarl=0.10, lean=0.01, up=0.6, lead=0.93),
        forms=dict(
            open=dict(H=23, dh=2.5, hb=0.02, R=0.09, masses=60, mass_r=0.46, r0=0.30, cards=20000, n=2),
            young=dict(H=9, dh=0.8, hb=0.05, R=0.10, masses=20, mass_r=0.55, r0=0.08, s=0.22, size=0.30, cards=7000))),
    "proc_aliso": dict(           # Alnus glutinosa (alder): dark, conical when young, often several stems
        leaf=dict(photo=("LeafSet014", "2K"), rgb=(0.31, 0.395, 0.20), var=0.14, n=58, length=0.18, wide=1.2), deciduous=True,
        bark=dict(photo="Bark006/Bark006_1K-JPG_Color.jpg", rgb=(0.34, 0.32, 0.29)),
        common=dict(_BROAD, flat=0.7, env="oval", angle=35),
        forms=dict(
            open=dict(H=13, dh=1.5, hb=0.12, R=0.27, masses=22, mass_r=0.38, lead=0.85, r0=0.17, cards=18000, stems=2,
                      spread=0.10, n=2),
            edge=dict(H=10, dh=1, hb=0.03, R=0.32, masses=28, mass_r=0.37, low=0.28, lead=0.8, r0=0.12, stems=3, spread=0.14,
                      cards=21000),
            young=dict(H=5, dh=0.5, hb=0.06, R=0.26, masses=18, mass_r=0.42, lead=0.88, r0=0.05, s=0.18, size=0.28, cards=6500,
                       env="cone"))),
    "proc_sauce": dict(           # Salix alba, atrocinerea (willow): several leaning stems, soft grey-green plumes
        leaf=_WILLOW, deciduous=True, bark=dict(photo=_WILLOW_BARK, rgb=(0.40, 0.36, 0.30)),
        common=dict(_BROAD, flat=0.95, angle=50, gnarl=0.4, sprig=True, rise=-0.1, size=0.46),
        forms=dict(
            open=dict(H=10, dh=1.5, hb=0.12, R=0.46, masses=20, mass_r=0.37, lead=0.45, r0=0.22, stems=2, spread=0.14,
                      cards=15000, n=2),
            edge=dict(H=6.5, dh=0.8, hb=0.04, R=0.56, masses=26, mass_r=0.36, low=0.35, lead=0.6, r0=0.08, stems=5, spread=0.3,
                      cards=16000, n=2),
            young=dict(H=3.5, dh=0.4, hb=0.05, R=0.45, masses=14, mass_r=0.44, low=0.2, lead=0.7, r0=0.035, stems=5, spread=0.3,
                       s=0.16, size=0.30, cards=5000))),
    "proc_taray": dict(           # Tamarix (tamarisk): tall shrub of feathery grey-green plumes
        leaf=_TAMARISK, deciduous=True, shrub=True, bark=dict(photo=_WILLOW_BARK, rgb=(0.31, 0.24, 0.20)),
        common=dict(_BROAD, flat=0.95, angle=52, gnarl=0.5, lean=0.14, sprig=True, rise=0.1, size=0.42, stems=5, spread=0.30,
                    s=0.22, r0=0.07),
        forms=dict(
            open=dict(H=4, dh=0.7, hb=0.08, R=0.58, masses=20, mass_r=0.36, low=0.3, lead=0.6, cards=9000, n=3))),
    # ---------------------------------------------------------------- other broadleaves
    "proc_abedul": dict(          # Betula (birch): thin white trunk, light crown of hanging twigs
        leaf=dict(photo=("LeafSet014", "2K"), rgb=(0.45, 0.53, 0.255), var=0.15, n=70, length=0.12), deciduous=True,
        bark=dict(draw="birch", rgb=(0.80, 0.79, 0.75)),
        bark_top=dict(photo=_SMOOTH_BARK, rgb=(0.24, 0.18, 0.15), thin=(0.018, 0.035)),
        common=dict(_BROAD, env="oval", flat=1.0, angle=55, gnarl=0.2, lean=0.03, sprig=True, rise=-0.9, leafy=4, size=0.40,
                    up=0.0),
        forms=dict(
            open=dict(H=13, dh=1.5, hb=0.18, R=0.21, masses=22, mass_r=0.38, lead=0.88, r0=0.14, cards=9500, n=2),
            forest=dict(H=16, dh=1, hb=0.45, R=0.125, masses=15, mass_r=0.46, lead=0.9, r0=0.11, cards=6000),
            edge=dict(H=10, dh=1, hb=0.05, R=0.26, masses=26, mass_r=0.38, low=0.2, lead=0.85, r0=0.09, stems=3, spread=0.13,
                      cards=11000),
            young=dict(H=5, dh=0.5, hb=0.12, R=0.21, masses=14, mass_r=0.44, lead=0.9, r0=0.035, s=0.18, size=0.28,
                       cards=4000))),
    "proc_avellano": dict(        # Corylus avellana (hazel): many stems from the foot, opening like a vase
        leaf=_HAZEL, deciduous=True, bark=dict(photo=_SMOOTH_BARK, rgb=(0.40, 0.35, 0.28)),
        common=dict(_BROAD, flat=0.75, angle=52, stems=8, spread=0.27, lead=0.72, lean=0.06, s=0.24, r0=0.06, size=0.36),
        forms=dict(
            open=dict(H=5, dh=0.6, hb=0.12, R=0.50, masses=28, mass_r=0.36, low=0.18, cards=14000, n=2),
            edge=dict(H=5, dh=0.5, hb=0.05, R=0.56, masses=34, mass_r=0.36, low=0.4, cards=17000))),
    "proc_eucalipto": dict(       # Eucalyptus globulus: tall and narrow, plumes with gaps, pale trunk, hanging leaves
        leaf=dict(photo=("LeafSet013", "2K"), rgb=(0.43, 0.49, 0.36), var=0.16, n=62, length=0.25, wide=0.75),
        bark=dict(photo="Bark009/Bark009_1K-JPG_Color.jpg", rgb=(0.60, 0.55, 0.47)),
        common=dict(_BROAD, env="oval", flat=1.35, angle=66, gnarl=0.25, lean=0.02, sprig=True, rise=-0.9, size=0.52, clumps=9,
                    clump_r=0.36, up=0.3, bark_size=2.0),
        forms=dict(
            open=dict(H=25, dh=3, hb=0.28, R=0.17, masses=22, mass_r=0.36, lead=0.88, r0=0.32, cards=12500, n=2),
            forest=dict(H=29, dh=2, hb=0.58, R=0.095, masses=14, mass_r=0.48, lead=0.93, r0=0.19, cards=7000, stubs=8, n=2),
            edge=dict(H=18, dh=2, hb=0.04, R=0.19, masses=32, mass_r=0.38, low=0.15, lead=0.88, r0=0.19, cards=16000),
            young=dict(H=8, dh=0.8, hb=0.08, R=0.18, masses=20, mass_r=0.44, lead=0.92, r0=0.055, s=0.22, size=0.36, cards=5000,
                       tone=(0.95, 1.06, 1.25)))),
    "proc_olivo": dict(           # Olea europaea (olive): several stems from a thick foot, wide and low, silver-grey
        leaf=dict(photo=("LeafSet013", "2K"), rgb=(0.52, 0.555, 0.44), var=0.17, n=120, length=0.13, wide=0.8),
        bark=dict(photo=_WILLOW_BARK, rgb=(0.42, 0.39, 0.34)),
        common=dict(_BROAD, flat=0.7, gnarl=0.7, lean=0.05, size=0.36, s=0.24, angle=38, sprig=True, rise=0.1),
        forms=dict(
            open=dict(H=4.8, dh=0.5, hb=0.22, R=0.60, masses=18, mass_r=0.35, low=0.22, lead=0.42, r0=0.21, stems=3, spread=0.20,
                      cards=12500, n=3, each=[{}, dict(stems=2, spread=0.22), dict(stems=1, r0=0.30, hb=0.28)]),
            young=dict(H=3, dh=0.3, hb=0.24, R=0.46, masses=12, mass_r=0.42, lead=0.5, r0=0.06, s=0.16, size=0.25, cards=4500))),
    # ---------------------------------------------------------------- palms
    "proc_palmera": dict(         # Phoenix dactylifera (date palm): tall thin trunk, grey-green arched leaves
        leaf=dict(frond="feather", rgb=(0.43, 0.475, 0.34), dry=(0.52, 0.42, 0.28), var=0.12, n=80, angle=48),
        bark=dict(photo="palm_tree_bark/palm_tree_bark_diff_1k.jpg", rgb=(0.44, 0.37, 0.30)),
        common=dict(kind="palm", r0=0.19, fronds=42, dry=10, L=3.7, W=1.0, up=82, down=-30, bend=68, bark_size=0.8),
        forms=dict(open=dict(H=14, dh=1.5, n=2), young=dict(H=6.5, dh=0.7))),
    "proc_palmera_canaria": dict( # Phoenix canariensis: thick trunk, very dense round crown
        leaf=dict(frond="feather", rgb=(0.34, 0.42, 0.235), dry=(0.50, 0.38, 0.23), var=0.12, n=100, angle=52),
        bark=dict(photo="palm_bark/palm_bark_diff_1k.jpg", rgb=(0.38, 0.31, 0.25)),
        common=dict(kind="palm", r0=0.36, crown=1.6, fronds=72, dry=12, L=4.2, W=1.0, up=86, down=-42, bend=62, lean=0.01),
        forms=dict(open=dict(H=10, dh=1, n=2), young=dict(H=5, dh=0.5, L=3.4, down=-5, bend=50, dry=6))),
    "proc_palmito": dict(         # Chamaerops humilis (dwarf fan palm): a low clump of fans
        leaf=dict(frond="fan", rgb=(0.37, 0.45, 0.28), dry=(0.55, 0.45, 0.30), var=0.12, n=26), shrub=True,
        bark=dict(photo="palm_bark/palm_bark_diff_1k.jpg", rgb=(0.30, 0.23, 0.17)),
        common=dict(kind="palm", stems=5, spread=0.35, r0=0.035, crown=1.4, fronds=17, dry=3, L=0.72, W=0.62, up=85, down=0,
                    bend=22, fold=8, lean=0.1),
        forms=dict(open=dict(H=1.2, dh=0.2, n=3))),
    # ---------------------------------------------------------------- shrubs
    "proc_mata": dict(            # Pistacia lentiscus, kermes oak, box: dense evergreen shrub, dark and glossy
        leaf=_LENTISK, shrub=True, bark=dict(photo=_SMOOTH_BARK, rgb=(0.33, 0.28, 0.23)),
        common=_SHRUB, forms=dict(open=dict(H=1.8, dh=0.4, n=3))),
    "proc_brezo": dict(           # heath (variants 0, 1) and rockrose (2, 3): upright, finer and browner
        leaf=[_HEATH, dict(_HEATH, rgb=(0.43, 0.34, 0.28)),
              dict(photo=("LeafSet013", "2K"), rgb=(0.36, 0.41, 0.23), var=0.16, n=60, length=0.15),
              dict(photo=("LeafSet013", "2K"), rgb=(0.40, 0.44, 0.25), var=0.16, n=50, length=0.17)],
        shrub=True, bark=dict(photo=_SMOOTH_BARK, rgb=(0.28, 0.20, 0.16)),
        common=dict(_SHRUB, up=0.6, flat=1.1, angle=60, sprig=True, rise=1.0, stems=8, spread=0.3, low=0.25, lead=0.65, cards=4500,
                    R=0.6),
        forms=dict(open=dict(H=1.4, dh=0.3, n=4, each=[dict(cells=(0, 0, 0, 1)), dict(cells=(0, 1)), dict(cells=(2, 3)),
                                                       dict(cells=(2, 3), H=1.7, cards=3600)]))),
    "proc_mata_seca": dict(       # dry scrub: straw, grey twigs and a little green
        leaf=[dict(needles=0.16, rgb=(0.64, 0.54, 0.34), var=0.14, shoots=9, n=170, upright=True),
              dict(needles=0.10, rgb=(0.55, 0.45, 0.29), var=0.16, shoots=9, n=170, upright=True),
              dict(photo=("LeafSet013", "2K"), rgb=(0.50, 0.43, 0.27), var=0.18, n=26, length=0.13),
              dict(needles=0.06, rgb=(0.44, 0.45, 0.27), var=0.16, shoots=10, n=300)],
        shrub=True, bark=dict(photo=_SMOOTH_BARK, rgb=(0.42, 0.36, 0.29)),
        common=dict(_SHRUB, up=0.5, angle=58, sprig=True, rise=0.9, stems=9, spread=0.35, lead=0.6, cards=3600, size=0.24),
        forms=dict(open=dict(H=0.9, dh=0.25, n=3))),
    # ---------------------------------------------------------------- edges of woods: wide clumps of shrubs and low branches
    "proc_borde_atlantico": dict( # hazel, bramble, heath and fern
        leaf=[_HAZEL, _BRAMBLE, _HEATH, dict(photo=("LeafSet013", "2K"), rgb=(0.42, 0.53, 0.19), var=0.12, n=130, length=0.11)],
        shrub=True, deciduous=True, bark=dict(photo=_SMOOTH_BARK, rgb=(0.35, 0.30, 0.24)),
        common=dict(_SHRUB, kind="clump", H=3.4, dh=0.4, W=6.4, D=2.6, n_plants=16, s=0.16, size=0.32, plants=[
            dict(w=4, H=1.0, R=0.42, cells=(0,), cards=6000, masses=16, stems=6, spread=0.3, r0=0.04),
            dict(w=4, H=0.5, R=0.8, cells=(1,), cards=4200, masses=14, evergreen=True, size=0.28),
            dict(w=2, H=0.6, R=0.5, cells=(2,), cards=3000, masses=12, sprig=True, rise=1.0, up=0.6, evergreen=True, size=0.26),
            dict(w=3, H=0.35, R=0.8, cells=(3,), cards=1500, masses=8, sprig=True, rise=0.5, size=0.36)]),
        forms=dict(open=dict(n=3))),
    "proc_borde_mediterraneo": dict(  # holm oak, lentisk, heath and some straw
        leaf=[dict(photo=("LeafSet001", "2K"), rgb=(0.40, 0.445, 0.25), var=0.16, n=64, length=0.17), _LENTISK, _HEATH,
              dict(needles=0.13, rgb=(0.60, 0.51, 0.32), var=0.14, shoots=9, n=170, upright=True)],
        shrub=True, bark=dict(photo=_SMOOTH_BARK, rgb=(0.33, 0.28, 0.23)),
        common=dict(_SHRUB, kind="clump", H=3, dh=0.4, W=6.4, D=2.6, n_plants=16, s=0.16, size=0.30, plants=[
            dict(w=3, H=1.0, R=0.48, cells=(0,), cards=6000, masses=16),
            dict(w=5, H=0.62, R=0.65, cells=(1,), cards=4500, masses=14, size=0.26),
            dict(w=3, H=0.65, R=0.5, cells=(2,), cards=3000, masses=12, sprig=True, rise=1.0, up=0.6, size=0.26),
            dict(w=2, H=0.3, R=0.8, cells=(3,), cards=1000, masses=8, sprig=True, rise=1.0, size=0.30)]),
        forms=dict(open=dict(n=3))),
    "proc_borde_ribera": dict(    # willow, tamarisk, bramble and reeds
        leaf=[_WILLOW, _TAMARISK, _BRAMBLE,
              dict(needles=0.30, rgb=(0.52, 0.56, 0.28), var=0.12, shoots=5, n=60, upright=True, thick=4)],
        shrub=True, deciduous=True, bark=dict(photo=_WILLOW_BARK, rgb=(0.36, 0.31, 0.25)),
        common=dict(_SHRUB, kind="clump", H=3.8, dh=0.4, W=6.6, D=2.8, n_plants=16, s=0.17, size=0.36, plants=[
            dict(w=5, H=1.0, R=0.45, cells=(0,), cards=4200, masses=16, sprig=True, rise=0.1, r0=0.04),
            dict(w=2, H=0.8, R=0.5, cells=(1,), cards=3200, masses=14, sprig=True, rise=0.2),
            dict(w=3, H=0.42, R=0.85, cells=(2,), cards=3600, masses=12, evergreen=True, size=0.28),
            dict(w=3, H=0.6, R=0.28, cells=(3,), cards=700, masses=9, sprig=True, rise=2.5, up=0.9, flat=1.6, stems=9, size=0.5,
                 evergreen=True)]),
        forms=dict(open=dict(n=3))),
    "proc_borde_pinar": dict(     # young pines, heath, bramble and dry grass
        leaf=[dict(needles=0.14, rgb=(0.45, 0.52, 0.28), var=0.17, tufts=13, n=75), _HEATH, _BRAMBLE,
              dict(needles=0.15, rgb=(0.60, 0.52, 0.32), var=0.14, shoots=9, n=170, upright=True)],
        shrub=True, bark=dict(photo=_PINE_BARK, rgb=(0.36, 0.28, 0.22)),
        common=dict(_SHRUB, kind="clump", H=3, dh=0.4, W=6.4, D=2.6, n_plants=16, s=0.16, size=0.30, plants=[
            dict(w=3, H=1.0, R=0.32, cells=(0,), cards=2500, masses=20, mass_r=0.36, sprig=True, rise=0.5, env="cone", stems=1,
                 lead=0.92, angle=25, low=0.1, r0=0.04, size=0.32, leafy=2, clumps=5),
            dict(w=5, H=0.5, R=0.6, cells=(1,), cards=3200, masses=13, sprig=True, rise=1.0, up=0.6, size=0.26),
            dict(w=3, H=0.35, R=0.9, cells=(2,), cards=3000, masses=12, size=0.26),
            dict(w=3, H=0.25, R=0.9, cells=(3,), cards=1000, masses=8, sprig=True, rise=1.0)]),
        forms=dict(open=dict(n=3))),
}

# tint of the leaves of each variant: neighbours of the same species are not the same green
TONES = ((1.0, 1.0, 1.0), (1.12, 1.07, 0.96), (0.90, 0.94, 0.94), (1.07, 1.0, 0.86), (0.96, 1.04, 1.04))


# ------------------------------------------------------------------------------ textures
def _photo(path, rgb):
    """RGB image (0..1) with its mean colour moved to rgb; the detail of the photo stays."""
    f = FOLIAGE / path
    if not f.exists():
        raise SystemExit(f"missing {f}: run tools/fetch_assets.py --foliage")
    a = np.asarray(Image.open(f).convert("RGB")).astype(np.float32) / 255
    return np.clip(a / a.mean((0, 1)) * np.array(rgb), 0, 1)


def _cutouts(lf):
    """The single leaves of an ambientCG LeafSet: RGBA images with the petiole down, recoloured to lf["rgb"]."""
    from scipy.ndimage import label, find_objects
    name, res = lf["photo"]
    stem = FOLIAGE / name / f"{name}_{res}-JPG_"
    if not Path(f"{stem}Color.jpg").exists():
        raise SystemExit(f"missing {stem}Color.jpg: run tools/fetch_assets.py --foliage")
    c = np.asarray(Image.open(f"{stem}Color.jpg").convert("RGB")).astype(np.float32) / 255
    o = np.asarray(Image.open(f"{stem}Opacity.jpg").convert("L")).astype(np.float32) / 255
    lab, n = label(o > 0.5)
    out = []
    for k, box in enumerate(find_objects(lab), 1):
        a = o[box] * (lab[box] == k)
        if (a > 0.5).sum() < 4000:
            continue
        rgb = c[box]
        lum = rgb.mean(-1, keepdims=True) / rgb[a > 0.5].mean()
        rgb = np.clip(np.array(lf["rgb"]) * (1 + 1.2 * (lum - 1)), 0, 1)                  # veins and shading of the photo
        im = Image.fromarray((np.dstack([rgb, a]) * 255).astype(np.uint8)).rotate(lf.get("turn", 0), expand=True)
        out.append(im.resize((max(4, int(im.width * lf.get("wide", 1))), im.height), Image.LANCZOS))
    return out


def _bark(bk, rng):
    """Image (0..1) of a bark: a photo, or the drawn one of the birch (white, with dark lenticels and scars)."""
    if "photo" in bk:
        return _photo(bk["photo"], bk["rgb"])
    from scipy.ndimage import gaussian_filter
    n = 512
    tone = gaussian_filter(rng.normal(0, 1, (n, n)), (3, 25), mode="wrap")
    a = np.array(bk["rgb"]) * (1 + 0.05 * tone / tone.std())[..., None]
    im = Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8)); dr = ImageDraw.Draw(im)
    for _ in range(170):
        x, y, w, h = rng.uniform(0, n), rng.uniform(0, n), rng.uniform(10, 70), rng.uniform(1, 5)
        dr.ellipse([x, y, x + w, y + h], fill=tuple(int(v) for v in rng.uniform(50, 105) * np.array([1, 0.93, 0.86])))
    for _ in range(9):
        x, y, w = rng.uniform(0, n), rng.uniform(0, n), rng.uniform(30, 90)
        dr.polygon([(x, y), (x + w / 2, y - w * 0.45), (x + w, y), (x + w / 2, y + w * 0.2)], fill=(52, 46, 42))
    return np.asarray(im.filter(ImageFilter.GaussianBlur(0.8))).astype(np.float32) / 255


def frond_texture(lf, rng, cell=1024):
    """2 x 2 palm leaves, from the stalk at the bottom of each cell up; the last one is dry. lf["frond"]: "feather" (a rib
    with leaflets at lf["angle"] degrees from it) or "fan" (a stalk and blades)."""
    img = Image.new("RGBA", (2 * cell, 2 * cell), (0, 0, 0, 0))
    n = lf["n"]
    for k in range(4):
        layer = Image.new("RGBA", (cell, cell), (0, 0, 0, 0)); dr = ImageDraw.Draw(layer)
        base = np.array(lf["rgb"] if k < 3 else lf["dry"])

        def blade(x, y, a, ln, w):
            """A pointed leaflet from (x, y) (px, y up), a = angle."""
            u, v = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
            p = np.array([x, y])
            q = [p - v * w * 0.4, p + u * ln * 0.45 - v * w, p + u * ln, p + u * ln * 0.45 + v * w, p + v * w * 0.4]
            c = np.clip(base * rng.uniform(1 - 2 * lf["var"], 1 + 2 * lf["var"]) * [1 + rng.normal(0, 0.06), 1, 1], 0, 1)
            dr.polygon([(t[0], cell - t[1]) for t in q], fill=tuple(int(255 * t) for t in c) + (255,))

        stalk = tuple(int(255 * t) for t in np.clip(base * [1.35, 1.2, 0.95], 0, 1)) + (255,)
        mid = cell / 2
        if lf["frond"] == "feather":
            for t in np.linspace(0.04, 0.985, n):
                ln = 0.66 * cell * min(1, 0.25 + 3.2 * t) * (1 - 0.93 * (max(t - 0.3, 0) / 0.7) ** 1.6)
                for sd in (-1, 1):
                    a = np.radians(90 - sd * (lf["angle"] * (1 - 0.45 * t) + rng.normal(0, 5)))
                    blade(mid, t * cell * 0.93, a, min(ln * rng.uniform(0.85, 1.05), 0.49 * cell / abs(np.cos(a))), cell / 95)
            dr.polygon([(mid - 11, cell), (mid + 11, cell), (mid + 2, 0.06 * cell), (mid - 2, 0.06 * cell)], fill=stalk)
        else:
            y0 = 0.42 * cell
            dr.line([(mid, cell), (mid, cell - y0)], fill=stalk, width=cell // 50)
            for a in np.linspace(-15, 195, n):
                far = 0.56 * cell * rng.uniform(0.88, 1.0) * (0.78 + 0.22 * np.sin(np.radians(max(min(a, 180), 0))))
                blade(mid, y0, np.radians(a + rng.normal(0, 2)), min(far, 0.49 * cell / max(abs(np.cos(np.radians(a))), 0.3)),
                      cell / 62)
        img.paste(layer, ((k % 2) * cell, (1 - k // 2) * cell))
    return img


def sprig_texture(lf, rng, cell=1024, bare=False):
    """2 x 2 different twigs, from the bottom of each cell up: leaves of a photo along a branched twig, or shoots of
    needles (lf["needles"]: their length, as a fraction of the card; upright: close to the twig; thick: times wider; tufts:
    that many round tufts of needles at the ends of bare shoots, as in pines; a full shoot looks like a leaf from afar). lf can
    be a list of four, one for each twig. bare: the same twigs without leaves, thicker (a thin twig is lost in a sprite)."""
    img = Image.new("RGBA", (2 * cell, 2 * cell), (0, 0, 0, 0))
    wood = (84, 70, 54, 255) if not bare else (104, 92, 78, 255)
    specs = lf if isinstance(lf, list) else [lf] * 4
    for k, lf in enumerate(specs):
        base = np.array(lf["rgb"])
        leaves = _cutouts(lf) if "photo" in lf and not bare else None
        layer = Image.new("RGBA", (cell, cell), (0, 0, 0, 0)); dr = ImageDraw.Draw(layer)
        at = lambda x, y: (cell * (0.5 + x), cell * (1 - y))                              # card units, y up
        # twigs: an axis and side shoots
        twigs = [((0, 0.02), np.pi / 2, 0.62)]
        ns = lf.get("shoots", 8)
        for j in range(ns):
            y = 0.06 + 0.56 * j / ns
            sd = 1 if j % 2 else -1
            twigs.append(((0, y), np.pi / 2 - sd * rng.uniform(0.6, 1.15), rng.uniform(0.28, 0.46) * (1.1 - 0.4 * y)))
        if lf.get("tufts") and not bare:
            twigs = [((0, 0.02), np.pi / 2, 0.70)]
            for j in range(lf["tufts"] - 1):
                y = 0.10 + 0.60 * j / (lf["tufts"] - 1)
                twigs.append(((0, y), np.pi / 2 - (1 if j % 2 else -1) * rng.uniform(0.35, 1.35), rng.uniform(0.12, 0.42) * (1.1 - 0.4 * y)))
        marks = []
        for (x, y), a, L in twigs:
            b = rng.normal(0, 0.35)
            t = np.linspace(0, 1, 12)
            th = a + b * t
            px = x + np.concatenate([[0], np.cumsum(np.cos(th[1:]) * L / 11)])
            py = y + np.concatenate([[0], np.cumsum(np.sin(th[1:]) * L / 11)])
            dr.line([at(u, v) for u, v in zip(px, py)], fill=wood, width=cell // (60 if bare else 170), joint="curve")
            marks.append((px, py, th, L))
        total = sum(m[3] for m in marks)
        if bare:
            for px, py, th, L in marks:                                # and twigs of the twigs
                for j in range(3, 12, 2):
                    a = th[j] + rng.choice([-1, 1]) * rng.uniform(0.4, 0.9)
                    ln = rng.uniform(0.07, 0.16)
                    dr.line([at(px[j], py[j]), at(px[j] + ln * np.cos(a), py[j] + ln * np.sin(a))], fill=wood, width=cell // 90)
        elif leaves:
            todo = []
            for px, py, th, L in marks:
                for _ in range(max(2, int(round(lf["n"] * L / total)))):
                    t = rng.uniform(0.12, 1) ** 0.8 * 11
                    todo.append((np.interp(t, range(12), px), np.interp(t, range(12), py), np.interp(t, range(12), th)))
            for i in rng.permutation(len(todo)):
                x, y, th = todo[i]
                a = th + rng.choice([-1, 1]) * rng.uniform(0.3, 1.2)
                lv = leaves[rng.integers(len(leaves))]
                h = max(8, int(lf["length"] * cell * rng.uniform(0.7, 1.15)))
                w = max(4, int(lv.width * h / lv.height * rng.uniform(0.6, 1.0)))          # foreshortened
                sh = rng.uniform(1 - 2 * lf["var"], 1 + 2 * lf["var"])
                q = np.asarray(lv.resize((w, h), Image.LANCZOS)).astype(np.float32)
                q[..., :3] = np.clip(q[..., :3] * sh * [1 + rng.normal(0, lf["var"] * 0.5), 1, 1], 0, 255)
                pad = Image.new("RGBA", (2 * h, 2 * h), (0, 0, 0, 0))                      # petiole at the centre
                pad.paste(Image.fromarray(q.astype(np.uint8)), (h - w // 2, 0))
                pad = pad.rotate(np.degrees(a) - 90, Image.BICUBIC)
                cx, cy = at(x, y)
                _stamp(layer, pad, cx - h, cy - h)
        elif lf.get("tufts"):
            for k2 in rng.permutation(len(marks)):
                px, py, th, L = marks[k2]
                light = rng.uniform(1 - lf["var"], 1 + lf["var"])
                todo = rng.uniform(0, 1, lf["n"])
                for q in np.sort(todo):                            # the inner ones first: dark heart, light ends
                    back = rng.uniform(0, 0.07)
                    x, y = px[-1] - back * np.cos(th[-1]), py[-1] - back * np.sin(th[-1])
                    a = th[-1] + rng.uniform(-1, 1) * 2.1
                    ln = lf["needles"] * rng.uniform(0.75, 1.1) * (1 - 0.25 * abs(a - th[-1]) / 2.1)
                    col = base * light * (0.55 + 0.75 * q) * [1 + rng.normal(0, 0.08), 1, 1 + rng.normal(0, 0.08)]
                    for u0, u1, m in ((0, 0.5, 0.75), (0.5, 1, 1.1)):
                        dr.line([at(x + u * ln * np.cos(a), y + u * ln * np.sin(a)) for u in (u0, u1)],
                                fill=tuple(int(255 * v) for v in np.clip(col * m, 0, 1)) + (255,), width=max(2, cell // 300))
        else:
            for px, py, th, L in marks:
                for _ in range(int(lf["n"] * L)):
                    t = rng.uniform(0.25, 1) * 11
                    x, y, a0 = (np.interp(t, range(12), v) for v in (px, py, th))
                    a = a0 + rng.choice([-1, 1]) * abs(rng.normal(*((0.25, 0.2) if lf.get("upright") else (0.55, 0.3))))
                    ln = lf["needles"] * rng.uniform(0.7, 1.1)
                    col = np.clip(base * rng.uniform(1 - 2 * lf["var"], 1 + 2 * lf["var"]) *
                                  [1 + rng.normal(0, 0.10), 1, 1 + rng.normal(0, 0.10)], 0, 1)
                    dr.line([at(x, y), at(x + ln * np.cos(a), y + ln * np.sin(a))],
                            fill=tuple(int(255 * v) for v in col) + (255,), width=int(max(2, cell // 260) * lf.get("thick", 1)))
        img.paste(layer, ((k % 2) * cell, (1 - k // 2) * cell))
    return img


def _stamp(layer, im, x, y):
    """Composites im on layer at (x, y), cutting what falls outside."""
    x, y = int(round(x)), int(round(y))
    x0, y0 = max(0, -x), max(0, -y)
    x1, y1 = min(im.width, layer.width - x), min(im.height, layer.height - y)
    if x1 > x0 and y1 > y0:
        layer.alpha_composite(im.crop((x0, y0, x1, y1)), (x + x0, y + y0))


# ------------------------------------------------------------------------------ species with forms
def generate(name, nvar=None, only=None):
    """assets/procedural/<name>/: textures and v<kk>.npz of every form, and forms.json with what the sprites' JSON says."""
    p = SPECIES[name]
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    for f in d.glob("v*.npz"):
        f.unlink()
    seed = sum(map(ord, name))
    for f in ("twig.png", "bark_top.png"):
        (d / f).unlink(missing_ok=True)
    texture = frond_texture if "frond" in p["leaf"] else sprig_texture
    texture(p["leaf"], np.random.default_rng(seed)).save(d / "leaf.png")
    if p.get("deciduous"):
        sprig_texture(p["leaf"], np.random.default_rng(seed), bare=True).save(d / "twig.png")
    for part, file in (("bark", "bark.png"), ("bark_top", "bark_top.png")):
        if part in p:
            a = _bark(p[part], np.random.default_rng(seed))
            Image.fromarray((a * 255).astype(np.uint8)).save(d / file)
    info = []
    for fi, (form, spec) in enumerate(p["forms"].items()):
        if only and form not in only:
            continue
        f0 = dict(p["common"], **spec)
        for k in range(nvar or f0.get("n", 1)):
            each = f0.get("each", [{}])
            f = dict(f0, **each[k % len(each)])
            tone = np.array(TONES[len(info) % len(TONES)])
            f["tone"] = np.array(f.get("tone", (1, 1, 1))) * (1 + (tone - 1) * p.get("tones", 1.0))
            t = tree_grow.grow(f, np.random.default_rng(seed + 1000 * fi + k))
            (bv, bf, buv), (lv, lf, luv, shade) = t["branches"], t["leaves"]
            top = np.zeros(len(bv))
            if "bark_top" in p:
                by = p["bark_top"]
                if "thin" in by:
                    top = np.clip((by["thin"][1] - t["radius"]) / (by["thin"][1] - by["thin"][0]), 0, 1)
                else:
                    z0, z1 = f.get("bark_z", by.get("z"))
                    top = np.clip((bv[:, 2] / t["H"] - z0) / (z1 - z0), 0, 1)
            np.savez_compressed(d / f"v{len(info):02d}.npz", bv=bv.astype(np.float32), bf=bf.astype(np.int32),
                                buv=buv.astype(np.float32), top=top.astype(np.float32), lv=lv.astype(np.float32),
                                lf=lf.astype(np.int32), luv=luv.astype(np.float32), shade=shade.astype(np.float32),
                                stays=t.get("stays", np.zeros(len(lv), bool)))
            info.append(dict(species=name, form=form, trunk=t["trunk"], shrub=bool(p.get("shrub")),
                             deciduous=bool(p.get("deciduous"))))
            print(f"{name} v{len(info) - 1} {form}: H {t['H']:.1f} m, {t['nodes']} nodes, {len(bf)} branch faces, "
                  f"{len(lf) // 2} leaf cards", flush=True)
    (d / "forms.json").write_text(json.dumps(info, indent=1))
    return d


def finish_sprites(name, src, dest, height=SPRITE_H):
    """From the renders in src to the sprites in dest: smaller, the masks in grey, and the JSON of the model with, for
    each variant, species, form, trunk (tools/trunks.py), shrub, foot (the foot of the trunk is at the centre of every
    image) and profile: half width of the crown (m) across views 0 and 90 at the heights z (m)."""
    info = json.loads((src / f"{name}.json").read_text())
    extra = json.loads((OUT / name / "forms.json").read_text())
    for f in dest.glob(f"{name}_*.png"):
        if f.stem[len(name) + 1:].split("_")[0].isdigit():
            f.unlink()
    for f in src.glob(f"{name}_*.png"):
        im = Image.open(f).convert("RGBA")
        h = height if "_top" not in f.stem else height * 3 // 5
        w = max(8, round(im.width * h / im.height))
        im = im.resize((w, h), Image.LANCZOS)
        if f.stem.endswith("_leaf"):                       # leaf = white, and white where there is nothing
            a = np.asarray(im).astype(np.float32) / 255
            im = Image.fromarray(((a[..., 0] * a[..., 3] + 1 - a[..., 3]) * 255).astype(np.uint8))
        im.save(dest / f.name, optimize=True)
    for k, (v, e) in enumerate(zip(info, extra)):
        v.update({q: e[q] for q in ("species", "form", "trunk")}, foot=True)
        if e["shrub"]:
            v["shrub"] = True
        z = np.linspace(0.025, 0.975, 20)
        prof = {"z": (z * v["height"]).round(2).tolist()}
        for ang, key in ((0, "x"), (90, "y")):
            a = np.asarray(Image.open(dest / f"{name}_{k}_{ang}.png"))[..., 3] > 127
            ys = np.flatnonzero(a.any(1))
            mpp = v["height"] / (ys[-1] - ys[0] + 1)
            out = []
            for c in z:
                band = a[max(ys[0], int(ys[-1] - (c + 0.025) * (ys[-1] - ys[0]))): int(ys[-1] - (c - 0.025) * (ys[-1] - ys[0])) + 1]
                xs = np.flatnonzero(band.any(0))
                out.append(round(float(np.abs(xs - (a.shape[1] - 1) / 2).max() * mpp), 2) if len(xs) else 0.0)
            prof[key] = out
        v["profile"] = prof
        v["res"] = list(Image.open(dest / f"{name}_{k}_0.png").size)
    (dest / f"{name}.json").write_text(json.dumps(info, indent=1))


# ------------------------------------------------------------------------------ main
def main():
    nvar = int(sys.argv[sys.argv.index("--variants") + 1]) if "--variants" in sys.argv else None
    only = sys.argv[sys.argv.index("--forms") + 1].split(",") if "--forms" in sys.argv else None
    names = [a for k, a in enumerate(sys.argv) if k and not a.startswith("--") and sys.argv[k - 1] not in ("--variants", "--forms")]
    wrong = [a for a in names if a not in SPECIES]
    if wrong:
        raise SystemExit(f"unknown species: {', '.join(wrong)}. There are: {', '.join(SPECIES)}")
    for nm in names or SPECIES:
        d = generate(nm, nvar, only)
        if "--no-render" in sys.argv:
            continue
        blend = OUT / f"{nm}.blend"
        blend.unlink(missing_ok=True)
        r = subprocess.run([BLENDER, "-b", "--factory-startup", "-P", str(ROOT / "tools" / "blender_proc_trees.py"), "--",
                            str(d), str(blend), nm], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if not blend.exists():
            print(r.stdout[-2000:], r.stderr[-2000:]); raise SystemExit("Blender did not build " + nm)
        if "--quick" in sys.argv:
            q = OUT / nm / "quick"
            q.mkdir(exist_ok=True)
            for f in q.glob("*"):
                f.unlink()
            subprocess.run([BLENDER, "-b", "-P", str(ROOT / "tools" / "blender_sprites.py"), "--", str(blend),
                            str(q / nm), "480", "--quick"], capture_output=True)
            continue
        with tempfile.TemporaryDirectory(prefix="sprites_") as tmp:
            for extra in ([], ["--leaf-mask"]):
                r = subprocess.run([BLENDER, "-b", "-P", str(ROOT / "tools" / "blender_sprites.py"), "--",
                                    str(blend), str(Path(tmp) / nm), str(RENDER_H), *extra],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace")
                ok = [ln for ln in r.stdout.splitlines() if ln.startswith(("SPRITE_OK", "GPU"))]
                print("\n".join(ok) or (r.stdout[-2000:] + r.stderr[-2000:]), flush=True)
            finish_sprites(nm, Path(tmp), SPRITES)


if __name__ == "__main__":
    main()
