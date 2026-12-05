"""Saved classifiers score exactly as the ones evaluate.py trains (issue #28: a weekly run on new photos).
Run: data/model_check/.venv/bin/python -m pytest experiments/corpus_v0/test_weights.py -q -p no:cacheprovider
"""

import numpy as np
import pytest
from evaluate import Classifier
from weights import group_probs, load_models, save_models


def data(seed=0, n=60, d=8, k=3):
    r = np.random.default_rng(seed)
    y = np.arange(n) % k
    x = r.normal(size=(n, d)).astype(np.float32) + y[:, None]
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    return x, y, np.array([f"Genus sp{i}" for i in range(k)], dtype=object)


@pytest.mark.parametrize("kind,wd", [("lr", 1e-3), ("knn", None)])
def test_saved_classifier_scores_as_before(tmp_path, kind, wd):
    x, y, classes = data()
    clf = Classifier(kind, x, y, classes, wd)
    clf.temp = 1.7
    cand = ["Other one", *classes, "Other two"]
    models = {"t_zs": 1.3, "clf": clf, "w": 0.25, "best": "combined"}
    q = data(seed=1, n=10)[0]
    zs = np.log(np.full((len(q), len(cand)), 1 / len(cand)))
    save_models(tmp_path / "g.npz", models, cand)
    back, cand2 = load_models(tmp_path / "g.npz")
    assert cand2 == cand
    assert back["best"] == "combined" and back["w"] == 0.25 and back["t_zs"] == pytest.approx(1.3)
    np.testing.assert_allclose(back["clf"].probs(q), clf.probs(q), rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(group_probs(back, zs, q, cand), group_probs(models, zs, q, cand), rtol=1e-5, atol=1e-6)


def test_zero_shot_only_group(tmp_path):
    cand = ["A a", "A b"]
    models = {"t_zs": 2.0, "clf": None, "w": None, "best": "zero-shot"}
    zs = np.log(np.array([[0.9, 0.1]]))
    save_models(tmp_path / "z.npz", models, cand)
    back, _ = load_models(tmp_path / "z.npz")
    p = group_probs(back, zs, np.zeros((1, 4), np.float32), cand)
    np.testing.assert_allclose(p, group_probs(models, zs, np.zeros((1, 4), np.float32), cand))
    assert p[0, 0] > p[0, 1]


def test_left_out_candidates_get_no_score(tmp_path):
    """The weekly run leaves out flagged species: they must not be suggested, and the rest still sum to 1."""
    x, y, classes = data()
    clf = Classifier("lr", x, y, classes, 1e-3)
    cand = list(classes)
    models = {"t_zs": 1.0, "clf": clf, "w": 0.5, "best": "combined"}
    q = data(seed=2, n=5)[0]
    zs = np.log(np.full((len(q), len(cand)), 1 / len(cand)))
    p = group_probs(models, zs, q, cand, leave_out={classes[0]})
    assert np.all(p[:, 0] == 0)
    np.testing.assert_allclose(p.sum(axis=1), 1)
    assert not np.isnan(group_probs(models, zs, q, cand, leave_out=set(classes))).any()   # nothing left: zeros
