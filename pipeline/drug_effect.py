"""Whether each FDA-approved drug modifies the disease it is approved for or only treats its symptoms.

    python -m pipeline.drug_effect classify   # LLM (task approved_drug_effect): every approved program

Every program judged approved (preclin.dev_program_approval approved = 'yes') is read once, from the drug's name,
modality and primary targets with their actions, the disease's MONDO label and definition, and the approved use the
approval judge quoted. The answers stay in pv_evidence.llm_decision; readers take the latest with
effects() (report.genetic_effort: whether a disease had an approved disease-modifying drug when a program entered).
"""
from __future__ import annotations

import argparse

import pandas as pd

from pipeline import llm
from report import frame

SYSTEM = """You decide whether an FDA-approved drug modifies the disease it is approved for, or only relieves its symptoms.

Answer disease_modifying when the drug changes the course of the disease itself: it cures it, induces remission, slows, halts or reverses its progression or the damage it does, prevents the disease's own events (a statin preventing heart attacks, an anticoagulant preventing stroke in atrial fibrillation), replaces a missing gene product so the disease process is corrected or held in check (enzyme replacement, insulin in type 1 diabetes, factor VIII in haemophilia), or kills or suppresses the tumour or pathogen that causes it.
Answer symptomatic when the drug relieves symptoms or signs without changing the disease's course (a cholinesterase inhibitor in Alzheimer's disease, levodopa in Parkinson's disease, an antihistamine in allergic rhinitis, an analgesic, a sleep aid), including when it controls a measurement that is itself only a symptom.
Answer other when the drug is approved for diagnosis or imaging, anaesthesia, supportive care, or to prevent or treat the side effects of another treatment rather than the disease.

Judge the drug in this disease, not in general: the same drug can modify one disease and only relieve another. Judge by what the drug does in patients, as established by its approval and use, not by the hopes of its mechanism."""

SCHEMA = {"type": "object",
          "properties": {"effect": {"type": "string", "enum": ["disease_modifying", "symptomatic", "other"]},
                         "reason": {"type": "string"}},
          "required": ["effect", "reason"], "additionalProperties": False}


def render(p: dict) -> str:
    targets = "; ".join(p["targets"]) or "not resolved"
    return (f"Drug: {p['drug']} ({p['modality']})\nPrimary targets: {targets}\n"
            f"Disease: {p['disease']}\nDefinition: {p['definition'] or 'none given'}\n"
            f"Approved use: {p['approved_use']}")


TASK = llm.Task(name="approved_drug_effect", prompt_version="v1", schema_version="v1", system=SYSTEM, schema=SCHEMA,
                render=render, subject_type="dev_program", effort="low", max_tokens=2000)
METHOD = "approved_drug_effect@v1"
ITEMS_SQL = """SELECT p.program_id, m.name AS drug, m.modality, o.label AS disease, left(o.definition, 600) AS definition,
                      left(a.evidence, 800) AS approved_use,
                      array_remove(array_agg(DISTINCT t.symbol || ' (' || mt.action || ')'), NULL) AS targets
               FROM preclin.dev_program p
               JOIN preclin.dev_program_approval a USING (program_id)
               JOIN preclin.moiety m USING (moiety_id)
               JOIN preclin.ontology_term o ON o.term_id = p.mondo_id AND o.ontology = 'MONDO'
               LEFT JOIN preclin.moiety_target mt ON mt.moiety_id = p.moiety_id AND mt.is_primary
               LEFT JOIN public.targets t ON t.id = mt.target_id
               WHERE a.approved = 'yes'
               GROUP BY p.program_id, m.name, m.modality, o.label, o.definition, a.evidence"""


def items() -> dict[str, dict]:
    t = frame.query(ITEMS_SQL)
    return {str(r.program_id): {"drug": r.drug, "modality": r.modality or "unknown", "targets": sorted(r.targets),
                                "disease": r.disease, "definition": r.definition if isinstance(r.definition, str) else None,
                                "approved_use": r.approved_use}
            for r in t.itertuples()}


def effects() -> pd.Series:
    """program_id -> effect (disease_modifying, symptomatic or other), the latest decision of TASK."""
    d = llm.latest_decisions(TASK.name, TASK.prompt_version)
    return pd.Series([o["effect"] for o in d.parsed_output], index=d.key.astype(int), name="effect")


def classify(_args) -> None:
    run_id = llm.run(TASK, items())
    with llm.connect() as conn, conn.cursor() as cur:
        llm.record_method(cur, METHOD, "Whether an approved drug modifies its disease or treats its symptoms", SYSTEM,
                          ["preclin.dev_program_approval", "preclin.moiety", "preclin.moiety_target", "MONDO"],
                          {"task": TASK.name, "model": TASK.model, "run": str(run_id)})
        conn.commit()
    print(f"run {run_id}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("classify").set_defaults(fn=classify)
    args = parser.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
