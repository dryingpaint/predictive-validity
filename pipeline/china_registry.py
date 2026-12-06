"""How much Chinese drug development ClinicalTrials.gov, and so our programs, miss.

    python -m pipeline.china_registry sample   # seeded blocks of CDE registrations, Phase 2/3 details -> sample.csv
    python -m pipeline.china_registry match    # each trial's ClinicalTrials.gov twin and program (Opus, web)
    python -m pipeline.china_registry summary  # shares against our programs -> report/audits/china_registry.json

Frame: China's Drug Clinical Trial Registration and Information Publicity Platform (CDE,
chinadrugtrials.org.cn), where every trial run under a Chinese drug IND must be registered. Its registration
numbers run CTR<year><sequence> with no gaps, so a block of ten (CTR2021123 -> CTR20211230..39) is one search.
`sample` draws BLOCKS_PER_YEAR blocks per year of YEARS, drops bioequivalence studies and titles that name
only Phase 1, reads each remaining registration's detail page in a seeded order and keeps Phase 2, 2/3 and 3
trials until SAMPLE are kept. Pages come through Firecrawl (the site serves a script challenge to plain
clients) and are cached under PAGES.

`match` gives a model each trial's record with the ClinicalTrials.gov studies found by its protocol number
and by any drug code in its drug name or title, and web search for the rest. It names the trial's
ClinicalTrials.gov twin, if any, and the ClinicalTrials.gov trials of the same drug for the same disease.

`summary` looks those trials up in preclin.dev_program_trial: a trial whose drug and disease have a program
there is visible to us; a visible program whose first Phase 2/3 start there is more than LATE_DAYS after
the CDE trial's first consent is dated late. ChiCTR, the registry of investigator-initiated studies, is
outside the frame.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import httpx2
import numpy as np
import pandas as pd
from bs4 import BeautifulSoup
from dotenv import load_dotenv

from pipeline import llm, throttle
from report import frame

load_dotenv(os.path.join(frame.REPO, ".env"))

SEED = 20261206
YEARS = (2020, 2021, 2022)
BLOCKS_PER_YEAR = 40
SAMPLE = 150
LATE_DAYS = 90
WORKERS = 2  # concurrent Firecrawl scrapes, together held to FIRECRAWL_PER_SECOND
FIRECRAWL_PER_SECOND = 11 / 60  # the plan allows 12 requests a minute
SCRAPE_ATTEMPTS = 6
CTGOV_PER_SECOND = 0.75  # ClinicalTrials.gov's API answers 429 above about 50 requests a minute
CDE = "https://www.chinadrugtrials.org.cn"
FIRECRAWL = "https://api.firecrawl.dev/v2/scrape"
CTGOV = "https://clinicaltrials.gov/api/v2/studies"
OUT = os.path.join(frame.REPO, "report", "output", "china_registry")
PAGES = os.path.join(OUT, "pages")
SAMPLE_CSV = os.path.join(frame.REPO, "report", "audits", "china_registry_sample.csv")
RESULT = os.path.join(frame.REPO, "report", "audits", "china_registry.json")

BE = re.compile(r"生物等效|\bBE\b|一致性评价")
PHASE1_ONLY = re.compile(r"(?<![IⅠⅡⅢ1-3/])(I|Ⅰ|1)[ab]?\s*期")
PHASE23 = re.compile(r"(II|Ⅱ|III|Ⅲ|2|3)\s*[ab]?\s*期")
CODE = re.compile(r"\b[A-Z]{1,6}-?[0-9]{2,}[A-Za-z0-9-]*\b")


def scrape(url: str, fmt: str) -> str:
    """A page's markdown or html through Firecrawl, cached by URL."""
    os.makedirs(PAGES, exist_ok=True)
    path = os.path.join(PAGES, re.sub(r"[^A-Za-z0-9]+", "_", url.split("//", 1)[1])[-150:] + "." + fmt)
    if os.path.exists(path):
        with open(path) as f:
            return f.read()
    for attempt in range(SCRAPE_ATTEMPTS):
        throttle.wait("firecrawl", FIRECRAWL_PER_SECOND)
        try:
            r = httpx2.post(FIRECRAWL, json={"url": url, "formats": [fmt]}, timeout=180,
                            headers={"Authorization": f"Bearer {os.environ['FIRECRAWL_API_KEY']}"})
        except httpx2.TransportError:
            if attempt == SCRAPE_ATTEMPTS - 1:
                raise
            time.sleep(30)
            continue
        if r.status_code not in (429, 502, 503, 504):
            break
        time.sleep(int(r.headers.get("retry-after", 5)) * (attempt + 1))
    r.raise_for_status()
    text = r.json()["data"][fmt]
    with open(path, "w") as f:
        f.write(text)
    return text


def block(prefix: str) -> list[dict]:
    """The registrations whose number starts with prefix: number, detail id and list title."""
    soup = BeautifulSoup(scrape(f"{CDE}/clinicaltrials.searchlist.dhtml?reg_no={prefix}", "html"), "lxml")
    rows = []
    for tr in soup.select("table.searchTable tr")[1:]:
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        a = tr.find("a", id=True)
        if a and len(cells) == 6 and cells[1].startswith(prefix):
            rows.append({"reg_no": cells[1], "detail_id": a["id"], "drug": cells[3], "indication": cells[4],
                         "list_title": cells[5]})
    return rows


def year_count(year: int) -> int:
    md = scrape(f"{CDE}/clinicaltrials.searchlist.dhtml?reg_no=CTR{year}", "markdown")
    return int(re.search(r"共 _(\d+)_ 条记录", md).group(1))


def cells(md: str) -> dict[str, str]:
    """Label -> value from the detail page's two- and four-column tables (first occurrence of a label)."""
    out: dict[str, str] = {}
    for line in md.splitlines():
        if not line.startswith("|"):
            continue
        parts = [p.strip() for p in line.strip().strip("|").split("|")]
        for k, v in zip(parts[0::2], parts[1::2]):
            k = k.rstrip(":：")
            if k and not k.isdigit() and k not in out:
                out[k] = re.sub(r"<br>\s*", "; ", v).strip()
    return out


def first_date(value: str | None) -> str | None:
    m = re.search(r"\d{4}-\d{2}-\d{2}", value or "")
    return m.group(0) if m else None


def detail(detail_id: str) -> dict:
    md = scrape(f"{CDE}/clinicaltrials.searchlistdetail.dhtml?id={detail_id}", "markdown")
    c = cells(md)
    purpose = re.search(r"1、试验目的\s+(.+?)\s+2、试验设计", md, re.S)
    return {"phase": c.get("试验分期"), "scope": c.get("试验范围"), "applicant": c.get("申请人名称"),
            "drug_type": c.get("药物类型"), "protocol_no": c.get("试验方案编号"),
            "title": c.get("试验专业题目"), "first_posted": first_date(c.get("首次公示信息日期")),
            "first_consent": first_date(c.get("第一例受试者签署知情同意书日期")),
            "first_enrolled": first_date(c.get("第一例受试者入组日期")),
            "status": c.get("试验状态"), "purpose": purpose.group(1).strip()[:1500] if purpose else None}


def screen(title: str) -> str:
    """Why a list title is skipped before its detail page is read ("" when it is read)."""
    if BE.search(title):
        return "bioequivalence"
    return "phase 1 title" if PHASE1_ONLY.search(title) and not PHASE23.search(title) else ""


def phase23(phase: str | None) -> bool:
    return bool(phase) and bool(re.search(r"II|Ⅱ|III|Ⅲ", phase)) and not re.search(r"IV|Ⅳ", phase)


def sample(_args) -> None:
    rng = np.random.default_rng(SEED)
    prefixes = [(y, f"CTR{y}{b:03d}") for y in YEARS
                for b in sorted(rng.choice(year_count(y) // 10 + 1, BLOCKS_PER_YEAR, replace=False))]
    with ThreadPoolExecutor(WORKERS) as ex:
        rows = [dict(r, year=y) for (y, _), rs in zip(prefixes, ex.map(lambda yp: block(yp[1]), prefixes))
                for r in rs]
    frame_rows = pd.DataFrame(rows)
    frame_rows["screened_out"] = frame_rows.list_title.map(screen)
    cand = frame_rows[frame_rows.screened_out.eq("")].sample(frac=1, random_state=SEED)
    kept, read = [], 0
    with ThreadPoolExecutor(WORKERS) as ex:
        for start in range(0, len(cand), WORKERS):
            chunk = list(cand.iloc[start:start + WORKERS].itertuples(index=False))
            for r, d in zip(chunk, ex.map(lambda r: detail(r.detail_id), chunk)):
                if len(kept) < SAMPLE:
                    read += 1
                    if phase23(d["phase"]):
                        kept.append({**r._asdict(), **d})
            if len(kept) == SAMPLE:
                break
    out = pd.DataFrame(kept)
    out.to_csv(SAMPLE_CSV, index=False)
    print(json.dumps({"registrations": len(frame_rows),
                      "screened_out": frame_rows.screened_out.value_counts().to_dict(),
                      "details_read": read, "phase23_kept": len(out),
                      "phase23_share_of_read": round(len(out) / read, 3)}, ensure_ascii=False))


def ctgov_search(param: str, value: str) -> list[dict]:
    for attempt in range(SCRAPE_ATTEMPTS):
        throttle.wait("ctgov_api", CTGOV_PER_SECOND)
        r = httpx2.get(CTGOV, params={param: value, "pageSize": 20, "fields": (
            "NCTId,BriefTitle,OrgStudyId,SecondaryId,Phase,StartDate,LeadSponsorName,Condition,InterventionName")},
            timeout=60)
        if r.status_code != 429:
            break
        time.sleep(30 * (attempt + 1))
    if r.status_code == 400:  # a protocol number the search syntax cannot parse
        return []
    r.raise_for_status()
    out = []
    for s in r.json().get("studies", []):
        p = s["protocolSection"]
        out.append({"nct_id": p["identificationModule"]["nctId"],
                    "title": p["identificationModule"].get("briefTitle"),
                    "org_study_id": p["identificationModule"].get("orgStudyIdInfo", {}).get("id"),
                    "secondary_ids": [i.get("id") for i in p["identificationModule"].get("secondaryIdInfos", [])],
                    "phases": p.get("designModule", {}).get("phases"),
                    "start": p.get("statusModule", {}).get("startDateStruct", {}).get("date"),
                    "sponsor": p.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("name"),
                    "conditions": p.get("conditionsModule", {}).get("conditions"),
                    "interventions": [i.get("name") for i in p.get("armsInterventionsModule", {})
                                      .get("interventions", [])]})
    return out


def candidates(r: pd.Series) -> list[dict]:
    """ClinicalTrials.gov studies found by the trial's protocol number or registration number, and by drug
    codes in its drug name or title, cached per trial."""
    path = os.path.join(OUT, "candidates", f"{r.reg_no}.json")
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    found: dict[str, dict] = {}
    for param, value in ([("query.term", r.protocol_no)] if isinstance(r.protocol_no, str)
                         and len(r.protocol_no) >= 5 and r.protocol_no.isascii() else []) + \
                        [("query.term", r.reg_no)] + \
                        [("query.intr", c) for c in dict.fromkeys(CODE.findall(f"{r.drug} {r.title}"))][:3]:
        for s in ctgov_search(param, value):
            found.setdefault(s["nct_id"], dict(s, found_by=f"{param}={value}"))
    out = list(found.values())[:40]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(out, f, ensure_ascii=False)
    return out


MATCH_SYSTEM = """You link a trial registered on China's drug trial platform (CDE, chinadrugtrials.org.cn) to ClinicalTrials.gov.

You get the CDE record (in Chinese) and the ClinicalTrials.gov studies a search by its protocol number, its CDE number and its drug codes returned. Use web search and fetch (clinicaltrials.gov pages, company pipelines, news) for anything the list does not settle, above all the drug's English name or code when the record gives only a Chinese name.

Answer:
- drug_en: the drug's English name or development code; indication_en: the disease in English.
- drug_kind: novel (a new active substance not approved anywhere when the trial was registered), approved_elsewhere (approved in another country or for another disease), biosimilar_or_generic, or tcm (traditional Chinese medicine or natural product).
- applicant_china: true when the applicant is a company or institution headquartered in mainland China, Hong Kong or Macau (a multinational's China subsidiary is false).
- twin_nct: the ClinicalTrials.gov record of this same trial (same protocol number, or same drug, disease, phase, design and sponsor, typically the global or China-only registration of the same study), or null.
- program_ncts: up to ten ClinicalTrials.gov trials of this same drug in this same disease (any phase, any country, the twin included), earliest start first; empty when none exists.
- basis: one or two sentences on how you decided.

Name only NCT ids that appear in the candidate list or on a page you retrieved."""
MATCH_SCHEMA = {"type": "object", "additionalProperties": False,
                "required": ["drug_en", "indication_en", "drug_kind", "applicant_china", "twin_nct",
                             "program_ncts", "basis"],
                "properties": {"drug_en": {"type": "string"}, "indication_en": {"type": "string"},
                               "drug_kind": {"type": "string", "enum": ["novel", "approved_elsewhere",
                                                                        "biosimilar_or_generic", "tcm"]},
                               "applicant_china": {"type": "boolean"},
                               "twin_nct": {"type": ["string", "null"]},
                               "program_ncts": {"type": "array", "items": {"type": "string"}},
                               "basis": {"type": "string"}}}
NCT = re.compile(r"NCT\d{8}")


def check_match(p: dict, out: dict) -> None:
    named = ([out["twin_nct"]] if out["twin_nct"] else []) + out["program_ncts"]
    if any(not NCT.fullmatch(n) for n in named):
        raise ValueError("an id is not an NCT id")
    seen = {c["nct_id"] for c in p["candidates"]} | set(NCT.findall(" ".join(out.get("retrieved_urls", []))))
    if any(n not in seen and not registered(n) for n in named):
        raise ValueError("an NCT id is not a candidate, not retrieved and not on ClinicalTrials.gov")


def registered(nct_id: str) -> bool:
    """Whether ClinicalTrials.gov holds the study (an id read from a search snippet rather than a fetched page)."""
    for attempt in range(SCRAPE_ATTEMPTS):
        throttle.wait("ctgov_api", CTGOV_PER_SECOND)
        r = httpx2.get(f"{CTGOV}/{nct_id}", params={"fields": "NCTId"}, timeout=60)
        if r.status_code != 429:
            return r.status_code == 200
        time.sleep(30 * (attempt + 1))
    r.raise_for_status()
    return False


def render(p: dict) -> str:
    rec = {k: p[k] for k in ("reg_no", "drug", "drug_type", "indication", "title", "phase", "scope", "applicant",
                             "protocol_no", "first_consent", "purpose")}
    return (f"CDE record:\n{json.dumps(rec, ensure_ascii=False, indent=1)}\n\n"
            f"ClinicalTrials.gov candidates:\n{json.dumps(p['candidates'], ensure_ascii=False, indent=1)}")


MATCH_TASK = llm.Task(name="china_registry_match", prompt_version="v1", schema_version="v1",
                      system=MATCH_SYSTEM, schema=MATCH_SCHEMA, render=render, subject_type="cde_trial",
                      validate=check_match, model="claude-opus-5-5", effort="medium", max_tokens=12000,
                      tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 8},
                             {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 8}])


def nullable(v):
    return None if isinstance(v, float) and np.isnan(v) else v


def match(_args) -> None:
    s = pd.read_csv(SAMPLE_CSV)
    items = {r.reg_no: {**{k: nullable(r[k]) for k in ("reg_no", "drug", "drug_type", "indication", "title",
                                                       "phase", "scope", "applicant", "protocol_no",
                                                       "first_consent", "purpose")},
                        "candidates": candidates(r)} for _, r in s.iterrows()}
    run_id = llm.run(MATCH_TASK, items)
    with open(os.path.join(OUT, "match_run.txt"), "w") as f:
        f.write(str(run_id))
    print(run_id)


PROGRAMS_SQL = """
SELECT t.nct_id, p.program_id, p.moiety_id, p.mondo_id, LEAST(p.ph2_start, p.ph3_start) AS ph23_start
FROM preclin.dev_program_trial t JOIN preclin.dev_program p USING (program_id)
WHERE t.nct_id = ANY(%s)"""


def wilson(k: int, n: int) -> list[float]:
    if n == 0:
        return [float("nan")] * 2
    z, ph = 1.96, k / n
    c = (ph + z * z / (2 * n)) / (1 + z * z / n)
    h = z * np.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(c - h, 3), round(c + h, 3)]


def share(d: pd.DataFrame, col: str) -> dict:
    k, n = int(d[col].sum()), len(d)
    return {"n": n, "k": k, "share": round(k / n, 3) if n else None, "ci95": wilson(k, n)}


def summary(_args) -> None:
    s = pd.read_csv(SAMPLE_CSV)
    with open(os.path.join(OUT, "match_run.txt")) as f:
        run_id = f.read().strip()
    m = pd.DataFrame([{"reg_no": k, **o} for k, _, o in llm.decisions(run_id)])
    d = s.merge(m, on="reg_no")
    d["named"] = [([t] if isinstance(t, str) else []) + list(p) for t, p in zip(d.twin_nct, d.program_ncts)]
    ncts = sorted({n for ns in d.named for n in ns})
    progs = frame.query(PROGRAMS_SQL, (ncts,))
    by_nct = progs.groupby("nct_id")
    d["twin"] = d.twin_nct.notna()
    d["on_ctgov"] = d.named.map(len).gt(0)
    d["programs"] = [sorted({int(p) for n in ns if n in by_nct.groups for p in by_nct.get_group(n).program_id})
                     for ns in d.named]
    d["visible"] = d.programs.map(len).gt(0)
    starts = progs.drop_duplicates("program_id").set_index("program_id").ph23_start
    d["our_ph23_start"] = [min((starts[p] for p in ps if pd.notna(starts[p])), default=None) for ps in d.programs]
    cde = pd.to_datetime(d.first_consent.fillna(d.first_posted))
    ours = pd.to_datetime(d.our_ph23_start)
    d["lag_days"] = (ours - cde).dt.days
    d["late"] = d.visible & (ours.isna() | d.lag_days.gt(LATE_DAYS))
    d["international"] = d.scope.fillna("").str.contains("国际")
    d["where"] = np.where(d.visible, "our_programs", np.where(d.on_ctgov, "ctgov_not_our_programs", "cde_only"))
    d.drop(columns=["purpose", "named"]).to_csv(os.path.join(OUT, "matched.csv"), index=False)

    def block_of(x: pd.DataFrame) -> dict:
        vis = x[x.visible]
        return {"twin_on_ctgov": share(x, "twin"), "program_on_ctgov": share(x, "on_ctgov"),
                "program_in_ours": share(x, "visible"), "late_of_visible": share(vis, "late"),
                "median_lag_days_of_late": float(vis[vis.late].lag_days.median()) if vis.late.any() else None}

    groups = {"all": d, "applicant_china": d[d.applicant_china], "applicant_foreign": d[~d.applicant_china],
              "domestic_trial": d[~d.international], "international_trial": d[d.international],
              "novel_drug": d[d.drug_kind.eq("novel")],
              "novel_drug_china_applicant": d[d.drug_kind.eq("novel") & d.applicant_china]}
    for y in YEARS:
        groups[f"year_{y}"] = d[d.year.eq(y)]
    out = {"task": MATCH_TASK.name, "run": run_id, "seed": SEED, "years": list(YEARS), "sample": len(d),
           "late_days": LATE_DAYS, "drug_kind": d.drug_kind.value_counts().to_dict(),
           "groups": {k: block_of(v) for k, v in groups.items()},
           "where_by_kind": pd.crosstab(d.drug_kind + "|" + d.applicant_china.map({True: "china", False: "foreign"}),
                                        d["where"]).to_dict("index"),
           "not_visible": d[~d.visible][["reg_no", "drug_en", "indication_en", "drug_kind", "applicant_china",
                                         "where", "twin_nct"]].to_dict("records"),
           "built": date.today().isoformat()}
    with open(RESULT, "w") as f:
        json.dump(out, f, indent=1, ensure_ascii=False, default=str)
    print(json.dumps(out["groups"], indent=1))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sample").set_defaults(fn=sample)
    sub.add_parser("match").set_defaults(fn=match)
    sub.add_parser("summary").set_defaults(fn=summary)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
