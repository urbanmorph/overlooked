"""Issue #29 step 1: does a shared biogeographic province or zone rank the true species higher among its congeners?
Run: data/model_check/.venv/bin/python experiments/corpus_v0/relatives_rank.py
Time split: places and latest years known from research-grade iNaturalist records before 2024; tested on records
from 2024 on. Candidates: every species of the genus on the master list (7 Dec 2026)."""
from pathlib import Path

import duckdb

R = str(Path(__file__).resolve().parents[2]) + "/"
GROUPS = ['Spiders & kin', 'Butterflies', 'Dragonflies', 'Reptiles', 'Amphibians', 'Moths', 'Beetles', 'Bees, wasps & ants']
c = duckdb.connect()
c.sql("INSTALL spatial; LOAD spatial")
c.sql(f"CREATE TABLE z AS SELECT prov_code, zone_code, geometry FROM '{R}data/ref/Biogeographic_Zones.parquet'")
c.sql(f"""CREATE TABLE r AS SELECT "group" g, species, split_part(species,' ',1) genus, year(eventDate::DATE) y,
          decimalLongitude lon, decimalLatitude lat FROM '{R}data/corpus_v0/matched.parquet'
          WHERE "group" IN {tuple(GROUPS)} AND decimalLatitude IS NOT NULL AND try_cast(eventDate AS DATE) IS NOT NULL""")
c.sql("""CREATE TABLE rz AS SELECT r.*, z.prov_code prov, z.zone_code zn FROM r JOIN z
         ON lon BETWEEN ST_XMin(z.geometry) AND ST_XMax(z.geometry) AND lat BETWEEN ST_YMin(z.geometry) AND ST_YMax(z.geometry)
         AND ST_Contains(z.geometry, ST_Point(lon, lat))""")
c.sql(f"CREATE TABLE m AS SELECT DISTINCT name, split_part(name,' ',1) genus FROM '{R}data/corpus_v0/master/layers_master_2026-12-07_20261213T021814Z.parquet'")
c.sql("""CREATE TABLE known AS SELECT species AS name, list(DISTINCT prov) provs, list(DISTINCT zn) zones, max(y) AS last
         FROM rz WHERE y < 2024 GROUP BY 1""")
# Candidates per genus with their pre-2024 knowledge.
c.sql("CREATE TABLE cand AS SELECT m.genus, m.name, k.provs, k.zones, k.last FROM m LEFT JOIN known k USING (name)")
c.sql("""CREATE TABLE t AS SELECT row_number() OVER () id, g, species, genus, prov, zn FROM rz
         WHERE y >= 2024 AND species IN (SELECT name FROM m)
           AND genus IN (SELECT genus FROM m GROUP BY 1 HAVING count(*) >= 2)""")
# Group keys: 0 same place, 1 known elsewhere, 2 no place on record (and variant: unknown before elsewhere).
c.sql("""CREATE TABLE x AS SELECT t.id, t.g, t.species, c.name,
           c.name = t.species AS hit,
           coalesce(c.last, 0) AS last,
           CASE WHEN list_contains(c.provs, t.prov) THEN 0 WHEN c.provs IS NULL THEN 2 ELSE 1 END kp,
           CASE WHEN list_contains(c.zones, t.zn) THEN 0 WHEN c.zones IS NULL THEN 2 ELSE 1 END kz
         FROM t JOIN cand c USING (genus)""")
orders = {
    "now: latest record, name": "last DESC, name",
    "province: same, elsewhere, none": "kp, last DESC, name",
    "province: same, none, elsewhere": "CASE kp WHEN 2 THEN 1 WHEN 1 THEN 2 ELSE 0 END, last DESC, name",
    "zone: same, elsewhere, none": "kz, last DESC, name",
}
for o, by in orders.items():
    c.sql(f"CREATE OR REPLACE TABLE rk_{abs(hash(o))} AS SELECT id, g, species, rk FROM (SELECT *, row_number() OVER (PARTITION BY id ORDER BY {by}) rk FROM x) WHERE hit")
print("test records", c.sql("SELECT g, count(*), count(DISTINCT species), round(avg(n)) FROM t JOIN (SELECT genus, count(*) n FROM m GROUP BY 1) USING (genus) GROUP BY 1 ORDER BY 2 DESC").fetchall())
print("true species unseen before 2024 (no place known):", c.sql("SELECT round(100*avg((k.name IS NULL)::int),1) FROM t LEFT JOIN known k ON k.name=t.species").fetchone())
for g in GROUPS + ['ALL']:
    w = "" if g == 'ALL' else f"WHERE g = '{g.replace(chr(39), chr(39)*2)}'"
    line = []
    for o in orders:
        top1, top3, mrr, sp = c.sql(f"""SELECT round(100*avg((rk=1)::int)), round(100*avg((rk<=3)::int)), round(avg(1/rk),3),
              (SELECT round(avg(t1),3) FROM (SELECT species, avg(1/rk) t1 FROM rk_{abs(hash(o))} {w} GROUP BY 1))
              FROM rk_{abs(hash(o))} {w}""").fetchone()
        line.append(f"{o}: top1 {top1}% top3 {top3}% MRR {mrr} (per species {sp})")
    print(f"\n{g}"); print("\n".join("  " + l for l in line))
