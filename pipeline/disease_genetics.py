"""Whether a disease has a defined genetic cause: MONDO's curated causal genes, and for every disease drugs were tried
for, its genetic architecture.

    python -m pipeline.disease_genetics genes      # MONDO release -> preclin.mondo_causal_gene
    python -m pipeline.disease_genetics check      # a blind second reading (Opus, web search) of a seeded sample,
                                                   #   agreement per class -> report/audits/disease_genetics_check.json
    python -m pipeline.disease_genetics classify   # LLM: genetic architecture of every MONDO disease (task
                                                   #   disease_genetic_cause; decisions only, read by
                                                   #   report.disease_landscape)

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
from collections import Counter

from psycopg2.extras import execute_values

from pipeline import llm
from report import frame

MONDO_URL = "http://purl.obolibrary.org/obo/mondo.obo"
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
    """One item per MONDO disease outside APART_ROOTS and APART_AREAS, with its definition and the MONDO-asserted
    genes of it and its subtypes (its own first, then the most frequent)."""
    tried = frame.query(DISEASES_SQL, (list(APART_AREAS), list(APART_ROOTS), [NON_HUMAN_ROOT]))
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


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    sub.add_parser("genes").set_defaults(fn=genes)
    sub.add_parser("classify").set_defaults(fn=classify)
    sub.add_parser("check").set_defaults(fn=check_run)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
