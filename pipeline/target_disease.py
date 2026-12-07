"""Target-disease hypotheses: one row per primary target and program disease that reached Phase 2, and what first
proposed each (issue #146).

    python -m pipeline.target_disease build        # preclin.target_disease from programs, targets and approvals
    python -m pipeline.target_disease provisional  # preclin.target_disease_origin, basis provisional

A pair is a human primary target of an entity (preclin.moiety_target) and the disease of one of the entity's programs
that entered Phase 2 or 3 with an industry trial (report.section1.phase_rows, any year), or of an industry Phase 2 or
3 registration on China's drug-trial registry (pipeline.cde entries), in which the drug acts on
the disease itself (ROLE_TASK, stored in preclin.program_role): a component given to protect against another drug's
harm (famotidine in an ibuprofen combination for arthritis), as add-back, to raise another drug's exposure, or to
prevent a complication of another treatment (trilaciclib for chemotherapy myelosuppression in lung cancer) tests no
hypothesis about its target in that disease. A stored pair that no longer qualifies stays when it carries a labelled
origin, with current false. Its first entry is the
earliest such entry of any program or CDE registration on the target in the disease. It was validated at entry when its approval fact
(pipeline.target_origin.approval_fact, read from the approval index the evidence chart uses) is close: an entity on the
target was FDA-approved for the disease, or a term within MONDO Lin 0.8 of it, before that date.

The provisional origin is the earliest evidence item for the pair that became public before the year of first entry,
from the same dated evidence and disease matching the report's evidence lines use (report.section3.evidence_index,
Lin >= 0.8), plus an approval of an entity on the target for another disease. It is a first answer: what first
proposed a target is often in a paper these sources do not cover, which the labelled origin reads.
"""
from __future__ import annotations

import argparse
from datetime import date

import pandas as pd
from psycopg2.extras import execute_values

from pipeline import cde, llm, target_origin
from pipeline.target_history import targets
from report import frame
from report.section1 import phase_rows
from report.section3 import ABSENT, CLOSE, Evidence, evidence_index

# Evidence families of report.section3.evidence_index -> origin, in the order that breaks a tie within one year
FAMILY_ORIGIN = {"mendelian": "human_genetics", "burden": "human_genetics", "gwas": "human_genetics",
                 "somatic": "tumour_genetics", "reactome": "curated_pathway", "impc": "mouse_genetics",
                 "mgi": "mouse_genetics", "expression": "diseased_tissue", "crispr": "cell_line_perturbation"}
EARLY = date(1990, 1, 1)  # phase entries are read from this date, before which the registry holds almost nothing

BUILD_METHOD = "target_disease@v4"
BUILD_DESCRIPTION = """Pairs: every (Ensembl gene of a human primary target in preclin.moiety_target, MONDO disease of
a program of that entity) where the program entered Phase 2 or 3 with an industry trial (report.section1.phase_rows,
window from 1990, skipped phases not counted) and the entity acts on the disease itself (program_role, ROLE_TASK), and
every (gene, disease) a CDE registration enters (pipeline.cde entries: an industry Phase 2 or 3 trial in China of a drug
acting on the disease through a primary target on the gene). first_entry: the earliest such entry for the pair.
programs: distinct programs; cde_trials: distinct CDE registrations. validated_at_entry: the pair's approval fact as of first_entry is close (pipeline.target_origin.approval_fact
over report.section3.Evidence, the evidence chart's approval index: an entity with a primary target on the gene has an
FDA approval for a MONDO term within Lin 0.8 of the disease dated before first_entry, an approval that predates the FDA
letters being dated at the entity's first FDA approval)."""
PROVISIONAL_METHOD = "target_disease_provisional@v2"
PROVISIONAL_DESCRIPTION = """For each pair in preclin.target_disease: the first year each evidence family of
report.section3.evidence_index has the gene for a MONDO term within Lin 0.8 of the disease, and the first year an
entity on the gene was FDA-approved for a disease outside that neighbourhood (report.section3.Evidence, the evidence
chart's approval index). The origin is the earliest of these
before the year of first_entry (ties in the order of FAMILY_ORIGIN, then the approval); the secondary origin is the
next distinct one. No evidence before entry: unclear, with no year."""


ROLE_SYSTEM = """You say what part a drug plays in its clinical development for one disease: whether the drug acts on that disease itself, or only supports another treatment given to people with the disease.

- acts_on_disease: the drug is meant to treat, prevent or diagnose the disease or its symptoms through its own mechanism, alone or with other drugs (including an add-on to standard therapy, and a supportive-care disease that is itself the program's disease, such as chemotherapy-induced nausea).
- protects_against_other_drug: it is combined with another drug to reduce that drug's harm, not to treat the disease (a proton-pump inhibitor or H2 blocker in a fixed-dose NSAID combination for arthritis; an opioid antagonist added to an antipsychotic to limit weight gain).
- hormone_add_back: hormone added back to offset the effects of a hormone-suppressing drug (estradiol and norethindrone with a GnRH antagonist for fibroids).
- raises_other_drug_exposure: it raises another drug's exposure or effect without acting on the disease (cobicistat, cedazuridine with decitabine, tipiracil with trifluridine).
- prevents_treatment_complication: it protects patients with the disease from a complication of another treatment while the program's disease is the underlying disease (trilaciclib against chemotherapy myelosuppression in small-cell lung cancer; G-CSF given to cancer patients).
- other: none of these (an imaging or delivery agent, a vehicle).

Decide from the trials and, when given, the approved use; quote the text that decides it."""

ROLE_SCHEMA = {
    "type": "object",
    "properties": {
        "role": {"type": "string", "enum": ["acts_on_disease", "protects_against_other_drug", "hormone_add_back",
                                            "raises_other_drug_exposure", "prevents_treatment_complication",
                                            "other"]},
        "quote": {"type": "string"},
    },
    "required": ["role", "quote"],
    "additionalProperties": False,
}


def render_role(p: dict) -> str:
    trials = "\n".join(f"- {t}" for t in p["trials"])
    return (f"Drug: {p['drug']} (targets: {', '.join(p['targets']) or 'none listed'})\nDisease: {p['disease']}\n"
            f"Other investigational drugs in its trials: {', '.join(p['partners']) or 'none'}\n"
            f"Approved use for this disease: {p['approval'] or 'none'}\nTrials:\n{trials}")


ROLE_TASK = llm.Task(name="program_role", prompt_version="v1", schema_version="v1", system=ROLE_SYSTEM,
                     schema=ROLE_SCHEMA, render=render_role, subject_type="program", effort="low", max_tokens=1000)
ACTS = "acts_on_disease"
TRIALS_SHOWN = 5  # of a program's trials, most advanced phase then latest start first


def role_items(programs: pd.DataFrame) -> dict[str, dict]:
    """One item per (entity, disease) program: the entity, its primary targets, the disease, the other
    investigational entities of its trials, its approved use and its trials' titles."""
    keys = [f"{m}|{d}" for m, d in zip(programs.moiety_id, programs.mondo_id)]
    q = frame.query("""
        SELECT p.moiety_id, p.mondo_id, m.name, o.label, a.evidence,
               (SELECT array_agg(t.symbol ORDER BY t.symbol) FROM preclin.moiety_target mt
                JOIN public.targets t ON t.id = mt.target_id WHERE mt.moiety_id = p.moiety_id AND mt.is_primary),
               (SELECT array_agg(x.title ORDER BY x.phase DESC, x.start_date DESC NULLS LAST) FROM (
                  SELECT DISTINCT s.brief_title AS title, dt.phase, s.start_date FROM preclin.dev_program_trial dt
                  JOIN preclin.ctgov_study s USING (nct_id) WHERE dt.program_id = p.program_id) x),
               (SELECT array_agg(DISTINCT m2.name ORDER BY m2.name) FROM preclin.dev_program_trial dt
                JOIN preclin.ctgov_study_moiety sm ON sm.nct_id = dt.nct_id AND sm.role = 'investigational'
                JOIN preclin.moiety m2 ON m2.moiety_id = sm.moiety_id
                WHERE dt.program_id = p.program_id AND sm.moiety_id <> p.moiety_id)
        FROM preclin.dev_program p JOIN preclin.moiety m USING (moiety_id)
        JOIN preclin.ontology_term o ON o.ontology = 'MONDO' AND o.term_id = p.mondo_id
        LEFT JOIN preclin.dev_program_approval a ON a.program_id = p.program_id AND a.approved = 'yes'
        WHERE (p.moiety_id::text || '|' || p.mondo_id) = ANY(%s)""", (keys,))
    return {f"{r.moiety_id}|{r.mondo_id}": {"drug": r.name, "disease": r.label, "targets": list(r[5] or []),
                                           "trials": list(r[6] or [])[:TRIALS_SHOWN], "partners": list(r[7] or [])[:8],
                                           "approval": r.evidence if isinstance(r.evidence, str) else None}
            for r in q.itertuples(index=False)}


def roles(programs: pd.DataFrame) -> pd.DataFrame:
    """(moiety_id, mondo_id, role, llm_decision_id) for each program, from ROLE_TASK."""
    out = [(int(k.split("|")[0]), k.split("|")[1], o["role"], did)
           for k, did, o in llm.decisions(llm.run(ROLE_TASK, role_items(programs)))]
    return pd.DataFrame(out, columns=["moiety_id", "mondo_id", "role", "llm_decision_id"])


def entries() -> pd.DataFrame:
    """program_id -> date of its first Phase 2 or Phase 3 entry, entered rather than skipped."""
    snap = frame.snapshot()
    rows = phase_rows(frame.programs(), frame.program_trials(), snap, window=(EARLY, snap))
    rows = rows[rows.phase.isin([2, 3]) & ~rows.credited]
    return rows.groupby("program_id").entry.min().rename("entry").reset_index()


def pairs(role: pd.DataFrame) -> pd.DataFrame:
    """One row per (ensembl_id, mondo_id): symbol, first_entry, programs, validated_at_entry, from the programs
    whose role (roles) is ACTS."""
    progs = frame.programs()[["program_id", "moiety_id", "mondo_id"]].dropna()
    e = progs.merge(entries(), on="program_id")
    acting = role[role.role == ACTS][["moiety_id", "mondo_id"]]
    e = e.merge(acting, on=["moiety_id", "mondo_id"])
    t = targets()[["moiety_id", "ens"]].drop_duplicates()
    d = e.merge(t, on="moiety_id").rename(columns={"ens": "ensembl_id"})
    c = cde.entries()
    both = pd.concat([d[["ensembl_id", "mondo_id", "entry", "program_id"]].assign(reg_no=None),
                      c[["ensembl_id", "mondo_id", "entry", "reg_no"]].assign(program_id=None)])
    both["entry"] = pd.to_datetime(both.entry)
    out = both.groupby(["ensembl_id", "mondo_id"]).agg(first_entry=("entry", "min"), programs=("program_id", "nunique"),
                                                       cde_trials=("reg_no", "nunique")).reset_index()
    ev = Evidence(frame.programs())
    out["validated_at_entry"] = [target_origin.approval_fact(ev, g, d_, first) == "close"
                                 for g, d_, first in zip(out.ensembl_id, out.mondo_id, out.first_entry)]
    sym = frame.query("SELECT ensembl_id, min(symbol) AS symbol FROM public.targets WHERE ensembl_id IS NOT NULL "
                      "GROUP BY 1").set_index("ensembl_id").symbol
    out["symbol"] = out.ensembl_id.map(sym)
    return out


def provisional_origin(family_years: dict[str, int], other_approval: int, entry_year: int) \
        -> tuple[str, int | None, str | None]:
    """The origin, its year and the secondary origin from the first year of each evidence family for the pair and of
    an approval on the target for another disease (ABSENT when there is none)."""
    order = [*FAMILY_ORIGIN, "earlier_drug_other_disease"]
    years = {**family_years, "earlier_drug_other_disease": other_approval}
    seen: list[tuple[int, int, str]] = []
    for rank, key in enumerate(order):
        y = years.get(key, ABSENT)
        if y < entry_year:
            seen.append((y, rank, FAMILY_ORIGIN.get(key, key)))
    distinct: list[tuple[int, str]] = []
    for y, _, origin in sorted(seen):
        if origin not in {o for _, o in distinct}:
            distinct.append((y, origin))
    if not distinct:
        return "unclear", None, None
    return distinct[0][1], distinct[0][0], distinct[1][1] if len(distinct) > 1 else None


def origins(hub: pd.DataFrame) -> pd.DataFrame:
    """The provisional origin of every pair in hub."""
    idx, _ = evidence_index()
    ev = Evidence(frame.programs())
    out = []
    for g, d, first in zip(hub.ensembl_id, hub.mondo_id, pd.to_datetime(hub.first_entry)):
        close = ev.nb.terms(d, CLOSE)
        fams = {}
        for fam, terms in idx.get(g, {}).items():
            ys = [years[0] for m, years in terms.items() if m in close]
            if ys:
                fams[fam] = min(ys)
        other = min((when.year for m, when in ev.approved.get(g, ()) if m not in close), default=ABSENT)
        origin, year, secondary = provisional_origin(fams, other, first.year)
        out.append({"ensembl_id": g, "mondo_id": d, "origin": origin, "origin_year": year,
                    "secondary_origin": secondary})
    return pd.DataFrame(out)


def targeted_programs() -> pd.DataFrame:
    """(moiety_id, mondo_id) of every program with a Phase 2 or 3 entry whose entity has a human primary target."""
    progs = frame.programs()[["program_id", "moiety_id", "mondo_id"]].dropna()
    e = progs.merge(entries(), on="program_id")
    e = e[e.moiety_id.isin(targets().moiety_id)]
    return e[["moiety_id", "mondo_id"]].drop_duplicates()


def build(_args) -> None:
    role = roles(targeted_programs())
    hub = pairs(role)
    with llm.connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM preclin.program_role")
        execute_values(cur, "INSERT INTO preclin.program_role (moiety_id, mondo_id, role, llm_decision_id) VALUES %s",
                       [(int(r.moiety_id), r.mondo_id, r.role, int(r.llm_decision_id)) for r in role.itertuples()],
                       page_size=5000)
        llm.record_method(cur, BUILD_METHOD, "Target-disease hypotheses that reached Phase 2", BUILD_DESCRIPTION,
                          ["preclin.dev_program", "preclin.dev_program_trial", "preclin.moiety_target",
                           "preclin.cde_trial_resolution", "preclin.dev_program_approval", "MONDO"], {"close": CLOSE, "from": str(EARLY)})
        execute_values(cur, """INSERT INTO preclin.target_disease AS t
                                 (ensembl_id, mondo_id, symbol, first_entry, programs, cde_trials,
                                  validated_at_entry, current, method_id)
                               VALUES %s
                               ON CONFLICT (ensembl_id, mondo_id) DO UPDATE SET symbol = EXCLUDED.symbol,
                                 first_entry = EXCLUDED.first_entry, programs = EXCLUDED.programs,
                                 cde_trials = EXCLUDED.cde_trials,
                                 validated_at_entry = EXCLUDED.validated_at_entry, current = true,
                                 method_id = EXCLUDED.method_id""",
                       [(r.ensembl_id, r.mondo_id, r.symbol, r.first_entry.date(), int(r.programs),
                         int(r.cde_trials), bool(r.validated_at_entry), True, BUILD_METHOD) for r in hub.itertuples()],
                       page_size=2000)
        # a pair that no longer qualifies goes, with its provisional origin, unless it carries a labelled one
        cur.execute("CREATE TEMP TABLE keep (ensembl_id text, mondo_id text) ON COMMIT DROP")
        execute_values(cur, "INSERT INTO keep VALUES %s", list(zip(hub.ensembl_id, hub.mondo_id)), page_size=5000)
        cur.execute("""DELETE FROM preclin.target_disease_origin o WHERE basis = 'provisional'
                         AND NOT EXISTS (SELECT 1 FROM keep k WHERE (k.ensembl_id, k.mondo_id) = (o.ensembl_id, o.mondo_id))""")
        # a pair other tables still hold rows for (its origin, its searches, #154's literature) stays
        cur.execute("""DELETE FROM preclin.target_disease t
                       WHERE NOT EXISTS (SELECT 1 FROM keep k WHERE (k.ensembl_id, k.mondo_id) = (t.ensembl_id, t.mondo_id))
                         AND NOT EXISTS (SELECT 1 FROM preclin.target_disease_origin o
                                         WHERE (o.ensembl_id, o.mondo_id) = (t.ensembl_id, t.mondo_id))
                         AND NOT EXISTS (SELECT 1 FROM preclin.target_disease_search s
                                         WHERE (s.ensembl_id, s.mondo_id) = (t.ensembl_id, t.mondo_id))
                         AND NOT EXISTS (SELECT 1 FROM preclin.target_literature_search s
                                         WHERE (s.ensembl_id, s.mondo_id) = (t.ensembl_id, t.mondo_id))""")
        cur.execute("""UPDATE preclin.target_disease t SET current = false
                       WHERE NOT EXISTS (SELECT 1 FROM keep k WHERE (k.ensembl_id, k.mondo_id) = (t.ensembl_id, t.mondo_id))""")
        conn.commit()
    print(f"{len(hub):,} pairs; {int(hub.validated_at_entry.sum()):,} validated at entry", flush=True)


def provisional(_args) -> None:
    hub = frame.query("SELECT ensembl_id, mondo_id, first_entry FROM preclin.target_disease")
    o = origins(hub)
    with llm.connect() as conn, conn.cursor() as cur:
        llm.record_method(cur, PROVISIONAL_METHOD, "Provisional origin of each target-disease hypothesis",
                          PROVISIONAL_DESCRIPTION, ["preclin.target_disease", "preclin.ot_evidence_tiers",
                                                    "preclin.dev_program_approval", "MONDO"],
                          {"close": CLOSE, "order": list(FAMILY_ORIGIN)})
        cur.execute("DELETE FROM preclin.target_disease_origin WHERE basis = 'provisional'")
        execute_values(cur, """INSERT INTO preclin.target_disease_origin
                                 (ensembl_id, mondo_id, basis, origin, origin_year, secondary_origin, method_id)
                               VALUES %s""",
                       [(r.ensembl_id, r.mondo_id, "provisional", r.origin,
                         None if pd.isna(r.origin_year) else int(r.origin_year), r.secondary_origin, PROVISIONAL_METHOD)
                        for r in o.itertuples()], page_size=2000)
        conn.commit()
    print(o.origin.value_counts().to_string(), flush=True)


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build").set_defaults(fn=build)
    sub.add_parser("provisional").set_defaults(fn=provisional)
    target_origin.add_commands(sub)
    return ap


def main() -> None:
    args = parser().parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
