"""How novel the settings of genetically supported programs are, and how much trial effort each kind of program gets.

    python -m report.genetic_effort

Cohort: the US-developed industry phase entries of 2008-2019 (report.evidence_lines.build, us()) on a human target
whose genetic evidence for the disease is known (has_target_disease). Genetic support is g3, human genetic evidence
for the disease dated by the year before entry.

Novelty of an entry's setting, each as of its entry date, with the disease taken as the program's MONDO term, its
subtypes and every term at least CLOSE similar (report.section3.Neighbourhood):
- no_approved_drug: no FDA-approved program (report.section1.approval_dates) on the disease before entry, so no
  regulator has yet accepted an endpoint, a disease stage or a trial design for it;
- few_prior_trials: fewer than FEW_TRIALS industry Phase 2 or 3 trials of other entities on the disease started
  before entry, the experience of sites, investigators and endpoints the program can draw on;
- new_modality: fewer than FEW_APPROVALS entities of the program's modality FDA-approved before entry;
- first_in_class: no FDA-approved entity on any of the drug's primary targets before entry (precedent 0);
- inherited: the disease's class (preclin.disease_class) is an inherited (Mendelian or chromosomal) one.

Effort of an entry: its program's own industry trials in the entry's phase (report.section1.own_trials), each
trial's enrolment split equally among the programs it is attached to. patients is the enrolment; patient_years
multiplies each trial's enrolment by its length, start to primary completion (to completion when that is missing),
capped at MAX_TRIAL_YEARS, an upper bound on time on drug that ranks trials as their cost does. Effort is counted in
Phases 2 and 3 only: a Phase 1 trial is mostly a healthy-volunteer or basket study of the drug, not of one program.

Writes report/output/genetic_effort/: entries.csv (every cohort entry with its genetics, novelty and effort),
novelty.csv (share of supported and unsupported entries in each novel setting by phase, with the risk ratio adjusted
for area and period), effort.csv (Phase 2 and 3 effort per entry and supported entries' share of all effort, with the
adjusted ratio of mean effort, then also adjusted for the novel settings), novelty_cost.csv (effort per entry inside
and outside each novel setting), within.csv (approval with and without genetic support among Phase 2 entries inside
and outside each novel setting), per_approval.csv (Phase 2 and 3 effort per approved program by genetic support) and
numbers.json.
"""
from __future__ import annotations

import json
import os

import numpy as np
import pandas as pd
import statsmodels.api as sm

from report import frame
from report.evidence_lines import build, us
from report.section1 import approval_dates, own_trials
from report.section3 import CLOSE, COVARS, coef, design, jsonable, neighbourhood

OUT = os.path.join(frame.REPO, "report", "output", "genetic_effort")
FEW_TRIALS = 5  # industry Phase 2/3 trials on the disease before entry below which it is a new setting for trials
FEW_APPROVALS = 5  # FDA-approved entities of a modality before entry below which the modality is new
N_BOOT = 1000
SEED = 20261210
MAX_TRIAL_YEARS = 10.0  # a trial's length is capped here: longer registered spans are extension or follow-up periods
INHERITED = ("monogenic", "mendelian_heterogeneous", "mendelian_gene_unknown", "chromosomal")
NOVELTY = ("no_approved_drug", "few_prior_trials", "new_modality", "first_in_class", "inherited")
EFFORT = ("trials", "patients", "patient_years")
# Effort models leave out modality and novelty of the target, which are among the settings compared
EFFORT_COVARS = ("bio_area", "era")


def enrolment() -> pd.DataFrame:
    return frame.query("SELECT nct_id, enrollment FROM preclin.ctgov_study")


def effort(progs: pd.DataFrame, trials: pd.DataFrame, enrol: pd.DataFrame) -> pd.DataFrame:
    """Per (program_id, phase): own industry trials, patients and patient-years, each trial split among its programs."""
    t = trials[own_trials(progs, trials) & trials.industry].drop_duplicates(["program_id", "nct_id", "phase"])
    t = t.merge(enrol, on="nct_id", how="left")
    share = 1.0 / t.groupby("nct_id").program_id.transform("nunique")
    end = pd.to_datetime(t.primary_completion_date).fillna(pd.to_datetime(t.completion_date))
    years = ((end - pd.to_datetime(t.start_date)).dt.days / 365.25).clip(lower=0, upper=MAX_TRIAL_YEARS)
    t = t.assign(trials=share, patients=t.enrollment.fillna(0) * share,
                 patient_years=(t.enrollment * years).fillna(0) * share)
    return t.groupby(["program_id", "phase"])[list(EFFORT)].sum().reset_index()


def disease_terms(d: pd.DataFrame) -> dict[str, frozenset]:
    nb = neighbourhood()
    return {m: nb.terms(m, CLOSE) for m in d.mondo_id.dropna().unique()}


def dated(keyed: pd.DataFrame, key: str, date: str, cols: tuple[str, ...] = ()) -> dict:
    """Per value of `key`: its rows' `date` and `cols`, as arrays."""
    k = keyed.dropna(subset=[key, date])
    return {v: (pd.to_datetime(g[date]).values, *(g[c].values for c in cols)) for v, g in k.groupby(key)}


def novelty(d: pd.DataFrame, progs: pd.DataFrame, trials: pd.DataFrame) -> pd.DataFrame:
    """The NOVELTY columns of each entry of d."""
    p = progs.set_index("program_id")
    appr = approval_dates(p, p.approved.eq("yes")).rename("approved_on").reset_index()
    appr = appr.assign(mondo_id=appr.program_id.map(p.mondo_id), moiety_id=appr.program_id.map(p.moiety_id))
    approvals = dated(appr, "mondo_id", "approved_on", ("moiety_id",))

    t = trials[trials.industry & trials.phase.isin([2, 3]) & own_trials(progs, trials)]
    t = t.assign(mondo_id=t.program_id.map(p.mondo_id), moiety_id=t.program_id.map(p.moiety_id))
    t = t.drop_duplicates(["nct_id", "mondo_id"])
    disease_trials = dated(t, "mondo_id", "start_date", ("moiety_id", "nct_id"))

    first = p.groupby("moiety_id").agg(modality=("modality", "first"), on=("moiety_first_fda_approval", "first"))
    modality_approvals = dated(first.reset_index(), "modality", "on")

    terms = disease_terms(d)
    classes = frame.query("SELECT mondo_id, class FROM preclin.disease_class").set_index("mondo_id")["class"]
    rows = []
    for r in d.itertuples():
        entry = np.datetime64(pd.Timestamp(r.entry))
        near = terms.get(r.mondo_id, frozenset())
        approved_before = any(((on < entry) & (m != r.moiety_id)).any()
                              for on, m in (approvals[x] for x in near if x in approvals))
        prior = {n for on, m, nct in (disease_trials[x] for x in near if x in disease_trials)
                 for n in nct[(on < entry) & (m != r.moiety_id)]}
        mod = modality_approvals.get(r.modality)
        rows.append({"no_approved_drug": float(not approved_before), "prior_trials": len(prior),
                     "few_prior_trials": float(len(prior) < FEW_TRIALS),
                     "modality_approvals": int((mod[0] < entry).sum()) if mod else 0,
                     "first_in_class": float(r.precedent == 0) if pd.notna(r.precedent) else np.nan,
                     "disease_class": classes.get(r.mondo_id)})
    n = pd.DataFrame(rows, index=d.index)
    n["new_modality"] = (n.modality_approvals < FEW_APPROVALS).astype(float)
    n["inherited"] = n.disease_class.isin(INHERITED).astype(float).where(n.disease_class.notna())
    return n


def cohort(entries: pd.DataFrame | None = None) -> pd.DataFrame:
    """The cohort with its novelty and effort, from the evidence dataset (built when not given)."""
    progs, trials = frame.programs(), frame.program_trials()
    d = us(build() if entries is None else entries)
    d = d[d.has_target_disease].reset_index(drop=True)
    d = d.join(novelty(d, progs, trials))
    d = d.merge(effort(progs, trials, enrolment()), on=["program_id", "phase"], how="left")
    d[list(EFFORT)] = d[list(EFFORT)].fillna(0)
    d["genetic"] = d.g3.gt(0).astype(float)
    d["approved"] = d.approval_date.notna().astype(float)
    return d


def wilson(k: float, n: float) -> tuple[float, float]:
    if n == 0:
        return np.nan, np.nan
    z, p = 1.96, k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return c - h, c + h


def fit(y: pd.Series, d: pd.DataFrame, exposure: list[str], covars: tuple[str, ...]):
    """Poisson GLM with errors clustered by primary-target set: a risk ratio for 0/1 outcomes, a ratio of means for
    effort."""
    return sm.GLM(y.astype(float), design(d, exposure, covars), family=sm.families.Poisson()).fit(
        cov_type="cluster", cov_kwds={"groups": pd.factorize(d.target, sort=True)[0]})


def novelty_table(d: pd.DataFrame) -> pd.DataFrame:
    """Per phase (and Phase 2-3 pooled) and novel setting: share of supported and of unsupported entries in it, and
    the risk ratio of being in it for supported entries, adjusted for area and period."""
    out = []
    for phase, g in [("1", d[d.phase.eq(1)]), ("2", d[d.phase.eq(2)]), ("3", d[d.phase.eq(3)]),
                     ("2-3", d[d.phase.isin([2, 3])])]:
        for col in NOVELTY:
            h = g[g[col].notna()]
            row = {"phase": phase, "setting": col}
            for lab, s in (("supported", h[h.genetic.eq(1)]), ("unsupported", h[h.genetic.eq(0)])):
                k, n = s[col].sum(), len(s)
                lo, hi = wilson(k, n)
                row |= {f"{lab}_n": int(n), f"{lab}_k": int(k), f"{lab}_share": k / n if n else np.nan,
                        f"{lab}_lo": lo, f"{lab}_hi": hi}
            covars = EFFORT_COVARS + (("phase",) if phase == "2-3" else ())
            row |= coef(fit(h[col], h, ["genetic"], covars), "genetic")
            out.append(row)
    return pd.DataFrame(out)


def effort_table(d: pd.DataFrame) -> pd.DataFrame:
    """Per phase: entries, mean and median effort per entry and share of all effort, supported against unsupported,
    and the ratio of mean effort adjusted for area and period, then also for the novel settings."""
    out = []
    for phase in (2, 3):
        g = d[d.phase.eq(phase)]
        for m in EFFORT:
            row = {"phase": phase, "measure": m, "entries": int(len(g)),
                   "supported_entry_share": float(g.genetic.mean()),
                   "supported_effort_share": float(g.loc[g.genetic.eq(1), m].sum() / g[m].sum())}
            for lab, s in (("supported", g[g.genetic.eq(1)]), ("unsupported", g[g.genetic.eq(0)])):
                row |= {f"{lab}_mean": float(s[m].mean()), f"{lab}_median": float(s[m].median())}
            row |= {f"adj_{k}": v for k, v in coef(fit(g[m], g, ["genetic"], EFFORT_COVARS), "genetic", "ratio").items()}
            h = g.dropna(subset=list(NOVELTY))
            row |= {f"adj_novel_{k}": v for k, v in
                    coef(fit(h[m], h, ["genetic", *NOVELTY], EFFORT_COVARS), "genetic", "ratio").items()}
            out.append(row)
    return pd.DataFrame(out)


def novelty_cost(d: pd.DataFrame) -> pd.DataFrame:
    """Per phase and novel setting: mean effort per entry in it and outside it, and the adjusted ratio."""
    out = []
    for phase in (2, 3):
        g = d[d.phase.eq(phase)]
        for col in NOVELTY:
            h = g[g[col].notna()]
            for m in ("patients", "patient_years"):
                out.append({"phase": phase, "setting": col, "measure": m,
                            "in_mean": float(h.loc[h[col].eq(1), m].mean()),
                            "out_mean": float(h.loc[h[col].eq(0), m].mean()),
                            **coef(fit(h[m], h, [col], EFFORT_COVARS), col, "ratio")})
    return pd.DataFrame(out)


def within(d: pd.DataFrame) -> pd.DataFrame:
    """Phase 2 entries: approval with and without genetic support, inside and outside each novel setting, and the
    adjusted risk ratio of approval for genetic support there."""
    g = d[d.phase.eq(2)]
    out = []
    for col in NOVELTY:
        for val in (1.0, 0.0):
            h = g[g[col].eq(val)]
            out.append({"setting": col, "in_setting": bool(val), "entries": int(len(h)),
                        "supported": int(h.genetic.sum()),
                        "approved_supported": float(h.loc[h.genetic.eq(1), "approved"].mean()),
                        "approved_unsupported": float(h.loc[h.genetic.eq(0), "approved"].mean()),
                        **coef(fit(h.approved, h, ["genetic"], COVARS), "genetic")})
    return pd.DataFrame(out)


def per_approval(d: pd.DataFrame, draws: int = N_BOOT) -> pd.DataFrame:
    """Phase 2 and 3 effort of the programs that entered Phase 2 or 3, summed by genetic support at their first such
    entry, per approved program; the ratio of supported to unsupported with a 95% interval from resampling target
    sets."""
    e = d[d.phase.isin([2, 3])]
    first = e.sort_values(["program_id", "phase"]).drop_duplicates("program_id").set_index("program_id")
    tot = e.groupby("program_id")[list(EFFORT)].sum().join(first[["genetic", "approved", "target"]])
    by_target = tot.groupby(["target", "genetic"])[[*EFFORT, "approved"]].sum().reset_index()

    def per(t: pd.DataFrame) -> pd.DataFrame:
        s = t.groupby("genetic")[[*EFFORT, "approved"]].sum()
        return s[list(EFFORT)].div(s.approved, axis=0)

    point = per(by_target)
    rng = np.random.default_rng(SEED)
    targets = by_target.target.unique()
    groups = dict(iter(by_target.groupby("target")))
    ratios = np.array([(lambda r: (r.loc[1.0] / r.loc[0.0]).values)(per(pd.concat(
        [groups[t] for t in rng.choice(targets, len(targets))]))) for _ in range(draws)])
    out = []
    for i, m in enumerate(EFFORT):
        out.append({"measure": m, "supported_programs": int(tot.genetic.eq(1).sum()),
                    "unsupported_programs": int(tot.genetic.eq(0).sum()),
                    "supported_approved": int(tot.loc[tot.genetic.eq(1), "approved"].sum()),
                    "unsupported_approved": int(tot.loc[tot.genetic.eq(0), "approved"].sum()),
                    "supported_per_approval": float(point.at[1.0, m]),
                    "unsupported_per_approval": float(point.at[0.0, m]),
                    "ratio": float(point.at[1.0, m] / point.at[0.0, m]),
                    "lo": float(np.quantile(ratios[:, i], 0.025)), "hi": float(np.quantile(ratios[:, i], 0.975))})
    return pd.DataFrame(out)


def main(d: pd.DataFrame | None = None) -> None:
    """Every table from the cohort (built when not given)."""
    os.makedirs(OUT, exist_ok=True)
    d = cohort() if d is None else d
    keep = ["program_id", "moiety_id", "mondo_id", "phase", "entry_date", "entry_year", "era", "bio_area", "modality",
            "target", "genetic", "approved", "prior_trials", "modality_approvals", "disease_class", *NOVELTY, *EFFORT]
    d[keep].to_csv(os.path.join(OUT, "entries.csv"), index=False)
    novelty_table(d).to_csv(os.path.join(OUT, "novelty.csv"), index=False)
    effort_table(d).to_csv(os.path.join(OUT, "effort.csv"), index=False)
    novelty_cost(d).to_csv(os.path.join(OUT, "novelty_cost.csv"), index=False)
    within(d).to_csv(os.path.join(OUT, "within.csv"), index=False)
    per_approval(d).to_csv(os.path.join(OUT, "per_approval.csv"), index=False)
    n = {"entries": int(len(d)), "programs": int(d.program_id.nunique()),
         "by_phase": {int(k): int(v) for k, v in d.phase.value_counts().sort_index().items()},
         "supported_share": float(d.genetic.mean()),
         "few_trials": FEW_TRIALS, "few_approvals": FEW_APPROVALS, "max_trial_years": MAX_TRIAL_YEARS}
    with open(os.path.join(OUT, "numbers.json"), "w") as f:
        json.dump(jsonable(n), f, indent=1)


if __name__ == "__main__":
    main()
