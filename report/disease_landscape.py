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
- grouping: a term MONDO marks as a disease grouping (GROUPING_SUBSETS);
- cancer: a cancer (MONDO's cancer, or disease area oncology), whose target lies in the tumour's somatic genome,
  unless MONDO places it under a Mendelian inheritance pattern or the hereditary neoplastic syndromes
  (INHERITED_ROOTS): such an inherited cancer predisposition syndrome (Lynch syndrome, multiple endocrine neoplasia
  type 2) takes the genetic rules below;
- infectious: an infectious disease (MONDO's infectious disease, or disease area infectious_disease), whose target
  lies in the pathogen's genome;
- the class pipeline.disease_genetics classify gave it: monogenic (one gene causes essentially every case),
  mendelian_heterogeneous (Mendelian, one gene per family, different genes in different families),
  mendelian_gene_unknown (Mendelian, no causal gene identified), complex_with_monogenic_forms (mostly not
  single-gene, with rare monogenic forms), complex (no recognised monogenic form), acquired (a non-germline cause) or
  grouping (a category of several diseases);
- curated sources take precedence over it (basis curated, curated_class): OMIM, the Human Phenotype Ontology and
  Orphanet (preclin.curated_disease_genetics) and MONDO's causal genes (preclin.mondo_causal_gene) decide whether a
  disease's causal gene is known, unknown, or it is a susceptibility; the model decides the rest (basis model).
genetic: a defined genetic cause, monogenic or mendelian_heterogeneous.

Drug kinds, per program on a classified term (programs.csv): its modality grouped (MODALITY_GROUP) and what its drug
acts on in its disease (TARGET_ROLES, pipeline.target_role): a target in the disease's cause, a general target, no
single target, a pathogen, or unknown. A drug recorded as acting on a pathogen or on no single target keeps that
record; the rest take the model's reading of the drug-disease pair, and a pair it has not read is unknown.

Targets, for judged terms (TARGETS): one_target (solved by one drug); several_drugs (solved only by stacking);
several_targets (unsolved, and patients who failed one drug do worse on a second: each patient seems to need more than
one target); different_patients (unsolved, and a second-pathway drug keeps most of its effect in patients who failed
the first: different patients need different single targets); cant_tell (unsolved, with at least two approved
pathways, and the crossover and combination evidence cannot tell, or there is none); one_pathway (unsolved, with at
most one approved pathway: there is no second pathway to switch to, so the question cannot be asked).

Grouping: a term MONDO marks as a disease grouping (GROUPING_SUBSETS) is a grouping whatever else is known of it.
Chromosomal: any other term under MONDO's chromosomal disorder or sex chromosome disorder of sex development
(CHROMOSOMAL_ROOTS), an aneuploidy, deletion or duplication of many genes at once, is chromosomal before any genetic
rule applies; like a Mendelian disease, it folds only into an Orphanet-level disorder.
Distinct diseases (distinct): a term that does not fold into an ancestor Orphanet places at the level of a single
disorder, or for a common class into an ancestor of its own class, so subtypes fold into the disease they belong to; its family_status is the furthest status it or any subtype of its class reached.

Writes report/output/disease_landscape/: terms.csv (one row per term), counts.csv, programs.csv, drug_kinds.csv
(programs and approvals by genetics and modality group or target role), genetic_drugs.csv (each disease with a defined
genetic cause and a drug program: its programs, approvals and modality groups) and numbers.json.
"""
from __future__ import annotations

import json
import os

import pandas as pd

from pipeline import llm, target_role
from pipeline.disease_genetics import NON_HUMAN_ROOT, TASK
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
                             AND a.term_id = t.term_id AND a.ancestor_id = 'MONDO:0000001')
                 AND NOT EXISTS (SELECT 1 FROM preclin.ontology_ancestor a WHERE a.ontology = 'MONDO'
                                 AND a.term_id = t.term_id AND a.ancestor_id = %s)"""
GENETICS = ["chromosomal", "monogenic", "mendelian_heterogeneous", "mendelian_gene_unknown",
            "complex_with_monogenic_forms", "complex", "acquired", "cancer", "infectious", "grouping", "unclassified"]
# MONDO's chromosomal disorder (aneuploidies, deletions, duplications) and sex chromosome disorder of sex development,
# which holds Turner syndrome outside the first
CHROMOSOMAL_ROOTS = ("MONDO:0019040", "MONDO:0017975")
DEFINED = ("monogenic", "mendelian_heterogeneous")
CAUSAL_SQL = "SELECT DISTINCT mondo_id FROM preclin.mondo_causal_gene"
ACQUIRED_GENOME = {"cancer": ("MONDO:0004992", "oncology"), "infectious": ("MONDO:0005550", "infectious_disease")}
APART_SQL = """SELECT DISTINCT term_id AS mondo_id FROM preclin.ontology_ancestor
               WHERE ontology = 'MONDO' AND ancestor_id = %s
               UNION SELECT mondo_id FROM preclin.mondo_bio_area WHERE bio_area = %s"""
# MONDO's autosomal dominant, autosomal recessive, X-linked and Y-linked diseases and its hereditary neoplastic
# syndromes: a cancer under any of them is an inherited predisposition syndrome
INHERITED_ROOTS = ("MONDO:0000426", "MONDO:0006025", "MONDO:0000425", "MONDO:0000428", "MONDO:0015356")
DRUGS_SQL = """SELECT p.program_id, p.mondo_id, p.moiety_id, m.modality, m.target_kind, a.approved = 'yes' AS approved
               FROM preclin.dev_program p JOIN preclin.moiety m USING (moiety_id)
               LEFT JOIN preclin.dev_program_approval a USING (program_id) WHERE p.mondo_id IS NOT NULL"""
MODALITY_GROUP = {"small_molecule": "small molecule", "monoclonal_antibody": "antibody",
                  "multispecific_antibody": "antibody", "antibody_drug_conjugate": "antibody",
                  "protein": "protein or peptide", "peptide": "protein or peptide", "gene_therapy": "gene therapy",
                  "antisense_oligonucleotide": "oligonucleotide or mRNA", "sirna_rnai": "oligonucleotide or mRNA",
                  "other_oligonucleotide": "oligonucleotide or mRNA", "mrna": "oligonucleotide or mRNA",
                  "car_t": "cell therapy", "other_cell_therapy": "cell therapy"}
TARGET_ROLES = {"disease_target": "disease target", "general_target": "general target",
                "no_single_target": "no single target", "pathogen": "pathogen", "unknown": "unknown"}
RECORDED_ROLES = ("pathogen", "no_single_target")  # moiety target kinds kept as recorded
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


CURATED_SQL = """SELECT mondo_id, status, genes FROM preclin.curated_disease_genetics
                 UNION ALL SELECT mondo_id, 'gene_known', ARRAY[symbol] FROM preclin.mondo_causal_gene"""
MENDELIAN = ("monogenic", "mendelian_heterogeneous", "mendelian_gene_unknown")


COMMON = ("complex", "complex_with_monogenic_forms", "acquired")
CHROMOSOMAL_SQL = """SELECT term_id AS mondo_id FROM preclin.ontology_ancestor
                     WHERE ontology = 'MONDO' AND ancestor_id = ANY(%s)"""
SUBSET_SQL = "SELECT mondo_id, subset FROM preclin.mondo_subset WHERE subset = ANY(%s)"
GROUPING_SUBSETS = ("disease_grouping", "ordo_group_of_disorders")  # MONDO's marks of a category of diseases
DISORDER_SUBSET = "ordo_disorder"  # Orphanet's level of a single disorder, into which its subtypes fold
DESCENDANTS_SQL = "SELECT ancestor_id AS mondo_id, term_id AS descendant FROM preclin.ontology_ancestor WHERE ontology = 'MONDO'"


def curated_class(statuses: set[str], genes: set[str], subtype_genes: set[str], model: str | None) -> str | None:
    """The class curated sources give a disease, or None where they say nothing. statuses and genes: the disease's
    own curated records (CURATED_SQL); subtype_genes: the known genes of its MONDO subtypes. A known gene, its own
    or its subtypes', makes it monogenic, or mendelian_heterogeneous with several genes, unless the model reads a
    grouping term (it stays a grouping) or a common disease (its genes are rare monogenic forms). A record of a Mendelian form with the gene unknown
    makes it mendelian_gene_unknown, unless the model reads a common or acquired disease: the record is then of a
    rare familial form, not of the disease. A susceptibility alone makes it complex unless the model reads it as
    another common or acquired class."""
    known = genes if "gene_known" in statuses else subtype_genes
    if known or "gene_known" in statuses:
        if model == "grouping":
            return "grouping"  # a category whose members have causal genes is still a category
        if model in COMMON:
            # a curated gene is a rare monogenic form of a common or acquired disease; a molecular-basis record with
            # no gene leaves the model's class
            return "complex_with_monogenic_forms" if known else model
        if len(known) <= 1:
            return "monogenic"
        return model if model == "complex_with_monogenic_forms" else "mendelian_heterogeneous"
    if "gene_unknown" in statuses:
        return model if model in COMMON + ("grouping",) else "mendelian_gene_unknown"
    if "susceptibility" in statuses:
        return model if model in COMMON else "complex"
    return None


def genetics(t: pd.DataFrame) -> pd.DataFrame:
    """GENETICS of each term (t: mondo_id) and its basis: curated where OMIM, HPO, Orphanet or MONDO's causal genes
    say anything about it or its subtypes (curated_class), else the class pipeline.disease_genetics classify gave it
    (model)."""
    acquired_genome = {c: set(frame.query(APART_SQL, args).mondo_id) for c, args in ACQUIRED_GENOME.items()}
    inherited = set(frame.query(CHROMOSOMAL_SQL, (list(INHERITED_ROOTS),)).mondo_id)
    groupings = set(frame.query(SUBSET_SQL, (list(GROUPING_SUBSETS),)).mondo_id)
    chromosomal = set(frame.query(CHROMOSOMAL_SQL, (list(CHROMOSOMAL_ROOTS),)).mondo_id)
    d = llm.latest_decisions(TASK.name, TASK.prompt_version)
    model = {k: o["class"] for k, o in zip(d.key, d.parsed_output)}
    c = frame.query(CURATED_SQL)
    statuses = c.groupby("mondo_id").status.apply(set)
    known = c[c.status.eq("gene_known")]
    genes = known.groupby("mondo_id").genes.apply(lambda g: {x for gs in g for x in gs})
    desc = frame.query(DESCENDANTS_SQL)
    desc = desc[desc.descendant.isin(genes.index)]
    subtype = desc.assign(g=desc.descendant.map(genes)).groupby("mondo_id").g.apply(
        lambda gs: set().union(*gs))
    out = []
    for m in t.mondo_id:
        if m in groupings:
            out.append(("grouping", "curated"))
            continue
        if m in acquired_genome["cancer"] and m not in inherited:
            out.append(("cancer", "curated"))
            continue
        if m in acquired_genome["infectious"]:
            out.append(("infectious", "curated"))
            continue
        if m in chromosomal:
            out.append(("chromosomal", "curated"))
            continue
        cur = curated_class(statuses.get(m, set()), genes.get(m, set()), subtype.get(m, set()), model.get(m))
        if not cur and m in inherited and m not in model:  # an inherited cancer syndrome no curated gene names
            cur = "mendelian_gene_unknown"
        out.append((cur, "curated") if cur else (model.get(m, "unclassified"), "model" if m in model else "none"))
    return pd.DataFrame(out, columns=["genetics", "basis"], index=t.index)


STATUS_RANK = {"never_tried": 0, "tried_not_approved": 1, "approved_not_judged": 2, "unsolved": 2,
               "solved_stacking": 3, "solved_one_drug": 3}
COUNTED = ("chromosomal", "monogenic", "mendelian_heterogeneous", "mendelian_gene_unknown",
           "complex_with_monogenic_forms", "complex", "acquired", "cancer", "infectious")


def distinct(t: pd.DataFrame) -> pd.DataFrame:
    """t with distinct and family_status. A term of a COUNTED class folds into each MONDO ancestor of a counted class
    that Orphanet places at the level of a single disorder (DISORDER_SUBSET), and a term of a common class (complex,
    complex with monogenic forms, acquired) into ancestors of its own class only, Orphanet disorder or not, so a common
    disease never folds into a rare Mendelian entry above it; a term that folds into none is a
    distinct disease. family_status is the furthest status (STATUS_RANK) the term or any term folded into it reached,
    so a disease whose subtype has an approved drug counts as approved."""
    cls = t.set_index("mondo_id").genetics
    ids = set(t.loc[t.genetics.isin(COUNTED), "mondo_id"])
    disorders = set(frame.query(SUBSET_SQL, ([DISORDER_SUBSET],)).mondo_id) & ids
    anc = frame.query(DESCENDANTS_SQL).rename(columns={"mondo_id": "ancestor", "descendant": "term"})
    anc = anc[anc.term.isin(ids) & anc.ancestor.isin(ids)]
    tc, ac = anc.term.map(cls), anc.ancestor.map(cls)
    common = tc.isin(COMMON)
    anc = anc[(anc.ancestor.isin(disorders) & (~common | tc.eq(ac))) | (common & tc.eq(ac))]
    rank = t.set_index("mondo_id").status.map(STATUS_RANK)
    best = rank.copy()
    reached = anc.assign(r=anc.term.map(rank)).groupby("ancestor").r.max()
    best.loc[reached.index] = pd.concat([best.loc[reached.index], reached], axis=1).max(axis=1)
    by_rank = {0: "never_tried", 1: "tried_not_approved", 2: "approved", 3: "solved"}
    return t.assign(distinct=t.mondo_id.isin(ids - set(anc.term)),
                    family_status=t.mondo_id.map(best).map(by_rank))


def drugs(t: pd.DataFrame) -> pd.DataFrame:
    """One row per program on a term of t: genetics, modality group, target role and whether approved."""
    p = frame.query(DRUGS_SQL)
    p = p[p.mondo_id.isin(t.mondo_id)]
    read = target_role.roles().set_index(["moiety_id", "mondo_id"]).role
    role = [kind if kind in RECORDED_ROLES else read.get((m, d), "unknown")
            for kind, m, d in zip(p.target_kind, p.moiety_id, p.mondo_id)]
    return p.drop(columns="target_kind").assign(
        genetics=p.mondo_id.map(t.set_index("mondo_id").genetics),
        modality_group=p.modality.map(MODALITY_GROUP).fillna("other"),
        target_role=pd.Series(role, index=p.index).map(TARGET_ROLES),
        approved=p.approved.fillna(False).astype(bool))


def terms() -> pd.DataFrame:
    """One row per MONDO disease term: label, genetics, genetic, tried, approved, the judged outcome of its
    single-drug disease, status and targets."""
    t = frame.query(TERMS_SQL, (NON_HUMAN_ROOT,))
    progs = frame.query(PROGRAMS_SQL).set_index("mondo_id").approved
    t["tried"] = t.mondo_id.isin(progs.index)
    t[["genetics", "basis"]] = genetics(t)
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
    return distinct(t)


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
                       for by in ("modality_group", "target_role")])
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
