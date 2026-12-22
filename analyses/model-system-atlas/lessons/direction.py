"""Which way each compared efficacy prediction of the atlas pointed, and for a tile whose model said yes and matched,
whether the class's definitive efficacy trial agreed.

    .venv/bin/python analyses/model-system-atlas/lessons/direction.py direction  # LLM (task atlas_efficacy_direction)
                                                    #   -> efficacy_direction.csv: yes, no or unclear, read by lessons.py
    .venv/bin/python analyses/model-system-atlas/lessons/direction.py outcome    # LLM with web search (task
                                                    #   atlas_efficacy_outcome) -> efficacy_outcome.csv, per tile whose
                                                    #   efficacy headline matched a yes: definitive, surrogate_only,
                                                    #   stopped_other or pending

The atlas stores whether a model's efficacy prediction matched patients (same, contra), not which way it pointed,
and a model whose own data said a drug would fail and was right is as matched as one that said it would work. Each
compared efficacy track is read from its latest entry: the model, the drug, the entry's summary, note and reason.

A matched yes means the model agreed with the first patient readout it was compared against, often a Phase 2 or
surrogate endpoint. outcome asks what the class's definitive efficacy evidence in the disease then showed, so a
class whose efficacy held and that stopped for safety, dose or business reasons stays a correct efficacy prediction,
and one whose surrogate matched while its definitive efficacy trial failed is set apart.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from pipeline import llm  # noqa: E402
import lessons  # noqa: E402

OUT = os.path.join(HERE, "efficacy_direction.csv")
DIRECTIONS = ("yes", "no", "unclear")
SYSTEM = """You read one record from an atlas comparing preclinical model systems with what later happened in patients, for one drug class in one disease.

Say which way the model's efficacy prediction pointed before the patient result:
- yes: the model's data said the drug (or class) would work in the disease, the readout would improve, or the effect would reach the bar a class drug cleared.
- no: the model's data said the drug would not work, the effect would be absent, too small, below the class bar, or limited to a subgroup that excludes the patients tested.
- unclear: the record does not say which way the model pointed.

The record also says whether the prediction matched patients (matched) or failed (contradicted); use it only to understand the record, not to decide the direction. A model that predicted failure and was matched is "no"; one that predicted success and was contradicted is "yes".
reason: one sentence."""
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["direction", "reason"],
          "properties": {"direction": {"type": "string", "enum": list(DIRECTIONS)}, "reason": {"type": "string"}}}


def render(p: dict) -> str:
    lines = [f"Disease: {p['disease']}", f"Drug class: {p['mechanism']}", f"Model system: {p['model']}",
             f"Drug: {p['drug']}", f"Outcome of the comparison: {p['status']}"]
    lines += [f"{k.capitalize()}: {p[k]}" for k in ("summary", "magnitude", "note", "reason") if p.get(k)]
    return "\n".join(lines)


TASK = llm.Task(name="atlas_efficacy_direction", prompt_version="v1", schema_version="v1", system=SYSTEM,
                schema=SCHEMA, render=render, subject_type="atlas_track", model="claude-sonnet-5", effort="low",
                max_tokens=1000)


def key(slug: str, modality: str, track_id: str) -> str:
    return f"{slug}|{modality}|{track_id}"


def items(t: pd.DataFrame, tiles: pd.DataFrame) -> dict[str, dict]:
    """One item per compared efficacy track (lessons.tracks), from its latest entry."""
    c = t[t.question.eq("efficacy") & t.compared]
    names = tiles.set_index("slug")[["disease", "mechanism"]]
    text = lambda v: v if isinstance(v, str) and v.strip() else None  # noqa: E731
    return {key(r.slug, r.modality, r.track_id): {
        "disease": names.loc[r.slug, "disease"], "mechanism": names.loc[r.slug, "mechanism"], "model": r.model,
        "drug": r.drug, "status": "matched" if r.matched else "contradicted", "summary": text(r.short),
        "magnitude": text(r.magnitude), "note": text(r.note), "reason": text(r.reason)} for r in c.itertuples()}


OUTCOME_OUT = os.path.join(HERE, "efficacy_outcome.csv")
GLANCE = os.path.join(os.path.dirname(HERE), "glance.csv")
OUTCOMES = ("definitive", "surrogate_only", "stopped_other", "pending")
OUTCOME_SYSTEM = """You check what became of a drug class after a preclinical model correctly predicted an early efficacy readout in patients.

You are given a disease, a drug class (a mechanism), the model, the drug and the patient readout the model matched, with its year. Search the web where needed, then say what the class's definitive efficacy evidence in this disease showed, up to today:
- definitive: a pivotal, Phase 3 or outcome trial, or an approval by any regulator for this disease, confirmed efficacy for a drug of the class.
- surrogate_only: the matched readout was an early or surrogate endpoint, and the class's definitive efficacy trial in this disease then failed to show efficacy.
- stopped_other: the class was stopped or not pursued in this disease for safety, tolerability, dosing, commercial or strategic reasons, without a failed definitive efficacy trial.
- pending: no definitive efficacy trial has read out yet, or one is under way.

reason: one or two sentences naming the trial, approval or decision and its year."""
OUTCOME_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["outcome", "reason"],
                  "properties": {"outcome": {"type": "string", "enum": list(OUTCOMES)}, "reason": {"type": "string"}}}


def outcome_render(p: dict) -> str:
    return (f"Disease: {p['disease']}\nDrug class: {p['mechanism']}\nModel: {p['model']}\nDrug: {p['drug']}\n"
            f"Matched patient readout ({p['year']}): {p['readout']}")


OUTCOME_TASK = llm.Task(name="atlas_efficacy_outcome", prompt_version="v1", schema_version="v1",
                        system=OUTCOME_SYSTEM, schema=OUTCOME_SCHEMA, render=outcome_render, subject_type="atlas_tile",
                        model="claude-opus-5-5", effort="medium", max_tokens=12000,
                        tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 4}])


def outcome_items(glance_csv: str = GLANCE, direction_csv: str = OUT) -> dict[str, dict]:
    """One item per tile whose efficacy headline matched (glance.csv) on a track whose model said yes
    (efficacy_direction.csv)."""
    g = pd.read_csv(glance_csv, keep_default_na=False)
    g = g[g.question.eq("efficacy") & g.status.eq("same")].drop_duplicates("slug")
    d = pd.read_csv(direction_csv, keep_default_na=False).drop_duplicates(["slug", "track_id"])
    d = d.set_index(["slug", "track_id"]).direction
    g = g[[d.get((s, k)) != "no" for s, k in zip(g.slug, g.track_id)]]
    return {r.slug: {"disease": r.disease, "mechanism": r.mechanism, "model": r.model, "drug": r.drug,
                     "year": int(float(r.year)) if r.year else "", "readout": r.short} for r in g.itertuples()}


def outcome(tier: str = "main") -> None:
    here = lessons.glance.TIERS[tier][1]
    paths = (GLANCE, OUT, OUTCOME_OUT) if tier == "main" else tuple(
        os.path.join(here, name) for name in ("glance.csv", "efficacy_direction.csv", "efficacy_outcome.csv"))
    it = outcome_items(paths[0], paths[1])
    decided = llm.decisions(llm.run(OUTCOME_TASK, it))
    rows = [{"slug": k, "outcome": o["outcome"], "reason": o["reason"]} for k, _, o in decided]
    pd.DataFrame(rows).sort_values("slug").to_csv(paths[2], index=False)
    print(f"tiles={len(it)} decided={len(decided)} {dict(Counter(r['outcome'] for r in rows))}")


def direction(tier: str = "main") -> None:
    e, tiles = lessons.glance.load(tier)
    out = OUT if tier == "main" else os.path.join(lessons.glance.TIERS[tier][1], "efficacy_direction.csv")
    it = items(lessons.tracks(e, tiles), tiles)
    decided = llm.decisions(llm.run(TASK, it))
    rows = [{"slug": k.split("|")[0], "modality": k.split("|")[1], "track_id": k.split("|", 2)[2],
             "direction": o["direction"]} for k, _, o in decided]
    pd.DataFrame(rows).sort_values(["slug", "track_id"]).to_csv(out, index=False)
    print(f"tracks={len(it)} decided={len(decided)} {dict(Counter(r['direction'] for r in rows))}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["direction", "outcome"])
    ap.add_argument("--tier", choices=list(lessons.glance.TIERS), default="main",
                    help="second: the two-program tier, written under ../second_tier/")
    a = ap.parse_args()
    {"direction": direction, "outcome": outcome}[a.command](a.tier)


if __name__ == "__main__":
    main()
