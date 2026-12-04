"""What first proposed each pathogen target for its disease: the counterpart of pipeline.target_disease and
pipeline.target_origin for drugs that act on a microbe or virus (preclin.moiety.target_kind pathogen), which have no
human target and so no target-disease pair there.

    python -m pipeline.pathogen_origin targets   # LLM: each pathogen-acting entity's pathogen targets
    python -m pipeline.pathogen_origin build     # (pathogen target, disease) pairs that reached Phase 2 or 3
    python -m pipeline.pathogen_origin label     # LLM with web search: what first proposed each pair in the window
    python -m pipeline.pathogen_origin check     # a second model checks each graded label against its source

A pathogen target is one molecule of one organism (HIV-1 integrase, the respiratory syncytial virus fusion protein,
Staphylococcus aureus alpha-toxin), named by TARGET_TASK; an organism's spellings of one molecule are merged by
MERGE_TASK into one target key. A whole-organism agent (an inactivated, live-attenuated or whole-cell vaccine, a phage,
a microbiome product) has no single target and makes no pair. A pair is a target and the disease of a program of an
entity acting on it that entered Phase 2 or 3 with an industry trial (pipeline.target_disease.entries); it was
validated at entry when an entity on the target was FDA-approved for the disease (the program's own approval) before
its first entry. Pairs first entered in the report's window are labelled from ORIGINS, the pathogen counterpart of the
human origin list, by a model that may search the web and cites only sources dated before the entry year; a second
model checks the quote, the year and the category, and a label it does not support is stored unclear.
"""
from __future__ import annotations

import argparse
import dataclasses
import re
from collections import defaultdict

import pandas as pd
from psycopg2.extras import execute_values

from pipeline import llm
from pipeline.target_disease import entries
from pipeline.target_origin import BLOCKED_DOMAINS, GRADES, TOOLS
from report import frame
from report.windows import SECTION1

# --- targets ---

TARGET_SYSTEM = """You name the molecules of a pathogen that a drug acts on to produce its effect.

kind:
- single_target: the drug acts through named molecules of the pathogen: an enzyme it inhibits (HIV-1 integrase, hepatitis C virus NS5A, Mycobacterium tuberculosis ATP synthase), a protein an antibody binds (the respiratory syncytial virus fusion protein, Clostridioides difficile toxin B), or the antigens a subunit, recombinant, mRNA or vector vaccine presents (SARS-CoV-2 spike protein, the hepatitis B surface antigen).
- whole_organism: an inactivated, live-attenuated, split or whole-cell vaccine, a phage, a microbiome or live product, or an agent acting on the organism as a whole (a membrane-disrupting antiseptic) with no single molecular target.
- unknown: you cannot tell.

targets (single_target only): each molecule with organism (the species, strain group or virus as commonly named: HIV-1, hepatitis C virus, Staphylococcus aureus, Plasmodium falciparum) and molecule (its standard name: integrase, NS5A, penicillin-binding protein 2a, fusion (F) glycoprotein, circumsporozoite protein). A multivalent vaccine lists each organism's antigen. Mark primary for the molecules that define the mechanism."""

TARGET_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["single_target", "whole_organism", "unknown"]},
        "targets": {"type": "array", "items": {
            "type": "object",
            "properties": {"organism": {"type": "string"}, "molecule": {"type": "string"},
                           "primary": {"type": "boolean"}},
            "required": ["organism", "molecule", "primary"], "additionalProperties": False}},
    },
    "required": ["kind", "targets"],
    "additionalProperties": False,
}


def render_target(p: dict) -> str:
    return (f"Drug: {p['name']}\nModality: {p['modality'] or 'unknown'}\nIntervention strings: {'; '.join(p['strings'])}"
            f"\nDeveloped for: {'; '.join(p['diseases']) or 'no named disease'}\nTrial titles: {' | '.join(p['titles'])}")


def validate_target(p: dict, out: dict) -> None:
    if (out["kind"] == "single_target") != bool(out["targets"]):
        raise ValueError(f"kind {out['kind']} with {len(out['targets'])} targets")
    if out["targets"] and not any(t["primary"] for t in out["targets"]):
        raise ValueError("no primary target")


TARGET_TASK = llm.Task(name="pathogen_target", prompt_version="v1", schema_version="v1", system=TARGET_SYSTEM,
                       schema=TARGET_SCHEMA, render=render_target, validate=validate_target, subject_type="moiety",
                       model="claude-opus-5-5", effort="medium", max_tokens=2000)

MERGE_SYSTEM = """You are given the molecule names one organism's drugs were said to act on. Several can name the same molecule (gp120 and envelope glycoprotein gp120; F protein and fusion glycoprotein; NS5B and NS5B RNA-dependent RNA polymerase). Give each name the canonical name of its molecule: the shortest standard name, the same for every name of one molecule. Names of different molecules keep different canonical names; a domain or subunit of a larger molecule is its own molecule only when drugs target it as such."""

MERGE_SCHEMA = {
    "type": "object",
    "properties": {"names": {"type": "array", "items": {
        "type": "object", "properties": {"name": {"type": "string"}, "canonical": {"type": "string"}},
        "required": ["name", "canonical"], "additionalProperties": False}}},
    "required": ["names"],
    "additionalProperties": False,
}


def render_merge(p: dict) -> str:
    return f"Organism: {p['organism']}\nNames:\n" + "\n".join(f"- {n}" for n in p["names"])


def validate_merge(p: dict, out: dict) -> None:
    if sorted(n["name"] for n in out["names"]) != sorted(p["names"]):
        raise ValueError("names not covered exactly once")


MERGE_TASK = llm.Task(name="pathogen_target_merge", prompt_version="v1", schema_version="v1", system=MERGE_SYSTEM,
                      schema=MERGE_SCHEMA, render=render_merge, validate=validate_merge, subject_type="organism",
                      effort="low", max_tokens=8000)
ORGANISM_SYNONYMS_MIN = 2  # an organism whose drugs name fewer molecules than this needs no merge


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def target_key(organism: str, molecule: str) -> str:
    """The key of one pathogen molecule: organism and canonical molecule name, lower-case, punctuation as spaces."""
    return f"{norm(organism)} | {norm(molecule)}"


def canonical_names(decided: list[tuple[str, int, dict]]) -> dict[tuple[str, str], str]:
    """(organism key, molecule as given) -> canonical molecule name, from MERGE_TASK decisions keyed by organism."""
    return {(org, n["name"]): n["canonical"] for org, _, out in decided for n in out["names"]}


def targets(_args) -> None:
    with llm.connect() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT m.moiety_id, m.name, m.modality,
                   (SELECT array_agg(DISTINCT d.display_name) FROM preclin.drug_moiety dm
                    JOIN preclin.drug d USING (drug_id) WHERE dm.moiety_id = m.moiety_id),
                   (SELECT array_agg(DISTINCT o.label ORDER BY o.label) FROM preclin.dev_program p
                    JOIN preclin.ontology_term o ON o.ontology = 'MONDO' AND o.term_id = p.mondo_id
                    WHERE p.moiety_id = m.moiety_id AND p.n_industry_trials > 0),
                   (SELECT array_agg(t.brief_title ORDER BY t.latest DESC NULLS LAST) FROM (
                      SELECT c.brief_title, max(c.start_date) AS latest FROM preclin.ctgov_study_moiety sm
                      JOIN preclin.ctgov_study c USING (nct_id) WHERE sm.moiety_id = m.moiety_id
                      GROUP BY c.brief_title ORDER BY latest DESC NULLS LAST LIMIT 3) t)
            FROM preclin.moiety m WHERE m.target_kind = 'pathogen'""")
        items = {str(m): {"name": n, "modality": mod, "strings": sorted(s or [])[:8], "diseases": d or [],
                          "titles": t or []} for m, n, mod, s, d, t in cur.fetchall()}
    decided = llm.decisions(llm.run(TARGET_TASK, items))
    named = defaultdict(set)
    for _, _, out in decided:
        for t in out["targets"]:
            named[norm(t["organism"])].add(t["molecule"])
    merge_items = {org: {"organism": org, "names": sorted(ns)} for org, ns in named.items()
                   if len(ns) >= ORGANISM_SYNONYMS_MIN}
    canon = canonical_names(llm.decisions(llm.run(MERGE_TASK, merge_items))) if merge_items else {}
    kinds, rows = [], []
    for mid, did, out in decided:
        kinds.append((int(mid), out["kind"], did))
        seen = set()
        for t in out["targets"]:
            org = norm(t["organism"])
            k = target_key(t["organism"], canon.get((org, t["molecule"]), t["molecule"]))
            if k not in seen:
                seen.add(k)
                rows.append((int(mid), k, t["organism"], canon.get((org, t["molecule"]), t["molecule"]),
                             t["primary"], did))
    with llm.connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM preclin.pathogen_target")
        cur.execute("DELETE FROM preclin.pathogen_entity")
        execute_values(cur, "INSERT INTO preclin.pathogen_entity (moiety_id, kind, llm_decision_id) VALUES %s", kinds)
        execute_values(cur, """INSERT INTO preclin.pathogen_target (moiety_id, target_key, organism, molecule,
                                 is_primary, llm_decision_id) VALUES %s ON CONFLICT DO NOTHING""", rows)
        conn.commit()
    print(f"entities={len(items)} kinds={pd.Series([k for _, k, _ in kinds]).value_counts().to_dict()} "
          f"target rows={len(rows)} distinct targets={len({r[1] for r in rows})} organisms merged={len(merge_items)}")


# --- build ---

PAIRS_SQL = """SELECT pt.target_key, min(pt.organism) AS organism, min(pt.molecule) AS molecule, p.program_id,
                      p.moiety_id, p.mondo_id, a.approved, a.first_approval_date, a.date_basis
               FROM preclin.pathogen_target pt JOIN preclin.dev_program p USING (moiety_id)
               LEFT JOIN preclin.dev_program_approval a USING (program_id)
               WHERE pt.is_primary AND p.mondo_id IS NOT NULL
               GROUP BY pt.target_key, p.program_id, p.moiety_id, p.mondo_id, a.approved, a.first_approval_date,
                        a.date_basis"""
EARLIEST = pd.Timestamp("1900-01-01")  # the date an approval dated only as before the first letters read stands for


def pathogen_pairs(programs: pd.DataFrame, entry: pd.DataFrame) -> pd.DataFrame:
    """One row per (target_key, mondo_id) from the programs on each target (PAIRS_SQL rows) and the first Phase 2 or 3
    entry of each program: organism, molecule, first_entry, programs, validated_at_entry (an approval of any program on
    the target for the disease, entered or not, dated before the pair's first entry; one dated only as before the
    first letters read counts as earlier)."""
    d = programs.merge(entry, on="program_id")
    g = d.groupby(["target_key", "mondo_id"])
    out = g.agg(organism=("organism", "first"), molecule=("molecule", "first"), first_entry=("entry", "min"),
                programs=("program_id", "nunique")).reset_index()
    approved = programs[programs.approved.eq("yes")]
    when = pd.to_datetime(approved.first_approval_date).where(approved.date_basis.ne("before_letters"), EARLIEST)
    first_approval = approved.assign(when=when).dropna(subset=["when"]).groupby(["target_key", "mondo_id"]).when.min()
    out["validated_at_entry"] = [bool(pd.notna(first_approval.get((k, m))) and
                                      pd.Timestamp(first_approval.get((k, m))) < pd.Timestamp(e))
                                 for k, m, e in zip(out.target_key, out.mondo_id, out.first_entry)]
    return out


def build(_args) -> None:
    hub = pathogen_pairs(frame.query(PAIRS_SQL), entries())
    with llm.connect() as conn, conn.cursor() as cur:
        cur.execute("CREATE TEMP TABLE keep (target_key text, mondo_id text) ON COMMIT DROP")
        execute_values(cur, "INSERT INTO keep VALUES %s", list(zip(hub.target_key, hub.mondo_id)))
        cur.execute("""DELETE FROM preclin.pathogen_target_disease t WHERE NOT EXISTS
                         (SELECT 1 FROM keep k WHERE (k.target_key, k.mondo_id) = (t.target_key, t.mondo_id))
                       AND NOT EXISTS (SELECT 1 FROM preclin.pathogen_target_origin o
                                       WHERE (o.target_key, o.mondo_id) = (t.target_key, t.mondo_id))""")
        cur.execute("UPDATE preclin.pathogen_target_disease SET current = false")
        execute_values(cur, """INSERT INTO preclin.pathogen_target_disease AS t (target_key, mondo_id, organism, molecule,
                                 first_entry, programs, validated_at_entry, current) VALUES %s
                               ON CONFLICT (target_key, mondo_id) DO UPDATE SET organism = EXCLUDED.organism,
                                 molecule = EXCLUDED.molecule, first_entry = EXCLUDED.first_entry,
                                 programs = EXCLUDED.programs, validated_at_entry = EXCLUDED.validated_at_entry,
                                 current = true""",
                       [(r.target_key, r.mondo_id, r.organism, r.molecule, pd.Timestamp(r.first_entry).date(),
                         int(r.programs), bool(r.validated_at_entry), True) for r in hub.itertuples()])
        conn.commit()
    print(f"{len(hub):,} pairs; {int(hub.validated_at_entry.sum()):,} validated at entry; "
          f"in the window {int(hub.first_entry.between(pd.Timestamp(SECTION1[0]), pd.Timestamp(SECTION1[1])).sum()):,}")


# --- label ---

ORIGINS = ["pathogen_genetics", "target_biochemistry", "resistance_or_escape", "earlier_drug_on_target",
           "whole_cell_screen", "protective_immunity", "animal_infection_model", "unclear"]
DEFINITIONS = """- pathogen_genetics: deleting, silencing or mutating the gene in the pathogen showed the molecule is needed for its growth, replication, virulence or transmission.
- target_biochemistry: the molecule's function or structure, worked out biochemically or structurally (a viral protease or polymerase characterised in vitro, a crystal structure with a druggable pocket), made it the target.
- resistance_or_escape: resistance mutations to earlier drugs, or antibody escape variants, pointed to the molecule or to a new site on it.
- earlier_drug_on_target: a drug on the same molecule (in this pathogen or a related one) was already approved or in use, and this program extends it.
- whole_cell_screen: the compound was found by a screen against the whole organism or infected cells with no target in mind; the molecule was identified afterwards.
- protective_immunity: immunity in people, or human antibodies, against the molecule went with protection (natural infection, a correlate of protection, convalescent or monoclonal antibodies) and proposed it as an antigen or antibody target.
- animal_infection_model: immunising with, or blocking, the molecule protected animals in an infection or challenge model.
- unclear: no source dated before the cutoff settles it."""

LABEL_SYSTEM = f"""You work out what first proposed a pathogen molecule as the target of a drug or vaccine for a disease: the evidence that made someone think acting on that molecule would treat or prevent the disease, before any drug or vaccine on it was tested in patients for it. You are given the organism, the molecule, the disease, the cutoff year (the year it was first tested in Phase 2 or 3) and the first program that tested it. Search and read the web. Only a source dated before the cutoff year counts: a later history or review is not evidence of what proposed it at the time and must not be cited.

origin: one of
{DEFINITIONS}

grade: stated (a source says why the molecule was chosen), pattern (a source shows the reasoning without saying so), none (unclear).
origin_year: the publication year of the source behind the origin; null when unclear.
quote: verbatim text from a cited source that supports the origin; empty when unclear.
sources: the URLs or PMIDs (PMID:n) you retrieved and cite, each dated before the cutoff; source_years their publication years in the same order; empty when unclear."""

LABEL_SCHEMA = {
    "type": "object",
    "properties": {"origin": {"type": "string", "enum": ORIGINS}, "grade": {"type": "string", "enum": GRADES},
                   "origin_year": {"type": ["integer", "null"]}, "quote": {"type": "string"},
                   "sources": {"type": "array", "items": {"type": "string"}},
                   "source_years": {"type": "array", "items": {"type": "integer"}}},
    "required": ["origin", "grade", "origin_year", "quote", "sources", "source_years"],
    "additionalProperties": False,
}


def render_label(p: dict) -> str:
    fp = p["first_program"]
    return (f"Organism: {p['organism']}\nMolecule: {p['molecule']}\nDisease: {p['disease']}\nCutoff year: "
            f"{p['cutoff_year']}\nFirst program: {fp['entity']} (sponsor {fp['sponsor'] or 'unknown'}, entered "
            f"Phase {fp['phase']} on {fp['entry']})")


def validate_label(p: dict, out: dict) -> None:
    """Raise ValueError when a label breaks a rule (pipeline.llm stores it invalid)."""
    if (out["origin"] == "unclear") != (out["grade"] == "none"):
        raise ValueError(f"origin {out['origin']} with grade {out['grade']}")
    if out["grade"] == "none":
        if out["quote"].strip() or out["sources"] or out["source_years"] or out["origin_year"] is not None:
            raise ValueError("an unclear label carries a quote, sources or a year")
        return
    if not out["quote"].strip() or not out["sources"] or len(out["sources"]) != len(out["source_years"]):
        raise ValueError("a graded label needs a quote and dated sources")
    retrieved = {llm.norm_url(u) for u in out.get("retrieved_urls", [])}
    for s, y in zip(out["sources"], out["source_years"]):
        if not s.startswith("PMID:") and llm.norm_url(s) not in retrieved:
            raise ValueError(f"cites a source it did not retrieve: {s}")
        if y >= p["cutoff_year"]:
            raise ValueError(f"{s} dated {y}, not before {p['cutoff_year']}")
    if out["origin_year"] not in out["source_years"]:
        raise ValueError(f"origin_year {out['origin_year']} is not a cited source's year")


LABEL_TASK = llm.Task(name="pathogen_target_origin", prompt_version="v1", schema_version="v1", system=LABEL_SYSTEM,
                      schema=LABEL_SCHEMA, render=render_label, validate=validate_label,
                      subject_type="pathogen_target_disease", model="claude-opus-5-5", effort="medium",
                      max_tokens=16000, tools=TOOLS)
LABEL_PASSES = 3
CONTEXT = ("first_program",)

WINDOW_SQL = """SELECT t.target_key, t.mondo_id, t.organism, t.molecule, t.first_entry, o.label AS disease
                FROM preclin.pathogen_target_disease t
                JOIN preclin.ontology_term o ON o.ontology = 'MONDO' AND o.term_id = t.mondo_id
                WHERE t.current AND NOT t.validated_at_entry AND t.first_entry BETWEEN %s AND %s"""
FIRST_PROGRAM_SQL = """SELECT DISTINCT ON (pt.target_key, p.mondo_id) pt.target_key, p.mondo_id, m.name, s.lead_sponsor,
                              dt.phase, s.start_date
                       FROM preclin.pathogen_target pt JOIN preclin.dev_program p USING (moiety_id)
                       JOIN preclin.moiety m USING (moiety_id) JOIN preclin.dev_program_trial dt USING (program_id)
                       JOIN preclin.ctgov_study s USING (nct_id)
                       WHERE pt.is_primary AND dt.phase IN (2, 3) AND s.lead_sponsor_class = 'INDUSTRY'
                       ORDER BY pt.target_key, p.mondo_id, s.start_date NULLS LAST"""


def key(target: str, mondo: str) -> str:
    return f"{target}#{mondo}"


def label_items() -> dict[str, dict]:
    """One labelling payload per window pair not validated at entry and not yet labelled at its cutoff year (a pair
    never answered, not_reached, is asked again)."""
    pairs = frame.query(WINDOW_SQL, SECTION1)
    done = frame.query("""SELECT target_key, mondo_id, cutoff_year FROM preclin.pathogen_target_origin
                          WHERE origin <> 'not_reached'""")
    done = {(k, m): y for k, m, y in zip(done.target_key, done.mondo_id, done.cutoff_year)}
    fp = frame.query(FIRST_PROGRAM_SQL).set_index(["target_key", "mondo_id"])
    items = {}
    for r in pairs.itertuples():
        cutoff = pd.Timestamp(r.first_entry).year
        if done.get((r.target_key, r.mondo_id)) == cutoff:
            continue
        f = fp.loc[(r.target_key, r.mondo_id)] if (r.target_key, r.mondo_id) in fp.index else None
        items[key(r.target_key, r.mondo_id)] = {
            "organism": r.organism, "molecule": r.molecule, "disease": r.disease, "cutoff_year": cutoff,
            "first_program": {"entity": f["name"] if f is not None else "not recorded",
                              "sponsor": f["lead_sponsor"] if f is not None else None,
                              "phase": int(f["phase"]) if f is not None else 2, "entry": str(r.first_entry)}}
    return items


def label(args) -> None:
    """Label the window pairs, asking again up to LABEL_PASSES times for answers that fail validation; with --model,
    another model labels under the same prompt (pairs the default model refuses), each decision recording its model."""
    items = label_items()
    task = dataclasses.replace(LABEL_TASK, model=args.model) if getattr(args, "model", None) else LABEL_TASK
    decided, todo = [], items
    for _ in range(LABEL_PASSES):
        if not todo:
            break
        new = llm.decisions(llm.run(task, todo, context=CONTEXT))
        decided += new
        done = {k for k, _, _ in new}
        todo = {k: v for k, v in todo.items() if k not in done}
    rows = [(*k.split("#"), items[k]["cutoff_year"], o["origin"], o["origin_year"], o["grade"], o["sources"],
             o["quote"].strip() or None, did, "not_checked")
            for k, did, o in decided]
    rows += [(*k.split("#"), items[k]["cutoff_year"], "not_reached", None, "none", [], None, None, "not_checked")
             for k in todo]
    with llm.connect() as conn, conn.cursor() as cur:
        execute_values(cur, """INSERT INTO preclin.pathogen_target_origin AS o (target_key, mondo_id, cutoff_year, origin,
                                 origin_year, grade, sources, quote, llm_decision_id, check_outcome) VALUES %s
                               ON CONFLICT (target_key, mondo_id) DO UPDATE SET cutoff_year = EXCLUDED.cutoff_year,
                                 origin = EXCLUDED.origin, origin_year = EXCLUDED.origin_year, grade = EXCLUDED.grade,
                                 sources = EXCLUDED.sources, quote = EXCLUDED.quote,
                                 llm_decision_id = EXCLUDED.llm_decision_id, check_outcome = EXCLUDED.check_outcome,
                                 check_decision_id = NULL""", rows)
        conn.commit()
    print(f"pairs={len(items)} labelled={len(decided)} not reached={len(todo)}")


# --- check ---

CHECK_SYSTEM = f"""You verify one label of what first proposed a pathogen molecule as a drug or vaccine target for a disease. You are given the label (origin, grade, quote, sources and their years) and the cutoff year. Fetch each cited source (search for another copy if a page will not open) and answer:
quote_found: yes if the quote, or the sentence it closely paraphrases, is in a cited source; no if not; could_not_open if no copy could be read.
year_ok: yes if every cited source is dated before the cutoff year; no if any is in or after it; unknown if a date could not be read.
origin_follows: yes if the quote supports the origin under its definition; no if it does not.

Origins:
{DEFINITIONS}"""

CHECK_SCHEMA = {
    "type": "object",
    "properties": {"quote_found": {"type": "string", "enum": ["yes", "no", "could_not_open"]},
                   "year_ok": {"type": "string", "enum": ["yes", "no", "unknown"]},
                   "origin_follows": {"type": "string", "enum": ["yes", "no"]}, "note": {"type": "string"}},
    "required": ["quote_found", "year_ok", "origin_follows", "note"],
    "additionalProperties": False,
}
CHECK_TOOLS = [{"type": "web_search_20260209", "name": "web_search", "max_uses": 4, "blocked_domains": BLOCKED_DOMAINS},
               {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 6, "blocked_domains": BLOCKED_DOMAINS}]


def render_check(p: dict) -> str:
    return (f"Organism: {p['organism']}\nMolecule: {p['molecule']}\nDisease: {p['disease']}\nCutoff year: "
            f"{p['cutoff_year']}\nOrigin: {p['origin']}\nGrade: {p['grade']}\nQuote: {p['quote']}\nSources: "
            + "; ".join(f"{s} ({y})" for s, y in zip(p["sources"], p["source_years"])))


CHECK_TASK = llm.Task(name="pathogen_target_origin_check", prompt_version="v1", schema_version="v1",
                      system=CHECK_SYSTEM, schema=CHECK_SCHEMA, render=render_check,
                      subject_type="pathogen_target_disease", model="claude-sonnet-5", effort="medium",
                      max_tokens=8000, tools=CHECK_TOOLS)


def outcome(out: dict) -> str:
    """supported when every field holds, unverified when a source could not be opened or dated and nothing failed,
    else unsupported."""
    if "no" in (out["quote_found"], out["year_ok"], out["origin_follows"]):
        return "unsupported"
    if out["quote_found"] == "could_not_open" or out["year_ok"] == "unknown":
        return "unverified"
    return "supported"


CHECK_SQL = """SELECT o.target_key, o.mondo_id, o.cutoff_year, o.origin, o.grade, o.quote, o.sources, t.organism,
                      t.molecule, ot.label AS disease, d.parsed_output->'source_years' AS source_years
               FROM preclin.pathogen_target_origin o JOIN preclin.pathogen_target_disease t USING (target_key, mondo_id)
               JOIN preclin.ontology_term ot ON ot.ontology = 'MONDO' AND ot.term_id = o.mondo_id
               JOIN pv_evidence.llm_decision d ON d.llm_decision_id = o.llm_decision_id
               WHERE o.check_outcome = 'not_checked' AND o.grade <> 'none'"""


def check(_args) -> None:
    q = frame.query(CHECK_SQL)
    items = {key(r.target_key, r.mondo_id): {"organism": r.organism, "molecule": r.molecule, "disease": r.disease,
                                              "cutoff_year": int(r.cutoff_year), "origin": r.origin, "grade": r.grade,
                                              "quote": r.quote, "sources": list(r.sources),
                                              "source_years": list(r.source_years)} for r in q.itertuples()}
    decided = llm.decisions(llm.run(CHECK_TASK, items)) if items else []
    rows = [(*k.split("#"), outcome(o), did) for k, did, o in decided]
    with llm.connect() as conn, conn.cursor() as cur:
        execute_values(cur, """UPDATE preclin.pathogen_target_origin o SET check_outcome = v.outcome,
                                 check_decision_id = v.did,
                                 origin = CASE WHEN v.outcome = 'supported' THEN o.origin ELSE 'unclear' END,
                                 grade = CASE WHEN v.outcome = 'supported' THEN o.grade ELSE 'none' END
                               FROM (VALUES %s) AS v(target_key, mondo_id, outcome, did)
                               WHERE (o.target_key, o.mondo_id) = (v.target_key, v.mondo_id)""", rows)
        conn.commit()
    print(f"checked={len(rows)} outcomes={pd.Series([r[2] for r in rows]).value_counts().to_dict()}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("targets", targets), ("build", build), ("label", label), ("check", check)):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        if name == "label":
            p.add_argument("--model", default=None, help="label with this model instead of the task's (refused pairs)")
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
