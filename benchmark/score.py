"""Score a submission to the target-selection benchmark (benchmark.release).

    python -m benchmark.score <submission.csv> [--split dev|test]

A submission is a CSV with pair_id and score, one row per pair it scores: a higher score says the hypothesis that the
target drives the disease is more likely right, using only what was known before the pair's first_entry. An optional
rationale column holds the method's reasons in plain language; scoring ignores it.

For each outcome of the split (benchmark.release.OUTCOMES; not_causal is a failure, so its signs are reversed):
- auroc: how often a pair that met the outcome outscores one that did not, among the pairs the submission scores, with a
  95% interval from resampling genes (pairs on one gene are not independent);
- flagged: the pairs the submission puts in its top group (the top-scoring value when it gives two, else its top
  FLAG_SHARE), their outcome rate against the other scored pairs', and that risk ratio with its interval; for a failure
  outcome the top group is the lowest-scoring, so a risk ratio above 1 means the method foresaw the failure;
- coverage: the share of the split's labelled pairs the submission scores.
"""
from __future__ import annotations

import argparse
import json
import os

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from benchmark.release import OUT as RELEASE, OUTCOMES

FLAG_SHARE = 0.2
BOOT = 500
SEED = 20261203
FAILURES = ("not_causal",)


def load(split: str) -> pd.DataFrame:
    p = pd.read_csv(os.path.join(RELEASE, "pairs.csv"))
    return p.merge(pd.read_csv(os.path.join(RELEASE, f"labels_{split}.csv")), on="pair_id")


def flagged(score: pd.Series) -> pd.Series:
    """The submission's top group: its top-scoring value when it gives two values, none when it gives one."""
    if score.nunique() == 1:
        return pd.Series(False, index=score.index)
    if score.nunique() == 2:
        return score.eq(score.max())
    return score.rank(pct=True, method="average") > 1 - FLAG_SHARE


def metrics(y: np.ndarray, s: np.ndarray, f: np.ndarray) -> dict:
    out = {"auroc": float(roc_auc_score(y, s)) if 0 < y.sum() < len(y) else np.nan}
    a, b = y[f].mean() if f.any() else np.nan, y[~f].mean() if (~f).any() else np.nan
    out |= {"rate_flagged": float(a), "rate_rest": float(b), "rr": float(a / b) if b else np.nan}
    return out


def score(sub: pd.DataFrame, split: str, rng: np.random.Generator | None = None) -> dict:
    """Per outcome: n, coverage, events, flagged, auroc and rr with gene-resampled 95% intervals."""
    rng = rng or np.random.default_rng(SEED)
    d = load(split).merge(sub[["pair_id", "score"]].dropna(), on="pair_id", how="left")
    res = {}
    for o in OUTCOMES:
        lab = d[d[o].notna()]
        if lab.empty:
            continue
        x = lab[lab.score.notna()]
        if x.empty or x[o].nunique() < 2:
            res[o] = {"n": int(len(x)), "coverage": len(x) / len(lab)}
            continue
        sign = -1.0 if o in FAILURES else 1.0
        y, s = x[o].to_numpy(bool), sign * x.score.to_numpy(float)
        f = flagged(pd.Series(s)).to_numpy()
        point = metrics(y, s, f)
        genes = x.ensembl_id.to_numpy()
        groups = {g: np.flatnonzero(genes == g) for g in np.unique(genes)}
        names = list(groups)
        boot = []
        for _ in range(BOOT):
            idx = np.concatenate([groups[g] for g in rng.choice(names, len(names))])
            boot.append(metrics(y[idx], s[idx], f[idx]))
        b = pd.DataFrame(boot)
        res[o] = {"n": int(len(x)), "coverage": len(x) / len(lab), "events": int(y.sum()),
                  "flagged": int(f.sum()), **point,
                  **{f"{k}_lo": float(b[k].quantile(0.025)) for k in ("auroc", "rr")},
                  **{f"{k}_hi": float(b[k].quantile(0.975)) for k in ("auroc", "rr")}}
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("submission")
    ap.add_argument("--split", default="test", choices=["dev", "test"])
    a = ap.parse_args()
    print(json.dumps(score(pd.read_csv(a.submission), a.split), indent=1))


if __name__ == "__main__":
    main()
