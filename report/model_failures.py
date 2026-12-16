"""Why a model's efficacy prediction failed in patients: every failed prediction of Fig. 3 labelled with whether the
model's own result appeared in patients and the one primary reason the prediction failed, by the rubric
report/audits/model_failure_reasons_rubric.md, and set against how much of the patients' disease the model carried
(report.model_fidelity).

    python -m report.model_failures label      # two coding passes and the adjudication of disagreements
    python -m report.model_failures analyse    # reasons by what the model carried, and against the clinic's record

`label` reads the stored atlas entries (preclin.atlas_track_entry, read only) and writes
report/audits/model_failure_reasons.csv; model responses are kept under .cache/model_failures so a rerun resends
nothing it already has. `analyse` writes report/output/model_failures/ and reads the database for the clinic's
record of each drug class.
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np
import pandas as pd

from report import figures, frame
from report import model_fidelity as mf
from report import paper_figures as pf
from report.engaged_modes import engaged_modes

RUBRIC = os.path.join(frame.REPO, "report", "audits", "model_failure_reasons_rubric.md")
LABELS = os.path.join(frame.REPO, "report", "audits", "model_failure_reasons.csv")
OUT = os.path.join(figures.OUT, "model_failures")
PROGRAMS = os.path.join(figures.OUT, "stop_causes", "programs.csv")
CLASS_APPROVAL = os.path.join(figures.ATLAS, "class_any_approval.csv")
SEED = 20261215

REPRODUCED = ["reproduced", "not_reproduced", "not_measured"]
REASONS = ["drug_not_engaged", "patients_lack_driver", "stage_or_timing", "untested_comparison", "too_small",
           "measure_off_path", "biology_differs", "trial_could_not_answer", "unclear"]
GROUP_OF = {"biology_differs": "target", "measure_off_path": "target", "patients_lack_driver": "narrower",
            "stage_or_timing": "narrower", "untested_comparison": "narrower", "too_small": "narrower",
            "drug_not_engaged": "drug", "trial_could_not_answer": "unknown", "unclear": "unknown"}
GROUPS = ["target", "narrower", "drug", "unknown"]
# The fields of an atlas entry the coders read: what was tested, in whom, and what was found
ENTRY_FIELDS = ("year", "status", "model", "drug", "route", "population", "subjects", "combination_with",
                "endpoint_role", "magnitude", "magnitude_basis", "source_calls_it", "short", "note", "quote",
                "judgement")
SIDE_FIELDS = ("year", "status", "model", "drug", "short", "note")
# The clinic's record of a drug class in the disease, first that applies (clinic_record)
CLINIC = ["approved_in_disease", "engaged_no_benefit", "not_reached_or_fell_short", "wrong_patients_or_time",
          "unresolved"]

LABEL_SCHEMA = {"type": "object", "additionalProperties": False,
                "required": ["reproduced", "reason", "product_specific", "basis"],
                "properties": {"reproduced": {"type": "string", "enum": REPRODUCED},
                               "reason": {"type": "string", "enum": REASONS},
                               "product_specific": {"type": "boolean"}, "basis": {"type": "string"}}}
ADJ_PREAMBLE = """Two coders labelled the failed prediction below independently under the rubric that follows, and \
disagreed on at least one label. Read the entries, both coders' labels and bases, and decide each label under the \
rubric. Your basis names which coder you followed on each disagreement and why.

"""


def rubric() -> str:
    """The rubric between its RUBRIC START and RUBRIC END marker lines, verbatim."""
    lines = open(RUBRIC).read().splitlines()
    return "\n".join(lines[lines.index("RUBRIC START") + 1:lines.index("RUBRIC END")]).strip()


def tile_keys() -> pd.DataFrame:
    """slug, mondo_id and mechanism_key of every atlas tile."""
    tiles = pd.read_csv(figures.GLANCE)[["slug", "mondo_id", "mechanism"]].drop_duplicates()
    return tiles.merge(frame.query("SELECT mechanism_key, label AS mechanism FROM preclin.atlas_mechanism"),
                       on="mechanism")[["slug", "mondo_id", "mechanism_key"]]


def entries() -> pd.DataFrame:
    """Every stored atlas entry that was not dropped, with its tile's slug, its track's model, drug and route, and
    its final status (the adjudicated one where an adjudicator decided), in track order."""
    e = frame.query("""SELECT e.mondo_id, e.mechanism_key, e.question, coalesce(e.modality, '') AS modality, e.seq,
                              e.track_id, t.model_id, t.model, t.drug, t.route,
                              coalesce(nullif(v.adjudicated_status, ''), e.status) AS status, e.year, e.population,
                              e.subjects, e.combination_with, e.endpoint_role, e.magnitude, e.magnitude_basis,
                              e.source_calls_it, e.short, e.note, e.quote, e.judgement
                       FROM preclin.atlas_track_entry e
                       JOIN preclin.atlas_track t USING (mondo_id, mechanism_key, track_id)
                       LEFT JOIN preclin.atlas_track_verdict v
                         ON (v.mondo_id, v.mechanism_key, v.question, v.seq) = (e.mondo_id, e.mechanism_key, e.question, e.seq)
                        AND v.modality IS NOT DISTINCT FROM e.modality""")
    e = e[e.status.ne("drop")].merge(tile_keys(), on=["mondo_id", "mechanism_key"])
    return e.sort_values(["slug", "question", "modality", "track_id", "seq"]).reset_index(drop=True)


def records(d: pd.DataFrame, fields: tuple[str, ...]) -> list[dict]:
    return [{k: v for k, v in r.items() if v is not None and not pd.isna(v) and v != ""}
            for r in d[list(fields)].to_dict("records")]


def failed_tracks() -> pd.DataFrame:
    """Every failed prediction of Fig. 3 as its atlas track: slug, modality, track_id, model_id, drug, route and the
    coders' input. A track is the entries of one model, drug and route for one question of a tile; an efficacy track
    failed when its latest entry is contra. Asserts the tracks found are the failed rows of pf.fig3_predictions,
    model by model."""
    f = pf.fig3_predictions()
    expected = f[~f.held].groupby(["slug", "model_id"]).size()
    e = entries()
    key = ["slug", "modality", "track_id"]
    eff = e[e.question.eq("efficacy")]
    last = eff.groupby(key).tail(1)
    wanted = set(expected.index)
    failed = last[last.status.eq("contra") & pd.Series(list(zip(last.slug, last.model_id)), index=last.index).isin(wanted)]
    found = failed.groupby(["slug", "model_id"]).size()
    assert found.sort_index().equals(expected.sort_index()), found.compare(expected, result_names=("tracks", "fig3"))
    latest = last.set_index(key)
    tile = {s: json.load(open(os.path.join(mf.DRAFTS, f"{s}.json"))) for s in failed.slug.unique()}
    rows = []
    for r in failed.itertuples():
        t = tile[r.slug]
        in_tile = e[e.slug.eq(r.slug)]
        mine = eff[(eff.slug.eq(r.slug)) & eff.modality.eq(r.modality) & eff.track_id.eq(r.track_id)]
        side = {q: records(in_tile[in_tile.question.eq(q) & in_tile.drug.isin([r.drug, "class"])], SIDE_FIELDS)
                for q in ("engagement", "dose")}
        others = latest.loc[[r.slug]].reset_index()
        others = others[others.status.isin(["same", "contra"]) & others.track_id.ne(r.track_id)]
        payload = {"disease": t["disease"], "population": t.get("population"), "mechanism": t["mechanism"],
                   "this_prediction": records(mine, ENTRY_FIELDS),
                   "engagement_in_patients": side["engagement"], "dose_in_patients": side["dose"],
                   "other_predictions_same_mechanism": records(others.rename(columns={"status": "latest"}),
                                                               ("model", "drug", "latest", "short"))}
        rows.append({"slug": r.slug, "modality": r.modality, "track_id": r.track_id, "model_id": r.model_id,
                     "drug": r.drug, "route": r.route, "key": "::".join((r.slug, r.modality, r.track_id)),
                     "text": json.dumps(payload, indent=1, ensure_ascii=False)})
    return pd.DataFrame(rows)


def label() -> pd.DataFrame:
    """Two coding passes over every failed prediction and a third on each where they disagree on reproduced or
    reason; writes LABELS."""
    mf.CACHE = os.path.join(frame.REPO, ".cache", "model_failures")
    tracks = failed_tracks()
    text = dict(zip(tracks.key, tracks.text))
    system, calls, coded = rubric(), [], {}
    for coder, model in mf.CODERS.items():
        res = mf.run_all(lambda k, m=model, c=coder: mf.cached_call(f"label_{c}", k, m, system, text[k], LABEL_SCHEMA),
                         list(text))
        calls += res.values()
        coded[coder] = {k: {**r["out"], "model": r["model"]} for k, r in res.items()}
    split = [k for k in text if any(coded["a"][k][f] != coded["b"][k][f] for f in ("reproduced", "reason"))]

    def adj_user(k):
        said = [f"Coder {i}: reproduced={c['reproduced']}, reason={c['reason']}, "
                f"product_specific={c['product_specific']}. Basis: {c['basis']}"
                for i, c in ((1, coded["a"][k]), (2, coded["b"][k]))]
        return "\n\n".join([text[k], *said])

    adj = mf.run_all(lambda k: mf.cached_call("adjudicate", k, mf.ADJUDICATOR, ADJ_PREAMBLE + system, adj_user(k),
                                              LABEL_SCHEMA), split)
    calls += adj.values()
    rows = []
    for r in tracks.itertuples():
        a, b = coded["a"][r.key], coded["b"][r.key]
        final = adj[r.key]["out"] if r.key in adj else a
        rows.append({"slug": r.slug, "modality": r.modality, "track_id": r.track_id, "model_id": r.model_id,
                     "drug": r.drug, "route": r.route,
                     "reproduced_a": a["reproduced"], "reproduced_b": b["reproduced"],
                     "reason_a": a["reason"], "reason_b": b["reason"],
                     "reproduced": final["reproduced"], "reason": final["reason"],
                     "product_specific": final["product_specific"], "adjudicated": r.key in adj,
                     "model_a": a["model"], "model_b": b["model"], "basis_a": a["basis"], "basis_b": b["basis"],
                     "basis": final["basis"]})
    out = pd.DataFrame(rows)
    out.to_csv(LABELS, index=False)
    usd, n = mf.cost(calls)
    print(f"labelled {len(out)} failed predictions; {len(split)} adjudicated; {n} calls, ${usd:.2f}")
    return out


# Analysis -----------------------------------------------------------------------------------------------------------

def clinic_record() -> pd.Series:
    """Per atlas tile (slug), what the clinic recorded for the drug class in the disease, first that applies:
    approved_in_disease (a class member is approved for the disease or a subtype of it, by preclin.dev_program_approval
    or the atlas's class_any_approval.csv); else the most common resolved reason among the class's Phase 2/3 efficacy
    stops (engaged_no_benefit: the failure mode not_causal; not_reached_or_fell_short; wrong_patients_or_time);
    else unresolved."""
    tiles = tile_keys()
    members = tiles.merge(frame.query("""SELECT mondo_id, mechanism_key, moiety_id, program_mondo_id
                                         FROM preclin.atlas_member"""), on=["mondo_id", "mechanism_key"])
    approved = frame.query("""SELECT p.moiety_id, p.mondo_id AS program_mondo_id
                              FROM preclin.dev_program p JOIN preclin.dev_program_approval a USING (program_id)
                              WHERE a.approved = 'yes'""").assign(approved=True)
    in_db = members.merge(approved, on=["moiety_id", "program_mondo_id"], how="left").groupby("slug").approved.any()
    listed = pd.read_csv(CLASS_APPROVAL).set_index("slug").mechanism_approved
    stops = pd.read_csv(PROGRAMS)
    stops = stops[stops.phase.isin([2, 3]) & stops.shown.eq("efficacy")].merge(
        engaged_modes()[["key", "mode"]], on="key", how="left")
    stops = members.merge(stops, left_on=["moiety_id", "program_mondo_id"], right_on=["moiety_id", "mondo_id"],
                          suffixes=("", "_stop"))
    engaged = stops.subcause.eq("engaged_no_benefit")
    stops = stops.assign(
        why=np.select([engaged & stops["mode"].eq("not_causal"),
                       stops.subcause.eq("not_engaged") | (engaged & stops["mode"].eq("drug_fell_short")),
                       engaged & stops["mode"].isin(["wrong_patients", "wrong_time"])], CLINIC[1:4], "unresolved"))
    counts = stops[stops.why.ne("unresolved")].groupby(["slug", "why"]).size().unstack(fill_value=0)
    counts = counts.reindex(columns=CLINIC[1:4], fill_value=0)

    def record(slug: str) -> str:
        if in_db.get(slug, False) or listed.get(slug, False) is True:
            return "approved_in_disease"
        return counts.loc[slug].idxmax() if slug in counts.index else "unresolved"

    return pd.Series({s: record(s) for s in tiles.slug.unique()})


def share_gap(f: pd.DataFrame, event: str, by: str, top: object, rng) -> dict:
    """Share of predictions with the event where f[by] equals top and elsewhere, their difference and ratio, with 95%
    intervals from resampling disease-mechanism pairs."""
    t = f.assign(top=f[by].eq(top), e=f[event].astype(int))
    by_slug = t.groupby(["slug", "top"]).e.agg(["sum", "size"]).unstack(fill_value=0)
    k = by_slug["sum"].to_numpy()
    n = by_slug["size"].to_numpy()
    cols = list(by_slug["sum"].columns)
    hi, lo = cols.index(True), cols.index(False)
    draws = rng.integers(0, len(by_slug), size=(figures.ATLAS_BOOT, len(by_slug)))
    share = k[draws].sum(axis=1) / n[draws].sum(axis=1)
    point = k.sum(axis=0) / n.sum(axis=0)
    diff, ratio = share[:, hi] - share[:, lo], share[:, hi] / np.where(share[:, lo] > 0, share[:, lo], np.nan)
    return {"event": event, "group": f"{by}={top}", "k": int(k[:, hi].sum()), "n": int(n[:, hi].sum()),
            "share": float(point[hi]), "k_rest": int(k[:, lo].sum()), "n_rest": int(n[:, lo].sum()),
            "share_rest": float(point[lo]), "diff": float(point[hi] - point[lo]),
            "diff_lo": float(np.quantile(diff, 0.025)), "diff_hi": float(np.quantile(diff, 0.975)),
            "ratio": float(point[hi] / point[lo]) if point[lo] else None,
            "ratio_lo": float(np.nanquantile(ratio, 0.025)), "ratio_hi": float(np.nanquantile(ratio, 0.975))}


def outcomes() -> pd.DataFrame:
    """Every prediction of Fig. 3 with its model's fidelity labels and its outcome: held, or the reason group and
    reason it failed for. One row per held prediction and per failed track."""
    f = pf.fidelity_predictions()
    cols = ["slug", "model_id", "kind", "area", "disease_content", "endpoint_match"]
    labels = pd.read_csv(LABELS)
    assert len(labels) == int((~f.held).sum()), (len(labels), int((~f.held).sum()))
    models = f[cols].drop_duplicates(["slug", "model_id"])
    failed = labels.merge(models, on=["slug", "model_id"], validate="many_to_one").assign(held=False)
    failed["outcome"] = failed.reason.map(GROUP_OF)
    held = f[f.held][cols].assign(held=True, outcome="held")
    d = pd.concat([held, failed], ignore_index=True)
    d["carries"] = d.disease_content.isin(pf.CARRIES)
    for g in GROUPS:
        d[f"failed_{g}"] = d.outcome.eq(g)
    d["failed_off_path"] = d.reason.eq("measure_off_path")
    return d


def analyse() -> dict:
    os.makedirs(OUT, exist_ok=True)
    rng = np.random.default_rng(SEED)
    labels = pd.read_csv(LABELS)
    d = outcomes()
    failed = d[~d.held]
    order = ["held", *GROUPS]
    by_content = pd.crosstab(d.disease_content, d.outcome).reindex(columns=order, fill_value=0)
    by_content.loc["carries the cause"] = pd.crosstab(d.carries, d.outcome).reindex(columns=order, fill_value=0).loc[True]
    by_content.loc["does not carry the cause"] = pd.crosstab(d.carries, d.outcome).reindex(columns=order, fill_value=0).loc[False]
    by_content["n"] = by_content[order].sum(axis=1)
    by_content.to_csv(os.path.join(OUT, "by_content.csv"))
    reasons = pd.crosstab(failed.reason, failed.carries).reindex(REASONS, fill_value=0)
    reasons.columns = ["does_not_carry" if not c else "carries" for c in reasons.columns]
    reasons["all"] = reasons.sum(axis=1)
    reasons["group"] = [GROUP_OF[r] for r in reasons.index]
    reasons.to_csv(os.path.join(OUT, "reasons.csv"))
    pd.crosstab(failed.reproduced, failed.reason).to_csv(os.path.join(OUT, "reproduced_by_reason.csv"))
    failed = failed.assign(clinic=failed.slug.map(clinic_record()))
    against = pd.crosstab(failed.clinic, failed.outcome).reindex(index=CLINIC, columns=GROUPS, fill_value=0)
    against.to_csv(os.path.join(OUT, "against_clinic.csv"))
    tests = [share_gap(d, "failed_target", "carries", False, rng),
             share_gap(d, "failed_off_path", "endpoint_match", "proxy", rng),
             share_gap(d, "failed_narrower", "carries", True, rng),
             share_gap(failed, "failed_target", "carries", False, rng)]
    pd.DataFrame(tests).to_csv(os.path.join(OUT, "tests.csv"), index=False)
    carrying = failed[failed.carries]
    numbers = {"predictions": len(d), "failed": len(failed), "models_failed": int(failed[["slug", "model_id"]].drop_duplicates().shape[0]),
               "pairs_failed": int(failed.slug.nunique()),
               "kappa": {"reproduced": mf.kappa(labels.reproduced_a, labels.reproduced_b),
                         "reason": mf.kappa(labels.reason_a, labels.reason_b),
                         "group": mf.kappa(labels.reason_a.map(GROUP_OF), labels.reason_b.map(GROUP_OF)),
                         "adjudicated": int(labels.adjudicated.sum())},
               "groups": {g: int(failed.outcome.eq(g).sum()) for g in GROUPS},
               "reasons": {r: int(failed.reason.eq(r).sum()) for r in REASONS},
               "reproduced": {r: int(failed.reproduced.eq(r).sum()) for r in REPRODUCED},
               "product_specific": int(failed.product_specific.sum()),
               "h1": tests[0], "h2": tests[1],
               "h3": {"narrower": int(carrying.outcome.eq("narrower").sum()),
                      "target": int(carrying.outcome.eq("target").sum()), "failed": len(carrying)},
               "narrower_given_carries": tests[2], "target_among_failed": tests[3]}
    with open(os.path.join(OUT, "numbers.json"), "w") as fh:
        json.dump(numbers, fh, indent=1)
    print(by_content.to_string(), reasons.to_string(), against.to_string(), sep="\n\n")
    print(json.dumps({k: numbers[k] for k in ("kappa", "groups", "reproduced", "product_specific", "h3")}, indent=1))
    for t in tests:
        print(f"{t['event']} | {t['group']}: {t['k']}/{t['n']} ({t['share']:.0%}) vs {t['k_rest']}/{t['n_rest']} "
              f"({t['share_rest']:.0%}); diff {t['diff']:+.2f} ({t['diff_lo']:+.2f} to {t['diff_hi']:+.2f}); "
              f"ratio {t['ratio']:.2f} ({t['ratio_lo']:.2f} to {t['ratio_hi']:.2f})")
    return numbers


if __name__ == "__main__":
    {"label": label, "analyse": analyse}[sys.argv[1]]()
