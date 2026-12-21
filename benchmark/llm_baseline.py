"""A language-model baseline for the target-selection benchmark: a probability with reasons in plain language, a probe
of whether the model already knows the outcome, and a reading of each rationale for knowledge from after the date.

    python -m benchmark.llm_baseline

Pairs: every labelled test pair, and a seeded sample of DEV_SAMPLE labelled dev pairs (advanced outcome).
- PREDICT: the model is told the decision date (the pair's first_entry) and asked to reason only from what was known
  before it: the probability that a drug acting on the target reaches Phase 3 or approval for the disease within
  ADVANCE_YEARS, with a rationale and the dated evidence it rests on.
- RECALL: the same model, with no date, is asked what it knows happened: whether a drug acting on the target has
  reached Phase 3 or approval for the disease. A model that recalls outcomes cannot be scored as if it predicted them.
- LEAK: a second reading of each PREDICT rationale: whether it names any event, result or approval dated on or after
  the decision date.

Writes benchmark/submissions/llm_<model>.csv (pair_id, score, rationale), llm_<model>_blind.csv (only pairs the model
does not recall reaching Phase 3 or approval, does not say it knows the outcome of, and whose rationale shows no
hindsight) and benchmark/output/llm_<model>.csv with every answer.
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

from benchmark.baselines import OUTPUT, SUBMISSIONS
from benchmark.release import ADVANCE_YEARS, OUT as RELEASE
from benchmark.score import SEED
from pipeline import llm

MODEL = "claude-sonnet-5"
DEV_SAMPLE = 600

PREDICT_SYSTEM = f"""You assess drug-target hypotheses as an expert in translational biology would have on a given date.

You are given a human gene, a disease and a decision date: the day a company first took a drug acting on that gene into a Phase 2 or Phase 3 trial for that disease. Reason only from what was published or known before the decision date. Do not use anything you know about events on or after it, including how this or any other trial on the target turned out; if you know the outcome, set it aside and say so in aware_of_outcome.

Estimate the probability that some drug acting on this gene reaches Phase 3 or FDA approval for this disease within {ADVANCE_YEARS} years of the decision date. Around one in eight such hypotheses does.

rationale: two to four sentences on why, naming the kinds of evidence (human genetics, animal models, patient tissue, earlier drugs and so on) and how strong they were by the decision date.
evidence: up to five pieces of evidence the rationale rests on, each with the year it became known."""

RECALL_SYSTEM = """You say what you know about the clinical history of a drug target in a disease, from memory.

Given a human gene and a disease, say whether any drug acting on the gene has reached a Phase 3 trial or FDA approval for the disease. Answer "yes" or "no" only when you know; otherwise answer "unsure"."""

LEAK_SYSTEM = """You check a forecast for hindsight.

You are given a decision date and a rationale written as if on that date. Say whether the rationale names or relies on any event, trial result, approval, publication or other fact dated on or after the decision date. Answer "yes" only when it does, quoting the words."""

def check_probability(o: dict) -> None:
    if not 0 <= o["probability"] <= 1:
        raise ValueError(f"probability {o['probability']} outside 0-1")


PREDICT = llm.Task(
    name="benchmark_target_prediction", prompt_version="v1", schema_version="v1", system=PREDICT_SYSTEM,
    schema={"type": "object", "additionalProperties": False,
            "required": ["probability", "rationale", "evidence", "aware_of_outcome"],
            "properties": {"probability": {"type": "number"}, "rationale": {"type": "string"},
                           "evidence": {"type": "array", "items": {
                               "type": "object", "additionalProperties": False, "required": ["what", "year"],
                               "properties": {"what": {"type": "string"}, "year": {"type": "integer"}}}},
                           "aware_of_outcome": {"type": "boolean"}}},
    render=lambda p: f"Gene: {p['symbol']} ({p['ensembl_id']})\nDisease: {p['disease']}\nDecision date: {p['date']}",
    subject_type="target_disease", model=MODEL, effort="low", max_tokens=3000,
    validate=lambda p, o: check_probability(o))

RECALL = llm.Task(
    name="benchmark_target_recall", prompt_version="v1", schema_version="v1", system=RECALL_SYSTEM,
    schema={"type": "object", "additionalProperties": False, "required": ["answer", "drug"],
            "properties": {"answer": {"type": "string", "enum": ["yes", "no", "unsure"]},
                           "drug": {"type": "string"}}},
    render=lambda p: f"Gene: {p['symbol']} ({p['ensembl_id']})\nDisease: {p['disease']}",
    subject_type="target_disease", model=MODEL, effort="low", max_tokens=2000)

LEAK = llm.Task(
    name="benchmark_rationale_hindsight", prompt_version="v1", schema_version="v1", system=LEAK_SYSTEM,
    schema={"type": "object", "additionalProperties": False, "required": ["hindsight", "quote"],
            "properties": {"hindsight": {"type": "string", "enum": ["yes", "no"]}, "quote": {"type": "string"}}},
    render=lambda p: f"Decision date: {p['date']}\n\nRationale:\n{p['rationale']}\n\nEvidence cited:\n"
                     + "\n".join(f"- {e['what']} ({e['year']})" for e in p["evidence"]),
    subject_type="target_disease", model=MODEL, effort="low", max_tokens=2000)


def sample() -> pd.DataFrame:
    p = pd.read_csv(os.path.join(RELEASE, "pairs.csv"))
    labelled = {s: set(pd.read_csv(os.path.join(RELEASE, f"labels_{s}.csv")).dropna(subset=["advanced"]).pair_id)
                for s in ("dev", "test")}
    dev = p[p.pair_id.isin(labelled["dev"])].sample(DEV_SAMPLE, random_state=SEED)
    return pd.concat([dev, p[p.pair_id.isin(labelled["test"])]], ignore_index=True)


def run(task: llm.Task, items: dict[str, dict]) -> dict[str, dict]:
    return {k: o for k, _, o in llm.decisions(llm.run(task, items))}


def main() -> None:
    s = sample()
    base = {r.pair_id: {"symbol": r.symbol, "ensembl_id": r.ensembl_id, "disease": r.disease} for r in s.itertuples()}
    pred = run(PREDICT, {k: {**v, "date": d} for (k, v), d in zip(base.items(), s.first_entry)})
    recall = run(RECALL, base)
    date = dict(zip(s.pair_id, s.first_entry))
    leak = run(LEAK, {k: {"date": date[k], "rationale": o["rationale"], "evidence": o["evidence"]}
                      for k, o in pred.items()})
    out = pd.DataFrame([{"pair_id": k, "split": sp, "score": pred[k]["probability"],
                         "rationale": pred[k]["rationale"], "aware_of_outcome": pred[k]["aware_of_outcome"],
                         "recall": recall.get(k, {}).get("answer"), "recall_drug": recall.get(k, {}).get("drug"),
                         "hindsight": leak.get(k, {}).get("hindsight"), "hindsight_quote": leak.get(k, {}).get("quote")}
                        for k, sp in zip(s.pair_id, s.split) if k in pred])
    name = f"llm_{MODEL.replace('-', '_')}"
    os.makedirs(OUTPUT, exist_ok=True)
    out.to_csv(os.path.join(OUTPUT, f"{name}.csv"), index=False)
    out[["pair_id", "score", "rationale"]].to_csv(os.path.join(SUBMISSIONS, f"{name}.csv"), index=False)
    blind = out[out.recall.ne("yes") & out.hindsight.eq("no") & ~out.aware_of_outcome.astype(bool)]
    blind[["pair_id", "score", "rationale"]].to_csv(os.path.join(SUBMISSIONS, f"{name}_blind.csv"), index=False)
    print(out.groupby("split")[["aware_of_outcome"]].mean().join(
        out.groupby("split").recall.value_counts(normalize=True).unstack()).join(
        out.groupby("split").hindsight.apply(lambda h: float(np.mean(h.eq("yes"))))).round(3).to_string())


if __name__ == "__main__":
    main()
