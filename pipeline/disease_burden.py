"""The burden of each disease drugs were tried for: the WHO Global Health Estimates cause it falls under.

    python -m pipeline.disease_burden classify   # LLM: every MONDO disease with a drug program -> one GHE cause
                                                 #   (task disease_ghe_cause; decisions only, read by
                                                 #   report.disease_burden)

GHE file (GHE_FILE): WHO Global Health Estimates 2021, DALYs by cause, global, both sexes, all ages, year 2021
(https://cdn.who.int/media/docs/default-source/gho-documents/global-health-estimates/ghe2021_daly_global_new.xlsx,
sheet "Global 2021", column "Both sexes, Total (all ages)"), downloaded 2026-12-06: its most detailed causes, which
sum to all-cause DALYs. Cause names are WHO's as published. WHO publishes the estimates under CC BY-NC-SA 3.0 IGO.

A GHE cause is broad (ischaemic heart disease, other neurological conditions), a MONDO disease narrow, so each disease
is placed under the one cause whose burden it is part of, or none when GHE counts it nowhere (a symptom, a procedure,
a state such as obesity that GHE counts through the diseases it causes).
"""
from __future__ import annotations

import argparse
import os
from collections import Counter

import pandas as pd

from pipeline import llm
from report import frame

GHE_FILE = os.path.join(frame.REPO, "pipeline", "data", "ghe2021_daly_global.csv")
NONE = 0  # the code for a disease GHE counts under no cause


def causes() -> pd.DataFrame:
    """GHE_FILE: code, cause, group, dalys."""
    return pd.read_csv(GHE_FILE)


def system(c: pd.DataFrame) -> str:
    listing = "\n".join(f"{r.code}: {r.cause} ({r.group})" if isinstance(r.group, str) else f"{r.code}: {r.cause}"
                        for r in c.itertuples())
    return f"""You place a human disease under the cause of the WHO Global Health Estimates (GHE) whose burden it is part of, for a study weighting drug development by disease burden.

Choose the one GHE cause below that counts this disease's burden: the cause the disease is, is a subtype or form of, or is a complication counted under (diabetic retinopathy under diabetes mellitus; HER2-positive breast carcinoma under breast cancer; myocardial infarction under ischaemic heart disease; a rare inherited anaemia under other haemoglobinopathies and haemolytic anaemias). Use an "Other ..." cause for a disease of that group with no cause of its own. Choose {NONE} when GHE counts the disease under no cause: a symptom or sign, a procedure or its complication, a state counted through the diseases it causes (obesity, hypercholesterolaemia, hypertension), a disease grouping that spans several causes, or a disease outside human health.

GHE causes (code: cause (group)):
{listing}

reason: one sentence."""


def render(p: dict) -> str:
    definition = f"\nDefinition: {p['definition']}" if p.get("definition") else ""
    return f"Disease: {p['disease']} ({p['mondo_id']}){definition}"


def check(codes: set[int]):
    def validate(_p: dict, out: dict) -> None:
        if out["code"] != NONE and out["code"] not in codes:
            raise ValueError(f"code {out['code']} is not a GHE cause")
    return validate


def task() -> llm.Task:
    c = causes()
    return llm.Task(name="disease_ghe_cause", prompt_version="v1", schema_version="v1", system=system(c),
                    schema={"type": "object", "additionalProperties": False, "required": ["code", "reason"],
                            "properties": {"code": {"type": "integer"}, "reason": {"type": "string"}}},
                    render=render, subject_type="mondo_disease", validate=check(set(c.code)),
                    model="claude-sonnet-5", effort="low", max_tokens=1000)


DISEASES_SQL = """SELECT DISTINCT o.term_id AS mondo_id, o.label, left(o.definition, 400) AS definition
                  FROM preclin.dev_program p
                  JOIN preclin.ontology_term o ON o.ontology = 'MONDO' AND o.term_id = p.mondo_id"""


def cause_of() -> pd.DataFrame:
    """The latest decision per MONDO disease: mondo_id, code (NONE for no cause)."""
    d = llm.latest_decisions("disease_ghe_cause", "v1")
    return pd.DataFrame({"mondo_id": d.key, "code": [o["code"] for o in d.parsed_output]})


def classify(_args) -> None:
    t = task()
    d = frame.query(DISEASES_SQL)
    items = {m: {"mondo_id": m, "disease": label, **({"definition": df} if isinstance(df, str) and df else {})}
             for m, label, df in zip(d.mondo_id, d.label, d.definition)}
    run_id = llm.run(t, items)
    decided = llm.decisions(run_id)
    with llm.connect() as conn, conn.cursor() as cur:
        llm.record_method(cur, "disease_ghe_cause@v1", "The GHE cause of each MONDO disease with a drug program",
                          t.system, ["preclin.dev_program", "MONDO", GHE_FILE],
                          {"task": t.name, "model": t.model, "run": str(run_id)})
        conn.commit()
    named = {r.code: r.cause for r in causes().itertuples()} | {NONE: "none"}
    print(f"items={len(items)} decided={len(decided)}")
    print(dict(Counter(named[o["code"]] for _, _, o in decided).most_common(25)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("classify").set_defaults(fn=classify)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
