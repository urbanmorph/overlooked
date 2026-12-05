"""Records outside India per species, and the evidence rule that holds a species back (issue #28)."""

import json

import duckdb
import pytest

from pipeline import world


class Resp:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise OSError(f"HTTP {self.status_code}")


class FakeGbif:
    """Country facets per taxon key; 'BAD' fails every time."""

    def __init__(self, countries):
        self.countries, self.asked = countries, []

    def get(self, url, params=None, **kw):
        p = dict(params)
        self.asked.append(p["taxonKey"])
        if p["taxonKey"] == "BAD":
            return Resp({}, 503)
        counts = [{"name": c, "count": n} for c, n in self.countries.get(p["taxonKey"], {}).items()]
        return Resp({"count": sum(c["count"] for c in counts), "facets": [{"field": "COUNTRY", "counts": counts}]})


def test_outside_and_near_leave_india_out():
    assert world.outside({"IN": 40, "FR": 30, "BD": 2, "US": 1}) == (33, 2)
    assert world.outside({}) == (0, 0)


@pytest.mark.parametrize("lines,india,out,near,listed,held", [
    (1, 2, 20, 0, False, True),     # one thin line, a wide range elsewhere, none nearby
    (1, 0, 20, 0, False, True),     # observations only, none counted by GBIF
    (1, 1, 20, 0, True, True),      # a checklist and one record from it (master.py keeps it counted, with the label)
    (1, 0, 500, 0, True, False),    # a checklist entry and no record: no record to check
    (0, 0, 500, 0, False, False),   # no line of evidence: a name that waits, not a record to check
    (2, 1, 500, 0, False, False),   # two lines of evidence
    (1, 3, 500, 0, False, False),   # three Indian records
    (1, 1, 19, 0, False, False),    # too few records elsewhere to say
    (1, 1, 500, 1, False, False),   # a record in a neighbouring country
])
def test_the_rule(lines, india, out, near, listed, held):
    row = f"SELECT {lines} AS lines, {india} AS india, {out} AS outside, {near} AS near, {listed} AS listed_by"
    assert duckdb.sql(f"SELECT {world.RULE} FROM ({row})").fetchall() == [(held,)]


def test_refresh_asks_once_and_writes_the_table(tmp_path):
    http = FakeGbif({"K1": {"US": 30, "IN": 1}, "K2": {"BD": 3, "DE": 40}})
    path = world.refresh(http, None, ["K1", "K2"], cache=tmp_path, today="2026-12-05")
    rows = sorted(duckdb.sql(f"SELECT key, outside, near FROM '{path}'").fetchall())
    assert rows == [("K1", 30, 0), ("K2", 43, 3)]
    world.refresh(http, None, ["K1", "K2"], cache=tmp_path, today="2026-12-20")
    assert http.asked == ["K1", "K2"]          # a second run in the same half year asks nothing


def test_the_build_says_which_species_the_next_run_asks(tmp_path):
    """A run asks the species the last build wanted (world.want), and its table has every species known."""
    http = FakeGbif({"K1": {"US": 30}, "K2": {"FR": 25}})
    world.refresh(http, None, ["K1"], cache=tmp_path, today="2026-12-05")
    world.want(None, ["K3", "K2", "K3"], cache=tmp_path)            # the build's order: the ones that matter first
    path = world.refresh(http, None, cache=tmp_path, today="2026-12-06")
    assert http.asked == ["K1", "K3", "K2"]
    assert sorted(k for (k,) in duckdb.sql(f"SELECT key FROM '{path}'").fetchall()) == ["K1", "K2", "K3"]   # K3: none


def test_an_old_answer_is_asked_again(tmp_path):
    http = FakeGbif({"K1": {"US": 30}})
    world.refresh(http, None, ["K1"], cache=tmp_path, today="2026-01-01")
    world.refresh(http, None, ["K1"], cache=tmp_path, today="2026-12-05")
    assert http.asked == ["K1", "K1"]


def test_a_failure_is_not_kept_and_the_rest_go_on(tmp_path):
    http = FakeGbif({"K1": {"US": 30}})
    path = world.refresh(http, None, ["BAD", "K1"], cache=tmp_path, today="2026-12-05", tries=1)
    assert [k for (k,) in duckdb.sql(f"SELECT key FROM '{path}'").fetchall()] == ["K1"]
    assert "BAD" not in json.loads((tmp_path / "world.json").read_text())["keys"]


def test_a_failure_in_the_run_asks_no_more(tmp_path, monkeypatch):
    """An error (or a stop) mid-run leaves the queued requests unasked and keeps the answers so far."""
    class Slow(FakeGbif):
        def get(self, url, params=None, **kw):
            import time
            time.sleep(0.05)
            return super().get(url, params, **kw)
    http = Slow({k: {"US": 30} for k in ("K1", "K2", "K3", "K4", "K5", "K6")})
    calls = []

    def boom():
        calls.append(1)
        if len(calls) == 2:
            raise KeyboardInterrupt
    monkeypatch.setattr(world.Store, "maybe_save", lambda self: boom())
    with pytest.raises(KeyboardInterrupt):
        world.refresh(http, None, ["K1", "K2", "K3", "K4", "K5", "K6"], cache=tmp_path, today="2026-12-05", workers=1)
    assert len(http.asked) <= 3                       # the one running when it stopped, at most
    assert len(json.loads((tmp_path / "world.json").read_text())["keys"]) == 2


def test_the_deadline_stops_and_keeps_what_it_has(tmp_path, monkeypatch):
    http = FakeGbif({"K1": {"US": 30}, "K2": {"US": 30}})
    monkeypatch.setattr(world.time, "monotonic", lambda: 100 if http.asked else 0)   # the time passes with the first answer
    path = world.refresh(http, None, ["K1", "K2"], cache=tmp_path, today="2026-12-05", deadline=50, workers=1)
    assert http.asked == ["K1"]
    assert [k for (k,) in duckdb.sql(f"SELECT key FROM '{path}'").fetchall()] == ["K1"]
