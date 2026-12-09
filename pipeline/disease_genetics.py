"""Whether a disease has a defined genetic cause: MONDO's curated causal genes, and for every disease drugs were tried
for, its genetic architecture.

    python -m pipeline.disease_genetics genes      # MONDO release -> preclin.mondo_causal_gene, preclin.mondo_subset
    python -m pipeline.disease_genetics curated    # OMIM, HPO and Orphanet -> preclin.curated_disease_genetics
    python -m pipeline.disease_genetics check      # a blind second reading (Opus, web search) of a seeded sample,
                                                   #   agreement per class -> report/audits/disease_genetics_check.json
    python -m pipeline.disease_genetics check-model   # the same blind reading of a seeded sample of the distinct
                                                      #   diseases only the model classified (report.disease_landscape)
                                                      #   -> report/audits/disease_genetics_check_model.json
    python -m pipeline.disease_genetics check-orphan  # FDA orphan approvals mapped to MONDO, against the approvals
                                                      #   the landscape counts -> report/audits/orphan_approvals_check.json
    python -m pipeline.disease_genetics check-registries  # a seeded sample of never-tried monogenic diseases searched
                                                          #   in every trial registry -> report/audits/registry_check.json
    python -m pipeline.disease_genetics review-sheet  # a stratified sample for an expert's check ->
                                                      #   report/audits/disease_genetics_review.csv
    python -m pipeline.disease_genetics classify   # LLM: genetic architecture of every MONDO disease (task
                                                   #   disease_genetic_cause; decisions only, read by
                                                   #   report.disease_landscape)
    python -m pipeline.disease_genetics infection-check  # LLM: whether each disease filed under infection is caused
                                                         #   by a pathogen (task disease_infectious_cause; decisions only)
    python -m pipeline.disease_genetics classes    # the class of every human MONDO disease, cancer, infectious and
                                                   #   acquired included -> preclin.disease_class

genes reads MONDO's has_material_basis_in_germline_mutation_in assertions: the curated single-gene cause of a
monogenic disease, mostly from OMIM. MONDO makes them on the specific monogenic form (Parkinson disease 2, autosomal
recessive juvenile), not on a parent term that is mostly common disease (Parkinson disease), and on some monogenic
diseases only through their subtypes (Duchenne muscular dystrophy), and they cannot say that a disease is inherited
but its gene unknown. So classify asks an LLM for every MONDO disease outside cancer and infectious disease, whose
somatic or pathogen causes are a different question. Each item shows the disease's MONDO definition and the genes
MONDO asserts for it and its subtypes.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

import pandas as pd
from psycopg2.extras import execute_values

from pipeline import llm
from report import frame

MONDO_URL = "http://purl.obolibrary.org/obo/mondo.obo"
# Curated sources of whether a disease's causal gene is known
MIM2GENE_URL = "https://omim.org/static/omim/data/mim2gene.txt"
HPO_GENES_URL = "http://purl.obolibrary.org/obo/hp/hpoa/genes_to_disease.txt"
ORPHA_GENES_URL = "https://www.orphadata.com/data/xml/en_product6.xml"
ORPHA_INHERITANCE_URL = "https://www.orphadata.com/data/xml/en_product9_ages.xml"
# OMIM entry types (mim2gene, OMIM FAQ 1.3): phenotype is a # entry, molecular basis known; predominantly phenotypes
# is a % entry or one without a prefix, Mendelian or suspected Mendelian with no gene identified
OMIM_STATUS = {"phenotype": "gene_known", "predominantly phenotypes": "gene_unknown"}
ORPHA_CAUSAL = ("Disease-causing germline mutation(s) in", "Disease-causing germline mutation(s) (loss of function) in",
                "Disease-causing germline mutation(s) (gain of function) in")
ORPHA_SUSCEPTIBILITY = ("Major susceptibility factor in",)
MENDELIAN_INHERITANCE = ("Autosomal recessive", "Autosomal dominant", "X-linked recessive", "X-linked dominant",
                         "Mitochondrial inheritance", "Semi-dominant", "Y-linked")
XREFS_SQL = """SELECT term_id AS mondo_id, xref_id FROM preclin.ontology_xref
               WHERE ontology = 'MONDO' AND equivalent AND (xref_id LIKE 'OMIM:%%' OR xref_id LIKE 'Orphanet:%%')"""
RELATION = "has_material_basis_in_germline_mutation_in"
GENE = re.compile(r"identifiers\.org/hgnc/(\d+)(?:\s*\{source=\"([^\"]+)\"\})?\s*!\s*(\S+)")
# MONDO roots whose diseases are left out of classify: their causes are somatic (cancer) or a pathogen (infection);
# non-human animal diseases are left out too
APART_ROOTS = ("MONDO:0004992", "MONDO:0005550")
NON_HUMAN_ROOT = "MONDO:0005583"  # MONDO's non-human animal diseases, outside every human count
APART_AREAS = ("oncology", "infectious_disease")
SHOWN_GENES = 20  # MONDO-asserted genes listed in an item, the disease's own first

CLASSES = ("monogenic", "mendelian_heterogeneous", "mendelian_gene_unknown", "complex_with_monogenic_forms", "complex",
           "acquired", "grouping")
SYSTEM = """You classify the genetic architecture of a human disease, for a study of how many diseases have a defined genetic cause.

Choose one class:
- monogenic: essentially every case is caused by germline variants in one gene (cystic fibrosis: CFTR; sickle cell disease: HBB; Duchenne muscular dystrophy: DMD; haemophilia A: F8; Huntington disease: HTT; phenylketonuria: PAH; Gaucher disease: GBA1; spinal muscular atrophy: SMN1).
- mendelian_heterogeneous: inherited in a Mendelian way, each affected family's disease caused by one gene, but different genes in different families (retinitis pigmentosa, Charcot-Marie-Tooth disease, hereditary spastic paraplegia).
- mendelian_gene_unknown: inherited in a Mendelian way (it segregates in families as dominant, recessive or X-linked, or maps to a locus), but no causal gene has been identified.
- complex_with_monogenic_forms: most cases are not caused by a single gene, but rare monogenic forms exist (Parkinson disease: LRRK2, SNCA, PRKN; Alzheimer disease: APP, PSEN1, PSEN2; familial hypercholesterolaemia within hypercholesterolaemia).
- complex: common or multifactorial, with no recognised monogenic form (major depressive disorder, osteoarthritis, essential hypertension).
- acquired: caused by an environmental, toxic, infectious, traumatic, autoimmune-trigger or other non-germline process, with no inherited form as such (drug-induced liver injury, burns, postoperative pain).
- grouping: the term names a category spanning several distinct diseases rather than one disease (hepatobiliary disorder, inborn error of metabolism, eye disease); classify the category, not its members.

genes: HGNC symbols of the causal genes, at most five, most frequent first: the one gene for monogenic; the main genes for mendelian_heterogeneous and complex_with_monogenic_forms; empty for mendelian_gene_unknown, complex, acquired and grouping.
reason: one sentence.

The disease's MONDO definition, where it has one, and the genes MONDO's curators assert as the germline cause of the disease or of its subtypes are given as a guide; the genes are not a complete or exclusive list. Classify the disease as the name, definition and MONDO id define it, not a subtype. Many diseases are rare; decide from what is known about them, and use mendelian_gene_unknown only when inheritance is Mendelian and no gene is known."""
SCHEMA = {"type": "object",
          "properties": {"class": {"type": "string", "enum": list(CLASSES)},
                         "genes": {"type": "array", "items": {"type": "string"}},
                         "reason": {"type": "string"}},
          "required": ["class", "genes", "reason"], "additionalProperties": False}


def check(_p: dict, out: dict) -> None:
    if out["class"] in ("mendelian_gene_unknown", "grouping") and out["genes"]:
        raise ValueError(f"{out['class']} with genes")
    if out["class"] in ("monogenic", "mendelian_heterogeneous") and not out["genes"]:
        raise ValueError(f"{out['class']} without a gene")
    if out["class"] == "monogenic" and len(out["genes"]) > 1:
        raise ValueError(f"monogenic with {len(out['genes'])} genes")
    if len(out["genes"]) > 5:
        raise ValueError("more than five genes")


def render(p: dict) -> str:
    asserted = "\n".join(f"- {g}" for g in p["asserted"]) or "(none)"
    definition = f"\nDefinition: {p['definition']}" if p.get("definition") else ""
    return (f"Disease: {p['disease']} ({p['mondo_id']}){definition}\n\n"
            f"MONDO-asserted causal genes of it or its subtypes:\n{asserted}")


TASK = llm.Task(name="disease_genetic_cause", prompt_version="v2", schema_version="v2", system=SYSTEM, schema=SCHEMA,
                render=render, subject_type="mondo_disease", validate=check, model="claude-sonnet-5", effort="low",
                max_tokens=1500)
METHOD = "disease_genetic_cause@v2"
# The blind second reading: a stronger model that may search the web, shown the same item but not the first answer
CHECK_TASK = llm.Task(name="disease_genetic_cause_check", prompt_version="v1", schema_version="v1",
                      system=SYSTEM + "\n\nSearch the web (OMIM, Orphanet, GeneReviews, PubMed) when unsure, "
                                      "especially whether a causal gene has been identified.",
                      schema=SCHEMA, render=render, subject_type="mondo_disease", validate=check,
                      model="claude-opus-5-5", effort="medium", max_tokens=12000,
                      tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 5}])
# Whether a disease MONDO or the disease-area reading files under infection is caused by a pathogen present while it is
# active: only such a disease is in the infectious class, whose drug targets lie in the pathogen
INFECTION_SYSTEM = """You decide whether a human disease is an infection: whether it is caused by a pathogen (a virus, bacterium, fungus, parasite or prion, or a toxin it makes) that is present in the patient while the disease is active, so that a drug acting on the pathogen could treat it.

Answer infection when the disease is the infection itself or its direct result while the pathogen is present (pneumococcal pneumonia, HIV infection, malaria, bacterial keratitis, Creutzfeldt-Jakob disease, tetanus), or when the term names a category of such diseases (eye infectious disorder).
Answer not_infection when the disease is idiopathic, autoimmune, allergic, inflammatory, degenerative or structural, or a late effect that persists after the pathogen has gone (idiopathic pulmonary fibrosis, autoimmune encephalitis, post-polio syndrome, chalazion), even if MONDO files it under infectious disease or an infection can trigger it.
reason: one sentence."""
INFECTION_SCHEMA = {"type": "object",
                    "properties": {"cause": {"type": "string", "enum": ["infection", "not_infection"]},
                                   "reason": {"type": "string"}},
                    "required": ["cause", "reason"], "additionalProperties": False}


def render_infection(p: dict) -> str:
    definition = f"\nDefinition: {p['definition']}" if p.get("definition") else ""
    return f"Disease: {p['disease']} ({p['mondo_id']}){definition}"


INFECTION_TASK = llm.Task(name="disease_infectious_cause", prompt_version="v1", schema_version="v1",
                          system=INFECTION_SYSTEM, schema=INFECTION_SCHEMA, render=render_infection,
                          subject_type="mondo_disease", model="claude-sonnet-5", effort="low", max_tokens=800)
INFECTION_METHOD = "disease_infectious_cause@v1"
CHECK_PER_CLASS = 25
CHECK_SEED = 20261205
CHECK_OUT = os.path.join(frame.REPO, "report", "audits", "disease_genetics_check.json")
GENES_METHOD = "mondo_causal_gene@v1"

DISEASES_SQL = """SELECT o.term_id AS mondo_id, o.label, left(o.definition, 600) AS definition
                  FROM preclin.ontology_term o
                  LEFT JOIN preclin.mondo_bio_area a ON a.mondo_id = o.term_id
                  WHERE o.ontology = 'MONDO' AND NOT o.is_obsolete AND coalesce(a.bio_area, '') <> ALL(%s)
                    AND EXISTS (SELECT 1 FROM preclin.ontology_ancestor x WHERE x.ontology = 'MONDO'
                                AND x.term_id = o.term_id AND x.ancestor_id = 'MONDO:0000001')
                    AND NOT EXISTS (SELECT 1 FROM preclin.ontology_ancestor x WHERE x.ontology = 'MONDO'
                                    AND x.term_id = o.term_id AND x.ancestor_id = ANY(%s || %s))"""
ASSERTED_SQL = """SELECT x.term_id = g.mondo_id AS own, x.term_id, g.symbol
                  FROM (SELECT term_id, term_id AS descendant FROM preclin.ontology_term WHERE ontology = 'MONDO'
                        UNION ALL SELECT ancestor_id, term_id FROM preclin.ontology_ancestor WHERE ontology = 'MONDO') x
                  JOIN preclin.mondo_causal_gene g ON g.mondo_id = x.descendant
                  WHERE x.term_id = ANY(%s)"""


def parse_obo(text: str) -> tuple[str, list[tuple[str, str, str, str | None]], list[tuple[str, str]]]:
    """The release (data-version), the (mondo_id, HGNC id, symbol, source) of every non-obsolete MONDO term's
    has_material_basis_in_germline_mutation_in relationship, and the (mondo_id, subset) of its subset lines."""
    release = next(line.split(": ", 1)[1].strip() for line in text.splitlines() if line.startswith("data-version:"))
    rows, subsets, term, obsolete = [], [], None, False
    pending: list[tuple[str, str, str, str | None]] = []
    pending_subsets: list[tuple[str, str]] = []
    for line in text.splitlines() + ["[Term]"]:
        if line.startswith("[Term]") or line.startswith("[Typedef]"):
            if term and not obsolete:
                rows += pending
                subsets += pending_subsets
            term, obsolete, pending, pending_subsets = None, False, [], []
        elif line.startswith("id: "):
            term = line[4:].strip()
        elif line.startswith("is_obsolete: true"):
            obsolete = True
        elif term and term.startswith("MONDO:") and line.startswith("subset: "):
            pending_subsets.append((term, line.split()[1]))
        elif term and term.startswith("MONDO:") and line.startswith(f"relationship: {RELATION} "):
            m = GENE.search(line)
            if m:
                pending.append((term, f"HGNC:{m.group(1)}", m.group(3), m.group(2)))
    return release, sorted(set(rows)), sorted(set(subsets))


def genes(_args) -> None:
    with urllib.request.urlopen(MONDO_URL, timeout=600) as r:
        release, rows, subsets = parse_obo(r.read().decode())
    with llm.connect() as conn, conn.cursor() as cur:
        llm.record_method(cur, GENES_METHOD, "MONDO causal genes", __doc__, [MONDO_URL], {"relation": RELATION,
                                                                                        "release": release})
        cur.execute("DELETE FROM preclin.mondo_causal_gene")
        execute_values(cur, """INSERT INTO preclin.mondo_causal_gene (mondo_id, hgnc_id, symbol, source, mondo_release)
                               VALUES %s""", [(*r, release) for r in rows], page_size=5000)
        cur.execute("DELETE FROM preclin.mondo_subset")
        execute_values(cur, "INSERT INTO preclin.mondo_subset (mondo_id, subset, mondo_release) VALUES %s",
                       [(*r, release) for r in subsets], page_size=10000)
        conn.commit()
    print(f"release={release} rows={len(rows)} diseases={len({r[0] for r in rows})} subsets={len(subsets)}")


def fetch(url: str) -> str:
    with urllib.request.urlopen(url, timeout=600) as r:
        return r.read().decode()


def omim_entries(mim2gene: str, hpo_genes: str) -> dict[str, tuple[str, list[str]]]:
    """OMIM:<n> -> (status, genes) for every phenotype entry: OMIM_STATUS from its mim2gene type, and for a phenotype
    entry with only POLYGENIC HPO associations, susceptibility; genes are its MENDELIAN HPO genes (none for a phenotype
    entry HPO links no Mendelian gene to, which report.disease_landscape reads with the model's class)."""
    mendelian, polygenic = defaultdict(set), set()
    for line in hpo_genes.splitlines()[1:]:
        _, symbol, kind, disease, *_ = line.split("\t")
        if kind == "MENDELIAN":
            mendelian[disease].add(symbol)
        elif kind == "POLYGENIC":
            polygenic.add(disease)
    out = {}
    for line in mim2gene.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        number, kind = line.split("\t")[:2]
        if kind not in OMIM_STATUS:
            continue
        key = f"OMIM:{number}"
        status = OMIM_STATUS[kind]
        if status == "gene_known" and key in polygenic and key not in mendelian:
            status = "susceptibility"
        out[key] = (status, sorted(mendelian.get(key, ())))
    return out


def orphanet_entries(genes_xml: str, inheritance_xml: str) -> dict[str, tuple[str, list[str], list[str]]]:
    """Orphanet:<code> -> (status, genes, inheritance): causal germline genes assessed (gene_known), else a major
    susceptibility factor (susceptibility), else a Mendelian inheritance with no causal gene (gene_unknown)."""
    inheritance = {}
    for d in ET.fromstring(inheritance_xml).iter("Disorder"):
        inheritance[d.findtext("OrphaCode")] = sorted({t.findtext("Name") for t in d.iter("TypeOfInheritance")})
    causal, susceptible = defaultdict(set), set()
    for d in ET.fromstring(genes_xml).iter("Disorder"):
        code = d.findtext("OrphaCode")
        for a in d.iter("DisorderGeneAssociation"):
            kind = a.findtext("DisorderGeneAssociationType/Name")
            if a.findtext("DisorderGeneAssociationStatus/Name") != "Assessed":
                continue
            if kind in ORPHA_CAUSAL:
                causal[code].add(a.findtext("Gene/Symbol"))
            elif kind in ORPHA_SUSCEPTIBILITY:
                susceptible.add(code)
    out = {}
    for code in set(inheritance) | set(causal) | susceptible:
        inh = inheritance.get(code, [])
        if causal.get(code):
            out[f"Orphanet:{code}"] = ("gene_known", sorted(causal[code]), inh)
        elif code in susceptible:
            out[f"Orphanet:{code}"] = ("susceptibility", [], inh)
        elif set(inh) & set(MENDELIAN_INHERITANCE):
            out[f"Orphanet:{code}"] = ("gene_unknown", [], inh)
    return out


def curated(_args) -> None:
    mim2gene, hpo, orpha_genes, orpha_inh = (fetch(u) for u in (MIM2GENE_URL, HPO_GENES_URL, ORPHA_GENES_URL,
                                                                ORPHA_INHERITANCE_URL))
    generated = next((line.split(": ", 1)[1] for line in mim2gene.splitlines() if line.startswith("# Generated")), "")
    orpha_date = re.search(r'date="([^"]+)"', orpha_genes[:500]).group(1)
    release = f"mim2gene {generated}; HPO genes_to_disease; Orphanet {orpha_date}"
    omim, orpha = omim_entries(mim2gene, hpo), orphanet_entries(orpha_genes, orpha_inh)
    xrefs = frame.query(XREFS_SQL)
    rows = []
    for m, x in zip(xrefs.mondo_id, xrefs.xref_id):
        if x in omim:
            rows.append((m, "omim", x, omim[x][0], omim[x][1], [], release))
        elif x in orpha:
            rows.append((m, "orphanet", x, orpha[x][0], orpha[x][1], orpha[x][2], release))
    with llm.connect() as conn, conn.cursor() as cur:
        llm.record_method(cur, "curated_disease_genetics@v1", "Curated genetic status of each MONDO disease", __doc__,
                          [MIM2GENE_URL, HPO_GENES_URL, ORPHA_GENES_URL, ORPHA_INHERITANCE_URL],
                          {"release": release, "orphanet_causal": list(ORPHA_CAUSAL)})
        cur.execute("DELETE FROM preclin.curated_disease_genetics")
        execute_values(cur, """INSERT INTO preclin.curated_disease_genetics
                                 (mondo_id, source, source_id, status, genes, inheritance, release) VALUES %s
                               ON CONFLICT DO NOTHING""", rows, page_size=5000)
        conn.commit()
    print(f"release={release} rows={len(rows)} diseases={len({r[0] for r in rows})} "
          f"by status={dict(Counter((r[1], r[3]) for r in rows))}")


ORPHAN_URL = "https://www.accessdata.fda.gov/scripts/opdlisting/oopd/OOPD_Results.cfm"
ORPHAN_FORM = {"Product_name": "", "sponsor_name": "", "Designation": "", "Designation_Start_Date": "01/01/1983",
               "Search_param": "EXCSTART", "Output_Format": "Excel", "Sort_order": "GENERIC_NAME",
               "RecordsPerPage": "25", "newSearch": "Run Search"}
ORPHAN_OUT = os.path.join(frame.REPO, "report", "audits", "orphan_approvals_check.json")
APPROVED_SQL = """SELECT DISTINCT p.mondo_id FROM preclin.dev_program p JOIN preclin.dev_program_approval a
                  USING (program_id) WHERE a.approved = 'yes'
                  UNION SELECT mondo_id FROM preclin.label_indication"""


def orphan_approvals() -> pd.DataFrame:
    """Every FDA orphan designation with a marketing approval (the Orphan Drug Designations and Approvals database,
    searched by approval date): generic name, designation, approved labelled indication and approval date."""
    import urllib.parse
    from io import StringIO
    form = {**ORPHAN_FORM, "Designation_End_Date": pd.Timestamp.today().strftime("%m/%d/%Y")}
    req = urllib.request.Request(ORPHAN_URL, data=urllib.parse.urlencode(form).encode(),
                                 headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=600) as r:
        t = pd.read_html(StringIO(r.read().decode()))[0]
    t.columns = [str(c).strip() for c in t.columns]
    return t[["Generic Name", "Orphan Designation", "Approved Labeled Indication", "Marketing Approval Date"]]


def check_orphan(_args) -> None:
    """Map each approved orphan designation to MONDO with the trial-condition mapper (pipeline.indications: the
    same candidate retrieval, prompt and task), and report how many of the diseases they treat, outside cancer and
    infection, the landscape already counts as having an approved drug."""
    from pipeline.indications import TASK as MAP_TASK
    from pipeline.indications import MondoIndex
    o = orphan_approvals().drop_duplicates(["Orphan Designation"]).reset_index(drop=True)
    with llm.connect() as conn, conn.cursor() as cur:
        index = MondoIndex(cur)
    names = list(o["Orphan Designation"].astype(str))
    no_trials = {"n": 0, "first_year": None, "last_year": None, "median_year": None, "titles": []}
    items = {f"orphan:{i}": {"name": n, "variants": [str(v)] if isinstance(v, str) else [], "trials": no_trials,
                             "candidates": c}
             for i, (n, v, c) in enumerate(zip(names, o["Approved Labeled Indication"], index.search(names)))}
    mapped = {k: d["mondo_id"] for k, _, d in llm.decisions(llm.run(MAP_TASK, items)) if d["mondo_id"]}
    o["mondo_id"] = [mapped.get(f"orphan:{i}") for i in range(len(o))]
    apart = set(frame.query("""SELECT DISTINCT term_id AS mondo_id FROM preclin.ontology_ancestor
                               WHERE ontology = 'MONDO' AND ancestor_id = ANY(%s)
                               UNION SELECT mondo_id FROM preclin.mondo_bio_area WHERE bio_area = ANY(%s)""",
                            (list(APART_ROOTS), list(APART_AREAS))).mondo_id)
    ours = set(frame.query(APPROVED_SQL).mondo_id)
    diseases = sorted({m for m in o.mondo_id.dropna() if m not in apart})
    missed = [m for m in diseases if m not in ours]
    labels = frame.query("SELECT term_id, label FROM preclin.ontology_term WHERE term_id = ANY(%s)",
                         (missed,)).set_index("term_id").label
    out = {"designations_approved": int(len(o)), "mapped": int(o.mondo_id.notna().sum()),
           "diseases_outside_cancer_and_infection": len(diseases), "counted_approved": len(diseases) - len(missed),
           "missed": len(missed), "missed_share": len(missed) / max(1, len(diseases)),
           "missed_diseases": {m: labels.get(m) for m in missed}}
    os.makedirs(os.path.dirname(ORPHAN_OUT), exist_ok=True)
    with open(ORPHAN_OUT, "w") as f:
        json.dump(out, f, indent=1)
    print(json.dumps({k: v for k, v in out.items() if k != "missed_diseases"}))


REGISTRY_SYSTEM = """You check whether any interventional drug or biologic trial has ever been registered for a rare disease, in any public trial registry.

Search ClinicalTrials.gov, the EU Clinical Trials Register and CTIS, ISRCTN, ANZCTR, ChiCTR, JRCT, CTRI, DRKS and the WHO ICTRP portal, under the disease's name and its common synonyms. Count only an interventional trial of a drug, biologic, gene or cell therapy, or antisense or other nucleic-acid therapy, whose condition is this disease (or a group of diseases in which it is named). Natural-history, observational, diagnostic, dietary-only, device and surgical studies do not count.

trials: each trial found, with its registry and identifier exactly as the registry shows it, and the URL you retrieved it from; at most five. found is true when trials is not empty. Judge only from pages you retrieved."""
REGISTRY_SCHEMA = {"type": "object",
                   "properties": {"found": {"type": "boolean"},
                                  "trials": {"type": "array", "items": {
                                      "type": "object", "additionalProperties": False,
                                      "required": ["registry", "identifier", "url"],
                                      "properties": {"registry": {"type": "string"}, "identifier": {"type": "string"},
                                                     "url": {"type": "string"}}}}},
                   "required": ["found", "trials"], "additionalProperties": False}


def check_registry(_p: dict, out: dict) -> None:
    if out["found"] != bool(out["trials"]):
        raise ValueError("found disagrees with trials")
    retrieved = set(out.get("retrieved_urls", []))
    if any(t["url"] not in retrieved for t in out["trials"]):
        raise ValueError("a trial URL was not retrieved")


REGISTRY_TASK = llm.Task(name="disease_registry_check", prompt_version="v1", schema_version="v1",
                         system=REGISTRY_SYSTEM, schema=REGISTRY_SCHEMA,
                         render=lambda p: f"Disease: {p['disease']} ({p['mondo_id']})",
                         subject_type="mondo_disease", validate=check_registry, model="claude-opus-5-5",
                         effort="medium", max_tokens=12000,
                         tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 8},
                                {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 8}])
REGISTRY_SAMPLE = 150
REGISTRY_OUT = os.path.join(frame.REPO, "report", "audits", "registry_check.json")


def check_registries(_args) -> None:
    """Search every registry for a seeded sample of distinct monogenic diseases the landscape counts as never tried
    (report.disease_landscape terms.csv), and report the share with a registered drug trial and where it is."""
    t = pd.read_csv(os.path.join(frame.REPO, "report", "output", "disease_landscape", "terms.csv"))
    pool = t[t.distinct & t.genetics.eq("monogenic") & t.family_status.eq("never_tried")]
    sample = pool.sample(min(REGISTRY_SAMPLE, len(pool)), random_state=CHECK_SEED)
    run_id = llm.run(REGISTRY_TASK, {m: {"mondo_id": m, "disease": label}
                                     for m, label in zip(sample.mondo_id, sample.label)})
    decided = {k: o for k, _, o in llm.decisions(run_id)}
    found = {k: o for k, o in decided.items() if o["found"]}
    where = Counter(tr["registry"] for o in found.values() for tr in o["trials"])
    ctgov_only_elsewhere = sum(all("clinicaltrials.gov" not in tr["url"].lower() for tr in o["trials"])
                               for o in found.values())
    out = {"task": REGISTRY_TASK.name, "run": str(run_id), "seed": CHECK_SEED, "pool": int(len(pool)),
           "sampled": int(len(sample)), "decided": len(decided), "with_trial": len(found),
           "with_trial_share": len(found) / max(1, len(decided)), "only_outside_clinicaltrials_gov":
               ctgov_only_elsewhere, "registries": dict(where),
           "found": {k: [f"{tr['registry']} {tr['identifier']}" for tr in o["trials"]] for k, o in found.items()}}
    with open(REGISTRY_OUT, "w") as f:
        json.dump(out, f, indent=1)
    print(json.dumps({k: v for k, v in out.items() if k != "found"}))


# Distinct diseases per class in the expert's sample, more where the classification is least certain
REVIEW_PER_CLASS = {"mendelian_gene_unknown": 20, "mendelian_heterogeneous": 20, "complex": 15,
                    "complex_with_monogenic_forms": 15, "acquired": 15, "monogenic": 15, "chromosomal": 5}
REVIEW_MODEL_ONLY = {"acquired": 15, "complex": 10}  # added diseases only the model classified
REVIEW_OUT = os.path.join(frame.REPO, "report", "audits", "disease_genetics_review.csv")


def review_sheet(_args) -> None:
    """A seeded, stratified sample of distinct diseases (report.disease_landscape terms.csv; REVIEW_PER_CLASS, then
    REVIEW_MODEL_ONLY more that only the model classified) with what decided each class: the curated records, the
    model's class and reason, and blank columns for an expert's class and note."""
    t = pd.read_csv(os.path.join(frame.REPO, "report", "output", "disease_landscape", "terms.csv"))
    t = t[t.distinct]
    sample = pd.concat([t[t.genetics.eq(c)].sample(min(n, int(t.genetics.eq(c).sum())), random_state=CHECK_SEED)
                        for c, n in REVIEW_PER_CLASS.items()])
    rest = t[t.basis.eq("model") & ~t.mondo_id.isin(sample.mondo_id)]
    sample = pd.concat([sample, *(rest[rest.genetics.eq(c)].sample(min(n, int(rest.genetics.eq(c).sum())),
                                                                    random_state=CHECK_SEED)
                                  for c, n in REVIEW_MODEL_ONLY.items())])
    ids = list(sample.mondo_id)
    cur = frame.query("""SELECT mondo_id, string_agg(source_id || ' ' || status ||
                                CASE WHEN cardinality(genes) > 0 THEN ' (' || array_to_string(genes, ', ') || ')'
                                     ELSE '' END, '; ') AS curated
                         FROM preclin.curated_disease_genetics WHERE mondo_id = ANY(%s) GROUP BY 1""", (ids,))
    defs = frame.query("SELECT term_id AS mondo_id, left(definition, 400) AS definition FROM preclin.ontology_term "
                       "WHERE ontology = 'MONDO' AND term_id = ANY(%s)", (ids,))
    d = llm.latest_decisions(TASK.name, TASK.prompt_version)
    d = d[d.key.isin(ids)]
    model = pd.DataFrame({"mondo_id": d.key, "model_class": d.parsed_output.map(lambda o: o["class"]),
                          "model_genes": d.parsed_output.map(lambda o: ", ".join(o["genes"])),
                          "model_reason": d.parsed_output.map(lambda o: o["reason"])})
    out = (sample[["mondo_id", "label", "genetics", "basis"]].rename(columns={"label": "disease", "genetics": "class"})
           .merge(defs, on="mondo_id", how="left").merge(cur, on="mondo_id", how="left")
           .merge(model, on="mondo_id", how="left").assign(expert_class="", expert_note=""))
    out.to_csv(REVIEW_OUT, index=False)
    print(f"{len(out)} diseases -> {REVIEW_OUT}")


INFECTION_TERMS_SQL = """SELECT o.term_id AS mondo_id, o.label, left(o.definition, 600) AS definition
                         FROM preclin.ontology_term o
                         WHERE o.ontology = 'MONDO' AND NOT o.is_obsolete AND o.term_id = ANY(%s)"""


def infection_terms() -> pd.DataFrame:
    """Every human MONDO disease term MONDO places under infectious disease or the disease-area reading calls
    infectious (ACQUIRED_GENOME infectious), with its label and definition."""
    human = set(frame.query(HUMAN_TERMS_SQL, (NON_HUMAN_ROOT,)).mondo_id)
    apart = set(frame.query(APART_SQL, ACQUIRED_GENOME["infectious"]).mondo_id) & human
    return frame.query(INFECTION_TERMS_SQL, (sorted(apart),))


def infection_items() -> dict[str, dict]:
    t = infection_terms()
    return {m: {"mondo_id": m, "disease": label, **({"definition": d} if isinstance(d, str) and d else {})}
            for m, label, d in zip(t.mondo_id, t.label, t.definition)}


PATHOGEN_PROGRAMS_SQL = """SELECT p.mondo_id, avg((m.target_kind = 'pathogen')::int) AS share
                           FROM preclin.dev_program p JOIN preclin.moiety m USING (moiety_id)
                           WHERE p.mondo_id = ANY(%s) GROUP BY 1"""


def not_infections() -> set[str]:
    """Terms the infection check (INFECTION_TASK) read as not an infection, except those at least half of whose drug
    programs act on a pathogen: a term such as vaginitis names infections as well as other causes, and its programs
    say which it is in the trials."""
    d = llm.latest_decisions(INFECTION_TASK.name, INFECTION_TASK.prompt_version)
    read = sorted(k for k, o in zip(d.key, d.parsed_output) if o["cause"] == "not_infection")
    treated = frame.query(PATHOGEN_PROGRAMS_SQL, (read,))
    return set(read) - set(treated.loc[treated.share.ge(0.5), "mondo_id"])


def infection_check(_args) -> None:
    it = infection_items()
    run_id = llm.run(INFECTION_TASK, it)
    decided = llm.decisions(run_id)
    with llm.connect() as conn, conn.cursor() as cur:
        llm.record_method(cur, INFECTION_METHOD, "Whether a disease filed under infection is caused by a pathogen",
                          INFECTION_SYSTEM, ["MONDO", "preclin.mondo_bio_area"],
                          {"task": INFECTION_TASK.name, "model": INFECTION_TASK.model, "run": str(run_id)})
        conn.commit()
    print(f"items={len(it)} decided={len(decided)} causes={dict(Counter(o['cause'] for _, _, o in decided))}")


def items() -> dict[str, dict]:
    """One item per MONDO disease outside APART_ROOTS and APART_AREAS, and per disease filed under infection that the
    infection check read as not an infection (outside cancer), with its definition and the MONDO-asserted genes of it
    and its subtypes (its own first, then the most frequent)."""
    tried = frame.query(DISEASES_SQL, (list(APART_AREAS), list(APART_ROOTS), [NON_HUMAN_ROOT]))
    cancer = set(frame.query(APART_SQL, ACQUIRED_GENOME["cancer"]).mondo_id)
    extra = frame.query(INFECTION_TERMS_SQL, (sorted(not_infections() - cancer - set(tried.mondo_id)),))
    tried = pd.concat([tried, extra], ignore_index=True)
    asserted = frame.query(ASSERTED_SQL, (list(tried.mondo_id),))
    shown = {}
    for m, g in asserted.groupby("term_id"):
        own = list(dict.fromkeys(g[g.own].symbol))
        rest = [s for s, _ in Counter(g[~g.own].symbol).most_common() if s not in own]
        shown[m] = (own + rest)[:SHOWN_GENES]
    return {m: {"mondo_id": m, "disease": label, "asserted": shown.get(m, []),
                **({"definition": d} if isinstance(d, str) and d else {})}
            for m, label, d in zip(tried.mondo_id, tried.label, tried.definition)}


def classify(_args) -> None:
    it = items()
    run_id = llm.run(TASK, it)
    decided = llm.decisions(run_id)
    with llm.connect() as conn, conn.cursor() as cur:
        llm.record_method(cur, METHOD, "Genetic architecture of every MONDO disease", SYSTEM,
                          ["preclin.dev_program", "preclin.mondo_causal_gene", "MONDO"],
                          {"task": TASK.name, "model": TASK.model, "run": str(run_id)})
        conn.commit()
    print(f"items={len(it)} decided={len(decided)} classes={dict(Counter(o['class'] for _, _, o in decided))}")


def check_sample(decided: dict[str, dict]) -> list[str]:
    """CHECK_PER_CLASS diseases of each class of the first reading (decided: key -> output), seeded."""
    rng = random.Random(CHECK_SEED)
    by = {}
    for k, o in sorted(decided.items()):
        by.setdefault(o["class"], []).append(k)
    return sorted(k for c in CLASSES for k in rng.sample(by.get(c, []), min(CHECK_PER_CLASS, len(by.get(c, [])))))


def agreement(first: dict[str, str], second: dict[str, str]) -> dict:
    """Overall agreement and Cohen's kappa of two readings (key -> class) over their shared keys, and per class of the
    first reading the share the second confirmed and what it said instead."""
    from sklearn.metrics import cohen_kappa_score
    keys = sorted(set(first) & set(second))
    a, b = [first[k] for k in keys], [second[k] for k in keys]
    per = {c: {"n": sum(x == c for x in a),
               "confirmed": sum(x == c and y == c for x, y in zip(a, b)) / max(1, sum(x == c for x in a)),
               "instead": dict(Counter(y for x, y in zip(a, b) if x == c and y != c))} for c in CLASSES}
    return {"n": len(keys), "agreement": sum(x == y for x, y in zip(a, b)) / len(keys),
            "kappa": float(cohen_kappa_score(a, b)), "per_class": per}


# Distinct diseases per final class in the model-only audit: mostly acquired and complex, where no curated source
# reaches
MODEL_CHECK_PER_CLASS = {"acquired": 40, "complex": 30, "mendelian_gene_unknown": 20, "complex_with_monogenic_forms": 10,
                         "monogenic": 10, "mendelian_heterogeneous": 10}
MODEL_CHECK_OUT = os.path.join(frame.REPO, "report", "audits", "disease_genetics_check_model.json")


def landscape_terms() -> pd.DataFrame:
    return pd.read_csv(os.path.join(frame.REPO, "report", "output", "disease_landscape", "terms.csv"))


def check_model(_args) -> None:
    """The blind second reading (CHECK_TASK) of a seeded sample of distinct diseases whose final class only the model
    gave (basis model), with agreement against that final class for this group on its own."""
    t = landscape_terms()
    pool = t[t.distinct & t.basis.eq("model")]
    sample = pd.concat([pool[pool.genetics.eq(c)].sample(min(n, int(pool.genetics.eq(c).sum())),
                                                         random_state=CHECK_SEED)
                        for c, n in MODEL_CHECK_PER_CLASS.items()])
    it = items()
    keys = [k for k in sample.mondo_id if k in it]
    run_id = llm.run(CHECK_TASK, {k: it[k] for k in keys})
    second = {k: o["class"] for k, _, o in llm.decisions(run_id)}
    final = dict(zip(sample.mondo_id, sample.genetics))
    out = {"task": CHECK_TASK.name, "run": str(run_id), "seed": CHECK_SEED, "pool": int(len(pool)),
           "per_class": MODEL_CHECK_PER_CLASS, **agreement({k: final[k] for k in second}, second)}
    with open(MODEL_CHECK_OUT, "w") as f:
        json.dump(out, f, indent=1)
    print(json.dumps({k: out[k] for k in ("pool", "n", "agreement", "kappa")}),
          {c: (v["n"], round(v["confirmed"], 2), v["instead"]) for c, v in out["per_class"].items() if v["n"]})


def check_run(_args) -> None:
    it = items()
    first = {k: o for k, o in zip(*[llm.latest_decisions(TASK.name, TASK.prompt_version)[c]
                                   for c in ("key", "parsed_output")]) if k in it}
    keys = check_sample(first)
    run_id = llm.run(CHECK_TASK, {k: it[k] for k in keys})
    second = {k: o["class"] for k, _, o in llm.decisions(run_id)}
    out = {"task": CHECK_TASK.name, "model": CHECK_TASK.model, "run": str(run_id), "seed": CHECK_SEED,
           "per_class": CHECK_PER_CLASS, **agreement({k: first[k]["class"] for k in keys}, second)}
    os.makedirs(os.path.dirname(CHECK_OUT), exist_ok=True)
    with open(CHECK_OUT, "w") as f:
        json.dump(out, f, indent=1)
    print(json.dumps({k: out[k] for k in ("n", "agreement", "kappa")}),
          {c: round(v["confirmed"], 2) for c, v in out["per_class"].items()})


HUMAN_TERMS_SQL = """SELECT t.term_id AS mondo_id, t.label FROM preclin.ontology_term t
               WHERE t.ontology = 'MONDO' AND NOT t.is_obsolete
                 AND EXISTS (SELECT 1 FROM preclin.ontology_ancestor a WHERE a.ontology = 'MONDO'
                             AND a.term_id = t.term_id AND a.ancestor_id = 'MONDO:0000001')
                 AND NOT EXISTS (SELECT 1 FROM preclin.ontology_ancestor a WHERE a.ontology = 'MONDO'
                                 AND a.term_id = t.term_id AND a.ancestor_id = %s)"""
# Every class a human disease term takes in preclin.disease_class
CLASS_OF_DISEASE = ["chromosomal", "monogenic", "mendelian_heterogeneous", "mendelian_gene_unknown",
            "complex_with_monogenic_forms", "complex", "acquired", "cancer", "infectious", "grouping", "unclassified"]
# MONDO's chromosomal disorder (aneuploidies, deletions, duplications) and sex chromosome disorder of sex development,
# which holds Turner syndrome outside the first
CHROMOSOMAL_ROOTS = ("MONDO:0019040", "MONDO:0017975")
ACQUIRED_GENOME = {"cancer": ("MONDO:0004992", "oncology"), "infectious": ("MONDO:0005550", "infectious_disease")}
APART_SQL = """SELECT DISTINCT term_id AS mondo_id FROM preclin.ontology_ancestor
               WHERE ontology = 'MONDO' AND ancestor_id = %s
               UNION SELECT mondo_id FROM preclin.mondo_bio_area WHERE bio_area = %s"""
# MONDO's autosomal dominant, autosomal recessive, X-linked and Y-linked diseases and its hereditary neoplastic
# syndromes: a cancer under any of them is an inherited predisposition syndrome
INHERITED_ROOTS = ("MONDO:0000426", "MONDO:0006025", "MONDO:0000425", "MONDO:0000428", "MONDO:0015356")
DESCENDANTS_SQL = "SELECT ancestor_id AS mondo_id, term_id AS descendant FROM preclin.ontology_ancestor WHERE ontology = 'MONDO'"
CURATED_SQL = """SELECT mondo_id, status, genes FROM preclin.curated_disease_genetics
                 UNION ALL SELECT mondo_id, 'gene_known', ARRAY[symbol] FROM preclin.mondo_causal_gene"""


COMMON = ("complex", "complex_with_monogenic_forms", "acquired")
CHROMOSOMAL_SQL = """SELECT term_id AS mondo_id FROM preclin.ontology_ancestor
                     WHERE ontology = 'MONDO' AND ancestor_id = ANY(%s)"""
SUBSET_SQL = "SELECT mondo_id, subset FROM preclin.mondo_subset WHERE subset = ANY(%s)"
GROUPING_SUBSETS = ("disease_grouping", "ordo_group_of_disorders")  # MONDO's marks of a category of diseases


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


def disease_class(t: pd.DataFrame) -> pd.DataFrame:
    """The class (CLASS_OF_DISEASE) of each term (t: mondo_id) and its basis: curated where OMIM, HPO, Orphanet or MONDO's causal genes
    say anything about it or its subtypes (curated_class), else the class pipeline.disease_genetics classify gave it
    (model). A term filed under infection (ACQUIRED_GENOME) is infectious unless the infection check read it as not an
    infection, in which case it takes the genetic rules like any other disease."""
    acquired_genome = {c: set(frame.query(APART_SQL, args).mondo_id) for c, args in ACQUIRED_GENOME.items()}
    inherited = set(frame.query(CHROMOSOMAL_SQL, (list(INHERITED_ROOTS),)).mondo_id)
    groupings = set(frame.query(SUBSET_SQL, (list(GROUPING_SUBSETS),)).mondo_id)
    chromosomal = set(frame.query(CHROMOSOMAL_SQL, (list(CHROMOSOMAL_ROOTS),)).mondo_id)
    d = llm.latest_decisions(TASK.name, TASK.prompt_version)
    model = {k: o["class"] for k, o in zip(d.key, d.parsed_output)}
    infection_read = set(llm.latest_decisions(INFECTION_TASK.name, INFECTION_TASK.prompt_version).key)
    non_infections = not_infections()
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
        if m in acquired_genome["infectious"] and m not in non_infections:
            out.append(("infectious", "model" if m in infection_read else "curated"))
            continue
        if m in chromosomal:
            out.append(("chromosomal", "curated"))
            continue
        cur = curated_class(statuses.get(m, set()), genes.get(m, set()), subtype.get(m, set()), model.get(m))
        if not cur and m in inherited and m not in model:  # an inherited cancer syndrome no curated gene names
            cur = "mendelian_gene_unknown"
        out.append((cur, "curated") if cur else (model.get(m, "unclassified"), "model" if m in model else "none"))
    return pd.DataFrame(out, columns=["genetics", "basis"], index=t.index)

CLASS_METHOD = "disease_class@v2"


def classes(_args) -> None:
    """preclin.disease_class: the class of every human MONDO disease term (disease_class), replacing the table."""
    t = frame.query(HUMAN_TERMS_SQL, (NON_HUMAN_ROOT,))
    t[["class", "basis"]] = disease_class(t)
    release = frame.query("SELECT max(mondo_release) AS r FROM preclin.mondo_subset").r.iloc[0]
    with llm.connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM preclin.disease_class")
        execute_values(cur, "INSERT INTO preclin.disease_class (mondo_id, class, basis, mondo_release, method_id) VALUES %s",
                       [(m, c, b, release, CLASS_METHOD) for m, c, b in zip(t.mondo_id, t["class"], t.basis)])
        conn.commit()
    print(t["class"].value_counts().reindex(CLASS_OF_DISEASE, fill_value=0).to_string())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    sub.add_parser("genes").set_defaults(fn=genes)
    sub.add_parser("curated").set_defaults(fn=curated)
    sub.add_parser("classify").set_defaults(fn=classify)
    sub.add_parser("check").set_defaults(fn=check_run)
    sub.add_parser("check-orphan").set_defaults(fn=check_orphan)
    sub.add_parser("check-model").set_defaults(fn=check_model)
    sub.add_parser("check-registries").set_defaults(fn=check_registries)
    sub.add_parser("review-sheet").set_defaults(fn=review_sheet)
    sub.add_parser("infection-check").set_defaults(fn=infection_check)
    sub.add_parser("classes").set_defaults(fn=classes)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
