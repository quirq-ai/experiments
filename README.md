# Ghod Dod Road, Surat

A 3D model of a 2 by 2 mile box centred on Ghod Dod Road, Surat, in one HTML file. three.js loads from a CDN, and the map data is packed inside the page.

It started as `borivali-daylight` moved to Surat, and has since been made closer to the real place:

- **Play** builds the city: roads first, then buildings, roof tanks and trees in a wave from the centre.
- **Night** fades to dusk, then lights windows, street lights, red tower lights and 5 screens.
- **Tour** flies a 20-second path that comes down onto Ghod Dod Road.
- **Record** saves the tour as a video.
- **Search** finds any of 4,442 named places. The chips under it show or hide each kind.
- **Click** a pin for the place's details, or a building for its height, where that height comes from, and the places inside it.

## Open it

```bash
cd surat-ghod-dod && python3 -m http.server 8502
```

Then open http://localhost:8502/. Opening the file directly also works, but Record is more reliable when the page is served.

## What is real and what is drawn

Real, from data:

- **Outlines:** every building outline in place and shape.
- **Heights:** each building's height, though most come from a satellite average for the block rather than the building itself (see Heights).
- **Trees:** where each tree stands and how tall it is.
- **Places:** where each place is.
- **Roads:** their routes.

Drawn by the page to look like Surat, not measured:

- **Facades:** windows, balconies, shopfronts and glass. Plastered low-rise up to 3 floors, apartment blocks with balconies above that, glass fronts on offices and some towers.
- **Shopfronts:** shutters and sign boards on the ground floor of any building with a shop, bank, clinic or restaurant inside.
- **Rooftops:** parapets, black water tanks and stair rooms.
- **Street details:** lane paint and footpaths.
- **Colours:** wall colours vary building to building.

## The data

The box runs from 21.1605 N, 72.7907 E (south-west) to 21.1896 N, 72.8217 E (north-east). Ghod Dod Road crosses it east to west for 2.7 km. OpenStreetMap tags it "Ghod Dhod Road".

**Buildings: 11,906.**

- **OpenStreetMap: 1,830.** It maps only part of this area, mostly by the Tapi river.
- **Overture Maps (release 2026-11-18.0): 6,617** that OpenStreetMap lacks. Microsoft traced 4,309 and Google 2,308, from satellite images.
- **Google Open Buildings: 3,459 more.** Google's own file has many outlines that Overture leaves out. These are the ones Google rates at least 0.7 confidence, that overlap nothing already here, and that do not sit on a mapped road.
  - 2,649 rated below 0.7 were left out.
  - 687 that sat in the middle of a road were left out too, mostly false detections or misaligned with the road map.

Some blocks are still empty. The satellite height grid shows buildings in 60 of the 1,156 squares of 100 m that have almost no outline from any source. Most are south of the road, around City Light and Athwa. No open dataset has those outlines yet.

**Trees: 12,514.** From Meta and WRI's canopy height map (1.2 m squares, satellite images from 2018 to 2020). Each canopy top at least 4 m tall, and not on a building, becomes one tree at its measured height. 12 more that overhang the tour's street section are left out, so the camera never flies through leaves.

**Places: 4,442.**

- **OpenStreetMap: 215.**
- **Overture: the rest,** gathered from Meta, Microsoft, Foursquare and others.
- **Dropped:**
  - places Overture rates below 0.3 confidence: many are closed or duplicates, and some are people's names;
  - places with no category;
  - road and junction names.
- **Apartment blocks:** Overture files many as "historic sites". Here they become apartments, and a building takes its name from the apartment block inside it.
- **Duplicates:** a place with the same name within 80 m of one already kept is counted once.

| File | What it holds |
| --- | --- |
| `data/buildings.osm.json` | OpenStreetMap buildings (Overpass API) |
| `data/overture-buildings.geojson` | Overture outlines that OpenStreetMap lacks |
| `data/google-buildings.geojson` | Google Open Buildings outlines that neither has |
| `data/roads-railways.osm.json` | roads and railways (Overpass API) |
| `data/parks-water.osm.json` | parks, green areas, the Tapi river, canals (Overpass API) |
| `data/heights.json` | average building height across the box, a point every 25 m (GHSL) |
| `data/trees.json` | one entry per tree: place, height, crown radius |
| `data/pois.osm.json` | named places in OpenStreetMap (Overpass API) |
| `data/places-overture.json` | Overture places |

## Heights

In order:

1. The building's `height` tag: 3 buildings.
2. Its floor count times 3 m: 1,396 buildings.
3. Floors worked out from satellite data: 10,487 buildings.
4. A guess from its type: 20 buildings, where the satellite grid saw almost nothing built in 2018.

The satellite data is the EU's Global Human Settlement Layer (GHSL): the average height of the buildings in each 100 m square, for 2018. It was checked against the 59 squares where OpenStreetMap gives floor counts for at least 80% of the footprint area. There the grid reads high, about 1.4 times the mapped heights, mostly on low-rise blocks. So `tools/build.py` scales it by 0.71, recomputed each build.

Within a block, a building with a bigger footprint than its neighbours gets more floors and a smaller one fewer, so the block still averages out. Very small footprints are capped: under 20 m² 1 floor, under 40 m² 2, under 80 m² 4, under 150 m² 7, under 300 m² 12.

So a block's overall height is close to real, but a single building can be off by a few floors. The fit is loose: across those 59 squares the grid and the mapped heights correlate at only 0.37. Click a building to see where its height comes from.

## Night, Tour and Record

They work as in `borivali-daylight`, with these Surat changes:

- Up to 32,000 windows light up, twice Borivali's, because there are many more walls here.
- Red lights go only on towers of 10 floors and up, not on the tallest 3%.
- The tour heads east the whole way:
  1. It starts high above the west of the map and glides toward the centre.
  2. It drops onto Ghod Dod Road and follows it for 190 m, past Narmad Library and the towers by Pujara Eye Hospital. The camera stays at least 5.5 m from any wall.
  3. It rises for a wide view east along the road.
- Pins, labels and the details card hide while the tour plays.
- Record saves `surat-tour.mp4`, or `.webm` where MP4 isn't supported.

## Rebuilding the data

The tools need Python packages: `pip install duckdb shapely rasterio numpy`.

1. Fetch the OpenStreetMap files from the Overpass API for the box above. `data/pois.osm.json` is every element with a `name` and any of the tags amenity, shop, office, tourism, leisure, healthcare, craft, historic, building, public_transport, railway=station, place, landuse, club or sport, fetched with `out center tags`.
2. Fetch the Overture outlines, then keep the ones OpenStreetMap lacks:

   ```bash
   python -I tools/overture.py 2026-11-18.0 /tmp/overture/overture-raw.geojson
   python3 -I tools/merge_overture.py /tmp/overture/overture-raw.geojson data/buildings.osm.json data/overture-buildings.geojson
   ```

3. Add Google's outlines, then the heights, trees and places, in this order (the tree step needs the outlines):

   ```bash
   python -I tools/google_buildings.py
   python -I tools/heights.py /tmp/ghsl
   python -I tools/trees.py
   python -I tools/places.py 2026-11-18.0
   ```

4. Pack everything into the page:

   ```bash
   python3 -I tools/build.py
   ```

Map data © OpenStreetMap contributors (ODbL). Buildings and places from Overture Maps Foundation, including Microsoft ML Building Footprints (ODbL) and Google Open Buildings (CC BY 4.0 / ODbL). Extra outlines from Google Open Buildings v3 (CC BY 4.0 / ODbL). Building heights from GHS-BUILT-H R2023A, European Commission (CC BY 4.0). Trees from High Resolution Canopy Height Maps by Meta and World Resources Institute (CC BY 4.0).
