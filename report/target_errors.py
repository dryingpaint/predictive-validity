"""Why the wrong targets were wrong: each stop whose target was never validated in the disease is read from its
sources and labelled, by two coders and an adjudicator, for the inference the program rested on and the reason it
did not hold (report/audits/target_errors_rubric.md).

    python -m report.target_errors cohort          # the stops and what is stored for each
    python -m report.target_errors read [pilot]    # the reading of each stop's sources
    python -m report.target_errors label [pilot]   # two coders and the adjudicator
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np
import pandas as pd

from report import frame
from report import model_fidelity as mf
from report import model_markers as mm
from report.engaged_modes import engaged_modes

RUBRIC = os.path.join(frame.REPO, "report", "audits", "target_errors_rubric.md")
LABELS = os.path.join(frame.REPO, "report", "audits", "target_errors_labels.csv")
COHORT = os.path.join(mf.CACHE, "target_error_cohort.csv")
PILOT_SEED, PILOT_N = 20261214, 40
LEVELS = {
    "inference": ["patient_association", "model_other_trigger", "model_carrying_cause", "efficacy_other_disease",
                  "general_mechanism", "cause_in_subset", "human_causal_here", "not_stated"],
    "human_evidence": ["intervention", "genetic", "association", "none", "not_stated"],
    "error": ["consequence_or_marker", "redundant_or_bypassed", "subset_only", "pathway_not_driver_here",
              "model_specific", "wrong_direction_or_stage", "not_established"],
    "error_support": ["stated", "inferred", "none"]}
LABEL_SCHEMA = {"type": "object", "additionalProperties": False, "required": [*LEVELS, "reason"],
                "properties": {**{k: {"type": "string", "enum": v} for k, v in LEVELS.items()},
                               "reason": {"type": "string"}}}
FATE = {"worked_elsewhere_only": "a drug on this target is approved only in an unrelated disease",
        "worked_related": "a drug on this target is approved only in a related but different disease",
        "worked_here": "a drug on this target is approved in this disease, but that approval was judged not to show "
                       "that the target works here",
        "never_worked_single": "no drug on this target is approved in any disease; this was the only attempt here",
        "never_worked_tried_again": "no drug on this target is approved in any disease; others tried it here too",
        "no_target": "the drug has no resolved molecular target"}
PARTS = ("rationale", "human_evidence", "result", "explanation")
READ_SYSTEM = """You document why a drug target was tried in a disease and what is known about why it did not work \
there. You receive a stopped clinical program: the drug, its targets, the disease, the phase, what is stored about \
the stop, the target's approval record and the stored origin of the link between target and disease. Read the stored \
sources first (fetch them); search only for what they do not say. Prefer the program's own publications, the \
trial's results and reviews of the target in this disease.

Write four short paragraphs, each stating only what a source you read says:
- rationale: the evidence that linked the target to THIS disease before the trial (what kind of experiment or \
observation, in what system: patients' tissue, an animal model and how its disease was produced, cells, another \
disease where the drug works, human genetics).
- human_evidence: what was known IN PEOPLE, before the trial, about whether changing the target changes this disease.
- result: what trials of this target in this disease showed, and whether the drug was shown to reach and act on its \
target in patients.
- explanation: what published work says about why the target did not work in this disease. Write "none found" when \
no source addresses it; do not supply an explanation of your own.

Answer with one JSON object and nothing else: {"rationale": ..., "human_evidence": ..., "result": ..., \
"explanation": ..., "sources": [the URLs or identifiers you read]}."""
NO_READING = {**{p: "not found" for p in PARTS}, "sources": []}
ADJ_PREAMBLE = """Two coders labelled the stopped program below independently under the rubric that follows, and \
disagreed on at least one label. Read the reading, both coders' labels and reasons, and decide every label under \
the rubric. Your reason names which coder you followed on each disagreement and why.

"""


def reading_shape(out: dict) -> dict:
    return {**{p: str(out[p]) for p in PARTS}, "sources": [str(s) for s in out.get("sources", [])]}


def rubric() -> str:
    text = open(RUBRIC).read()
    return text[text.index("RUBRIC START") + len("RUBRIC START"):text.index("RUBRIC END")].strip()


def key_of(r) -> str:
    return f"{r.moiety_id}|{r.mondo_id}|{r.phase}"


def cohort() -> pd.DataFrame:
    """One row per stop whose target was never validated in the disease, with the text given to the reader."""
    h = engaged_modes()
    h = h[h["mode"].eq("not_causal")][["moiety_id", "mondo_id", "phase", "target_fate", "not_causal_basis"]]
    hist = frame.query("""SELECT moiety_id, mondo_id, phase, verdict_basis, comparison_basis, sources,
                                 comparison_sources FROM preclin.stop_target_history""")
    stop = frame.query("SELECT moiety_id, mondo_id, phase, explanation, sources AS stop_sources FROM preclin.stop")
    drug = frame.query("SELECT moiety_id, name FROM preclin.moiety")
    disease = frame.query("SELECT DISTINCT ON (mondo_id) mondo_id, mondo_label FROM preclin.indication "
                          "WHERE mondo_label IS NOT NULL ORDER BY mondo_id")
    tg = frame.query("""SELECT mt.moiety_id, t.symbol, t.name AS target_name, t.ensembl_id, mt.action
                        FROM preclin.moiety_target mt JOIN public.targets t ON t.id = mt.target_id
                        WHERE mt.is_primary""")
    origin = frame.query("""SELECT ensembl_id, mondo_id, origin, origin_year, quote, sources AS origin_sources
                            FROM preclin.target_disease_origin WHERE basis = 'labelled'""")
    d = (h.merge(hist, on=["moiety_id", "mondo_id", "phase"], how="left")
          .merge(stop, on=["moiety_id", "mondo_id", "phase"], how="left")
          .merge(drug, on="moiety_id", how="left").merge(disease, on="mondo_id", how="left"))
    names = frame.query("SELECT DISTINCT ON (mondo_id) mondo_id, display_name FROM preclin.indication ORDER BY mondo_id")
    d["mondo_label"] = d.mondo_label.fillna(d.mondo_id.map(dict(zip(names.mondo_id, names.display_name))))
    targets = {m: g for m, g in tg.groupby("moiety_id")}
    origins = {(r.ensembl_id, r.mondo_id): r for r in origin.itertuples()}
    rows = []
    for r in d.itertuples():
        g = targets.get(r.moiety_id)
        lines = [f"Drug: {r.name}", f"Disease: {r.mondo_label}", f"Phase: {r.phase}"]
        named, cited = [], []
        for t in g.itertuples() if g is not None else ():
            lines.append(f"Target: {t.symbol} ({t.target_name}); action: {t.action or 'not recorded'}")
            o = origins.get((t.ensembl_id, r.mondo_id))
            if o is not None:
                named.append(o.origin)
                lines.append(f"Stored origin of the {t.symbol} link to this disease: {o.origin}"
                             f"{f', {int(o.origin_year)}' if pd.notna(o.origin_year) else ''}"
                             f"{f'; quote: {o.quote}' if o.quote else ''}")
                cited += list(o.origin_sources or [])
        lines.append(f"Target's record: {FATE[r.target_fate]}.")
        for title, text in (("Stored about the stop", r.explanation), ("Stored reading of the failure", r.verdict_basis),
                            ("Stored comparison with the approval here", r.comparison_basis)):
            if isinstance(text, str) and text:
                lines.append(f"{title}: {text}")
        for s in (r.stop_sources, r.sources, r.comparison_sources):
            cited += list(s) if isinstance(s, (list, tuple, np.ndarray)) else []
        lines += ["Stored sources:", *[f"- {u}" for u in dict.fromkeys(cited)]]
        rows.append({"key": key_of(r), "moiety_id": r.moiety_id, "mondo_id": r.mondo_id, "phase": r.phase,
                     "drug": r.name, "disease": r.mondo_label, "target_fate": r.target_fate,
                     "basis": r.not_causal_basis, "origin": "; ".join(dict.fromkeys(named)), "user": "\n".join(lines)})
    out = pd.DataFrame(rows)
    os.makedirs(mf.CACHE, exist_ok=True)
    out.to_csv(COHORT, index=False)
    print(f"{len(out)} stops; {out.origin.ne('').sum()} with a stored origin")
    return out


def chosen(pilot: bool) -> pd.DataFrame:
    c = pd.read_csv(COHORT, keep_default_na=False)
    if pilot:
        rng = np.random.default_rng(PILOT_SEED)
        c = c.iloc[np.sort(rng.choice(len(c), PILOT_N, replace=False))]
    return c


def text_of(out: dict) -> str:
    return "\n".join(f"{p}: {out[p]}" for p in PARTS)


def read(pilot: bool = False) -> dict[str, dict]:
    c = chosen(pilot)
    user = dict(zip(c.key, c.user))
    res = mf.run_all(lambda k: mm.searched_call(k, user[k], "target_error_reading", READ_SYSTEM, reading_shape,
                                                NO_READING), list(user))
    tok = sum(r["usage"]["input"] for r in res.values()), sum(r["usage"]["output"] for r in res.values())
    usd = (tok[0] * 3 + tok[1] * 15) / 1e6 + sum(r["usage"]["searches"] for r in res.values()) * 0.01
    found = sum(r["out"]["rationale"] != "not found" for r in res.values())
    explained = sum("none found" not in r["out"]["explanation"].lower()[:40] and r["out"]["explanation"] != "not found"
                    for r in res.values())
    print(f"read {len(res)} stops; {found} with a reading; {explained} with a published explanation; about ${usd:.2f}")
    return res


def label(pilot: bool = False) -> pd.DataFrame:
    c = chosen(pilot)
    readings = read(pilot)
    head = dict(zip(c.key, "Drug: " + c.drug + "\nDisease: " + c.disease))
    desc = {k: f"{head[k]}\n{text_of(r['out'])}" for k, r in readings.items() if r["out"]["rationale"] != "not found"}
    system, calls, coded = rubric(), [], {}
    for coder, model in mf.CODERS.items():
        res = mf.run_all(lambda k, m=model, n=coder: mf.cached_call(f"target_error_{n}", k, m, system, desc[k],
                                                                    LABEL_SCHEMA), list(desc))
        calls += res.values()
        coded[coder] = {k: r["out"] for k, r in res.items()}
    split = [k for k in desc if any(coded["a"][k][f] != coded["b"][k][f] for f in LEVELS)]

    def adj_user(k):
        a, b = coded["a"][k], coded["b"][k]
        said = lambda x: ", ".join(f"{f}={x[f]}" for f in LEVELS)  # noqa: E731
        return f"{desc[k]}\n\nCoder 1: {said(a)}. Reason: {a['reason']}\nCoder 2: {said(b)}. Reason: {b['reason']}"

    adj = mf.run_all(lambda k: mf.cached_call("target_error_adjudicate", k, mf.ADJUDICATOR, ADJ_PREAMBLE + system,
                                              adj_user(k), LABEL_SCHEMA), split)
    calls += adj.values()
    rows = []
    for r in c[c.key.isin(desc)].itertuples():
        a, b = coded["a"][r.key], coded["b"][r.key]
        final = adj[r.key]["out"] if r.key in adj else a
        out = readings[r.key]["out"]
        rows.append({"key": r.key, "drug": r.drug, "disease": r.disease, "target_fate": r.target_fate,
                     "basis": r.basis, "origin": r.origin, **{f: final[f] for f in LEVELS},
                     **{f"{f}_a": a[f] for f in LEVELS}, **{f"{f}_b": b[f] for f in LEVELS},
                     "adjudicated": r.key in adj, "reason": final["reason"], **{f"read_{p}": out[p] for p in PARTS},
                     "sources": json.dumps(out["sources"])})
    d = pd.DataFrame(rows)
    d.to_csv(LABELS.replace(".csv", "_pilot.csv") if pilot else LABELS, index=False)
    usd, n = mf.cost(calls)
    print(f"labelled {len(d)} stops; {len(split)} adjudicated; {n} calls, ${usd:.2f}")
    for f in LEVELS:
        print(f"  {f}: kappa {mf.kappa(d[f + '_a'], d[f + '_b']):.2f}, agree {(d[f + '_a'] == d[f + '_b']).mean():.0%}; "
              f"{d[f].value_counts().to_dict()}")
    return d


if __name__ == "__main__":
    args = sys.argv[2:]
    {"cohort": lambda: cohort(), "read": lambda: read("pilot" in args),
     "label": lambda: label("pilot" in args)}[sys.argv[1]]()
