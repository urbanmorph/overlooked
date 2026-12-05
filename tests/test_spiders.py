"""The spiders of India (pipeline/spiders.py): names read from the Araneae of India checklist page, by family."""

import pytest

from pipeline import spiders

PAGE = """<html><body><p>Presently, 2004 species are known.</p><table>
<tr><td><strong>Family</strong></td><td><strong>S.No.</strong></td><td><strong>Species</strong></td></tr>
<tr><td><strong>Agelenidae</strong><strong></strong></td><td>1</td><td><em>Agelena</em> <em>barunae</em>&nbsp;Tikader, 1970</td></tr>
<tr><td><strong>&nbsp;</strong></td><td>2</td><td><em>Tikaderia psechrina</em> (Simon, 1906)</td></tr>
<tr><td><strong>Araneidae</strong></td><td>1</td><td><em>Argiope sector </em>(Forsskål, 1776)</td></tr>
<tr><td></td><td>2</td><td><em>Bowie  andamanensis</em> (Gravely, 1931</td></tr>
<tr><td></td><td>3</td><td><em>Nasoona indianа</em> Tanasevitch, 2018</td></tr>
<tr><td></td><td>4</td><td><em>Myrmarachne laeta flava</em> Narayan, 1915</td></tr>
<tr><td></td><td>5</td><td><em>Stenaelurillus albus</em> Sebastian <em>et al</em> ., 2015</td></tr>
<tr><td></td><td>6</td><td><em>Colyttus bilineatus Thorell, 1891</em></td></tr>
</table></body></html>"""


@pytest.fixture
def page(tmp_path):
    p = tmp_path / "araneae.html"
    p.write_text(PAGE, encoding="utf-8")
    return p


def test_rows_by_family_with_clean_names(page):
    rows = spiders.parse(page)
    assert [(r["family"], r["no"], r["name"]) for r in rows] == [
        ("Agelenidae", 1, "Agelena barunae"), ("Agelenidae", 2, "Tikaderia psechrina"),
        ("Araneidae", 1, "Argiope sector"), ("Araneidae", 2, "Bowie andamanensis"),
        ("Araneidae", 3, "Nasoona indiana"),                 # a Cyrillic "а" in the page reads as a Latin "a"
        ("Araneidae", 4, "Myrmarachne laeta flava"),         # a subspecies keeps its third name
        ("Araneidae", 5, "Stenaelurillus albus"), ("Araneidae", 6, "Colyttus bilineatus"),
    ]
    assert rows[0]["genus"] == "Agelena"


def test_check_finds_gaps_and_no_names(page):
    rows = spiders.parse(page)
    assert spiders.check(rows, least=8) == []
    assert spiders.check(rows, least=9) == ["8 species; the page has had at least 9"]
    gap = [r for r in rows if not (r["family"] == "Araneidae" and r["no"] == 3)]
    assert spiders.check(gap, least=1) == ["Araneidae: numbers not in order at 3 (read 4)"]
    rows[0]["name"] = None
    assert spiders.check(rows, least=1) == ["Agelenidae 1: no name"]


def test_summary(page):
    assert spiders.summary(spiders.parse(page)) == "8 species in 2 families"
