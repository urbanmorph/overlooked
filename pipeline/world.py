"""Records outside India per species, for the evidence rule (issue #28): a species whose only Indian evidence is one
thin line, with many records elsewhere and none in a neighbouring country, is held back from India's counts.

- GBIF occurrence search, one request per species (Catalogue of Life keys, the master list's own: checklistKey
  COL_XR): records by country (facet country). Only the species the rule could hold are asked: each master list
  build names them (want: at most one line of evidence and INDIA_MAX Indian records or fewer), and the next run asks
  them before it builds, so the build's inputs are known before it starts. GBIF terms; counts only.
- An answer is kept MAX_AGE_DAYS days, then asked again. A failed request is not kept: the next run asks again, and
  until then the species is never held (no data, no decision).

The rule was measured on 5 Dec 2026 against the checklisted species, which a record keeper already gives for India:
on spiders, reptiles, orchids, birds and molluscs it held 505 of 4,111 unlisted species and caught 5 of 7,203
checklisted ones (about 1 in 1,400); limits from 2 to 10 Indian records and 10 to 50 records elsewhere gave 449 to
623 and 3 to 5. Of the checks tried, "none in a neighbouring country" did the work; a share of far records did not.

Cache: data/cache/world/world.json and R2 cache/world/world.json (never served), saved about every 10 minutes and
on exit, so a stopped run continues. Output: world.parquet (key, outside, near).
"""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from pipeline.gbif import COL_XR
from pipeline.store import Store
from pipeline.util import log

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "cache" / "world"
R2_DIR = "cache/world/"
SEARCH = "https://api.gbif.org/v1/occurrence/search"
# India's neighbours and the nearby lands a species of India often shares (ISO 3166 codes, as GBIF gives them).
NEAR = frozenset(["BD", "NP", "LK", "PK", "MM", "BT", "CN", "AF", "MV", "TH", "LA", "KH", "VN", "MY", "SG", "ID", "PH", "BN", "TL", "TW", "HK", "MO"])
INDIA_MAX = 2      # Indian records or fewer: thin evidence
WORLD_MIN = 20     # records outside India or more: enough to say where a species lives
MAX_AGE_DAYS = 180
TRIES = 3
WORKERS = 4


def outside(countries):
    """(records outside India, of them in a neighbouring country) from {country code: records}."""
    out = {c: n for c, n in countries.items() if c != "IN"}
    return sum(out.values()), sum(n for c, n in out.items() if c in NEAR)


# The rule, as SQL over columns lines, india, outside, near and listed_by (a listing source gives it): one line of
# evidence from India (a species with none only waits for a name), INDIA_MAX Indian records or fewer (but at least one
# for a listed species: a checklist entry alone is no record to check), WORLD_MIN records elsewhere or more, none
# nearby. A species not asked yet has no row in world.parquet, so it is never held.
CANDIDATE = f"lines = 1 AND india <= {INDIA_MAX} AND NOT (listed_by AND india = 0)"
RULE = f"{CANDIDATE} AND outside >= {WORLD_MIN} AND near = 0"


def countries(http, key, tries=TRIES):
    params = [("taxonKey", key), ("checklistKey", COL_XR), ("limit", 0), ("facet", "country"), ("facetLimit", 300)]
    for attempt in range(tries):
        try:
            r = http.get(SEARCH, params=params, timeout=120)
            r.raise_for_status()
            counts = (r.json().get("facets") or [{}])[0].get("counts", [])
            return {c["name"]: c["count"] for c in counts}
        except Exception as e:  # noqa: BLE001 - a network or GBIF failure: try again, then leave it for the next run
            if attempt + 1 == tries:
                log(f"world: {key} not read ({e})")
                return None
            time.sleep(5 * (attempt + 1))


def stale(entry, today):
    return entry is None or (date.fromisoformat(today) - date.fromisoformat(entry[2])).days > MAX_AGE_DAYS


def want(s3, keys, cache: Path = CACHE):
    """Keep the species the next run asks about (the build's choice), in the build's order: a run that stops at its
    deadline has asked the first ones."""
    cache.mkdir(parents=True, exist_ok=True)
    with Store(cache / "world.json", s3, R2_DIR + "world.json", merge=True) as st:
        st.data["want"] = list(dict.fromkeys(keys))


def refresh(http, s3, keys=None, cache: Path = CACHE, deadline=None, today=None, tries=TRIES, workers=WORKERS):
    """world.parquet with every species known: answers from the cache (local, else R2's copy). Asks the unknown and
    stale ones of keys (default: the ones the last build wanted), until the deadline (time.monotonic()). Returns the
    table's path."""
    import duckdb

    from pipeline import r2
    cache.mkdir(parents=True, exist_ok=True)
    today = today or date.today().isoformat()
    with Store(cache / "world.json", s3, R2_DIR + "world.json", merge=True) as st:
        have = st.data.setdefault("keys", {})
        keys = st.data.get("want", []) if keys is None else keys
        todo = [k for k in dict.fromkeys(keys) if stale(have.get(k), today)]
        log(f"world: {len(keys) - len(todo)} of {len(keys)} species known; {len(todo)} to ask")

        def one(k):
            if deadline is not None and time.monotonic() > deadline:
                return k, None
            return k, countries(http, k, tries)

        done = 0
        ex = ThreadPoolExecutor(workers)
        try:
            for k, c in ex.map(one, todo):
                if c is not None:
                    have[k] = [*outside(c), today]
                    done += 1
                st.maybe_save()
        finally:   # on an error or a stop, the queued requests are not sent; the store saves what it has
            ex.shutdown(wait=False, cancel_futures=True)
        log(f"world: {done} asked this run; {len(todo) - done} left for the next")
        rows = [(k, v[0], v[1]) for k, v in have.items()]
    path = cache / "world.parquet"
    con = duckdb.connect()
    con.sql("CREATE TABLE w (key VARCHAR, outside BIGINT, near BIGINT)")
    if rows:
        con.executemany("INSERT INTO w VALUES (?, ?, ?)", rows)
    con.sql(f"COPY (SELECT * FROM w ORDER BY key) TO '{path}' (FORMAT parquet)")
    if s3:
        r2.sync_file(s3, path, R2_DIR + path.name, immutable=False)
    return path
