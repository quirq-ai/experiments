"""Pack the map data in data/ into index.html, so the page is one file.

    python3 -I tools/build.py

Reads every map file in data/ (raw Overpass API JSON fetched with `out geom`, or GeoJSON such as
data/overture-buildings.geojson and data/google-buildings.geojson), keeps each object once, and
writes one GeoJSON FeatureCollection into the <script id="osm-data"> block of index.html:

- buildings: every outline, untouched, with the tags the page uses for height
  (building, height, building:levels, name). A building with neither a height nor a floor count
  also gets sat_height: its own height in metres from data/google-heights.json (Google Open
  Buildings 2.5D, see tools/google_heights.py). One Google has no height for gets est_levels:
  floors worked out from data/heights.json, the satellite measure of how tall buildings are on
  average in each 100 m square, with bigger footprints taller than small.
- roads and railways, parks and other green areas, water areas and waterways,
  each clipped to the box so nothing spills past the edge of the model.
- trees: one [lon, lat, height, crown radius] per tree, from data/trees.json.
- places: named shops, clinics, schools and so on, from data/pois.osm.json (OpenStreetMap) and
  data/places-overture.json (Overture), each once, with a group for its pin colour.
"""

import json
import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
PAGE = os.path.join(ROOT, "index.html")

# south, west, north, east: a 2 x 2 mile box centred on Ghod Dod Road, Surat
# (tagged "Ghod Dhod Road" in OpenStreetMap), which runs 2.7 km east to west across it.
BBOX = (21.1605, 72.7907, 21.1896, 72.8217)

KEEP = ("building", "height", "building:levels", "name", "traced_by", "highway", "railway",
        "leisure", "landuse", "natural", "waterway", "water", "wetland",
        "bridge", "layer", "lanes", "oneway")  # the last four: flyovers and traffic
GREEN = {
    "leisure": {"park", "garden", "playground", "pitch", "recreation_ground", "nature_reserve",
                "golf_course", "common", "sports_centre", "stadium"},
    "landuse": {"grass", "forest", "meadow", "recreation_ground", "village_green", "cemetery",
                "orchard", "allotments", "greenfield"},
    "natural": {"wood", "scrub", "grassland", "wetland", "heath"},
}
WATER_AREA = {"natural": {"water", "bay"}, "landuse": {"reservoir", "basin"}, "waterway": {"riverbank", "dock"}}

# Files in data/ that are not map layers: each has its own reader below.
SPECIAL = {"heights.json", "google-heights.json", "trees.json", "places-overture.json", "pois.osm.json"}


def map_files():
    """Yield (file name, parsed JSON) for every map layer in data/."""
    for name in sorted(os.listdir(DATA)):
        if name in SPECIAL or not (name.endswith(".json") or name.endswith(".geojson")):
            continue
        with open(os.path.join(DATA, name), encoding="utf-8") as fh:
            yield name, json.load(fh)


def load(name):
    path = os.path.join(DATA, name)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def is_tagged(tags, table):
    return any(tags.get(k) in v for k, v in table.items())


def kind_of(tags, closed):
    if "building" in tags:
        return "building" if closed else None
    if "highway" in tags or "railway" in tags:
        return "line"
    if closed and (is_tagged(tags, WATER_AREA) or is_tagged(tags, GREEN)):
        return "area"
    if "waterway" in tags and not closed:
        return "line"
    return None


# ---------- clipping to the box ----------

def clip_ring(ring):
    """Sutherland-Hodgman against the box. ring: list of (lon, lat), closed or not."""
    south, west, north, east = BBOX
    pts = ring[:-1] if ring[0] == ring[-1] else list(ring)
    # Each edge: axis (0 lon, 1 lat), the edge value, and which side is kept.
    for axis, value, keep_above in ((0, west, True), (0, east, False), (1, south, True), (1, north, False)):
        def inside(p):
            return p[axis] >= value if keep_above else p[axis] <= value

        out = []
        for i, cur in enumerate(pts):
            prev = pts[i - 1]
            if inside(cur) != inside(prev):
                t = (value - prev[axis]) / (cur[axis] - prev[axis])
                x = prev[0] + t * (cur[0] - prev[0])
                y = prev[1] + t * (cur[1] - prev[1])
                out.append((value, y) if axis == 0 else (x, value))
            if inside(cur):
                out.append(cur)
        pts = out
        if len(pts) < 3:
            return None
    return pts + [pts[0]]


def clip_line(pts):
    """Cut a polyline to the box. Returns a list of pieces."""
    south, west, north, east = BBOX
    pieces, cur = [], []

    def clip_seg(a, b):
        t0, t1 = 0.0, 1.0
        dx, dy = b[0] - a[0], b[1] - a[1]
        for p, q in ((-dx, a[0] - west), (dx, east - a[0]), (-dy, a[1] - south), (dy, north - a[1])):
            if p == 0:
                if q < 0:
                    return None
                continue
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return None
        return ((a[0] + t0 * dx, a[1] + t0 * dy), (a[0] + t1 * dx, a[1] + t1 * dy), t1 < 1.0)

    for a, b in zip(pts, pts[1:]):
        seg = clip_seg(a, b)
        if not seg:
            if len(cur) > 1:
                pieces.append(cur)
            cur = []
            continue
        p0, p1, cut_end = seg
        if not cur:
            cur = [p0]
        elif cur[-1] != p0:
            if len(cur) > 1:
                pieces.append(cur)
            cur = [p0]
        cur.append(p1)
        if cut_end:
            pieces.append(cur)
            cur = []
    if len(cur) > 1:
        pieces.append(cur)
    return pieces


# ---------- reading inputs ----------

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
                break
        if ring[0] == ring[-1] and len(ring) >= 4:
            rings.append(ring)
    return rings


def point_in_ring(pt, ring):
    x, y = pt
    inside = False
    for i in range(len(ring)):
        x1, y1 = ring[i]
        x2, y2 = ring[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def read_overpass(data):
    """Yield (osm_id, tags, geometry) with geometry ('poly', [[outer, holes...], ...]) or ('line', pts)."""
    for e in data.get("elements", []):
        tags = e.get("tags") or {}
        osm_id = f"{e['type']}/{e['id']}"
        if e["type"] == "way" and e.get("geometry"):
            pts = [(g["lon"], g["lat"]) for g in e["geometry"] if g]
            closed = len(pts) >= 4 and pts[0] == pts[-1]
            if closed and tags.get("area") != "no" and kind_of(tags, True) in ("building", "area"):
                yield osm_id, tags, ("poly", [[pts]])
            elif kind_of(tags, False) == "line" or (closed and kind_of(tags, False) == "line"):
                yield osm_id, tags, ("line", pts)
        elif e["type"] == "relation" and tags.get("type") == "multipolygon":
            pieces = {"outer": [], "inner": []}
            for m in e.get("members", []):
                if m.get("type") == "way" and m.get("geometry"):
                    role = "inner" if m.get("role") == "inner" else "outer"
                    pieces[role].append([(g["lon"], g["lat"]) for g in m["geometry"] if g])
            polygons = [[o] for o in join_rings(pieces["outer"])]
            for inner in join_rings(pieces["inner"]):
                for poly in polygons:
                    if point_in_ring(inner[0], poly[0]):
                        poly.append(inner)
                        break
            if polygons:
                yield osm_id, tags, ("poly", polygons)


def read_geojson(data):
    for f in data.get("features", []):
        props = dict(f.get("properties") or {})
        osm_id = props.pop("@id", None) or f.get("id") or ""
        geom = f.get("geometry") or {}
        t, c = geom.get("type"), geom.get("coordinates")
        if t == "Polygon":
            yield osm_id, props, ("poly", [[[tuple(p) for p in r] for r in c]])
        elif t == "MultiPolygon":
            yield osm_id, props, ("poly", [[[tuple(p) for p in r] for r in poly] for poly in c])
        elif t == "LineString":
            yield osm_id, props, ("line", [tuple(p) for p in c])


def rounded(pts):
    return [[round(x, 6), round(y, 6)] for x, y in pts]


# ---------- heights from the satellite grid ----------

FLOOR = 3  # metres per floor, as in the page
M_LAT = 110574


def number(text):
    """The first number in a tag, in metres if it says feet. Same rule as the page."""
    if text is None:
        return None
    m = re.search(r"\d+(\.\d+)?", str(text))
    if not m:
        return None
    v = float(m.group(0))
    return v * 0.3048 if re.search(r"ft|'", str(text)) else v


def has_height(tags):
    h, levels = number(tags.get("height")), number(tags.get("building:levels"))
    return bool((h and 2 <= h <= 300) or (levels and 1 <= levels <= 100))


class HeightGrid:
    def __init__(self, d):
        self.d = d

    def at(self, lon, lat):
        d = self.d
        fx = min(max((lon - d["west"]) / d["dlon"], 0), d["nx"] - 1.001)
        fy = min(max((lat - d["south"]) / d["dlat"], 0), d["ny"] - 1.001)
        i, j = int(fx), int(fy)
        u, v = fx - i, fy - j
        m, nx = d["metres"], d["nx"]
        return (m[j * nx + i] * (1 - u) * (1 - v) + m[j * nx + i + 1] * u * (1 - v) +
                m[(j + 1) * nx + i] * (1 - u) * v + m[(j + 1) * nx + i + 1] * u * v)


# A footprint this small is never taller than this many floors: kiosks, sheds, small houses.
SIZE_CAP = ((20, 1), (40, 2), (80, 4), (150, 7), (300, 12))


def footprint(polys):
    """Area in square metres."""
    south, west, north, east = BBOX
    m_lon = 111320 * math.cos(math.radians((south + north) / 2))
    area = 0.0
    for poly in polys:
        for k, ring in enumerate(poly):
            pts = [((x - west) * m_lon, (y - south) * M_LAT) for x, y in ring]
            a = sum(pts[i - 1][0] * pts[i][1] - pts[i][0] * pts[i - 1][1] for i in range(len(pts))) / 2
            area += abs(a) if k == 0 else -abs(a)
    return area


def google_heights(buildings, heights):
    """Give each building with no height or floor count of its own a sat_height tag in metres.

    The height is the one tools/google_heights.py read for this very outline from Google Open
    Buildings 2.5D Temporal (2023). It is at least one floor, and a small footprint keeps the
    floor limit in SIZE_CAP, since Google's heights blur into the next building over a few metres.
    """
    done = 0
    for props, polys in buildings:
        h = heights.get(props["@id"])
        if h is None or has_height(props):
            continue
        area = footprint(polys)
        for limit, cap in SIZE_CAP:
            if area < limit:
                h = min(h, cap * FLOOR + 1.5)
                break
        props["sat_height"] = f"{max(h, FLOOR):.1f}"
        done += 1
    return done


def calibration(info, grid):
    """How the grid compares with mapped floor counts, as one factor.

    The grid is a model, and here it reads high for low-rise blocks. In each 100 m square where
    mapped floor counts cover at least 80% of the footprint area, compare the area-weighted
    mapped height with the grid. The factor is the ratio of their means.
    """
    south, west, north, east = BBOX
    m_lon = 111320 * math.cos(math.radians((south + north) / 2))
    cells = {}
    for b in info:
        c = cells.setdefault(b["cell"], [0.0, 0.0, 0.0])
        c[0] += b["area"]
        levels = number(b["props"].get("building:levels"))
        if levels and 1 <= levels <= 100:
            c[1] += b["area"]
            c[2] += b["area"] * levels * FLOOR
    mapped, sat = [], []
    for (i, j), (a, al, ah) in cells.items():
        if a > 2000 and al > 0.8 * a:
            mapped.append(ah / al)
            sat.append(grid.at(west + (i * 100 + 50) / m_lon, south + (j * 100 + 50) / M_LAT))
    if len(mapped) < 10:
        return 1.0, len(mapped)
    return min(max(sum(mapped) / sum(sat), 0.5), 1.5), len(mapped)


def estimate_heights(buildings, grid):
    """Give each building with no height or floor count an est_levels tag.

    The grid gives the average height of the buildings around a point, scaled by calibration().
    Within that, a building with a bigger footprint than its neighbours is taller, and a smaller
    one lower, so the average over each 100 m square still matches.
    """
    south, west, north, east = BBOX
    m_lon = 111320 * math.cos(math.radians((south + north) / 2))
    info = []
    for props, polys in buildings:
        area = footprint(polys)
        outer = polys[0][0]
        cx = sum(p[0] for p in outer) / len(outer)
        cy = sum(p[1] for p in outer) / len(outer)
        info.append({"props": props, "area": max(area, 1.0), "lon": cx, "lat": cy,
                     "cell": (int((cx - west) * m_lon // 100), int((cy - south) * M_LAT // 100))})
    factor, n_cells = calibration(info, grid)

    def around(cell):
        return [(cell[0] + dx, cell[1] + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]

    areas = {}
    for b in info:
        areas.setdefault(b["cell"], []).append(b["area"])
    todo = [b for b in info if not has_height(b["props"]) and "sat_height" not in b["props"]]
    for b in todo:
        near = sorted(a for c in around(b["cell"]) for a in areas.get(c, ()))
        ref = near[len(near) // 2]
        b["grid"] = grid.at(b["lon"], b["lat"])
        b["f"] = min(max((b["area"] / ref) ** 0.3, 0.6), 1.6)
    # Area-weighted mean of the size factor around each cell, so it averages out to 1.
    sums = {}
    for b in todo:
        s = sums.setdefault(b["cell"], [0.0, 0.0])
        s[0] += b["area"] * b["f"]
        s[1] += b["area"]
    done = 0
    for b in todo:
        if b["grid"] < 2.5:
            continue  # the grid saw almost nothing built here in 2018: leave it to the page's guess
        num = sum(sums[c][0] for c in around(b["cell"]) if c in sums)
        den = sum(sums[c][1] for c in around(b["cell"]) if c in sums)
        h = max(b["grid"] * factor, FLOOR) * b["f"] / (num / den)
        floors = max(1, round(h / FLOOR))
        for limit, cap in SIZE_CAP:
            if b["area"] < limit:
                floors = min(floors, cap)
                break
        b["props"]["est_levels"] = str(floors)
        done += 1
    print(f"heights: {done} from the GHSL grid, scaled by {factor:.2f} to match mapped floors "
          f"in {n_cells} fully mapped 100 m squares")
    return done


# ---------- trees ----------

def read_trees():
    d = load("trees.json")
    if not d:
        return []
    south, west, north, east = BBOX
    return [t for t in d["trees"] if west <= t[0] <= east and south <= t[1] <= north]


# ---------- places ----------

# Pin groups, in order of how much a label matters when there is room for only some.
GROUPS = ["health", "school", "worship", "landmark", "stay", "transport", "civic", "money",
          "fun", "food", "shop", "homes", "service"]
MIN_PLACE_CONFIDENCE = 0.3  # Overture's own score; below it many are closed, duplicates or people
HOMES = re.compile(r"\b(apartments?|app?art?me?nts?|apatment|apts?\.?|flats|residency|residences?|enclave|"
                   r"society|towers?|palace|complex|park|avenue|bungalows?|row house|villas?|awas|mahal|"
                   r"nagar|colony|heights|plaza|arcade)\b", re.I)
# Overture files many street corners and roads as "historic sites": they are not spots.
ROADLIKE = re.compile(r"\b(road|rd|marg|rasta|chowk|circle|junction|street|gujarat)\b", re.I)
OSM_GROUP = {
    "amenity": {
        "food": "restaurant cafe fast_food food_court ice_cream bar pub juice_bar",
        "health": "hospital clinic doctors dentist pharmacy veterinary nursing_home",
        "school": "school college university kindergarten library training language_school music_school",
        "worship": "place_of_worship",
        "money": "bank atm bureau_de_change",
        "transport": "fuel parking bus_station taxi charging_station car_wash",
        "fun": "theatre cinema arts_centre nightclub",
        "civic": "community_centre townhall police fire_station post_office courthouse social_facility",
    },
}
OSM_KEY_GROUP = {"shop": "shop", "office": "service", "craft": "service", "healthcare": "health",
                 "historic": "landmark", "public_transport": "transport", "railway": "transport",
                 "club": "fun", "sport": "fun"}
LEISURE_FUN = {"park", "garden", "sports_centre", "stadium", "pitch", "fitness_centre", "playground",
               "swimming_pool", "water_park"}
# Named land-use areas that people go to by name (a complex, a ground), pinned at their centre.
LANDUSE_SPOT = {"commercial": ("landmark", "Commercial area"), "retail": ("shop", "Shopping area"),
                "recreation_ground": ("fun", "Recreation ground")}


def label_of(value):
    return value.replace("_", " ").replace(";", ", ").capitalize()


def osm_place(e):
    t = e.get("tags") or {}
    lon, lat = (e["lon"], e["lat"]) if "lon" in e else (e.get("center", {}).get("lon"), e.get("center", {}).get("lat"))
    if lon is None or not t.get("name"):
        return None
    group = label = None
    for g, names in OSM_GROUP["amenity"].items():
        if t.get("amenity") in names.split():
            group, label = g, label_of(t["amenity"])
    if not group:
        for key, g in OSM_KEY_GROUP.items():
            if key in t:
                group, label = g, label_of(t[key] if t[key] != "yes" else key)
                break
    if not group and t.get("tourism"):
        group = "stay" if t["tourism"] in ("hotel", "guest_house", "hostel", "motel") else "landmark"
        label = label_of(t["tourism"])
    if not group and t.get("leisure") in LEISURE_FUN:
        group, label = "fun", label_of(t["leisure"])
    if not group and t.get("building"):
        residential = t["building"] in ("apartments", "residential", "house", "dormitory")
        group, label = ("homes", "Apartments") if residential else ("landmark", "Building")
    if not group and t.get("amenity"):
        group, label = "service", label_of(t["amenity"])
    # Surat's housing societies are often mapped as a named neighbourhood point or a named
    # residential area (Green Avenue Apartments, Nandavan Society): they are homes, not districts.
    if not group and (t.get("landuse") == "residential" or
                      (t.get("place") in ("neighbourhood", "quarter", "isolated_dwelling") and HOMES.search(t["name"]))):
        group, label = "homes", "Apartments" if t.get("residential") == "apartments" else "Housing society"
    if not group and t.get("landuse") in LANDUSE_SPOT:
        group, label = LANDUSE_SPOT[t["landuse"]]
    if not group:
        return None  # district and locality names: areas, not spots
    return {"lon": lon, "lat": lat, "name": t["name"].strip(), "group": group, "label": label,
            "src": "OpenStreetMap", "addr": "", "conf": 1.0}


def overture_group(p):
    h = p.get("hierarchy") or []
    top, cat = (h[0] if h else None), p.get("category")
    if any("worship" in x or "religio" in x for x in h):
        return "worship"
    if "historic_site" in h or cat == "historic_site" or not top:
        if ROADLIKE.search(p["name"]):
            return None
        return "homes" if HOMES.search(p["name"]) else ("landmark" if top else None)
    if "financial_service" in h or cat in ("bank_or_credit_union", "atm"):
        return "money"
    return {
        "food_and_drink": "food", "shopping": "shop", "health_care": "health", "education": "school",
        "lodging": "stay", "sports_and_recreation": "fun", "arts_and_entertainment": "fun",
        "community_and_government": "civic", "cultural_and_historic": "landmark",
        "geographic_entities": "landmark", "lifestyle_services": "service", "services_and_business": "service",
        "travel_and_transportation": "service" if "travel_service" in h else "transport",
    }.get(top, "service")


SOURCE_NAME = {"meta": "Meta", "Microsoft": "Microsoft", "Foursquare": "Foursquare", "AllThePlaces": "All the Places"}


def overture_place(p):
    if p["confidence"] < MIN_PLACE_CONFIDENCE:
        return None
    group = overture_group(p)
    if not group:
        return None
    if group == "homes":
        label = "Apartments or complex"
    else:
        label = label_of(p.get("category") or (p.get("hierarchy") or ["place"])[-1])
    return {"lon": p["lon"], "lat": p["lat"], "name": p["name"], "group": group, "label": label,
            "src": "Overture (" + SOURCE_NAME.get(p.get("source"), p.get("source") or "?") + ")",
            "addr": (p.get("address") or "").strip(), "conf": p["confidence"]}


def norm(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def read_places():
    south, west, north, east = BBOX
    m_lon = 111320 * math.cos(math.radians((south + north) / 2))
    osm = [q for q in (osm_place(e) for e in (load("pois.osm.json") or {}).get("elements", [])) if q]
    ov = [q for q in (overture_place(p) for p in (load("places-overture.json") or {}).get("places", [])) if q]
    kept, dropped = [], 0
    # OpenStreetMap first, then Overture by confidence: a place with the same name within
    # 80 m of one already kept is the same place.
    for q in osm + sorted(ov, key=lambda q: -q["conf"]):
        if not (west <= q["lon"] <= east and south <= q["lat"] <= north):
            continue
        twin = next((k for k in kept if norm(k["name"]) == norm(q["name"]) and
                     math.hypot((k["lon"] - q["lon"]) * m_lon, (k["lat"] - q["lat"]) * M_LAT) < 80), None)
        if twin:
            twin["addr"] = twin["addr"] or q["addr"]
            dropped += 1
            continue
        kept.append(q)
    kept.sort(key=lambda q: (GROUPS.index(q["group"]), -q["conf"]))
    print(f"places: {len(osm)} from OpenStreetMap, {len(ov)} from Overture, {dropped} duplicates dropped, "
          f"{len(kept)} kept")
    return [[round(q["lon"], 6), round(q["lat"], 6), q["name"], q["group"], q["label"], q["src"], q["addr"],
             round(q["conf"], 2)] for q in kept]


def main():
    seen, features = set(), []
    counts = {"building": 0, "line": 0, "area": 0}
    files, buildings = [], []
    for name, data in map_files():
        files.append(name)
        reader = read_geojson if data.get("type") == "FeatureCollection" else read_overpass
        for osm_id, tags, (shape, geom) in reader(data):
            if osm_id in seen:
                continue
            kind = kind_of(tags, shape == "poly")
            if kind is None:
                continue
            props = {k: tags[k] for k in KEEP if k in tags}
            props["@id"] = osm_id
            if kind == "building":
                # Outlines go in whole, exactly as mapped.
                polys = [[rounded(r) for r in poly] for poly in geom]
                g = {"type": "MultiPolygon", "coordinates": polys} if len(polys) > 1 else \
                    {"type": "Polygon", "coordinates": polys[0]}
                buildings.append((props, polys))
            elif shape == "poly":
                polys = []
                for poly in geom:
                    outer = clip_ring(poly[0])
                    if not outer:
                        continue
                    holes = [h for h in (clip_ring(r) for r in poly[1:]) if h]
                    polys.append([rounded(outer)] + [rounded(h) for h in holes])
                if not polys:
                    continue
                g = {"type": "MultiPolygon", "coordinates": polys}
            else:
                lines = clip_line(geom)
                if not lines:
                    continue
                g = {"type": "MultiLineString", "coordinates": [rounded(p) for p in lines]}
            seen.add(osm_id)
            counts[kind] += 1
            features.append({"type": "Feature", "properties": props, "geometry": g})

    measured = google_heights(buildings, (load("google-heights.json") or {}).get("heights", {}))
    grid = load("heights.json")
    estimated = estimate_heights(buildings, HeightGrid(grid)) if grid else 0
    trees = read_trees()
    places = read_places()

    payload = {
        "type": "FeatureCollection",
        "bbox": [BBOX[1], BBOX[0], BBOX[3], BBOX[2]],  # GeoJSON order: west, south, east, north
        "attribution": "Map data (c) OpenStreetMap contributors, ODbL",
        "sources": files + sorted(n for n in SPECIAL if os.path.exists(os.path.join(DATA, n))),
        "features": features,
        "trees": trees,
        "places": places,
    }
    text = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")

    with open(PAGE, encoding="utf-8") as fh:
        page = fh.read()
    block = re.compile(r'(<script type="application/json" id="osm-data">)(.*?)(</script>)', re.S)
    if not block.search(page):
        sys.exit("index.html has no <script id=\"osm-data\"> block")
    page = block.sub(lambda m: m.group(1) + text + m.group(3), page, count=1)
    with open(PAGE, "w", encoding="utf-8") as fh:
        fh.write(page)
    print(f"{counts['building']} buildings ({measured} with Google's heights, {estimated} from the GHSL grid), {counts['line']} "
          f"roads/railways/waterways, {counts['area']} green and water areas, {len(trees)} trees, "
          f"{len(places)} places -> index.html ({len(page) / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
