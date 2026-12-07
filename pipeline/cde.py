"""China's drug-trial registry (CDE, chinadrugtrials.org.cn) as a second source of Phase 2 and 3 entries.

    python -m pipeline.cde fetch [--years 2013-2019]  # every registration's list row; detail pages of the rest
    python -m pipeline.cde load                       # preclin.cde_trial from the fetched pages
    python -m pipeline.cde resolve                    # drug, targets, disease, role and ClinicalTrials.gov twin

Every trial run under a Chinese drug IND is registered on the CDE platform, from 2013. The site serves a script
challenge to plain HTTP clients, so pages are read with a headless Chrome (Playwright, channel "chrome"): a year's
registrations are the search reg_no=CTR<year>, paged 20 rows at a time; the query's first detail page opens from
the list page's own form, and each later one by its position in the query (gotopage on a detail page). Bioequivalence studies and titles that name only Phase 1 (screen) are not
opened. Pages are cached under PAGES.

`resolve` works every Phase 2 or 3 registration (phase23) whose drug is not traditional Chinese medicine:
- a model with web search (RESOLVE_TASK) reads the record and gives the drug's English name, other names and codes,
  its kind and mechanism, the disease in English, an English title and whether the applicant is a company;
- the drug is an existing entity (preclin.moiety) when one of its names matches exactly one entity's name, code or
  alias (match_moiety), and then has that entity's primary targets; any other drug gets its targets from
  pipeline.targets TASK, shown the registry's names, the mechanism and the disease;
- the disease goes through pipeline.indications map_names; whether the drug acts on it, through
  pipeline.target_disease ROLE_TASK;
- the trial's ClinicalTrials.gov twin is the study whose org study id or secondary id is its protocol number.
preclin.cde_trial_resolution stores the result; pipeline.target_disease entries_cde reads it.
"""
from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import os
import re
import time
from datetime import datetime, timezone

import httpx2
import pandas as pd
from bs4 import BeautifulSoup
from psycopg2.extras import execute_values

from pipeline import indications, llm, targets, throttle
from report import frame

CDE = "https://www.chinadrugtrials.org.cn"
YEARS = (2013, 2019)  # the registry starts in 2013; the report's window ends in 2019
PAGES = os.path.join(frame.REPO, "report", "output", "cde")
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/143.0.0.0 Safari/537.36")
PAUSE_MS = 400  # between page loads in one tab, to keep the load on the registry light
TABS = 3  # years read at once, each in its own tab

BE = re.compile(r"生物等效|\bBE\b|一致性评价")
PHASE1_ONLY = re.compile(r"(?<![IⅠⅡⅢ1-3/])(I|Ⅰ|1)[ab]?\s*期")
PHASE23 = re.compile(r"(II|Ⅱ|III|Ⅲ|2|3)\s*[ab]?\s*期")


def screen(title: str) -> str:
    """Why a list title is skipped before its detail page is read ("" when it is read)."""
    if BE.search(title):
        return "bioequivalence"
    return "phase 1 title" if PHASE1_ONLY.search(title) and not PHASE23.search(title) else ""


def phase23(phase: str | None) -> bool:
    """A Phase 2, 2/3 or 3 trial, including a combined Phase 1/2 one, not Phase 4."""
    return bool(phase) and bool(re.search(r"II|Ⅱ|III|Ⅲ", phase)) and not re.search(r"IV|Ⅳ", phase)


def list_path(year: int) -> str:
    return os.path.join(PAGES, f"list_{year}.json")


def detail_path(reg_no: str) -> str:
    return os.path.join(PAGES, "detail", f"{reg_no}.html.gz")


async def open_list(pg, year: int) -> int:
    await pg.goto(f"{CDE}/clinicaltrials.searchlist.dhtml?reg_no=CTR{year}", wait_until="networkidle",
                  timeout=120000)
    m = re.search(r"共\s*(\d+)\s*页", await pg.inner_text("body"))
    return int(m.group(1)) if m else 0


async def list_rows(pg) -> list[dict]:
    return await pg.eval_on_selector_all("table.searchTable tr", """trs => trs.slice(1).map(tr => {
        const td = [...tr.querySelectorAll('td')].map(x => x.innerText.trim());
        const a = tr.querySelector('a[id]');
        return {reg_no: td[1], status: td[2], drug: td[3], indication: td[4], title: td[5],
                detail_id: a ? a.id : null, ckm_index: a ? a.getAttribute('name') : null};
    })""")


async def open_first_detail(pg, year: int, first: dict) -> None:
    """The query's first detail page, opened through the list page's form; on a detail page gotopage(k) then opens
    the query's k-th registration."""
    await open_list(pg, year)
    async with pg.expect_navigation(wait_until="networkidle", timeout=120000):
        await pg.evaluate("""([id, idx]) => { const f = document.getElementById('searchfrm');
            document.getElementById('ckm_index').value = idx; document.getElementById('id').value = id;
            f.removeAttribute('target'); f.action = '/clinicaltrials.searchlistdetail.dhtml'; f.submit(); }""",
                          [first["detail_id"], first["ckm_index"]])


async def fetch_year(ctx, year: int) -> None:
    """The year's list rows (cached as one file), then the detail page of every row screen keeps."""
    pg = await ctx.new_page()
    if os.path.exists(list_path(year)):
        with open(list_path(year)) as f:
            rows = json.load(f)
    else:
        pages = await open_list(pg, year)
        rows = await list_rows(pg)
        for n in range(2, pages + 1):
            async with pg.expect_navigation(wait_until="networkidle", timeout=120000):
                await pg.evaluate(f"gotopage({n})")
            rows += await list_rows(pg)
            await pg.wait_for_timeout(PAUSE_MS)
        rows = [r for r in rows if r["reg_no"]]
        with open(list_path(year), "w") as f:
            json.dump(rows, f, ensure_ascii=False)
    todo = [(k, r) for k, r in enumerate(rows, 1)
            if not screen(r["title"]) and not os.path.exists(detail_path(r["reg_no"]))]
    print(f"{year}: {len(rows)} registrations, {len(todo)} detail pages to read", flush=True)
    if todo:
        await open_first_detail(pg, year, rows[0])
    for i, (k, r) in enumerate(todo):
        for attempt in range(3):
            try:
                async with pg.expect_navigation(wait_until="networkidle", timeout=60000):
                    await pg.evaluate(f"gotopage({k})")
                html = await pg.content()
                if r["reg_no"] not in html or "试验分期" not in html:
                    raise ValueError("detail page incomplete")
                with gzip.open(detail_path(r["reg_no"]), "wt") as f:
                    f.write(html)
                break
            except Exception as e:  # a challenge page or a timeout: reopen the query and try again
                print(f"{r['reg_no']}: {e!s:.120}", flush=True)
                await open_first_detail(pg, year, rows[0])
        await pg.wait_for_timeout(PAUSE_MS)
        if (i + 1) % 200 == 0:
            print(f"{year}: {i + 1}/{len(todo)}", flush=True)
    await pg.close()


async def fetch_years(years: range) -> None:
    from playwright.async_api import async_playwright
    os.makedirs(os.path.join(PAGES, "detail"), exist_ok=True)
    async with async_playwright() as p:
        b = await p.chromium.launch(channel="chrome", headless=True,
                                    args=["--headless=new", "--disable-blink-features=AutomationControlled"])
        ctx = await b.new_context(locale="zh-CN", user_agent=USER_AGENT)
        queue = list(years)

        async def worker():
            while queue:
                await fetch_year(ctx, queue.pop(0))
        await asyncio.gather(*(worker() for _ in range(min(TABS, len(queue)))))
        await b.close()


def fetch(args) -> None:
    lo, hi = (int(x) for x in args.years.split("-"))
    asyncio.run(fetch_years(range(lo, hi + 1)))


def cells(html: str) -> dict[str, str]:
    """Label -> value from the detail page's label/value table rows (first occurrence of a label)."""
    out: dict[str, str] = {}
    for tr in BeautifulSoup(html, "lxml").find_all("tr"):
        parts = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)) for c in tr.find_all(["td", "th"], recursive=False)]
        for k, v in zip(parts[0::2], parts[1::2]):
            k = k.rstrip(":：")
            if k and not k.isdigit() and k not in out:
                out[k] = v
    return out


def first_date(value: str | None) -> str | None:
    m = re.search(r"\d{4}-\d{2}-\d{2}", value or "")
    return m.group(0) if m else None


def section(text: str, start: str, end: str, limit: int) -> str | None:
    m = re.search(re.escape(start) + r"\s*(.+?)\s*" + re.escape(end), text, re.S)
    return m.group(1).strip()[:limit] if m else None


def detail(html: str) -> dict:
    """The fields of one detail page."""
    c = cells(html)
    text = re.sub(r"\s+", " ", BeautifulSoup(html, "lxml").get_text(" "))
    return {"phase": c.get("试验分期"), "scope": c.get("试验范围"), "applicant": c.get("申请人名称"),
            "drug_type": c.get("药物类型"), "protocol_no": c.get("试验方案编号") or None,
            "scientific_title": c.get("试验专业题目"), "first_posted": first_date(c.get("首次公示信息日期")),
            "first_consent": first_date(c.get("第一例受试者签署知情同意书日期")),
            "first_enrolled": first_date(c.get("第一例受试者入组日期")),
            "purpose": section(text, "1、试验目的", "2、试验设计", 1500),
            "arms": section(text, "4、试验分组", "5、终点指标", 1500)}


def load(_args) -> None:
    """preclin.cde_trial from the cached list rows and detail pages."""
    rows = []
    for name in sorted(os.listdir(PAGES)):
        m = re.fullmatch(r"list_(\d{4})\.json", name)
        if not m:
            continue
        with open(os.path.join(PAGES, name)) as f:
            for r in json.load(f):
                path = detail_path(r["reg_no"])
                d = {}
                if os.path.exists(path):
                    with gzip.open(path, "rt") as f2:
                        d = detail(f2.read())
                when = datetime.fromtimestamp(os.path.getmtime(path if d else os.path.join(PAGES, name)),
                                              timezone.utc)
                rows.append((r["reg_no"], r["status"], r["drug"], r["indication"], r["title"],
                             screen(r["title"]) or None, d.get("phase"), d.get("scope"), d.get("applicant"),
                             d.get("drug_type"), d.get("protocol_no"), d.get("scientific_title"),
                             d.get("first_posted"), d.get("first_consent"), d.get("first_enrolled"),
                             d.get("purpose"), d.get("arms"), when))
    rows = list({r[0]: r for r in rows}.values())  # a registration seen on two list pages (the list moved while paged)
    with llm.connect() as conn, conn.cursor() as cur:
        execute_values(cur, """INSERT INTO preclin.cde_trial (reg_no, status, drug, indication, title, screened_out,
                                 phase, scope, applicant, drug_type, protocol_no, scientific_title, first_posted,
                                 first_consent, first_enrolled, purpose, arms, fetched_at) VALUES %s
                               ON CONFLICT (reg_no) DO UPDATE SET status = EXCLUDED.status, drug = EXCLUDED.drug,
                                 indication = EXCLUDED.indication, title = EXCLUDED.title,
                                 screened_out = EXCLUDED.screened_out, phase = EXCLUDED.phase,
                                 scope = EXCLUDED.scope, applicant = EXCLUDED.applicant,
                                 drug_type = EXCLUDED.drug_type, protocol_no = EXCLUDED.protocol_no,
                                 scientific_title = EXCLUDED.scientific_title, first_posted = EXCLUDED.first_posted,
                                 first_consent = EXCLUDED.first_consent, first_enrolled = EXCLUDED.first_enrolled,
                                 purpose = EXCLUDED.purpose, arms = EXCLUDED.arms, fetched_at = EXCLUDED.fetched_at""",
                       rows, page_size=1000)
        conn.commit()
    read = [r for r in rows if r[6]]
    print(f"{len(rows):,} registrations; {len(read):,} detail pages; "
          f"{sum(1 for r in read if phase23(r[6])):,} Phase 2 or 3")


RESOLVE_SYSTEM = """You read a registration on China's drug clinical trial platform (CDE, chinadrugtrials.org.cn), in Chinese, and say what drug it tests in which disease.

- drug_en: the investigational drug's English name: its INN when it has one, else its development code (e.g. SHR-1210 -> camrelizumab; 注射用艾普拉唑钠 -> ilaprazole). For a fixed-dose combination, the components joined by " + ". For a biosimilar, the reference product's INN.
- drug_names: every other name and code you know or find for the same drug (INN, codes such as SHR-1210 and SHR1210, brand names), in Latin script; empty when there are none.
- drug_kind: novel (a new active substance not approved anywhere when the trial was registered), approved_elsewhere (approved in another country or for another disease), biosimilar_or_generic, or tcm (traditional Chinese medicine or a natural-product extract).
- mechanism: one line on how the drug acts and on what molecular target (e.g. "anti-PD-1 humanized IgG4 monoclonal antibody"; "irreversible BTK inhibitor"); "unknown" when neither the record nor a source says.
- disease_en: the disease the trial treats, in standard English, at the level a drug program names its indication (leave out line of therapy, stage, biomarker subgroup); for a symptom, procedure or healthy-volunteer study, say that in plain words.
- title_en: the scientific title in English, one line.
- industry: true when the applicant is a company (including a company's research subsidiary); false for a hospital, university or research institute.

Search the web for an unfamiliar Chinese drug name or code (the company's pipeline, ClinicalTrials.gov, news) before answering; never guess a mechanism for an unrecognised code."""
RESOLVE_SCHEMA = {"type": "object", "additionalProperties": False,
                  "required": ["drug_en", "drug_names", "drug_kind", "mechanism", "disease_en", "title_en",
                               "industry"],
                  "properties": {"drug_en": {"type": "string"},
                                 "drug_names": {"type": "array", "items": {"type": "string"}},
                                 "drug_kind": {"type": "string", "enum": ["novel", "approved_elsewhere",
                                                                          "biosimilar_or_generic", "tcm"]},
                                 "mechanism": {"type": "string"}, "disease_en": {"type": "string"},
                                 "title_en": {"type": "string"}, "industry": {"type": "boolean"}}}
RECORD_FIELDS = ("reg_no", "drug", "drug_type", "indication", "scientific_title", "phase", "applicant", "purpose",
                 "arms")


def render_resolve(p: dict) -> str:
    return "CDE record:\n" + json.dumps({k: p[k] for k in RECORD_FIELDS}, ensure_ascii=False, indent=1)


RESOLVE_TASK = llm.Task(name="cde_trial_resolve", prompt_version="v1", schema_version="v1", system=RESOLVE_SYSTEM,
                        schema=RESOLVE_SCHEMA, render=render_resolve, subject_type="cde_trial",
                        model="claude-sonnet-5", effort="low", max_tokens=6000,
                        tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 4}])

CTGOV = "https://clinicaltrials.gov/api/v2/studies"
CTGOV_PER_SECOND = 0.75  # ClinicalTrials.gov's API answers 429 above about 50 requests a minute
TWIN_BATCH = 25  # protocol numbers searched in one request


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def moiety_names() -> dict[str, set[int]]:
    """Normalised name, code or alias -> the entities carrying it."""
    m = frame.query("SELECT moiety_id, name, code_names, aliases FROM preclin.moiety")
    out: dict[str, set[int]] = {}
    for r in m.itertuples(index=False):
        for n in [r.name, *(r.code_names or []), *(r.aliases or [])]:
            if n and len(norm(n)) >= 3:
                out.setdefault(norm(n), set()).add(int(r.moiety_id))
    return out


def match_moiety(names: list[str], index: dict[str, set[int]]) -> int | None:
    """The one entity any of names matches exactly (normalised); None when none or several do."""
    hits = {m for n in names for m in index.get(norm(n), ())}
    return hits.pop() if len(hits) == 1 else None


def twins(protocols: dict[str, str]) -> dict[str, str]:
    """reg_no -> NCT id of the ClinicalTrials.gov study whose org study id or a secondary id is its protocol number."""
    by_protocol = {}
    for reg, pno in protocols.items():
        by_protocol.setdefault(pno.strip().upper(), []).append(reg)
    keys = [k for k in by_protocol if k.isascii() and len(k) >= 5 and '"' not in k]
    out: dict[str, str] = {}
    for i in range(0, len(keys), TWIN_BATCH):
        batch = keys[i:i + TWIN_BATCH]
        throttle.wait("ctgov_api", CTGOV_PER_SECOND)
        params = {"query.id": " OR ".join(f'"{k}"' for k in batch), "pageSize": 1000,
                  "fields": "NCTId,OrgStudyId,SecondaryId"}
        for attempt in range(6):
            r = httpx2.get(CTGOV, params=params, timeout=120)
            if r.status_code != 429:
                break
            time.sleep(30 * (attempt + 1))
        if r.status_code == 400:
            continue
        r.raise_for_status()
        for st in r.json().get("studies", []):
            ident = st["protocolSection"]["identificationModule"]
            ids = [ident.get("orgStudyIdInfo", {}).get("id", "")] + [x.get("id", "")
                                                                     for x in ident.get("secondaryIdInfos", [])]
            for x in ids:
                for reg in by_protocol.get(x.strip().upper(), []):
                    out.setdefault(reg, ident["nctId"])
    return out


TRIALS_SQL = """SELECT reg_no, drug, drug_type, indication, scientific_title, phase, applicant, purpose, arms,
                       protocol_no, coalesce(first_consent, first_posted) AS entry
                FROM preclin.cde_trial WHERE screened_out IS NULL AND phase IS NOT NULL"""


def resolve(_args) -> None:
    t = frame.query(TRIALS_SQL)
    t = t[t.phase.map(phase23) & ~t.drug_type.fillna("").str.contains("中药")]
    items = {r.reg_no: {k: (None if pd.isna(getattr(r, k)) else getattr(r, k)) for k in RECORD_FIELDS}
             for r in t.itertuples(index=False)}
    res = {k: (did, o) for k, did, o in llm.decisions(llm.run(RESOLVE_TASK, items))}
    t = t[t.reg_no.isin(res)].copy()
    t["did"] = t.reg_no.map(lambda k: res[k][0])
    for f in RESOLVE_SCHEMA["required"]:
        t[f] = t.reg_no.map(lambda k, f=f: res[k][1][f])
    print(f"{len(items):,} Phase 2 or 3 registrations outside TCM; {len(res):,} resolved", flush=True)

    index = moiety_names()
    t["moiety_id"] = [match_moiety([d, *n], index) for d, n in zip(t.drug_en, t.drug_names)]
    mt = frame.query("""SELECT mt.moiety_id, t.ensembl_id FROM preclin.moiety_target mt
                        JOIN public.targets t ON t.id = mt.target_id
                        WHERE mt.is_primary AND t.ensembl_id IS NOT NULL""")
    by_moiety = mt.groupby("moiety_id").ensembl_id.apply(lambda s: sorted(set(s))).to_dict()

    # drugs outside our entities: pipeline.targets TASK, once per drug
    new = t[t.moiety_id.isna() & t.drug_kind.ne("tcm")]
    drugs = {}
    for r in new.itertuples(index=False):
        key = "cde:" + norm(r.drug_en)
        it = drugs.setdefault(key, {"name": r.drug_en, "codes": sorted(set(r.drug_names))[:8], "modality": None,
                                    "strings": [], "chembl": [], "diseases": [], "titles": []})
        it["strings"] = sorted(set(it["strings"]) | {r.drug})[:6]
        it["chembl"] = sorted(set(it["chembl"]) | {f"Mechanism (from the registry and the web): {r.mechanism}"})[:3]
        it["diseases"] = sorted(set(it["diseases"]) | {r.disease_en})[:8]
        it["titles"] = sorted(set(it["titles"]) | {r.title_en})[:5]
    with llm.connect() as conn, conn.cursor() as cur:
        targets.load_symbols(cur)
        cur.execute("SELECT id, ensembl_id FROM public.targets WHERE ensembl_id IS NOT NULL")
        ens = dict(cur.fetchall())
    tdec = {k: (did, o) for k, did, o in llm.decisions(llm.run(targets.TASK, drugs))}
    new_targets = {k: (did, sorted({ens[targets.SYMBOL_TARGET[x["symbol"]]] for x in o["targets"]
                                    if x["primary"] and ens.get(targets.SYMBOL_TARGET[x["symbol"]])}))
                   for k, (did, o) in tdec.items()}
    t["drug_key"] = "cde:" + t.drug_en.map(norm)
    t["ensembl_ids"] = [by_moiety.get(int(m), []) if pd.notna(m) else new_targets.get(k, (None, []))[1]
                        for m, k in zip(t.moiety_id, t.drug_key)]
    t["target_source"] = ["moiety" if pd.notna(m) and e else "cde" if pd.isna(m) and e else "none"
                          for m, e in zip(t.moiety_id, t.ensembl_ids)]
    t["target_did"] = [new_targets[k][0] if s == "cde" else None for s, k in zip(t.target_source, t.drug_key)]

    # diseases: pipeline.indications' mapping, once per English disease name
    with llm.connect() as conn, conn.cursor() as cur:
        mindex = indications.MondoIndex(cur)
    names = sorted(set(t.disease_en))
    ctx = t.groupby("disease_en").apply(lambda g: indications.trial_context(
        list(zip(pd.to_datetime(g.entry).dt.date, g.title_en))), include_groups=False)
    ditems = {"cde:" + n: {"name": n, "variants": [], "trials": ctx[n], "candidates": c}
              for n, c in zip(names, mindex.search(names))}
    mapped = indications.map_names(mindex, ditems)
    t["mondo_id"] = t.disease_en.map(lambda n: mapped["cde:" + n][1]["mondo_id"] if "cde:" + n in mapped else None)
    t["mondo_did"] = t.disease_en.map(lambda n: mapped["cde:" + n][0] if "cde:" + n in mapped else None)

    # role: pipeline.target_disease ROLE_TASK, once per (drug, disease)
    from pipeline import target_disease
    sym = frame.query("SELECT ensembl_id, min(symbol) AS symbol FROM public.targets WHERE ensembl_id IS NOT NULL "
                      "GROUP BY 1").set_index("ensembl_id").symbol
    labels = {k: v["label"] for k, v in mindex.terms.items()}
    acting = t[t.mondo_id.notna() & t.ensembl_ids.map(len).gt(0)]
    ritems = {}
    for r in acting.itertuples(index=False):
        key = f"{r.drug_key}|{r.mondo_id}"
        it = ritems.setdefault(key, {"drug": r.drug_en, "targets": [sym.get(e, e) for e in r.ensembl_ids],
                                     "disease": labels.get(r.mondo_id, r.disease_en), "partners": [],
                                     "approval": None, "trials": []})
        it["trials"] = (it["trials"] + [r.title_en])[:target_disease.TRIALS_SHOWN]
    rdec = {k: (did, o["role"]) for k, did, o in llm.decisions(llm.run(target_disease.ROLE_TASK, ritems))}
    t["role"] = [rdec.get(f"{k}|{m}", (None, None))[1] for k, m in zip(t.drug_key, t.mondo_id)]
    t["role_did"] = [rdec.get(f"{k}|{m}", (None, None))[0] for k, m in zip(t.drug_key, t.mondo_id)]

    tw = twins({r: p for r, p in zip(t.reg_no, t.protocol_no) if isinstance(p, str) and p})
    t["twin_nct"] = t.reg_no.map(tw)

    def val(v):
        return None if v is None or (isinstance(v, float) and pd.isna(v)) else v
    with llm.connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM preclin.cde_trial_resolution")
        execute_values(cur, """INSERT INTO preclin.cde_trial_resolution (reg_no, drug_en, drug_kind, industry,
                                 disease_en, twin_nct, moiety_id, ensembl_ids, target_source, mondo_id, role, entry,
                                 llm_decision_id, target_decision_id, mondo_decision_id, role_decision_id)
                               VALUES %s""",
                       [(r.reg_no, r.drug_en, r.drug_kind, bool(r.industry), r.disease_en, val(r.twin_nct),
                         None if pd.isna(r.moiety_id) else int(r.moiety_id), list(r.ensembl_ids), r.target_source,
                         val(r.mondo_id), val(r.role), r.entry, int(r.did),
                         None if val(r.target_did) is None else int(r.target_did),
                         None if val(r.mondo_did) is None else int(r.mondo_did),
                         None if val(r.role_did) is None else int(r.role_did)) for r in t.itertuples(index=False)],
                       page_size=1000)
        conn.commit()
    enters = t[t.industry & t.role.eq("acts_on_disease") & t.mondo_id.notna() & t.ensembl_ids.map(len).gt(0)]
    print(json.dumps({"resolved": len(t), "matched_entity": int(t.moiety_id.notna().sum()),
                      "targets": t.target_source.value_counts().to_dict(), "mapped": int(t.mondo_id.notna().sum()),
                      "twin_on_ctgov": int(t.twin_nct.notna().sum()), "enter_pairs": len(enters)}), flush=True)


ENTRIES_SQL = """SELECT reg_no, unnest(ensembl_ids) AS ensembl_id, mondo_id, entry FROM preclin.cde_trial_resolution
                 WHERE industry AND role = 'acts_on_disease' AND mondo_id IS NOT NULL AND entry IS NOT NULL"""


def entries() -> pd.DataFrame:
    """(reg_no, ensembl_id, mondo_id, entry) of every CDE registration that enters a target-disease pair: an industry
    Phase 2 or 3 trial of a drug acting on the disease itself, one row per primary target gene."""
    return frame.query(ENTRIES_SQL)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--years", default=f"{YEARS[0]}-{YEARS[1]}")
    f.set_defaults(fn=fetch)
    sub.add_parser("load").set_defaults(fn=load)
    sub.add_parser("resolve").set_defaults(fn=resolve)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
