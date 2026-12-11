"""The target-selection benchmark release: which target-disease hypotheses, tested in the clinic, turned out right.

    python -m benchmark.release

Unit. A target-disease pair of preclin.target_disease (a human primary target gene of a drug and a disease a program
of that drug acts on), as of its first industry Phase 2 or 3 entry (first_entry): the moment a sponsor bets on the
hypothesis. Pairs already validated at entry (a drug on the gene FDA-approved for the disease, Lin >= 0.8, before
first_entry) are left out: their question was answered before the bet.

Splits, by first_entry (SPLITS): dev 2008-2019, the years the report was built on; test 2020-2022, scored once per
method; prospective 2023 on, whose outcomes do not exist yet.

Outcomes (labels_<split>.csv; empty where the follow-up has not elapsed by the snapshot):
- advanced: a pair first entered at Phase 2 reached Phase 3, or an approval, within ADVANCE_YEARS of first_entry
  (any drug on the gene, for the disease);
- approved: a drug on the gene was FDA-approved for the disease (Lin >= 0.8) within APPROVAL_YEARS of first_entry
  (pipeline.target_origin.approval_fact, the evidence chart's approval index);
- not_causal: a drug on the gene engaged it and failed for efficacy because the target was not causal for the disease
  (report.engaged_modes), for pairs first entered in the years the stops are traced (dev).

Every label is derived from public registries and FDA records, so test labels are hidden from no one: a method is
scored on test once, and only prospective pairs are truly unseen.

Writes benchmark/release/<VERSION>/: pairs.csv, labels_dev.csv, labels_test.csv, manifest.json.
"""
from __future__ import annotations

import json
import os
from datetime import date

import pandas as pd

from pipeline import llm
from pipeline.target_history import targets
from pipeline.target_origin import approval_fact
from report import frame
from report.engaged_modes import engaged_modes
from report.section1 import phase_rows
from report.section3 import Evidence

VERSION = "v1"
OUT = os.path.join(frame.REPO, "benchmark", "release", VERSION)
EARLY = date(1990, 1, 1)
SPLITS = {"dev": (date(2008, 1, 1), date(2019, 12, 31)), "test": (date(2020, 1, 1), date(2022, 12, 31)),
          "prospective": (date(2023, 1, 1), None)}
LABELLED = ("dev", "test")
ADVANCE_YEARS = 4
APPROVAL_YEARS = 8
OUTCOMES = ("advanced", "approved", "not_causal")
PAIRS_SQL = """SELECT h.ensembl_id, h.symbol, h.mondo_id, o.label AS disease, h.first_entry, a.bio_area
               FROM preclin.target_disease h
               JOIN preclin.ontology_term o ON o.ontology = 'MONDO' AND o.term_id = h.mondo_id
               LEFT JOIN preclin.mondo_bio_area a ON a.mondo_id = h.mondo_id
               WHERE h.current AND NOT h.validated_at_entry AND h.first_entry >= %s"""
ACTING_SQL = "SELECT moiety_id, mondo_id FROM preclin.program_role WHERE role = 'acts_on_disease'"


def split_of(first: pd.Timestamp) -> str:
    return next(s for s, (lo, hi) in SPLITS.items() if first.date() >= lo and (hi is None or first.date() <= hi))


def pair_entries() -> pd.DataFrame:
    """Every Phase 2 or 3 entry (entered, not skipped) of a program whose drug acts on its disease, crossed with the
    drug's primary target genes: ensembl_id, mondo_id, moiety_id, phase, entry."""
    snap = frame.snapshot()
    progs = frame.programs()
    rows = phase_rows(progs, frame.program_trials(), snap, window=(EARLY, snap))
    rows = rows[rows.phase.isin([2, 3]) & ~rows.credited][["program_id", "phase", "entry"]]
    rows = rows.merge(progs[["program_id", "moiety_id", "mondo_id"]].dropna(), on="program_id")
    rows = rows.merge(frame.query(ACTING_SQL), on=["moiety_id", "mondo_id"])
    t = targets()[["moiety_id", "ens"]].drop_duplicates().rename(columns={"ens": "ensembl_id"})
    return rows.merge(t, on="moiety_id").assign(entry=lambda d: pd.to_datetime(d.entry))


def pairs() -> pd.DataFrame:
    """The benchmark's pairs with first_phase and split."""
    p = frame.query(PAIRS_SQL, (SPLITS["dev"][0],)).assign(first_entry=lambda d: pd.to_datetime(d.first_entry))
    e = pair_entries()
    first = e.sort_values(["entry", "phase"]).drop_duplicates(["ensembl_id", "mondo_id"])
    p = p.merge(first[["ensembl_id", "mondo_id", "phase"]].rename(columns={"phase": "first_phase"}),
                on=["ensembl_id", "mondo_id"], how="left")
    p["pair_id"] = p.ensembl_id + "|" + p.mondo_id
    p["split"] = p.first_entry.map(split_of)
    p["bio_area"] = p.bio_area.fillna("unmapped")
    return p[["pair_id", "ensembl_id", "symbol", "mondo_id", "disease", "bio_area", "first_entry", "first_phase",
              "split"]].sort_values("pair_id").reset_index(drop=True)


def labels(p: pd.DataFrame, snap: date) -> pd.DataFrame:
    """OUTCOMES per pair (1, 0, or empty where the follow-up has not elapsed or the outcome does not apply)."""
    ev = Evidence(frame.programs())
    e = pair_entries()
    ph3 = e[e.phase.eq(3)].groupby(["ensembl_id", "mondo_id"]).entry.min()
    end = pd.Timestamp(snap)
    out = p[["pair_id", "ensembl_id", "mondo_id", "first_entry", "first_phase", "split"]].copy()
    adv_by = out.first_entry + pd.DateOffset(years=ADVANCE_YEARS)
    app_by = out.first_entry + pd.DateOffset(years=APPROVAL_YEARS)
    first_ph3 = pd.Series([ph3.get((g, m), pd.NaT) for g, m in zip(out.ensembl_id, out.mondo_id)], index=out.index)
    approved_at = lambda by: pd.Series([approval_fact(ev, g, m, w) == "close"  # noqa: E731
                                        for g, m, w in zip(out.ensembl_id, out.mondo_id, by)], index=out.index)
    advanced = (first_ph3 <= adv_by) | approved_at(adv_by)
    out["advanced"] = advanced.astype(float).where(out.first_phase.eq(2) & (adv_by <= end))
    out["approved"] = approved_at(app_by).astype(float).where(app_by <= end)
    h = engaged_modes()
    stops = h[["moiety_id", "mondo_id", "mode"]].merge(
        targets()[["moiety_id", "ens"]].drop_duplicates().rename(columns={"ens": "ensembl_id"}), on="moiety_id")
    not_causal = set(zip(stops.loc[stops["mode"].eq("not_causal"), "ensembl_id"],
                         stops.loc[stops["mode"].eq("not_causal"), "mondo_id"]))
    out["not_causal"] = pd.Series([float((g, m) in not_causal) for g, m in zip(out.ensembl_id, out.mondo_id)],
                                  index=out.index).where(out.split.eq("dev"))
    return out[["pair_id", "split", *OUTCOMES]]


def sha(path: str) -> str:
    return llm.sha256_file(path)


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    snap = frame.snapshot()
    p = pairs()
    lab = labels(p, snap)
    files = {"pairs.csv": p.assign(first_entry=p.first_entry.dt.date)}
    for s in LABELLED:
        files[f"labels_{s}.csv"] = lab[lab.split.eq(s)].drop(columns="split")
    for name, df in files.items():
        df.to_csv(os.path.join(OUT, name), index=False)
    manifest = {"version": VERSION, "snapshot": str(snap), "code_commit": llm.git_commit(),
                "splits": {s: [str(lo), str(hi) if hi else None] for s, (lo, hi) in SPLITS.items()},
                "advance_years": ADVANCE_YEARS, "approval_years": APPROVAL_YEARS,
                "pairs": p.split.value_counts().to_dict(),
                "labels": {s: {o: {"labelled": int(lab.loc[lab.split.eq(s), o].notna().sum()),
                                   "positive": int(lab.loc[lab.split.eq(s), o].sum())} for o in OUTCOMES}
                           for s in LABELLED},
                "sha256": {name: sha(os.path.join(OUT, name)) for name in files}}
    with open(os.path.join(OUT, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1)
    print(json.dumps({k: manifest[k] for k in ("pairs", "labels")}, indent=1))


if __name__ == "__main__":
    main()
