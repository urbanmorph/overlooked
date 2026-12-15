"""The birds of India: Praveen J. and Jayapal R., Checklist of the birds of India (Indian BIRDS), online at
https://indianbirds.in/india/ (v10.1, 15 May 2026: 1,211 regular species, 142 vagrants and 29 historical; eBird/Clements
taxonomy). A bird named on its main list is an Indian species by its record keepers, so the evidence rule
(pipeline/world.py) does not hold it back, and current names (Ardea coromanda) reach species the ZSI list gives under
older ones.

Terms: the site states its copyright and no open licence. We use the names as facts for the India list and publish
only counts, as for the spider checklist (pipeline/spiders.py).

The workbook (.xlsx; the server calls it text/plain) has the main list on the sheet named India_Checklist_<version>,
and two appendices: Appendix 1, species "that have occurred in the country by virtue of human assistance" (escaped and
feral birds such as the Muscovy Duck), and Appendix 2, species whose origin is not known. All three are kept in the
table; only the main list names Indian species (pipeline/master.py load_birds). Columns are read by their header, and
the sheets by their names, with the standard library (an .xlsx is a zip of XML).

Cache and idempotency: the workbook and the parsed table are kept in data/cache/birds/ and in R2 cache/birds/ (never
served); a second run downloads nothing and uploads nothing. A new version has a new address: change URL and run again.

Usage: .venv/bin/python -m pipeline.birds [--publish]
"""

import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from pipeline import checklist

ROOT = Path(__file__).resolve().parent.parent
URL = "https://indianbirds.in/wp-content/uploads/2026/05/India-Checklist_v10_1.xlsx"
CACHE = ROOT / "data" / "cache" / "birds"
R2_DIR = "cache/birds/"
FILE, KIND, TABLE = "india_checklist.xlsx", None, "bird_checklist.csv"   # no Content-Type check: parse() checks
FIELDS = ["list", "no", "order", "family", "name", "genus", "vagrant", "historical"]
LEAST = 1350          # main-list species in v10.1 (1,382): a workbook that reads fewer has changed its layout
SHEETS = {"main": re.compile(r"India_Checklist"), "appendix 1": re.compile(r"Appendix 1"),
          "appendix 2": re.compile(r"Appendix 2")}
NAME = re.compile(r"([A-Z][a-z]+) ([a-z][a-z-]+)")
M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def sheets(path):
    """{sheet name: [[cell text by column letter]]} of an .xlsx, text from the shared strings or the cell itself."""
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise SystemExit(f"birds: {path} is not an Excel workbook (a challenge page?); download it by hand")
    strings = [] if "xl/sharedStrings.xml" not in z.namelist() else [
        "".join(t.text or "" for t in si.iter(M + "t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml"))]
    rels = {r.get("Id"): r.get("Target").lstrip("/").removeprefix("xl/")
            for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    out = {}
    for s in ET.fromstring(z.read("xl/workbook.xml")).find(M + "sheets"):
        rows = []
        for row in ET.fromstring(z.read("xl/" + rels[s.get(REL)])).iter(M + "row"):
            cells = {}
            for c in row.iter(M + "c"):
                v = c.find(M + "v")
                text = (strings[int(v.text)] if c.get("t") == "s" else v.text) if v is not None \
                    else "".join(t.text or "" for t in c.iter(M + "t"))
                cells[c.get("r").rstrip("0123456789")] = (text or "").strip()
            rows.append(cells)
        out[s.get("name")] = rows
    return out


def parse(path):
    """One row per species: the list it is on (main, appendix 1, appendix 2), its number there, order, family, name
    ("Genus epithet"), genus, and on the main list whether it is a vagrant or historical."""
    book, rows = sheets(path), []
    for which, pattern in SHEETS.items():
        for name, table in book.items():
            if not pattern.match(name) or not table:
                continue
            for cells in table[1:]:
                r = {table[0][k]: v for k, v in cells.items() if k in table[0]}     # by header, not by column
                no = r.get("Sl No", "")
                if not no.isdigit():
                    continue                                              # an empty row at the end
                m = NAME.match(" ".join(r.get("Scientific Name", "").split()))
                rows.append({"list": which, "no": int(no), "order": r.get("Order"), "family": r.get("Family"),
                             "name": m[0] if m else None, "genus": m[1] if m else None,
                             "vagrant": r.get("Vagrant") == "X", "historical": r.get("Historical") == "X"})
    return rows


def check(rows, least=LEAST):
    main = [r for r in rows if r["list"] == "main"]
    problems = [] if len(main) >= least else [f"{len(main)} species on the main list; the checklist has had at least {least}"]
    want = 1
    for r in main:
        if r["no"] != want:
            problems.append(f"main: numbers not in order at {want} (read {r['no']})")
            break
        want += 1
    return problems + [f"{r['list']} {r['no']}: no name" for r in rows if not r["name"]]


def summary(rows):
    main = [r for r in rows if r["list"] == "main"]
    a1, a2 = (sum(r["list"] == w for r in rows) for w in ("appendix 1", "appendix 2"))
    return (f"{len(main)} species on the main list ({sum(r['vagrant'] for r in main)} vagrant, "
            f"{sum(r['historical'] for r in main)} historical); {a1} in appendix 1, {a2} in appendix 2")


def run(http, s3=None, cache=CACHE):
    """Fetch (once), parse, check and keep the table; with s3, both files in R2 (uploaded only when changed)."""
    return checklist.run(sys.modules[__name__], http, s3, cache)


if __name__ == "__main__":
    checklist.main(sys.modules[__name__])
