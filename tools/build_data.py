"""Turn OpenStreetMap downloads into the data files the 3D page loads.

    python3 -I tools/build_data.py . data/*.geojson data/*.osm.json

Inputs can be Overpass Turbo GeoJSON exports or raw Overpass API JSON fetched
with `out geom`. Buildings found in more than one input are kept once. Writes:

- buildings.js: footprint rings in local metres (x east, y north, from the box
  centre, as whole decimetres) plus one height per building. The height comes
  from, in order: the OSM `height` tag (source 0), `building:levels` x 3.1 m
  (source 1), or an estimate from the building type and footprint size
  (source 2). Estimates are deterministic: a building always gets the same one.
- roads.js: road and railway centrelines in the same local metres, with a class
  the page uses for width and colour.
"""

import hashlib
import json
import math
import os
import re
import sys

FLOOR_M = 3.1
LON0, LAT0 = 72.8500, 19.2300  # origin of the local metres; kept from the first 2 x 2 mile box
BBOX = (19.2120, 72.8347, 19.2446, 72.8653)  # south, west, north, east: extended south to take in Pawar Public School
M_PER_DEG_LAT = 110574.0
M_PER_DEG_LON = 111320.0 * math.cos(math.radians(LAT0))

CATEGORIES = [
    "Unspecified",
    "Homes and apartments",
    "Shops and offices",
    "Industry and warehouses",
    "Schools, hospitals, civic",
    "Places of worship",
    "Huts, sheds, small",
]
CATEGORY_OF = {}
for cat, names in {
    1: "apartments residential house detached terrace semidetached_house dormitory bungalow",
    2: "commercial retail office hotel supermarket kiosk mall",
    3: "industrial warehouse factory manufacture service",
    4: "school college university hospital public government civic kindergarten "
       "train_station transportation fire_station police",
    5: "temple church mosque religious chapel shrine gurudwara",
    6: "hut shed garage garages roof cabin toilets",
}.items():
    for name in names.split():
        CATEGORY_OF[name] = cat

# Line classes, widest first. The page holds the matching widths and colours.
ROAD_CLASS = {}
for cls, names in {
    "major": "motorway trunk primary motorway_link trunk_link primary_link",
    "medium": "secondary tertiary secondary_link tertiary_link",
    "minor": "unclassified residential living_street pedestrian road",
    "service": "service",
}.items():
    for name in names.split():
        ROAD_CLASS[name] = cls
RAIL_CLASS = {"rail": "rail", "subway": "metro", "light_rail": "metro", "monorail": "metro"}


def project(lon, lat):
    return (lon - LON0) * M_PER_DEG_LON, (lat - LAT0) * M_PER_DEG_LAT


def ring_area(ring):
    s = 0.0
    for i in range(len(ring)):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % len(ring)]
        s += x1 * y2 - x2 * y1
    return s / 2.0


def point_in_ring(pt, ring):
    x, y = pt
    inside = False
    for i in range(len(ring)):
        x1, y1 = ring[i]
        x2, y2 = ring[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def number(text):
    if text is None:
        return None
    m = re.match(r"\s*(\d+(?:\.\d+)?)", str(text))
    if not m:
        return None
    value = float(m.group(1))
    if re.search(r"ft|'", str(text)):
        value *= 0.3048
    return value


def jitter(osm_id):
    """A stable number in [0, 1) per building, so estimates never change between runs."""
    return int(hashlib.sha1(osm_id.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


def estimate(kind, cat, area, r):
    def floors(lo, hi):
        return (lo + round(r * (hi - lo))) * FLOOR_M

    if kind == "roof":
        return 4.0
    if cat == 6:
        return 2.8 + r * 0.8
    if cat == 3:
        return 7.0 + r * 4.0
    if cat == 5:
        return 8.0 + r * 7.0
    if kind == "apartments":
        if area < 150:
            return floors(3, 5)
        if area < 400:
            return floors(4, 8)
        if area < 900:
            return floors(5, 10)
        return floors(6, 12)
    if kind == "house":
        return floors(1, 3)
    if cat == 1:
        return floors(2, 5)
    if cat in (2, 4):
        return floors(2, 5)
    # Unspecified ("building=yes"): go by footprint size.
    if area < 50:
        return floors(1, 2)
    if area < 150:
        return floors(1, 3)
    if area < 400:
        return floors(2, 5)
    if area < 1000:
        return floors(3, 7)
    return floors(3, 8)


# ---------- Reading inputs into one shape: (osm_id, tags, kind, geometry) ----------
# geometry is a list of polygons ([outer, hole, ...] rings of (lon, lat)) for areas,
# or a list of (lon, lat) for lines.


def join_rings(pieces):
    """Join way geometries that share end points into closed rings."""
    pieces = [list(p) for p in pieces if len(p) > 1]
    rings = []
    while pieces:
        ring = pieces.pop(0)
        while ring[0] != ring[-1]:
            for i, p in enumerate(pieces):
                if p[0] == ring[-1]:
                    ring += p[1:]
                elif p[-1] == ring[-1]:
                    ring += p[::-1][1:]
                elif p[-1] == ring[0]:
                    ring = p[:-1] + ring
                elif p[0] == ring[0]:
                    ring = p[::-1][:-1] + ring
                else:
                    continue
                pieces.pop(i)
                break
            else:
                break  # cannot close this ring
        if ring[0] == ring[-1] and len(ring) >= 4:
            rings.append(ring)
    return rings


def read_overpass(data):
    for e in data.get("elements", []):
        tags = e.get("tags") or {}
        osm_id = f"{e['type']}/{e['id']}"
        if e["type"] == "way" and "geometry" in e:
            pts = [(g["lon"], g["lat"]) for g in e["geometry"] if g]
            if "building" in tags:
                if len(pts) >= 4 and pts[0] == pts[-1]:
                    yield osm_id, tags, "area", [[pts]]
            elif "highway" in tags or "railway" in tags:
                yield osm_id, tags, "line", pts
        elif e["type"] == "relation" and "building" in tags and tags.get("type") == "multipolygon":
            pieces = {"outer": [], "inner": []}
            for m in e.get("members", []):
                if m.get("type") == "way" and m.get("geometry"):
                    role = "inner" if m.get("role") == "inner" else "outer"
                    pieces[role].append([(g["lon"], g["lat"]) for g in m["geometry"] if g])
            outers, inners = join_rings(pieces["outer"]), join_rings(pieces["inner"])
            polygons = [[o] for o in outers]
            for inner in inners:
                for poly in polygons:
                    if point_in_ring(inner[0], poly[0]):
                        poly.append(inner)
                        break
            if polygons:
                yield osm_id, tags, "area", polygons


def read_geojson(data):
    for f in data.get("features", []):
        props = dict(f.get("properties") or {})
        osm_id = props.pop("@id", None) or f.get("id") or ""
        geom = f.get("geometry") or {}
        if geom.get("type") == "Polygon":
            yield osm_id, props, "area", [[[tuple(c) for c in r] for r in geom["coordinates"]]]
        elif geom.get("type") == "MultiPolygon":
            yield osm_id, props, "area", [[[tuple(c) for c in r] for r in p] for p in geom["coordinates"]]
        elif geom.get("type") == "LineString":
            yield osm_id, props, "line", [tuple(c) for c in geom["coordinates"]]


def read_all(paths):
    seen = set()
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        reader = read_geojson if data.get("type") == "FeatureCollection" else read_overpass
        for item in reader(data):
            if item[0] in seen:
                continue
            seen.add(item[0])
            yield item


# ---------- Building and road records ----------


def building_record(osm_id, props, polygons):
    parts, area = [], 0.0
    for polygon in polygons:
        rings = []
        for k, ring in enumerate(polygon):
            pts = [project(lon, lat) for lon, lat in ring]
            if len(pts) > 1 and pts[0] == pts[-1]:
                pts.pop()
            if len(pts) < 3:
                continue
            a = abs(ring_area(pts))
            area += a if k == 0 else -a
            rings.append([v for x, y in pts for v in (round(x * 10), round(y * 10))])
        if rings:
            parts.append(rings)
    if not parts:
        return None

    kind = (props.get("building") or "yes").strip().lower()
    cat = CATEGORY_OF.get(kind, 0)
    levels = number(props.get("building:levels"))
    height = number(props.get("height"))
    if height and 1.0 <= height <= 250:
        h, source = height, 0
    elif levels and 1 <= levels <= 80:
        h, source = levels * FLOOR_M, 1
    else:
        h, source = estimate(kind, cat, area, jitter(osm_id)), 2

    b = {"i": osm_id, "kind": kind, "c": cat, "h": round(h, 1), "s": source, "f": round(area), "p": parts}
    if levels:
        b["l"] = levels if levels % 1 else int(levels)
    if props.get("name"):
        b["n"] = props["name"].strip()
    street = " ".join(x for x in (props.get("addr:housenumber"), props.get("addr:street")) if x)
    if street:
        b["a"] = street
    if props.get("amenity"):
        b["am"] = props["amenity"]
    return b


def road_record(osm_id, tags, pts):
    if "railway" in tags:
        cls = RAIL_CLASS.get(tags["railway"])
    else:
        cls = ROAD_CLASS.get(tags.get("highway"))
    if not cls or len(pts) < 2:
        return None
    flat = []
    for lon, lat in pts:
        x, y = project(lon, lat)
        flat += [round(x * 10), round(y * 10)]
    r = {"i": osm_id, "k": cls, "p": flat}
    name = tags.get("name") or tags.get("ref")
    if name:
        r["n"] = name.strip()
    layer = tags.get("layer", "0")
    raised = tags.get("bridge", "no") != "no" or (layer.lstrip("-").isdigit() and int(layer) > 0)
    # Metro viaducts and road flyovers are drawn raised. Railway bridges here are short
    # spans over drains, so the tracks stay on the ground.
    if raised and cls == "metro":
        r["e"] = 2
    elif raised and cls != "rail":
        r["e"] = 1
    return r


def write_js(path, var, payload, header):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(header)
        fh.write(f"window.{var} = ")
        json.dump(payload, fh, separators=(",", ":"))
        fh.write(";\n")


def main(out_dir, paths):
    types, type_index = [], {}
    buildings, roads = [], []
    counts = [0, 0, 0]

    for osm_id, tags, shape, geom in read_all(paths):
        if shape == "area" and "building" in tags:
            b = building_record(osm_id, tags, geom)
            if not b:
                continue
            kind = b.pop("kind")
            if kind not in type_index:
                type_index[kind] = len(types)
                types.append(kind)
            b["t"] = type_index[kind]
            counts[b["s"]] += 1
            buildings.append(b)
        elif shape == "line":
            r = road_record(osm_id, tags, geom)
            if r:
                roads.append(r)

    south, west, north, east = BBOX
    x0, y0 = project(west, south)
    x1, y1 = project(east, north)
    meta = {
        "source": "OpenStreetMap via Overpass",
        "origin": [LON0, LAT0],
        "bbox": list(BBOX),
        "box": [round(x0), round(y0), round(x1), round(y1)],
        "floor": FLOOR_M,
        "counts": {"measured": counts[0], "levels": counts[1], "estimated": counts[2]},
    }
    header = ("// Generated by tools/build_data.py from the files in data/.\n"
              "// Map data (c) OpenStreetMap contributors, ODbL: https://www.openstreetmap.org/copyright\n")
    write_js(os.path.join(out_dir, "buildings.js"), "BORIVALI",
             {"meta": meta, "types": types, "categories": CATEGORIES, "buildings": buildings}, header)
    print(f"{len(buildings)} buildings -> buildings.js "
          f"({counts[0]} measured, {counts[1]} from floors, {counts[2]} estimated)")
    if roads:
        write_js(os.path.join(out_dir, "roads.js"), "BORIVALI_ROADS", {"roads": roads}, header)
        by = {}
        for r in roads:
            by[r["k"]] = by.get(r["k"], 0) + 1
        print(f"{len(roads)} roads and railways -> roads.js {by}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
