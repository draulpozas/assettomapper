# Countries

One folder per country, named with its ISO 3166-1 code in capitals (`ES`, `IT`). Adding a folder needs no change in
the code.

```
countries/ES/
  entry.json          panel shown on entering the country
  regions/            panels of its regions and provinces (ES-CL.json, ES-AV.json) and their images
  ATTRIBUTION.txt     source and licence of every image of this folder
```

All of it is optional. Only `tools/countries.py` reads these folders.

## Region sign panels

The automatic region signs (`tools/region_signs.py`, `REGION_AUTO`) put one sign where a road crosses a region
(OSM `admin_level=4`, e.g. `ES-CL`) or province (`admin_level=6`, e.g. `ES-AV`) boundary. The code is the
`ISO3166-2` tag of the OSM boundary, and the country is its first two letters: a crossing into another country shows
`entry.json`. A boundary without that tag is not seen, so a country whose `admin_level=4` areas have no code gets no
country sign.

The code of `entry.json` is the name of its folder. The files of `regions/` are named `<code>.json`, with a code that
starts with that of the folder.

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

## Images and maps' own panels

An image named by a panel is looked for in `maps/<id>/signs/`, then in the folder of the panel's country (`regions/`
or the folder itself), then in those of the other countries. Put it in `regions/`.

A map can add or replace panels without touching the common ones: put `<code>.json` (the panel of a country is also
named by its code, `ES.json`) and its images in `maps/<id>/signs/`. A file there wins over the common one. If an
image is missing everywhere, that sign is left out and the build log says so (`no sign for lack of a coat of arms`);
a code without a panel is listed in the log too.

An update of AssettoMapper overwrites the files it ships, and leaves the ones you add. To change one of the shipped
panels or images for your maps, use `maps/<id>/signs/`.

## The former `signs/regions/`

The panels were in `signs/regions/`. For now it is still read for what AssettoMapper did not ship there: panels and
images of your own are used, and the build log says where to move them; a shipped one that you changed, or one whose
name is now in `countries/`, is not used, and the log says so.

## Licences

Coats of arms are official insignia: besides copyright, their use may be restricted by law. Only add images whose
licence allows redistribution (public domain or a free licence), and record them in `ATTRIBUTION.txt`.
