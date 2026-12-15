"""Every tree in the box and how tall it is, from Meta and WRI's global canopy height map.

    python -I tools/trees.py

The map gives tree canopy height in metres for each 1.2 m square, from satellite images of
2018 to 2020 (CC BY 4.0). This reads only the part over the box, through HTTP range requests.
A tree is a canopy top at least 4 m tall that is the highest point within 2.4 m, not on a
building, and not closer to a taller tree than a fifth of that tree's height.

Writes data/trees.json: one [lon, lat, height m, crown radius m] per tree.
Run tools/google_buildings.py first, so no tree lands on a building. Needs rasterio and numpy.
"""
import json
import math
import os
import sys

import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.warp import transform, transform_geom
from rasterio.windows import from_bounds

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build  # noqa: E402

MIN_HEIGHT = 4
OUT = os.path.join(build.DATA, "trees.json")


def quadkey(lat, lon, z):
    x = (lon + 180) / 360
    s = math.sin(math.radians(lat))
    y = 0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)
    tx, ty, q = int(x * 2 ** z), int(y * 2 ** z), ""
    for i in range(z, 0, -1):
        m = 1 << (i - 1)
        q += str((1 if tx & m else 0) + (2 if ty & m else 0))
    return q


def building_shapes():
    for _, data in build.map_files():
        reader = build.read_geojson if data.get("type") == "FeatureCollection" else build.read_overpass
        for _, tags, (shape, geom) in reader(data):
            if "building" in tags and shape == "poly":
                for p in geom:
                    yield {"type": "Polygon", "coordinates": p}


def main():
    south, west, north, east = build.BBOX
    tiles = {quadkey(la, lo, 9) for la in (south, north) for lo in (west, east)}
    if len(tiles) != 1:
        sys.exit(f"the box spans several map tiles: {sorted(tiles)}")
    url = ("/vsicurl/https://dataforgood-fb-data.s3.amazonaws.com/forests/v1/"
           f"alsgedi_global_v6_float/chm/{tiles.pop()}.tif")
    env = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
               GDAL_HTTP_USERAGENT="osm-3d-city-builder/1.0")
    with rasterio.Env(**env), rasterio.open(url) as src:
        xs, ys = transform("EPSG:4326", src.crs, [west, east], [south, north])
        win = from_bounds(min(xs), min(ys), max(xs), max(ys), src.transform).round_offsets().round_lengths()
        chm = src.read(1, window=win).astype(np.float32)
        T, crs = src.window_transform(win), src.crs
    px = abs(T.a)

    # No trees on buildings: blank the canopy over every outline, plus one pixel around it.
    shapes = [(transform_geom("EPSG:4326", crs, g), 1) for g in building_shapes()]
    on_building = rasterize(shapes, out_shape=chm.shape, transform=T, fill=0, dtype="uint8").astype(bool)
    grown = on_building.copy()
    for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
        grown |= np.roll(on_building, (dy, dx), axis=(0, 1))
    chm[grown] = 0

    # Smooth a little (3 x 3 mean), then keep points that are the highest within 2 pixels.
    pad = np.pad(chm, 1, mode="edge")
    smooth = sum(pad[1 + dy:1 + dy + chm.shape[0], 1 + dx:1 + dx + chm.shape[1]]
                 for dy in (-1, 0, 1) for dx in (-1, 0, 1)) / 9
    pad = np.pad(smooth, 2, mode="constant")
    peak = smooth >= MIN_HEIGHT
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            if dy or dx:
                peak &= smooth >= pad[2 + dy:2 + dy + chm.shape[0], 2 + dx:2 + dx + chm.shape[1]]
    rows, cols = np.nonzero(peak)
    heights = chm[rows, cols]

    # Tallest first; drop any top closer to a kept tree than a fifth of that tree's height.
    order = np.argsort(-heights, kind="stable")
    kept, cells = [], {}
    for k in order:
        r, c, h = rows[k], cols[k], float(heights[k])
        x, y = c * px, r * px
        gx, gy = int(x // 8), int(y // 8)
        ok = True
        for nx in (gx - 1, gx, gx + 1):
            for ny in (gy - 1, gy, gy + 1):
                for (ox, oy, oh) in cells.get((nx, ny), ()):
                    if math.hypot(ox - x, oy - y) < max(2.4, oh * 0.2):
                        ok = False
                        break
        if ok:
            cells.setdefault((gx, gy), []).append((x, y, h))
            kept.append((r, c, h))

    mx, my = zip(*(T * (c + 0.5, r + 0.5) for r, c, _ in kept))
    lons, lats = transform(crs, "EPSG:4326", list(mx), list(my))
    trees = [[round(lo, 6), round(la, 6), int(round(h)), round(min(6.5, max(1.6, 0.22 * h + 0.9)), 1)]
             for lo, la, (_, _, h) in zip(lons, lats, kept)]
    json.dump({"source": "High Resolution Canopy Height Maps, Meta and World Resources Institute (CC BY 4.0)",
               "url": url.replace("/vsicurl/", ""), "trees": trees}, open(OUT, "w"), separators=(",", ":"))
    hs = np.array([t[2] for t in trees])
    print(f"{len(trees)} trees, median {np.median(hs):.0f} m, tallest {hs.max()} m; "
          f"canopy {np.mean(chm >= 3) * 100:.1f}% of the box -> {os.path.relpath(OUT)}")


if __name__ == "__main__":
    main()
