"""Average building height across the box, from the EU's Global Human Settlement Layer.

    python -I tools/heights.py /some/new/folder

Downloads GHS-BUILT-H (the average height of the buildings in each 100 m square, measured from
satellite data for 2018, CC BY 4.0) for this part of India into the folder, then writes
data/heights.json: that grid resampled to points 25 m apart, south-west corner first, row by row
going north. tools/build.py uses it for every building with no height or floor count.

Needs rasterio and numpy (pip install rasterio numpy).
"""
import json
import os
import sys
import urllib.request
import zipfile

import numpy as np
import rasterio
from rasterio.warp import transform

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build  # noqa: E402

TILE = "GHS_BUILT_H_ANBH_E2018_GLOBE_R2023A_54009_100_V1_0_R7_C26"
URL = ("https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_BUILT_H_GLOBE_R2023A/"
       f"GHS_BUILT_H_ANBH_E2018_GLOBE_R2023A_54009_100/V1-0/tiles/{TILE}.zip")
STEP_M = 25
OUT = os.path.join(build.DATA, "heights.json")


def main():
    folder = sys.argv[1]
    os.makedirs(folder, exist_ok=True)
    tif = os.path.join(folder, TILE + ".tif")
    if not os.path.exists(tif):
        zpath = os.path.join(folder, TILE + ".zip")
        req = urllib.request.Request(URL, headers={"User-Agent": "osm-3d-city-builder/1.0"})
        with urllib.request.urlopen(req) as r, open(zpath, "wb") as fh:
            fh.write(r.read())
        with zipfile.ZipFile(zpath) as z:
            z.extract(TILE + ".tif", folder)

    south, west, north, east = build.BBOX
    lat0 = (south + north) / 2
    dlat = STEP_M / 110574
    dlon = STEP_M / (111320 * np.cos(np.radians(lat0)))
    nx = int(np.ceil((east - west) / dlon)) + 1
    ny = int(np.ceil((north - south) / dlat)) + 1
    lons = np.tile(west + np.arange(nx) * dlon, ny)
    lats = np.repeat(south + np.arange(ny) * dlat, nx)

    with rasterio.open(tif) as src:
        xs, ys = transform("EPSG:4326", src.crs, lons.tolist(), lats.tolist())
        # Fractional pixel positions, measured from pixel centres.
        inv = ~src.transform
        cols, rows = zip(*(inv * (x, y) for x, y in zip(xs, ys)))
        cols, rows = np.array(cols) - 0.5, np.array(rows) - 0.5
        c0, r0 = int(np.floor(cols.min())) - 1, int(np.floor(rows.min())) - 1
        c1, r1 = int(np.ceil(cols.max())) + 2, int(np.ceil(rows.max())) + 2
        grid = src.read(1, window=((r0, r1), (c0, c1))).astype(float)
    grid[grid < 0] = 0  # no data: nothing built
    cols -= c0
    rows -= r0
    ci, ri = np.floor(cols).astype(int), np.floor(rows).astype(int)
    fc, fr = cols - ci, rows - ri
    v = (grid[ri, ci] * (1 - fc) * (1 - fr) + grid[ri, ci + 1] * fc * (1 - fr) +
         grid[ri + 1, ci] * (1 - fc) * fr + grid[ri + 1, ci + 1] * fc * fr)

    out = {
        "source": "GHS-BUILT-H R2023A, average net building height, 2018, 100 m (European Commission, CC BY 4.0)",
        "url": URL, "west": west, "south": south, "dlon": dlon, "dlat": dlat, "nx": nx, "ny": ny,
        "metres": [round(float(x), 1) for x in v],
    }
    json.dump(out, open(OUT, "w"), separators=(",", ":"))
    print(f"{nx} x {ny} points, {STEP_M} m apart; median {np.median(v[v > 0]):.1f} m, "
          f"max {v.max():.1f} m -> {os.path.relpath(OUT)}")


if __name__ == "__main__":
    main()
