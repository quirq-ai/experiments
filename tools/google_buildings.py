"""Add the Google Open Buildings outlines that OpenStreetMap and Overture lack.

    python -I tools/google_buildings.py

Streams Google's file for this part of India (S2 cell 3be1, about 300 MB compressed, read once
and not saved) and keeps the outlines inside the box. Overture carries only some of Google's
outlines. This adds the rest that Google rates at least 0.7 confidence, that overlap no
building already in data/ by more than 20% of their area, and whose centre is not on a mapped
road (inside the width the page draws it at, less 0.5 m).

Writes data/google-buildings.geojson. Needs shapely (pip install shapely).
"""
import csv
import gzip
import json
import math
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build  # noqa: E402  (the box, the data folder and the file readers)

from shapely import wkt  # noqa: E402
from shapely.geometry import LineString, Point, Polygon, mapping  # noqa: E402
from shapely.strtree import STRtree  # noqa: E402

URL = "https://storage.googleapis.com/open-buildings-data/v3/polygons_s2_level_6_gzip_no_header/3be1_buildings.csv.gz"
MIN_CONFIDENCE = 0.7
MAX_OVERLAP = 0.2
OUT = os.path.join(build.DATA, "google-buildings.geojson")
# Road widths in metres, as the page draws them.
ROAD_WIDTH = {}
for width, names in ((16, "motorway trunk primary motorway_link trunk_link primary_link"),
                     (11, "secondary tertiary secondary_link tertiary_link"),
                     (6.5, "residential unclassified living_street road pedestrian busway")):
    for n in names.split():
        ROAD_WIDTH[n] = width


def existing_outlines():
    polys = []
    for name, data in build.map_files():
        if name == os.path.basename(OUT):
            continue
        reader = build.read_geojson if data.get("type") == "FeatureCollection" else build.read_overpass
        for _, tags, (shape, geom) in reader(data):
            if "building" in tags and shape == "poly":
                for p in geom:
                    poly = Polygon(p[0], p[1:]).buffer(0)
                    if not poly.is_empty:
                        polys.append(poly)
    return polys


def road_lines():
    """Centre lines in local metres, with the half width the page draws each at."""
    south, west, north, east = build.BBOX
    m_lon = 111320 * math.cos(math.radians((south + north) / 2))
    lines = []
    for _, data in build.map_files():
        if data.get("type") == "FeatureCollection":
            continue
        for _, tags, (shape, geom) in build.read_overpass(data):
            if shape == "line" and tags.get("highway") in ROAD_WIDTH:
                pts = [((x - west) * m_lon, (y - south) * 110574) for x, y in geom]
                lines.append((LineString(pts), ROAD_WIDTH[tags["highway"]] / 2))
    return lines, (lambda lon, lat: Point((lon - west) * m_lon, (lat - south) * 110574))


def main():
    have = existing_outlines()
    roads, to_point = road_lines()
    road_tree = STRtree([r[0] for r in roads])
    tree = STRtree(have)
    south, west, north, east = build.BBOX
    req = urllib.request.Request(URL, headers={"User-Agent": "osm-3d-city-builder/1.0"})
    csv.field_size_limit(10 ** 8)
    feats, read, in_box, low, on_road = [], 0, 0, 0, 0
    with urllib.request.urlopen(req) as resp, gzip.open(resp, "rt", newline="") as fh:
        # Columns: latitude, longitude, area_in_meters, confidence, geometry (WKT), full_plus_code
        for row in csv.reader(fh):
            read += 1
            lat, lon = float(row[0]), float(row[1])
            if not (south <= lat <= north and west <= lon <= east):
                continue
            in_box += 1
            conf = float(row[3])
            if conf < MIN_CONFIDENCE:
                low += 1
                continue
            g = wkt.loads(row[4])
            c = to_point(g.centroid.x, g.centroid.y)
            if any(roads[i][0].distance(c) < roads[i][1] - 0.5 for i in road_tree.query(c.buffer(9))):
                on_road += 1
                continue
            if any(g.intersection(have[i]).area > MAX_OVERLAP * g.area for i in tree.query(g, predicate="intersects")):
                continue
            geom = mapping(g)
            geom["coordinates"] = [[[round(x, 6), round(y, 6)] for x, y in ring] for ring in geom["coordinates"]]
            feats.append({"type": "Feature", "geometry": geom, "properties": {
                "@id": f"google/{row[5] or len(feats)}", "building": "yes",
                "traced_by": "Google Open Buildings", "confidence": round(conf, 3)}})
    json.dump({"type": "FeatureCollection", "source": URL, "features": feats},
              open(OUT, "w"), separators=(",", ":"))
    print(f"{read} rows read, {in_box} in the box, {low} under {MIN_CONFIDENCE} confidence, "
          f"{on_road} on a road, {len(feats)} new outlines -> {os.path.relpath(OUT)}")


if __name__ == "__main__":
    main()
