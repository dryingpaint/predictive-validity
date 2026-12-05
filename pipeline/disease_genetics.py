"""Whether a disease has a defined genetic cause: MONDO's curated causal genes, and for every disease drugs were tried
for, its genetic architecture.

    python -m pipeline.disease_genetics genes      # MONDO release -> preclin.mondo_causal_gene
    python -m pipeline.disease_genetics classify   # LLM: genetic architecture of each tried disease (task
                                                   #   disease_genetic_cause; decisions only, read by
                                                   #   report.disease_landscape)

genes reads MONDO's has_material_basis_in_germline_mutation_in assertions: the curated single-gene cause of a
monogenic disease, mostly from OMIM. MONDO makes them on the specific monogenic form (Parkinson disease 2, autosomal
recessive juvenile), not on a parent term that is mostly common disease (Parkinson disease), and on some monogenic
diseases only through their subtypes (Duchenne muscular dystrophy). So the assertions classify a disease drugs were
never tried for, and classify asks an LLM for every disease with a drug program outside cancer and infectious disease,
whose somatic or pathogen causes are a different question. Each item shows the genes MONDO asserts for the disease and
its subtypes.
"""
from __future__ import annotations

import argparse
import re
import urllib.request
from collections import Counter

from psycopg2.extras import execute_values

from pipeline import llm
from report import frame

MONDO_URL = "http://purl.obolibrary.org/obo/mondo.obo"
RELATION = "has_material_basis_in_germline_mutation_in"
GENE = re.compile(r"identifiers\.org/hgnc/(\d+)(?:\s*\{source=\"([^\"]+)\"\})?\s*!\s*(\S+)")
# MONDO roots whose diseases are left out of classify: their causes are somatic (cancer) or a pathogen (infection)
APART_ROOTS = ("MONDO:0004992", "MONDO:0005550")
APART_AREAS = ("oncology", "infectious_disease")
SHOWN_GENES = 20  # MONDO-asserted genes listed in an item, the disease's own first

CLASSES = ("monogenic", "mendelian_heterogeneous", "complex_with_monogenic_forms", "complex", "acquired")
SYSTEM = """You classify the genetic architecture of a human disease, for a study of how many diseases have a defined genetic cause.

Choose one class:
- monogenic: essentially every case is caused by germline variants in one gene (cystic fibrosis: CFTR; sickle cell disease: HBB; Duchenne muscular dystrophy: DMD; haemophilia A: F8; Huntington disease: HTT; phenylketonuria: PAH; Gaucher disease: GBA1; spinal muscular atrophy: SMN1).
- mendelian_heterogeneous: inherited in a Mendelian way, each affected family's disease caused by one gene, but different genes in different families (retinitis pigmentosa, Charcot-Marie-Tooth disease, hereditary spastic paraplegia).
- complex_with_monogenic_forms: most cases are not caused by a single gene, but rare monogenic forms exist (Parkinson disease: LRRK2, SNCA, PRKN; Alzheimer disease: APP, PSEN1, PSEN2; familial hypercholesterolaemia within hypercholesterolaemia).
- complex: common or multifactorial, with no recognised monogenic form (major depressive disorder, osteoarthritis, essential hypertension).
- acquired: caused by an environmental, toxic, infectious, traumatic, autoimmune-trigger or other non-germline process, with no inherited form as such (drug-induced liver injury, burns, postoperative pain).

genes: HGNC symbols of the causal genes, at most five, most frequent first: the one gene for monogenic; the main genes for mendelian_heterogeneous and complex_with_monogenic_forms; empty for complex and acquired.
reason: one sentence.

The genes MONDO's curators assert as the germline cause of the disease or of its subtypes are listed as a guide; they are not a complete or exclusive list. Classify the disease as the name and MONDO id define it, not a subtype."""
SCHEMA = {"type": "object",
          "properties": {"class": {"type": "string", "enum": list(CLASSES)},
                         "genes": {"type": "array", "items": {"type": "string"}},
                         "reason": {"type": "string"}},
          "required": ["class", "genes", "reason"], "additionalProperties": False}


def check(_p: dict, out: dict) -> None:
    if out["class"] in ("monogenic", "mendelian_heterogeneous") and not out["genes"]:
        raise ValueError(f"{out['class']} without a gene")
    if out["class"] == "monogenic" and len(out["genes"]) > 1:
        raise ValueError(f"monogenic with {len(out['genes'])} genes")
    if len(out["genes"]) > 5:
        raise ValueError("more than five genes")


def render(p: dict) -> str:
    asserted = "\n".join(f"- {g}" for g in p["asserted"]) or "(none)"
    return f"Disease: {p['disease']} ({p['mondo_id']})\n\nMONDO-asserted causal genes of it or its subtypes:\n{asserted}"


TASK = llm.Task(name="disease_genetic_cause", prompt_version="v1", schema_version="v1", system=SYSTEM, schema=SCHEMA,
                render=render, subject_type="mondo_disease", validate=check, model="claude-sonnet-5", effort="low",
                max_tokens=1500)
METHOD = "disease_genetic_cause@v1"
GENES_METHOD = "mondo_causal_gene@v1"

TRIED_SQL = """SELECT DISTINCT p.mondo_id, o.label FROM preclin.dev_program p
               JOIN preclin.ontology_term o ON o.ontology = 'MONDO' AND o.term_id = p.mondo_id AND NOT o.is_obsolete
               LEFT JOIN preclin.mondo_bio_area a ON a.mondo_id = p.mondo_id
               WHERE coalesce(a.bio_area, '') <> ALL(%s)
                 AND NOT EXISTS (SELECT 1 FROM preclin.ontology_ancestor x WHERE x.ontology = 'MONDO'
                                 AND x.term_id = p.mondo_id AND x.ancestor_id = ANY(%s))"""
ASSERTED_SQL = """SELECT x.term_id = g.mondo_id AS own, x.term_id, g.symbol
                  FROM (SELECT term_id, term_id AS descendant FROM preclin.ontology_term WHERE ontology = 'MONDO'
                        UNION ALL SELECT ancestor_id, term_id FROM preclin.ontology_ancestor WHERE ontology = 'MONDO') x
                  JOIN preclin.mondo_causal_gene g ON g.mondo_id = x.descendant
                  WHERE x.term_id = ANY(%s)"""


def parse_obo(text: str) -> tuple[str, list[tuple[str, str, str, str | None]]]:
    """The release (data-version) and (mondo_id, HGNC id, symbol, source) of every non-obsolete MONDO term's
    has_material_basis_in_germline_mutation_in relationship."""
    release = next(line.split(": ", 1)[1].strip() for line in text.splitlines() if line.startswith("data-version:"))
    rows, term, obsolete = [], None, False
    pending: list[tuple[str, str, str, str | None]] = []
    for line in text.splitlines() + ["[Term]"]:
        if line.startswith("[Term]") or line.startswith("[Typedef]"):
            if term and not obsolete:
                rows += pending
            term, obsolete, pending = None, False, []
        elif line.startswith("id: "):
            term = line[4:].strip()
        elif line.startswith("is_obsolete: true"):
            obsolete = True
        elif term and term.startswith("MONDO:") and line.startswith(f"relationship: {RELATION} "):
            m = GENE.search(line)
            if m:
                pending.append((term, f"HGNC:{m.group(1)}", m.group(3), m.group(2)))
    return release, sorted(set(rows))


def genes(_args) -> None:
    with urllib.request.urlopen(MONDO_URL, timeout=600) as r:
        release, rows = parse_obo(r.read().decode())
    with llm.connect() as conn, conn.cursor() as cur:
        llm.record_method(cur, GENES_METHOD, "MONDO causal genes", __doc__, [MONDO_URL], {"relation": RELATION,
                                                                                        "release": release})
        cur.execute("DELETE FROM preclin.mondo_causal_gene")
        execute_values(cur, """INSERT INTO preclin.mondo_causal_gene (mondo_id, hgnc_id, symbol, source, mondo_release)
                               VALUES %s""", [(*r, release) for r in rows], page_size=5000)
        conn.commit()
    print(f"release={release} rows={len(rows)} diseases={len({r[0] for r in rows})}")


def items() -> dict[str, dict]:
    """One item per tried disease outside APART_ROOTS and APART_AREAS, with the MONDO-asserted genes of it and its
    subtypes (its own first, then the most frequent)."""
    tried = frame.query(TRIED_SQL, (list(APART_AREAS), list(APART_ROOTS)))
    asserted = frame.query(ASSERTED_SQL, (list(tried.mondo_id),))
    shown = {}
    for m, g in asserted.groupby("term_id"):
        own = list(dict.fromkeys(g[g.own].symbol))
        rest = [s for s, _ in Counter(g[~g.own].symbol).most_common() if s not in own]
        shown[m] = (own + rest)[:SHOWN_GENES]
    return {m: {"mondo_id": m, "disease": label, "asserted": shown.get(m, [])}
            for m, label in zip(tried.mondo_id, tried.label)}


def classify(_args) -> None:
    it = items()
    run_id = llm.run(TASK, it)
    decided = llm.decisions(run_id)
    with llm.connect() as conn, conn.cursor() as cur:
        llm.record_method(cur, METHOD, "Genetic architecture of each tried disease", SYSTEM,
                          ["preclin.dev_program", "preclin.mondo_causal_gene", "MONDO"],
                          {"task": TASK.name, "model": TASK.model, "run": str(run_id)})
        conn.commit()
    print(f"items={len(it)} decided={len(decided)} classes={dict(Counter(o['class'] for _, _, o in decided))}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    sub.add_parser("genes").set_defaults(fn=genes)
    sub.add_parser("classify").set_defaults(fn=classify)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
