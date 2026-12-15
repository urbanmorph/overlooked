"""Master list: matching, flags, labels and the site files, on small synthetic inputs."""

import json
import threading
import time

import duckdb
import pytest

from pipeline import layer_newspecies, master
from pipeline.groups import GROUPS


def write(con, sql, path):
    con.sql(f"COPY ({sql}) TO '{path}' (FORMAT parquet)")
    return path


@pytest.fixture
def inputs(tmp_path):
    con = duckdb.connect()
    sp = write(con, """SELECT * FROM (VALUES
        ('K1', 'Aus bus', 'Animalia', 'Chordata', 'Aves', 'Passeriformes', 'Muscicapidae', 'Aus'),
        ('K2', 'Cus dus', 'Plantae', 'Tracheophyta', 'Liliopsida', 'Asparagales', 'Orchidaceae', 'Cus'),
        ('K3', 'Eus fus', 'Animalia', 'Arthropoda', 'Insecta', 'Coleoptera', 'Carabidae', 'Eus'),
        ('G1', 'Hus ius', 'Animalia', 'Chordata', 'Aves', 'Passeriformes', 'Muscicapidae', 'Hus')
        ) t(species_key, name, kingdom, phylum, class, "order", family, genus)""", tmp_path / "species.parquet")
    dec = write(con, """SELECT * FROM (VALUES ('K1', 2010, 'HUMAN_OBSERVATION', 5), ('K2', 1900, 'PRESERVED_SPECIMEN', 1),
        ('K3', 2010, 'MATERIAL_SAMPLE', 2), ('G1', 2000, 'HUMAN_OBSERVATION', 1)) t(species_key, decade, basis, n_records)""",
                tmp_path / "species_decade.parquet")
    led = write(con, """SELECT * FROM (VALUES ('K1', 101, 32, 2010, 2020, 5, 2), ('K2', 201, 29, 1900, 1900, 1, 0),
        ('K3', 101, 32, 2011, 2011, 2, 0), ('G1', 101, 32, 2000, 2000, 1, 0))
        t(species_key, district_lgd, state_lgd, first_year, last_year, n_records, n_trait)""", tmp_path / "ledger.parquet")
    zsi = tmp_path / "zsi.csv"
    zsi.write_text(
        "checklist,family,name,rank,authority,mark,col_accepted_id,col_accepted_name,col_family,match_type,needs_review\n"
        "120_Aves.pdf,Muscicapidae,Aus bus,species,\"Smith, 1801\",*,K1,Aus bus,Muscicapidae,exact,false\n"
        "120_Aves.pdf,Muscicapidae,Aus bus minor,subspecies,,,K1x,Aus bus minor,Muscicapidae,exact,false\n"
        "120_Aves.pdf,Muscicapidae,Gus hus,species,\"Smith, 2019\",,K4,Gus hus,Muscicapidae,exact,false\n"
        "120_Aves.pdf,Muscicapidae,Hus ius,species,\"Jones, 1850\",,Z1,Hus ius,Muscicapidae,exact,false\n"
        "108_Insecta_Coleoptera.pdf,Unknownidae,Xus (Yus) yus,species,,,,,,none,false\n"
        "120_Aves.pdf,Muscicapidae,Qus rus,species,\"Brown, 1920\",,K7,,,exact,false\n"  # no accepted name given
        # Endemic marks that are not the species': a synonym ZSI marks, and an endemic subspecies.
        "120_Aves.pdf,Muscicapidae,Old hus,species,,*,G1,Hus ius,Muscicapidae,exact,false\n"
        "120_Aves.pdf,Muscicapidae,Hus ius major,subspecies,,*#,G1x,Hus ius major,Muscicapidae,exact,false\n")
    bsi = tmp_path / "bsi.csv"
    bsi.write_text("source,checklist,group,family,name,rank,authority,status,states,page,edition,url\n"
                   "BSI,FPI,flowering plants,Orchidaceae,Cus dus,species,L.,accepted,Kerala,1,e,u\n"
                   "BSI,FPI,flowering plants,Orchidaceae,Old dus,species,L.,synonym,,1,e,u\n"
                   "BSI,FPI,pteridophytes,Pteridaceae,Pus qus var. minor,variety,L.,accepted,,2,e,u\n"
                   "BSI,FPI,pteridophytes,Pteridaceae,Pus qus var. major,variety,L.,endemic,,2,e,u\n")
    wcvp = write(con, """SELECT * FROM (VALUES ('Cus dus', 'Orchidaceae', 'Cus', true), ('Wus vus', 'Orchidaceae', 'Wus', false),
        ('Wus minor', 'Orchidaceae', 'Wus', true))
        t(species, family, genus, endemic_india)""", tmp_path / "wcvp.parquet")
    dist = write(con, """SELECT * FROM (VALUES (101, 32, 'ERNAKULAM', 'KERALA'), (201, 29, 'MYSURU', 'KARNATAKA'))
        t(dist_lgd, state_lgd, dtname, stname)""", tmp_path / "districts.parquet")
    inat_doc = {"complete": True, "places": {"india": 6681, "32": 7, "29": 8},
                "lists": {"32": {"research": [[1, "Aus bus", "Aves", 3]],
                                 "needs_id": [[31, "Hus ius minor", "Aves", 2], [3, "Hus ius", "Aves", 4]]},
                          "29": {"research": [], "needs_id": [[2, "Zus zus", "Aves", 1]]},
                          "india": {"research": [[1, "Aus bus", "Aves", 3], [4, "Hia ius", "Aves", 1]],
                                    "needs_id": [[2, "Zus zus", "Aves", 1], [3, "Hus ius", "Aves", 6]]}}}
    ns_doc = layer_newspecies.compact([{"name": "Gus hus", "year": 2020, "sources": ["Plazi"], "journal": "J",
                                         "state": "", "link": "https://x/1", "group": "Birds", "key": "K4",
                                         "matched_by": "exact name", "status": "none", "latest_after": None,
                                         "any_record": False},
                                        {"name": "Qus rus", "year": 2015, "sources": ["ZSI Animal Discoveries"], "journal": "",
                                         "state": "", "link": "https://x/2", "group": "Birds", "key": "K7",
                                         "matched_by": "exact name", "status": "none", "latest_after": None,
                                         "any_record": True},
                                        {"name": "Wus xus", "year": 2021, "sources": ["Plazi"], "journal": "J",
                                         "state": "", "link": "https://x/3", "group": "Birds", "key": None,
                                         "matched_by": "name as published in GBIF", "status": "recorded",
                                         "latest_after": 2023, "any_record": True}])
    col = write(con, """SELECT * FROM (VALUES ('K1', 1758, '(Linnaeus, 1758)'), ('K2', NULL, '(L.) DC.'),
        ('G1', 1849, 'Moore, 1849')) t(id, year, authority)""", tmp_path / "col_years.parquet")
    wcvp_y = write(con, """SELECT * FROM (VALUES ('Cus dus', 1753, '(L.) DC.'), ('Aus bus', 1700, 'X'))
        t(name, year, authority)""", tmp_path / "wcvp_years.parquet")
    globi = write(con, """SELECT * FROM (VALUES ('Aus bus', 5, 3, ['eats'], 2, 1), ('Cus dus', 1, 1, ['pollinates'], 0, 1))
        t(name, records, partners, types, records_india, datasets)""", tmp_path / "globi.parquet")
    edges = write(con, """SELECT * FROM (VALUES
        ('Aus bus', 'Cus dus', 'eats', true, 'Plantae', 'Liliopsida', 3, 1),
        ('Aus bus', 'Cus dus', 'visitsFlowersOf', true, 'Plantae', 'Liliopsida', 1, 0),
        ('Aus bus', 'Zz virus', 'pathogenOf', false, 'Orthornavirae', NULL, 2, 0),
        ('Aus bus', 'Pp qq', 'eats', false, 'Animalia', 'Aves', 1, 1),
        ('Aus bus', 'Mm nn', 'interactsWith', true, 'Animalia', 'Insecta', 5, 0),
        ('Aus bus', 'Ee ff', 'eats', true, 'Plantae', 'Magnoliopsida', 1, 0),
        ('Cus dus', 'Aus bus', 'eats', false, 'Animalia', 'Aves', 3, 1))
        t(name, partner, type, outgoing, pkingdom, pclass, records, records_india)""", tmp_path / "edges.parquet")
    places = write(con, """SELECT * FROM (VALUES ('K1', 12, 9), ('K2', 3, 2), ('K3', 0, 1))
        t(species_key, places_precise, cells_2km)""", tmp_path / "species_places.parquet")
    lit = tmp_path / "zotero.csv"
    lit.write_text("name,papers,first_year,latest_year\nAus bus,5,1900,2020\nSri lanka,40,1800,2025\nHus newus,1,1950,1950\n")
    bryo = tmp_path / "bryophytes.csv"
    bryo.write_text("section,no,name,phylum,genus,page,unnamed\nmosses,1,Bus bryum,Bryophyta,Bus,2,False\n"
                    "liverworts,1,,Marchantiophyta,Cus,90,True\n")
    evid = tmp_path / "evidence.parquet"
    con.sql(f"""COPY (SELECT * FROM (VALUES ('K1', 2, 3, NULL, [{{'lang': 'hi', 'name': 'एक'}}]), ('K2', NULL, 1, 5, NULL),
        ('K3', NULL, NULL, 7, NULL)) t(key, types, photos, barcodes, names)) TO '{evid}' (FORMAT parquet)""")
    bold = tmp_path / "bold_india.csv"
    bold.write_text("name,n\nEus fus,4\nZz zz,1\n")
    mono = tmp_path / "bsi_monographs.csv"
    mono.write_text("source,checklist,group,family,name,rank,authority,status,states,page,edition,url\n"
                    "BSI,Macrolichens of Sikkim,lichens,,Lus mus,species,,accepted,Sikkim,9,e,u\n"
                    "BSI,Algal Flora of Dehradun District,algae,,Mus nus,species,,accepted,Uttarakhand,3,e,u\n")
    lichens = tmp_path / "lichens.csv"
    lichens.write_text("no,name,authority,synonyms,growth_form,substratum,states,regions,endemic,page\n"
                       "1,Lus mus,Nyl.,Lus oldus Nyl.,CR,CO,Kerala,WG,True,8\n")
    # india_endemic: the assessment's own mark that the species is endemic to India.
    iucn_trend = write(con, """SELECT * FROM (VALUES ('Cus dus', 'Decreasing', true, NULL), ('Eus fus', 'Unknown', true, true),
        ('Aus bus', 'Stable', true, false)) t(name, trend, in_india_list, india_endemic)""", tmp_path / "iucn_detail.parquet")
    pics = write(con, """SELECT * FROM (VALUES ('K1', 'https://p/1.jpg', 'https://inat/1', 'Ann', 'CC BY-NC', 'iNaturalist', 'Common aus'),
        ('ZZ', 'https://p/2.jpg', 'https://inat/2', 'Bo', 'CC BY', 'iNaturalist', NULL))
        t(key, url, page, "by", licence, source, common)""", tmp_path / "pictures.parquet")
    soib = tmp_path / "soib.csv"
    soib.write_text("eBird.Scientific.Name.2022,India.Checklist.Scientific.Name,Selected.SOIB,SOIBv2.Long.Term.Status,"
                    "SOIBv2.Current.Status,India.Endemic\nAus bus,Aus bus,X,Decline,Stable,Yes\n"
                    "Hus ius,Hus ius,X,Insufficient Data,Trend Inconclusive,No\n")
    zones = write(con, """SELECT * FROM (VALUES ('K1', '5B', 5, 2020), ('K1', '6E', 1, 2010), ('K3', '5B', 2, 2011))
        t(species_key, prov, n_records, last_year)""", tmp_path / "species_zones.parquet")
    return {"paths": {"species": sp, "species_decade": dec, "ledger": led, "unlocated": None, "species_places": places,
                      "species_zones": zones},
            "inputs": {"zsi": zsi, "wcvp": wcvp, "bsi": bsi, "inat": inat_doc, "newspecies": ns_doc, "globi": globi,
                       "globi_edges": edges,
                       "soib": soib, "lichens": lichens, "bsi_monographs": mono, "evidence": evid, "bold": bold,
                       "bryophytes": bryo, "zotero": lit, "iucn_detail": iucn_trend, "pictures": pics,
                       "described": {"col": col, "wcvp": wcvp_y},
                       "inat_genus": {"lists": {"32": [[50, "Hus", "Aves", 3]],
                                                "india": [[50, "Hus", "Aves", 5], [60, "Nus", "Insecta", 2],
                                                          [55, "Hia", "Aves", 1], [56, "Hus", "Plantae", 2]]}},
                       "inat_coarse": {"counts": {"32": {"Aves": 4}, "india": {"Aves": 9, "Insecta": 1}}}},
            "districts": dist}


class Resp:
    def __init__(self, data):
        self.data, self.ok = data, True

    def json(self):
        return self.data


class FakeGbif:
    """GBIF v2 match: 'Wus vus' matches K5, 'Hia ius' and 'Old ius' (older names) match G1 (Hus ius); else no
    exact match."""

    def __init__(self):
        self.headers, self.asked = {}, []

    def get(self, url, params=None, **kw):
        self.asked.append(params["scientificName"])
        if params["scientificName"] in ("Wus vus", "Wus minor"):   # Wus minor: Kew's species, GBIF's synonym
            return Resp({"usage": {"key": "K5", "name": "Wus vus L.", "canonicalName": "Wus vus"},
                         "classification": [{"rank": "KINGDOM", "name": "Plantae"}, {"rank": "PHYLUM", "name": "Tracheophyta"},
                                            {"rank": "FAMILY", "name": "Orchidaceae"}],
                         "diagnostics": {"matchType": "EXACT"}})
        if params["scientificName"] in ("Hia ius", "Old ius"):
            return Resp({"usage": {"key": "G1", "name": "Hus ius L.", "canonicalName": "Hus ius"},
                         "classification": [{"rank": "KINGDOM", "name": "Animalia"}],
                         "diagnostics": {"matchType": "EXACT"}})
        return Resp({"diagnostics": {"matchType": "NONE"}})


def iucn_table(con):
    con.sql("""CREATE TABLE iucn AS SELECT * FROM (VALUES
        ('Aus bus', 'EN', true, '1', 'Animalia', 'Chordata', 'Aves', 'Passeriformes', 'Muscicapidae', 2012, 'https://doi.org/10.2305/A'),
        ('Cus dus', 'VU', false, '2', 'Plantae', 'Tracheophyta', 'Liliopsida', 'Asparagales', 'Orchidaceae', 2021, 'https://doi.org/10.2305/C'),
        ('Hus ius', 'DD', true, '3', 'Animalia', 'Chordata', 'Aves', 'Passeriformes', 'Muscicapidae', 1996, NULL))
        t(name, category, accepted, iucn_id, kingdom, phylum, class, "order", family, year, doi)""")


@pytest.fixture
def built(inputs, tmp_path, monkeypatch):
    monkeypatch.setattr(layer_newspecies.time, "sleep", lambda s: None)
    monkeypatch.setattr(master, "ASSESSABLE_STATES", 1)   # the fixture's species are in one state at most
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    iucn_table(con)
    http = FakeGbif()
    out = tmp_path / "out"
    summary = master.build(con, inputs["paths"], out, {"period": "2026-10", "snapshot": "2026-10", "built": "x"},
                           inputs["districts"], inputs["inputs"], cache={}, http=http)
    rows = {r[1]: dict(zip(["key", "name", "group", "sources", "observed", "iucn", "labels", "states_observed",
                            "last_year", "iucn_year"], r))
            for r in duckdb.sql(f"SELECT * FROM '{out / 'master.parquet'}'").fetchall()}
    return {"summary": summary, "rows": rows, "out": out, "http": http}


def test_the_latest_year_of_a_record_with_a_place(built):
    """The latest year of a record placed in a state: recorded in the last 10 years or not, for the funnel."""
    r = built["rows"]
    assert r["Aus bus"]["last_year"] == 2020 and r["Hus ius"]["last_year"] == 2000
    assert r["Wus xus"]["last_year"] is None and r["Gus hus"]["last_year"] is None   # no place; no record
    assert master.recent_from("2026-10-26") == 2016 and master.recent_from("2026-10") == 2016


def test_red_list_assessment_gaps_from_the_open_copy_and_our_records(built):
    """From IUCN's own CC BY copy (category, year of the assessment) and the list's own records, per group: assessed;
    not assessed but with open records in ASSESSABLE_STATES states or more; assessed before recent_from (IUCN aims
    to reassess every 5-10 years); Data Deficient with a placed record after the assessment; threatened with no
    placed record since recent_from; endemic and not assessed."""
    s = built["summary"]
    birds, beetles, orchids = (GROUPS.index(g) for g in ("Birds", "Insects: beetles", "Plants: orchids"))
    rl = s["redlist"]
    assert [rl["assessed"][g] for g in (birds, orchids)] == [2, 1]           # Aus bus EN, Hus ius DD; Cus dus VU
    assert rl["assessable"][beetles] == 1                                   # Eus fus: not assessed, one state
    assert rl["out_of_date"][birds] == 2 and rl["out_of_date"][orchids] == 0  # 2012 and 1996; Cus dus 2021
    assert rl["dd_newer"][birds] == 1                                       # Hus ius: 1996, a record of 2000
    assert rl["threatened_not_recent"][orchids] == 1 and rl["threatened_not_recent"][birds] == 0
    assert s["totals"]["redlist"] == {k: sum(v) for k, v in rl.items()}


def test_interactions_from_globi_the_eltonian_gap(built):
    """GloBI's species table: any recorded interaction, and one recorded in India, per group."""
    s = built["summary"]
    birds, orchids = GROUPS.index("Birds"), GROUPS.index("Plants: orchids")
    assert (s["interactions"][birds], s["interactions_india"][birds]) == (1, 1)        # Aus bus
    assert (s["interactions"][orchids], s["interactions_india"][orchids]) == (1, 0)    # Cus dus: not in India
    assert (s["totals"]["interactions"], s["totals"]["interactions_india"]) == (2, 1)


def test_a_list_without_the_globi_table_leaves_the_gap_unmeasured(inputs, tmp_path, monkeypatch):
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    iucn_table(con)
    s = master.build(con, inputs["paths"], tmp_path / "o", {"period": "2026-10-26", "snapshot": "s", "built": "x"},
                     inputs["districts"], {**inputs["inputs"], "globi": None}, cache={}, http=FakeGbif())
    assert s["interactions"] is None and s["interactions_india"] is None and "interactions" not in s["totals"]
    assert any("GloBI" in n for n in s["notes"])


def test_traits_from_gbif_the_raunkiaeran_gap(built):
    """A record placed in India with a life stage, a sex, or flowers or fruits (ledger n_trait), per group."""
    s = built["summary"]
    birds = GROUPS.index("Birds")
    assert s["traits"][birds] == 1 and sum(s["traits"]) == 1 and s["totals"]["traits"] == 1   # Aus bus


def test_a_ledger_without_the_trait_count_leaves_the_gap_unmeasured(inputs, tmp_path, monkeypatch):
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    old = tmp_path / "old_ledger.parquet"
    con.sql(f"COPY (SELECT * EXCLUDE (n_trait) FROM '{inputs['paths']['ledger']}') TO '{old}' (FORMAT parquet)")
    iucn_table(con)
    s = master.build(con, {**inputs["paths"], "ledger": old}, tmp_path / "o", {"period": "2026-10-26", "snapshot": "s", "built": "x"},
                     inputs["districts"], inputs["inputs"], cache={}, http=FakeGbif())
    assert s["traits"] is None and "traits" not in s["totals"]


def test_population_trends_from_soib_and_iucn_the_prestonian_gap(built):
    """A known trend from State of India's Birds or from IUCN (increasing, stable, decreasing; not unknown); a group
    neither covers is not measured (null)."""
    s = built["summary"]
    birds, orchids, beetles = GROUPS.index("Birds"), GROUPS.index("Plants: orchids"), GROUPS.index("Insects: beetles")
    assert s["trend_known"][birds] == 1                                    # Aus bus; Hus ius assessed, not known
    assert (s["trend_known"][orchids], s["trend_known"][beetles]) == (1, 0)   # Cus dus decreasing; Eus fus unknown
    assert all(v is None for gi, v in enumerate(s["trend_known"]) if gi not in (birds, orchids, beetles))


def test_a_list_without_soib_leaves_the_prestonian_gap_unmeasured(inputs, tmp_path, monkeypatch):
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    iucn_table(con)
    s = master.build(con, inputs["paths"], tmp_path / "o", {"period": "2026-10-26", "snapshot": "s", "built": "x"},
                     inputs["districts"], {**inputs["inputs"], "soib": None, "iucn_detail": None},
                     cache={}, http=FakeGbif())
    assert s["trend_known"] is None


def test_type_specimens_photos_barcodes_and_local_names(built):
    """GBIF counts (types and photos from India, barcodes anywhere), BOLD's India names, Wikidata names, per group."""
    s = built["summary"]
    birds, orchids, beetles = GROUPS.index("Birds"), GROUPS.index("Plants: orchids"), GROUPS.index("Insects: beetles")
    assert (s["types"][birds], s["photos"][birds], s["local_names"][birds]) == (1, 1, 1)          # Aus bus
    assert (s["photos"][orchids], s["barcodes"][orchids], s["barcodes_india"][orchids]) == (1, 1, 0)   # Cus dus
    assert (s["barcodes"][beetles], s["barcodes_india"][beetles]) == (1, 1)                       # Eus fus: BOLD India
    assert {k: s["totals"][k] for k in ("types", "photos", "barcodes", "barcodes_india", "local_names")} == {
        "types": 1, "photos": 2, "barcodes": 2, "barcodes_india": 1, "local_names": 1}


def test_a_list_without_the_evidence_tables_leaves_them_unmeasured(inputs, tmp_path, monkeypatch):
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    iucn_table(con)
    s = master.build(con, inputs["paths"], tmp_path / "o", {"period": "2026-10-26", "snapshot": "s", "built": "x"},
                     inputs["districts"], {**inputs["inputs"], "evidence": None, "bold": None}, cache={}, http=FakeGbif())
    assert all(s[k] is None and k not in s["totals"] for k in ("types", "photos", "barcodes", "barcodes_india", "local_names"))


def test_exact_places_the_hutchinsonian_gap(built):
    """Species with records placed to 1 km or better at 10 or more places (species_places), per group."""
    s = built["summary"]
    assert s["niche"][GROUPS.index("Birds")] == 1 and sum(s["niche"]) == 1          # Aus bus: 12 places


def test_a_snapshot_without_species_places_leaves_the_gap_unmeasured(inputs, tmp_path, monkeypatch):
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    iucn_table(con)
    s = master.build(con, {**inputs["paths"], "species_places": None}, tmp_path / "o",
                     {"period": "2026-10-26", "snapshot": "s", "built": "x"}, inputs["districts"], inputs["inputs"],
                     cache={}, http=FakeGbif())
    assert s["niche"] is None


def test_documented_and_with_an_open_record(built):
    """An open record: any GBIF record, or an iNaturalist research-grade observation. A needs-ID observation is not
    one: it waits for a name. A species named only in needs-ID observations is not on the list (it still waits)."""
    t = built["summary"]["totals"]
    assert (t["documented"], t["observed"]) == (13, 5)   # Bus bryum (bryophytes), Lus mus (lichens), Mus nus (a BSI regional book); Wus xus: a record under the name as published
    assert built["rows"]["Qus rus"]["key"] == "K7"
    r = built["rows"]
    assert r["Aus bus"]["observed"] and r["Aus bus"]["states_observed"] == [32]
    assert r["Hus ius"]["states_observed"] == [32]    # GBIF; its needs-ID observations add nothing
    assert "Zus zus" not in r                        # only needs ID
    assert not r["Gus hus"]["observed"]
    assert set(r["Aus bus"]) == {"key", "name", "group", "sources", "observed", "iucn", "labels", "states_observed",
                                 "last_year", "iucn_year"}


def test_sources_and_labels(built):
    r = built["rows"]
    assert r["Aus bus"]["sources"] == ["ZSI", "GBIF", "iNaturalist", "IUCN"]
    assert r["Aus bus"]["labels"] == ["rg", "ho", "end"]
    assert r["Cus dus"]["sources"] == ["BSI", "WCVP", "GBIF", "IUCN"]
    assert "Old dus" not in r and r["Pus qus"]["group"] == "Plants: ferns & lycophytes" and r["Cus dus"]["labels"] == ["sp", "end"]
    assert r["Eus fus"]["labels"] == ["dna", "do", "end"]   # end: IUCN marks it endemic
    # The lichen checklist of India (2024): a lichen, endemic; its synonym is not a second species.
    assert r["Lus mus"]["group"] == "Lichens" and "end" in r["Lus mus"]["labels"]
    assert "Lus oldus" not in r
    # BSI's regional books: a lichen also in the lichen checklist, and an alga.
    assert r["Lus mus"]["sources"] == ["BSI", "Lichens"] and r["Mus nus"]["sources"] == ["BSI"]
    assert r["Gus hus"]["sources"] == ["ZSI", "Plazi"] and r["Gus hus"]["labels"] == ["chk", "nra"]


def test_an_endemic_mark_is_the_species_own(built):
    """A source marks a name endemic; the mark goes to a species only when the name is that species, not a synonym
    the backbone folds into a wider species, nor a subspecies or variety (24 Nov 2026: Piper nigrum was endemic
    through Kew's Piper velayudhanii; Zosis geniculata through ZSI's Uloborus danolius; Copera vittata through an
    endemic subspecies)."""
    r = built["rows"]
    assert "end" not in r["Hus ius"]["labels"]      # ZSI: a synonym (Old hus) and a subspecies (Hus ius major)
    assert "end" not in r["Wus vus"]["labels"]      # WCVP: Kew's endemic Wus minor is GBIF's Wus vus
    assert "end" not in r["Pus qus"]["labels"]      # BSI: an endemic variety
    assert "end" in r["Cus dus"]["labels"] and "end" in r["Aus bus"]["labels"] and "end" in r["Lus mus"]["labels"]


def test_iucn_by_name_and_synonym(built):
    r = built["rows"]
    assert r["Aus bus"]["iucn"] == "EN" and r["Aus bus"]["iucn_year"] == 2012
    assert r["Cus dus"]["iucn"] == "VU"       # through an IUCN synonym
    assert r["Eus fus"]["iucn"] == "NE"


def test_names_matched_or_kept(built):
    r = built["rows"]
    assert r["Wus vus"]["key"] == "K5"                       # GBIF match
    assert r["Xus yus"]["key"] is None and "nm" in r["Xus yus"]["labels"]   # kept, subgenus dropped
    assert r["Hus ius"]["key"] == "G1"                       # ZSI's key folded into GBIF's for the same name
    assert "Aus bus minor" not in r                          # subspecies counted as its species
    # iNaturalist, WCVP, BSI and lichens, then BOLD (and GloBI) names no source gives; never ZSI
    assert built["http"].asked == ["Hia ius", "Zus zus", "Wus minor", "Wus vus", "Bus bryum", "Lus mus", "Mus nus",
                                   "Pus qus", "Zz zz", "Hus newus"]
    assert "Hia ius" not in r                                # an older name of Hus ius


def test_groups_from_classification_or_hints(built):
    r = built["rows"]
    assert r["Cus dus"]["group"] == r["Wus vus"]["group"] == "Plants: orchids"
    assert r["Xus yus"]["group"] == "Insects: beetles"      # from the ZSI checklist name
    assert r["Gus hus"]["group"] == "Birds"


def test_site_files(built):
    out, s = built["out"], built["summary"]
    birds = GROUPS.index("Birds")
    # [documented, with an open record, [species per IUCN category], threatened with an open record]
    assert s["india"][birds][:2] == [5, 3]                   # Aus, Gus, Hus, Qus, Wus xus; Aus, Hus, Wus xus
    assert s["india"][birds][2][s["iucn"].index("EN")] == 1 and s["india"][birds][3] == 1
    assert [st["code"] for st in s["states"]] == ["29", "32"]
    assert json.loads((out / "review" / "names.json").read_text())["n"] >= 0   # names to check (pipeline/name_review.py)
    assert {"licence", "attribution", "disclaimer"} <= set(s)
    assert s["india"][birds][4:] == [2, 1]                   # in a state: Aus, Hus; recorded since 2016: Aus
    assert s["by_state"]["29"][birds] == [0, 0, 0]           # Zus zus: needs ID only
    assert s["by_state"]["32"][birds] == [2, 1, 1]           # [open record, threatened, recorded since 2016]
    assert s["unlisted"][birds] == 1 and s["recent_from"] == 2016
    # Linnean: on the list and described in recent_from or later (Gus hus 2020, Wus xus 2021).
    assert s["described_recent"][birds] == 2
    # Darwinian: a DNA sequence or sample from India on GBIF (Eus fus).
    assert s["dna"][GROUPS.index("Insects: beetles")] == 1 and s["dna"][birds] == 0
    assert {k: v for k, v in s["totals"].items() if k != "redlist"} == {
        "documented": 13, "observed": 5, "in_state": 4, "recent": 1, "unlisted": 1, "described_recent": 2, "dna": 1,
        "interactions": 2, "interactions_india": 1, "traits": 1,
        "types": 1, "photos": 2, "barcodes": 2, "barcodes_india": 1, "local_names": 1,
        "papers": 1}
    labels = [lab["code"] for lab in s["labels"]]
    g = json.loads((out / "g" / f"{birds}.json").read_text())["rows"]
    aus = next(x for x in g if x[1] == "Aus bus")
    assert aus[0] == "K1" and aus[3] == 1 and aus[6] == 1 << 1      # an open record in state index 1 (32)
    assert aus[7] == 1758 and aus[8] == 2020 and len(aus) == 13     # year described, latest placed record
    assert aus[12] == "Common aus"                                   # the English common name (pictures), else null
    assert all(x[12] is None for x in g if x[0] != "K1")
    # Order (index into summary orders), suborder (index into summary suborders; snakes and lizards only), and the WII
    # biogeographic provinces with an open record (bits in the order of summary provinces).
    assert s["orders"][aus[9]] == "Passeriformes" and aus[10] is None
    assert s["suborders"] == ["Serpentes", "Sauria"]
    codes = [p[0] for p in s["provinces"]]
    assert aus[11] == (1 << codes.index("5B")) | (1 << codes.index("6E"))
    assert s["provinces"][codes.index("5B")] == ["5B", "Western Ghats: Mountains", "Western Ghats"]
    assert "Zus zus" not in {x[1] for x in g}
    assert aus[5] & (1 << labels.index("end")) and aus[2] == 0b1011001  # ZSI, GBIF, iNaturalist, IUCN
    search = json.loads((out / "search" / "au.json").read_text())["rows"]
    latin = ["Aus bus", "K1", birds, 1, 1, aus[2], aus[5], 1758]
    common = ["Common aus", *latin[1:], "Aus bus"]          # an English common name: the Latin name last
    assert search == [latin, common]                     # under each word of the common name: "aus" and "common"
    assert json.loads((out / "search" / "co.json").read_text())["rows"] == [common]
    zus = json.loads((out / "search" / "zu.json").read_text())["rows"]
    assert [z[:4] for z in zus] == [["Zus zus", "", birds, 2]]     # status 2: waits for a name, not on the list
    assert json.loads((out / "search" / "xu.json").read_text())["rows"][0][1] == ""
    places = json.loads((out / "search" / "places.json").read_text())["rows"]
    assert ["Kerala", "state", 32, 32] in places and ["Mysuru", "district", 201, 29] in places


def test_district_files(built):
    """d/<district LGD code>.json: the species on the list with a GBIF record placed in the district, with the first
    and latest year and the records there; d/places.json: every district, its state and its species per group."""
    out, s = built["out"], built["summary"]
    assert s["fields"]["d"] == ["key", "first_year", "last_year", "records"]
    assert s["fields"]["dp"] == ["code", "name", "state", "groups"]
    rows = json.loads((out / "d" / "101.json").read_text())["rows"]
    assert ["K1", 2010, 2020, 5] in rows and ["K3", 2011, 2011, 2] in rows
    assert [r[0] for r in rows] == sorted(r[0] for r in rows)
    assert json.loads((out / "d" / "201.json").read_text())["rows"] == [["K2", 1900, 1900, 1]]
    places = {r[0]: r for r in json.loads((out / "d" / "places.json").read_text())["rows"]}
    assert places[201][:3] == [201, "Mysuru", "29"]
    n = places[101][3]
    assert len(n) == len(GROUPS) and n[GROUPS.index("Insects: beetles")] == 1
    assert sum(n) == len(rows)


def mcp_rows(out):
    """Read mcp/rows.bin with the layout mcp/meta.json gives (as functions/lib/mcp.js does)."""
    import struct
    meta = json.loads((out / "mcp" / "meta.json").read_text())
    data, text = (out / "mcp" / "rows.bin").read_bytes(), (out / "mcp" / "text.txt").read_bytes()
    fmt = {"u8": "<B", "u16": "<H", "u32": "<I"}
    rows = []
    for i in range(meta["rows"]):
        at = i * meta["row_bytes"]
        r = {f: struct.unpack_from(fmt[t], data, at + off)[0] for f, (off, t, _) in meta["fields"].items()}
        r = {f: None if v == meta["fields"][f][2] else v for f, v in r.items()}
        end = text.index(b"\n", r["text"])
        r["key"], r["name"], r["english"] = text[r["text"]:end].decode().split("\t")
        rows.append(r)
    return meta, rows


def test_agent_index(built):
    """mcp/: one fixed-width binary row per species on the list (functions/lib/mcp.js scans it in a millisecond, where
    the g files take 40 ms to parse), its key, Latin and English names in text.txt, and the layout and families in
    meta.json."""
    out, s = built["out"], built["summary"]
    meta, rows = mcp_rows(out)
    assert meta["rows"] == s["totals"]["documented"] == len(rows)
    birds = GROUPS.index("Birds")
    aus = next(r for r in rows if r["name"] == "Aus bus")
    g = next(x for x in json.loads((out / "g" / f"{birds}.json").read_text())["rows"] if x[1] == "Aus bus")
    assert (aus["key"], aus["english"], aus["group"], aus["status"], aus["iucn"], aus["labels"]) == \
        ("K1", "Common aus", birds, g[3], g[4], g[5])
    assert aus["states_lo"] + (aus["states_hi"] << 32) == g[6] and aus["provinces"] == g[11]
    assert (aus["described"], aus["last_year"], aus["order"], aus["suborder"]) == (1758, 2020, g[9], None)
    from pipeline.site_data import shard_of
    sp = json.loads((out / "sp" / f"{shard_of('K1')}.json").read_text())["K1"]
    assert meta["families"][aus["family"]] == sp[-5]
    hus = next(r for r in rows if r["name"] == "Hus ius")
    assert hus["english"] == "" and hus["last_year"] == 2000
    assert "Zus zus" not in {r["name"] for r in rows}            # status 2: not on the list
    assert [r["group"] for r in rows] == sorted(r["group"] for r in rows)


def test_species_sitemaps(built):
    """sitemaps/species-<i>.xml: the pages of the species worth a search, at their own address
    (/species/<key>/<slug of the Latin name>): those with an open record from India or an IUCN assessment. In
    SITEMAP_PARTS files (fixed, so the static /sitemap.xml index can name them; each under 50,000 URLs)."""
    import xml.etree.ElementTree as ET
    out = built["out"]
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    urls = []
    for i in range(master.SITEMAP_PARTS):
        root = ET.parse(out / "sitemaps" / f"species-{i}.xml").getroot()
        urls += [u.text for u in root.findall("s:url/s:loc", ns)]
    keyed = [r for r in built["rows"].values() if r["key"] and r["observed"] is not None]
    worth = {r["key"]: r["name"] for r in keyed if r["observed"] or r["iucn"] not in (None, "NE")}
    assert worth and len(worth) < len(keyed)          # the fixture has species on both sides
    assert sorted(urls) == sorted(f"https://yellide.com/species/{k}/{master.slug(n)}" for k, n in worth.items())


def test_the_slug_is_the_one_the_site_uses():
    """Python and site/assets/species_model.js turn a Latin name into the same address (tests/fixtures/species_slugs.json)."""
    from pathlib import Path
    for name, want in json.loads((Path(__file__).parent / "fixtures" / "species_slugs.json").read_text()):
        assert master.slug(name) == want, name


def test_waiting_for_a_name(built):
    """iNaturalist needs-ID species per area: counts per group, and a file per group with the taxon to identify."""
    out, w = built["out"], built["summary"]["waiting"]
    birds = GROUPS.index("Birds")
    assert w["places"] == {"india": 6681, "32": 7, "29": 8}
    # [species waiting, observations waiting, species with no open record in that area]
    assert w["india"][birds] == [2, 7, 1]           # Zus zus (never identified) and Hus ius
    assert w["by_state"]["29"][birds] == [1, 1, 1]
    assert w["by_state"]["32"][birds] == [1, 6, 0]  # Hus ius and its subspecies; a GBIF record in Kerala
    rows = json.loads((out / "w" / f"{birds}.json").read_text())["rows"]
    g = {r[1]: r for r in json.loads((out / "g" / f"{birds}.json").read_text())["rows"]}
    # The species' g row (with the year), then iNaturalist taxon (the species, not a subspecies), observations in India,
    # [[state index, n]]. Zus zus is on no list (status 2), but its observations still wait.
    assert rows[0][:13] == g["Hus ius"]
    assert rows[1][1] == "Zus zus" and rows[1][3] == 2 and rows[1][6] == 0
    assert [r[13:] for r in rows] == [[3, 6, [[1, 6]]], [2, 1, [[0, 1]]]]


def test_waiting_at_genus_and_above(built):
    """Observations named only to genus: per genus, with what the list knows of the genus in India.
    Observations named only above genus: counts per area and iNaturalist iconic group."""
    out, w = built["out"], built["summary"]["waiting"]
    birds, other = GROUPS.index("Birds"), GROUPS.index("Insects: other")
    assert w["genus"]["india"][birds] == [2, 6] and w["genus"]["india"][other] == [1, 2]
    assert w["genus"]["by_state"]["32"][birds] == [1, 3]
    assert w["coarse"] == {"india": {"Aves": 9, "Insecta": 1}, "by_state": {"32": {"Aves": 4}}}
    # [genus, iNaturalist taxon, observations in India, [[state index, n]], species of the genus on the list,
    #  of them with no open record, threatened, endemic]
    rows = json.loads((out / "wg" / f"{birds}.json").read_text())["rows"]
    # Hia: the genus of an older name of Hus ius, still known to the list through that name.
    assert rows == [["Hia", 55, 1, [], 1, 0, 0, 0], ["Hus", 50, 5, [[1, 3]], 1, 0, 0, 0]]
    assert json.loads((out / "wg" / f"{other}.json").read_text())["rows"] == [["Nus", 60, 2, [], 0, 0, 0, 0]]
    # A plant genus spelled like the bird genus Hus: not counted with the birds.
    plants = GROUPS.index("Plants: other flowering plants & conifers")
    assert json.loads((out / "wg" / f"{plants}.json").read_text())["rows"] == [["Hus", 56, 2, [], 0, 0, 0, 0]]


def test_species_files(built):
    """sp/<shard>.json: one object per species key, for the species page."""
    from pipeline import site_data
    out = built["out"]
    birds = GROUPS.index("Birds")
    g = {r[1]: r for r in json.loads((out / "g" / f"{birds}.json").read_text())["rows"]}
    part = json.loads((out / "sp" / f"{site_data.shard_of('G1')}.json").read_text())
    # [name, group index, sources, status, IUCN, labels, states with an open record,
    #  iNaturalist taxon, observations waiting in India, [[state index, n]], year described, authority,
    #  the paper for a new species: [sources, journal, link, after the description, latest year after]]
    assert part["G1"] == [g["Hus ius"][1], birds, *g["Hus ius"][2:7], 3, 6, [[1, 6]], 1849, "Moore, 1849", None, 1996, None,
                          None, False, None, None, None, 0, None, False, False, None, None, None, None, "Muscicapidae",
                          "Passeriformes", None, [], None]
    # Then the order, the suborder (snakes and lizards only) and the WII provinces with an open record.
    aus = json.loads((out / "sp" / f"{site_data.shard_of('K1')}.json").read_text())["K1"]
    # Last, the sources that mark it endemic to India, under its own name (null: none).
    assert aus[-1] == ["ZSI", "SoIB"]
    assert json.loads((out / "sp" / f"{site_data.shard_of('K2')}.json").read_text())["K2"][-1] == ["WCVP"]
    aus = aus[:-1]
    assert aus[-3:] == ["Passeriformes", None, ["5B", "6E"]]
    aus = aus[:-3]
    assert aus[-16:-11] == [2012, "https://doi.org/10.2305/A", 3, True, 9]     # IUCN year and DOI; GloBI; 2 km cells
    assert aus[-11:-7] == [2, 3, 0, [["hi", "एक"]]]     # type specimens and photos from India, barcode, local names
    assert aus[-7:-4] == [True, True, 12]                # population trend known (SoIB), a trait record, exact places
    assert aus[-2:] == ["Stable", "Muscicapidae"]        # the trend in IUCN's assessment; the family
    eus = json.loads((out / "sp" / f"{site_data.shard_of('K3')}.json").read_text())["K3"]
    assert eus[-1] == ["IUCN"]                         # IUCN's assessment marks it endemic to India
    eus = eus[:-4]
    assert eus[-11:-7] == [None, None, 2, None]        # barcode: 2 from India (BOLD), 1 anywhere, 0 none
    gus = json.loads((out / "sp" / f"{site_data.shard_of('K4')}.json").read_text())["K4"]
    assert gus[0] == "Gus hus" and gus[7:10] == [None, 0, []]          # nothing waits
    assert gus[10:] == [2020, "Smith, 2019", [["Plazi"], "J", "https://x/1", "none", None, 2020], None, None, None, False, None,
                        None, None, 0, None, None, False, None, None, None, None, "Muscicapidae", "Passeriformes",
                        None, [], None]
    assert all("" not in json.loads(p.read_text()) for p in (out / "sp").iterdir())  # unmatched names have no page
    assert not (out / "ns.json").exists()


def test_year_described_from_the_first_source_that_has_one(built):
    """The paper of a new species, then Catalogue of Life, then the ZSI authority, then WCVP (plants only)."""
    years = dict(duckdb.sql(f"SELECT name, year FROM '{built['out'] / 'master.parquet'}'").fetchall())
    assert years["Gus hus"] == 2020        # the paper; ZSI says 2019, close enough
    assert years["Hus ius"] == 1849        # Catalogue of Life, over ZSI's 1850
    assert years["Aus bus"] == 1758        # Catalogue of Life; WCVP is not asked for an animal
    assert years["Qus rus"] == 1920        # ZSI authority, over a paper of 2015: an older name listed as new
    labels = dict(duckdb.sql(f"SELECT name, labels FROM '{built['out'] / 'master.parquet'}'").fetchall())
    assert "nra" in labels["Gus hus"]      # no record since the description
    assert "nra" not in labels["Qus rus"]  # listed in 2015 but described in 1920: records since 1920 are not checked
    assert years["Cus dus"] == 1753        # WCVP: Catalogue of Life gives no year for this plant
    assert years["Eus fus"] is None
    d = built["summary"]["described"]
    assert d["from"] == 1753 and d["to"] == 2021 and d["unknown"] == 7   # Wus xus: its paper, 2021; Lus mus, Mus nus, Bus bryum: no year


def test_prefix():
    assert master.prefix("Aus bus") == "au" and master.prefix("×Cus") == "_c" and master.prefix("A") == "a_"


def test_second_run_asks_nothing(inputs, built, tmp_path):
    con = duckdb.connect()
    iucn_table(con)
    cache = json.loads((tmp_path / "cache" / "gbif_match.json").read_text())
    http = FakeGbif()
    master.build(con, inputs["paths"], tmp_path / "out2", {"period": "m", "snapshot": "s", "built": "x"},
                 inputs["districts"], inputs["inputs"], cache=cache, http=http)
    assert http.asked == []


def test_match_stops_at_deadline(inputs, tmp_path, monkeypatch):
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    iucn_table(con)
    http = FakeGbif()
    s = master.build(con, inputs["paths"], tmp_path / "o", {"period": "m", "snapshot": "s", "built": "x"},
                     inputs["districts"], inputs["inputs"], cache={}, http=http, deadline=0)
    assert http.asked == [] and s["names_pending_match"] == 10
    assert any("not yet matched" in n for n in s["notes"])


def test_iucn_parse(tmp_path):
    from pipeline import iucn
    (tmp_path / "taxon.txt").write_text(
        "1\tAus bus L.\tANIMALIA\tCHORDATA\tAVES\tPASSERIFORMES\tMUSCICAPIDAE\tAus\tbus\tL.\tspecies\t\taccepted\t1\tc\tr\n"
        "9\tAus cus L.\t\t\t\t\t\t\t\t\t\t\tsynonym\t1\t\t\n"
        "8\tAus bus minor L.\t\t\t\t\t\t\t\t\t\t\tsynonym\t1\t\t\n")
    cite = "Smith, A. 2013. Aus bus. The IUCN Red List of Threatened Species 2013: https://doi.org/10.2305/IUCN.UK.2013-1.RLTS.T1A2.en."
    (tmp_path / "distribution.txt").write_text(f"1\t\tGlobal\t{cite}\t\tnear threatened\tPresent\n")
    con = duckdb.connect()
    iucn.parse(con, tmp_path, tmp_path / "iucn.parquet")
    rows = con.sql("SELECT name, category, accepted, kingdom, class, year, doi FROM iucn ORDER BY name").fetchall()
    doi = "https://doi.org/10.2305/IUCN.UK.2013-1.RLTS.T1A2.en"
    assert rows == [("Aus bus", "NT", True, "Animalia", "Aves", 2013, doi), ("Aus cus", "NT", False, "Animalia", "Aves", 2013, doi)]


def test_match_survives_a_timeout(tmp_path, monkeypatch):
    import requests
    monkeypatch.setattr(master, "CACHE", tmp_path)
    monkeypatch.setattr(master, "BACKOFF", 0)
    monkeypatch.setattr(layer_newspecies.time, "sleep", lambda s: None)

    class Flaky(FakeGbif):
        def get(self, url, params=None, **kw):
            if params["scientificName"] == "Bad name" and "Bad name" not in self.asked:
                self.asked.append("Bad name")
                raise requests.ReadTimeout("slow")
            return super().get(url, params=params, **kw)

    cache, http = {}, Flaky()
    assert master.match_names(["Bad name", "Wus vus"], cache, None, http=http) == 2
    assert cache["Wus vus"]["key"] == "K5" and cache["Bad name"] is None   # tried again after the pause
    monkeypatch.setattr(master, "RETRIES", 1)

    class Down(FakeGbif):
        def get(self, url, params=None, **kw):
            self.asked.append(params["scientificName"])
            raise requests.ConnectionError("down")

    down = Down()
    cache = {}
    assert master.match_names(["A b", "C d"], cache, None, http=down) == 0 and cache == {}  # asked again next run


def test_match_runs_a_few_requests_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(master, "CACHE", tmp_path)
    monkeypatch.setattr(layer_newspecies.time, "sleep", lambda s: None)

    class Slow(FakeGbif):
        def __init__(self):
            super().__init__()
            self.lock, self.now, self.most = threading.Lock(), 0, 0

        def get(self, url, params=None, **kw):
            with self.lock:
                self.now += 1
                self.most = max(self.most, self.now)
                self.asked.append(params["scientificName"])
            threading.Event().wait(0.05)  # time.sleep is patched out
            with self.lock:
                self.now -= 1
                self.asked.pop()
            return super().get(url, params=params, **kw)

    names = [f"Aus n{i}" for i in range(12)] + ["Wus vus"]
    cache = {"Aus n0": None}                       # already asked: skipped
    http = Slow()
    assert master.match_names(names, cache, None, http=http) == 12
    assert 1 < http.most <= master.WORKERS
    assert "Aus n0" not in http.asked and cache["Wus vus"]["key"] == "K5" and len(cache) == 13
    assert len(json.loads((tmp_path / "gbif_match.json").read_text())) == 13


def test_match_stops_at_deadline_with_workers(tmp_path, monkeypatch):
    monkeypatch.setattr(master, "CACHE", tmp_path)
    http = FakeGbif()
    assert master.match_names(["A b", "C d"], {}, None, deadline=time.monotonic() - 1, http=http) == 0
    assert http.asked == []


def test_changes_between_weeks(tmp_path):
    """Species that moved since the last list: added, a first open record in India or in a state, dropped."""
    con = duckdb.connect()
    g0, g1 = GROUPS[0], GROUPS[1]
    con.sql(f"""CREATE TABLE prev AS SELECT * FROM (VALUES
        ('K1', 'Aus bus', '{g0}', ['ZSI'], false, []::INTEGER[], ['chk']),
        ('K3', 'Cus dus', '{g1}', ['GBIF'], true, [32], ['ho']),
        ('K4', 'Dus eus', '{g1}', ['GBIF'], true, [32], ['ho']),
        (NULL, 'Old name', '{g1}', ['ZSI'], false, []::INTEGER[], ['chk', 'nm']))
        t(key, name, "group", sources, observed, states_observed, labels)""")  # as in master.parquet
    prev = tmp_path / "prev.parquet"
    con.sql(f"COPY prev TO '{prev}' (FORMAT parquet)")
    con.sql("""CREATE TABLE master AS SELECT * FROM (VALUES
        ('K1', 'Aus bus', 0, ['ZSI', 'GBIF'], true, [29], 1),
        ('K3', 'Cus dus', 1, ['GBIF'], true, [29, 32], 1),
        ('K4', 'Dus eus', 1, ['GBIF'], true, [32], 1),
        ('K5', 'Eus fus', 1, ['BSI'], false, []::INTEGER[], 0),
        (NULL, 'Fus gus', 1, ['iNaturalist'], false, []::INTEGER[], 2))
        t(key, name, gi, sources, observed, states_observed, status)""")
    ch = master.changes(con, prev, "2026-10-26", "2026-11-02", n_groups=2)
    assert ch["from"] == "2026-10-26" and ch["to"] == "2026-11-02"
    assert ch["counts"] == {"observed": 1, "state": 1, "documented": 1, "dropped": 1, "iucn": 0, "held": 0}
    # per group: [added, first open record in India, first open record in a state]
    assert ch["groups"] == [[0, 1, 0], [1, 0, 1]]
    assert sorted(ch["rows"]) == sorted([          # Fus gus waits for a name: not on the list, so not added
        ["observed", "K1", "Aus bus", 0, [29], ["GBIF"]],
        ["state", "K3", "Cus dus", 1, [29], []],
        ["documented", "K5", "Eus fus", 1, [], ["BSI"]],
        ["dropped", "", "Old name", 1, [], []]])
    assert master.changes(con, None, None, "2026-11-02", n_groups=2) == {"from": None, "to": "2026-11-02"}


def test_a_list_from_before_open_records_is_compared_by_the_same_rule(tmp_path):
    """Lists up to 2026-10-26 counted needs-ID observations as observed. Read with today's rule: a species known
    only from them was not on the list, and observed meant identified (or a record under the name as published)."""
    con = duckdb.connect()
    g0 = GROUPS[0]
    con.sql(f"""CREATE TABLE prev AS SELECT * FROM (VALUES
        ('K1', 'Aus bus', '{g0}', ['iNaturalist', 'IUCN'], true, false, [32], []::INTEGER[], ['nid'], 'EN'),
        ('K2', 'Bus cus', '{g0}', ['ZSI', 'iNaturalist'], true, false, [32], []::INTEGER[], ['nid'], 'LC'),
        ('K3', 'Cus dus', '{g0}', ['GBIF', 'iNaturalist'], true, true, [29, 32], [29], ['ho', 'nid'], 'VU'),
        ('K4', 'Dus eus', '{g0}', ['ZSI', 'GBIF'], true, false, []::INTEGER[], []::INTEGER[], ['vn'], 'NE'))
        t(key, name, "group", sources, observed, identified, states_observed, states_identified, labels, iucn)""")
    prev = tmp_path / "old.parquet"
    con.sql(f"COPY prev TO '{prev}' (FORMAT parquet)")
    assert sorted(con.sql(f"SELECT key, observed, states_observed FROM ({master.previous_list(con, prev)})").fetchall()) == [
        ("K2", False, []), ("K3", True, [29]), ("K4", True, [])]
    con.sql("""CREATE TABLE master AS SELECT * FROM (VALUES
        ('K2', 'Bus cus', 0, ['ZSI', 'iNaturalist'], false, []::INTEGER[], 0, 'LC'),
        ('K3', 'Cus dus', 0, ['GBIF', 'iNaturalist'], true, [29], 1, 'VU'),
        ('K4', 'Dus eus', 0, ['ZSI', 'GBIF'], true, []::INTEGER[], 1, 'NE'))
        t(key, name, gi, sources, observed, states_observed, status, iucn)""")
    ch = master.changes(con, prev, "2026-10-26", "2026-10-26", n_groups=1)
    assert ch["counts"] == dict.fromkeys(master.CHANGE_KINDS, 0)   # nothing moved; Aus bus was never on the list
    s = master.previous_summary(con, {"parquet": prev, "summary": summary_for("2026-10-26", [4, 0], [4, 0], [1, 0],
                                                                                 [{}, {}], [2, 0], [9, 0])})
    assert s["india"][0][:2] == [3, 2] and s["india"][0][3] == 1   # documented, open record, threatened (Cus dus)
    assert s["waiting"] == {"india": [[2, 9, 0], [0, 0, 0]]} and s["period"] == "2026-10-26"
    assert master.history_entry(s)["india"] == [3, None, 2, 1, None, 1, 2, 9, None, None, None, None, None]   # K3 in a state


def test_first_month_has_no_changes(built):
    assert json.loads((built["out"] / "changes.json").read_text()) == {"from": None, "to": "2026-10"}


def test_previous_period_is_the_list_published_before_this_one():
    """The list to compare with is the one latest.json names, or the one it names as previous when this week
    is already published (a second run in the same week). The switch from monthly to weekly needs no gap."""
    prev = master.previous_period
    assert prev(None, "2026-10-26") is None
    assert prev({"month": "2026-10"}, "2026-10-26") == "2026-10"                      # last monthly list
    assert prev({"period": "2026-10-26", "previous": "2026-10"}, "2026-10-26") == "2026-10"
    assert prev({"period": "2026-10-26"}, "2026-11-02") == "2026-10-26"
    assert prev({"period": "2026-11-02"}, "2026-10-26") is None                       # never a later list


def test_new_species_from_every_source_and_the_whole_window():
    """Every name the new-species layer gives (ZSI Animal Discoveries too) is documented, labelled new from the
    layer's first year."""
    con = duckdb.connect()
    master.start(con)
    row = {"journal": "J", "state": "", "link": "https://x/1", "group": "Birds", "matched_by": "exact name",
           "status": "none", "latest_after": None, "any_record": False}
    master.load_newspecies(con, layer_newspecies.compact([
        {**row, "name": "Aus bus", "year": 2008, "sources": ["ZSI Animal Discoveries"], "key": "K1"},
        {**row, "name": "Cus dus", "year": 2010, "sources": ["Plazi", "BSI Plant Discoveries"], "key": "K2"}]))
    got = con.sql("SELECT source, name, key, new FROM names_in ORDER BY name, source").fetchall()
    assert got == [("ZSI", "Aus bus", "K1", True), ("BSI", "Cus dus", "K2", True), ("Plazi", "Cus dus", "K2", True)]


def test_a_snapshot_with_no_unlocated_file_is_reported(tmp_path, monkeypatch, capsys):
    """Records with no coordinates count as observed; without the file they count nowhere, so say so."""
    monkeypatch.setattr(master, "SNAPSHOTS", tmp_path)
    (tmp_path / "2026-10").mkdir()
    for n in ("species", "ledger", "species_decade"):
        (tmp_path / "2026-10" / f"{n}.parquet").write_bytes(b"x")
    assert master.snapshot_input(None, "2026-10")["unlocated"] is None
    assert "warning: snapshot 2026-10 has no unlocated.parquet" in capsys.readouterr().out


def test_records_under_the_name_as_published_count_as_observed(built):
    """GBIF has no key for the name yet, but has records under it after the description: observed in India
    (no state), with a label that says why."""
    rows = {n: r for n, *r in duckdb.sql(f"""SELECT name, observed, states_observed, labels
                                             FROM '{built['out'] / 'master.parquet'}'""").fetchall()}
    observed, states, labels = rows["Wus xus"]
    assert observed and not states
    assert "vn" in labels and "chk" not in labels and "lm" not in labels


def test_records_that_cannot_go_in_a_district_are_tagged_by_problem(inputs, tmp_path, monkeypatch):
    """A species known only from such records is documented and observed, with the label No exact location and a
    label for each problem; a species with exact records too gets the problem label but not No exact location."""
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    iucn_table(con)
    unl = tmp_path / "unlocated.parquet"
    con.sql(f"""COPY (SELECT * FROM (VALUES
        ('U1', 'Mus nus', 'Mus', 'species', 'Birds', 'Kerala', 32, 'd1', 'PRESERVED_SPECIMEN', 'issue', 1900, 1910, 4),
        ('U1', 'Mus nus', 'Mus', 'species', 'Birds', NULL, NULL, 'd1', 'PRESERVED_SPECIMEN', 'none', 1900, 1900, 1),
        ('K3', 'Gus hus', 'Gus', 'species', 'Birds', NULL, NULL, 'd2', 'HUMAN_OBSERVATION', 'coarse', 2012, 2012, 1))
        t(species_key, name, genus, taxonrank, grp, stateprovince, state_lgd, datasetkey, basis, problem,
          first_year, last_year, n_records)) TO '{unl}' (FORMAT parquet)""")
    paths = {**inputs["paths"], "unlocated": unl}
    out = tmp_path / "out_u"
    master.build(con, paths, out, {"period": "2026-10", "snapshot": "2026-10", "built": "x"},
                 inputs["districts"], inputs["inputs"], cache={}, http=FakeGbif())
    rows = {k: (o, s, set(lab)) for k, o, s, lab in duckdb.sql(
        f"SELECT key, observed, states_observed, labels FROM '{out / 'master.parquet'}'").fetchall()}
    observed, states, labels = rows["U1"]
    assert observed and states == [32]
    assert {"sp", "lm", "lnc", "lfl"} <= labels and "lco" not in labels
    assert "lco" in rows["K3"][2] and "lm" not in rows["K3"][2]
    codes = [c for c, _, _ in master.LABELS]
    assert codes[:15] == ["rg", "nid", "ho", "sp", "pap", "dna", "mo", "oc", "chk", "lm", "do", "end", "nra", "nm", "vn"]


def test_records_from_excluded_datasets_or_other_countries_add_no_species(inputs, tmp_path, monkeypatch):
    """A snapshot built before a dataset was excluded, or with records whose place is outside India, must not put
    those species on the list: VectorBase (US mosquitoes coded IN) and a record from Nepal add nothing."""
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    iucn_table(con)
    unl = tmp_path / "unlocated.parquet"
    con.sql(f"""COPY (SELECT * FROM (VALUES
        ('U1', 'Mus nus', 'Mus', 'species', 'Birds', 'Kerala', 32, 'd1', 'PRESERVED_SPECIMEN', 'none', 1900, 1910, 4),
        ('V1', 'Aedes tus', 'Aedes', 'species', 'Insects: flies', 'Madhya Pradesh', 23,
         'c3969d4c-b9c1-439a-96be-ebf369f17a0c', 'HUMAN_OBSERVATION', 'issue', 1998, 2019, 880),
        ('F1', 'Fus gus', 'Fus', 'species', 'Birds', 'Nepal', NULL, 'd2', 'PRESERVED_SPECIMEN', 'none', 1890, 1890, 1))
        t(species_key, name, genus, taxonrank, grp, stateprovince, state_lgd, datasetkey, basis, problem,
          first_year, last_year, n_records)) TO '{unl}' (FORMAT parquet)""")
    out = tmp_path / "out_x"
    master.build(con, {**inputs["paths"], "unlocated": unl}, out, {"period": "2026-10-26", "snapshot": "s", "built": "x"},
                 inputs["districts"], inputs["inputs"], cache={}, http=FakeGbif())
    keys = {k for (k,) in duckdb.sql(f"SELECT key FROM '{out / 'master.parquet'}'").fetchall()}
    assert "U1" in keys and "V1" not in keys and "F1" not in keys


def test_species_known_only_from_gbif_records_with_no_place_are_labelled(inputs, tmp_path, monkeypatch):
    """The label "Only GBIF records with no exact location" marks a species that rests on one source and no mapped
    record, so a reader can set such species apart; a species with an exact record does not get it."""
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    iucn_table(con)
    unl = tmp_path / "unlocated.parquet"
    con.sql(f"""COPY (SELECT * FROM (VALUES
        ('U1', 'Mus nus', 'Mus', 'species', 'Birds', 'Kerala', 32, 'd1', 'PRESERVED_SPECIMEN', 'none', 1900, 1910, 4),
        ('K3', 'Gus hus', 'Gus', 'species', 'Birds', NULL, NULL, 'd2', 'HUMAN_OBSERVATION', 'coarse', 2012, 2012, 1))
        t(species_key, name, genus, taxonrank, grp, stateprovince, state_lgd, datasetkey, basis, problem,
          first_year, last_year, n_records)) TO '{unl}' (FORMAT parquet)""")
    out = tmp_path / "out_g"
    master.build(con, {**inputs["paths"], "unlocated": unl}, out, {"period": "2026-10-26", "snapshot": "s", "built": "x"},
                 inputs["districts"], inputs["inputs"], cache={}, http=FakeGbif())
    labels = {k: set(lab) for k, lab in duckdb.sql(f"SELECT key, labels FROM '{out / 'master.parquet'}'").fetchall()}
    assert "lgo" in labels["U1"] and "lm" in labels["U1"]
    assert "lgo" not in labels["K3"]
    assert ("lgo", "Only GBIF records with no exact location", "other") in master.LABELS


def test_iucn_category_changes_are_a_kind_of_change(tmp_path):
    """A species whose IUCN Red List category changed since the last list is a change of its own, with both
    categories; a species with no category before or after is not one. Lists without IUCN give no such rows."""
    con = duckdb.connect()
    g0 = GROUPS[0]
    con.sql(f"""CREATE TABLE prev AS SELECT * FROM (VALUES
        ('K1', 'Aus bus', '{g0}', ['GBIF'], true, [32], 'VU'),
        ('K2', 'Bus cus', '{g0}', ['GBIF'], true, [32], 'LC'),
        ('K3', 'Cus dus', '{g0}', ['GBIF'], true, [32], NULL))
        t(key, name, "group", sources, observed, states_observed, iucn)""")
    prev = tmp_path / "prev.parquet"
    con.sql(f"COPY prev TO '{prev}' (FORMAT parquet)")
    con.sql("""CREATE TABLE master AS SELECT * FROM (VALUES
        ('K1', 'Aus bus', 0, ['GBIF'], true, [32], 1, 'EN'),
        ('K2', 'Bus cus', 0, ['GBIF'], true, [32], 1, 'LC'),
        ('K3', 'Cus dus', 0, ['GBIF'], true, [32], 1, 'NT'))
        t(key, name, gi, sources, observed, states_observed, status, iucn)""")
    ch = master.changes(con, prev, "2026-10", "2026-10-26", n_groups=1)
    assert ch["counts"]["iucn"] == 2
    assert sorted(r for r in ch["rows"] if r[0] == "iucn") == [
        ["iucn", "K1", "Aus bus", 0, [], [], ["VU", "EN"]], ["iucn", "K3", "Cus dus", 0, [], [], [None, "NT"]]]


def summary_for(period, docs, obs, ident, cats, w_species, w_obs):
    """A summary.json with two groups, as site_files wrote it up to 2026-10-26 (with identified)."""
    iucn = master.IUCN_CATS
    row = lambda d, o, i, c: [d, o, i, [c.get(k, 0) for k in iucn], 0]
    return {"period": period, "groups": ["G0", "G1"], "totals": {"documented": 0, "observed": 0, "identified": 0},
            "india": [row(docs[0], obs[0], ident[0], cats[0]), row(docs[1], obs[1], ident[1], cats[1])],
            "waiting": {"india": [[w_species[0], w_obs[0], 0], [w_species[1], w_obs[1], 0]]}}


def summary_now(period, docs, obs, cats, w_species, w_obs):
    """A summary.json with two groups, as site_files writes it (the parts history reads)."""
    iucn = master.IUCN_CATS
    row = lambda d, o, c: [d, o, [c.get(k, 0) for k in iucn], 0]
    return {"period": period, "groups": ["G0", "G1"], "totals": {"documented": 0, "observed": 0},
            "india": [row(docs[0], obs[0], cats[0]), row(docs[1], obs[1], cats[1])],
            "waiting": {"india": [[w_species[0], w_obs[0], 0], [w_species[1], w_obs[1], 0]]}}


def test_history_has_one_entry_per_list_with_the_totals_by_group():
    s1 = summary_now("2026-10", [10, 5], [6, 2], [{"CR": 1, "VU": 2, "LC": 3}, {"EN": 1}], [3, 1], [30, 7])
    s2 = summary_now("2026-10-26", [11, 5], [7, 2], [{"CR": 1, "VU": 3}, {"EN": 1}], [2, 1], [25, 7])
    h = master.history(None, s1)
    h = master.history(h, s2)
    assert h["measures"] == ["documented", "unlisted", "observed", "in_state", "recent", "threatened",
                             "waiting_species", "waiting_observations", "described_recent", "dna", "interactions",
                             "interactions_india", "traits"]
    assert [e["period"] for e in h["lists"]] == ["2026-10", "2026-10-26"]
    # A summary from before the funnel has no in_state, recent, unlisted, described_recent or dna: null, not 0.
    assert h["lists"][1]["india"] == [16, None, 9, None, None, 5, 3, 32, None, None, None, None, None]
    assert h["lists"][1]["groups"] == [[11, None, 7, None, None, 4, 2, 25, None, None, None, None, None],
                                       [5, None, 2, None, None, 1, 1, 7, None, None, None, None, None]]
    assert master.history(h, s2) == h                              # the same list again changes nothing
    assert [e["period"] for e in master.history(h, {**s1, "period": "2026-11-02"})["lists"]] == ["2026-10", "2026-10-26", "2026-11-02"]


def test_next_history_continues_the_previous_list_or_starts_from_its_summary():
    s1 = summary_now("2026-10", [10, 5], [6, 2], [{}, {}], [3, 1], [30, 7])
    s2 = summary_now("2026-10-26", [11, 5], [7, 2], [{}, {}], [2, 1], [25, 7])
    first_week = master.next_history({"summary": s1, "history": None}, s2)      # October had no history.json
    assert [e["period"] for e in first_week["lists"]] == ["2026-10", "2026-10-26"]
    s3 = {**s2, "period": "2026-11-02"}
    assert len(master.next_history({"summary": s2, "history": first_week}, s3)["lists"]) == 3
    assert [e["period"] for e in master.next_history(None, s1)["lists"]] == ["2026-10"]
    # A history from before the funnel: its entries keep their values under the new measures, null where new.
    five = {"measures": ["documented", "observed", "threatened", "waiting_species", "waiting_observations"],
            "lists": [{"period": "2026-10", "india": [1, 2, 3, 4, 5], "groups": [[1, 2, 3, 4, 5], [0, 0, 0, 0, 0]]}]}
    h = master.next_history({"summary": s1, "history": five}, s2)
    assert h["lists"][0] == {"period": "2026-10", "india": [1, None, 2, None, None, 3, 4, 5, None, None, None, None, None],
                             "groups": [[1, None, 2, None, None, 3, 4, 5, None, None, None, None, None],
                                        [0, None, 0, None, None, 0, 0, 0, None, None, None, None, None]]}
    # A history with the measures of before (identified): only the previous list, read with today's rule.
    old = {"measures": ["documented", "observed", "identified"], "lists": [{"period": "2026-10"}]}
    h = master.next_history({"summary": s2, "history": old}, s3)
    assert [e["period"] for e in h["lists"]] == ["2026-10-26", "2026-11-02"]


def test_the_list_writes_its_history(built):
    h = json.loads((built["out"] / "history.json").read_text())
    assert [e["period"] for e in h["lists"]] == ["2026-10"] and h["measures"] == master.MEASURES


# ---------------------------------------------------------------- one folder per build

def layer_folder(tmp_path, name, files=3):
    out = tmp_path / name
    out.mkdir()
    for i in range(files):
        (out / f"f{i}.json").write_text(f'{{"{name}": {i}}}')
    (out / "manifest.json").write_text(json.dumps({"inputs": name}))
    return out


def test_a_build_goes_to_its_own_folder_and_the_pointers_move_last(tmp_path, monkeypatch):
    """Files first, then the manifest, then the week's current.json, then latest.json: the site reads one build or the
    other, never a mix. Old builds of the week beyond the one before go, and the files from before builds."""
    from pipeline import r2
    from tests.r2_fake import FakeS3
    monkeypatch.setenv("R2_BUCKET", "b")
    s3 = FakeS3()
    s3.put_object(Bucket="b", Key="layers/master/2026-10-26/summary.json", Body=b"{}")    # the layout before builds
    s3.put_object(Bucket="b", Key="layers/master/2026-11-02/g/0.json", Body=b"{}")        # from before builds
    s3.put_object(Bucket="b", Key="layers/master/2026-10-19/20261019T010000Z/summary.json", Body=b"{}")  # another week
    for n, build in enumerate(["20261102T010000Z", "20261102T090000Z", "20261103T010000Z"]):
        s3.writes.clear()
        master.publish(s3, layer_folder(tmp_path, build), "2026-11-02", build, {"period": "2026-11-02"})
        base = f"layers/master/2026-11-02/{build}/"
        assert s3.writes[-3:] == [base + "manifest.json", "layers/master/2026-11-02/current.json", "layers/master/latest.json"]
        assert set(s3.writes[:-3]) == {base + f"f{i}.json" for i in range(3)}
        assert r2.get_json(s3, "layers/master/latest.json") == {"period": "2026-11-02", "base": base}
        assert master.period_base(s3, "2026-11-02") == base
    builds = {k.split("/")[3] for k in r2.list_keys(s3, "layers/master/2026-11-02/")
              if k.count("/") == 4 and master.BUILD_RE.fullmatch(k.split("/")[3])}
    assert builds == {"20261102T090000Z", "20261103T010000Z"}                 # the oldest build of the week went
    assert "layers/master/2026-11-02/g/0.json" not in s3.store                  # the week has a pointer now
    assert "layers/master/2026-10-26/summary.json" in s3.store and "layers/master/2026-10-19/20261019T010000Z/summary.json" in s3.store
    assert master.period_base(s3, "2026-10-26") == "layers/master/2026-10-26/"   # a week from before: its own folder


def test_a_failed_upload_moves_no_pointer(tmp_path, monkeypatch):
    from pipeline import r2
    from tests.r2_fake import FakeS3
    monkeypatch.setenv("R2_BUCKET", "b")
    monkeypatch.setattr(r2, "RETRY_PAUSE", 0)
    s3 = FakeS3(fail={"layers/master/2026-11-02/B2/f1.json": -1})
    master.publish(s3, layer_folder(tmp_path, "B1"), "2026-11-02", "B1", {"period": "2026-11-02"})
    with pytest.raises(r2.UploadFailed):
        master.publish(s3, layer_folder(tmp_path, "B2"), "2026-11-02", "B2", {"period": "2026-11-02"})
    assert master.period_base(s3, "2026-11-02") == "layers/master/2026-11-02/B1/"
    assert r2.get_json(s3, "layers/master/latest.json")["base"] == "layers/master/2026-11-02/B1/"
    assert "layers/master/2026-11-02/B2/manifest.json" not in s3.store


def test_the_previous_list_comes_from_its_build_in_r2_not_a_local_copy(tmp_path, monkeypatch):
    """A local folder of an earlier list can be out of date; with R2 the list is the build its pointer names."""
    from tests.r2_fake import FakeS3
    monkeypatch.setenv("R2_BUCKET", "b")
    monkeypatch.setattr(master, "LAYERS", tmp_path / "layers")
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    stale = tmp_path / "layers" / "master" / "2026-10-26"
    stale.mkdir(parents=True)
    (stale / "summary.json").write_text('{"period": "stale"}')
    s3 = FakeS3()
    build = layer_folder(tmp_path, "B9")
    (build / "summary.json").write_text('{"period": "2026-10-26"}')
    (build / "master.parquet").write_bytes(b"PAR1")
    master.publish(s3, build, "2026-10-26", "B9", {"period": "2026-10-26"})
    prev = master.previous_layer(s3, "2026-11-02")
    assert prev["period"] == "2026-10-26" and prev["summary"] == {"period": "2026-10-26"}
    assert prev["parquet"].read_bytes() == b"PAR1"


def test_build_ids_sort_in_time_order():
    assert master.build_id("2026-10-28T16:00:44Z") == "20261028T160044Z"
    assert master.build_id("2026-10-28T09:00:00Z") < master.build_id("2026-10-28T16:00:44Z")


def test_retention_keeps_the_last_build_of_each_past_week(monkeypatch):
    """This week: the current build and the one before. A past week: only the build its current.json names. Files
    from before builds go where the week has a pointer; a week with no pointer keeps them (its only copy). Keys
    outside layers/master/<week>/ and the build latest.json names are never touched."""
    from pipeline import r2
    from tests.r2_fake import FakeS3
    monkeypatch.setenv("R2_BUCKET", "b")
    s3 = FakeS3()
    put = lambda k, body=b"{}": s3.put_object(Bucket="b", Key=k, Body=body)
    pointer = lambda week, b: put(f"layers/master/{week}/current.json",
                                  json.dumps({"base": f"layers/master/{week}/{b}/", "build": b}).encode())
    for k in ("summary.json", "g/0.json"):
        put(f"layers/master/2026-10/{k}")                                   # no pointer: its only copy
        put(f"layers/master/2026-10-26/{k}")                                # superseded by its builds
    for b in ("20261027T010000Z", "20261028T161358Z"):
        put(f"layers/master/2026-10-26/{b}/summary.json")
    pointer("2026-10-26", "20261028T161358Z")
    for b in ("20261102T010000Z", "20261102T090000Z", "20261103T010000Z"):
        put(f"layers/master/2026-11-02/{b}/summary.json")
    pointer("2026-11-02", "20261103T010000Z")
    put("layers/master/latest.json", json.dumps({"base": "layers/master/2026-11-02/20261103T010000Z/"}).encode())
    put("snapshots/2026-10-26/species.parquet")
    master.prune(s3, "2026-11-02", "20261103T010000Z")
    assert r2.list_keys(s3, "") == sorted([
        "layers/master/2026-10/g/0.json", "layers/master/2026-10/summary.json",
        "layers/master/2026-10-26/20261028T161358Z/summary.json", "layers/master/2026-10-26/current.json",
        "layers/master/2026-11-02/20261102T090000Z/summary.json", "layers/master/2026-11-02/20261103T010000Z/summary.json",
        "layers/master/2026-11-02/current.json", "layers/master/latest.json", "snapshots/2026-10-26/species.parquet"])
    master.prune(s3, "2026-11-02", "20261103T010000Z")                     # idempotent
    assert len(r2.list_keys(s3, "")) == 9


def test_evidence_asks_for_the_snapshot_and_previous_list_and_falls_back_when_it_fails(inputs, tmp_path, monkeypatch):
    from pipeline import evidence
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    prev = write(duckdb.connect(), "SELECT * FROM (VALUES ('K9'), (NULL)) t(key)", tmp_path / "prev.parquet")
    asked = []
    monkeypatch.setattr(evidence, "refresh", lambda http, s3, keys, deadline=None: asked.append(keys) or ("t", "b"))
    assert master.evidence_input(None, None, inputs["paths"], {"parquet": prev}) == ("t", "b")
    assert asked == [["G1", "K1", "K2", "K3", "K9"]]

    def down(*a, **k):
        raise ConnectionError("GBIF down")
    monkeypatch.setattr(evidence, "refresh", down)
    assert master.evidence_input(None, None, inputs["paths"], None) == (None, None)


def test_globi_and_bold_names_under_an_older_name_count_for_the_species(inputs, tmp_path, monkeypatch):
    """GloBI (with a record in India) and BOLD names that no source gives are matched with GBIF like other names: an
    older name ('Old ius', which GBIF matches to G1, Hus ius) counts for its species."""
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    iucn_table(con)
    globi = write(con, """SELECT * FROM (VALUES ('Old ius', 4, 2, ['eats'], 3, 1), ('Qia qia', 1, 1, ['eats'], 0, 1))
        t(name, records, partners, types, records_india, datasets)""", tmp_path / "globi_old.parquet")
    bold = tmp_path / "bold_old.csv"
    bold.write_text("name,n\nOld ius,2\n")
    http = FakeGbif()
    out = tmp_path / "o"
    s = master.build(con, inputs["paths"], out, {"period": "2026-10-26", "snapshot": "s", "built": "x"},
                     inputs["districts"], {**inputs["inputs"], "globi": globi, "bold": bold}, cache={}, http=http)
    birds = GROUPS.index("Birds")
    assert s["interactions_india"][birds] == 1 and s["barcodes_india"][birds] == 1     # Hus ius, through 'Old ius'
    assert "Qia qia" not in http.asked                     # no record in India: not asked


def test_bryophytes_from_the_2011_checklist_are_a_source(built):
    r = built["rows"]
    assert "Bryophytes" in r["Bus bryum"]["sources"] and r["Bus bryum"]["group"] == "Mosses & liverworts"
    assert "Bus bryum" in built["http"].asked                       # matched with GBIF like other checklist names


def test_partner_files_group_each_species_partners_by_kind_of_link(built):
    """web/<shard>.json: per species, partners by kind of link from its own side (eaten by = the reverse of eats),
    the most records first, a partner on the list with its key and English name; and the total per kind."""
    from pipeline import site_data
    out = built["out"]
    aus = json.loads((out / "web" / f"{site_data.shard_of('K1')}.json").read_text())["K1"]
    assert aus["n"] == {"eats": 2, "eaten": 1, "flowers": 1, "hosts": 1, "other": 1}
    assert aus["p"]["eats"] == [["Cus dus", "K2", 3, 1, ["eats"], None], ["Ee ff", None, 1, 0, ["eats"], None]]
    assert aus["p"]["eaten"] == [["Pp qq", None, 1, 1, ["eats"], None]]          # Pp qq eats Aus bus
    assert aus["p"]["hosts"] == [["Zz virus", None, 2, 0, ["pathogenOf"], None]]
    cus = json.loads((out / "web" / f"{site_data.shard_of('K2')}.json").read_text())["K2"]
    assert cus["p"] == {"eaten": [["Aus bus", "K1", 3, 1, ["eats"], "Common aus"]]}   # the page needs no en/ file


def test_partner_files_keep_the_top_partners_of_each_kind_and_need_the_partner_table(inputs, tmp_path, monkeypatch):
    from pipeline import site_data
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(master, "WEB_TOP", 1)
    for edges, out in ((inputs["inputs"]["globi_edges"], tmp_path / "o"), (None, tmp_path / "none")):
        con = duckdb.connect()
        iucn_table(con)
        master.build(con, inputs["paths"], out, {"period": "2026-10-26", "snapshot": "s", "built": "x"},
                     inputs["districts"], {**inputs["inputs"], "globi_edges": edges}, cache={}, http=FakeGbif())
    aus = json.loads((tmp_path / "o" / "web" / f"{site_data.shard_of('K1')}.json").read_text())["K1"]
    assert aus["n"]["eats"] == 2 and aus["p"]["eats"] == [["Cus dus", "K2", 3, 1, ["eats"], None]]
    assert not (tmp_path / "none" / "web").exists()                    # no partner table: no files


def test_papers_per_bird_from_the_south_asian_ornithology_bibliography(built):
    """Papers and the latest year per species (birds only); a tag is asked of GBIF only when its genus is a bird genus
    on the list, so places such as Sri Lanka are never asked."""
    from pipeline import site_data
    s, birds = built["summary"], GROUPS.index("Birds")
    assert s["papers"][birds] == 1 and s["totals"]["papers"] == 1                  # Aus bus
    assert all(v is None for gi, v in enumerate(s["papers"]) if gi != birds)
    assert "Hus newus" in built["http"].asked and "Sri lanka" not in built["http"].asked
    aus = json.loads((built["out"] / "sp" / f"{site_data.shard_of('K1')}.json").read_text())["K1"][:-4]   # before the order, suborder, provinces and endemic sources
    assert aus[-4:-2] == [5, 2020]


def test_name_overrides_beat_the_gbif_match_and_move_gbif_records_by_key(inputs, tmp_path, monkeypatch):
    """pipeline/ref/name_overrides.csv: a name row sends a name to a species whatever GBIF's match says (here 'Old
    ius', which GBIF matches to G1, goes to K1); a key row moves GBIF's India records from one species to another
    (K3's records go to K1, and K3, listed by no other source, leaves the list)."""
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    over = tmp_path / "overrides.csv"
    over.write_text("kind,from,to_key,to_name,reason\nname,Old ius,K1,Aus bus,test\nkey,K3,K1,Aus bus,test\n")
    globi = write(duckdb.connect(), """SELECT * FROM (VALUES ('Old ius', 4, 2, ['eats'], 3, 1))
        t(name, records, partners, types, records_india, datasets)""", tmp_path / "globi_over.parquet")
    con = duckdb.connect()
    iucn_table(con)
    out, http = tmp_path / "o", FakeGbif()
    s = master.build(con, inputs["paths"], out, {"period": "2026-10-26", "snapshot": "s", "built": "x"},
                     inputs["districts"], {**inputs["inputs"], "globi": globi, "overrides": over}, cache={}, http=http)
    rows = {r[0]: r for r in duckdb.sql(f"SELECT key, name, labels FROM '{out / 'master.parquet'}'").fetchall()}
    assert "K3" not in rows and "dna" in rows["K1"][2]                       # K3's DNA sample is now K1's
    d101 = {r[0]: r for r in json.loads((out / "d" / "101.json").read_text())["rows"]}
    assert d101["K1"] == ["K1", 2010, 2020, 7] and "K3" not in d101          # and its record in the district
    birds = GROUPS.index("Birds")
    assert s["interactions_india"][birds] == 1                              # Aus bus through 'Old ius'
    assert "Old ius" not in http.asked                                      # an overridden name is not asked
    assert any("2 name overrides" in n for n in s["notes"])


def test_per_group_the_species_where_each_gap_is_known(built):
    """For the pyramid's group bars: per group, the species on the list where each of the seven gaps is known, by the
    species page's own rule (null: the list does not measure that gap for the group)."""
    s = built["summary"]
    k = s["gaps_known"]
    birds, beetles = GROUPS.index("Birds"), GROUPS.index("Insects: beetles")
    assert len(k) == len(GROUPS) and all(len(g) == 7 for g in k)
    for gi in (birds, beetles):
        assert k[gi][1] == s["india"][gi][5]                       # Wallacean: a placed record since recent_from
        assert k[gi][2] == s["trend_known"][gi]                    # Prestonian
        assert k[gi][4] == s["traits"][gi] and k[gi][5] == s["niche"][gi] and k[gi][6] == s["interactions_india"][gi]
    assert k[birds][0] == 5                                        # Linnean: all five birds of the fixture have a year
    assert k[beetles][3] == 1                                      # Darwinian: Eus fus, a barcode from India (BOLD)


def test_family_files_list_the_relatives_with_what_their_gaps_need(built):
    """fam/<shard of the family>.json: per family, each species with a page and the fields the species page turns into
    its seven gaps (web.js gapStates), so relatives can show their glyphs."""
    from pipeline import site_data
    fam = json.loads((built["out"] / "fam" / f"{site_data.shard_of('Muscicapidae')}.json").read_text())["Muscicapidae"]
    rows = {r[1]: r for r in fam}
    assert {"Aus bus", "Hus ius"} <= set(rows)
    aus = rows["Aus bus"]
    # [key, name, year, latest record, states with an open record, trend known, DNA, barcode, traits, exact places,
    #  partners, interaction in India, its picture, its English name, WII provinces with an open record]
    assert aus[0] == "K1" and aus[2] == 1758 and aus[5] is True and aus[10] == 3 and aus[11] is True
    assert aus[12] == "https://p/1.jpg" and rows["Hus ius"][12] is None
    assert aus[13] == "Common aus" and rows["Hus ius"][13] is None
    assert aus[14] == ["5B", "6E"]                                  # issue #29: relatives ranked by a shared province
    assert len(aus) == 15
    assert all(r[0] for r in fam)                                   # only species with a page


def test_picture_files_give_the_photo_credit_and_common_name_of_species_on_the_list(built):
    """pic/<shard>.json: {key: [url, page, by, licence, source, common name]} for species with a page; others left out."""
    from pipeline import site_data
    out = built["out"]
    part = json.loads((out / "pic" / f"{site_data.shard_of('K1')}.json").read_text())
    assert part["K1"] == ["https://p/1.jpg", "https://inat/1", "Ann", "CC BY-NC", "iNaturalist", "Common aus"]
    every = {k for f in (out / "pic").glob("*.json") for k in json.loads(f.read_text())}
    assert every == {"K1"}                                       # ZZ is not on the list


def test_the_fingerprint_changes_with_the_code_of_any_module_the_build_uses(tmp_path):
    """A change to name_review.py (or any pipeline module), not only to master.py, means a new build."""
    code = tmp_path / "mod.py"
    code.write_text("A = 1")
    before = master.fingerprint({}, {}, {}, code=[code])
    assert master.fingerprint({}, {}, {}, code=[code]) == before
    code.write_text("A = 2")
    assert master.fingerprint({}, {}, {}, code=[code]) != before
    assert set(master.CODE) >= {master.ROOT / "pipeline" / "master.py", master.ROOT / "pipeline" / "name_review.py"}


def test_a_layer_input_is_the_newer_of_the_local_copy_and_r2s(tmp_path, monkeypatch):
    """An old local layers/inat/<week>/ must not hide the newer one R2 publishes; a local one not yet published wins."""
    from tests.r2_fake import FakeS3
    monkeypatch.setenv("R2_BUCKET", "b")
    monkeypatch.setattr(master, "LAYERS", tmp_path)
    s3 = FakeS3()
    s3.store["layers/inat/latest.json"] = json.dumps({"period": "2026-10-26", "counts": "layers/inat/2026-10-26/c.json"}).encode()
    s3.store["layers/inat/2026-10-26/c.json"] = b'{"from": "r2"}'
    old = tmp_path / "inat" / "2026-10-19" / "c.json"
    old.parent.mkdir(parents=True)
    old.write_text('{"from": "local"}')
    assert master.layer_input(s3, "inat", "counts", "c.json") == ({"from": "r2"}, "2026-10-26")
    assert master.layer_input(None, "inat", "counts", "c.json") == ({"from": "local"}, "2026-10-19")
    new = tmp_path / "inat" / "2026-11-02" / "c.json"
    new.parent.mkdir(parents=True)
    new.write_text('{"from": "new"}')
    assert master.layer_input(s3, "inat", "counts", "c.json") == ({"from": "new"}, "2026-11-02")


def test_squamata_families_are_snakes_or_lizards():
    """Order Squamata has no suborder in GBIF or the Catalogue of Life: pipeline/ref/squamata.csv gives each family's."""
    sub = master.squamata_suborders()
    assert sub["Elapidae"] == "Serpentes" and sub["Uropeltidae"] == "Serpentes" and sub["Colubridae"] == "Serpentes"
    assert sub["Gekkonidae"] == "Sauria" and sub["Agamidae"] == "Sauria"
    assert set(sub.values()) == {"Serpentes", "Sauria"}


def test_master_parquet_has_order_suborder_and_provinces(built):
    rows = {r[0]: r[1:] for r in duckdb.sql(
        f"""SELECT name, "order", suborder, provinces FROM '{built["out"] / "master.parquet"}'""").fetchall()}
    assert rows["Aus bus"] == ("Passeriformes", None, ["5B", "6E"])
    assert rows["Cus dus"] == ("Asparagales", None, [])


def test_a_snapshot_without_zones_leaves_provinces_unmeasured(inputs, tmp_path, monkeypatch):
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    iucn_table(con)
    s = master.build(con, {**inputs["paths"], "species_zones": None}, tmp_path / "o",
                     {"period": "2026-10-26", "snapshot": "s", "built": "x"}, inputs["districts"], inputs["inputs"],
                     cache={}, http=FakeGbif())
    birds = GROUPS.index("Birds")
    aus = next(x for x in json.loads((tmp_path / "o" / "g" / f"{birds}.json").read_text())["rows"] if x[1] == "Aus bus")
    assert aus[11] is None and s["provinces"] is not None


def test_summary_names_every_row_field_so_readers_take_fields_by_name(built):
    """summary.json "fields" names each field of the g, w, search and sp rows (site/assets/species_model.js reads them
    by name, in the browser and the agent server), with the words for status and IUCN and the threatened codes."""
    out, s = built["out"], built["summary"]
    f = s["fields"]
    birds = GROUPS.index("Birds")
    g = next(x for x in json.loads((out / "g" / f"{birds}.json").read_text())["rows"] if x[1] == "Aus bus")
    row = dict(zip(f["g"], g, strict=True))
    assert (row["key"], row["status"], row["year"], row["english"]) == ("K1", 1, 1758, "Common aus")
    assert f["w"][:len(f["g"])] == f["g"] and f["w"][len(f["g"]):] == ["taxon", "waiting_india", "waiting_states"]
    search = json.loads((out / "search" / "co.json").read_text())["rows"][0]
    assert dict(zip(f["search"], search, strict=True))["latin"] == "Aus bus"
    assert f["search"][:-1] == ["name", "key", "group", "status", "iucn", "sources", "labels", "year"]
    from pipeline.site_data import shard_of
    sp = dict(zip(f["sp"], json.loads((out / "sp" / f"{shard_of('K1')}.json").read_text())["K1"], strict=True))
    assert (sp["name"], sp["group"], sp["year"]) == ("Aus bus", birds, 1758)
    assert s["status"] == ["No open record yet", "Open record", "Not on the India list yet: waits for a name"]
    assert s["threatened"] == ["CR", "EN", "VU"]
    assert s["iucn_names"]["CR"] == "Critically Endangered" and set(s["iucn_names"]) <= set(s["iucn"])
    assert s["en_shards"] == master.EN_SHARDS
    read = lambda folder: [json.loads(p.read_text()) for p in (out / folder).iterdir()]
    fam = [r for part in read("fam") for rows in part.values() for r in rows]
    pic = [r for part in read("pic") for r in part.values()]
    web = [r for part in read("web") for sp_ in part.values() for rows in sp_["p"].values() for r in rows]
    assert fam and pic and web
    assert {len(r) for r in fam} == {len(f["fam"])} and {len(r) for r in pic} == {len(f["pic"])}
    assert {len(r) for r in web} == {len(f["web"])}


def test_english_names_by_key_in_small_shards(built):
    """en/<shard>.json: {key: English name} for every species with one, in EN_SHARDS shards (site_data.shard_of with
    that many), so any page can name the species it lists without its own copy of the names."""
    from pipeline.site_data import shard_of
    out = built["out"]
    part = json.loads((out / "en" / f"{shard_of('K1', master.EN_SHARDS)}.json").read_text())
    assert part["K1"] == "Common aus"
    names = {k: v for p in (out / "en").iterdir() for k, v in json.loads(p.read_text()).items()}
    assert names == {"K1": "Common aus"}                  # only species with an English name
    assert len(list((out / "en").iterdir())) <= master.EN_SHARDS


def test_the_js_tests_read_the_fields_the_pipeline_publishes(built):
    """tests/fixtures/summary_model.json (the summary parts the JavaScript tests use) is what site_files writes, so a
    changed row fails here until the fixture, and the tests that read it, follow."""
    from pathlib import Path
    fx = json.loads((Path(__file__).parent / "fixtures" / "summary_model.json").read_text())
    s = built["summary"]
    assert fx == {k: s[k] for k in fx}


def test_place_lists_leave_out_only_what_the_record_keeper_marks(inputs, tmp_path, monkeypatch):
    """A district's or a state's list leaves out a species only when the record keeper marks every record of it there
    (25 Nov 2026): cultivated_or_captive or introduced, counted apart. Kew's native range is a flag, never a filter:
    kew_not_native names the listed plants Kew does not give as native in the place's region."""
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    paths = dict(inputs["paths"])
    # Every ledger key is one of GBIF's species: Wus vus (K5) too here.
    paths["species"] = write(con, f"""SELECT * FROM '{paths["species"]}' UNION ALL
        SELECT 'K5', 'Wus vus', 'Plantae', 'Tracheophyta', 'Liliopsida', 'Asparagales', 'Orchidaceae', 'Wus'""",
                             tmp_path / "species2.parquet")
    paths["species_decade"] = write(con, f"""SELECT * FROM '{paths["species_decade"]}' UNION ALL
        SELECT 'K5', 2020, 'HUMAN_OBSERVATION', 1""", tmp_path / "decade2.parquet")
    paths["ledger"] = write(con, """SELECT * FROM (VALUES
        ('K1', 101, 32, 2010, 2020, 5, 2, 5, 2010, 2020, 0, 0),
        ('K1', 201, 29, 2015, 2024, 3, 0, 3, 2015, 2024, 0, 0),      -- nothing said: counts
        ('K2', 201, 29, 1900, 1900, 1, 0, 1, 1900, 1900, 0, 0),      -- a plant Kew gives only the Assam region: counts, flagged
        ('K3', 101, 32, 2011, 2011, 2, 0, 0, NULL, NULL, 2, 0),      -- every record marked planted
        ('K5', 101, 32, 2020, 2020, 1, 0, 1, 2020, 2020, 0, 0),      -- a plant Kew does not know: counts, no flag
        ('K5', 201, 29, 2019, 2019, 2, 0, 0, NULL, NULL, 0, 2),      -- every record marked introduced
        ('G1', 101, 32, 2000, 2003, 4, 0, 1, 2000, 2000, 3, 0))      -- wild once, then kept: counts, wild years only
        t(species_key, district_lgd, state_lgd, first_year, last_year, n_records, n_trait,
          wild_records, wild_first_year, wild_last_year, n_cultivated, n_introduced)""", tmp_path / "ledger2.parquet")
    ranges = write(con, """SELECT * FROM (VALUES ('Cus dus', 'Cus dus', true, ['ASS'], []::VARCHAR[], true))
        t(name, accepted, has_range, india_native, india_introduced, near_india)""", tmp_path / "ranges.parquet")
    iucn_table(con)
    out = tmp_path / "out"
    griis = write(con, "SELECT 'Wus vus' AS name", tmp_path / "griis.parquet")
    master.build(con, paths, out, {"period": "2026-10", "snapshot": "2026-10", "built": "x"}, inputs["districts"],
                 {**inputs["inputs"], "wcvp_ranges": ranges, "griis": griis}, cache={}, http=FakeGbif())
    d = lambda code: json.loads((out / "d" / f"{code}.json").read_text())
    assert d(101) == {"rows": [["G1", 2000, 2000, 1], ["K1", 2010, 2020, 5], ["K5", 2020, 2020, 1]],
                      "not_wild": [["K3", "cultivated_or_captive", 2]], "kew_not_native": []}
    assert d(201) == {"rows": [["K1", 2015, 2024, 3], ["K2", 1900, 1900, 1]],
                      "not_wild": [["K5", "introduced", 2]], "kew_not_native": ["K2"]}
    places = {r[0]: r for r in json.loads((out / "d" / "places.json").read_text())["rows"]}
    assert sum(places[101][3]) == 3 and sum(places[201][3]) == 2
    rows = {r[1]: r for r in duckdb.sql(f"SELECT key, name, states_observed FROM '{out / 'master.parquet'}'").fetchall()}
    assert rows["Aus bus"][2] == [29, 32] and rows["Cus dus"][2] == [29]
    state = lambda st: json.loads((out / "d" / f"state-{st}.json").read_text())
    assert {k: state(29)[k] for k in ("not_wild", "kew_not_native")} == {"not_wild": [["K5", "introduced"]], "kew_not_native": ["K2"]}
    assert {k: state(32)[k] for k in ("not_wild", "kew_not_native")} == {"not_wild": [["K3", "cultivated_or_captive"]], "kew_not_native": []}
    # Each listed species' latest year in the state, for its headline counts and recorded_since.
    last = dict(map(tuple, state(29)["last"]))
    assert last["K1"] == 2024 and last["K2"] == 1900 and "K5" not in last
    # GRIIS India: a mark on the species (label int), on its pages and in the agent server's index.
    labels = dict(duckdb.sql(f"SELECT name, labels FROM '{out / 'master.parquet'}'").fetchall())
    assert "int" in labels["Wus vus"] and "int" not in labels["Aus bus"]


def test_no_hand_written_place_rows():
    """Places change only by what record keepers say (25 Nov 2026): no reviewed not_wild list, no dataset taken as
    planted on our reading."""
    ref = master.ROOT / "pipeline" / "ref"
    assert not (ref / "not_wild.csv").exists() and not (ref / "cultivated_datasets.csv").exists()
    assert not hasattr(master, "NOT_WILD")


def test_endemic_marks_from_iucn_and_soib(built):
    """Vertebrates had no endemic mark: the ZSI checklists for them mark none per species (25 Nov 2026). IUCN's
    assessment (india_endemic) and SoIB (India.Endemic) mark them, each under the species' own name."""
    r = built["rows"]
    assert "end" in r["Eus fus"]["labels"]      # IUCN
    assert "end" in r["Aus bus"]["labels"]      # ZSI and SoIB; IUCN's false takes nothing away
    assert "end" not in r["Hus ius"]["labels"]  # SoIB: No


def test_english_names_from_the_reptile_database_fill_only_reptiles_with_none(inputs, tmp_path, monkeypatch):
    """pipeline/reptiledb.py: a reptile's English name when iNaturalist (the pictures table) has none; never another
    group's, never in place of iNaturalist's. Here birds stand in for reptiles."""
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    rdb = write(duckdb.connect(), """SELECT * FROM (VALUES ('Hus ius', 'Hus Snake', '2026-06'), ('Aus bus', 'Aus Snake', '2026-06'))
        t(name, english, version)""", tmp_path / "reptiledb.parquet")

    def english(groups):
        monkeypatch.setattr(master, "REPTILE_GROUPS", groups)
        con = duckdb.connect()
        iucn_table(con)
        master.build(con, inputs["paths"], tmp_path / "o", {"period": "2026-10-26", "snapshot": "s", "built": "x"},
                     inputs["districts"], {**inputs["inputs"], "reptiledb": rdb}, cache={}, http=FakeGbif())
        return dict(con.sql("SELECT key, common FROM english").fetchall())

    assert "G1" not in english(("Reptiles",))                  # Hus ius is a bird
    e = english(("Birds",))
    assert e["G1"] == "Hus Snake"                              # no iNaturalist name: the Reptile Database's
    assert e["K1"] == "Common aus"                             # iNaturalist's stays


def test_english_names_from_inaturalist_by_latin_name(inputs, tmp_path, monkeypatch):
    """pipeline/inat_names.py: iNaturalist's name by the Latin name when the pictures table has none (it finds
    iNaturalist only through Wikidata's link, which some species lack); after the Reptile Database's for its groups."""
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    inat = write(con, """SELECT * FROM (VALUES ('Hus ius', ['hus bird', 'Other hus'], 'v1'), ('Aus bus', ['Other aus'], 'v1'))
        t(name, names, version)""", tmp_path / "inat_english.parquet")
    rdb = write(con, "SELECT * FROM (VALUES ('Hus ius', 'Hus Snake', '2026-06')) t(name, english, version)",
                tmp_path / "reptiledb.parquet")

    def english(groups):
        monkeypatch.setattr(master, "REPTILE_GROUPS", groups)
        con = duckdb.connect()
        iucn_table(con)
        master.build(con, inputs["paths"], tmp_path / "o", {"period": "2026-10-26", "snapshot": "s", "built": "x"},
                     inputs["districts"], {**inputs["inputs"], "inat_names": inat, "reptiledb": rdb}, cache={}, http=FakeGbif())
        return dict(con.sql("SELECT key, common FROM english").fetchall())

    e = english(("Reptiles",))
    assert e["G1"] == "Hus Bird"                               # iNaturalist's, capitalised as the pictures' are
    assert e["K1"] == "Common aus"                             # the pictures table's stays
    assert english(("Birds",))["G1"] == "Hus Snake"            # the specialist checklist before iNaturalist's


def test_the_photo_file_names_a_species_as_the_name_files_do(inputs, tmp_path, monkeypatch):
    """The species page and get_species take the photo file's English name first: it is the english table's, not the
    pictures table's own ("Black-headed snake" stayed on the page on 29 Nov 2026 after the name files changed)."""
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(master, "english_names", lambda rows: {k: f"Told apart {k}" for k, _, en, _ in rows if en})
    con = duckdb.connect()
    iucn_table(con)
    out = tmp_path / "o"
    master.build(con, inputs["paths"], out, {"period": "2026-10-26", "snapshot": "s", "built": "x"},
                 inputs["districts"], inputs["inputs"], cache={}, http=FakeGbif())
    pic = json.loads((out / "pic" / f"{master.shard_of('K1')}.json").read_text())
    assert pic["K1"][-1] == "Told apart K1"


def test_only_animal_names_are_told_apart():
    """Plant names on the list are often crops (Garlic, Potato, Olive), whose plain name is the usual one: only the
    animal groups take a longer name to tell a genus' species apart."""
    assert master.ANIMAL_GROUPS[0] == "Birds" and master.ANIMAL_GROUPS[-1] == "Crabs, shrimps & kin"
    assert not any(g.startswith(("Plants", "Mosses", "Lichens", "Fungi", "Algae", "Other")) for g in master.ANIMAL_GROUPS)


def test_a_name_shared_in_its_genus_takes_the_species_own_longer_name():
    """"Black-headed snake" names no one species beside "Cantor's black-headed snake" of the same genus: the species'
    own longer name that ends with it ("Duméril's Black-headed Snake") when a source gives one. A name shared with
    another genus, or with no longer name to take, stays."""
    rows = [("A", "Sibynophis subpunctatus", "Black-headed snake", ["Black-headed snake", "Duméril's Black-headed Snake"]),
            ("B", "Sibynophis sagittarius", "Cantor's black-headed snake", ["Cantor's black-headed snake"]),
            ("C", "Sibynophis collaris", "Collared Black-headed Snake", None),
            ("D", "Panthera pardus", "Leopard", ["Leopard", "Common Leopard"]),
            ("E", "Neofelis nebulosa", "Clouded Leopard", None),
            ("F", "Badis badis", "Badis", ["Badis"]),
            ("G", "Badis assamensis", "Assam Badis", None),
            ("H", "Naja naja", None, None)]
    assert master.english_names(rows) == {"A": "Duméril's Black-headed Snake", "B": "Cantor's black-headed snake",
                                           "C": "Collared Black-headed Snake", "D": "Leopard", "E": "Clouded Leopard",
                                           "F": "Badis", "G": "Assam Badis"}


@pytest.fixture
def held_build(inputs, tmp_path, monkeypatch):
    """The fixture plus Jus kus (K9): a spider known in India from one specimen, with 300 records elsewhere and none
    nearby. World data (records outside India, of them nearby) is a table; the build says which species to ask next."""
    return held(inputs, tmp_path, monkeypatch)


def held(inputs, tmp_path, monkeypatch, extra=None):
    monkeypatch.setattr(master, "ASSESSABLE_STATES", 1)
    monkeypatch.setattr(master, "CACHE", tmp_path / "cache")
    con = duckdb.connect()
    p = dict(inputs["paths"])
    p["species"] = write(con, f"""SELECT * FROM '{p["species"]}' UNION ALL SELECT 'K9', 'Jus kus', 'Animalia', 'Arthropoda',
        'Arachnida', 'Araneae', 'Araneidae', 'Jus'""", tmp_path / "species9.parquet")
    p["species_decade"] = write(con, f"""SELECT * FROM '{p["species_decade"]}' UNION ALL
        SELECT 'K9', 2020, 'PRESERVED_SPECIMEN', 1""", tmp_path / "decade9.parquet")
    p["ledger"] = write(con, f"""SELECT * FROM '{p["ledger"]}' UNION ALL SELECT 'K9', 101, 32, 2020, 2020, 1, 0""",
                        tmp_path / "ledger9.parquet")
    asked = []
    world_table = write(con, """SELECT * FROM (VALUES ('K9', 300, 0), ('K5', 100, 0), ('K3', 50, 0), ('K1', 900, 0))
                                t(key, outside, near)""", tmp_path / "world.parquet")

    iucn_table(con)
    out = tmp_path / "out"
    summary = master.build(con, p, out, {"period": "2026-12", "snapshot": "2026-12", "built": "x"}, inputs["districts"],
                           {**inputs["inputs"], "world": world_table, "world_want": asked.extend, **(extra or {})}, cache={},
                           http=FakeGbif())
    listed = {r[0] for r in duckdb.sql(f"SELECT name FROM '{out / 'master.parquet'}'").fetchall()}
    return {"summary": summary, "out": out, "asked": asked, "listed": listed}


def test_only_species_the_rule_could_hold_are_asked_about(held_build):
    """One line of evidence and two Indian records or fewer: Jus kus (one specimen), Eus fus (two DNA records). Wus vus
    is on Kew's checklist with no record from India: no record to check. Aus bus has many lines; Hus ius has three."""
    assert {"K9", "K3"} <= set(held_build["asked"])
    assert not {"K1", "G1", "K5"} & set(held_build["asked"])


def test_a_species_from_elsewhere_on_one_thin_line_is_held_back(held_build):
    """Jus kus leaves the list (status 2: a confirmed record brings it back) and keeps its page, with the label. IUCN
    marks Eus fus endemic to India: a source gives it for India, so it stays counted, with the label. Wus vus (Kew,
    no record) is not flagged."""
    assert "Jus kus" not in held_build["listed"] and {"Wus vus", "Eus fus"} <= held_build["listed"]
    sp = {}
    for f in (held_build["out"] / "sp").glob("*.json"):
        sp.update(json.loads(f.read_text()))
    code = 1 << master.CODES.index("frc")
    assert sp["K9"][3] == 2 and sp["K9"][5] & code
    assert sp["K5"][3] == 0 and not sp["K5"][5] & code
    assert sp["K3"][3] == 1 and sp["K3"][5] & code
    assert not sp["K1"][5] & code


def test_held_species_are_on_records_to_fix(held_build):
    """review/held.json: key, name, group index, still counted, Indian records, records outside India, its one line
    of evidence (obs: observations; else the label or the listing source; null: none)."""
    rows = json.loads((held_build["out"] / "review" / "held.json").read_text())["rows"]
    by = {r[1]: r for r in rows}
    assert set(by) == {"Jus kus", "Eus fus"}
    assert by["Jus kus"][0] == "K9" and by["Jus kus"][3:] == [False, 1, 300, "sp"]
    assert by["Eus fus"][3:] == [True, 2, 50, "dna"]
    assert rows[0][1] == "Jus kus"                      # held back first


def test_a_spider_on_the_araneae_of_india_checklist_stays_counted(inputs, tmp_path, monkeypatch):
    """Issue #28, point 3: the spider checklist (pipeline/spiders.py) is a listing source. Jus kus is on it, so the
    record keepers give it for India: a second line of evidence, so it is not flagged; a source like any checklist."""
    sp = tmp_path / "spiders.csv"
    sp.write_text("family,no,name,genus\nAraneidae,1,Jus kus,Jus\nAraneidae,2,Pus spider,Pus\n")
    b = held(inputs, tmp_path, monkeypatch, {"spiders": sp})
    assert "Jus kus" in b["listed"]
    rows = {r[1] for r in json.loads((b["out"] / "review" / "held.json").read_text())["rows"]}
    assert "Jus kus" not in rows and "Eus fus" in rows
    assert "Spiders" in b["summary"]["sources"]


def test_an_override_moves_the_record_count_with_the_records(tmp_path):
    """A kind-key override moves GBIF's records from India to another species: their count goes with them, or the
    evidence rule would read the receiving species as having none."""
    con = duckdb.connect()
    master.start(con)
    for t in ("ledger_dna_only", "ledger_trait", "gbif_places", "evid"):
        con.sql(f"CREATE TABLE {t} (key VARCHAR)")
    con.sql("INSERT INTO gbif_n VALUES ('OLD', 40), ('K2', 1)")
    path = tmp_path / "overrides.csv"
    path.write_text('kind,from,to_key,to_name,reason\nkey,OLD,NEW,Nus newus,an old name\n')
    master.apply_overrides(con, path)
    assert sorted(con.sql("SELECT key, sum(n) FROM gbif_n GROUP BY 1").fetchall()) == [("K2", 1), ("NEW", 40)]


def test_a_held_species_is_its_own_kind_of_change(tmp_path):
    """A species the rule holds back is 'held', not 'dropped': it can come back when a record is confirmed."""
    con = duckdb.connect()
    g0 = GROUPS[0]
    con.sql(f"""CREATE TABLE prev AS SELECT * FROM (VALUES
        ('K1', 'Aus bus', '{g0}', ['GBIF'], true, [32], ['sp']),
        ('K2', 'Bus cus', '{g0}', ['GBIF'], true, [32], ['sp']))
        t(key, name, "group", sources, observed, states_observed, labels)""")
    prev = tmp_path / "prev.parquet"
    con.sql(f"COPY prev TO '{prev}' (FORMAT parquet)")
    con.sql("""CREATE TABLE master AS SELECT * FROM (VALUES
        ('K1', 'Aus bus', 0, ['GBIF'], true, [32], 2, ['sp', 'frc'])) t(key, name, gi, sources, observed, states_observed, status, labels)""")
    ch = master.changes(con, prev, "2026-11-30", "2026-12-07", n_groups=1)
    assert sorted(ch["rows"]) == [["dropped", "K2", "Bus cus", 0, [], []], ["held", "K1", "Aus bus", 0, [], []]]
    assert ch["counts"]["held"] == 1 and ch["counts"]["dropped"] == 1


def test_a_bird_on_the_india_checklist_main_list_gets_the_birds_source(inputs, tmp_path, monkeypatch):
    """The bird checklist (pipeline/birds.py) is a listing source, from its main list only: a bird in its Appendix 1
    (in India by human assistance) or Appendix 2 (origin not known) is not given for India by it."""
    b = tmp_path / "birds.csv"
    b.write_text("list,no,order,family,name,genus,vagrant,historical\n"
                 "main,1,Passeriformes,Muscicapidae,Aus bus,Aus,False,False\n"
                 "appendix 1,1,Passeriformes,Muscicapidae,Hus ius,Hus,False,False\n")
    r = held(inputs, tmp_path, monkeypatch, {"birds": b})
    src = {n: s for n, s in duckdb.sql(f"SELECT name, sources FROM '{r['out'] / 'master.parquet'}'").fetchall()}
    assert "Birds" in src["Aus bus"] and "Birds" not in src["Hus ius"]
    assert "Birds" in r["summary"]["sources"]
