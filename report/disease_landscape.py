"""Every disease in MONDO by how far drugs have got with it, whether it has a clean genetic cause, and whether one target
or several look needed.

    python -m report.disease_landscape     # after python -m report.single_target

Unit: a MONDO disease term (every current term under MONDO:0000001, "disease or disorder"). Parents and their
subtypes are both terms, so a count is of terms, not of distinct clinical diseases.

Status, the first that applies (STATUSES):
- solved_one_drug / solved_stacking / unsolved: the term is, or is a program disease grouped under, a disease of
  report.single_target's universe with that outcome at the 50% threshold (one drug, acting through at most three
  pathways, or several drugs together, gets at least half of patients to the goal beyond placebo or prevents at least
  half of events; unsolved: approved drugs exist and neither does);
- approved_not_judged: an FDA-approved drug for the term (preclin.dev_program_approval yes for a program on it, or a
  current FDA label indicated for it, preclin.label_indication), but no judgement: cancer and infectious disease are
  outside the single-drug analysis, and other diseases lack controlled trials that can be compared;
- tried_not_approved: a drug program on the term (preclin.dev_program: any interventional drug trial on
  ClinicalTrials.gov, any sponsor, Early Phase 1 to Phase 3), none approved;
- never_tried: no drug program on the term.

Genetic: the term is equivalent to an OMIM entry (preclin.ontology_xref), OMIM's catalogue of Mendelian conditions.

Targets, for judged terms (TARGETS): one_target (solved by one drug); several_drugs (solved only by stacking);
several_targets (unsolved, and patients who failed one drug do worse on a second: each patient seems to need more than
one target); different_patients (unsolved, and a second-pathway drug keeps most of its effect in patients who failed
the first: different patients need different single targets); cant_tell (unsolved, with at least two approved
pathways, and the crossover and combination evidence cannot tell, or there is none); one_pathway (unsolved, with at
most one approved pathway: there is no second pathway to switch to, so the question cannot be asked).

Writes report/output/disease_landscape/: terms.csv (one row per term), counts.csv and numbers.json.
"""
from __future__ import annotations

import json
import os

import pandas as pd

from report import frame

OUT = os.path.join(frame.REPO, "report", "output", "disease_landscape")
UNIVERSE = os.path.join(frame.REPO, "report", "output", "single_target", "universe.csv")
STATUSES = ["solved_one_drug", "solved_stacking", "unsolved", "approved_not_judged", "tried_not_approved",
            "never_tried"]
TARGETS = ["one_target", "several_drugs", "different_patients", "several_targets", "cant_tell", "one_pathway"]
OUTCOME_STATUS = {"solved_by_one_drug": "solved_one_drug", "solved_by_stacking": "solved_stacking",
                  "unsolved_with_drugs": "unsolved"}
TERMS_SQL = """SELECT t.term_id AS mondo_id, t.label FROM preclin.ontology_term t
               WHERE t.ontology = 'MONDO' AND NOT t.is_obsolete
                 AND EXISTS (SELECT 1 FROM preclin.ontology_ancestor a WHERE a.ontology = 'MONDO'
                             AND a.term_id = t.term_id AND a.ancestor_id = 'MONDO:0000001')"""
OMIM_SQL = """SELECT DISTINCT term_id AS mondo_id FROM preclin.ontology_xref
              WHERE ontology = 'MONDO' AND xref_id LIKE 'OMIM:%%' AND equivalent"""
PROGRAMS_SQL = """SELECT p.mondo_id, bool_or(a.approved = 'yes') AS approved FROM preclin.dev_program p
                  LEFT JOIN preclin.dev_program_approval a USING (program_id)
                  WHERE p.mondo_id IS NOT NULL GROUP BY 1"""
LABELLED_SQL = "SELECT DISTINCT mondo_id FROM preclin.label_indication"
ATLAS_SQL = "SELECT DISTINCT program_mondo_id, mondo_id AS atlas_id FROM preclin.atlas_member"


def targets(outcome: str, why: str | None) -> str | None:
    """TARGETS of a judged disease from its outcome and report.single_target's why_not_one_drug."""
    if outcome == "solved_by_one_drug":
        return "one_target"
    if outcome == "solved_by_stacking":
        return "several_drugs"
    if outcome == "unsolved_with_drugs":
        return {"different_patients": "different_patients", "several_targets": "several_targets",
                "not_assessed": "one_pathway"}.get(why, "cant_tell")
    return None


def terms() -> pd.DataFrame:
    """One row per MONDO disease term: label, genetic, tried, approved, the judged outcome of its single-drug
    disease, status and targets."""
    t = frame.query(TERMS_SQL)
    t["genetic"] = t.mondo_id.isin(set(frame.query(OMIM_SQL).mondo_id))
    progs = frame.query(PROGRAMS_SQL).set_index("mondo_id").approved
    t["tried"] = t.mondo_id.isin(progs.index)
    labelled = set(frame.query(LABELLED_SQL).mondo_id)
    t["approved"] = t.mondo_id.map(progs).fillna(False).astype(bool) | t.mondo_id.isin(labelled)
    u = pd.read_csv(UNIVERSE).dropna(subset=["outcome_50"]).set_index("mondo_id")
    judged = u[u.outcome_50.isin(OUTCOME_STATUS)]
    atlas = frame.query(ATLAS_SQL)
    unit = dict(zip(atlas.program_mondo_id, atlas.atlas_id)) | {m: m for m in judged.index}
    t["disease"] = t.mondo_id.map(unit).where(lambda s: s.isin(judged.index))
    t["outcome"] = t.disease.map(judged.outcome_50)
    t["targets"] = [targets(o, judged.why_not_one_drug.get(d)) if isinstance(o, str) else None
                    for o, d in zip(t.outcome, t.disease)]
    t["status"] = [OUTCOME_STATUS[o] if isinstance(o, str) else "approved_not_judged" if a else
                   "tried_not_approved" if tr else "never_tried"
                   for o, a, tr in zip(t.outcome, t.approved, t.tried)]
    t["tried"] = t.tried | t.status.ne("never_tried")
    return t


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    t = terms()
    t.to_csv(os.path.join(OUT, "terms.csv"), index=False)
    counts = t.groupby(["status", "targets", "genetic"], dropna=False).size().rename("terms").reset_index()
    counts.to_csv(os.path.join(OUT, "counts.csv"), index=False)
    judged = t[t.status.isin(STATUSES[:3])]
    n = {"terms": len(t), "genetic": int(t.genetic.sum()),
         "status": {s: {"terms": int(t.status.eq(s).sum()), "genetic": int((t.status.eq(s) & t.genetic).sum())}
                    for s in STATUSES},
         "tried": int(t.tried.sum()), "approved": int(t.status.isin(STATUSES[:4]).sum()),
         "judged": len(judged), "judged_diseases": int(judged.disease.nunique()),
         "targets": {k: {"terms": int(judged.targets.eq(k).sum()),
                         "genetic": int((judged.targets.eq(k) & judged.genetic).sum())} for k in TARGETS}}
    with open(os.path.join(OUT, "numbers.json"), "w") as f:
        json.dump(n, f, indent=1)
    print(json.dumps(n, indent=1))


if __name__ == "__main__":
    main()
