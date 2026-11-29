"""iNaturalist's English names by Latin name (pipeline/inat_names.py), from its taxonomy archive: for the species the
pictures table has no name for (no iNaturalist taxon link on Wikidata), and the other names a species is known by.
The archive is downloaded only when iNaturalist publishes a new one."""

import io
import zipfile

import duckdb

from pipeline import inat_names

TAXA = ("id,taxonID,identifier,parentNameUsageID,kingdom,phylum,class,order,family,genus,specificEpithet,"
        "infraspecificEpithet,modified,scientificName,taxonRank,references\n"
        "1,u,u,p,Animalia,,,,,,,,2021,Pteropus medius,species,\"http://x.org/?a=1,b=2\"\n"   # a comma in quotes
        "2,u,u,p,Animalia,,,,,,,,2021,Sibynophis subpunctatus,species,\n"
        "3,u,u,p,Animalia,,,,,,,,2021,Sibynophis,genus,\n"
        "4,u,u,p,Animalia,,,,,,,,2021,Aus bus,species,\n"           # a name on two taxa: left out
        "5,u,u,p,Plantae,,,,,,,,2021,Aus bus,species,\n"
        "6,u,u,p,Animalia,,,,,,,,2021,Naja naja,species,\n")
VERN = ("id,vernacularName,language,locality,countryCode,source,lexicon,contributor,created\n"
        "1,Indian Flying Fox,en,\"\",\"\",\"\",English,,2008\n"
        "1,giant fruit bat,en,\"\",\"\",\"\",English,,2008\n"
        "2,Black-headed snake,en,\"\",\"\",\"\",English,,2008\n"
        "2,Duméril's Black-headed Snake,en,\"\",\"\",\"\",English,,2008\n"
        "3,Many-tooth Snakes,en,\"\",\"\",\"\",English,,2008\n"
        "4,Aus,en,\"\",\"\",\"\",English,,2008\n"
        "5,Aus,en,\"\",\"\",\"\",English,,2008\n")


def archive():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("taxa.csv", TAXA)
        z.writestr("VernacularNames-english.csv", VERN)
    return b.getvalue()


class Resp:
    def __init__(self, headers=None, content=b"", fail=False):
        self.headers, self.content, self.fail = headers or {}, content, fail

    def raise_for_status(self):
        if self.fail:
            raise RuntimeError(503)

    def iter_content(self, size):
        for i in range(0, len(self.content), size):
            yield self.content[i:i + size]


class FakeInat:
    def __init__(self, modified="Sun, 01 Nov 2026 23:18:26 GMT", down=False):
        self.modified, self.down, self.asked = modified, down, []

    def head(self, url, **kw):
        self.asked.append(("head", url))
        if self.down:
            raise ConnectionError("down")
        return Resp({"Last-Modified": self.modified})

    def get(self, url, **kw):
        self.asked.append(("get", url))
        assert url == inat_names.ARCHIVE and kw.get("stream")
        return Resp(content=archive())


def names(path):
    return {n: list(v) for n, v in duckdb.sql(f"SELECT name, names FROM '{path}'").fetchall()}


def test_english_names_of_each_species_in_inaturalist_order(tmp_path):
    out = inat_names.refresh(FakeInat(), None, tmp_path)
    assert names(out) == {"Pteropus medius": ["Indian Flying Fox", "giant fruit bat"],
                          "Sibynophis subpunctatus": ["Black-headed snake", "Duméril's Black-headed Snake"]}
    assert duckdb.sql(f"SELECT DISTINCT version FROM '{out}'").fetchall() == [("Sun, 01 Nov 2026 23:18:26 GMT",)]
    assert sorted(p.name for p in tmp_path.iterdir()) == [out.name]      # the archive and its files are not kept


def test_the_archive_is_downloaded_again_only_when_new(tmp_path):
    inat_names.refresh(FakeInat(), None, tmp_path)
    same = FakeInat()
    inat_names.refresh(same, None, tmp_path)
    assert same.asked == [("head", inat_names.ARCHIVE)]
    new = FakeInat(modified="Tue, 01 Dec 2026 23:00:00 GMT")
    inat_names.refresh(new, None, tmp_path)
    assert new.asked == [("head", inat_names.ARCHIVE), ("get", inat_names.ARCHIVE)]


def test_the_last_copy_when_inaturalist_does_not_answer(tmp_path):
    first = inat_names.refresh(FakeInat(), None, tmp_path)
    assert inat_names.refresh(FakeInat(down=True), None, tmp_path) == first
    assert inat_names.refresh(FakeInat(down=True), None, tmp_path / "empty") is None
