"""English names of reptiles from The Reptile Database (Uetz, P. & Hošek, J. (2026), The Reptile Database,
doi:10.48580/d37s), the copy its editors publish on ChecklistBank (dataset 1008) under CC BY 4.0.

The master list takes a reptile's English name from iNaturalist first (the pictures table); this fills only the
species iNaturalist has none for (254 of 361 such reptiles of India on 25 Nov 2026, Ophiophagus kaalinga among them).

One English name per accepted species, under its own name: the first listed with no brackets, else the first whose
brackets hold a second name ("Ladder Keelback (Hoge's Keelback)" is Ladder Keelback). A name with a subspecies in
square brackets ("Mirza's Pipe-Snake [mirzae]") or a lowercase epithet in brackets ("(leptieni)") is a subspecies'
name and never the species'.

Each run asks ChecklistBank for the dataset's version (one small request) and downloads the export (about 25 MB)
only when the version is new: two or three times a year (pipeline/kept.py). Kept in R2
cache/master/reptiledb_english.parquet; a run that cannot reach ChecklistBank uses that copy, else the last local one.
"""

import csv
import io
import re
import zipfile
from pathlib import Path

import duckdb

from pipeline import kept

DATASET_API = "https://api.checklistbank.org/dataset/1008"
EXPORT = DATASET_API + "/export.zip"
R2_KEY = "cache/master/reptiledb_english.parquet"
READ = 2   # how english() reads the export; a new number makes the kept table again from the same version

SUBSPECIES = re.compile(r"\[|\(\s*(?:[a-z]+|[A-Z]\.[^)]*)\s*\)|also general")   # [mirzae], (leptieni), (C. c. x)
BRACKETS = re.compile(r"\s*\([^)]*\)\s*")
QUOTES = "\"“”‘’'"
BROKEN = re.compile(r"[()\[\]“”\";]")   # left after cleaning: a name cut short or run into a note
PLACEHOLDER = re.compile(r"not available|not given", re.IGNORECASE)   # "English common name not available": no name


def clean(name):
    """The species' name from one listed English name, or None when it is a subspecies' or a note."""
    if SUBSPECIES.search(name):
        return None
    name = " ".join(BRACKETS.sub(" ", name).split()).strip(QUOTES + " ")
    return name if name and not BROKEN.search(name) and not PLACEHOLDER.search(name) else None


def english(zip_bytes):
    """{accepted species name: English name} from a ColDP export."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        read = lambda f: csv.DictReader(io.TextIOWrapper(z.open(f), "utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE)
        species = {r["col:ID"]: r["col:scientificName"] for r in read("NameUsage.tsv")
                   if r["col:status"] == "accepted" and r["col:rank"] == "species"}
        listed = {}
        for r in read("VernacularName.tsv"):
            if r["col:language"] == "eng" and r["col:taxonID"] in species:
                listed.setdefault(species[r["col:taxonID"]], []).append(r["col:name"])
    out = {}
    for name, names in listed.items():
        plain = [n.strip(QUOTES + " ") for n in names if not re.search(r"[(\[]", n)]
        plain = [n for n in plain if n and not BROKEN.search(n) and not PLACEHOLDER.search(n)]
        best = plain[0] if plain else next(filter(None, map(clean, names)), None)
        if best:
            out[name] = best
    return out


def refresh(http, s3, cache: Path):
    """The names table (name, english, version), made again only for a new version (pipeline/kept.py). None when
    there is no copy at all."""
    def version():
        r = http.get(DATASET_API, timeout=60)
        r.raise_for_status()
        return f"{r.json()['version']}/{READ}"

    def build(version, part):
        r = http.get(EXPORT, params={"format": "ColDP", "extended": "true"}, timeout=600)
        r.raise_for_status()
        got = english(r.content)
        duckdb.execute(f"""COPY (SELECT unnest(?::VARCHAR[]) AS name, unnest(?::VARCHAR[]) AS english, ?::VARCHAR AS version
                                ORDER BY 1) TO '{part}' (FORMAT parquet)""", [list(got), list(got.values()), version])
        return len(got)

    return kept.refresh(s3, cache / Path(R2_KEY).name, R2_KEY, "Reptile Database", version, build)
