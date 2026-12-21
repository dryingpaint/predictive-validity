import numpy as np
import pandas as pd
import pytest

from benchmark import score as scoring


@pytest.fixture
def release(tmp_path, monkeypatch):
    """Forty pairs on twenty genes, half advanced, written as a release's dev split."""
    ids = [f"G{i // 2}|M{i}" for i in range(40)]
    pd.DataFrame({"pair_id": ids, "ensembl_id": [i.split("|")[0] for i in ids]}).to_csv(tmp_path / "pairs.csv",
                                                                                     index=False)
    pd.DataFrame({"pair_id": ids, "advanced": [float(i % 2) for i in range(40)], "approved": np.nan,
                  "not_causal": [float(1 - i % 2) for i in range(40)]}).to_csv(tmp_path / "labels_dev.csv",
                                                                                index=False)
    monkeypatch.setattr(scoring, "RELEASE", str(tmp_path))
    return ids


def test_a_submission_that_ranks_every_success_first_scores_auroc_one(release):
    sub = pd.DataFrame({"pair_id": release, "score": [i % 2 for i in range(40)]})
    r = scoring.score(sub, "dev")
    assert r["advanced"]["auroc"] == 1.0 and r["advanced"]["flagged"] == 20
    assert r["advanced"]["rate_flagged"] == 1.0 and r["advanced"]["rate_rest"] == 0.0
    # not_causal is a failure: the same scores rank it perfectly too, in reverse
    assert r["not_causal"]["auroc"] == 1.0
    assert "approved" not in r  # no labelled pair


def test_a_constant_score_flags_no_pair(release):
    r = scoring.score(pd.DataFrame({"pair_id": release, "score": 0.0}), "dev")["advanced"]
    assert r["flagged"] == 0 and r["auroc"] == 0.5 and np.isnan(r["rr"])


def test_pairs_a_submission_leaves_out_lower_its_coverage_not_its_score(release):
    sub = pd.DataFrame({"pair_id": release[:20], "score": [i % 2 for i in range(20)]})
    r = scoring.score(sub, "dev")["advanced"]
    assert r["n"] == 20 and r["coverage"] == 0.5 and r["auroc"] == 1.0
