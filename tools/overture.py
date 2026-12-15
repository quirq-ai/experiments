"""Pull every Overture Maps building in the Surat box.

    python -I tools/overture.py 2026-11-18.0 /some/new/folder/overture-raw.geojson

Needs DuckDB (pip install duckdb). Reads Overture's public S3 bucket, only the parts that
cover the box. Then run tools/merge_overture.py to keep the ones OpenStreetMap lacks.
"""
import duckdb, json, sys
rel, out = sys.argv[1], sys.argv[2]
S, W, N, E = 21.1605, 72.7907, 21.1896, 72.8217
con = duckdb.connect()
for sql in ("INSTALL spatial", "LOAD spatial", "INSTALL httpfs", "LOAD httpfs", "SET s3_region='us-west-2'"):
    con.execute(sql)
src = f"read_parquet('s3://overturemaps-us-west-2/release/{rel}/theme=buildings/type=building/*', hive_partitioning=1)"
cols = con.execute(f"DESCRIBE SELECT * FROM {src} LIMIT 0").fetchall()
print("columns:", [(c[0], c[1][:40]) for c in cols])
geomtype = dict((c[0], c[1]) for c in cols)["geometry"]
g = "geometry" if "GEOMETRY" in geomtype.upper() else "ST_GeomFromWKB(geometry)"
rows = con.execute(f"""
  SELECT id, names.primary, height, num_floors, class, subtype, sources[1].dataset, sources[1].record_id, ST_AsGeoJSON({g})
  FROM {src}
  WHERE bbox.xmin < {E} AND bbox.xmax > {W} AND bbox.ymin < {N} AND bbox.ymax > {S}
""").fetchall()
feats = []
for oid, name, h, floors, cls, sub, ds, rec, geo in rows:
    p = {"@id": f"overture/{oid}", "source": ds, "record": rec, "building": cls or sub or "yes"}
    if name: p["name"] = name
    if h: p["height"] = str(round(h, 1))
    if floors: p["building:levels"] = str(floors)
    feats.append({"type": "Feature", "properties": p, "geometry": json.loads(geo)})
json.dump({"type": "FeatureCollection", "release": rel, "features": feats}, open(out, "w"))
import collections
print(len(feats), "buildings;", collections.Counter(f["properties"]["source"] for f in feats).most_common(),
      "| with height:", sum("height" in f["properties"] for f in feats), "| with floors:", sum("building:levels" in f["properties"] for f in feats))
