"""Master list: every species documented from India, with the sources that list it.

Per species (and per state where the place is known) we track two things: an open record, and the IUCN category.
  documented  on the list of any source: ZSI checklists, BSI checklists, Kew WCVP (plants native to India),
              new species since 2007 (Plazi, BSI Plant Discoveries, ZSI Animal Discoveries), or an open record
  observed    an open record: a record anyone can check online. A GBIF record of any kind (photo, sighting,
              specimen, sound, DNA sample, record cited from a paper), or an iNaturalist research-grade
              observation. This is the standard of GBIF, which takes only research grade from iNaturalist.
An iNaturalist "needs ID" observation is not an open record of its species: the name waits for a second person.
A species named only in such observations is not on the list (status 2); its observations still count as waiting.
A checklist entry is not an observation: a species only on checklists is "documented, no open record yet".

Names: every name is matched to the Catalogue of Life (eXtended Release, the taxonomy of GBIF's SQL
downloads): GBIF species keys as they are, ZSI's own Catalogue of Life match, then exact names, then
GBIF's name match against the Catalogue of Life (one request per name, cached in R2 cache/master/).
A name that does not match stays on the list with the label "name not matched".

Inputs (all optional except the snapshot):
  snapshot      snapshots/<run>/{species,ledger,species_decade}.parquet (+ unlocated when built)
  ZSI           data/fnf/zsi/zsi_checklist_matched.csv, else R2 cache/master/zsi_checklist.csv
  WCVP          data/fnf/wcvp/wcvp_india.parquet, else R2 cache/master/wcvp_india.parquet
  BSI checklist data/bsi/bsi_checklist.csv, else R2 cache/bsi/bsi_checklist.csv
  iNaturalist   layers/inat/<period>/species_counts.json (species per state, research grade and needs ID),
                genus_counts.json (genera of observations named only to genus), coarse_counts.json (named only above genus)
  new species   layers/newspecies/<period>/new_species.json
  IUCN          the Red List checklist on GBIF (pipeline/iucn.py)
  described     Catalogue of Life authorship and Kew WCVP years (pipeline/described.py), R2 cache/described/

Output: data/layers/master/<period>/. With --publish, R2 layers/master/<period>/<build>/ (one folder per build, never
changed after), then layers/master/<period>/current.json and layers/master/latest.json name it.
  master.parquet        one row per species on the list: key, name, group, sources[], observed (an open record), iucn,
                        labels[], states_observed[] (states with an open record), year (described), authority
  master_state.parquet  one row per species x state with an observation
  summary.json          totals by group and by state x group
  review/names.json     names to check, for people who know a group (pipeline/name_review.py)
  g/<gi>.json           all species of a group
  search/<p>.json       search index, one file per two-letter name prefix; search/places.json
  mcp/                  rows.bin, text.txt, meta.json: every species on the list for the agent server (/mcp)
  d/<district>.json     species with a GBIF record placed in the district (first, latest year, records); d/places.json
  sitemaps/             species-<i>.xml: every species page, for search engines (served at /sitemaps/)

Usage:
  python -m pipeline.master seed                                 # local machine: ZSI and WCVP files to R2 cache/master/
  python -m pipeline.master [--snapshot 2026-10] [--minutes 60] [--publish]
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import time
import unicodedata
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

import duckdb
import requests

from pipeline import (
    biogeo,
    described,
    ebird_india,
    gbif,
    griis,
    health,
    inat_names,
    iucn,
    name_review,
    r2,
    reptiledb,
    soib,
    unlocated,
    util,
    world,
)
from pipeline.boundaries import title
from pipeline.gbif import NEW_SPECIES_FROM
from pipeline.groups import GROUP_SQL, GROUPS
from pipeline.layer_newspecies import expand, gbif_match
from pipeline.pictures import capitalise
from pipeline.r2 import sha256
from pipeline.site_data import RIGHTS, shard_of
from pipeline.util import dump, first, now, period, value

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "cache" / "master"
LAYERS = ROOT / "data" / "layers"
SNAPSHOTS = ROOT / "data" / "snapshots"
ZSI_LOCAL = ROOT / "data" / "fnf" / "zsi" / "zsi_checklist_matched.csv"
WCVP_LOCAL = ROOT / "data" / "fnf" / "wcvp" / "wcvp_india.parquet"
BSI_LOCAL = ROOT / "data" / "bsi" / "bsi_checklist.csv"
MATCH_KEY = "cache/master/gbif_match.json"
SEED_MATCH_KEYS = ["cache/newspecies/gbif_match.json"]   # earlier matches, read only
CHECKPOINT = 600  # seconds between saves of the match cache
RETRIES, BACKOFF = 5, 30  # GBIF match: tries per name, and names failing in a row before stopping; seconds
WORKERS = 4  # GBIF match requests at once

SOURCES = ["ZSI", "BSI", "WCVP", "GBIF", "iNaturalist", "Plazi", "IUCN", "Lichens", "Bryophytes", "Spiders", "Birds"]
REPTILE_GROUPS = ("Reptiles",)   # the groups the Reptile Database's English names may name (pipeline/reptiledb.py)
# The groups before the plants (groups.py order). Only these take a longer name to tell a genus' species apart
# (english_names): plant names on the list are often crops (Garlic, Potato), whose plain name is the usual one.
ANIMAL_GROUPS = tuple(GROUPS[:GROUPS.index("Plants: orchids")])
SOURCE_ORDER = " ".join(f"WHEN '{s}' THEN {i}" for i, s in enumerate(SOURCES))   # SQL: CASE source ... END
LABELS = [
    ("rg", "Research grade (iNaturalist)", "id"),
    ("nid", "Needs ID (iNaturalist)", "id"),
    ("ho", "Human observation", "id"),
    ("sp", "Specimen", "id"),
    ("pap", "From a paper", "id"),
    ("dna", "DNA sequence or sample", "id"),
    ("mo", "Machine observation", "id"),
    ("oc", "Other record (kind not given)", "id"),
    ("chk", "Checklist only", "id"),
    ("lm", "No exact location", "other"),
    ("do", "DNA only", "other"),
    ("end", "Endemic to India", "other"),
    ("nra", "No record since it was described", "other"),
    ("nm", "Name not matched", "other"),
    ("vn", "Recorded under the name as published", "other"),
    ("lnc", "Records with no coordinates", "other"),
    ("lco", "Records with coordinates uncertain by more than 25 km", "other"),
    ("lfl", "Records with coordinates that GBIF marks as possibly wrong", "other"),
    ("lgo", "Only GBIF records with no exact location", "other"),
    ("int", "Introduced in India (GRIIS India)", "other"),
    # pipeline/world.py: one thin line of evidence from India, many records elsewhere, none nearby (issue #28).
    ("frc", "Records need a check: one line of evidence from India, and many records only far away", "other"),
]
# Sources that give a species for India by listing it: a species on one of them is never held back by the evidence
# rule (world.RULE), nor is one a source marks endemic to India.
LIST_SOURCES = ("ZSI", "BSI", "WCVP", "Plazi", "Lichens", "Bryophytes", "Spiders", "Birds")
# Query L: why a record cannot go in a district.
PROBLEM_LABEL = {"none": "lnc", "coarse": "lco", "issue": "lfl"}
CODES = [c for c, _, _ in LABELS]
# NE = not assessed. EW and EX come last so the first seven indices stay fixed.
IUCN_CATS = ["CR", "EN", "VU", "NT", "LC", "DD", "NE", "EW", "EX"]
THREATENED = ("CR", "EN", "VU")
IUCN_TRENDS = ("Increasing", "Stable", "Decreasing")   # a known trend; IUCN's "Unknown" is not
BASIS_LABEL = {"HUMAN_OBSERVATION": "ho", "OBSERVATION": "ho", "PRESERVED_SPECIMEN": "sp", "MATERIAL_CITATION": "pap",
               "MATERIAL_SAMPLE": "dna", "MACHINE_OBSERVATION": "mo", "OCCURRENCE": "oc"}

# Classification hints from a ZSI checklist file name: (pattern, kingdom, phylum, class, order).
# Used only when the name has no better classification (GBIF, GBIF match, IUCN, genus or family lookup).
ZSI_HINTS = [
    (r"AVES", "Animalia", "Chordata", "Aves", None),
    (r"MAMMALIA", "Animalia", "Chordata", "Mammalia", None),
    (r"REPTILIA", "Animalia", "Chordata", "Reptilia", None),
    (r"AMPHIBIA", "Animalia", "Chordata", "Amphibia", None),
    (r"PISCES", "Animalia", "Chordata", "Actinopterygii", None),
    (r"ODONATA", "Animalia", "Arthropoda", "Insecta", "Odonata"),
    (r"COLEOPTERA", "Animalia", "Arthropoda", "Insecta", "Coleoptera"),
    (r"LEPIDOPTERA", "Animalia", "Arthropoda", "Insecta", "Lepidoptera"),
    (r"DIPTERA", "Animalia", "Arthropoda", "Insecta", "Diptera"),
    (r"HYMENOPTERA", "Animalia", "Arthropoda", "Insecta", "Hymenoptera"),
    (r"HEMIPTERA", "Animalia", "Arthropoda", "Insecta", "Hemiptera"),
    (r"BLATTODEA|MANTODEA|ORTHOPTERA|PHASMIDA|DERMAPTERA|THYSANOPTERA|PSOCOPTERA|TRICHOPTERA|EPHEMEROPTERA|"
     r"PLECOPTERA|NEUROPTERA|MEGALOPTERA|RAPHIDIOPTERA|STREPSIPTERA|MECOPTERA|SIPHONAPTERA|MALLOPHAGA|"
     r"PHTHIRAPTERA|EMBIOPTERA|ARCHAEOGNATHA|ZYGENTOMA", "Animalia", "Arthropoda", "Insecta", None),
    (r"ARACHNIDA|SCORPIONES", "Animalia", "Arthropoda", "Arachnida", None),
    (r"MOLLUSCA", "Animalia", "Mollusca", None, None),
    (r"BRACHYUR|ANOMURA|DECAPODA|AMPHIPODA|ISOPODA|STOMATOPODA|MYSIDA|TANAIDACEA|CUMACEA|EUPHASIACEA|BATHYNELLACEA",
     "Animalia", "Arthropoda", "Malacostraca", None),
    (r"PROTISTA|PROTISTTA|CILIOPHORA|FORAMINIFERA", "Protozoa", None, None, None),
]
# iNaturalist iconic group -> (kingdom, phylum, class).
INAT_HINTS = {"Plantae": ("Plantae", None, None), "Insecta": ("Animalia", "Arthropoda", "Insecta"),
              "Aves": ("Animalia", "Chordata", "Aves"), "Mammalia": ("Animalia", "Chordata", "Mammalia"),
              "Reptilia": ("Animalia", "Chordata", "Reptilia"), "Amphibia": ("Animalia", "Chordata", "Amphibia"),
              "Actinopterygii": ("Animalia", "Chordata", "Actinopterygii"),
              "Arachnida": ("Animalia", "Arthropoda", "Arachnida"), "Mollusca": ("Animalia", "Mollusca", None),
              "Fungi": ("Fungi", None, None), "Animalia": ("Animalia", None, None),
              "Chromista": ("Chromista", None, None), "Protozoa": ("Protozoa", None, None)}
# Group for a genus that has no species on the list, from its iNaturalist iconic group.
ICONIC_GROUP = {"Aves": "Birds", "Reptilia": "Reptiles", "Amphibia": "Amphibians", "Actinopterygii": "Fish",
                "Insecta": "Insects: other", "Arachnida": "Spiders & other arachnids", "Mollusca": "Molluscs",
                "Mammalia": "Mammals: other (whales, dolphins...)", "Plantae": "Plants: other flowering plants & conifers",
                "Fungi": "Fungi"}
# BSI checklist group text -> (kingdom, phylum, class).
BSI_HINTS = [(r"lichen", "Fungi", "Ascomycota", "Lecanoromycetes"), (r"fung", "Fungi", None, None),
             (r"bryo|moss|liverwort|hornwort", "Plantae", "Bryophyta", None),
             (r"alga|diatom", "Plantae", "Chlorophyta", None),
             (r"pterido|fern|lycophyt", "Plantae", "Tracheophyta", "Polypodiopsida"),
             (r"", "Plantae", "Tracheophyta", None)]


def prefix(name):
    """Search file for a name: its first two letters, lower case ASCII; anything else is '_'."""
    p = "".join(c if "a" <= c <= "z" else "_" for c in (name or "").lower()[:2])
    return p.ljust(2, "_")


def hint_row(hints, text):
    """First matching hint for a text, or Nones."""
    for pattern, *cls in hints:
        if re.search(pattern, text or "", re.I):
            return cls
    return [None] * len(hints[0][1:])


# ---------------------------------------------------------------- inputs

def zsi_derived(src: Path, dest: Path):
    """The columns of the ZSI checklist the master list needs, from fnf's matched file."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    duckdb.sql(f"""
        COPY (SELECT checklist, family, name, rank, authority, mark, col_accepted_id, col_accepted_name, col_family, match_type,
                     coalesce(needs_review, 'false') AS needs_review
              FROM read_csv('{src}', header = true, all_varchar = true) ORDER BY checklist, name)
        TO '{dest}' (HEADER)
    """)
    return dest


def zsi_input(s3):
    dest = CACHE / "zsi_checklist.csv"
    if ZSI_LOCAL.exists():
        return zsi_derived(ZSI_LOCAL, dest)
    return r2.fetch(s3, "cache/master/zsi_checklist.csv", dest)


def wcvp_input(s3):
    return WCVP_LOCAL if WCVP_LOCAL.exists() else r2.fetch(s3, "cache/master/wcvp_india.parquet", CACHE / "wcvp_india.parquet")


def wcvp_ranges_input(s3):
    """Kew's native ranges (pipeline/wcvp_ranges.py, run by hand when Kew publishes a new release): R2's copy."""
    from pipeline import wcvp_ranges
    return r2.fetch(s3, wcvp_ranges.TABLE_KEY, CACHE / "wcvp_ranges.parquet")


# Tables that their own jobs build and keep in R2: R2's copy (a local one can be out of date), in the module's own
# cache folder; the local copy when R2 has none or there is no R2.

def globi_input(s3):
    """GloBI's species table (pipeline/globi.py)."""
    from pipeline import globi
    return r2.fetch(s3, globi.R2_PREFIX + "species.parquet", globi.CACHE / "species.parquet")


def globi_edges_input(s3):
    """GloBI's partner table (pipeline/globi.py edges.parquet)."""
    from pipeline import globi
    return r2.fetch(s3, globi.R2_PREFIX + "edges.parquet", globi.CACHE / "edges.parquet")


def lichens_input(s3):
    """The lichen checklist table (pipeline/lichens.py)."""
    from pipeline import lichens
    return r2.fetch(s3, lichens.R2_DIR + lichens.TABLE, lichens.CACHE / lichens.TABLE)


ZOTERO_MINUTES = 20   # the bird bibliography's pass at most this long per run; the next run continues


def zotero_input_refreshed(http, s3):
    """The bird bibliography brought up to date (pipeline/zotero.py), else the last table in R2."""
    from pipeline import zotero
    try:
        return zotero.refresh(http, s3, deadline=time.monotonic() + ZOTERO_MINUTES * 60)
    except Exception as e:  # noqa: BLE001 - any failure: last week's table
        print(f"zotero: not refreshed ({e}); using the copy in R2", flush=True)
        return zotero_input(s3)


def zotero_input(s3):
    """The bird bibliography's table (pipeline/zotero.py)."""
    from pipeline import zotero
    return r2.fetch(s3, zotero.R2_DIR + zotero.TABLE, zotero.CACHE / zotero.TABLE)


def iucn_detail_input(s3):
    """Population trends and ranges from IUCN's assessments (pipeline/iucn_api.py, monthly on Actions)."""
    from pipeline import iucn_api
    return r2.fetch(s3, iucn_api.R2_PREFIX + "iucn_detail.parquet", iucn_api.CACHE / "iucn_detail.parquet")


def birds_input(s3):
    """The bird checklist table (pipeline/birds.py)."""
    from pipeline import birds
    return r2.fetch(s3, birds.R2_DIR + birds.TABLE, birds.CACHE / birds.TABLE)


def spiders_input(s3):
    """The spider checklist table (pipeline/spiders.py)."""
    from pipeline import spiders
    return r2.fetch(s3, spiders.R2_DIR + spiders.TABLE, spiders.CACHE / spiders.TABLE)


def bryophytes_input(s3):
    """The bryophyte checklist table (pipeline/bryophytes.py)."""
    from pipeline import bryophytes
    return r2.fetch(s3, bryophytes.R2_DIR + bryophytes.TABLE, bryophytes.CACHE / bryophytes.TABLE)


def bsi_monographs_input(s3):
    """BSI's regional and family books (pipeline/bsi_monographs.py): the local table, else R2's."""
    local = BSI_LOCAL.with_name("bsi_monographs.csv")
    return local if local.exists() else r2.fetch(s3, "cache/bsi/bsi_monographs.csv", CACHE / "bsi_monographs.csv")


EVIDENCE_MINUTES = 40   # Wikidata requests at most this long per run; the next run continues


def evidence_input(http, s3, paths, prev):
    """pipeline/evidence.py's tables (species.parquet, bold_india.csv) for the species of the snapshot and of the
    previous list: refreshed, else R2's last copies (None, None when there are none)."""
    from pipeline import evidence
    keys = {k for (k,) in duckdb.sql(f"SELECT DISTINCT species_key FROM '{paths['species']}'").fetchall()}
    if prev:
        keys |= {k for (k,) in duckdb.sql(f"SELECT key FROM '{prev['parquet']}' WHERE key IS NOT NULL").fetchall()}
    try:
        return evidence.refresh(http, s3, sorted(k for k in keys if k),
                                deadline=time.monotonic() + EVIDENCE_MINUTES * 60)
    except Exception as e:  # noqa: BLE001 - any failure: last week's tables
        print(f"evidence: not refreshed ({e}); using the copies in R2", flush=True)
        return (r2.fetch(s3, evidence.R2_DIR + "species.parquet", CACHE / "evidence.parquet"),
                r2.fetch(s3, evidence.R2_DIR + "bold_india.csv", CACHE / "bold_india.csv"))


PICTURES_MINUTES = 30   # picture requests at most this long per run; the next run continues


def pictures_input(http, s3, prev):
    """pipeline/pictures.py's table for the species of the previous list: refreshed, else R2's last copy."""
    from pipeline import pictures
    try:
        if not prev:
            print("pictures: no previous list to take the names from; using the copy in R2", flush=True)
            return r2.fetch(s3, pictures.R2_DIR + pictures.TABLE, CACHE / "pictures.parquet")
        corpus = pictures.CACHE / pictures.CORPUS
        r2.fetch(s3, pictures.R2_DIR + pictures.CORPUS, corpus)
        rows = duckdb.sql(f"SELECT key, name FROM '{prev['parquet']}' WHERE key IS NOT NULL ORDER BY key").fetchall()
        return pictures.refresh(http, s3, rows, corpus, deadline=time.monotonic() + PICTURES_MINUTES * 60)
    except Exception as e:  # noqa: BLE001 - any failure: last week's table
        print(f"pictures: not refreshed ({e}); using the copy in R2", flush=True)
        return r2.fetch(s3, pictures.R2_DIR + pictures.TABLE, CACHE / "pictures.parquet")


WORLD_MINUTES = 30   # GBIF requests for records outside India at most this long per run; the next run continues


def world_input(http, s3):
    """pipeline/world.py's table, after asking the species the last build wanted: refreshed, else R2's last copy."""
    try:
        return world.refresh(http, s3, deadline=time.monotonic() + WORLD_MINUTES * 60)
    except Exception as e:  # noqa: BLE001 - any failure: the last table
        print(f"world: not refreshed ({e}); using the copy in R2", flush=True)
        return r2.fetch(s3, world.R2_DIR + "world.parquet", CACHE / "world.parquet")


def bsi_input(s3):
    return BSI_LOCAL if BSI_LOCAL.exists() else r2.fetch(s3, "cache/bsi/bsi_checklist.csv", CACHE / "bsi_checklist.csv")


def seed(s3):
    """Local machine only: copy the ZSI and WCVP inputs (not in git, not on Actions) to R2 cache/master/."""
    sent = r2.sync_file(s3, zsi_derived(ZSI_LOCAL, CACHE / "zsi_checklist.csv"), "cache/master/zsi_checklist.csv",
                        immutable=False)
    sent += r2.sync_file(s3, WCVP_LOCAL, "cache/master/wcvp_india.parquet", immutable=False)
    print(f"seeded R2 cache/master/: {sent} of 2 files uploaded (the rest were already there)")


def snapshot_input(s3, run_id):
    """Paths of the snapshot files; missing ones are fetched from R2 snapshots/<run>/."""
    folder = SNAPSHOTS / run_id
    paths = {}
    for name in ("species", "ledger", "species_decade", "unlocated", "species_places", "species_zones"):
        p = folder / f"{name}.parquet"
        if not p.exists() and s3:
            r2.fetch(s3, f"snapshots/{run_id}/{name}.parquet", p)
        paths[name] = p if p.exists() else None
    missing = [n for n in ("species", "ledger", "species_decade") if not paths[n]]
    if missing:
        raise SystemExit(f"snapshot {run_id}: {missing} not found locally or in R2")
    if not paths["unlocated"]:
        print(f"warning: snapshot {run_id} has no unlocated.parquet; GBIF records that cannot go in a district count nowhere",
              flush=True)
    return paths


def layer_input(s3, layer, field, filename):
    """The newer of the newest local layers/<layer>/<period>/<filename> (one not yet published) and the one R2
    layers/<layer>/latest.json names; an old local copy never hides a newer published one."""
    local = sorted((LAYERS / layer).glob(f"*/{filename}"))
    latest = r2.get_json(s3, f"layers/{layer}/latest.json") if s3 else None
    period = latest and (latest.get("period") or latest.get("month"))
    if local and (not latest or not latest.get(field) or local[-1].parent.name >= period):
        return json.loads(local[-1].read_text()), local[-1].parent.name
    if latest and latest.get(field):
        return r2.get_json(s3, latest[field]), period
    return None, None


# ---------------------------------------------------------------- loading

NAMES_COLS = ("source VARCHAR, name VARCHAR, key VARCHAR, kingdom VARCHAR, phylum VARCHAR, class VARCHAR, "
              "\"order\" VARCHAR, family VARCHAR, genus VARCHAR, grp VARCHAR, endemic BOOLEAN, new BOOLEAN, tier INTEGER")
EVIDENCE_COLS = ("source VARCHAR, name VARCHAR, key VARCHAR, state_lgd INTEGER, label VARCHAR, "
                 "observed BOOLEAN, located BOOLEAN, year INTEGER")
# Canonical "Genus epithet": subgenus in brackets dropped, infraspecific part dropped.
BINOMIAL = """CREATE OR REPLACE MACRO binomial(s) AS coalesce(nullif(regexp_extract(
                  regexp_replace(trim(s), '\\s*\\([A-Z][a-z]+\\)', ''), '^([A-Z][a-z-]+ (× ?)?[a-z][a-z-]+)', 1), ''),
              nullif(trim(s), ''))"""


def start(con):
    """Empty tables every loader appends to.
    names_in: one row per source x name (documentation), with what is known of the classification.
      tier: how good the classification is (0 = GBIF's own; 5 = a hint from the source).
    evidence: observations. observed: an open record (false for iNaturalist needs ID). state_lgd NULL = India,
      place not known. year: the latest year of the records behind the row, when known."""
    con.sql(BINOMIAL)
    con.sql(f"CREATE OR REPLACE TABLE names_in ({NAMES_COLS})")
    con.sql(f"CREATE OR REPLACE TABLE evidence ({EVIDENCE_COLS})")
    con.sql("CREATE OR REPLACE TABLE alias (name VARCHAR, key VARCHAR, display VARCHAR, prio INTEGER)")
    con.sql("CREATE OR REPLACE TABLE inat_wait (name VARCHAR, raw VARCHAR, state_lgd INTEGER, taxon BIGINT, n BIGINT)")
    con.sql("CREATE OR REPLACE TABLE inat_genus (genus VARCHAR, state_lgd INTEGER, taxon BIGINT, n BIGINT, iconic VARCHAR)")
    con.sql("CREATE OR REPLACE TABLE ns_info (name VARCHAR, year INTEGER, paper VARCHAR)")
    con.sql("CREATE OR REPLACE TABLE inat_rg (name VARCHAR, n BIGINT)")   # research-grade observations in India
    con.sql("CREATE OR REPLACE TABLE gbif_n (key VARCHAR, n BIGINT)")     # GBIF records from India
    for t in ("col_year (id VARCHAR", "zsi_year (name VARCHAR", "wcvp_year (name VARCHAR"):
        con.sql(f"CREATE OR REPLACE TABLE {t}, year INTEGER, authority VARCHAR)")


def insert(con, table, select, cols, rows):
    """Insert Python rows through an Arrow table (DuckDB's executemany goes row by row, and is slow)."""
    import pyarrow as pa
    con.register("py_rows", pa.table({c: [r[i] for r in rows] for i, c in enumerate(cols)}))
    con.sql(f"INSERT INTO {table} {select} FROM py_rows")
    con.unregister("py_rows")


def load_gbif(con, paths):
    """GBIF species (records with coordinates), their kinds of record, states, and records that cannot go in a district."""
    basis = " ".join(f"WHEN '{b}' THEN '{c}'" for b, c in BASIS_LABEL.items())
    con.sql(f"""INSERT INTO names_in SELECT 'GBIF', name, species_key, kingdom, phylum, class, "order", family, genus,
                NULL, false, false, 0 FROM '{paths["species"]}'""")
    con.sql(f"""INSERT INTO evidence SELECT DISTINCT 'GBIF', NULL, species_key, NULL, CASE basis {basis} ELSE 'oc' END,
                true, true, NULL FROM '{paths["species_decade"]}'""")
    # Each state with a record placed there, the latest year of its wild records (ledgers before 24 Nov 2026 have no
    # wild columns: every record). place_rules then keeps only states where a district lists the species.
    cols = [c[0] for c in con.sql(f"DESCRIBE SELECT * FROM '{paths['ledger']}'").fetchall()]
    con.sql(f"""INSERT INTO evidence SELECT DISTINCT 'GBIF', NULL, species_key, state_lgd, NULL, true, true,
                {'wild_last_year' if 'wild_records' in cols else 'last_year'}
                FROM '{paths["ledger"]}' WHERE state_lgd IS NOT NULL""")
    con.sql(f"""INSERT INTO alias SELECT name, species_key, name, 0 FROM '{paths["species"]}'""")
    con.sql(f"""INSERT INTO gbif_n SELECT species_key, sum(n_records) FROM '{paths["species_decade"]}' GROUP BY 1""")
    # DNA only, where the ledger knows which records are DNA sequences (snapshots built after that column was added).
    dna_sql = (f"""SELECT species_key AS key FROM '{paths["ledger"]}' GROUP BY 1
                   HAVING max(last_year_not_dna) IS NULL AND max(last_year) IS NOT NULL"""
               if "last_year_not_dna" in cols else "SELECT NULL::VARCHAR AS key WHERE false")
    con.sql(f"CREATE OR REPLACE TABLE ledger_dna_only AS {dna_sql}")
    # The Raunkiæran gap: a record placed in India with a trait (ledgers built after n_trait was added; else empty).
    trait_sql = (f"SELECT species_key AS key FROM '{paths['ledger']}' GROUP BY 1 HAVING sum(n_trait) > 0"
                 if "n_trait" in cols else "SELECT NULL::VARCHAR AS key WHERE false")
    con.sql(f"CREATE OR REPLACE TABLE ledger_trait AS {trait_sql}")
    # Places with a record to 1 km or better, and 2 km cells (snapshots built after species_places was added).
    con.sql(f"CREATE OR REPLACE TABLE gbif_places AS SELECT species_key AS key, places_precise, cells_2km FROM '{paths['species_places']}'"
            if paths.get("species_places") else
            "CREATE OR REPLACE TABLE gbif_places (key VARCHAR, places_precise BIGINT, cells_2km BIGINT)")
    # WII biogeographic provinces with a placed record (snapshots built after species_zones was added; else not
    # measured: provinces null).
    con.sql(f"SET VARIABLE zones_measured = {bool(paths.get('species_zones'))}")
    con.sql(f"CREATE OR REPLACE TABLE gbif_zones AS SELECT species_key AS key, list(prov ORDER BY prov) AS provinces "
            f"FROM '{paths['species_zones']}' GROUP BY 1"
            if paths.get("species_zones") else "CREATE OR REPLACE TABLE gbif_zones (key VARCHAR, provinces VARCHAR[])")
    if paths.get("unlocated"):
        # Excluded datasets and places outside India apply also to snapshots built before they were listed.
        con.execute(f"""CREATE OR REPLACE TABLE unl AS SELECT * FROM '{paths["unlocated"]}' WHERE species_key IS NOT NULL
                        AND NOT list_contains($1, coalesce(datasetkey, ''))
                        AND NOT list_contains($2, coalesce(lower(trim(stateprovince)), ''))""",
                    [gbif.dataset_keys(), sorted(unlocated.foreign_places())])
        con.sql("""INSERT INTO names_in SELECT 'GBIF', name, species_key, NULL, NULL, NULL, NULL, NULL, genus, grp,
                   false, false, 1 FROM unl""")
        con.sql(f"""INSERT INTO evidence SELECT DISTINCT 'GBIF', NULL, species_key, state_lgd,
                    CASE basis {basis} ELSE 'oc' END, true, false, last_year FROM unl""")
        con.sql("INSERT INTO gbif_n SELECT species_key, sum(n_records) FROM unl GROUP BY 1")
        problem = " ".join(f"WHEN '{p}' THEN '{c}'" for p, c in PROBLEM_LABEL.items())
        con.sql(f"""INSERT INTO evidence SELECT DISTINCT 'GBIF', NULL, species_key, NULL, CASE problem {problem} END,
                    true, false, NULL FROM unl""")
    return "last_year_not_dna" in cols


def load_zsi(con, path):
    """ZSI checklists. Matched names keep ZSI's Catalogue of Life key; subspecies count as their species;
    names held for review or not matched are looked up by name later. '*' marks a species endemic to India: only on a
    species row under its own accepted name (a synonym's or a subspecies' mark is not the species')."""
    hints = [(c, *hint_row(ZSI_HINTS, c)) for (c,) in
             con.sql(f"SELECT DISTINCT checklist FROM read_csv('{path}', header = true, all_varchar = true)").fetchall()]
    con.execute("CREATE OR REPLACE TABLE zsi_hint (checklist VARCHAR, kingdom VARCHAR, phylum VARCHAR, class VARCHAR, "
                "\"order\" VARCHAR)")
    con.executemany("INSERT INTO zsi_hint VALUES (?, ?, ?, ?, ?)", hints)
    con.sql(f"""
        CREATE OR REPLACE TABLE zsi AS
        SELECT z.*, h.kingdom, h.phylum, h.class, h."order",
               match_type <> 'none' AND NOT needs_review::BOOLEAN AND col_accepted_id IS NOT NULL AS matched
        FROM read_csv('{path}', header = true, all_varchar = true) z JOIN zsi_hint h USING (checklist)
    """)
    con.sql("""
        INSERT INTO names_in
        SELECT 'ZSI', CASE WHEN matched THEN binomial(coalesce(col_accepted_name, name)) ELSE binomial(name) END,
               CASE WHEN matched AND rank = 'species' THEN col_accepted_id END,
               kingdom, phylum, class, "order", coalesce(col_family, family), NULL, NULL,
               coalesce(mark, '') LIKE '%*%' AND rank = 'species'
                   AND (NOT matched OR binomial(name) = binomial(coalesce(col_accepted_name, name))), false, 5
        FROM zsi
    """)
    con.sql("""INSERT INTO alias SELECT DISTINCT binomial(coalesce(col_accepted_name, name)), col_accepted_id, binomial(coalesce(col_accepted_name, name)), 1
               FROM zsi WHERE matched AND rank = 'species'""")
    # Authority with its year ("Kruse, 1890"): one source of the year described. Older copies have no authority.
    if "authority" in [c for c, *_ in con.sql("DESCRIBE zsi").fetchall()]:
        con.sql(f"""INSERT INTO zsi_year
                    SELECT DISTINCT CASE WHEN matched THEN binomial(coalesce(col_accepted_name, name)) ELSE binomial(name) END,
                           {described.year_sql("authority")}, nullif(trim(authority), '')
                    FROM zsi WHERE rank = 'species' AND authority IS NOT NULL""")
    con.sql("""INSERT INTO alias SELECT DISTINCT binomial(name), col_accepted_id, binomial(coalesce(col_accepted_name, name)), 2
               FROM zsi WHERE matched AND rank = 'species'""")


def load_lichens(con, path):
    """The lichen checklist of India (pipeline/lichens.py; Sinha, Nayaka & Mishra 2024, CC BY-NC 4.0): accepted
    names, with the paper's endemic mark (a variety's mark is not its species'). Its synonyms are other names of the
    same species, so they are not listed."""
    con.sql(f"""INSERT INTO names_in SELECT DISTINCT 'Lichens', binomial(name), NULL, 'Fungi', 'Ascomycota',
                'Lecanoromycetes', NULL, NULL, NULL, NULL, endemic::BOOLEAN AND binomial(name) = trim(name), false, 5
                FROM read_csv('{path}', header = true, all_varchar = true) WHERE coalesce(name, '') <> ''""")


def load_bryophytes(con, path):
    """The bryophyte checklist of India (pipeline/bryophytes.py; Dandotiya et al. 2011): mosses, liverworts and
    hornworts by name, with the phylum of the list each is in. Rows with no species name ("Bryum sp.") are left out."""
    con.sql(f"""INSERT INTO names_in SELECT DISTINCT 'Bryophytes', binomial(name), NULL, 'Plantae', phylum, NULL, NULL,
                NULL, genus, NULL, false, false, 5
                FROM read_csv('{path}', header = true, all_varchar = true) WHERE coalesce(name, '') <> ''""")


def load_spiders(con, path):
    """The spiders of India (pipeline/spiders.py; Caleb & Sankaran, Araneae of India): species by name and genus. A
    subspecies counts as its species."""
    con.sql(f"""INSERT INTO names_in SELECT DISTINCT 'Spiders', binomial(name), NULL, 'Animalia', 'Arthropoda',
                'Arachnida', 'Araneae', family, genus, NULL, false, false, 5
                FROM read_csv('{path}', header = true, all_varchar = true) WHERE coalesce(name, '') <> ''""")


def load_birds(con, path):
    """The birds of India (pipeline/birds.py; Praveen & Jayapal, Checklist of the birds of India): the main list's
    species by name, order, family and genus. Its appendices (in India by human assistance; origin not known) are not
    loaded: the checklist does not give those birds for India."""
    con.sql(f"""INSERT INTO names_in SELECT DISTINCT 'Birds', binomial(name), NULL, 'Animalia', 'Chordata', 'Aves',
                "order", family, genus, NULL, false, false, 5
                FROM read_csv('{path}', header = true, all_varchar = true)
                WHERE list = 'main' AND coalesce(name, '') <> ''""")


def load_wcvp(con, path):
    """Kew WCVP: vascular plants native to India; endemic_india from Kew's distribution data."""
    con.sql(f"""INSERT INTO names_in SELECT 'WCVP', binomial(species), NULL, 'Plantae', 'Tracheophyta', NULL, NULL,
                family, genus, NULL, coalesce(endemic_india, false), false, 5 FROM '{path}'""")


def load_bsi(con, path):
    """BSI checklists (pipeline/bsi_checklist.py). Accepted names only: a synonym is another name of a species
    the checklist lists under its accepted name. Varieties and subspecies count as their species.
    status containing 'endemic' marks an endemic species (a variety's or subspecies' mark is not its species')."""
    rows = con.sql(f"""SELECT DISTINCT binomial(name), family, "group",
                              coalesce(status, '') ILIKE '%endemic%' AND binomial(name) = trim(name)
                       FROM read_csv('{path}', header = true, all_varchar = true)
                       WHERE name IS NOT NULL AND coalesce(status, 'accepted') NOT ILIKE '%synonym%'""").fetchall()
    insert(con, "names_in", """SELECT 'BSI', n, NULL, k::VARCHAR, p::VARCHAR, c::VARCHAR, NULL, fam, NULL, NULL,
                                      e::BOOLEAN, false, 5""",
           ["n", "k", "p", "c", "fam", "e"], [[n, *hint_row(BSI_HINTS, g), fam, end] for n, fam, g, end in rows])


def load_inat(con, doc):
    """iNaturalist species lists per state: research grade = an open record; needs ID = waits for a name (evidence that
    links the waiting observations to the species, not an open record)."""
    rows, names, wait = [], {}, []
    for code, lists in doc["lists"].items():
        state = None if code == "india" else int(code)
        for quality, label, record in (("research", "rg", True), ("needs_id", "nid", False)):
            for taxon, name, iconic, n in lists.get(quality, []):
                rows.append([name, state, label, record])
                names.setdefault(name, iconic)
                if quality == "needs_id":
                    wait.append([name, state, taxon, n])
    insert(con, "inat_wait", "SELECT binomial(n), n, s::INTEGER, t::BIGINT, c::BIGINT", ["n", "s", "t", "c"], wait)
    insert(con, "inat_rg", "SELECT binomial(n), c::BIGINT", ["n", "c"],
           [[name, n] for _, name, _, n in doc["lists"].get("india", {}).get("research", [])])
    insert(con, "evidence", "SELECT 'iNaturalist', binomial(n), NULL, s::INTEGER, l, r, true, NULL",
           ["n", "s", "l", "r"], rows)
    insert(con, "names_in", """SELECT 'iNaturalist', binomial(n), NULL, k::VARCHAR, p::VARCHAR, c::VARCHAR, NULL, NULL,
                                      NULL, NULL, false, false, 5""",
           ["n", "k", "p", "c"], [[n, *INAT_HINTS.get(i or "", (None, None, None))] for n, i in names.items()])


def load_inat_genus(con, doc):
    """iNaturalist genera of needs-ID observations named only to genus, per state (india = all of India)."""
    rows = [[g, None if code == "india" else int(code), t, n, i]
            for code, lst in doc["lists"].items() for t, g, i, n in lst]
    insert(con, "inat_genus", "SELECT g, s::INTEGER, t::BIGINT, n::BIGINT, i", ["g", "s", "t", "n", "i"], rows)


def load_newspecies(con, doc):
    """Species described from India since the new-species layer's first year (Plazi; BSI and ZSI Discoveries).
    Table ns_info keeps each paper: year, sources, journal, link, and records after the description."""
    rows, info, seen = [], [], []
    for r in expand(doc):
        grp = r["group"] if r["group"] in GROUPS else None
        for src, tag in (("Plazi", "Plazi"), ("BSI", "BSI Plant Discoveries"), ("ZSI", "ZSI Animal Discoveries")):
            if tag in r["sources"]:
                rows.append([src, r["name"], r["key"], grp, (r["year"] or 0) >= NEW_SPECIES_FROM])
        # GBIF has no key for the name yet, but records under the name as published after the description.
        if r["status"] == "recorded" and r["matched_by"] == "name as published in GBIF":
            seen.append([r["name"]])
        info.append([r["name"], r["year"], json.dumps([r["sources"], r["journal"] or None, r["link"], r["status"],
                                                      r["latest_after"], r["year"]], ensure_ascii=False)])
    insert(con, "names_in", """SELECT src, binomial(n), k::VARCHAR, NULL, NULL, NULL, NULL, NULL, NULL, g::VARCHAR,
                                      false, new, 5""", ["src", "n", "k", "g", "new"], rows)
    insert(con, "ns_info", "SELECT binomial(n), y::INTEGER, d", ["n", "y", "d"], info)
    # Observed in India, in no state; located stays unknown, as the layer does not keep the coordinates.
    insert(con, "evidence", "SELECT 'GBIF', binomial(n), NULL, NULL, 'vn', true, NULL, NULL", ["n"], seen)


def load_described(con, paths):
    """Years described: Catalogue of Life by key, WCVP by name (pipeline/described.py)."""
    if paths.get("col"):
        con.sql(f"INSERT INTO col_year SELECT id, year, authority FROM '{paths['col']}'")
    if paths.get("wcvp"):
        con.sql(f"INSERT INTO wcvp_year SELECT name, year, authority FROM '{paths['wcvp']}'")


def described_years(con):
    """Table id_year (id, year, authority, paper): the year from the paper of a new species, else Catalogue of Life
    (by key), else the ZSI authority, else WCVP (plants, by name). The authority comes from the same order.
    A checklist year (Catalogue of Life or ZSI) more than a year before the paper wins over it: the paper lists
    an older species as new (a new record for India or a new combination, or a name matched to an older species)."""
    con.sql("""
        CREATE OR REPLACE TABLE id_year AS
        WITH ns AS (SELECT DISTINCT r.id, n.year, n.paper FROM ns_info n JOIN names_in_r r ON r.new AND r.name = n.name),
        c AS (SELECT id, year, NULL AS authority, 0 AS p FROM ns
              UNION ALL SELECT i.id, y.year, y.authority, 1 FROM ids i JOIN col_year y ON y.id = i.id
              UNION ALL SELECT DISTINCT r.id, z.year, z.authority, 2 FROM zsi_year z
                        JOIN names_in_r r ON r.source = 'ZSI' AND r.name = z.name
              UNION ALL SELECT i.id, w.year, w.authority, 3 FROM ids i JOIN wcvp_year w ON w.name = i.name
                        WHERE i.kingdom = 'Plantae' OR i.kingdom IS NULL),
        y AS (SELECT id, arg_min(year, p) FILTER (WHERE year IS NOT NULL) AS first,
                     min(year) FILTER (WHERE p = 0) AS paper_year, arg_min(year, p) FILTER (WHERE p IN (1, 2) AND year IS NOT NULL) AS checklist_year,
                     arg_min(authority, p) FILTER (WHERE authority IS NOT NULL) AS authority
              FROM c GROUP BY id)
        SELECT y.id, CASE WHEN checklist_year < paper_year - 1 THEN checklist_year ELSE first END AS year,
               y.authority, ns.paper
        FROM y LEFT JOIN (SELECT id, arg_min(paper, year) AS paper FROM ns GROUP BY id) ns USING (id)
    """)


# ---------------------------------------------------------------- names

def match_cache(s3):
    """GBIF name matches: earlier matches (new species layer), then ours on top."""
    cache = {}
    for key in (SEED_MATCH_KEYS + [MATCH_KEY]) if s3 else []:
        cache.update(r2.get_json(s3, key) or {})
    local = CACHE / "gbif_match.json"
    if local.exists():
        cache.update(json.loads(local.read_text()))
    return cache


def save_match_cache(cache, s3):
    local = CACHE / "gbif_match.json"
    dump(cache, local)
    if s3:
        r2.sync_file(s3, local, MATCH_KEY, immutable=False)


def to_match(con, cache):
    """Names no key or alias gives, not yet asked of GBIF: iNaturalist research grade first, then needs ID,
    WCVP, BSI and the lichen and bryophyte checklists, then GloBI (a record in India) and BOLD (from India). ZSI names were matched against the same Catalogue of Life release in fnf, so not asked again."""
    rows = con.sql("""
        WITH want AS (
            SELECT name, CASE WHEN label = 'rg' THEN 0 ELSE 1 END AS prio FROM evidence
            WHERE key IS NULL AND source = 'iNaturalist'
            UNION ALL SELECT name, CASE source WHEN 'WCVP' THEN 2 ELSE 3 END FROM names_in
            WHERE key IS NULL AND source IN ('WCVP', 'BSI', 'Lichens', 'Bryophytes', 'Spiders', 'Birds')
            -- Names that count for a species but list nothing: GloBI's with a record in India, BOLD's from India.
            UNION ALL SELECT name, 4 FROM globi WHERE india UNION ALL SELECT name, 4 FROM bold
            -- The bird bibliography's tags mix places and topics with names: only a tag with a bird genus.
            UNION ALL SELECT name, 5 FROM lit WHERE split_part(name, ' ', 1) IN
                (SELECT DISTINCT split_part(name, ' ', 1) FROM names_in WHERE class = 'Aves'))
        SELECT name FROM want WHERE name IS NOT NULL AND NOT EXISTS (SELECT 1 FROM alias a WHERE a.name = want.name)
        GROUP BY name ORDER BY min(prio), name
    """).fetchall()
    return [n for (n,) in rows if n not in cache]


def match_names(names, cache, s3, deadline=None, http=None):
    """Ask GBIF for each name not in the cache, WORKERS at a time (each worker about 1 request a second),
    saving the cache every 10 minutes and at the end. A failed request is tried again after a pause; the run
    stops at the deadline, or after RETRIES names in a row fail. The next run continues. Returns how many
    names were answered."""
    http = http or health.session()
    todo = iter([n for n in dict.fromkeys(names) if n not in cache])

    def ask(name):
        """(name, answer) from a private dict, so only this thread touches the shared cache."""
        for attempt in range(1, RETRIES + 1):
            got = {}
            try:
                gbif_match(http, name, got, need_classification=True)
                return name, got  # empty: GBIF answered with an error; asked again next run
            except requests.RequestException:
                if attempt == RETRIES:
                    raise
                time.sleep(BACKOFF * attempt)

    asked, failures, next_save, stop = 0, 0, time.monotonic() + CHECKPOINT, None
    with ThreadPoolExecutor(WORKERS) as pool:
        running = set()
        try:
            while True:
                while not stop and len(running) < WORKERS * 2:
                    if deadline is not None and time.monotonic() > deadline:
                        stop = "time limit"
                        break
                    name = next(todo, None)
                    if name is None:
                        break
                    running.add(pool.submit(ask, name))
                if not running:
                    break
                done, running = wait(running, return_when=FIRST_COMPLETED)
                for f in done:
                    try:
                        name, got = f.result()
                        cache.update(got)
                        asked, failures = asked + 1, 0
                        if asked % 500 == 0:
                            print(f"{datetime.now(timezone.utc):%H:%M:%S} {asked} names matched", flush=True)
                    except requests.RequestException as e:
                        failures += 1
                        if failures >= RETRIES and not stop:
                            stop = f"{failures} names in a row failed ({type(e).__name__})"
                if time.monotonic() > next_save:
                    next_save = time.monotonic() + CHECKPOINT
                    print(f"{asked} names matched; saving the cache", flush=True)
                    save_match_cache(cache, s3)
        finally:
            for f in running:
                f.cancel()
            if asked:
                save_match_cache(cache, s3)
    if stop:
        print(f"GBIF match stopped: {stop}; {asked} names matched this run; the next run continues", flush=True)
    return asked


def add_matches(con, cache):
    """Matches from the cache become aliases, with their classification (tier 1 for the group)."""
    rows = [[n, m["key"], m.get("accepted_name") or n, *(m.get("classification") or {}).values()]
            for n, m in cache.items() if m and m.get("key")]
    con.sql("CREATE OR REPLACE TABLE matched (name VARCHAR, key VARCHAR, display VARCHAR, kingdom VARCHAR, "
            "phylum VARCHAR, class VARCHAR, \"order\" VARCHAR, family VARCHAR)")
    cols = ["name", "key", "display", "kingdom", "phylum", "class", "order", "family"]
    insert(con, "matched", "SELECT " + ", ".join(f'"{c}"::VARCHAR' for c in cols), cols,
           [r + [None] * (8 - len(r)) for r in rows])
    con.sql("DELETE FROM alias WHERE prio = 3")
    con.sql("INSERT INTO alias SELECT name, key, display, 3 FROM matched")


OVERRIDES = ROOT / "pipeline" / "ref" / "name_overrides.csv"


def apply_overrides(con, path=OVERRIDES):
    """Reviewed corrections to the Catalogue of Life's placement of a name (pipeline/ref/name_overrides.csv, each with
    its reason). kind name: the name means to_key, whatever GBIF's match says (it beats every other alias). kind key:
    GBIF's records from India keyed to `from` are to_key's (for a species that no Indian checklist lists, whose India
    records are another species under an old name); `from` keeps only what other sources give it. Returns the rows
    applied."""
    if not path or not Path(path).exists():
        return 0
    con.sql(f"CREATE OR REPLACE TABLE overrides AS SELECT * FROM read_csv('{path}', header = true, all_varchar = true)")
    con.sql("""INSERT INTO alias SELECT "from", to_key, to_name, -1 FROM overrides WHERE kind = 'name'""")
    con.sql("""UPDATE names_in SET key = o.to_key FROM overrides o WHERE o.kind = 'name' AND names_in.name = o."from" """)
    con.sql("""UPDATE evidence SET key = o.to_key FROM overrides o WHERE o.kind = 'name' AND evidence.name = o."from" """)
    # GBIF's species row for `from` goes (its name stays an alias of `from`); its records move to to_key.
    con.sql("""DELETE FROM names_in WHERE source = 'GBIF' AND key IN (SELECT "from" FROM overrides WHERE kind = 'key')""")
    con.sql("""UPDATE evidence SET key = o.to_key FROM overrides o
               WHERE o.kind = 'key' AND evidence.source = 'GBIF' AND evidence.key = o."from" """)
    for t in ("ledger_dna_only", "ledger_trait", "gbif_places", "evid"):
        con.sql(f"""DELETE FROM {t} WHERE key IN (SELECT "from" FROM overrides WHERE kind = 'key')
                    AND key IN (SELECT o."from" FROM overrides o WHERE o.kind = 'key' AND o.to_key IN (SELECT key FROM {t}))""")
        con.sql(f"""UPDATE {t} SET key = o.to_key FROM overrides o WHERE o.kind = 'key' AND {t}.key = o."from" """)
    # The record counts move with the records (summed by key later: evidence_lines).
    con.sql("""UPDATE gbif_n SET key = o.to_key FROM overrides o WHERE o.kind = 'key' AND gbif_n.key = o."from" """)
    return value(con, "SELECT count(*) FROM overrides")


def resolve(con):
    """Give every row an id: its key, else the key its name has (alias), else 'n:<name>' (name not matched).
    Then fold ids that share a name and kingdom into one (GBIF's key first), as names.merge_duplicates does
    for GBIF keys. Creates tables ids (id, name, grp, kingdom), idmap (id -> canonical)."""
    con.sql("""CREATE OR REPLACE TABLE alias1 AS
               SELECT name, arg_min(key, prio) AS key FROM alias
               WHERE name IS NOT NULL AND key IS NOT NULL GROUP BY name""")
    for t in ("names_in", "evidence"):
        con.sql(f"""CREATE OR REPLACE TABLE {t}_r AS
                    SELECT t.*, coalesce(t.key, a.key, 'n:' || t.name) AS id
                    FROM {t} t LEFT JOIN alias1 a ON t.key IS NULL AND a.name = t.name
                    WHERE coalesce(t.key, t.name) IS NOT NULL""")
    # Evidence for a key with no documentation row (it cannot happen for GBIF, but keeps ids complete).
    con.sql("""CREATE OR REPLACE TABLE all_ids AS
               SELECT id FROM names_in_r UNION SELECT id FROM evidence_r""")
    # Display name: GBIF's name, else ZSI's accepted name, else the matched accepted name, else a source's name.
    con.sql("""
        CREATE OR REPLACE TABLE display AS
        WITH c AS (
            SELECT id, name, 0 AS p FROM names_in_r WHERE source = 'GBIF' AND key = id
            UNION ALL SELECT key, display, prio FROM alias WHERE key IS NOT NULL AND display IS NOT NULL
            UNION ALL SELECT id, name, 9 FROM names_in_r
            UNION ALL SELECT id, name, 9 FROM evidence_r WHERE name IS NOT NULL)
        SELECT id, arg_min(name, p * 1000 + length(name)) AS name FROM c JOIN all_ids USING (id) GROUP BY id
    """)
    # Classification: GBIF's (0), GBIF match (1), IUCN (2), genus lookup (3), family lookup (4), source hint (5).
    con.sql("""
        CREATE OR REPLACE TABLE ref_taxa AS
        SELECT genus, family, kingdom, phylum, class, "order", 0 AS p FROM names_in WHERE tier = 0
        UNION ALL SELECT split_part(name, ' ', 1), family, kingdom, phylum, class, "order", 1 FROM iucn WHERE accepted
    """)
    con.sql("""CREATE OR REPLACE TABLE genus_ref AS
               SELECT genus, kingdom, arg_min(family, p) AS family, arg_min(phylum, p) AS phylum,
                      arg_min(class, p) AS class, arg_min("order", p) AS "order"
               FROM ref_taxa WHERE genus IS NOT NULL GROUP BY genus, kingdom""")
    con.sql("""CREATE OR REPLACE TABLE family_ref AS
               SELECT family, kingdom, arg_min(phylum, p) AS phylum, arg_min(class, p) AS class,
                      arg_min("order", p) AS "order"
               FROM ref_taxa WHERE family IS NOT NULL GROUP BY family, kingdom""")
    con.sql(f"""
        CREATE OR REPLACE TABLE cls AS
        WITH n AS (SELECT DISTINCT id, d.name, n.kingdom AS hk, n.phylum AS hp, n.class AS hc, n."order" AS ho,
                          n.family AS hf, n.grp AS hg, n.tier
                   FROM names_in_r n JOIN display d USING (id)),
        c AS (
            SELECT id, 0 AS t, NULL AS grp, hk AS kingdom, hp AS phylum, hc AS class, ho AS "order", hf AS family
            FROM n WHERE tier = 0
            UNION ALL SELECT id, 1, hg, NULL, NULL, NULL, NULL, NULL FROM n WHERE hg IS NOT NULL
            UNION ALL SELECT key, 1, NULL, kingdom, phylum, class, "order", family FROM matched WHERE kingdom IS NOT NULL
            UNION ALL SELECT n.id, 2, NULL, i.kingdom, i.phylum, i.class, i."order", i.family
                      FROM n JOIN iucn i ON i.name = n.name AND i.accepted AND (n.hk IS NULL OR n.hk = i.kingdom)
            UNION ALL SELECT n.id, 3, NULL, g.kingdom, g.phylum, g.class, g."order", g.family
                      FROM n JOIN genus_ref g ON g.genus = split_part(n.name, ' ', 1) AND (n.hk IS NULL OR n.hk = g.kingdom)
            UNION ALL SELECT n.id, 4, NULL, f.kingdom, f.phylum, f.class, f."order", n.hf
                      FROM n JOIN family_ref f ON f.family = n.hf AND (n.hk IS NULL OR n.hk = f.kingdom)
            UNION ALL SELECT id, 5, NULL, hk, hp, hc, ho, hf FROM n)
        SELECT id, arg_min(coalesce(grp, {GROUP_SQL}), t) AS grp,
               arg_min(kingdom, t) FILTER (WHERE kingdom IS NOT NULL) AS kingdom,
               arg_min(class, t) FILTER (WHERE class IS NOT NULL) AS class,
               arg_min("order", t) FILTER (WHERE "order" IS NOT NULL) AS "order",
               arg_min(family, t) FILTER (WHERE family IS NOT NULL) AS family
        FROM c GROUP BY id
    """)
    con.sql("""
        CREATE OR REPLACE TABLE ids0 AS
        SELECT a.id, d.name, coalesce(c.grp, 'Other') AS grp, c.kingdom, c.class, c."order", c.family,
               a.id IN (SELECT id FROM names_in_r WHERE source = 'GBIF') AS in_gbif
        FROM all_ids a JOIN display d USING (id) LEFT JOIN cls c USING (id)
    """)
    con.sql("""
        CREATE OR REPLACE TABLE idmap AS
        SELECT id, CASE WHEN in_gbif THEN id  -- GBIF keys stay apart: names.merge_duplicates already merged them
                        ELSE first_value(id) OVER (PARTITION BY name, coalesce(kingdom, '')
                                                   ORDER BY in_gbif DESC, starts_with(id, 'n:'), id) END AS canonical
        FROM ids0
    """)
    con.sql("""CREATE OR REPLACE TABLE ids AS
               SELECT i.* EXCLUDE (in_gbif) FROM ids0 i JOIN idmap m USING (id) WHERE m.id = m.canonical""")
    for t in ("names_in_r", "evidence_r"):
        con.sql(f"UPDATE {t} SET id = m.canonical FROM idmap m WHERE {t}.id = m.id AND m.id <> m.canonical")
    return value(con, "SELECT count(*) FROM idmap WHERE id <> canonical")


# ---------------------------------------------------------------- flags and labels

SQUAMATA = ROOT / "pipeline" / "ref" / "squamata.csv"
SUBORDERS = ["Serpentes", "Sauria"]   # snakes, lizards: order Squamata has no suborder in GBIF or Catalogue of Life


def squamata_suborders(path=SQUAMATA):
    """{family: suborder} for the families of order Squamata (pipeline/ref/squamata.csv)."""
    import csv
    with path.open() as f:
        return {r["family"]: r["suborder"] for r in csv.DictReader(f)}


def name_table(con):
    """id_names: every name of a species, its display name first (p 0)."""
    con.sql("""
        CREATE OR REPLACE TABLE id_names AS
        SELECT id, name, 0 AS p FROM ids
        UNION SELECT id, name, 1 FROM names_in_r UNION SELECT id, name, 1 FROM evidence_r WHERE name IS NOT NULL
        -- Other names GBIF matched to the species (an older name in GloBI or BOLD, for example).
        UNION SELECT coalesce(m.canonical, a.key), a.name, 2 FROM alias1 a LEFT JOIN idmap m ON m.id = a.key
              WHERE coalesce(m.canonical, a.key) IN (SELECT id FROM ids)
    """)


REGIONS = ROOT / "pipeline" / "ref" / "tdwg_regions.csv"


def place_rules(con, ledger, districts_path, ranges=None, regions=REGIONS):
    """A place's list leaves out only what the record keeper marks (25 Nov 2026). Creates place_sp: per species and
    district, every record and the ones no record keeper marks, not_wild: null when the district lists the species,
    else cultivated_or_captive or introduced (the record keeper marks every record there so), and kew_not_native: a
    flag, true when Kew's World Checklist of Vascular Plants does not give the plant as native in the district's region
    (pipeline/wcvp_ranges.py). A state keeps GBIF's located records only from districts that list the species;
    state_not_wild has what goes, state_kew the listed plants Kew gives as native in no region of the state."""
    cols = [c[0] for c in con.sql(f"DESCRIBE SELECT * FROM '{ledger}'").fetchall()]
    w = (lambda c, all_: c if "wild_records" in cols else all_)
    # The Kew region (TDWG level 3) of each district: a district row, else its state's, else the mainland.
    con.sql(f"""CREATE OR REPLACE TEMP TABLE dist_region AS
                WITH r AS (SELECT state_lgd::INTEGER AS st, try_cast(dist_lgd AS INTEGER) AS d, tdwg
                           FROM read_csv('{regions}', header = true, all_varchar = true))
                SELECT x.dist_lgd AS d, x.state_lgd AS st, coalesce(rd.tdwg, rs.tdwg, 'IND') AS tdwg
                FROM '{districts_path}' x LEFT JOIN r rd ON rd.d = x.dist_lgd
                LEFT JOIN r rs ON rs.st = x.state_lgd AND rs.d IS NULL WHERE x.dist_lgd > 0""")
    # A plant's range from every name of it Kew knows (a synonym's range is its species').
    if ranges:
        con.sql(f"""CREATE OR REPLACE TEMP TABLE id_range AS
                    SELECT n.id, bool_or(r.has_range) AS known, list_distinct(flatten(list(r.india_native))) AS native,
                           list_distinct(flatten(list(r.india_introduced))) AS introduced, bool_or(r.near_india) AS near
                    FROM id_names n JOIN ids i USING (id) JOIN '{ranges}' r ON r.name = n.name
                    WHERE i.kingdom = 'Plantae' GROUP BY n.id""")
    else:
        con.sql("CREATE OR REPLACE TEMP TABLE id_range (id VARCHAR, known BOOLEAN, native VARCHAR[], introduced VARCHAR[], near BOOLEAN)")
    # Not native by Kew: Kew lists the region as introduced, or lists other regions of India as native, or gives a
    # range that does not reach India or a region next to it. A name Kew does not know gets no flag.
    con.sql("""CREATE OR REPLACE MACRO kew_out(known, native, introduced, near, region) AS
               coalesce(known, false) AND NOT list_contains(coalesce(native, []), region)
               AND (list_contains(coalesce(introduced, []), region) OR len(coalesce(native, [])) > 0 OR NOT coalesce(near, false))""")
    # A reviewed override that moves a GBIF key's records to another species (apply_overrides) moves them here too.
    has_over = value(con, "SELECT count(*) FROM duckdb_tables() WHERE table_name = 'overrides'")
    moved = ("""SELECT "from" AS k, any_value(to_key) AS to_key FROM overrides WHERE kind = 'key' GROUP BY 1""" if has_over
             else "SELECT NULL::VARCHAR AS k, NULL::VARCHAR AS to_key WHERE false")
    con.sql(f"""
        CREATE OR REPLACE TABLE place_sp AS
        WITH l AS (
            SELECT coalesce(m.canonical, o.to_key, l.species_key) AS id, l.district_lgd AS d, l.state_lgd AS st,
                   min(l.first_year) AS first_year, max(l.last_year) AS last_year, sum(l.n_records)::BIGINT AS records,
                   sum({w('l.wild_records', 'l.n_records')})::BIGINT AS wild_records,
                   min({w('l.wild_first_year', 'l.first_year')}) AS wild_first_year,
                   max({w('l.wild_last_year', 'l.last_year')}) AS wild_last_year,
                   sum({w('l.n_cultivated', '0')})::BIGINT AS cultivated
            FROM '{ledger}' l LEFT JOIN ({moved}) o ON o.k = l.species_key
            LEFT JOIN idmap m ON m.id = coalesce(o.to_key, l.species_key)
            WHERE l.district_lgd > 0 GROUP BY 1, 2, 3)
        SELECT l.*, CASE WHEN l.wild_records > 0 THEN NULL
                         WHEN l.cultivated > 0 THEN 'cultivated_or_captive' ELSE 'introduced' END AS not_wild,
               kew_out(g.known, g.native, g.introduced, g.near, r.tdwg) AS kew_not_native
        FROM l LEFT JOIN dist_region r ON r.d = l.d LEFT JOIN id_range g ON g.id = l.id""")
    # States: GBIF's located records only from districts that list the species.
    con.sql("CREATE OR REPLACE TEMP TABLE st_before AS SELECT DISTINCT id, state_lgd FROM evidence_r WHERE observed AND state_lgd IS NOT NULL")
    con.sql("DELETE FROM evidence_r WHERE source = 'GBIF' AND located AND state_lgd IS NOT NULL")
    con.sql("""INSERT INTO evidence_r (source, name, key, state_lgd, label, observed, located, year, id)
               SELECT 'GBIF', NULL, id, st, NULL, true, true, max(wild_last_year), id FROM place_sp
               WHERE not_wild IS NULL GROUP BY id, st""")
    con.sql("""CREATE OR REPLACE TABLE state_not_wild AS
               SELECT b.id, b.state_lgd AS st,
                      CASE WHEN bool_or(p.not_wild = 'cultivated_or_captive') THEN 'cultivated_or_captive'
                           ELSE 'introduced' END AS not_wild
               FROM st_before b LEFT JOIN place_sp p ON p.id = b.id AND p.st = b.state_lgd
               WHERE NOT EXISTS (SELECT 1 FROM evidence_r e WHERE e.id = b.id AND e.state_lgd = b.state_lgd AND e.observed)
               GROUP BY 1, 2""")
    con.sql("""CREATE OR REPLACE TABLE state_kew AS
               SELECT DISTINCT e.id, e.state_lgd AS st FROM evidence_r e JOIN id_range g ON g.id = e.id
               WHERE e.observed AND e.state_lgd IS NOT NULL
                 AND NOT EXISTS (SELECT 1 FROM dist_region r WHERE r.st = e.state_lgd
                                 AND NOT kew_out(g.known, g.native, g.introduced, g.near, r.tdwg))""")


def evidence_lines(con):
    """id_lines: per species, its lines of evidence from India (each listing source; open observations, iNaturalist's
    and others' as one line, as GBIF does not tell them apart here; each other kind of record), its records from India
    (GBIF's, else iNaturalist research grade, the larger) and whether a listing source gives it."""
    kinds = ", ".join(f"'{c}'" for c in ("rg", "ho", "sp", "pap", "dna", "mo", "oc"))
    con.sql(f"""
        CREATE OR REPLACE TABLE id_lines AS
        WITH l AS (SELECT id, source AS line FROM names_in_r WHERE source IN {LIST_SOURCES}
                   UNION SELECT id, CASE WHEN label IN ('rg', 'ho') THEN 'obs' ELSE label END FROM evidence_r
                         WHERE observed AND label IN ({kinds})),
        g AS (SELECT key AS id, sum(n) AS n FROM gbif_n GROUP BY 1),
        r AS (SELECT n.id, max(r.n) AS n FROM id_names n JOIN inat_rg r USING (name) GROUP BY n.id)
        SELECT i.id, count(DISTINCT l.line) AS lines, min(l.line) AS line,
               greatest(coalesce(any_value(g.n), 0), coalesce(any_value(r.n), 0)) AS india,
               coalesce(bool_or(l.line IN {LIST_SOURCES}), false) AS listed_by
        FROM ids i LEFT JOIN l USING (id) LEFT JOIN g USING (id) LEFT JOIN r USING (id) GROUP BY i.id
    """)


def world_table(con, world_input, want, notes):
    """Table world (key, outside, near): records outside India and nearby (pipeline/world.py; world_input: its path,
    or None). want(keys), when given, keeps the species the rule could hold (id_lines) for the next run to ask: first the
    ones no listing source gives (the rule takes them off the counts), then the rest (the rule only labels them)."""
    if want:
        want([k for (k,) in con.sql(f"""SELECT id FROM id_lines WHERE NOT starts_with(id, 'n:') AND {world.CANDIDATE}
                                        ORDER BY listed_by, id""").fetchall()])
    if world_input:
        con.sql(f"CREATE OR REPLACE TABLE world AS SELECT key, outside, near FROM '{world_input}'")
    else:
        con.sql("CREATE OR REPLACE TABLE world (key VARCHAR, outside BIGINT, near BIGINT)")
        notes.append("Records outside India were not read: no species is held back by the evidence rule.")


def flags(con):
    """Creates tables master (one row per species) and master_state (one row per species x state)."""
    sub = squamata_suborders()
    con.execute("CREATE OR REPLACE TABLE squamata AS SELECT unnest($1) AS family, unnest($2) AS suborder",
                [list(sub), list(sub.values())])
    src_idx = SOURCE_ORDER
    lab_idx = " ".join(f"WHEN '{c}' THEN {i}" for i, c in enumerate(CODES))
    cat_idx = " ".join(f"WHEN '{c}' THEN {i}" for i, c in enumerate(IUCN_CATS))
    # IUCN: the assessed name equal to the display name first, then any accepted name, then a synonym.
    con.sql("""
        CREATE OR REPLACE TABLE id_iucn AS
        SELECT id, a.c AS iucn, a.y AS iucn_year, a.d AS iucn_doi FROM (
            SELECT n.id, arg_min({'c': i.category, 'y': i.year, 'd': i.doi},
                                 n.p * 10 + CASE WHEN i.accepted THEN 0 ELSE 5 END) AS a
            FROM id_names n JOIN iucn i ON i.name = n.name JOIN ids d ON d.id = n.id
            WHERE i.kingdom IS NULL OR d.kingdom IS NULL OR i.kingdom = d.kingdom
            GROUP BY n.id)
    """)
    con.sql("""
        CREATE OR REPLACE TABLE id_globi AS
        SELECT n.id, max(g.partners) AS partners, bool_or(g.india) AS interactions_india
        FROM id_names n JOIN globi g USING (name) GROUP BY n.id
    """)
    con.sql("""
        CREATE OR REPLACE TABLE id_lit AS
        SELECT n.id, sum(l.papers) AS papers, max(l.latest) AS papers_latest
        FROM (SELECT DISTINCT id, name FROM id_names) n JOIN lit l USING (name)
        GROUP BY n.id
    """)
    con.sql("""
        CREATE OR REPLACE TABLE id_bold AS SELECT DISTINCT n.id FROM id_names n JOIN bold b USING (name)
    """)
    con.sql(f"""
        CREATE OR REPLACE TABLE id_soib AS
        WITH t AS (SELECT name, known FROM soib
                   UNION ALL SELECT name, coalesce(trend IN {IUCN_TRENDS}, false) FROM iutrend)
        SELECT n.id, bool_or(t.known) AS trend_known FROM id_names n JOIN t USING (name) GROUP BY n.id
    """)
    con.sql(f"""
        CREATE OR REPLACE TABLE id_iutrend AS
        SELECT n.id, arg_min(t.trend, CASE WHEN t.trend IN {IUCN_TRENDS} THEN 0 ELSE 1 END) AS iucn_trend
        FROM id_names n JOIN iutrend t USING (name) GROUP BY n.id
    """)
    con.sql("""
        CREATE OR REPLACE TABLE id_flags AS
        SELECT i.id, coalesce(bool_or(e.observed), false) AS observed,
               coalesce(bool_or(e.located) FILTER (WHERE e.observed), false) AS located,
               coalesce(bool_or(NOT e.located) FILTER (WHERE e.observed), false) AS unplaced,  -- known to have no exact location
               -- On the list: an open record, or a source other than iNaturalist (whose names are its observations).
               coalesce(bool_or(e.observed), false)
                   OR i.id IN (SELECT id FROM names_in_r WHERE source <> 'iNaturalist') AS listed,
               list(DISTINCT e.label) FILTER (WHERE e.label IS NOT NULL) AS ev_labels
        FROM ids i LEFT JOIN evidence_r e USING (id) GROUP BY i.id
    """)
    con.sql(f"""
        CREATE OR REPLACE TABLE id_sources AS
        WITH s AS (SELECT id, source FROM names_in_r UNION SELECT id, source FROM evidence_r
                   UNION SELECT id, 'IUCN' FROM id_iucn)
        SELECT id, list(source ORDER BY CASE source {src_idx} END) AS sources, sum(1::BIGINT << (CASE source {src_idx} END)) AS sources_mask
        FROM s GROUP BY id
    """)
    con.sql(f"""
        CREATE OR REPLACE TABLE id_endemic AS   -- the sources that mark a species endemic to India, under its own name
        WITH m AS (SELECT r.id, r.source FROM names_in_r r JOIN ids i USING (id) WHERE r.endemic AND r.name = i.name
                   UNION SELECT i.id, e.source FROM end_marks e JOIN ids i ON i.name = e.name)
        SELECT id, list(DISTINCT source ORDER BY CASE source {SOURCE_ORDER} ELSE {len(SOURCES)} END, source) AS by
        FROM m GROUP BY id
    """)
    # The evidence rule (pipeline/world.py): flagged species; held when no source gives it for India (a listing or
    # an endemic mark).
    con.sql(f"""
        CREATE OR REPLACE TABLE id_held AS
        SELECT id, NOT (listed_by OR id IN (SELECT id FROM id_endemic)) AS held, india, outside, line
        FROM id_lines JOIN world ON world.key = id_lines.id
        WHERE {world.RULE}
    """)
    con.sql(f"""
        CREATE OR REPLACE TABLE id_labels AS
        WITH l AS (
            SELECT id, unnest(ev_labels) AS code FROM id_flags
            UNION SELECT id, 'chk' FROM id_flags WHERE NOT observed AND listed
            UNION SELECT id, 'lm' FROM id_flags WHERE observed AND NOT located AND unplaced
            UNION SELECT id, 'lgo' FROM id_flags JOIN id_sources USING (id)
                  WHERE observed AND NOT located AND unplaced AND sources = ['GBIF']
            -- Endemic: a source's mark on the species under its own name. A name the backbone folds into a wider
            -- species as a synonym (Kew's Piper velayudhanii into Piper nigrum) does not make that species endemic.
            UNION SELECT id, 'end' FROM id_endemic
            -- Checked only where the paper is the description: same year as the year described.
            UNION SELECT id, 'nra' FROM id_year WHERE json_extract_string(paper, '$[3]') = 'none'
                                                AND json_extract(paper, '$[5]')::INTEGER = year
            UNION SELECT id, 'nm' FROM ids WHERE starts_with(id, 'n:')
            -- Introduced in India: GRIIS India lists the species under one of its names (a flag, not a filter).
            UNION SELECT n.id, 'int' FROM id_names n JOIN griis_names g ON g.name = n.name
            UNION SELECT id, 'frc' FROM id_held
            UNION SELECT id, 'do' FROM id_flags
                  WHERE observed AND NOT list_has_any(ev_labels, ['rg', 'nid'])
                    AND (ev_labels = ['dna'] OR (id IN (SELECT key FROM ledger_dna_only)
                                                AND NOT list_has_any(ev_labels, ['ho', 'pap', 'mo']))))
        SELECT id, list(code ORDER BY CASE code {lab_idx} END) AS labels, sum(1::BIGINT << (CASE code {lab_idx} END)) AS labels_mask
        FROM l GROUP BY id
    """)
    con.sql("""
        CREATE OR REPLACE TABLE master_state AS
        SELECT e.id, CASE WHEN NOT starts_with(e.id, 'n:') THEN e.id END AS key, any_value(i.name) AS name, e.state_lgd,
               bool_or(e.source = 'GBIF' AND e.located) AS gbif_located,
               bool_or(e.source = 'GBIF' AND NOT e.located) AS gbif_no_coordinates,
               bool_or(e.label = 'rg') AS inat_research, bool_or(e.label = 'nid') AS inat_needs_id,
               bool_or(e.observed) AS observed, max(e.year) FILTER (WHERE e.observed) AS last_year
        FROM evidence_r e JOIN ids i USING (id) WHERE e.state_lgd IS NOT NULL
        GROUP BY e.id, e.state_lgd ORDER BY state_lgd, name
    """)
    con.sql("""
        CREATE OR REPLACE TABLE id_states AS
        SELECT id, coalesce(list(state_lgd ORDER BY state_lgd) FILTER (WHERE observed), []) AS states_observed,
               max(last_year) AS last_year
        FROM master_state GROUP BY id
    """)
    con.sql(f"""
        CREATE OR REPLACE TABLE master AS
        SELECT i.id, CASE WHEN NOT starts_with(i.id, 'n:') THEN i.id END AS key, i.name, i.grp AS "group", i.family,
               i."order", sq.suborder,
               CASE WHEN getvariable('zones_measured') THEN coalesce(gz.provinces, []) END AS provinces,
               list_position({GROUPS!r}, i.grp) - 1 AS gi,
               s.sources, s.sources_mask, f.observed,
               -- 0: on the list, no open record yet; 1: an open record; 2: not on the list, a name that waits (or
               -- held back by the evidence rule until a record is confirmed).
               CASE WHEN NOT f.listed OR i.id IN (SELECT id FROM id_held WHERE held) THEN 2
                    WHEN f.observed THEN 1 ELSE 0 END AS status,
               coalesce(c.iucn, 'NE') AS iucn, CASE coalesce(c.iucn, 'NE') {cat_idx} END AS iucn_i, c.iucn_year, c.iucn_doi,
               gl.partners, coalesce(gl.interactions_india, false) AS interactions_india,
               i.id IN (SELECT key FROM ledger_trait) AS traits, so.trend_known, it.iucn_trend, gp.places_precise, gp.cells_2km,
               ev.types, ev.photos,
               -- 2: a barcode from India (BOLD); 1: a barcode anywhere (iBOL on GBIF); 0: none.
               CASE WHEN i.id IN (SELECT id FROM id_bold) THEN 2 WHEN ev.barcodes > 0 THEN 1 ELSE 0 END AS barcode,
               ev.names AS local_names, li.papers, li.papers_latest,
               l.labels, l.labels_mask,
               coalesce(t.states_observed, []) AS states_observed, t.last_year,
               y.year, y.authority, y.paper
        FROM ids i JOIN id_flags f USING (id) JOIN id_sources s USING (id) JOIN id_labels l USING (id)
        LEFT JOIN id_iucn c USING (id) LEFT JOIN id_states t USING (id) LEFT JOIN id_year y USING (id)
        LEFT JOIN id_globi gl USING (id) LEFT JOIN id_soib so USING (id) LEFT JOIN id_iutrend it USING (id) LEFT JOIN gbif_places gp ON gp.key = i.id
        LEFT JOIN evid ev ON ev.key = i.id LEFT JOIN id_lit li ON li.id = i.id
        LEFT JOIN gbif_zones gz ON gz.key = i.id
        LEFT JOIN squamata sq ON i."order" = 'Squamata' AND sq.family = i.family
        ORDER BY gi, i.name
    """)
    con.sql("CREATE OR REPLACE VIEW listed AS SELECT * FROM master WHERE status < 2")


# ---------------------------------------------------------------- site files

def states_list(districts_path):
    rows = duckdb.sql(f"SELECT DISTINCT state_lgd, stname FROM '{districts_path}' WHERE state_lgd > 0 ORDER BY 1").fetchall()
    return [{"code": str(c), "name": title(n)} for c, n in rows]


# The rows the site and the agent server read are lists; summary.json "fields" names their fields, so every reader
# takes a field by name (site/assets/species_model.js). Change a row here and its readers follow.
# One species in g/<gi>.json (and at the start of w/<gi>.json rows): key, Latin name, sources, status, IUCN, labels,
# states with an open record, year described, latest placed record, order, suborder, provinces, English name.
# Needs site s LEFT JOIN english e USING (key).
ROW_FIELDS = [("key", "coalesce(s.key, '')"), ("name", "s.name"), ("sources", "s.sources_mask"), ("status", "s.status"),
              ("iucn", "s.iucn_i"), ("labels", "s.labels_mask"), ("states", "s.states_obs_mask"), ("year", "s.year"),
              ("last_year", "s.last_year"), ("order", "s.order_i"), ("suborder", "s.suborder_i"),
              ("provinces", "s.provinces_mask"), ("english", "e.common")]
ROW_SQL = ", ".join(sql for _, sql in ROW_FIELDS)
WAIT_FIELDS = ["taxon", "waiting_india", "waiting_states"]   # after the row fields in w/<gi>.json
# search/<p>.json: a name (Latin, or English with the Latin name last), then the species.
SEARCH_FIELDS = ["name", "key", "group", "status", "iucn", "sources", "labels", "year", "latin"]
SP_FIELDS = ["name", "group", "sources", "status", "iucn", "labels", "states", "taxon", "waiting_india",
             "waiting_states", "year", "authority", "paper", "iucn_year", "iucn_doi", "partners", "interactions_india",
             "cells", "types", "photos", "barcode", "local_names", "trend", "traits", "precise", "papers",
             "papers_latest", "iucn_trend", "family", "order", "suborder", "provinces", "endemic_sources"]
FAM_FIELDS = ["key", "name", "year", "last_year", "states", "trend", "dna", "barcode", "traits", "precise", "partners",
              "interactions_india", "pic", "english", "provinces"]                       # each species of fam/<shard>.json {family: [row]}
PIC_FIELDS = ["url", "page", "by", "licence", "source", "english"]   # pic/<shard>.json {key: row}
WEB_FIELDS = ["name", "key", "records", "records_india", "types", "english"]   # each partner of web/<shard>.json {key: {"p": {kind: [row]}}}
# The words for the status of a species (0, 1, 2) and for the IUCN categories, the same on every page.
STATUS_NAMES = ["No open record yet", "Open record", "Not on the India list yet: waits for a name"]
# EW and EX keep their codes: the site copy does not use those words.
IUCN_NAMES = {"CR": "Critically Endangered", "EN": "Endangered", "VU": "Vulnerable", "NT": "Near Threatened",
              "LC": "Least Concern", "DD": "Data Deficient", "NE": "Not assessed"}
EN_SHARDS = 64   # en/<shard>.json: English names by key, about 460 per file
D_FIELDS = ["key", "first_year", "last_year", "records"]   # d/<district LGD code>.json rows
DP_FIELDS = ["code", "name", "state", "groups"]            # d/places.json rows: a district, its state, species per group


def per_area(rows, n, width):
    """rows (state or None for India, group index, *values) -> (India per group, {state: per group})."""
    india, by_state = [[0] * width for _ in range(n)], {}
    for st, gi, *vals in rows:
        (india if st is None else by_state.setdefault(str(st), [[0] * width for _ in range(n)]))[gi] = [int(v) for v in vals]
    return india, by_state


def shard_files(out: Path, folder, parts):
    """Write <folder>/<shard>.json for each {shard: content} (site_data.shard_of), replacing the folder. Returns the
    number of files."""
    shutil.rmtree(out / folder, ignore_errors=True)
    for i, part in parts.items():
        dump(part, out / folder / f"{i}.json")
    return len(parts)


def english_files(con, out: Path):
    """en/<shard>.json: {key: English name} for each species on the list with one (table english), EN_SHARDS shards."""
    parts = {}
    for key, common in con.sql("SELECT e.key, e.common FROM english e JOIN site s USING (key) WHERE s.status < 2").fetchall():
        parts.setdefault(shard_of(key, EN_SHARDS), {})[key] = common
    return shard_files(out, "en", parts)


def district_files(con, districts_path, out: Path):
    """d/<district LGD code>.json: rows, the species on the list (place_rules) with the first and latest year of the
    records no record keeper marks and their number, by key; not_wild, the species whose every record there the record
    keeper marks: [key, reason, records]; kew_not_native, the listed keys Kew does not give as native in the district's
    region. d/state-<state LGD code>.json: not_wild [key, reason] and kew_not_native [key] for the state's list, and
    last [key, latest year], each listed species' latest open record placed in the state (null: no year).
    d/places.json: every district with its name, its state's LGD code and its listed species per group, for the place
    pages and the agent server."""
    shutil.rmtree(out / "d", ignore_errors=True)
    con.sql("""CREATE OR REPLACE TEMP TABLE dist_sp AS
               SELECT p.d, p.id AS key, p.wild_first_year AS first_year, p.wild_last_year AS last_year,
                      p.wild_records AS records, p.records AS all_records, p.not_wild, p.kew_not_native, s.gi
               FROM place_sp p JOIN site s ON s.key = p.id WHERE s.status < 2""")
    blank = lambda: {"rows": [], "not_wild": [], "kew_not_native": []}
    files = {}
    for d, key, y0, y1, n, n_all, why, kew in con.sql("""SELECT d, key, first_year, last_year, records, all_records,
                                                        not_wild, kew_not_native FROM dist_sp ORDER BY d, key""").fetchall():
        f = files.setdefault(d, blank())
        if why is None:
            f["rows"].append([key, y0, y1, n])
            if kew:
                f["kew_not_native"].append(key)
        else:
            f["not_wild"].append([key, why, n_all])
    for d, f in files.items():
        dump(f, out / "d" / f"{d}.json")
    states = {}
    for st, key, why in con.sql("""SELECT n.st, s.key, n.not_wild FROM state_not_wild n JOIN site s ON s.key = n.id
                                   WHERE s.status < 2 ORDER BY 1, 2""").fetchall():
        states.setdefault(st, blank())["not_wild"].append([key, why])
    for st, key in con.sql("""SELECT k.st, s.key FROM state_kew k JOIN site s ON s.key = k.id
                              WHERE s.status < 2 ORDER BY 1, 2""").fetchall():
        states.setdefault(st, blank())["kew_not_native"].append(key)
    for st, key, y in con.sql("""SELECT m.state_lgd, s.key, m.last_year FROM master_state m JOIN site s ON s.key = m.id
                                 WHERE m.observed AND s.status < 2 ORDER BY 1, 2""").fetchall():
        states.setdefault(st, blank()).setdefault("last", []).append([key, y])
    for st, f in states.items():
        del f["rows"]
        dump(f, out / "d" / f"state-{st}.json")
    groups = {}
    for d, gi, k in con.sql("SELECT d, gi, count(*) FROM dist_sp WHERE not_wild IS NULL GROUP BY 1, 2").fetchall():
        groups.setdefault(d, [0] * len(GROUPS))[gi] = k
    places = [[int(d), title(nm), str(st), groups.get(d, [0] * len(GROUPS))] for d, st, nm in duckdb.sql(
        f"SELECT dist_lgd, state_lgd, dtname FROM '{districts_path}' WHERE dist_lgd > 0 ORDER BY 1").fetchall()]
    dump({"rows": places}, out / "d" / "places.json")
    return len(files)


def group_files(out: Path, folder, rows, every=()):
    """Write <folder>/<gi>.json ({"rows": [...]}) from (group index, row) pairs, replacing the folder.
    every: group indices that get a file even with no rows."""
    shutil.rmtree(out / folder, ignore_errors=True)
    files = {gi: [] for gi in every}
    for gi, row in rows:
        files.setdefault(gi, []).append(row)
    for gi, r in files.items():
        dump({"rows": r}, out / folder / f"{gi}.json")


# mcp/rows.bin: one row per species on the list, little-endian, for the agent server (functions/lib/mcp.js), which
# reads the layout from mcp/meta.json. field: (byte offset, type, the value that means null).
MCP_FIELDS = {"group": (0, "u8", None), "status": (1, "u8", None), "iucn": (2, "u8", None),
              "suborder": (3, "u8", 0xFF), "labels": (4, "u32", None),
              "states_lo": (8, "u32", None), "states_hi": (12, "u32", None), "provinces": (16, "u32", 0xFFFFFFFF),
              "described": (20, "u16", 0), "last_year": (22, "u16", 0), "order": (24, "u16", 0xFFFF),
              "family": (26, "u16", 0xFFFF), "text": (28, "u32", None)}
MCP_ROW = struct.Struct("<BBBBIIIIHHHHI")


def mcp_files(con, out: Path):
    """mcp/rows.bin, mcp/text.txt (a line per row: key, Latin name, English name, tab-separated; a row's text field is
    the byte offset of its line) and mcp/meta.json (layout, families). Same species and order as the g files.
    The agent server scans every species of India for one answer: binary rows cost no parse time."""
    families = [f for (f,) in con.sql("SELECT DISTINCT family FROM site WHERE status < 2 AND family IS NOT NULL ORDER BY 1").fetchall()]
    fam = {f: i for i, f in enumerate(families)}
    assert len(families) < 0xFFFF
    rows, text, at = bytearray(), bytearray(), 0
    null = lambda v, n: n if v is None else v
    for gi, status, iucn_i, sub, labels, states, prov, year, last, order, family, key, name, common in con.sql("""
            SELECT s.gi, s.status, s.iucn_i, s.suborder_i, s.labels_mask, s.states_obs_mask, s.provinces_mask, s.year,
                   s.last_year, s.order_i, s.family, coalesce(s.key, ''), s.name, coalesce(e.common, '')
            FROM site s LEFT JOIN english e USING (key)
            WHERE s.status < 2 ORDER BY s.gi, s.name""").fetchall():
        rows += MCP_ROW.pack(gi, status, iucn_i, null(sub, 0xFF), labels, states & 0xFFFFFFFF, states >> 32,
                             null(prov, 0xFFFFFFFF), year or 0, last or 0, null(order, 0xFFFF),
                             fam.get(family, 0xFFFF), at)
        line = f"{key}\t{name}\t{common}\n".encode()
        text += line
        at += len(line)
    shutil.rmtree(out / "mcp", ignore_errors=True)
    (out / "mcp").mkdir(parents=True)
    (out / "mcp" / "rows.bin").write_bytes(rows)
    (out / "mcp" / "text.txt").write_bytes(text)
    dump({"version": 1, "rows": len(rows) // MCP_ROW.size, "row_bytes": MCP_ROW.size,
          "fields": {f: list(v) for f, v in MCP_FIELDS.items()}, "families": families}, out / "mcp" / "meta.json")


SITE_URL = "https://yellide.com"
SITEMAP_PARTS = 5   # fixed: site/sitemap.xml (an index) names each part; 5 x 50,000 URLs at most


def slug(name):
    """The Latin name in lower case, accents dropped, every run of other characters one hyphen: the last part of a
    species page's address. site/assets/species_model.js makes the same (tests/fixtures/species_slugs.json)."""
    s = re.sub(r"[\u0300-\u036f]", "", unicodedata.normalize("NFKD", str(name or ""))).lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def sitemap_files(con, out: Path):
    """sitemaps/species-<i>.xml: for search engines, the pages of the species worth a search: an open record from
    India or an IUCN assessment (the page fills its own title, description and summary, functions/species/[[path]].js),
    at their own address, /species/<key>/<slug>. A species goes to part shard_of(key) % parts, so it stays in the same
    file from week to week."""
    parts = [[] for _ in range(SITEMAP_PARTS)]
    for key, name in con.sql("""SELECT key, name FROM site WHERE key IS NOT NULL AND status < 2
                                  AND (status = 1 OR coalesce(iucn, 'NE') <> 'NE') ORDER BY key""").fetchall():
        parts[shard_of(key) % SITEMAP_PARTS].append(f"/species/{quote(key, safe='')}/{slug(name)}")
    assert max(len(p) for p in parts) <= 50_000, "a sitemap holds 50,000 URLs at most: raise SITEMAP_PARTS"
    shutil.rmtree(out / "sitemaps", ignore_errors=True)
    (out / "sitemaps").mkdir(parents=True)
    for i, paths in enumerate(parts):
        urls = "".join(f"<url><loc>{SITE_URL}{escape(p)}</loc></url>\n" for p in paths)
        (out / "sitemaps" / f"species-{i}.xml").write_text(
            f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n')


def state_pairs(states):
    return [[b, int(c)] for b, c in states or []]


def waiting_genus(con, n, out: Path):
    """Observations named only to genus. Per group [genera, observations] for India and per state, and
    wg/<gi>.json rows [genus, taxon, observations in India, [[state index, n]], species of the genus on the list,
    of them with no open record, threatened, endemic]. A genus with no species on the list takes its group from
    its iNaturalist iconic group."""
    end = CODES.index("end")
    # Every name the list knows for a species counts: a source may still use a genus that the Catalogue of
    # Life now treats as a synonym (iNaturalist's Athyma is Limenitis here).
    con.sql(f"""
        CREATE OR REPLACE TABLE genus_stats AS
        WITH n AS (SELECT id, name FROM site UNION SELECT id, name FROM names_in_r
                   UNION SELECT id, name FROM evidence_r WHERE name IS NOT NULL
                   UNION SELECT coalesce(m.canonical, a.key), a.name FROM alias a LEFT JOIN idmap m ON m.id = a.key
                   WHERE a.key IS NOT NULL),
        g AS (SELECT DISTINCT split_part(n.name, ' ', 1) AS genus, i.kingdom, s.*
              FROM n JOIN site s USING (id) JOIN ids i USING (id) WHERE s.status < 2)
        SELECT genus, kingdom, mode(gi) AS gi, count(*) AS docs,
               count(*) FILTER (WHERE NOT observed) AS unid, count(*) FILTER (WHERE iucn IN {THREATENED}) AS threat,
               count(*) FILTER (WHERE (labels_mask >> {end}) & 1 = 1) AS endemic
        FROM g GROUP BY 1, 2""")
    # A genus name can belong to a plant and to an animal: match the kingdom when both sides know it.
    iconic = " ".join(f"WHEN '{k}' THEN {GROUPS.index(v)}" for k, v in ICONIC_GROUP.items())
    kingdom = " ".join(f"WHEN '{k}' THEN '{v[0]}'" for k, v in INAT_HINTS.items())
    con.sql(f"""
        CREATE OR REPLACE TABLE wait_genus AS
        WITH g AS (SELECT *, CASE iconic {kingdom} END AS hk FROM inat_genus),
        m AS (SELECT g.genus, g.hk, arg_min(s, CASE WHEN s.kingdom = g.hk THEN 0 ELSE 1 END) AS s
              FROM (SELECT DISTINCT genus, hk FROM g) g JOIN genus_stats s
                ON s.genus = g.genus AND (s.kingdom IS NULL OR g.hk IS NULL OR s.kingdom = g.hk)
              GROUP BY ALL)
        SELECT g.* EXCLUDE (hk), coalesce(m.s.gi, CASE g.iconic {iconic} ELSE {GROUPS.index("Other")} END) AS gi,
               coalesce(m.s.docs, 0) AS docs, coalesce(m.s.unid, 0) AS unid, coalesce(m.s.threat, 0) AS threat,
               coalesce(m.s.endemic, 0) AS endemic
        FROM g LEFT JOIN m ON m.genus = g.genus AND m.hk IS NOT DISTINCT FROM g.hk""")
    india, by_state = per_area(con.sql(
        "SELECT state_lgd, gi, count(DISTINCT genus), sum(n) FROM wait_genus GROUP BY ALL").fetchall(), n, 2)
    group_files(out, "wg", ((gi, [genus, taxon, int(n_india), state_pairs(states), docs, unid, threat, endemic])
                            for gi, genus, taxon, n_india, states, docs, unid, threat, endemic in con.sql("""
            SELECT w.gi, w.genus, any_value(w.taxon), coalesce(sum(w.n) FILTER (WHERE w.state_lgd IS NULL), 0),
                   list([b.b, w.n] ORDER BY b.b) FILTER (WHERE b.b IS NOT NULL),
                   any_value(w.docs), any_value(w.unid), any_value(w.threat), any_value(w.endemic)
            FROM wait_genus w LEFT JOIN state_bit b USING (state_lgd)
            GROUP BY w.gi, w.genus ORDER BY w.gi, w.genus""").fetchall()))
    return {"india": india, "by_state": by_state}


def waiting(con, n, out: Path, places, coarse=None):
    """iNaturalist observations that wait for a name (needs ID), per species and area.
    Returns the summary part: per group [species, observations, species with no open record in that area],
    for India and per state. Writes w/<gi>.json: the species' g/<gi>.json row (key, name, sources, status, IUCN, labels,
    states with an open record, year), then iNaturalist taxon, observations in India, [[state index, observations], ...], so the
    site can rank each species and link it to iNaturalist's Identify page without the group file."""
    con.sql("""
        CREATE OR REPLACE TABLE wait AS
        WITH m AS (SELECT DISTINCT name, id FROM evidence_r WHERE source = 'iNaturalist' AND label = 'nid'),
        w AS (SELECT m.id, w.* FROM inat_wait w JOIN m USING (name)),
        t AS (SELECT id, arg_min(taxon, CASE WHEN raw = name THEN 0 ELSE 1 END) AS taxon FROM w GROUP BY id)
        SELECT w.id, w.state_lgd, any_value(t.taxon) AS taxon, sum(w.n) AS n
        FROM w JOIN t USING (id) GROUP BY w.id, w.state_lgd
    """)
    # "First": no open record in that area (India: anywhere; a state: in that state).
    india, by_state = per_area(con.sql("""
            SELECT w.state_lgd, s.gi, count(*), sum(w.n),
                   count(*) FILTER (WHERE CASE WHEN w.state_lgd IS NULL THEN NOT s.observed
                                               ELSE NOT list_contains(s.states_observed, w.state_lgd) END)
            FROM wait w JOIN site s USING (id) GROUP BY ALL""").fetchall(), n, 3)
    group_files(out, "w", ((gi, [*row, taxon, int(n_india), state_pairs(states)])
                           for gi, *row, taxon, n_india, states in con.sql(f"""
        SELECT s.gi, {ROW_SQL}, any_value(w.taxon), coalesce(sum(w.n) FILTER (WHERE w.state_lgd IS NULL), 0),
               list([b.b, w.n] ORDER BY b.b) FILTER (WHERE b.b IS NOT NULL)
        FROM wait w JOIN site s USING (id) LEFT JOIN state_bit b USING (state_lgd) LEFT JOIN english e ON e.key = s.key
        GROUP BY ALL ORDER BY s.gi, s.name""").fetchall()))
    counts = (coarse or {}).get("counts", {})
    return {"places": places, "india": india, "by_state": by_state, "genus": waiting_genus(con, n, out),
            "coarse": {"india": counts.get("india", {}), "by_state": {k: v for k, v in counts.items() if k != "india"}}}


def species_files(con, out: Path):
    """sp/<shard>.json for the species page: {key: [name, group index, sources, status, IUCN, labels,
    states with an open record, iNaturalist taxon, observations waiting in India, [[state index, n]],
    year described, authority, paper of a new species [sources, journal, link, after the description, latest year
    after, year of the paper], year and DOI of the IUCN assessment (from IUCN's CC BY copy on GBIF), GloBI partner
    species (null: no recorded interaction), an interaction recorded in India, 2 km cells with an open record placed in
    India (area of occupancy; null: not counted), records from India with a type status, records from India with a
    photo, DNA barcode (2: from India, BOLD; 1: anywhere, iBOL on GBIF; 0: none), names in Indian languages
    [[language code, name]], a known population trend (State of India's Birds; null: not covered), a record placed in
    India with a trait, places with an exact record (null: not counted), papers in the Bibliography of South Asian
    Ornithology and the year of the latest (birds; null: none), the population trend in IUCN's assessment (Increasing,
    Stable, Decreasing, Unknown; null: not assessed), the family (its relatives are in fam/<shard of the family>.json),
    the order, the suborder, the WII provinces with an open record, the sources that mark it endemic to India under its
    own name (as the label 'end'; null: none)]}.
    Shards as for the snapshot's species files (site_data.shard_of). Names with no key have no page."""
    parts = {}
    for key, *row, taxon, n_india, states, year, authority, paper, iucn_year, iucn_doi, partners, inter_india, cells, \
            types, photos, barcode, names, trend, traits, precise, papers, papers_latest, iucn_trend, family, order, \
            suborder, provinces, endemic_by in con.sql("""
            WITH w AS (   -- the observations that wait, per species: in India and per state
                SELECT w.id, any_value(w.taxon) AS taxon, coalesce(sum(w.n) FILTER (WHERE w.state_lgd IS NULL), 0) AS n_india,
                       list([b.b, w.n] ORDER BY b.b) FILTER (WHERE b.b IS NOT NULL) AS states
                FROM wait w LEFT JOIN state_bit b ON b.state_lgd = w.state_lgd GROUP BY w.id)
            SELECT s.key, s.name, s.gi, s.sources_mask, s.status, s.iucn_i, s.labels_mask, s.states_obs_mask,
                   w.taxon, coalesce(w.n_india, 0), w.states, s.year, s.authority, s.paper,
                   s.iucn_year, s.iucn_doi, s.partners, s.interactions_india, s.cells_2km,
                   s.types, s.photos, s.barcode, s.local_names, s.trend_known, s.traits, s.places_precise,
                   s.papers, s.papers_latest, s.iucn_trend, s.family, s."order", s.suborder, s.provinces, e.by
            FROM site s LEFT JOIN w USING (id) LEFT JOIN id_endemic e USING (id)
            WHERE s.key IS NOT NULL""").fetchall():
        parts.setdefault(shard_of(key), {})[key] = [*row, taxon, int(n_india), state_pairs(states), year, authority,
                                                    json.loads(paper) if paper else None, iucn_year, iucn_doi,
                                                    partners, inter_india, cells, types, photos, barcode,
                                                    [[x["lang"], x["name"]] for x in names] if names else None,
                                                    trend, traits, precise, papers, papers_latest, iucn_trend, family,
                                                    order, suborder, provinces, endemic_by]
    shard_files(out, "sp", parts)


# Kinds of link, from the species' own side: a GloBI type and whether the species is its subject (outgoing).
WEB_TOP = 30   # partners kept per species and kind of link (the most records first); the total is kept too
WEB_FEEDS = ("eats", "preysOn", "kills")
WEB_FLOWERS = ("pollinates", "visitsFlowersOf", "visits", "dispersesSeedsOf", "hasDispersalVector")
WEB_LIVES = ("hasHost", "parasiteOf", "pathogenOf", "ectoparasiteOf", "endoparasiteOf", "parasitoidOf",
             "endoparasitoidOf", "kleptoparasiteOf", "hyperparasiteOf", "epiphyteOf", "laysEggsOn", "livesOn",
             "livesInsideOf", "hasVector", "hasReservoirHost")


def family_files(con, out: Path):
    """fam/<shard of the family>.json for the species page's relatives: {family: [[key, name, year described, latest
    record placed in a state, states with an open record, a known population trend, DNA from India (a GBIF sequence or
    sample), barcode (2, 1, 0 as in the species files), a trait record, places with an exact record, GloBI partners, an
    interaction in India, its picture (pipeline/pictures.py; null: none), its English name (null: none), the WII provinces
    with an open record (issue #29: the page puts relatives from this species' provinces first; null: not measured)]]}: the fields
    web.js gapStates turns into the seven gaps, a thumbnail and the name, so the page reads no en/ file. Species with a
    page only."""
    parts = {}
    for family, *row in con.sql("""
            SELECT m.family, m.key, m.name, m.year, m.last_year, len(m.states_observed), m.trend_known,
                   list_contains(m.labels, 'dna'), m.barcode, m.traits, m.places_precise, m.partners, m.interactions_india, p.url,
                   e.common, m.provinces
            FROM master m LEFT JOIN pics p USING (key) LEFT JOIN english e USING (key)
            WHERE m.status < 2 AND m.key IS NOT NULL AND m.family IS NOT NULL ORDER BY m.family, m.name""").fetchall():
        parts.setdefault(shard_of(family), {}).setdefault(family, []).append(row)
    shard_files(out, "fam", parts)


def pic_files(con, out: Path):
    """pic/<shard>.json for the species page: {key: [image url, its page, by, licence, source, English common name]}
    from pipeline/pictures.py (the name: table english, as the name files give it), for species with a page. A species with none is not in the file (the page asks for a
    photo)."""
    parts = {}
    for key, *row in con.sql("""SELECT p.key, p.url, p.page, p."by", p.licence, p.source, e.common FROM pics p
                                LEFT JOIN english e USING (key)
                                WHERE p.key IN (SELECT key FROM master WHERE key IS NOT NULL)""").fetchall():
        parts.setdefault(shard_of(key), {})[key] = row
    shard_files(out, "pic", parts)


def web_files(con, edges, out: Path):
    """web/<shard>.json for the species web: {key: {"n": {kind: partners}, "p": {kind: [[partner name, its key on the
    list or null, records, records in India, [GloBI types], its English name or null]]}}}, the WEB_TOP partners with most
    records per kind.
    Kinds: eats, eaten (by), flowers (pollinates, visits, disperses seeds, from either side), lives (on or in a host),
    hosts, other. A partner is a species on the list when one of its names is (synonyms count), else GloBI's name."""
    q = lambda xs: "(" + ", ".join(f"'{x}'" for x in xs) + ")"
    con.sql("CREATE OR REPLACE TABLE name_id AS SELECT name, arg_min(id, p) AS id FROM id_names GROUP BY name")
    con.sql(f"""
        CREATE OR REPLACE TABLE web AS
        WITH e AS (
            SELECT n.id, x.partner, x.type, x.records, x.records_india,
                   CASE WHEN x.type IN {q(WEB_FEEDS)} THEN CASE WHEN x.outgoing THEN 'eats' ELSE 'eaten' END
                        WHEN x.type IN {q(WEB_FLOWERS)} THEN 'flowers'
                        WHEN x.type IN {q(WEB_LIVES)} THEN CASE WHEN x.outgoing THEN 'lives' ELSE 'hosts' END
                        ELSE 'other' END AS kind
            FROM '{edges}' x JOIN name_id n ON n.name = x.name
            WHERE n.id IN (SELECT id FROM listed WHERE key IS NOT NULL)),
        p AS (
            SELECT e.id, e.kind, coalesce(i.name, e.partner) AS pname,
                   CASE WHEN NOT starts_with(m.id, 'n:') THEN m.id END AS pkey,
                   sum(e.records) AS records, sum(e.records_india) AS india, list(DISTINCT e.type ORDER BY e.type) AS types
            FROM e LEFT JOIN name_id m ON m.name = e.partner LEFT JOIN ids i ON i.id = m.id
            WHERE m.id IS NULL OR m.id <> e.id
            GROUP BY e.id, e.kind, coalesce(m.id, e.partner), coalesce(i.name, e.partner), pkey)
        SELECT id, kind, pname, pkey, records, india, types,
               row_number() OVER (PARTITION BY id, kind ORDER BY records DESC, pname) AS rank,
               count(*) OVER (PARTITION BY id, kind) AS total
        FROM p""")
    parts = {}
    for key, kind, total, rows in con.sql(f"""
            SELECT w.id, w.kind, any_value(w.total),
                   list({{'n': w.pname, 'k': w.pkey, 'r': w.records, 'i': w.india, 't': w.types, 'e': e.common}} ORDER BY w.rank)
            FROM web w LEFT JOIN english e ON e.key = w.pkey
            WHERE w.rank <= {int(WEB_TOP)} GROUP BY w.id, w.kind ORDER BY w.id, w.kind""").fetchall():
        sp = parts.setdefault(shard_of(key), {}).setdefault(key, {"n": {}, "p": {}})
        sp["n"][kind] = total
        sp["p"][kind] = [[r["n"], r["k"], int(r["r"]), int(r["i"]), r["t"], r["e"]] for r in rows]
    return shard_files(out, "web", parts)


def described_summary(con):
    """Range of the years described, and how many species have no year in the sources."""
    lo, hi, unknown = first(con, "SELECT min(year), max(year), count(*) FILTER (WHERE year IS NULL) FROM listed")
    return {"from": lo, "to": hi, "unknown": unknown}


RECENT_YEARS = 10
ASSESSABLE_STATES = 5   # not assessed by IUCN, but with open records in this many states or more
NICHE_PLACES = 10       # places with an exact record (1 km or better): a common minimum to relate a species to climate maps
EVIDENCE = ["types", "photos", "barcodes", "barcodes_india", "local_names"]
REDLIST = ["assessed", "assessable", "out_of_date", "dd_newer", "threatened_not_recent", "endemic_not_assessed"]


def recent_from(period):
    """The first year that counts as recent for a list: 10 years before the list's year ("2026-10-26" -> 2016).
    A period with no year (a test) counts from this year."""
    year = int(period[:4]) if str(period)[:4].isdigit() else time.gmtime().tm_year
    return year - RECENT_YEARS


def group_totals(con, species_sql, n, since=None):
    """Per group [documented, with an open record, [species per IUCN category], threatened with an open record,
    open record in a state, of them recorded in a state in `since` or later (None when since is None)], from SQL that
    gives the species on a list with gi, iucn, observed, states_observed and last_year."""
    india = [[0, 0, [0] * len(IUCN_CATS), 0, 0, None if since is None else 0] for _ in range(n)]
    recent = f"last_year >= {int(since)}" if since is not None else "false"
    for gi, cat, docs, obs, thr, placed, rec in con.sql(f"""
            SELECT gi, coalesce(iucn, 'NE'), count(*), count(*) FILTER (WHERE observed),
                   count(*) FILTER (WHERE observed AND iucn IN {THREATENED}),
                   count(*) FILTER (WHERE observed AND len(states_observed) > 0),
                   count(*) FILTER (WHERE observed AND len(states_observed) > 0 AND {recent})
            FROM ({species_sql}) WHERE gi >= 0 GROUP BY ALL""").fetchall():
        row = india[gi]
        row[0] += docs; row[1] += obs; row[2][IUCN_CATS.index(cat)] += docs; row[3] += thr; row[4] += placed
        if since is not None:
            row[5] += rec
    return india


def review_names(con, cache, out: Path, ebird=frozenset(), iucn_detail=None):
    """review/names.json, names to check for people who know a group (pipeline/name_review.py). Not candidates: the
    species State of India's Birds or eBird's records from India (ebird: COL IDs) have. iucn_detail (pipeline/iucn_api.py)
    gives whether IUCN's range includes India, which puts a species whose range leaves it out first. The English
    common names (table pics, pipeline/pictures.py) let a visitor find a species by the name they know."""
    names = {n for (n,) in con.sql(f"SELECT DISTINCT name FROM names_in WHERE source IN {tuple(name_review.CHECKLISTS)}").fetchall()}
    soib = {k for (k,) in con.sql("""SELECT DISTINCT m.key FROM master m JOIN id_names n ON n.id = m.id
                                       JOIN soib s ON s.name = n.name WHERE m.key IS NOT NULL""").fetchall()}
    rows = con.sql('SELECT key, name, sources, states_observed, "group" FROM listed WHERE key IS NOT NULL').fetchall()
    iucn = dict(con.sql(f"SELECT name, in_india_list FROM '{iucn_detail}'").fetchall()) if iucn_detail else None
    common = dict(con.sql("""SELECT l.name, any_value(e.common) FROM listed l JOIN english e ON e.key = l.key
                               WHERE e.common IS NOT NULL GROUP BY l.name""").fetchall())
    return name_review.review_file(rows, cache, out, names, soib | set(ebird), iucn, common)


def held_file(con, out: Path):
    """review/held.json for Records to fix: the species the evidence rule flags (pipeline/world.py), held back from
    the counts or not. rows: [key, name, group index, still counted (a source gives it for India), records from India,
    records outside India, its one line of evidence (obs: observations; else a label code or a listing source; null:
    none)], held ones first, then by group and name."""
    rows = con.sql("""SELECT m.key, m.name, m.gi, NOT h.held, h.india, h.outside, h.line FROM id_held h JOIN master m USING (id)
                      WHERE m.key IS NOT NULL ORDER BY h.held DESC, m.gi, m.name""").fetchall()
    dump({"rows": [list(r) for r in rows]}, out / "review" / "held.json")


def site_files(con, out: Path, meta, districts_path, notes, places=None, coarse=None):
    """summary.json, g/<gi>.json, w/<gi>.json, search/<p>.json and search/places.json (format agreed with the site).
    The English common names (table pics, pipeline/pictures.py): a species is also in the search file of each word of
    its common name (Madras Treeshrew: ma and tr), with its Latin name last."""
    states = states_list(districts_path)
    bit = {int(s["code"]): i for i, s in enumerate(states)}
    con.execute("CREATE OR REPLACE TABLE state_bit AS SELECT unnest($1) AS state_lgd, unnest($2) AS b",
                [list(bit), list(bit.values())])
    orders = [o for (o,) in con.sql('SELECT DISTINCT "order" FROM master WHERE "order" IS NOT NULL ORDER BY 1').fetchall()]
    provinces = [c for c, _, _ in biogeo.PROVINCES]
    # Order and suborder: indexes into summary orders and suborders (null: not known, or not a snake or lizard).
    # Provinces: bits in the order of summary provinces (null: the snapshot has no species_zones).
    con.execute("""
        CREATE OR REPLACE TABLE site AS
        SELECT m.*, coalesce((SELECT sum(1::BIGINT << b) FROM state_bit WHERE list_contains(m.states_observed, state_lgd)), 0)
                    AS states_obs_mask,
               list_position($1, m."order") - 1 AS order_i, list_position($2, m.suborder) - 1 AS suborder_i,
               CASE WHEN m.provinces IS NOT NULL THEN coalesce(list_sum(list_transform(m.provinces,
                    lambda p: 1::BIGINT << (list_position($3, p) - 1))), 0) END AS provinces_mask
        FROM master m
    """, [orders, SUBORDERS, provinces])
    shutil.rmtree(out / "search", ignore_errors=True)
    n = len(GROUPS)
    since = recent_from(meta["period"])
    india = group_totals(con, "SELECT gi, iucn, observed, states_observed, last_year FROM listed", n, since)
    # Per state and group [with an open record, threatened with an open record, recorded there since `since`].
    by_state = {}
    for st, gi, obs, thr, rec in con.sql(f"""
            SELECT s.state_lgd, m.gi, count(*) FILTER (WHERE s.observed),
                   count(*) FILTER (WHERE s.observed AND m.iucn IN {THREATENED}),
                   count(*) FILTER (WHERE s.observed AND s.last_year >= {since})
            FROM master_state s JOIN listed m USING (id)
            GROUP BY ALL""").fetchall():
        by_state.setdefault(str(st), [[0, 0, 0] for _ in range(n)])[gi] = [obs, thr, rec]
    # Per group, in one pass: names not on the list, known only from observations that wait for a name (status 2);
    # the Linnean gap, species on the list described in `since` or later; the Darwinian gap, species on the list with
    # a DNA sequence or sample from India on GBIF (label dna).
    # Red List assessments, from IUCN's CC BY copy (category, year) with the list's own records: assessed; not
    # assessed but with open records in ASSESSABLE_STATES states or more; assessed before `since` (IUCN aims to
    # reassess every 5-10 years); Data Deficient with a placed record after the assessment; threatened with no placed
    # record since `since`; endemic and not assessed.
    unlisted, described_recent, dna = ([0] * n for _ in range(3))
    redlist = {k: [0] * n for k in REDLIST}
    interactions, interactions_india = [0] * n, [0] * n   # the Eltonian gap (GloBI)
    traits = [0] * n   # the Raunkiæran gap: a record placed in India with a life stage, a sex, or flowers or fruits
    # The Prestonian gap: species with a known population trend (State of India's Birds, or IUCN's assessment), null for
    # a group neither covers.
    trend_known = [None] * n
    niche = [0] * n   # the Hutchinsonian gap: records placed to 1 km or better at NICHE_PLACES places or more
    # Evidence per species: a type specimen and a photo from India (Linnean), a DNA barcode anywhere and from India
    # (Darwinian), a name in an Indian language.
    evidence = {k: [0] * n for k in EVIDENCE}
    papers = [None] * n   # birds with a paper in the Bibliography of South Asian Ornithology (it covers birds only)
    # The pyramid's group bars: species where the Linnean gap is known (a year described) and the Darwinian (DNA from
    # India: a sequence or sample on GBIF, or a BOLD barcode); the other five come from the counts above.
    year_known, dna_known = [0] * n, [0] * n
    for gi, u, d, s, ia, ii, tr, tk, ni, pa, yk, dk, *rest in con.sql(f"""
            SELECT gi, count(*) FILTER (WHERE status = 2 AND NOT list_contains(labels, 'frc')),   -- names that wait
                   count(*) FILTER (WHERE status < 2 AND year >= {since}),
                   count(*) FILTER (WHERE status < 2 AND list_contains(labels, 'dna')),
                   count(*) FILTER (WHERE status < 2 AND partners IS NOT NULL),
                   count(*) FILTER (WHERE status < 2 AND interactions_india),
                   count(*) FILTER (WHERE status < 2 AND traits),
                   CASE WHEN bool_or(trend_known IS NOT NULL) THEN count(*) FILTER (WHERE status < 2 AND trend_known) END,
                   count(*) FILTER (WHERE status < 2 AND places_precise >= {NICHE_PLACES}),
                   count(*) FILTER (WHERE status < 2 AND papers > 0),
                   count(*) FILTER (WHERE status < 2 AND year IS NOT NULL),
                   count(*) FILTER (WHERE status < 2 AND (list_contains(labels, 'dna') OR barcode = 2)),
                   count(*) FILTER (WHERE status < 2 AND types > 0), count(*) FILTER (WHERE status < 2 AND photos > 0),
                   count(*) FILTER (WHERE status < 2 AND barcode > 0), count(*) FILTER (WHERE status < 2 AND barcode = 2),
                   count(*) FILTER (WHERE status < 2 AND len(local_names) > 0),
                   count(*) FILTER (WHERE status < 2 AND iucn <> 'NE'),
                   count(*) FILTER (WHERE status < 2 AND iucn = 'NE' AND observed AND len(states_observed) >= {ASSESSABLE_STATES}),
                   count(*) FILTER (WHERE status < 2 AND iucn <> 'NE' AND iucn_year < {since}),
                   count(*) FILTER (WHERE status < 2 AND iucn = 'DD' AND last_year > iucn_year),
                   count(*) FILTER (WHERE status < 2 AND iucn IN {THREATENED} AND NOT coalesce(last_year >= {since}, false)),
                   count(*) FILTER (WHERE status < 2 AND iucn = 'NE' AND list_contains(labels, 'end'))
            FROM master GROUP BY gi""").fetchall():
        unlisted[gi], described_recent[gi], dna[gi], interactions[gi], interactions_india[gi], traits[gi] = u, d, s, ia, ii, tr
        trend_known[gi], niche[gi], year_known[gi], dna_known[gi] = tk, ni, yk, dk
        if GROUPS[gi] == "Birds":
            papers[gi] = pa
        for k, v in zip(EVIDENCE, rest):
            evidence[k][gi] = v
        for k, v in zip(REDLIST, rest[len(EVIDENCE):]):
            redlist[k][gi] = v
    totals = {"documented": sum(r[0] for r in india), "observed": sum(r[1] for r in india),
              "in_state": sum(r[4] for r in india), "recent": sum(r[5] for r in india), "unlisted": sum(unlisted),
              "described_recent": sum(described_recent), "dna": sum(dna),
              "redlist": {k: sum(v) for k, v in redlist.items()}}
    measured = value(con, "SELECT count(*) > 0 FROM globi")   # no GloBI table: not measured, not 0
    if measured:
        totals.update(interactions=sum(interactions), interactions_india=sum(interactions_india))
    traits_measured = value(con, "SELECT count(*) > 0 FROM ledger_trait")   # an older ledger: not measured, not 0
    if traits_measured:
        totals["traits"] = sum(traits)
    papers_measured = value(con, "SELECT count(*) > 0 FROM lit")
    if papers_measured:
        totals["papers"] = sum(p or 0 for p in papers)
    evidence_measured = value(con, "SELECT count(*) > 0 FROM evid")   # no evidence table: not measured, not 0
    if evidence_measured:
        totals.update({k: sum(v) for k, v in evidence.items()})
    niche_measured = value(con, "SELECT count(places_precise) > 0 FROM gbif_places")
    # Per group, the seven gaps in the species page's order (web.js gapStates): the species where each is known.
    gaps_known = [[year_known[gi], india[gi][5], trend_known[gi], dna_known[gi],
                   traits[gi] if traits_measured else None, niche[gi] if niche_measured else None,
                   interactions_india[gi] if measured else None] for gi in range(n)]
    summary = {**meta, "sources": SOURCES,
               "labels": [{"code": c, "name": nm, "kind": k} for c, nm, k in LABELS],
               "iucn": IUCN_CATS, "groups": GROUPS, "states": states, "india": india, "by_state": by_state,
               "unlisted": unlisted, "described_recent": described_recent, "dna": dna, "redlist": redlist,
               "interactions": interactions if measured else None,
               "interactions_india": interactions_india if measured else None,
               "traits": traits if traits_measured else None,
               "trend_known": trend_known if any(v is not None for v in trend_known) else None,
               "niche": niche if niche_measured else None, "gaps_known": gaps_known,
               **{k: v if evidence_measured else None for k, v in evidence.items()},
               "papers": papers if papers_measured else None,
               "recent_from": since,
               "orders": orders, "suborders": SUBORDERS, "provinces": [list(p) for p in biogeo.PROVINCES],
               "waiting": waiting(con, n, out, places or {}, coarse),
               "totals": totals, "described": described_summary(con), "notes": notes,
               "fields": {"g": [f for f, _ in ROW_FIELDS], "w": [f for f, _ in ROW_FIELDS] + WAIT_FIELDS,
                          "search": SEARCH_FIELDS, "sp": SP_FIELDS, "fam": FAM_FIELDS, "pic": PIC_FIELDS,
                          "web": WEB_FIELDS, "d": D_FIELDS, "dp": DP_FIELDS},
               "status": STATUS_NAMES, "threatened": list(THREATENED), "iucn_names": IUCN_NAMES, "en_shards": EN_SHARDS,
               **RIGHTS}
    dump(summary, out / "summary.json")
    species_files(con, out)
    family_files(con, out)
    group_files(out, "g", ((gi, row) for gi, *row in con.sql(
        f"SELECT gi, {ROW_SQL} FROM site s LEFT JOIN english e USING (key) WHERE status < 2 ORDER BY gi, s.name"
    ).fetchall()), range(n))
    english_files(con, out)
    mcp_files(con, out)
    sitemap_files(con, out)
    buckets = {}
    cols = "coalesce(key, ''), gi, status, iucn_i, sources_mask, labels_mask, year"
    for r in con.sql(f"SELECT name, {cols} FROM site").fetchall():
        buckets.setdefault(prefix(r[0]), []).append(list(r))
    for r in con.sql(f"SELECT e.common, {cols}, s.name FROM site s JOIN english e USING (key)").fetchall():
        for p in {prefix(w) for w in re.findall(r"[^\W\d_]{2,}", r[0])}:
            buckets.setdefault(p, []).append(list(r))
    for p, rows in buckets.items():
        dump({"rows": sorted(rows, key=lambda r: (r[0].lower(), r[0]))}, out / "search" / f"{p}.json")
    places = [[title(nm), "state", int(code), int(code)] for code, nm in
              duckdb.sql(f"SELECT DISTINCT state_lgd, stname FROM '{districts_path}' WHERE state_lgd > 0").fetchall()]
    places += [[title(nm), "district", int(d), int(s)] for d, s, nm in
               duckdb.sql(f"SELECT dist_lgd, state_lgd, dtname FROM '{districts_path}' WHERE dist_lgd > 0").fetchall()]
    dump({"rows": sorted(places, key=lambda r: (r[0].lower(), r[1]))}, out / "search" / "places.json")
    return summary


# ---------------------------------------------------------------- changes since the previous list

CHANGE_KINDS = ("observed", "state", "documented", "dropped", "iucn", "held")


def previous_list(con, parquet):
    """SQL for a published master.parquet as today's rule reads it: the species on the list, with key, name, gi,
    sources, observed (an open record), states_observed and iucn. Lists up to 2026-10-26 (with an identified column)
    counted iNaturalist needs ID as observed: there an open record is identified, or a record under the name as
    published (observed, in no state), and a species named only by iNaturalist (and IUCN) was not on the list."""
    cols = {c for (c, *_) in con.sql(f"DESCRIBE SELECT * FROM '{parquet}'").fetchall()}
    iucn = "iucn" if "iucn" in cols else "NULL::VARCHAR AS iucn"
    base = f"""coalesce(key, 'n:' || name) AS id, key, name, list_position({GROUPS!r}, "group") - 1 AS gi, sources, {iucn}"""
    if "identified" not in cols:
        return f"SELECT {base}, observed, states_observed FROM '{parquet}'"
    return f"""SELECT * FROM (
        SELECT {base}, identified OR list_contains(labels, 'vn') AS observed, states_identified AS states_observed
        FROM '{parquet}')
        WHERE observed OR len(list_filter(sources, lambda s: s NOT IN ('iNaturalist', 'IUCN'))) > 0"""


def changes(con, prev_parquet, prev_period, period_id, n_groups=len(GROUPS)):
    """Species that moved between the previous master list (a master.parquet) and this one (table master).
    Kinds: observed (a first open record in India), state (a first open record in a state), documented (new on the
    list), dropped (no longer on the list: renamed, merged, or left out as not from India), held (held back by the
    evidence rule, pipeline/world.py: a confirmed record brings it back), iucn (IUCN Red List category changed; the row
    ends with [before, now]).
    rows: [kind, key, name, group index, [states new for the species], [sources new for the species]]."""
    if not prev_parquet:
        return {"from": None, "to": period_id}
    p = previous_list(con, prev_parquet)
    cols = {c for (c, *_) in con.sql("DESCRIBE master").fetchall()}
    held = ("SELECT coalesce(key, 'n:' || name) FROM master WHERE status = 2 AND list_contains(labels, 'frc')"
            if "labels" in cols else "SELECT NULL::VARCHAR WHERE false")
    rows = con.sql(f"""
        WITH p AS ({p}),
        c AS (SELECT key, name, gi, sources, observed, states_observed, coalesce(key, 'n:' || name) AS id
              FROM master WHERE status < 2),
        j AS (SELECT c.*, p.id IS NOT NULL AS was, p.observed AS p_obs,
                     list_filter(c.states_observed, lambda s: NOT list_contains(coalesce(p.states_observed, []), s)) AS new_states,
                     list_filter(c.sources, lambda s: NOT list_contains(coalesce(p.sources, []), s)) AS new_sources
              FROM c LEFT JOIN p USING (id))
        SELECT CASE WHEN NOT was THEN 'documented'
                    WHEN observed AND NOT p_obs THEN 'observed'
                    WHEN len(new_states) > 0 THEN 'state' END AS kind,
               coalesce(key, ''), name, gi, new_states, new_sources
        FROM j WHERE kind IS NOT NULL
        UNION ALL
        SELECT CASE WHEN id IN ({held}) THEN 'held' ELSE 'dropped' END, coalesce(key, ''), name, gi, [], []
        FROM p WHERE id NOT IN (SELECT id FROM c)
        ORDER BY 1, 3""").fetchall()
    rows = [list(r) for r in rows]
    if "iucn" in cols:
        rows += [[*r[:4], [], [], [r[4], r[5]]] for r in con.sql(f"""
            SELECT 'iucn', coalesce(c.key, ''), c.name, c.gi, p.iucn, c.iucn
            FROM master c JOIN ({p}) p ON coalesce(c.key, 'n:' || c.name) = p.id
            WHERE c.status < 2 AND c.iucn IS NOT NULL AND c.iucn IS DISTINCT FROM p.iucn ORDER BY c.name""").fetchall()]
    counts = dict.fromkeys(CHANGE_KINDS, 0)
    groups = [[0, 0, 0] for _ in range(n_groups)]
    col = {"documented": 0, "observed": 1, "state": 2}
    for kind, _, _, gi, *_ in rows:
        counts[kind] += 1
        if kind in col and gi is not None and 0 <= gi < n_groups:
            groups[gi][col[kind]] += 1
    return {"from": prev_period, "to": period_id, "counts": counts, "groups": groups,
            "rows": [[k, key, name, gi, list(st), list(src), *extra] for k, key, name, gi, st, src, *extra in rows]}


# Measures of the weekly history (history.json), for India and per group.
MEASURES = ["documented", "unlisted", "observed", "in_state", "recent", "threatened", "waiting_species",
            "waiting_observations", "described_recent", "dna", "interactions", "interactions_india", "traits"]


def history_entry(summary):
    """One list's totals from its summary.json: per group [documented, not on the list (named only in observations
    that wait), with an open record, of them in a state, of them recorded in the last 10 years, threatened (IUCN CR,
    EN or VU), species and observations on iNaturalist named to species but not yet confirmed (needs ID)], and their
    sum for India; then species described in the last 10 years (the Linnean gap) and species with a DNA sequence or
    sample (the Darwinian gap). A measure a summary does not have (older lists) is null, not 0."""
    threat = [IUCN_CATS.index(c) for c in THREATENED]
    waiting = (summary.get("waiting") or {}).get("india") or []
    own = lambda key, gi: summary[key][gi] if summary.get(key) else None
    groups = []
    for gi, (d, o, cats, *rest) in enumerate(summary["india"]):
        placed, recent = (rest[1:3] + [None, None])[:2]
        groups.append([d, own("unlisted", gi), o, placed, recent, sum(cats[k] for k in threat),
                       *(waiting[gi][:2] if gi < len(waiting) else [0, 0]), own("described_recent", gi), own("dna", gi),
                       own("interactions", gi), own("interactions_india", gi), own("traits", gi)])
    india = [None if any(v is None for v in col) else sum(col) for col in zip(*groups)]
    return {"period": summary.get("period") or summary.get("month"), "india": india, "groups": groups}


def upgrade_history(h):
    """A history.json with other measures, read as today's: each value under its measure's name, null for a measure
    it did not have. A history from before open records (with identified) counted other things: None."""
    if not h or h.get("measures") == MEASURES:
        return h
    if "identified" in h.get("measures", []):
        return None
    at = {m: i for i, m in enumerate(h["measures"])}
    pick = lambda row: [row[at[m]] if m in at else None for m in MEASURES]
    return {**h, "measures": MEASURES, "lists": [{**e, "india": pick(e["india"]), "groups": [pick(g) for g in e["groups"]]}
                                                  for e in h["lists"]]}


def previous_summary(con, prev):
    """The previous list's summary.json, or, for a list from before open records (its totals have identified), its
    per-group totals read from its master.parquet with today's rule (previous_list); the waiting counts are its own."""
    s = (prev or {}).get("summary")
    if not s or "identified" not in (s.get("totals") or {}):
        return s
    india = group_totals(con, previous_list(con, prev["parquet"]), len(s["groups"]))
    return {**s, "india": india, "totals": {"documented": sum(r[0] for r in india), "observed": sum(r[1] for r in india)}}


def next_history(prev, summary):
    """This list's history: the previous list's history (or, for a list from before history.json or from before
    open records, one built from its summary) with this list added. prev: previous_layer() or None."""
    base = upgrade_history((prev or {}).get("history"))
    if not base and (prev or {}).get("summary"):
        base = history(None, prev["summary"])
    return history(base, summary)


def history(prev, summary):
    """history.json: the totals of every list so far, oldest first. This list replaces an entry of the same period."""
    entry = history_entry(summary)
    lists = [e for e in (prev or {}).get("lists", []) if e["period"] != entry["period"]] + [entry]
    return {"measures": MEASURES, "groups": summary["groups"], "lists": sorted(lists, key=lambda e: e["period"])}


def previous_period(latest, period):
    """The list to compare this one with: the period layers/master/latest.json names, or, when that is this period
    already (a second run in the same week), the one it names as previous. Monthly ids ("2026-10") sort before weekly
    ones ("2026-10-26"), so the first weekly list compares with the last monthly one."""
    if not latest:
        return None
    published = latest.get("period") or latest.get("month")
    if published == period:
        return latest.get("previous")
    return published if published and published < period else None


def english_names(rows):
    """{key: English name} from rows (key, Latin name, English name or None, the species' other English names or
    None). A name that another species of the same genus has, or ends with ("Black-headed snake" beside "Cantor's
    black-headed snake", both Sibynophis), names no one species: the species' own longer name that ends with it
    ("Duméril's Black-headed Snake") takes its place when a source gives one."""
    genus = {}
    for key, name, en, _ in rows:
        if en:
            genus.setdefault(name.split(" ")[0], []).append((key, en.casefold()))
    out = {}
    for key, name, en, others in rows:
        if not en:
            continue
        e = en.casefold()
        if any(k != key and (o == e or o.endswith(" " + e)) for k, o in genus[name.split(" ")[0]]):
            en = next((n for n in others or () if n.casefold().endswith(" " + e)), en)
        out[key] = en
    return out


def english_table(con, inputs, notes):
    """Table english (key, common): the English name for every file that names a species. iNaturalist's from the
    pictures table (any species with a photo or a name there, the list's or a partner's), else for a reptile the
    Reptile Database's, else iNaturalist's by the Latin name (pipeline/inat_names.py); then english_names tells apart
    an animal genus' species that share a name, by iNaturalist's other names for them."""
    inat, rdb = inputs.get("inat_names"), inputs.get("reptiledb")
    if not inat:
        notes.append("iNaturalist's taxonomy was not found: English names come from the pictures table only.")
    if not rdb:
        notes.append("The Reptile Database was not found: reptiles have English names from iNaturalist only.")
    groups = ", ".join(f"'{g}'" for g in REPTILE_GROUPS)
    animals = ", ".join(f"'{g}'" for g in ANIMAL_GROUPS)
    rows = con.sql(f"""
        WITH i AS (SELECT key, any_value(common) AS common FROM pics WHERE common IS NOT NULL GROUP BY key),
        n AS ({f"SELECT name, names FROM '{inat}'" if inat else "SELECT NULL::VARCHAR AS name, NULL::VARCHAR[] AS names"}),
        r AS ({f"SELECT name, english FROM '{rdb}'" if rdb else "SELECT NULL::VARCHAR AS name, NULL::VARCHAR AS english"}),
        l AS (SELECT l.key, any_value(l.name) AS name, any_value(n.names) AS names,
                     any_value(r.english) FILTER (WHERE l."group" IN ({groups})) AS rdb,
                     bool_or(l."group" IN ({animals})) AS animal
              FROM listed l LEFT JOIN n USING (name) LEFT JOIN r USING (name) WHERE l.key IS NOT NULL GROUP BY l.key)
        SELECT l.key, l.name, coalesce(i.common, l.rdb), l.names, l.animal FROM l LEFT JOIN i USING (key)
    """).fetchall()
    listed = english_names([(key, name, en or capitalise((names or [None])[0]), names if animal else None)
                            for key, name, en, names, animal in rows])
    # The list's species as english_names gives them, and the pictures table's names for the others (partners).
    con.execute("""CREATE OR REPLACE TABLE english AS
                   WITH e AS (SELECT unnest(?::VARCHAR[]) AS key, unnest(?::VARCHAR[]) AS common)
                   SELECT * FROM e UNION ALL SELECT key, any_value(common) FROM pics
                   WHERE common IS NOT NULL AND key NOT IN (SELECT key FROM e) GROUP BY key""",
                [list(listed), list(listed.values())])


def build_id(built):
    """A build's folder name from its build time: "2026-10-28T16:00:44Z" -> "20261028T160044Z" (sorts in time order)."""
    return built.replace("-", "").replace(":", "")


BUILD_RE = re.compile(r"\d{8}T\d{6}Z")
KEEP_BUILDS = 2   # per week: the current build and the one before (a page open during the switch still finds its files)


def period_base(s3, period):
    """R2 prefix of a week's current build, from layers/master/<period>/current.json. Lists from before builds had
    their files in layers/master/<period>/ itself."""
    ptr = r2.get_json(s3, f"layers/master/{period}/current.json")
    return ptr["base"] if ptr else f"layers/master/{period}/"


def previous_layer(s3, period):
    """The previous master list: {"parquet", "period", "summary", "history"}, or None. With R2, the build its pointer
    names (never a local copy, which can be out of date); without, the newest local folder before this period."""
    if s3:
        pm = previous_period(r2.get_json(s3, "layers/master/latest.json"), period)
        if not pm:
            return None
        base = period_base(s3, pm)
        parquet = r2.fetch(s3, base + "master.parquet", CACHE / f"master_{pm}.parquet")
        if not parquet:
            return None
        return {"parquet": parquet, "period": pm, "summary": r2.get_json(s3, base + "summary.json"),
                "history": r2.get_json(s3, base + "history.json")}
    older = sorted(p.name for p in (LAYERS / "master").glob("*") if p.is_dir() and p.name < period)
    if not older or not (LAYERS / "master" / older[-1] / "master.parquet").exists():
        return None
    folder = LAYERS / "master" / older[-1]
    read = lambda name: json.loads((folder / name).read_text()) if (folder / name).exists() else None
    return {"parquet": folder / "master.parquet", "period": older[-1], "summary": read("summary.json"),
            "history": read("history.json")}


def waiting_total(summary):
    return sum(g[1] for g in ((summary or {}).get("waiting") or {}).get("india", [])) if summary else None


# ---------------------------------------------------------------- build

def build(con, paths, out: Path, meta, districts_path, inputs, cache=None, s3=None, deadline=None, http=None,
          match=True, prev=None):
    """Load every input present, match names, flag, label and write the layer. inputs: {name: path or doc or None}."""
    notes = []
    start(con)
    has_dna = load_gbif(con, paths)
    if not has_dna:
        notes.append("The label \"DNA only\" uses the record type only: this snapshot's GBIF data does not mark DNA sequences.")
    if not paths.get("unlocated"):
        notes.append("This snapshot's GBIF data does not include records that cannot go in a district, so no species has the label \"No exact location\" yet.")
    if inputs.get("zsi"):
        load_zsi(con, inputs["zsi"])
    if inputs.get("wcvp"):
        load_wcvp(con, inputs["wcvp"])
    if inputs.get("lichens"):
        load_lichens(con, inputs["lichens"])
    else:
        notes.append("The lichen checklist of India was not found: lichens are listed only from records and BSI.")
    if inputs.get("bryophytes"):
        load_bryophytes(con, inputs["bryophytes"])
    else:
        notes.append("The bryophyte checklist of India was not found: mosses and liverworts are listed only from records.")
    if inputs.get("spiders"):
        load_spiders(con, inputs["spiders"])
    else:
        notes.append("The Araneae of India checklist was not found: spiders are listed only from records and ZSI.")
    if inputs.get("birds"):
        load_birds(con, inputs["birds"])
    else:
        notes.append("The bird checklist of India was not found: birds are listed only from records and ZSI.")
    if inputs.get("bsi_monographs"):
        load_bsi(con, inputs["bsi_monographs"])   # BSI's regional and family books on lichens, algae and fungi
    if inputs.get("bsi"):
        load_bsi(con, inputs["bsi"])
    else:
        notes.append("BSI checklists are not loaded yet; BSI counts only the yearly BSI Plant Discoveries editions.")
    if inputs.get("inat"):
        load_inat(con, inputs["inat"])
        if not inputs["inat"].get("complete"):
            notes.append("iNaturalist species lists are incomplete (the daily request budget); the next run adds the rest.")
    else:
        notes.append("iNaturalist species lists are not fetched yet: research grade and needs ID are empty.")
    if inputs.get("inat_genus"):
        load_inat_genus(con, inputs["inat_genus"])
    if inputs.get("newspecies"):
        load_newspecies(con, inputs["newspecies"])
    load_described(con, inputs.get("described") or {})
    # GloBI: a recorded interaction anywhere (partners: distinct partner species), and one recorded in India.
    if inputs.get("globi"):
        con.sql(f"""CREATE OR REPLACE TABLE globi AS
                    SELECT name, partners, records_india > 0 AS india FROM '{inputs["globi"]}'""")
    else:
        con.sql("CREATE OR REPLACE TABLE globi (name VARCHAR, partners BIGINT, india BOOLEAN)")
        notes.append("GloBI's species table was not found: the Eltonian gap (interactions) is not measured.")
    # The Bibliography of South Asian Ornithology (pipeline/zotero.py): papers per bird name.
    if inputs.get("zotero"):
        con.sql(f"""CREATE OR REPLACE TABLE lit AS SELECT name, papers::BIGINT AS papers, latest_year::INTEGER AS latest
                    FROM read_csv('{inputs["zotero"]}', header = true, all_varchar = true)""")
    else:
        con.sql("CREATE OR REPLACE TABLE lit (name VARCHAR, papers BIGINT, latest INTEGER)")
        notes.append("The Bibliography of South Asian Ornithology was not found: papers per bird are not counted.")
    # Endemic marks from sources that are not checklists (SoIB, IUCN): source, name.
    con.sql("CREATE OR REPLACE TABLE end_marks (source VARCHAR, name VARCHAR)")
    if inputs.get("soib"):
        from pipeline import soib
        con.sql(f"CREATE OR REPLACE TABLE soib AS {soib.trends_sql(inputs['soib'])}")
        con.sql(f"INSERT INTO end_marks SELECT 'SoIB', name FROM ({soib.endemic_sql(inputs['soib'])})")
    else:
        con.sql("CREATE OR REPLACE TABLE soib (name VARCHAR, assessed BOOLEAN, known BOOLEAN)")
        notes.append("State of India's Birds was not found: bird population trends come from IUCN only.")
    # Population trends in IUCN's assessments (pipeline/iucn_api.py), published with the owner's go-ahead (31 October 2026).
    if inputs.get("iucn_detail"):
        con.sql(f"CREATE OR REPLACE TABLE iutrend AS SELECT name, trend FROM '{inputs['iucn_detail']}'")
        # IUCN's own mark that a species is endemic to India (published on the owner's call, 25 November 2026).
        con.sql(f"INSERT INTO end_marks SELECT 'IUCN', name FROM '{inputs['iucn_detail']}' WHERE india_endemic")
    else:
        con.sql("CREATE OR REPLACE TABLE iutrend (name VARCHAR, trend VARCHAR)")
        notes.append("IUCN's assessments were not found: population trends come from State of India's Birds only.")
    # Evidence per species (pipeline/evidence.py): type specimens and photos from India and barcodes anywhere
    # (GBIF), barcodes from India (BOLD, by name), names in Indian languages (Wikidata).
    if inputs.get("evidence"):
        con.sql(f"CREATE OR REPLACE TABLE evid AS SELECT * FROM '{inputs['evidence']}'")
    else:
        con.sql("CREATE OR REPLACE TABLE evid (key VARCHAR, types BIGINT, photos BIGINT, barcodes BIGINT, "
                "names STRUCT(lang VARCHAR, name VARCHAR)[])")
        notes.append("The evidence table was not found: type specimens, photos, DNA barcodes and local names are not measured.")
    if inputs.get("bold"):
        con.sql(f"CREATE OR REPLACE TABLE bold AS SELECT name FROM read_csv('{inputs['bold']}', header = true)")
    else:
        con.sql("CREATE OR REPLACE TABLE bold (name VARCHAR)")
    if not inputs.get("zsi"):
        notes.append("ZSI checklists not found.")
    if not inputs.get("wcvp"):
        notes.append("Kew WCVP not found.")
    if not inputs.get("wcvp_ranges"):
        notes.append("Kew's native ranges were not found: no plant is flagged as not native in a place.")
    # Before matching: an overridden name is never asked of GBIF.
    n_over = apply_overrides(con, inputs.get("overrides", OVERRIDES))
    if n_over:
        notes.append(f"{n_over} name overrides applied (pipeline/ref/name_overrides.csv): reviewed corrections to where the "
                     "Catalogue of Life places a name.")
    cache = {} if cache is None else cache
    add_matches(con, cache)
    pending = to_match(con, cache)
    if match and pending:
        print(f"{len(pending)} names to match with GBIF", flush=True)
        match_names(pending, cache, s3, deadline, http)
        add_matches(con, cache)
        pending = to_match(con, cache)
    if pending:
        notes.append(f"{len(pending)} names are not yet matched with GBIF; the next run continues. "
                     "They are listed under their own name for now.")
    merged = resolve(con)
    described_years(con)
    name_table(con)
    griis_path = inputs.get("griis")
    con.sql(f"CREATE OR REPLACE TABLE griis_names AS SELECT DISTINCT name FROM '{griis_path}'" if griis_path
            else "CREATE OR REPLACE TABLE griis_names (name VARCHAR)")
    if not griis_path:
        notes.append("GRIIS India was not found: no species is marked as introduced in India.")
    place_rules(con, paths["ledger"], districts_path, inputs.get("wcvp_ranges"))
    evidence_lines(con)
    world_table(con, inputs.get("world"), inputs.get("world_want"), notes)
    flags(con)
    out.mkdir(parents=True, exist_ok=True)
    if inputs.get("pictures"):
        con.sql(f"""CREATE OR REPLACE TABLE pics AS SELECT key, url, page, "by", licence, source, nullif(common, '') AS common
                     FROM '{inputs['pictures']}'""")   # read once: the photos and the English common names
    else:
        con.sql("""CREATE OR REPLACE TABLE pics (key VARCHAR, url VARCHAR, page VARCHAR, "by" VARCHAR, licence VARCHAR,
                   source VARCHAR, common VARCHAR)""")
        shutil.rmtree(out / "pic", ignore_errors=True)
        notes.append("The pictures table was not found: species pages show no photo.")
    english_table(con, inputs, notes)
    if inputs.get("pictures"):
        pic_files(con, out)
    if inputs.get("globi_edges"):
        web_files(con, inputs["globi_edges"], out)
    else:
        shutil.rmtree(out / "web", ignore_errors=True)
    con.sql(f"""COPY (SELECT key, name, "group", sources, observed, iucn, labels, states_observed, last_year, iucn_year,
                            year, authority, "order", suborder, provinces FROM listed) TO '{out / 'master.parquet'}' (FORMAT parquet, COMPRESSION zstd)""")
    con.sql(f"COPY (SELECT * EXCLUDE (id) FROM master_state WHERE id IN (SELECT id FROM listed)) "
            f"TO '{out / 'master_state.parquet'}' (FORMAT parquet, COMPRESSION zstd)")
    review_names(con, cache, out, ebird_india.keys(inputs.get("ebird_india")), inputs.get("iucn_detail"))
    held_file(con, out)
    summary = site_files(con, out, meta, districts_path, notes, (inputs.get("inat") or {}).get("places"),
                         inputs.get("inat_coarse"))
    district_files(con, districts_path, out)
    ch = changes(con, prev and prev["parquet"], prev and prev["period"], meta["period"])
    if prev:
        ch["waiting"] = {"before": waiting_total(prev.get("summary")), "now": waiting_total(summary)}
    dump(ch, out / "changes.json")
    dump(next_history(prev and {**prev, "summary": previous_summary(con, prev)}, summary), out / "history.json")
    summary["merged_ids"] = merged
    summary["names_pending_match"] = len(pending)
    return summary


CODE = sorted((ROOT / "pipeline").glob("*.py")) + sorted((ROOT / "pipeline" / "ref").glob("*.csv"))


def fingerprint(paths, inputs, cache, extra=None, code=None):
    """What a layer is built from (its inputs and the pipeline's code and reference tables): the same fingerprint
    gives the same files."""
    h = hashlib.sha256(json.dumps(extra, sort_keys=True).encode())
    for p in [*paths.values(), *(inputs.get(k) for k in ("zsi", "wcvp", "bsi", "bsi_monographs", "globi", "globi_edges", "soib", "ebird_india", "lichens",
                                                     "bryophytes", "spiders", "birds", "zotero", "evidence", "bold", "iucn_detail", "pictures", "wcvp_ranges", "griis", "reptiledb", "inat_names",
                                                     "world")),
              *(inputs.get("described") or {}).values()]:
        h.update((sha256(p) if isinstance(p, Path) and p.exists() else "-").encode())
    for k in ("inat", "newspecies", "inat_genus", "inat_coarse"):
        h.update(json.dumps(inputs.get(k), sort_keys=True).encode())
    h.update(json.dumps(cache, sort_keys=True).encode())
    for p in CODE if code is None else code:
        h.update(sha256(p).encode())
    return h.hexdigest()[:16]


def publish(s3, out: Path, period, build, info):
    """Upload a build to its own folder, then point to it: every file (sync_files raises if one fails, and then no
    pointer moves), the manifest, the week's current.json, latest.json. The site reads one build or the other, never a
    mix. Then older builds and copies go (prune). A rerun skips what R2 holds."""
    base = f"layers/master/{period}/{build}/"
    files = [p for p in sorted(out.rglob("*")) if p.is_file() and p.name != "manifest.json"]
    sent = r2.sync_files(s3, ((p, base + p.relative_to(out).as_posix()) for p in files))
    r2.sync_file(s3, out / "manifest.json", base + "manifest.json")
    r2.put_json(s3, {"period": period, "build": build, "base": base}, f"layers/master/{period}/current.json")
    r2.put_json(s3, {**info, "base": base}, "layers/master/latest.json")
    gone = prune(s3, period, build)
    print(f"published {base}: {sent} of {len(files)} files uploaded (the rest were unchanged); "
          f"{gone} files of older builds and copies deleted", flush=True)


def prune(s3, period, current):
    """Retention of the master list in R2. This week (period): the current build and the one before. A past week:
    only the build its current.json names (its last build). In a week with a pointer, the files from before builds
    go too; a week with no pointer keeps them (its only copy). The build latest.json names is never deleted, nor
    anything outside layers/master/<week>/. Returns the files deleted."""
    live = (r2.get_json(s3, "layers/master/latest.json") or {}).get("base")
    by_week = {}
    for k in r2.list_keys(s3, "layers/master/"):
        parts = k.split("/")
        if len(parts) >= 4:
            by_week.setdefault(parts[2], []).append(k)
    gone = []
    for week, keys in by_week.items():
        ptr = r2.get_json(s3, f"layers/master/{week}/current.json")
        if not ptr:
            continue
        builds = sorted({k.split("/")[3] for k in keys if k.count("/") >= 4 and BUILD_RE.fullmatch(k.split("/")[3])})
        keep = (set(builds[-KEEP_BUILDS:]) | {current}) if week == period else {ptr["build"]}
        for k in keys:
            folder = k.split("/")[3]
            if k.endswith(f"/{week}/current.json") or (live and k.startswith(live)):
                continue
            if folder in keep and k.count("/") >= 4:
                continue
            gone.append(k)
    return r2.delete_keys(s3, gone)


def run(a):
    start = time.monotonic()   # --minutes counts from here: the input refreshes take part of the job's time too
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=True)
    s3 = None
    if os.environ.get("R2_ENDPOINT"):
        s3 = r2.client()
    if a.cmd == "seed":
        return seed(s3)
    snapshot = a.snapshot
    if not snapshot:
        snapshot = (r2.get_json(s3, "latest.json") or {}).get("run_id") if s3 else None
        if not snapshot:
            raise SystemExit("no --snapshot given and no published snapshot found")
    week = period()
    out = LAYERS / "master" / week
    paths = snapshot_input(s3, snapshot)
    inat_doc, inat_month = layer_input(s3, "inat", "species_counts", "species_counts.json")
    ns_doc, ns_month = layer_input(s3, "newspecies", "file", "new_species.json")
    genus_doc, _ = layer_input(s3, "inat", "genus_counts", "genus_counts.json")
    coarse_doc, _ = layer_input(s3, "inat", "coarse_counts", "coarse_counts.json")
    http = health.session()
    inputs = {"zsi": zsi_input(s3), "wcvp": wcvp_input(s3), "bsi": bsi_input(s3), "globi": globi_input(s3), "globi_edges": globi_edges_input(s3),
              "soib": soib.refresh(http, s3, CACHE / "soib"), "ebird_india": ebird_india.refresh(http, s3, CACHE / "ebird"),
              "lichens": lichens_input(s3),
              "bryophytes": bryophytes_input(s3), "spiders": spiders_input(s3), "birds": birds_input(s3), "zotero": zotero_input_refreshed(http, s3),
              "iucn_detail": iucn_detail_input(s3),
              "bsi_monographs": bsi_monographs_input(s3), "wcvp_ranges": wcvp_ranges_input(s3),
              "griis": griis.refresh(http, s3, CACHE / "griis"),
              "reptiledb": reptiledb.refresh(http, s3, CACHE / "reptiledb"),
              "inat_names": inat_names.refresh(http, s3, CACHE / "inat_names"), "inat": inat_doc, "newspecies": ns_doc,
              "inat_genus": genus_doc, "inat_coarse": coarse_doc}
    cache = match_cache(s3)
    con = duckdb.connect()
    from pipeline import districts
    districts.ensure(health.ua())
    iucn_meta = iucn.table(con, http, s3)
    inputs["described"] = described.sync(http, s3)
    prev = previous_layer(s3, week)
    inputs["evidence"], inputs["bold"] = evidence_input(http, s3, paths, prev)
    inputs["pictures"] = pictures_input(http, s3, prev)
    inputs["world"] = world_input(http, s3)
    inputs["world_want"] = lambda keys: world.want(s3, keys)
    extra = [iucn_meta.get("etag"), prev and sha256(prev["parquet"])]
    fp_before = fingerprint(paths, inputs, cache, extra)
    remote = r2.get_json(s3, period_base(s3, week) + "manifest.json") if s3 else None
    local = json.loads((out / "manifest.json").read_text()) if (out / "manifest.json").exists() else None
    old = local or remote
    if old and old.get("inputs") == fp_before and not old.get("names_pending_match") and not a.force:
        print(f"layers/master/{week}: already built from the same inputs ({fp_before}); nothing to do")
        if not local:
            return  # built and published by an earlier run
    else:
        deadline = start + a.minutes * 60 if a.minutes else None
        meta = {"period": week, "snapshot": snapshot, "built": now()}
        summary = build(con, paths, out, meta, districts.PATH, inputs, cache, s3, deadline, http, match=not a.no_match,
                        prev=prev)
        manifest = {**meta, "build": build_id(meta["built"]), "inputs": fingerprint(paths, inputs, cache, extra), "names_pending_match": summary["names_pending_match"],
                    "merged_ids": summary["merged_ids"], "totals": summary["totals"],
                    "sources": {"snapshot": snapshot, "inat_species_counts": inat_month, "newspecies": ns_month,
                                "zsi": bool(inputs["zsi"]), "wcvp": bool(inputs["wcvp"]), "bsi_checklist": bool(inputs["bsi"]),
                                "wcvp_ranges": bool(inputs["wcvp_ranges"]),
                                "iucn": iucn_meta},
                    "files": {p.relative_to(out).as_posix(): p.stat().st_size for p in sorted(out.rglob("*")) if p.is_file()}}
        (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
        print(json.dumps({"totals": summary["totals"], "pending": summary["names_pending_match"],
                          "notes": summary["notes"]}, indent=1))
    if a.publish:
        if not s3:
            raise SystemExit("--publish needs the R2_* environment variables")
        built = json.loads((out / "manifest.json").read_text())
        if remote and remote.get("inputs") == built["inputs"] and not a.force:
            print(f"layers/master/{week} is already published from the same inputs")
            return
        info = {"period": week, "previous": prev and prev["period"], "updated": now(), "snapshot": snapshot}
        publish(s3, out, week, built.get("build") or build_id(built["built"]), info)


def main():
    util.on_sigterm()
    p = argparse.ArgumentParser()
    p.add_argument("cmd", nargs="?", default="build", choices=["build", "seed"])
    p.add_argument("--snapshot", help="published snapshot run id, e.g. 2026-10 (default: the latest)")
    p.add_argument("--minutes", type=int, help="stop GBIF name matching this many minutes after the run started; the next run continues")
    p.add_argument("--no-match", action="store_true", help="do not ask GBIF for new names (use the cache only)")
    p.add_argument("--force", action="store_true", help="rebuild even if the inputs are unchanged")
    p.add_argument("--publish", action="store_true")
    run(p.parse_args())


if __name__ == "__main__":
    main()
