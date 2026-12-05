"""AI suggestions for the records of species the evidence rule holds back (issue #28; pipeline/world.py).

For each species the master list holds back (review/held.json, not counted) whose one line of evidence from India is
observations: up to PER_SPECIES of its Indian iNaturalist observations with an open-licence photo, and for each, the
names the shortlist models give first (BioCLIP 2.5 + the corpus v0 classifier, saved by weights.py), with every held
species left out of the candidates: so the names are Indian species that the photo may show instead. A list of
names in order, never scores (docs/shortlist_data.md). A suggestion is not an identification: a person decides on
iNaturalist, and nothing is posted.

Writes data/shortlist/<run>/held.json {"model", "species": {key: [[observation id, [names]]]}} and sets "held" (the
number of species) in that run's latest.json; publish_live.py uploads it with the run.

Caches (data/corpus_v0/held/): search.json (each species' observations, kept SEARCH_DAYS days; saved every few
minutes and on exit), feats.npz (BioCLIP features per photo). Photos go to data/corpus_v0/photos/ (photos.get). A
second run with the same inputs asks nothing and writes the same file.

Run: data/model_check/.venv/bin/python -u experiments/corpus_v0/held.py <run> [<held.json path or URL>]
(default: review/held.json of the published master list)
"""

import json
import re
import sys
from datetime import date

import numpy as np
from lib import (
    DATA,
    ROOT,
    Checkpoint,
    atomic_savez,
    atomic_write_json,
    log,
    read_json,
    ua,
)
from logic import compact

HERE = DATA / "held"
PER_SPECIES = 5
SEARCH_DAYS = 30
OPEN = ("cc0", "cc-by", "cc-by-nc")
_PHOTO = re.compile(r"^https://inaturalist-open-data\.s3\.amazonaws\.com/photos/(\d+)/\w+\.(\w+)")
MODEL_NAME = "BioCLIP 2.5 + corpus v0 classifier"
SITE_DATA = "https://yellide.com/data/"


def corpus_group(name, by_species):
    """The shortlist group of a species: its own, else the commonest of its genus' candidates; None if neither."""
    if name in by_species:
        return by_species[name]
    genus = name.split()[0] + " "
    groups = [g for s, g in by_species.items() if s.startswith(genus)]
    return max(set(groups), key=groups.count) if groups else None


def wanted(rows):
    """(key, name) of the held-back species (not counted) known from India only by observations."""
    return [(r[0], r[1]) for r in rows if not r[3] and r[6] == "obs"]


def open_photos(results):
    """[observation id, photo id, medium URL] for the first photo of each observation, when it has an open licence and
    is in the open-data bucket."""
    out = []
    for o in results:
        ph = (o.get("photos") or [{}])[0]
        m = _PHOTO.match(ph.get("url") or "")
        if m and (ph.get("license_code") or "") in OPEN:
            out.append([o["id"], int(m.group(1)), f"https://inaturalist-open-data.s3.amazonaws.com/photos/{m.group(1)}/medium.{m.group(2)}"])
    return out


def stale(entry, today):
    return entry is None or (date.fromisoformat(today) - date.fromisoformat(entry["at"])).days > SEARCH_DAYS


def suggestions(p, cand, k=3):
    """The k names with the highest probability per row, in order (names only)."""
    return [[cand[i] for i in np.argsort(-row, kind="stable")[:k]] for row in p]


def held_rows(src):
    if src.startswith("http"):
        import requests

        r = requests.get(src, headers={"User-Agent": ua()}, timeout=120)
        r.raise_for_status()
        return r.json()["rows"]
    return json.loads(open(src).read())["rows"]


def published_held():
    import requests

    base = requests.get(SITE_DATA + "layers/master/latest.json", headers={"User-Agent": ua()}, timeout=60).json()["base"]
    return SITE_DATA + base + "review/held.json"


def search(species, today):
    """Each species' observations (open_photos rows), from the cache or iNaturalist (inat.search: spaced, capped)."""
    import inat

    path = HERE / "search.json"
    cache = read_json(path, {})
    ck = Checkpoint(lambda: atomic_write_json(path, cache))
    try:
        todo = [(k, n) for k, n in species if stale(cache.get(k), today)]
        log(f"held: {len(species) - len(todo)} species searched before, {len(todo)} to search")
        for i, (key, name) in enumerate(todo, 1):
            js = inat.search({"taxon_name": name, "place_id": 6681, "photos": "true", "photo_license": ",".join(OPEN),
                              "per_page": PER_SPECIES, "order_by": "id", "order": "asc"})
            cache[key] = {"at": today, "name": name, "obs": open_photos(js.get("results", []))}
            ck.tick()
            if i % 50 == 0:
                log(f"  held: {i}/{len(todo)} searched")
    finally:
        ck.final()
    return {k: cache[k]["obs"] for k, _ in species if k in cache}


def photos(obs):
    """Download the photos not on disk yet (photos.get, 8 at a time); returns {photo id: path} of those present."""
    from concurrent.futures import ThreadPoolExecutor

    import requests
    from photos import get, photo_path

    want = {pid: url for rows in obs.values() for _, pid, url in rows}
    todo = [(pid, url) for pid, url in want.items() if not photo_path(pid, url).exists()]
    if todo:
        with requests.Session() as http, ThreadPoolExecutor(8) as ex:
            http.headers["User-Agent"] = ua()
            failed = [e for _, e in ex.map(lambda a: get(http, *a), todo) if e]
        log(f"held: {len(todo) - len(failed)} photos downloaded, {len(failed)} failed")
    return {pid: photo_path(pid, url) for pid, url in want.items() if photo_path(pid, url).exists()}


def features(paths):
    """BioCLIP 2.5 features per photo id, from feats.npz or the model (cache saved after each batch)."""
    import torch
    from embed import build
    from PIL import Image

    path = HERE / "feats.npz"
    have = {}
    if path.exists():
        z = np.load(path)
        have = dict(zip(z["photo_id"].tolist(), z["feats"]))
    todo = [p for p in paths if p not in have]
    if todo:
        dev = "mps" if torch.backends.mps.is_available() else "cpu"
        pre, fwd = build("bioclip-2.5", dev)
        save = lambda: atomic_savez(path, photo_id=np.array(list(have), np.int64), feats=np.stack(list(have.values())))
        ck = Checkpoint(save)
        try:
            with torch.no_grad():
                for i in range(0, len(todo), 32):
                    chunk = todo[i:i + 32]
                    x = torch.stack([pre(Image.open(paths[p]).convert("RGB")) for p in chunk]).to(dev)
                    have.update(zip(chunk, fwd(x)[0].float().cpu().numpy()))
                    ck.tick()
        finally:
            ck.final()
        log(f"held: {len(todo)} photos embedded")
    return {p: have[p] for p in paths}


def main():
    from candidates import candidates
    from weights import group_probs, load_models
    from zeroshot import Scorer

    from pipeline.shortlist import slug

    run = sys.argv[1]
    out = ROOT / "data" / "shortlist" / run
    latest_path = out / "latest.json"
    if not latest_path.exists():
        raise SystemExit(f"no run {run} in data/shortlist/")
    HERE.mkdir(parents=True, exist_ok=True)
    rows = held_rows(sys.argv[2] if len(sys.argv) > 2 else published_held())
    leave = {r[1] for r in rows if not r[3]}
    species = wanted(rows)
    obs = search(species, date.today().isoformat())
    paths = photos(obs)
    feats = features(paths)
    cand_all = candidates()
    by_species = dict(zip(cand_all.species, cand_all.group))
    name = {k: n for k, n in species}
    result, groups = {}, {}
    for key, rs in obs.items():
        g = corpus_group(name[key], by_species)
        rs = [r for r in rs if r[1] in feats]
        if g and rs and (DATA / "weights" / f"{slug(g)}.npz").exists():
            groups.setdefault(g, []).append((key, rs))
    for g, items in sorted(groups.items()):
        models, cand = load_models(DATA / "weights" / f"{slug(g)}.npz")
        flat = [(key, oid, pid) for key, rs in items for oid, pid, _ in rs]
        F = np.stack([feats[pid] for _, _, pid in flat])
        zs = np.log(np.clip(Scorer("bioclip-2.5-filled", {"feats": F}, np.arange(len(F))).probs(np.arange(len(F)), cand), 1e-30, None))
        names = suggestions(group_probs(models, zs, F, cand, leave_out=leave), cand)
        for (key, oid, _), ns in zip(flat, names):
            result.setdefault(key, []).append([oid, ns])
    doc = {"model": MODEL_NAME, "species": {k: sorted(v) for k, v in sorted(result.items())}}
    (out / "held.json").write_text(compact(doc))
    latest = json.loads(latest_path.read_text())
    latest["held"] = len(result)
    latest_path.write_text(compact(latest))
    log(f"held: suggestions for {sum(len(v) for v in result.values())} observations of {len(result)} species "
        f"({len(species)} held species known only from observations); {len(paths)} photos")


if __name__ == "__main__":
    main()
