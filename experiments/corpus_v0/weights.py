"""A group's fitted shortlist models saved to one file and loaded again, so a weekly run can score new photos
without training (issue #28). The file holds the candidate names, the zero-shot temperature, the method chosen on
validation, the combination weight and the classifier: for logistic regression its standardisation and weights,
for nearest neighbour its corpus features. Files stay in data/corpus_v0/weights/ on this machine.
"""

import numpy as np
import torch
from evaluate import Classifier
from lib import atomic_savez
from logic import combine_probs, softmax


def _lr_logits(params):
    mu, sd, w, b = (torch.from_numpy(np.asarray(a, np.float32)) for a in params)

    def logits(q):
        with torch.no_grad():
            qs = (torch.from_numpy(np.asarray(q, np.float32)) - mu) / sd
            return (qs @ w.T + b).numpy().astype(np.float64)

    return logits


def save_models(path, models, cand):
    clf = models["clf"]
    a = {
        "cand": np.array(cand, dtype=str),
        "t_zs": np.float64(models["t_zs"]),
        "best": np.array(models["best"]),
        "w": np.float64(np.nan if models["w"] is None else models["w"]),
    }
    if clf is not None:
        a.update(kind=np.array(clf.kind), classes=np.array(clf.classes, dtype=str), temp=np.float64(clf.temp))
        if clf.kind == "lr":
            a.update(zip(("mu", "sd", "lw", "lb"), clf._f.params))
        else:
            a.update(x=np.asarray(clf._x, np.float32), y=np.asarray(clf._y, np.int32))
    atomic_savez(path, **a)


def load_models(path):
    """(models, candidate names), as evaluate.fit_group returns them."""
    z = np.load(path, allow_pickle=False)
    clf = None
    if "kind" in z:
        clf = Classifier.__new__(Classifier)
        clf.kind, clf.classes, clf.wd, clf.temp = str(z["kind"]), z["classes"].astype(object), None, float(z["temp"])
        if clf.kind == "lr":
            clf._f = _lr_logits((z["mu"], z["sd"], z["lw"], z["lb"]))
        else:
            clf._x, clf._y = z["x"], z["y"]
    w = float(z["w"])
    models = {"t_zs": float(z["t_zs"]), "clf": clf, "w": None if np.isnan(w) else w, "best": str(z["best"])}
    return models, z["cand"].tolist()


def group_probs(models, zs_logprobs, feats, cand, leave_out=()):
    """The chosen method's probabilities over cand for these photos (zero-shot log-probabilities and image
    features given). Species in leave_out get 0 and the rest are scaled to sum to 1."""
    p_zs = softmax(np.asarray(zs_logprobs) / models["t_zs"])
    clf, p = models["clf"], p_zs
    if clf is not None and models["best"] != "zero-shot":
        cidx = {s: i for i, s in enumerate(cand)}
        full = np.zeros_like(p_zs)
        full[:, [cidx[s] for s in clf.classes]] = clf.probs(feats)
        p = full if models["best"] == "classifier" else combine_probs(p_zs, full, models["w"])
    if leave_out:
        p = p.copy()
        p[:, [i for i, s in enumerate(cand) if s in leave_out]] = 0
        total = p.sum(axis=1, keepdims=True)
        p = np.divide(p, total, out=np.zeros_like(p), where=total > 0)
    return p


def main():
    """Train every group as evaluate.py does, save it, load it again, and check on T1 that the saved models score as
    the trained ones and as the October run (scores/<group>.npz). Prints sizes and scoring time.
    Run: data/model_check/.venv/bin/python -u experiments/corpus_v0/weights.py"""
    import time
    import warnings

    import pandas as pd
    from candidates import candidates
    from embed_v0 import load_all
    from evaluate import SCORES, fit_group, method_probs, zs_logprobs
    from lib import DATA, log
    from logic import in_validation
    from zeroshot import Scorer

    from pipeline.shortlist import slug

    out = DATA / "weights"
    out.mkdir(exist_ok=True)
    ids, F = load_all()
    fpos = {int(p): i for i, p in enumerate(ids)}
    cand_all = candidates()
    corpus = pd.read_parquet(DATA / "corpus.parquet")
    corpus = corpus[corpus.photo_id.isin(fpos)].copy()
    corpus["val"] = corpus.observer.map(in_validation)
    t1 = pd.read_parquet(DATA / "t1.parquet")
    t1 = t1[t1.photo_id.isin(fpos)].reset_index(drop=True)
    scorer = Scorer("bioclip-2.5-filled", {"feats": F}, np.arange(len(F)))
    total = {"n": 0, "same": 0, "oct": 0, "oct_n": 0, "right": 0}
    for group in sorted(set(cand_all.group)):
        g = t1[t1.group == group]
        if g.empty:
            continue
        cand = cand_all[cand_all.group == group].species.tolist()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            models, _ = fit_group(group, cand, corpus[corpus.group == group], F, fpos, scorer)
        path = out / f"{slug(group)}.npz"
        save_models(path, models, cand)
        back, cand2 = load_models(path)
        pos = [fpos[p] for p in g.photo_id]
        trained = method_probs(models, scorer, F, fpos, g.photo_id.tolist(), cand)[models["best"]]
        t = time.time()
        saved = group_probs(back, zs_logprobs(scorer, pos, cand2), F[pos], cand2)
        per100 = (time.time() - t) / len(g) * 100
        p_tr, cl = trained
        top_tr = [cl[i] for i in p_tr.argmax(1)]
        top_sv = [cand2[i] for i in saved.argmax(1)]
        same = sum(a == b for a, b in zip(top_tr, top_sv))
        old = np.load(SCORES / f"{slug(group)}.npz", allow_pickle=True)
        old_top = dict(zip(old["t1_obs"].tolist(), [str(old["names"][i]) for i in old["t1_probs"].argmax(1)]))
        both = [(o, s) for o, s in zip(g.obs_id, top_sv) if o in old_top]
        oct_same = sum(old_top[o] == s for o, s in both)
        right = sum(s == sp for s, sp in zip(top_sv, g.species))
        for k, v in (("n", len(g)), ("same", same), ("oct", oct_same), ("oct_n", len(both)), ("right", right)):
            total[k] += v
        log(f"{group}: {models['best']}, {path.stat().st_size / 1e6:.1f} MB; top-1 same as trained {same}/{len(g)}, "
            f"as October {oct_same}/{len(both)}; right first {100 * right / len(g):.1f}%; {per100:.2f} s per 100 photos")
    log(f"all: same as trained {total['same']}/{total['n']}, as October {total['oct']}/{total['oct_n']}, "
        f"right first {100 * total['right'] / total['n']:.1f}%; "
        f"files {sum(f.stat().st_size for f in out.glob('*.npz')) / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
