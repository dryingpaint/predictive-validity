"""What each development program's drug acts on, for its disease: a target in the disease's cause, a general target,
no single target, a pathogen, or unknown.

    python -m pipeline.target_role classify   # LLM: every program on a human disease whose drug acts on a human protein
                                              #   or whose target is not recorded (task program_target_role;
                                              #   decisions only, read by report.disease_landscape)

A drug's primary targets say what it binds, not why that protein was chosen. The same protein is a cause in one
disease and a general handle in another (TNF in rheumatoid arthritis; PD-1 in melanoma), so each drug-disease pair is
read on its own. Drugs recorded as acting on a pathogen or on no single target keep that record and are not read.
"""
from __future__ import annotations

import argparse
from collections import Counter

import pandas as pd

from pipeline import llm
from report import frame

ROLES = ("disease_target", "general_target", "no_single_target", "pathogen", "unknown")
SYSTEM = """You classify what a drug acts on in one disease, for a study of how often drug development rests on choosing a target that causes the disease.

Choose one role:
- disease_target: at least one of the drug's main targets is altered, overactive, deficient or specifically relied on in this disease, or in a defined subset of its patients, so acting on it addresses the disease's own mechanism. This includes a driver mutation or fusion in a cancer or a molecular subset of it (BCR-ABL in chronic myeloid leukaemia, mutant EGFR or KRAS G12C in lung cancer, BRAF V600E wherever it occurs, HER2 in HER2-positive breast cancer, the androgen receptor in prostate cancer); the missing or faulty product of a genetic disease (enzyme replacement in Gaucher disease, CFTR modulators in cystic fibrosis, SMN2 in spinal muscular atrophy, insulin in type 1 diabetes); and a protein on the causal path of a common disease (PCSK9 or HMGCR for LDL in coronary disease, TNF in rheumatoid arthritis, IL-4R in atopic dermatitis, IL-23 in psoriasis).
- general_target: the drug acts on human proteins, but none is specific to this disease's cause; the drug works through a protein that every dividing cell, immune response or physiological system uses, whatever caused the disease. Examples: fluorouracil on thymidylate synthase, topoisomerase poisons, tubulin drugs and proteasome inhibitors in cancer; checkpoint inhibitors and immune agonists (PD-1, PD-L1, CTLA-4, 4-1BB) that release the immune system; CAR-T cells, bispecifics, radiolabelled and conjugated antibodies that use a cell-surface or matrix marker (CD19, CD20, BCMA, CEA) to find cells; opioids, NSAIDs and paracetamol for pain; antiemetics; sedatives and anaesthetics; corticosteroids and calcineurin inhibitors as broad immunosuppression; and any drug tried in a disease its target has no known part in (a statin in sickle cell disease).
- no_single_target: the drug itself has no single molecular target: DNA-damaging agents (cisplatin, cyclophosphamide, temozolomide), cell products (stem cells, unmodified immune cells), nutrients, salts, fluids, herbal or traditional mixtures, physical, osmotic or detoxifying agents. Never use it for a drug that acts on a human protein, however unrelated that protein is to the disease.
- pathogen: the drug acts on a virus, bacterium, fungus or parasite, or is a vaccine against one.
- unknown: no target is recorded and you do not know how the drug works.

The drug's recorded targets and actions are given as a guide and may be missing or incomplete; use what you know about the drug. Decide for this disease: the same protein can be a disease_target in one disease and a general_target in another. When a drug has several targets, it is a disease_target if any main target is specific to the disease's cause.
reason: one sentence."""
SCHEMA = {"type": "object",
          "properties": {"role": {"type": "string", "enum": list(ROLES)}, "reason": {"type": "string"}},
          "required": ["role", "reason"], "additionalProperties": False}
METHOD = "program_target_role@v2"
# Target kinds whose programs are read; the others keep their recorded kind
READ_KINDS = ("human_protein", "unknown")
PROGRAMS_SQL = """SELECT DISTINCT p.moiety_id, p.mondo_id, m.name AS drug, m.modality, m.target_kind, o.label AS disease
                  FROM preclin.dev_program p JOIN preclin.moiety m USING (moiety_id)
                  JOIN preclin.ontology_term o ON o.ontology = 'MONDO' AND o.term_id = p.mondo_id"""
TARGETS_SQL = """SELECT mt.moiety_id, coalesce(t.symbol, t.name) AS target, mt.action
                 FROM preclin.moiety_target mt JOIN public.targets t ON t.id = mt.target_id WHERE mt.is_primary"""
SHOWN_TARGETS = 8


def render(p: dict) -> str:
    targets = "\n".join(f"- {t}" for t in p["targets"]) or "(none recorded)"
    return (f"Drug: {p['drug']} ({p['modality'] or 'modality not recorded'})\nDisease: {p['disease']}\n\n"
            f"Recorded main targets and actions:\n{targets}")


TASK = llm.Task(name="program_target_role", prompt_version="v2", schema_version="v2", system=SYSTEM, schema=SCHEMA,
                render=render, subject_type="moiety_disease", model="claude-sonnet-5", effort="low", max_tokens=1000)


def key(moiety_id, mondo_id) -> str:
    return f"{moiety_id}|{mondo_id}"


def items() -> dict[str, dict]:
    """One item per drug-disease pair whose drug's target kind is in READ_KINDS or not recorded."""
    p = frame.query(PROGRAMS_SQL)
    p = p[p.target_kind.isin(READ_KINDS) | p.target_kind.isna()]
    t = frame.query(TARGETS_SQL)
    shown = {m: [f"{r.target} ({r.action})" for r in g.itertuples()][:SHOWN_TARGETS] for m, g in t.groupby("moiety_id")}
    return {key(r.moiety_id, r.mondo_id): {"drug": r.drug, "modality": r.modality, "disease": r.disease,
                                           "targets": shown.get(r.moiety_id, [])}
            for r in p.itertuples()}


def roles() -> pd.DataFrame:
    """The latest decision per drug-disease pair: moiety_id, mondo_id, role."""
    d = llm.latest_decisions(TASK.name, TASK.prompt_version)
    ids = d.key.str.split("|", expand=True)
    return pd.DataFrame({"moiety_id": ids[0].astype(int), "mondo_id": ids[1],
                         "role": [o["role"] for o in d.parsed_output]})


def classify(_args) -> None:
    it = items()
    run_id = llm.run(TASK, it)
    decided = llm.decisions(run_id)
    with llm.connect() as conn, conn.cursor() as cur:
        llm.record_method(cur, METHOD, "What each program's drug acts on in its disease", SYSTEM,
                          ["preclin.dev_program", "preclin.moiety", "preclin.moiety_target"],
                          {"task": TASK.name, "model": TASK.model, "run": str(run_id)})
        conn.commit()
    print(f"items={len(it)} decided={len(decided)} roles={dict(Counter(o['role'] for _, _, o in decided))}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("classify").set_defaults(fn=classify)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
