"""Fill preclin.ctgov_study.enrollment_type for studies loaded before the column existed (migration 206).

    .venv/bin/python -m scripts.backfill_enrollment_type

Reads each study's enrolment count and type from the ClinicalTrials.gov API (pipeline.ctgov's query, those two fields
only) and sets the type where the registry's count equals the stored count, so that the type describes the number
the snapshot holds; a study whose count has changed since its snapshot keeps a null type. Rows that already have a
type are left as they are.
"""
from __future__ import annotations

import requests
from psycopg2.extras import execute_values

from pipeline import llm
from pipeline.ctgov import API, QUERY


def registry() -> dict[str, tuple[int | None, str | None]]:
    """NCT id -> (enrolment count, type), every study the query returns."""
    out, token, session = {}, None, requests.Session()
    while True:
        params = {"filter.advanced": QUERY, "fields": "NCTId,EnrollmentInfo", "pageSize": 1000, "format": "json"}
        if token:
            params["pageToken"] = token
        r = session.get(API, params=params, timeout=180)
        r.raise_for_status()
        body = r.json()
        for s in body["studies"]:
            p = s["protocolSection"]
            info = p.get("designModule", {}).get("enrollmentInfo") or {}
            out[p["identificationModule"]["nctId"]] = (info.get("count"), info.get("type"))
        token = body.get("nextPageToken")
        if not token:
            return out


def main() -> None:
    reg = registry()  # downloaded before the transaction opens: the server ends a session idle in one
    with llm.connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT nct_id, enrollment FROM preclin.ctgov_study WHERE enrollment_type IS NULL")
        rows = [(nct, reg[nct][1]) for nct, n in cur.fetchall()
                if nct in reg and reg[nct][1] in ("ACTUAL", "ESTIMATED") and reg[nct][0] == n]
        execute_values(cur, """UPDATE preclin.ctgov_study s SET enrollment_type = v.t FROM (VALUES %s) AS v(nct_id, t)
                               WHERE s.nct_id = v.nct_id""", rows, page_size=5000)
        conn.commit()
    print(f"registry studies {len(reg):,}; types set {len(rows):,}")


if __name__ == "__main__":
    main()
