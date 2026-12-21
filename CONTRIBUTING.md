# Contributing

Issues and pull requests are welcome: bugs, data sources for more regions, sign styles of more countries, fixes to
the docs. For a large change, open an issue first to agree on the approach.

By contributing, you agree that your contribution is licensed under the GPL-3.0-or-later, like the rest of the code
(see [LICENSE](LICENSE)). Assets and data files need a licence that allows redistribution, recorded in
[docs/licensing.md](docs/licensing.md); never add coats of arms, fonts or photos without a free licence.

## Rules

[AGENTS.md](AGENTS.md) has the full list; it applies to people too. In short:

- Code, comments, logs and docs are in English. Sign texts follow the country of the sign.
- Anything specific to one map goes into that map's `config.py`, never into `tools/`. A new optional option is read
  with a default (`getattr(M.C, "NAME", default)`) and documented in [docs/config-reference.md](docs/config-reference.md).
- Paths come from `tools/mapcfg.py`; positions in configs are UTM coordinates, never OSM node ids.
- Renaming an option or an output keeps the old name working for one version, with a note in the log
  (`mapcfg.RENAMED`), and teaches `tools/migrate_config.py` the new name.
- When `docs/` changes, regenerate `docs/llms-full.txt`:
  `.venv\Scripts\python.exe tools\build_llms_txt.py`.

## How to test a change

1. **Fast checks, no build.** These are what the CI runs:
   ```powershell
   .venv\Scripts\python.exe tools\synth_map.py --map testbed
   .venv\Scripts\python.exe tools\network.py --map testbed
   .venv\Scripts\python.exe tools\build_track.py --check --map testbed
   .venv\Scripts\python.exe tools\selftest_countries.py
   .venv\Scripts\python.exe tools\build_llms_txt.py --check
   ```
   For the GUI, also `tools\gui\selftest.py`, `selftest_roads.py`, `selftest_veg.py` and `selftest_starts.py`.
   For changes to the water, `tools\selftest_water.py` (10 seconds) checks `water.py` on an invented river with a bridge.
   For changes to the grade lines, `tools\selftest_profiles.py` (15 seconds) compares them with a reference solver.
   For changes to the direction signs, `tools\selftest_signs.py` (1 minute) draws them on invented roads and checks that
   no arrows merge and nothing covers a name.
   For changes to what depends on the country, `tools\selftest_countries.py` (under a minute) checks the region signs and the
   signs of each country on an invented map. Its `--snapshot <folder>` and `--compare <folder>` tell whether a change alters
   the drawing of any sign.
2. **The test map** (about two minutes; installs into AC, replacing `content\tracks\testbed`):
   `powershell -ExecutionPolicy Bypass -File maps\testbed\chain.ps1`. Drive it, and read the validation lines
   of the log ([docs/pipeline.md](docs/pipeline.md#build-log-lines-to-read-every-time)).
3. **Before and after.** For a change that should not alter the result (a refactor, a rename), compare the outputs
   of the test map built with and without it: `network.json`, the log of `build_track.py --check` (profiles and
   junction report) and the previews. With Blender, `tools\kn5_preview.py --map testbed --tag before`, then
   `--tag after`, gives pictures to compare pixel by pixel. For a change that should alter the result, say in the
   pull request what changes and show it.
4. **Roads, junctions, terrain and signs**: make a small test map of your own, with invented roads on real terrain
   (`SYNTH_ROADS`, see [docs/config-reference.md](docs/config-reference.md)), and use the review tools on the build
   (`junction_views.py --check`, `struct_views.py`, `sign_views.py`).
5. **A real map**, if the change needs one: a small window (a few km) is enough, and says in the pull request which
   place and data sources you used.

## Pull requests

- One topic per pull request, with a short description of what changes and how you tested it.
- The CI must pass.
- Update `CHANGELOG.md` under `[Unreleased]`.
