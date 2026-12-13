import pandas as pd

from report.infectious_targets import (MIN_PROGRAMS, drug_groups, loa_group, new_targets_by_year, origin_groups,
                                       share_ci)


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


def molecules() -> pd.DataFrame:
    """Drug 1 tests a new molecule and an established one together; drug 2 a new one; drug 3 an established one; drug
    4's molecule has no settled origin."""
    return pd.DataFrame({
        "target_key": ["a | new", "a | old", "b | new", "c | old", "d | open"],
        "first_moiety_id": [1, 1, 2, 3, 4],
        "first_entry": ["2010-05-01", "2009-02-01", "2012-01-01", "2015-01-01", "2016-01-01"],
        "established_at_entry": [False, True, False, True, False],
        "origin": ["resistance_or_escape", "earlier_drug_on_target", "whole_cell_screen", "earlier_drug_on_target",
                   "unclear"],
        "origin_year": [1995, 2001, 2005, 1990, None],
        "worked": [False, True, False, False, False],
        "vaccine": [False, False, False, True, False],
        "kind": ["bacterium", "bacterium", "virus", "virus", "virus"]})


def test_drug_groups_leave_established_molecules_out_unless_asked():
    g = drug_groups(molecules()).set_index("first_moiety_id")
    assert list(g.index) == [1, 2] and g.at[1, "molecules"] == 1 and not g.at[1, "worked"] and g.at[1, "year"] == 2010
    g = drug_groups(molecules(), established=True).set_index("first_moiety_id")
    assert list(g.index) == [1, 2, 3]
    assert g.at[1, "origin"] == "resistance_or_escape" and g.at[1, "molecules"] == 2 and g.at[1, "worked"]
    assert g.year.to_dict() == {1: 2009, 2: 2012, 3: 2015}


def test_figure_tables_count_each_drug_group_once():
    t = origin_groups(molecules()).set_index("origin")
    assert t.targets.to_dict() == {"earlier_drug_on_target": 1, "resistance_or_escape": 1, "whole_cell_screen": 1}
    assert t.approved.to_dict() == {"earlier_drug_on_target": 0, "resistance_or_escape": 1, "whole_cell_screen": 0}
    assert new_targets_by_year(molecules()).set_index("year").targets.to_dict() == {2010: 1, 2012: 1}
