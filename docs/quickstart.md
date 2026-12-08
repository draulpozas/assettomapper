# Quickstart: the test map in two minutes

`maps/banco_pruebas/` is an invented 2 × 2 km map. It is flat, with a 35 m hill, three roads, one village with every
building type, and stands of 12 tree species. `tools/synth_map.py` generates all its data (elevation, orthophoto,
OSM), so nothing is downloaded. It is the map for checking that the installation works and for testing changes to
the code.

## Build it

From the root of the repository (after [install.md](install.md)):

```powershell
powershell -ExecutionPolicy Bypass -File maps\banco_pruebas\chain.ps1
```

The chain runs these steps, all with `--map banco_pruebas`:

| Step | Script | What it does |
|---|---|---|
| `synth` | `tools\synth_map.py` | invents the elevation model, orthophoto blocks, roads and buildings in `maps\banco_pruebas\data\` |
| `network` | `tools\network.py` | road network → `maps\banco_pruebas\network.json` and `out\network.png` |
| `terrain` | `tools\terrain_tex.py` | terrain textures from the orthophoto |
| `trees` | `tools\trees.py` | tree positions and the sprite atlas |
| `build` | `tools\build_track.py --install` | meshes, KN5 files, layouts; copies the track into AC |

It takes about 2 minutes; trees are the longest step. It prints `=== <step> <time>` before each step and
`=== end <time>` at the end. If a step fails it prints `FAILED in <step>` and stops. Fix the cause and resume from
that step:

```powershell
powershell -ExecutionPolicy Bypass -File maps\banco_pruebas\chain.ps1 build
```

The chain always works on `banco_pruebas`, whatever the active map is. A good build log contains these lines (see
[pipeline.md](pipeline.md#build-log-lines-to-read-every-time)). A few road points with terrain above at 1–2 cm are
fine:

```
validation: road points with terrain above: 1; minimum clearance 0.02 m
carriageway kinks: none > 0.08 m (2nd diff. every 2 m)
vertex data: OK
installed in <ac_root>\content\tracks\banco_pruebas
```

## Drive it

Open Content Manager → Drive → choose the track **Banco de pruebas**. It has two layouts:

- **Banco de pruebas · Villaprueba**, in the village. This is the default layout, so it sits at the root of the
  track folder.
- **Banco de pruebas · La Loma**, on the hill.

The texts are in Spanish because they come from the test map's config. Practice mode with any car works. The map has no AI line, so
races against the AI are not available.

## Look at it without AC (optional, needs Blender)

```powershell
.venv\Scripts\python.exe tools\kn5_preview.py --map banco_pruebas --tag before
```

This renders the cameras of `PREVIEW_VIEWS` in the config into `maps\banco_pruebas\out\preview\`. Change something,
rebuild, and render again with `--tag after` to compare. This is the normal way to test a visual change to the code.

## What next

- A map of a real place: [new-map.md](new-map.md).
- What each option of `config.py` does: [config-reference.md](config-reference.md). `maps/banco_pruebas/config.py`
  is a small, complete example.
