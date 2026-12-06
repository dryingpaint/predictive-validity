import pandas as pd

from report.infectious_targets import MIN_PROGRAMS, loa_group, share_ci


def test_a_share_interval_brackets_the_share_and_stays_within_zero_and_one():
    s = share_ci(127, 404)
    assert 0 <= s["lo"] < s["share"] < s["hi"] <= 1
    assert share_ci(0, 10)["lo"] == 0 and share_ci(0, 0)["n"] == 0


def phase_rows(group: str, programs: int, advanced_from: int) -> list[dict]:
    """Each program enters Phase 1; the first `advanced_from` advance through every phase, the rest stop in Phase 1."""
    rows = []
    for i in range(programs):
        pid = f"{group}{i}"
        if i < advanced_from:
            rows += [{"program_id": pid, "phase": ph, "event": "advanced", "target": pid, "g": group} for ph in (1, 2, 3)]
        else:
            rows.append({"program_id": pid, "phase": 1, "event": "suspended", "target": pid, "g": group})
    return rows


def test_a_group_reaches_approval_at_the_product_of_its_phase_rates_and_a_small_group_gets_none():
    rows = pd.DataFrame(phase_rows("a", 40, 10) + phase_rows("b", MIN_PROGRAMS - 1, 5))
    t = loa_group(rows, "g", ["a", "b"]).set_index("group")
    assert abs(t.at["a", "loa"] - 0.25) < 1e-9 and t.at["a", "loa_lo"] <= 0.25 <= t.at["a", "loa_hi"]
    assert pd.isna(t.at["b", "loa"]) and t.at["b", "programs"] == MIN_PROGRAMS - 1
