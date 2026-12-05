"""Every disease in MONDO by how far drugs have got with it, whether it has a defined genetic cause, whether one target
or several look needed, and which kinds of drug are tried for diseases with and without a genetic cause.

    python -m report.disease_landscape     # after python -m report.single_target and pipeline.disease_genetics

Unit: a human MONDO disease term (every current term under MONDO:0000001, "disease or disorder", outside its
non-human animal branch, NON_HUMAN_ROOT). Parents and their subtypes are both terms, so a count is of terms, not of
distinct clinical diseases; grouping terms (genetics grouping) are categories and are counted apart.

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

Genetics (GENETICS), the first that applies:
- cancer_or_infection: a cancer or infectious disease (MONDO roots, or disease area), whose causes are somatic or a
  pathogen, left out of the genetic question;
- the class pipeline.disease_genetics classify gave it: monogenic (one gene causes essentially every case),
  mendelian_heterogeneous (Mendelian, one gene per family, different genes in different families),
  mendelian_gene_unknown (Mendelian, no causal gene identified), complex_with_monogenic_forms (mostly not
  single-gene, with rare monogenic forms), complex (no recognised monogenic form), acquired (a non-germline cause) or
  grouping (a category of several diseases);
- without a validated decision: monogenic when MONDO asserts its causal gene (preclin.mondo_causal_gene), else
  unclassified.
genetic: a defined genetic cause, monogenic or mendelian_heterogeneous.

Drug kinds, per program on a classified term (programs.csv): its modality grouped (MODALITY_GROUP) and what its drug
does to its primary targets (MECHANISMS): replaces the missing product (action replacement), lowers or raises a
target, another mechanism, or no human target.

Targets, for judged terms (TARGETS): one_target (solved by one drug); several_drugs (solved only by stacking);
several_targets (unsolved, and patients who failed one drug do worse on a second: each patient seems to need more than
one target); different_patients (unsolved, and a second-pathway drug keeps most of its effect in patients who failed
the first: different patients need different single targets); cant_tell (unsolved, with at least two approved
pathways, and the crossover and combination evidence cannot tell, or there is none); one_pathway (unsolved, with at
most one approved pathway: there is no second pathway to switch to, so the question cannot be asked).

Writes report/output/disease_landscape/: terms.csv (one row per term), counts.csv, programs.csv, drug_kinds.csv
(programs and approvals by genetics and modality group or mechanism), genetic_drugs.csv (each disease with a defined
genetic cause and a drug program: its programs, approvals and modality groups) and numbers.json.
"""
from __future__ import annotations

import json
import os

import pandas as pd

from pipeline import llm
from pipeline.disease_genetics import APART_AREAS, APART_ROOTS, NON_HUMAN_ROOT, TASK
from report import frame
from report.section3 import DECREASE, INCREASE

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
                             AND a.term_id = t.term_id AND a.ancestor_id = 'MONDO:0000001')
                 AND NOT EXISTS (SELECT 1 FROM preclin.ontology_ancestor a WHERE a.ontology = 'MONDO'
                                 AND a.term_id = t.term_id AND a.ancestor_id = %s)"""
GENETICS = ["monogenic", "mendelian_heterogeneous", "mendelian_gene_unknown", "complex_with_monogenic_forms", "complex",
            "acquired", "grouping", "unclassified", "cancer_or_infection"]
DEFINED = ("monogenic", "mendelian_heterogeneous")
CAUSAL_SQL = "SELECT DISTINCT mondo_id FROM preclin.mondo_causal_gene"
APART_SQL = """SELECT DISTINCT term_id AS mondo_id FROM preclin.ontology_ancestor
               WHERE ontology = 'MONDO' AND ancestor_id = ANY(%s)
               UNION SELECT mondo_id FROM preclin.mondo_bio_area WHERE bio_area = ANY(%s)"""
DRUGS_SQL = """SELECT p.program_id, p.mondo_id, p.moiety_id, m.modality, a.approved = 'yes' AS approved
               FROM preclin.dev_program p JOIN preclin.moiety m USING (moiety_id)
               LEFT JOIN preclin.dev_program_approval a USING (program_id) WHERE p.mondo_id IS NOT NULL"""
ACTIONS_SQL = "SELECT DISTINCT moiety_id, action FROM preclin.moiety_target WHERE is_primary"
MODALITY_GROUP = {"small_molecule": "small molecule", "monoclonal_antibody": "antibody",
                  "multispecific_antibody": "antibody", "antibody_drug_conjugate": "antibody",
                  "protein": "protein or peptide", "peptide": "protein or peptide", "gene_therapy": "gene therapy",
                  "antisense_oligonucleotide": "oligonucleotide or mRNA", "sirna_rnai": "oligonucleotide or mRNA",
                  "other_oligonucleotide": "oligonucleotide or mRNA", "mrna": "oligonucleotide or mRNA",
                  "car_t": "cell therapy", "other_cell_therapy": "cell therapy"}
MECHANISMS = ["replaces the missing product", "lowers a target", "raises a target", "other mechanism",
              "no human target"]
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


def genetics(t: pd.DataFrame) -> pd.Series:
    """GENETICS of each term (t: mondo_id, tried)."""
    apart = set(frame.query(APART_SQL, (list(APART_ROOTS), list(APART_AREAS))).mondo_id)
    d = llm.latest_decisions(TASK.name, TASK.prompt_version)
    classes = {k: o["class"] for k, o in zip(d.key, d.parsed_output)}
    causal = set(frame.query(CAUSAL_SQL).mondo_id)
    return pd.Series(["cancer_or_infection" if m in apart else classes[m] if m in classes else
                      "monogenic" if m in causal else "unclassified" for m in t.mondo_id], index=t.index)


def mechanism(actions: set[str]) -> str:
    """MECHANISMS of a drug from the actions on its primary targets."""
    if "replacement" in actions:
        return "replaces the missing product"
    if actions & DECREASE:
        return "lowers a target"
    if actions & INCREASE:
        return "raises a target"
    return "other mechanism" if actions else "no human target"


def drugs(t: pd.DataFrame) -> pd.DataFrame:
    """One row per program on a term of t: genetics, modality group, mechanism and whether approved."""
    p = frame.query(DRUGS_SQL)
    p = p[p.mondo_id.isin(t.mondo_id)]
    acts = frame.query(ACTIONS_SQL).groupby("moiety_id").action.apply(set)
    return p.assign(genetics=p.mondo_id.map(t.set_index("mondo_id").genetics),
                    modality_group=p.modality.map(MODALITY_GROUP).fillna("other"),
                    mechanism=[mechanism(acts.get(m, set())) for m in p.moiety_id],
                    approved=p.approved.fillna(False).astype(bool))


def terms() -> pd.DataFrame:
    """One row per MONDO disease term: label, genetics, genetic, tried, approved, the judged outcome of its
    single-drug disease, status and targets."""
    t = frame.query(TERMS_SQL, (NON_HUMAN_ROOT,))
    progs = frame.query(PROGRAMS_SQL).set_index("mondo_id").approved
    t["tried"] = t.mondo_id.isin(progs.index)
    t["genetics"] = genetics(t)
    t["genetic"] = t.genetics.isin(DEFINED)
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
    p = drugs(t)
    p.to_csv(os.path.join(OUT, "programs.csv"), index=False)
    kinds = pd.concat([p.groupby(["genetics", by]).agg(programs=("program_id", "size"), approved=("approved", "sum"))
                       .reset_index().rename(columns={by: "kind"}).assign(by=by)
                       for by in ("modality_group", "mechanism")])
    kinds.to_csv(os.path.join(OUT, "drug_kinds.csv"), index=False)
    gen = p[p.genetics.isin(DEFINED)].groupby("mondo_id").agg(
        programs=("program_id", "size"), approved_programs=("approved", "sum"),
        modality_groups=("modality_group", lambda s: "; ".join(sorted(set(s))))).reset_index()
    gen = gen.merge(t[["mondo_id", "label", "genetics", "status"]], on="mondo_id").sort_values("programs",
                                                                                               ascending=False)
    gen.to_csv(os.path.join(OUT, "genetic_drugs.csv"), index=False)
    judged = t[t.status.isin(STATUSES[:3])]
    n = {"terms": len(t), "genetic": int(t.genetic.sum()),
         "genetics": {g: {s: int((t.genetics.eq(g) & t.status.eq(s)).sum()) for s in STATUSES}
                      for g in GENETICS},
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
