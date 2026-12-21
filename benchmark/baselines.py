"""Baseline submissions to the target-selection benchmark and their leaderboard.

    python -m benchmark.baselines

Each baseline scores every pair from evidence dated before the year of its first_entry, as the report's evidence
chart freezes it:
- one line per evidence family of report.section3.evidence_index for the pair's disease neighbourhood (Lin >= 0.8):
  GWAS, gene burden, Mendelian, somatic, mouse genetics (IMPC or MGI), expression, CRISPR screens, Reactome; human
  genetics pooled, and at its strong tier;
- a drug on the gene already approved for another disease (pipeline.target_origin.approval_fact related or
  unrelated);
- one line per kind of target literature (preclin.target_literature_evidence), scored only on the pairs the
  literature search covered (preclin.target_literature_search), records of other agents than the pair's own drugs;
- evidence_count, the number of families and kinds known; rule, a three-tier rule from the report's findings
  (TIERS: human or tumour genetics; mouse genetics or protein in patients' tissue; any other evidence; none);
  logistic, a logistic regression on every line, fit on dev's advanced outcome; random.

Writes the submissions to benchmark/submissions/<name>.csv, and benchmark/output/leaderboard.csv scoring every
submission there (benchmark.llm_baseline's too).
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from benchmark.release import OUT as RELEASE, OUTCOMES
from benchmark.score import SEED, score
from pipeline.target_origin import approval_fact
from report import frame
from report.section3 import ABSENT, CLOSE, Evidence, TIERS, evidence_index

SUBMISSIONS = os.path.join(frame.REPO, "benchmark", "submissions")
OUTPUT = os.path.join(frame.REPO, "benchmark", "output")
FAMILIES = ("gwas", "burden", "mendelian", "somatic", "impc", "mgi", "expression", "crispr", "reactome")
HUMAN = ("gwas", "burden", "mendelian")
STRONG = ("gwas", "mendelian")
LIT_KINDS = ("human_cell_perturbation", "cell_line_perturbation", "diseased_tissue_protein", "animal_model_pharmacology",
             "mouse_genetic_disease_model", "observational_biomarker", "clinical_observation")
LIT_SQL = """SELECT ensembl_id, mondo_id, kind, coalesce(first_year_other_agent, first_year) AS first_year,
                    program_drug_only
             FROM preclin.target_literature_evidence"""
SEARCHED_SQL = "SELECT DISTINCT ensembl_id, mondo_id FROM preclin.target_literature_search"


def features(p: pd.DataFrame) -> pd.DataFrame:
    """One row per pair: 0/1 per family (any tier, and strong for STRONG), approved_other_disease, and 0/1 per
    literature kind (empty where the pair was never searched), each as known before the year of first_entry."""
    idx, _ = evidence_index()
    ev = Evidence(frame.programs())
    any_i, strong_i = TIERS.index("any"), TIERS.index("strong")
    rows = []
    for g, m, first in zip(p.ensembl_id, p.mondo_id, pd.to_datetime(p.first_entry)):
        close = ev.nb.terms(m, CLOSE)
        r = {}
        for fam in FAMILIES:
            terms = [ys for t, ys in idx.get(g, {}).get(fam, {}).items() if t in close]
            r[fam] = float(min((ys[any_i] for ys in terms), default=ABSENT) < first.year)
            if fam in STRONG:
                r[f"{fam}_strong"] = float(min((ys[strong_i] for ys in terms), default=ABSENT) < first.year)
        r["approved_other_disease"] = float(approval_fact(ev, g, m, first) in ("related", "unrelated"))
        rows.append(r)
    f = pd.DataFrame(rows, index=p.index)
    lit = frame.query(LIT_SQL)
    lit = lit[~lit.program_drug_only.fillna(False).astype(bool)]
    first_year = lit.groupby(["ensembl_id", "mondo_id", "kind"]).first_year.min()
    searched = set(map(tuple, frame.query(SEARCHED_SQL).to_numpy()))
    year = pd.to_datetime(p.first_entry).dt.year
    for k in LIT_KINDS:
        f[f"lit_{k}"] = [float(first_year.get((g, m, k), ABSENT) < y) if (g, m) in searched else np.nan
                         for g, m, y in zip(p.ensembl_id, p.mondo_id, year)]
    return f


def submissions(p: pd.DataFrame, f: pd.DataFrame) -> dict[str, pd.Series]:
    human = f[list(HUMAN)].max(axis=1)
    mouse = f[["impc", "mgi"]].max(axis=1)
    lit = f[[f"lit_{k}" for k in LIT_KINDS]]
    subs = {"human_genetics": human, "human_genetics_strong": f[[f"{x}_strong" for x in STRONG] + ["burden"]].max(axis=1),
            **{fam: f[fam] for fam in FAMILIES if fam not in ("impc", "mgi")}, "mouse_genetics": mouse,
            "approved_other_disease": f.approved_other_disease,
            **{f"lit_{k}": f[f"lit_{k}"] for k in LIT_KINDS}}
    known = pd.concat([f[list(FAMILIES)], lit.fillna(0)], axis=1)
    subs["evidence_count"] = known.sum(axis=1)
    top = pd.concat([human, f.somatic], axis=1).max(axis=1)
    middle = pd.concat([mouse, f.lit_diseased_tissue_protein.fillna(0)], axis=1).max(axis=1)
    subs["rule"] = np.select([top > 0, middle > 0, known.sum(axis=1) > 0], [3.0, 2.0, 1.0], 0.0)
    subs["rule"] = pd.Series(subs["rule"], index=p.index)
    X = pd.concat([known, lit.notna().any(axis=1).astype(float).rename("searched"), f.approved_other_disease], axis=1)
    lab = pd.read_csv(os.path.join(RELEASE, "labels_dev.csv")).set_index("pair_id").advanced
    y = p.pair_id.map(lab)
    fit = p.split.eq("dev") & y.notna()
    model = LogisticRegression(max_iter=2000, C=1.0).fit(X[fit], y[fit].astype(int))
    subs["logistic"] = pd.Series(model.predict_proba(X)[:, 1], index=p.index)
    subs["random"] = pd.Series(np.random.default_rng(SEED).random(len(p)), index=p.index)
    return subs


def leaderboard(names: list[str]) -> pd.DataFrame:
    rows = []
    for name in names:
        sub = pd.read_csv(os.path.join(SUBMISSIONS, f"{name}.csv"))
        for split in ("dev", "test"):
            for outcome, r in score(sub, split).items():
                rows.append({"submission": name, "split": split, "outcome": outcome, **r})
    return pd.DataFrame(rows)


def main() -> None:
    os.makedirs(SUBMISSIONS, exist_ok=True)
    os.makedirs(OUTPUT, exist_ok=True)
    p = pd.read_csv(os.path.join(RELEASE, "pairs.csv"))
    f = features(p)
    subs = submissions(p, f)
    for name, s in subs.items():
        pd.DataFrame({"pair_id": p.pair_id, "score": s}).dropna().to_csv(os.path.join(SUBMISSIONS, f"{name}.csv"),
                                                                        index=False)
    board = leaderboard(sorted(f[:-4] for f in os.listdir(SUBMISSIONS) if f.endswith(".csv")))
    board.to_csv(os.path.join(OUTPUT, "leaderboard.csv"), index=False)
    show = board[board.outcome.isin(OUTCOMES)].pivot_table(index="submission", columns=["split", "outcome"],
                                                           values="auroc")
    print(show.round(3).sort_values(("test", "advanced"), ascending=False).to_string())


if __name__ == "__main__":
    main()
