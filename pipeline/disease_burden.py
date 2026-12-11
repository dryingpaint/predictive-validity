"""The burden of each disease drugs were tried for: the WHO Global Health Estimates cause it falls under.

    python -m pipeline.disease_burden classify   # LLM: every MONDO disease with a drug program, and every distinct
                                                 #   disease of the landscape (report.disease_landscape terms.csv),
                                                 #   -> one GHE cause
                                                 #   (task disease_ghe_cause; decisions only, read by
                                                 #   report.disease_burden)
    python -m pipeline.disease_burden replace    # LLM: the diseases classify placed under no cause, placed again
                                                 #   with SYNDROME_RULE (task disease_ghe_cause v2)
    python -m pipeline.disease_burden share      # LLM: per GHE cause, the share of its DALYs each of its distinct
                                                 #   diseases carries (task ghe_cause_share)

GHE file (GHE_FILE): WHO Global Health Estimates 2021, DALYs by cause, global, both sexes, all ages, year 2021
(https://cdn.who.int/media/docs/default-source/gho-documents/global-health-estimates/ghe2021_daly_global_new.xlsx,
sheet "Global 2021", column "Both sexes, Total (all ages)"), downloaded 2026-12-06: its most detailed causes, which
sum to all-cause DALYs. Cause names are WHO's as published. WHO publishes the estimates under CC BY-NC-SA 3.0 IGO.

A GHE cause is broad (ischaemic heart disease, other neurological conditions), a MONDO disease narrow, so each disease
is placed under the one cause whose burden it is part of, or none when GHE counts it nowhere (a symptom, a procedure,
a state such as obesity that GHE counts through the diseases it causes).

GHE gives no burden below its causes, and a cause often holds one common disease beside hundreds of rare ones (other
hearing loss: age-related hearing loss and some 250 inherited deafnesses). So share asks, per cause with more than one
distinct disease, which of them carry its burden and roughly what share each, the rest spread evenly over the others.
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


# The rule of the second pass (replace), for the diseases the first placed under no cause
SYNDROME_RULE = """ A disease that affects several organs is not a grouping that spans several causes: an inherited or congenital syndrome goes under its main organ's cause, else under Other congenital anomalies (Other chromosomal anomalies for a chromosomal disorder); a rare disease of a group with no cause of its own goes under that group's "Other ..." cause. Choose {NONE} only for a symptom, sign, procedure, state or grouping as above."""


def system(c: pd.DataFrame, second: bool = False) -> str:
    listing = "\n".join(f"{r.code}: {r.cause} ({r.group})" if isinstance(r.group, str) else f"{r.code}: {r.cause}"
                        for r in c.itertuples())
    return f"""You place a human disease under the cause of the WHO Global Health Estimates (GHE) whose burden it is part of, for a study weighting drug development by disease burden.

Choose the one GHE cause below that counts this disease's burden: the cause the disease is, is a subtype or form of, or is a complication counted under (diabetic retinopathy under diabetes mellitus; HER2-positive breast carcinoma under breast cancer; myocardial infarction under ischaemic heart disease; a rare inherited anaemia under other haemoglobinopathies and haemolytic anaemias). Use an "Other ..." cause for a disease of that group with no cause of its own. Choose {NONE} when GHE counts the disease under no cause: a symptom or sign, a procedure or its complication, a state counted through the diseases it causes (obesity, hypercholesterolaemia, hypertension), a disease grouping that spans several causes, or a disease outside human health.{SYNDROME_RULE.format(NONE=NONE) if second else ""}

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


def task(second: bool = False) -> llm.Task:
    c = causes()
    return llm.Task(name="disease_ghe_cause", prompt_version="v2" if second else "v1", schema_version="v1",
                    system=system(c, second),
                    schema={"type": "object", "additionalProperties": False, "required": ["code", "reason"],
                            "properties": {"code": {"type": "integer"}, "reason": {"type": "string"}}},
                    render=render, subject_type="mondo_disease", validate=check(set(c.code)),
                    model="claude-sonnet-5", effort="low", max_tokens=1000)


LANDSCAPE_TERMS = os.path.join(frame.REPO, "report", "output", "disease_landscape", "terms.csv")
DISEASES_SQL = """SELECT o.term_id AS mondo_id, o.label, left(o.definition, 400) AS definition
                  FROM preclin.ontology_term o
                  WHERE o.ontology = 'MONDO' AND (o.term_id = ANY(%s)
                        OR EXISTS (SELECT 1 FROM preclin.dev_program p WHERE p.mondo_id = o.term_id))"""


TERMS_SQL = """SELECT term_id AS mondo_id, label, left(definition, 400) AS definition FROM preclin.ontology_term
               WHERE ontology = 'MONDO' AND term_id = ANY(%s)"""


def cause_of() -> pd.DataFrame:
    """The latest decision per MONDO disease: mondo_id, code (NONE for no cause); the second pass's (replace) where it
    re-placed a disease."""
    code = {}
    for version in ("v1", "v2"):
        d = llm.latest_decisions("disease_ghe_cause", version)
        code.update({k: o["code"] for k, o in zip(d.key, d.parsed_output)})
    return pd.DataFrame({"mondo_id": list(code), "code": list(code.values())})


def classify(_args) -> None:
    t = task()
    terms = pd.read_csv(LANDSCAPE_TERMS, usecols=["mondo_id", "distinct"])
    d = frame.query(DISEASES_SQL, (list(terms.mondo_id[terms.distinct]),))
    items = {m: {"mondo_id": m, "disease": label, **({"definition": df} if isinstance(df, str) and df else {})}
             for m, label, df in zip(d.mondo_id, d.label, d.definition)}
    run_id = llm.run(t, items)
    decided = llm.decisions(run_id)
    with llm.connect() as conn, conn.cursor() as cur:
        llm.record_method(cur, "disease_ghe_cause@v1",
                          "The GHE cause of each MONDO disease with a drug program or distinct in the landscape",
                          t.system, ["preclin.dev_program", "MONDO", GHE_FILE],
                          {"task": t.name, "model": t.model, "run": str(run_id)})
        conn.commit()
    named = {r.code: r.cause for r in causes().itertuples()} | {NONE: "none"}
    print(f"items={len(items)} decided={len(decided)}")
    print(dict(Counter(named[o["code"]] for _, _, o in decided).most_common(25)))


def replace(_args) -> None:
    """Place again, with SYNDROME_RULE, every disease the first pass placed under no cause."""
    t = task(second=True)
    first = llm.latest_decisions("disease_ghe_cause", "v1")
    ids = [k for k, o in zip(first.key, first.parsed_output) if o["code"] == NONE]
    d = frame.query(TERMS_SQL, (ids,))
    items = {m: {"mondo_id": m, "disease": label, **({"definition": df} if isinstance(df, str) and df else {})}
             for m, label, df in zip(d.mondo_id, d.label, d.definition)}
    run_id = llm.run(t, items)
    decided = llm.decisions(run_id)
    with llm.connect() as conn, conn.cursor() as cur:
        llm.record_method(cur, "disease_ghe_cause@v2", "The GHE cause of each disease the first pass placed under no "
                          "cause, with the syndrome rule", t.system, ["disease_ghe_cause@v1", GHE_FILE],
                          {"task": t.name, "model": t.model, "run": str(run_id)})
        conn.commit()
    print(f"items={len(items)} decided={len(decided)} still_none={sum(o['code'] == NONE for _, _, o in decided)}")


SHARE_SYSTEM = """You estimate how the disease burden (DALYs) of a WHO Global Health Estimates cause divides among the diseases placed under it, for a study weighting diseases by burden.

You are given a GHE cause, its global DALYs in 2021, and the distinct diseases placed under it (MONDO ids and names). Most such lists hold one or a few common diseases that carry nearly all the burden and many rare ones that carry very little.

shares: the diseases that each carry a notable part of the cause's burden, at most 15, each with your estimate of its percent of the cause's DALYs, largest first. Base it on prevalence, severity and mortality as known. A rare disease (prevalence below about 1 in 2,000) belongs here only if it is a major part of a cause that holds little else.
rest_percent: the percent left for all the diseases not in shares together; shares and rest_percent sum to 100.
reason: one sentence."""


def share_render(p: dict) -> str:
    diseases = "\n".join(f"{m}: {label}" for m, label in p["diseases"])
    return f"Cause: {p['cause']} ({p['group']})\nDALYs (2021): {p['dalys']:,}\n\nDiseases placed under it:\n{diseases}"


def share_check(p: dict, out: dict) -> None:
    ids = {m for m, _ in p["diseases"]}
    unknown = [s["mondo_id"] for s in out["shares"] if s["mondo_id"] not in ids]
    if unknown:
        raise ValueError(f"shares name diseases not under the cause: {unknown[:3]}")
    total = sum(s["percent"] for s in out["shares"]) + out["rest_percent"]
    if abs(total - 100) > 10:  # small slips are rescaled to 100 by shares()
        raise ValueError(f"shares sum to {total}")
    if len(out["shares"]) > 15 or len({s["mondo_id"] for s in out["shares"]}) < len(out["shares"]):
        raise ValueError("more than 15 shares, or a disease twice")


SHARE_TASK = llm.Task(
    name="ghe_cause_share", prompt_version="v1", schema_version="v1", system=SHARE_SYSTEM,
    schema={"type": "object", "additionalProperties": False, "required": ["shares", "rest_percent", "reason"],
            "properties": {"shares": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["mondo_id", "percent"],
                "properties": {"mondo_id": {"type": "string"}, "percent": {"type": "number"}}}},
                "rest_percent": {"type": "number"}, "reason": {"type": "string"}}},
    render=share_render, subject_type="ghe_cause", validate=share_check, model="claude-opus-5-5", effort="low",
    max_tokens=4000)


def distinct_under(c: pd.DataFrame) -> pd.DataFrame:
    """The landscape's distinct diseases with their GHE cause: mondo_id, label, code."""
    terms = pd.read_csv(LANDSCAPE_TERMS, usecols=["mondo_id", "label", "distinct"])
    t = terms[terms.distinct].merge(cause_of(), on="mondo_id")
    return t[t.code.isin(c.code)][["mondo_id", "label", "code"]]


def share(_args) -> None:
    c = causes()
    t = distinct_under(c)
    groups = {code: g for code, g in t.groupby("code") if len(g) > 1}
    items = {str(r.code): {"cause": r.cause, "group": r.group if isinstance(r.group, str) else "",
                           "dalys": int(r.dalys), "diseases": list(zip(groups[r.code].mondo_id, groups[r.code].label))}
             for r in c.itertuples() if r.code in groups}
    run_id = llm.run(SHARE_TASK, items)
    decided = llm.decisions(run_id)
    with llm.connect() as conn, conn.cursor() as cur:
        llm.record_method(cur, "ghe_cause_share@v1", "The share of each GHE cause's DALYs its diseases carry",
                          SHARE_SYSTEM, [GHE_FILE, "disease_ghe_cause@v1"],
                          {"task": SHARE_TASK.name, "model": SHARE_TASK.model, "run": str(run_id)})
        conn.commit()
    print(f"causes={len(items)} decided={len(decided)}")


def shares() -> pd.DataFrame:
    """Each distinct disease's share of its GHE cause's DALYs: mondo_id, code, share (0-1), summing to 1 over each
    cause. A disease alone under its cause takes all of it; the others take the share the cause's decision names, or
    an even part of its rest."""
    c = causes()
    t = distinct_under(c)
    d = llm.latest_decisions(SHARE_TASK.name, SHARE_TASK.prompt_version)
    named = {int(k): o for k, o in zip(d.key, d.parsed_output)}
    out = []
    for code, g in t.groupby("code"):
        o = named.get(code)
        if len(g) == 1 or o is None:
            out += [(m, code, 1 / len(g)) for m in g.mondo_id]
            continue
        total = sum(s["percent"] for s in o["shares"]) + o["rest_percent"]
        # A decision can name a disease that has since moved under another cause; its share joins the rest
        listed = {s["mondo_id"]: s["percent"] / total for s in o["shares"] if s["mondo_id"] in set(g.mondo_id)}
        others = len(g) - len(listed)
        rest = 1 - sum(listed.values())
        if not others:  # every disease is named; the rest goes back to them in proportion
            listed = {m: v / (1 - rest) for m, v in listed.items()}
        out += [(m, code, listed.get(m, rest / others if others else 0.0)) for m in g.mondo_id]
    return pd.DataFrame(out, columns=["mondo_id", "code", "share"])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("classify").set_defaults(fn=classify)
    sub.add_parser("replace").set_defaults(fn=replace)
    sub.add_parser("share").set_defaults(fn=share)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
