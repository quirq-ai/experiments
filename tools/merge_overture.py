"""Keep the Overture buildings that OpenStreetMap lacks: those traced by Microsoft and Google.

    python3 -I tools/merge_overture.py overture-raw.geojson data/buildings.osm.json data/overture-buildings.geojson

Drops any outline whose centre falls inside an OpenStreetMap building, and tags the rest
with traced_by, so the page can count them apart.
"""
import json, sys
raw, osm_path, out = sys.argv[1:4]
ov = json.load(open(raw))
osm = json.load(open(osm_path))
rings = []
for e in osm["elements"]:
    for r in ([e["geometry"]] if e.get("geometry") else [m["geometry"] for m in e.get("members", []) if m.get("geometry") and m.get("role") != "inner"]):
        pts = [(p["lon"], p["lat"]) for p in r]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        rings.append((min(xs), min(ys), max(xs), max(ys), pts))
def inside(x, y, pts):
    c = False
    for i in range(len(pts)):
        x1, y1 = pts[i]; x2, y2 = pts[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1: c = not c
    return c
def in_osm(x, y):
    return any(a <= x <= c and b <= y <= d and inside(x, y, pts) for a, b, c, d, pts in rings)
keep, dropped = [], 0
for f in ov["features"]:
    p = f["properties"]
    if p["source"] == "OpenStreetMap":
        continue
    g = f["geometry"]
    outer = g["coordinates"][0] if g["type"] == "Polygon" else g["coordinates"][0][0]
    x = sum(q[0] for q in outer[:-1]) / (len(outer) - 1); y = sum(q[1] for q in outer[:-1]) / (len(outer) - 1)
    if in_osm(x, y):
        dropped += 1; continue
    props = {"@id": p["@id"], "building": p["building"], "traced_by": p["source"]}
    for k in ("height", "building:levels", "name"):
        if k in p: props[k] = p[k]
    keep.append({"type": "Feature", "properties": props, "geometry": g})
json.dump({"type": "FeatureCollection", "overture_release": ov["release"],
           "attribution": "Overture Maps Foundation buildings (Microsoft ML Buildings, ODbL; Google Open Buildings, CC BY 4.0 / ODbL)",
           "features": keep}, open(out, "w"), separators=(",", ":"))
import collections
print(len(keep), "kept,", dropped, "dropped as already in OpenStreetMap;", collections.Counter(f["properties"]["traced_by"] for f in keep), collections.Counter(f["properties"]["building"] for f in keep).most_common(5))
