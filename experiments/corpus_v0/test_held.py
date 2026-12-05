"""AI suggestions for the records of species the evidence rule holds back (issue #28).
Run: data/model_check/.venv/bin/python -m pytest experiments/corpus_v0/test_held.py -q -p no:cacheprovider
"""

import numpy as np
from held import corpus_group, open_photos, stale, suggestions, wanted


def test_the_group_from_the_candidates_or_the_genus():
    by_species = {"Hersilia caudata": "Spiders & kin", "Hersilia savignyi": "Spiders & kin", "Aus bus": "Birds"}
    assert corpus_group("Hersilia caudata", by_species) == "Spiders & kin"
    assert corpus_group("Hersilia newus", by_species) == "Spiders & kin"     # its genus
    assert corpus_group("Zus zus", by_species) is None


def test_only_held_species_known_from_observations_are_asked():
    rows = [["K1", "Aus bus", 0, False, 2, 300, "obs"], ["K2", "Bus cus", 0, False, 1, 90, "sp"],
            ["K3", "Cus dus", 0, True, 1, 40, "obs"]]
    assert wanted(rows) == [("K1", "Aus bus")]


def test_open_licence_photos_from_the_open_data_bucket_only():
    res = [{"id": 1, "photos": [{"id": 11, "url": "https://inaturalist-open-data.s3.amazonaws.com/photos/11/square.jpg",
                                 "license_code": "cc-by"}]},
           {"id": 2, "photos": [{"id": 22, "url": "https://static.inaturalist.org/photos/22/square.jpg",
                                 "license_code": None}]},
           {"id": 3, "photos": []}]
    assert open_photos(res) == [[1, 11, "https://inaturalist-open-data.s3.amazonaws.com/photos/11/medium.jpg"]]


def test_a_search_is_kept_thirty_days():
    assert not stale({"at": "2026-12-01"}, "2026-12-20")
    assert stale({"at": "2026-10-01"}, "2026-12-20") and stale(None, "2026-12-20")


def test_names_in_order_never_scores():
    p = np.array([[0.1, 0.6, 0.3, 0.0]])
    assert suggestions(p, ["A a", "B b", "C c", "D d"], k=3) == [["B b", "C c", "A a"]]


def test_the_run_uploads_its_held_suggestions_before_latest(tmp_path, monkeypatch):
    import json

    import publish_live

    run = tmp_path / "data" / "shortlist" / "r1"
    (run / "g").mkdir(parents=True)
    (run / "g" / "birds.json").write_text("{}")
    (run / "held.json").write_text("{}")
    (run / "latest.json").write_text(json.dumps({"run": "r1", "groups": [{"key": "birds"}], "held": 3}))
    monkeypatch.setattr(publish_live, "ROOT", tmp_path)
    plan = publish_live.files("r1")
    keys = [k for _, k in plan]
    assert [publish_live.immutable(k) for k in keys] == [True, False, False]   # held.json may change the same day
    assert keys == ["layers/shortlist/r1/g/birds.json", "layers/shortlist/r1/held.json", "layers/shortlist/latest.json"]
