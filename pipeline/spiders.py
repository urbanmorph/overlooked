"""The spiders of India: Caleb, J.T.D. and Sankaran, P.M. Araneae of India, online at https://indianspiders.in
(updated each year from the World Spider Catalog; about 2,000 species in 63 families). Issue #28, point 3: a spider
named in this checklist is an Indian species by its record keepers, so the evidence rule (pipeline/world.py) does
not hold it back.

Terms: the site states its copyright and no open licence. We use the names as facts for the India list and publish
only counts, as for the bryophyte checklist.

The checklist page has one table: Family (only on a family's first row), S.No. (from 1 in each family), Species (the
name in italics, then the authority). The name is read from the start of the Species cell, not from the italics (some
rows put the authority in italics, or "et al" after the name). No endemic mark is given, so none is taken.

Cache and idempotency: the page and the parsed table are kept in data/cache/spiders/ and in R2 cache/spiders/ (never
served); a second run downloads nothing and uploads nothing. The site's yearly update is read by removing the cached
page (locally and in R2) and running again.

Usage: .venv/bin/python -m pipeline.spiders [--publish]
"""

import html
import re
import sys
from pathlib import Path

from pipeline import checklist

ROOT = Path(__file__).resolve().parent.parent
URL = "https://indianspiders.in/checklist/"
CACHE = ROOT / "data" / "cache" / "spiders"
R2_DIR = "cache/spiders/"
FILE, KIND, TABLE = "araneae_of_india.html", "html", "spider_checklist.csv"
FIELDS = ["family", "no", "name", "genus"]
LEAST = 1985          # species in the 2026 version: a page that reads fewer has changed its layout
ROW = re.compile(r"<tr\b.*?</tr>", re.DOTALL)
CELL = re.compile(r"<td\b[^>]*>(.*?)</td>", re.DOTALL)
LOOKALIKE = str.maketrans("аеорсхуі", "aeopcxyi")   # Cyrillic letters typed for Latin ones
NAME = re.compile(r"([A-Z][a-z]+) ([a-z][a-z-]+)(?: ([a-z][a-z-]+)\b(?![.,]))?")


def text(cell):
    t = html.unescape(re.sub(r"<[^>]+>", " ", cell)).replace("\xa0", " ").translate(LOOKALIKE)
    return re.sub(r"\s+", " ", t).strip()


def parse(path):
    """One row per species: family, number in the family, name ("Genus epithet [subspecies]"), genus."""
    rows, family = [], None
    for tr in ROW.findall(Path(path).read_text(encoding="utf-8")):
        cells = [text(c) for c in CELL.findall(tr)]
        if len(cells) != 3 or not cells[1].isdigit():
            continue                                  # the header row, or a row of another layout
        family = cells[0] or family
        m = NAME.match(cells[2])
        name = " ".join(p for p in m.groups() if p) if m else None
        rows.append({"family": family, "no": int(cells[1]), "name": name, "genus": m[1] if m else None})
    return rows


def check(rows, least=LEAST):
    problems = [] if len(rows) >= least else [f"{len(rows)} species; the page has had at least {least}"]
    nxt = {}
    for r in rows:
        want = nxt.get(r["family"], 1)
        if r["no"] != want and r["family"] not in {p.split(":")[0] for p in problems}:
            problems.append(f"{r['family']}: numbers not in order at {want} (read {r['no']})")
        nxt[r["family"]] = r["no"] + 1
    return problems + [f"{r['family']} {r['no']}: no name" for r in rows if not r["name"]]


def summary(rows):
    return f"{len(rows)} species in {len({r['family'] for r in rows})} families"


def run(http, s3=None, cache=CACHE):
    """Fetch (once), parse, check and keep the table; with s3, both files in R2 (uploaded only when changed)."""
    return checklist.run(sys.modules[__name__], http, s3, cache)


if __name__ == "__main__":
    checklist.main(sys.modules[__name__])
