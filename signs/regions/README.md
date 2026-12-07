# Region signs catalogue

Panels for the automatic region signs (`tools/region_signs.py`, `REGION_AUTO`): one sign where a road crosses the
border of a country (ISO 3166-1, e.g. `IT`), a region (OSM `admin_level=4`, ISO 3166-2, e.g. `ES-CL`) or a
province (`admin_level=6`, e.g. `ES-AV`). The code is the `ISO3166-2` / `ISO3166-1` tag of the OSM boundary.

## Files

- `<code>.json`: the panel of that code.
- Images (coats of arms, illustrations) referenced by the JSON, here or in the map's own folder.
- `ATTRIBUTION.txt`: source and licence of every image in this folder.

A map can add or replace entries without touching the code: put `<code>.json` and its images in `maps/<id>/signs/`.
A file there wins over the one here with the same name. If an image is missing in both places, that sign is left
out and the build log says so (`no sign for lack of a coat of arms`); a code with no JSON is listed in the log too.

## JSON format

A green row (coat of arms + two lines of text), joined with the province row below it when both change:

```json
{
  "row": {"shield": "escudo_avila.png", "top": "PROVINCIA DE", "bottom": "ÁVILA", "big_bottom": true}
}
```
`shield` defaults to `<code>.png`; `big_bottom: true` writes the second line large and the shield without a white
background.

A complete panel that goes alone (`style`: `red`, `brown`, `green`, `eu` = EU stars, `ch` = Swiss flag; `size` in m):

```json
{
  "style": "eu",
  "size": [1.5, 1.2],
  "title": "ITALIA"
}
```
Optional keys: `shield` (image), `subtitle`.

## Licences

Coats of arms are official insignia: besides copyright, their use may be restricted by law. Only add images whose
licence allows redistribution (public domain or a free licence), and record them in `ATTRIBUTION.txt`.
