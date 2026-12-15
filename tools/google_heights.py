"""Each building's own height, from Google Open Buildings 2.5D Temporal (2023).

    python -I tools/google_heights.py

Google's 2.5D Temporal dataset maps, for every 0.5 m pixel, whether there is a building and how
tall it is, from Sentinel-2 satellite images (public, no sign-in, CC BY 4.0). This reads the
building_height and building_presence bands for the box, for 30 June 2023, at 1 m, straight from
Google's two map tiles over HTTP, lays every outline in data/ over them, and takes a high
percentile of the heights Google sees inside each outline, where it sees a building.

Prints how those heights compare with the floor counts mapped in OpenStreetMap, then writes
data/google-heights.json: {"outline id": metres}. tools/build.py uses it for every building with
no height or floor count in its own tags.

Needs rasterio and numpy (pip install rasterio numpy).
"""
import json
import math
import os
import sys

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.transform import Affine
from rasterio.warp import transform
from rasterio.windows import Window

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build  # noqa: E402  (the box, the data folder and the file readers)

BASE = "https://storage.googleapis.com/open-buildings-temporal-data/v1/geotiffs/3be04_2023_06_30/"
TILES = ("tile_QIagpyGnBjw.tif", "tile_pI04gz_Wwo0.tif")  # the two that cover the box, west and east
CRS = "EPSG:32643"  # UTM zone 43N, the tiles' own grid
MARGIN = 30          # metres read past the box on every side, for outlines that cross its edge
PERCENTILE = 80      # of the heights inside an outline: the roof, not its edges or the ground
MIN_PRESENCE = 0.5   # pixels Google is less sure hold a building are left out
MIN_PIXELS = 4       # an outline needs this many square metres of such pixels to get a height
OUT = os.path.join(build.DATA, "google-heights.json")


def read_bands():
    """Height and presence over the box at 1 m, north row first, and the grid's transform."""
    south, west, north, east = build.BBOX
    xs, ys = transform("EPSG:4326", CRS, [west, east, west, east], [south, south, north, north])
    x0, x1 = math.floor(min(xs)) - MARGIN, math.ceil(max(xs)) + MARGIN
    y0, y1 = math.floor(min(ys)) - MARGIN, math.ceil(max(ys)) + MARGIN
    w, h = x1 - x0, y1 - y0
    height = np.full((h, w), -99, np.float32)
    presence = np.zeros((h, w), np.float32)
    env = rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif")
    with env:
        for name in TILES:
            with rasterio.open("/vsicurl/" + BASE + name) as src:
                b = src.bounds
                ax0, ax1 = max(x0, int(b.left)), min(x1, int(b.right))
                ay0, ay1 = max(y0, int(b.bottom)), min(y1, int(b.top))
                if ax0 >= ax1 or ay0 >= ay1:
                    continue
                win = Window((ax0 - b.left) / src.res[0], (b.top - ay1) / src.res[1],
                             (ax1 - ax0) / src.res[0], (ay1 - ay0) / src.res[1])
                bands = src.read([2, 3], window=win, out_shape=(2, ay1 - ay0, ax1 - ax0),
                                 resampling=Resampling.nearest)
                rows, cols = slice(y1 - ay1, y1 - ay0), slice(ax0 - x0, ax1 - x0)
                height[rows, cols] = bands[0]
                presence[rows, cols] = bands[1]
                print(f"read {name}: {ax1 - ax0} x {ay1 - ay0} m")
    return height, presence, Affine(1, 0, x0, 0, -1, y1)


def read_buildings():
    """[(id, tags, polygons in UTM metres)] for every building outline in data/, each once."""
    seen, out = set(), []
    for _, data in build.map_files():
        reader = build.read_geojson if data.get("type") == "FeatureCollection" else build.read_overpass
        for osm_id, tags, (shape, geom) in reader(data):
            if osm_id in seen or shape != "poly" or build.kind_of(tags, True) != "building":
                continue
            seen.add(osm_id)
            out.append((osm_id, tags, geom))
    # Every vertex to UTM in one call.
    lons, lats = [], []
    for _, _, geom in out:
        for poly in geom:
            for ring in poly:
                lons += [p[0] for p in ring]
                lats += [p[1] for p in ring]
    xs, ys = transform("EPSG:4326", CRS, lons, lats)
    k, result = 0, []
    for osm_id, tags, geom in out:
        polys = []
        for poly in geom:
            rings = []
            for ring in poly:
                rings.append(list(zip(xs[k:k + len(ring)], ys[k:k + len(ring)])))
                k += len(ring)
            polys.append(rings)
        result.append((osm_id, tags, polys))
    return result


def area(rings):
    def one(r):
        return abs(sum(r[i - 1][0] * r[i][1] - r[i][0] * r[i - 1][1] for i in range(len(r)))) / 2
    return one(rings[0]) - sum(one(r) for r in rings[1:])


def main():
    height, presence, grid = read_bands()
    buildings = read_buildings()
    print(f"{len(buildings)} outlines")

    # Smaller outlines are drawn last, so one inside a bigger one keeps its own pixels.
    sizes = [sum(area(p) for p in polys) for _, _, polys in buildings]
    order = sorted(range(len(buildings)), key=lambda i: -sizes[i])
    shapes = [({"type": "Polygon", "coordinates": p}, i + 1) for i in order for p in buildings[i][2]]
    labels = rasterize(shapes, out_shape=height.shape, transform=grid, fill=0, dtype="int32")

    sel = (labels > 0) & (height >= 0) & (presence >= MIN_PRESENCE)
    lab, hts = labels[sel] - 1, height[sel]
    order_px = np.lexsort((hts, lab))
    lab, hts = lab[order_px], hts[order_px]
    starts = np.searchsorted(lab, np.arange(len(buildings)))
    ends = np.searchsorted(lab, np.arange(len(buildings)), side="right")

    heights = {}
    for i, (osm_id, _, _) in enumerate(buildings):
        n = ends[i] - starts[i]
        if n < MIN_PIXELS:
            continue
        v = hts[starts[i]:ends[i]]
        heights[osm_id] = float(v[min(n - 1, int(round((n - 1) * PERCENTILE / 100)))])

    # How Google's heights compare with floor counts mapped in OpenStreetMap.
    pairs = []
    for osm_id, tags, _ in buildings:
        levels = build.number(tags.get("building:levels"))
        if osm_id in heights and levels and 1 <= levels <= 100:
            pairs.append((levels * build.FLOOR, heights[osm_id]))
    if len(pairs) >= 10:
        mapped, google = np.array(pairs).T
        r = np.corrcoef(mapped, google)[0, 1]
        err = np.median(np.abs(google - mapped))
        ratio = np.median(google / mapped)
        print(f"against {len(pairs)} mapped floor counts: r = {r:.2f}, median gap {err:.1f} m, "
              f"median Google / mapped = {ratio:.2f}")

    tall = sorted(heights.values())
    print(f"heights for {len(heights)} of {len(buildings)} outlines; median {np.median(tall):.1f} m, "
          f"90% under {tall[int(len(tall) * 0.9)]:.1f} m, tallest {tall[-1]:.1f} m")
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({"source": "Google Open Buildings 2.5D Temporal v1, 2023-06-30, CC BY 4.0",
                   "percentile": PERCENTILE,
                   "heights": {k: round(v, 1) for k, v in heights.items()}}, fh, separators=(",", ":"))
    print(f"wrote {os.path.relpath(OUT, build.ROOT)}")


if __name__ == "__main__":
    main()
