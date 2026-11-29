"""English names of species from iNaturalist's taxonomy archive (Darwin Core, inaturalist.org/taxa), by Latin name.

The pictures table (pipeline/pictures.py) finds a species' iNaturalist name only through Wikidata's link to the
iNaturalist taxon (P3151). Some species have no such link: on 29 Nov 2026 the Indian Flying Fox (Pteropus medius) and
the Small Indian Mongoose (Urva auropunctata) had no English name on the site. This table gives each species'
English names under its Latin name, in iNaturalist's order: the first is the name iNaturalist shows, the others the
names it is also known by (pipeline/master.py english_names uses them to tell apart a genus' species that share a
name). A Latin name on more than one iNaturalist species (a homonym across kingdoms) is left out.

The archive says taxonomic information is not creative work. About 80 MB, published about once a month: each run asks
for its Last-Modified date (one HEAD request) and downloads it only when the date is new (pipeline/kept.py). Kept in
R2 cache/master/inat_english.parquet; the archive and the files read from it are not kept.
"""

import csv
import io
import shutil
import zipfile
from pathlib import Path

import duckdb

from pipeline import kept

ARCHIVE = "https://www.inaturalist.org/taxa/inaturalist-taxonomy.dwca.zip"
R2_KEY = "cache/master/inat_english.parquet"
TAXA, ENGLISH = "taxa.csv", "VernacularNames-english.csv"
CHUNK = 1 << 20


def english(zip_path: Path, work: Path):
    """{Latin name of a species: [English names, iNaturalist's first]} from the archive."""
    with zipfile.ZipFile(zip_path) as z:
        z.extract(TAXA, work)
        names = {}
        for r in csv.DictReader(io.TextIOWrapper(z.open(ENGLISH), "utf-8")):
            if r["vernacularName"].strip():
                names.setdefault(r["id"], []).append(r["vernacularName"].strip())
    species = duckdb.sql(f"""SELECT any_value(id), scientificName FROM read_csv('{work / TAXA}', all_varchar = true,
                                 quote = '"', escape = '"', header = true)
                             WHERE taxonRank = 'species' GROUP BY scientificName HAVING count(*) = 1""").fetchall()
    return {name: names[i] for i, name in species if i in names}


def refresh(http, s3, cache: Path):
    """The names table (name, names[], version), made again only for a new archive. None when there is no copy."""
    def version():
        r = http.head(ARCHIVE, timeout=60, allow_redirects=True)
        r.raise_for_status()
        return r.headers["Last-Modified"]

    def build(version, part):
        work = cache / "inat_taxonomy"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        try:
            r = http.get(ARCHIVE, stream=True, timeout=600)
            r.raise_for_status()
            with open(work / "archive.zip", "wb") as f:
                f.writelines(r.iter_content(CHUNK))
            got = english(work / "archive.zip", work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        duckdb.execute(f"""COPY (SELECT unnest(?::VARCHAR[]) AS name, unnest(?::VARCHAR[][]) AS names, ?::VARCHAR AS version
                                ORDER BY 1) TO '{part}' (FORMAT parquet)""", [list(got), list(got.values()), version])
        return len(got)

    return kept.refresh(s3, cache / Path(R2_KEY).name, R2_KEY, "iNaturalist taxonomy", version, build)
