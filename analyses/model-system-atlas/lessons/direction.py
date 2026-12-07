"""Which way each compared efficacy prediction of the atlas pointed: the model said the drug would work in patients
(yes), would not (no), or its record does not say (unclear).

    .venv/bin/python analyses/model-system-atlas/lessons/direction.py     # LLM (task atlas_efficacy_direction) ->
                                                                         #   efficacy_direction.csv, read by lessons.py

The atlas stores whether a model's efficacy prediction matched patients (same, contra), not which way it pointed,
and a model whose own data said a drug would fail and was right is as matched as one that said it would work. Each
compared efficacy track is read from its latest entry: the model, the drug, the entry's summary, note and reason.
"""
from __future__ import annotations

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


def main() -> None:
    e, tiles = lessons.store()
    it = items(lessons.tracks(e, tiles), tiles)
    decided = llm.decisions(llm.run(TASK, it))
    rows = [{"slug": k.split("|")[0], "modality": k.split("|")[1], "track_id": k.split("|", 2)[2],
             "direction": o["direction"]} for k, _, o in decided]
    pd.DataFrame(rows).sort_values(["slug", "track_id"]).to_csv(OUT, index=False)
    print(f"tracks={len(it)} decided={len(decided)} {dict(Counter(r['direction'] for r in rows))}")


if __name__ == "__main__":
    main()
