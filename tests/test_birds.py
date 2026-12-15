"""The birds of India (pipeline/birds.py): names read from the India Checklist workbook, with its two appendices."""

import zipfile

import pytest

from pipeline import birds

HEAD = ["Sl No", "Order", "Family", "Species", "English Name", "Scientific Name", "Authority", "Alternative Names",
        "Vagrant", "Historical"]
MAIN = [HEAD,
        ["1", "Anseriformes", "Anatidae", "Fulvous Whistling-Duck Dendrocygna bicolor", "Fulvous Whistling-Duck",
         "Dendrocygna bicolor", "(Vieillot, 1816)", "", "", ""],
        ["2", "Gruiformes", "Rallidae", "Red-legged Crake Rallina fasciata", "Red-legged Crake", "Rallina  fasciata ",
         "(Raffles, 1822)", "", "X", ""],
        ["3", "Pelecaniformes", "Ardeidae", "Eastern Cattle Egret Ardea coromanda", "Eastern Cattle Egret",
         "Ardea coromanda", "(Boddaert, 1783)", "", "", "X"]]
APP1 = [HEAD[:7], ["1", "Anseriformes", "Anatidae", "Muscovy Duck Cairina moschata", "Muscovy Duck", "Cairina moschata",
                   "(Linnaeus 1758)"]]
APP2 = [HEAD[:7], ["1", "Ciconiiformes", "Threskiornithidae", "African Sacred Ibis Threskiornis aethiopicus",
                   "African Sacred Ibis", "Threskiornis aethiopicus", "(Latham, 1790)"], [""]]
M = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def col(i):
    return chr(ord("A") + i)


def sheet(rows, strings):
    """A worksheet: text in the shared strings (as Excel writes it), numbers inline."""
    out = []
    for n, row in enumerate(rows, 1):
        cells = []
        for i, v in enumerate(row):
            if v.isdigit():
                cells.append(f'<c r="{col(i)}{n}"><v>{v}</v></c>')
            else:
                strings.append(v)
                cells.append(f'<c r="{col(i)}{n}" t="s"><v>{len(strings) - 1}</v></c>')
        out.append(f'<row r="{n}">{"".join(cells)}</row>')
    return f'<worksheet {M}><sheetData>{"".join(out)}</sheetData></worksheet>'


@pytest.fixture
def book(tmp_path):
    p, strings = tmp_path / "india.xlsx", []
    sheets = [("README", [["FOR", "README"]]), ("India_Checklist_10_1", MAIN), ("Appendix 1", APP1),
              ("Appendix 2", APP2)]
    with zipfile.ZipFile(p, "w") as z:
        for i, (_, rows) in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", sheet(rows, strings))
        z.writestr("xl/workbook.xml", f'<workbook {M} {R}><sheets>' + "".join(
            f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, (n, _) in enumerate(sheets, 1)) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(
                       f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml"/>' for i in range(1, 5)) + "</Relationships>")
        z.writestr("xl/sharedStrings.xml", f'<sst {M}>' + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")
    return p


def test_the_main_list_and_both_appendices_by_name(book):
    rows = birds.parse(book)
    assert [(r["list"], r["no"], r["name"], r["family"]) for r in rows] == [
        ("main", 1, "Dendrocygna bicolor", "Anatidae"), ("main", 2, "Rallina fasciata", "Rallidae"),
        ("main", 3, "Ardea coromanda", "Ardeidae"),
        ("appendix 1", 1, "Cairina moschata", "Anatidae"),            # in India by human assistance
        ("appendix 2", 1, "Threskiornis aethiopicus", "Threskiornithidae"),   # origin not known
    ]
    assert [(r["vagrant"], r["historical"]) for r in rows[:3]] == [(False, False), (True, False), (False, True)]
    assert rows[0]["genus"] == "Dendrocygna" and rows[0]["order"] == "Anseriformes"


def test_check_finds_a_short_list_gaps_and_no_names(book):
    rows = birds.parse(book)
    assert birds.check(rows, least=3) == []
    assert birds.check(rows, least=4) == ["3 species on the main list; the checklist has had at least 4"]
    assert birds.check([r for r in rows if r["no"] != 2], least=1) == ["main: numbers not in order at 2 (read 3)"]
    rows[1]["name"] = None
    assert birds.check(rows, least=1) == ["main 2: no name"]


def test_summary(book):
    assert birds.summary(birds.parse(book)) == "3 species on the main list (1 vagrant, 1 historical); 1 in appendix 1, 1 in appendix 2"


def test_a_file_that_is_not_a_workbook_stops_the_run(tmp_path):
    p = tmp_path / "india.xlsx"
    p.write_text("<html>a challenge page</html>")
    with pytest.raises(SystemExit, match="not an Excel workbook"):
        birds.parse(p)
