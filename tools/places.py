"""Pull every Overture Maps place (shops, clinics, schools, banks and so on) in the box.

    python -I tools/places.py 2026-11-18.0

Overture gathers places from Meta, Microsoft, Foursquare and others. This keeps each one's
name, category, confidence and street address, and writes data/places-overture.json.
tools/build.py merges them with the OpenStreetMap places in data/pois.osm.json.

Needs DuckDB (pip install duckdb).
"""
import collections
import json
import os
import sys

import duckdb

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build  # noqa: E402

OUT = os.path.join(build.DATA, "places-overture.json")


def main():
    rel = sys.argv[1]
    S, W, N, E = build.BBOX
    con = duckdb.connect()
    for sql in ("INSTALL spatial", "LOAD spatial", "INSTALL httpfs", "LOAD httpfs", "SET s3_region='us-west-2'"):
        con.execute(sql)
    src = (f"read_parquet('s3://overturemaps-us-west-2/release/{rel}/theme=places/type=place/*', "
           "hive_partitioning=1)")
    rows = con.execute(f"""
      SELECT id, names.primary, basic_category, taxonomy.hierarchy, confidence, sources[1].dataset,
             addresses[1].freeform, ST_X(geometry), ST_Y(geometry)
      FROM {src}
      WHERE bbox.xmin < {E} AND bbox.xmax > {W} AND bbox.ymin < {N} AND bbox.ymax > {S}
    """).fetchall()
    places = []
    for oid, name, basic, hier, conf, ds, addr, lon, lat in rows:
        if not name or not (W <= lon <= E and S <= lat <= N):
            continue
        places.append({"id": oid, "name": name.strip(), "category": basic, "hierarchy": hier or [],
                       "confidence": round(conf, 3), "source": ds, "address": addr,
                       "lon": round(lon, 6), "lat": round(lat, 6)})
    json.dump({"release": rel, "places": places}, open(OUT, "w"), ensure_ascii=False, separators=(",", ":"))
    print(len(places), "places;", collections.Counter(p["source"] for p in places).most_common(),
          "->", os.path.relpath(OUT))


if __name__ == "__main__":
    main()
