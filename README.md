# borivali-3d

Borivali, Mumbai in 3D: every OpenStreetMap building, road and railway in a 2 by 2.2 mile box, raised to its height in the browser with three.js. The box runs from Kandivali West to Dahisar (3.2 by 3.6 km) and includes the Western Railway and the Metro Line 2 and 7 viaducts.

## Run it

```bash
cd borivali-3d && python3 -m http.server 8499 --bind 127.0.0.1
```

Then open http://localhost:8499. Opening `index.html` straight from disk works too. three.js loads from cdn.jsdelivr.net, so the page needs a connection.

## What's on the page

- Drag to move, shift-drag or right-drag to turn and tilt, scroll to zoom.
- Click a building for its card (height, floors, footprint, OSM tags, link to OSM); double-click to fly to it.
- Search named buildings and roads (societies, schools, Pawar Public School, Oberoi Sky City, Link Road, Line 7).
- Roads lie flat on the ground; flyovers and metro viaducts stand on pillars. Hover a road for its name, or switch roads off.
- Colour by height, by building type, or by where the height came from.
- Height scale stretches every building up to 4 times, for reading the skyline.

## Data

Together, the three files in `data/` cover the box south 19.2120, west 72.8347, north 19.2446, east 72.8653, taken 2026-12-14:

- `borivali-buildings.geojson`: the Overpass Turbo export of buildings for the first box, which stopped at 19.2154.
- `south-strip-buildings.osm.json`: buildings from 19.2120 to 19.2154, fetched from the Overpass API to take in Pawar Public School (way/353149631), which sat 160 m south of the first box.
- `roads-railways.osm.json`: roads, railways and metro lines from the Overpass API, clipped to the box.

[`tools/build_data.py`](tools/build_data.py) reads them all (GeoJSON or raw Overpass JSON), keeps each building once, and writes `buildings.js` and `roads.js`: shapes in local metres from 72.8500 E, 19.2300 N.

```bash
python3 -I tools/build_data.py . data/borivali-buildings.geojson data/south-strip-buildings.osm.json data/roads-railways.osm.json
```

Heights, in order of preference:

| Source | Buildings | Rule |
| --- | --- | --- |
| OSM `height` tag | 424 | used as is |
| OSM `building:levels` | 182 | floors x 3.1 m |
| Estimate | 2,887 | from building type and footprint size, for example apartments get 3 to 12 floors depending on footprint, and the same building always gets the same estimate |

So about 83% of heights are estimates. Adding `height` or `building:levels` to buildings on openstreetmap.org and re-exporting makes the model more accurate.

Map data © OpenStreetMap contributors, available under the [ODbL](https://www.openstreetmap.org/copyright).
