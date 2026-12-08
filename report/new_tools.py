"""How far drugs on targets backed by newer kinds of evidence have got, and whether that evidence has yet predicted
anything.

    python -m report.new_tools

Four newer kinds of evidence are proposed as better ways to choose targets: protein genetics (a cis-pQTL of the target
colocalising with a disease GWAS signal), genome-wide knockout screens in cancer cells (Project Score, and the
dependency screens behind cell_dependency), rare-variant gene-burden tests from biobank exomes, and perturbation of the
target in primary human cells (the target-literature screen). Each is read from the evidence dataset
(report.evidence_lines.build), frozen at the year before the program's first phase entry, with the evidence lines'
own dating; gene burden is the burden family of report.section3.Evidence, dated the same way. Human genetics (g3) and
drug effects in animal models of the disease (lit_animal_disease) are given beside them for comparison.

A program is one drug for one disease, counted once at its first phase entry (Phase 1, 2 or 3) in SECTION1 or LATER;
how far it has got is preclin.dev_program.highest_phase and whether the FDA approved it for the disease, read from the
dataset's approval date. Only programs the method was assessed for count in its denominator (the column is not
missing): the literature screen read only some later entries, and the cancer screens apply to oncology only.

Phase 2 advance compares Phase 2 entries in report.windows.CONFIRM (2020 to November 2022, the full four-year horizon
before the snapshot) with and without the evidence, as S4 (advanced within four years), with Wilson 95% intervals; a
comparison with fewer than MIN_EXPOSED exposed entries is reported as too few.

Writes report/output/new_tools/counts.csv (method x period x highest phase), phase2.csv and numbers.json.
"""
from __future__ import annotations

import json
import os
from datetime import date

import pandas as pd
from statsmodels.stats.proportion import proportion_confint

from report import frame
from report.evidence_lines import build
from report.section3 import Evidence
from report.windows import CONFIRM, SECTION1

OUT = os.path.join(frame.REPO, "report", "output", "new_tools")
LATER = (date(2020, 1, 1), date(2025, 12, 31))  # entries after SECTION1 through the end of tracing
MIN_EXPOSED = 20
# (key, label, evidence-dataset column); burden is added from report.section3.Evidence
METHODS = [("pqtl", "Protein genetics (cis-pQTL colocalising with a disease GWAS signal)", "pqtl"),
           ("knockout_screen", "Genome-wide knockout screens in cancer cells", "knockout_screen"),
           ("gene_burden", "Rare-variant gene-burden tests (biobank exomes)", "burden"),
           ("primary_cells", "Perturbation of the target in primary human cells", "primary_cell_perturbation"),
           ("human_genetics", "Human genetics, any (comparison)", "g3"),
           ("animal_pharmacology", "Drug improved an animal model of the disease (comparison)", "lit_animal_disease")]
PHASES = ["1", "2", "3", "approved"]


def entries(window: tuple[date, date]) -> pd.DataFrame:
    """The evidence dataset of `window` with the gene-burden count and the knockout-screen flag added."""
    d = build(window)
    burden = Evidence(frame.programs()).features(d[["program_id", "moiety_id", "phase", "entry"]])
    burden = burden[["program_id", "phase", "burden"]]
    d = d.merge(burden, on=["program_id", "phase"], how="left")
    screens = d[["crispr", "cell_dependency"]].astype(float)
    d["knockout_screen"] = (screens.fillna(0).max(axis=1) > 0).astype(float).where(screens.notna().any(axis=1))
    return d


def programs(d: pd.DataFrame, period: str) -> pd.DataFrame:
    """Each program at its first phase entry in `d`, with how far it has got."""
    first = d.sort_values(["entry", "phase"]).drop_duplicates(["moiety_id", "mondo_id"]).copy()
    highest = frame.query("SELECT program_id, highest_phase FROM preclin.dev_program")
    first = first.merge(highest, on="program_id", how="left")
    first["reached"] = first.highest_phase.astype("Int64").astype(str).where(first.approval_date.isna(), "approved")
    first["period"] = period
    return first


def counts(p: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    rows, summary = [], {}
    for key, label, col in METHODS:
        assessed = p[p[col].notna()]
        on = assessed[assessed[col].astype(float) > 0]
        for period, g in on.groupby("period"):
            summary.setdefault(key, {"label": label})[period] = {
                "assessed": int((assessed.period == period).sum()), "programs": int(len(g)),
                "drugs": int(g.moiety_id.nunique()), "targets": int(g.target.nunique()),
                "novel_programs": int(g.novel.astype(bool).sum()),
                "reached": {ph: int((g.reached == ph).sum()) for ph in PHASES},
                "approved": int((g.reached == "approved").sum()),
                "first_entry_year": int(g.entry_year.min())}
            for ph in PHASES:
                rows.append({"method": key, "period": period, "reached": ph, "programs": int((g.reached == ph).sum())})
    return pd.DataFrame(rows), summary


def phase2(later: pd.DataFrame) -> pd.DataFrame:
    """Phase 2 entries in CONFIRM with and without each method's evidence: the share advancing within four years."""
    c = later[later.phase.eq(2) & pd.to_datetime(later.entry).between(pd.Timestamp(CONFIRM[0]), pd.Timestamp(CONFIRM[1]))]
    rows = []
    for key, _, col in METHODS:
        a = c[c[col].notna()]
        for has, g in ((True, a[a[col].astype(float) > 0]), (False, a[a[col].astype(float) <= 0])):
            k, n = int(g.s4.sum()), int(len(g))
            lo, hi = proportion_confint(k, n, method="wilson") if n else (float("nan"), float("nan"))
            rows.append({"method": key, "has_evidence": has, "entries": n, "advanced": k,
                         "share": k / n if n else float("nan"), "lo": lo, "hi": hi})
    t = pd.DataFrame(rows)
    exposed = t[t.has_evidence].set_index("method").entries
    t["too_few"] = t.method.map(exposed < MIN_EXPOSED)
    return t


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    early, later = entries(SECTION1), entries(LATER)
    p = pd.concat([programs(early, "2008-2019"), programs(later, "2020-2025")], ignore_index=True)
    table, summary = counts(p)
    table.to_csv(os.path.join(OUT, "counts.csv"), index=False)
    p2 = phase2(later)
    p2.to_csv(os.path.join(OUT, "phase2.csv"), index=False)
    json.dump({"methods": summary, "phase2": p2.to_dict(orient="records")}, open(os.path.join(OUT, "numbers.json"), "w"),
              indent=1, default=float)
    print(json.dumps(summary, indent=1))
    print(p2.to_string())


if __name__ == "__main__":
    main()
