import pandas as pd

from report.section2 import pair_rows


def test_a_pair_takes_the_furthest_phase_any_of_its_drugs_reached():
    # Two drugs on EGFR in one disease: one stops in Phase 1, the other reaches approval.
    # One drug on KRAS in the same disease is still in Phase 2.
    rows = pd.DataFrame([
        {"program_id": "a", "target": "EGFR", "mondo_id": "MONDO:1", "phase": 1, "event": "suspended", "g3": 0.0},
        {"program_id": "b", "target": "EGFR", "mondo_id": "MONDO:1", "phase": 1, "event": "advanced", "g3": 0.0},
        {"program_id": "b", "target": "EGFR", "mondo_id": "MONDO:1", "phase": 2, "event": "advanced", "g3": 1.0},
        {"program_id": "b", "target": "EGFR", "mondo_id": "MONDO:1", "phase": 3, "event": "advanced", "g3": 1.0},
        {"program_id": "c", "target": "KRAS", "mondo_id": "MONDO:1", "phase": 2, "event": "censored", "g3": 0.0},
    ])
    out = pair_rows(rows, "g3").set_index(["program_id", "phase"])
    egfr, kras = "EGFR|MONDO:1", "KRAS|MONDO:1"
    assert list(out.loc[egfr].event) == ["advanced", "advanced", "advanced"]  # program a's stop drops out
    assert set(out.loc[egfr].g3) == {1.0}
    assert list(out.loc[kras].index) == [2] and out.at[(kras, 2), "event"] == "suspended"  # running = not advanced
