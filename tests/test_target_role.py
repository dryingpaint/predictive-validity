import pandas as pd

from report import disease_landscape


def test_programs_take_recorded_kinds_then_the_reading_then_unknown(monkeypatch):
    programs = pd.DataFrame([
        {"program_id": 1, "mondo_id": "M:1", "moiety_id": 10, "modality": "small_molecule", "target_kind": "human_protein",
         "approved": True},
        {"program_id": 2, "mondo_id": "M:1", "moiety_id": 11, "modality": "vaccine", "target_kind": "pathogen",
         "approved": None},
        {"program_id": 3, "mondo_id": "M:1", "moiety_id": 12, "modality": "small_molecule",
         "target_kind": "no_single_target", "approved": False},
        {"program_id": 4, "mondo_id": "M:1", "moiety_id": 13, "modality": "monoclonal_antibody",
         "target_kind": "human_protein", "approved": False},
        {"program_id": 5, "mondo_id": "M:1", "moiety_id": 14, "modality": "small_molecule", "target_kind": "unknown",
         "approved": False},
        {"program_id": 6, "mondo_id": "M:2", "moiety_id": 10, "modality": "small_molecule", "target_kind": "human_protein",
         "approved": False},
    ])
    read = pd.DataFrame([{"moiety_id": 10, "mondo_id": "M:1", "role": "disease_target"},
                         {"moiety_id": 13, "mondo_id": "M:1", "role": "general_target"},
                         {"moiety_id": 10, "mondo_id": "M:2", "role": "general_target"}])
    monkeypatch.setattr(disease_landscape.frame, "query", lambda *_: programs)
    monkeypatch.setattr(disease_landscape.target_role, "roles", lambda: read)
    t = pd.DataFrame({"mondo_id": ["M:1", "M:2"], "genetics": ["cancer", "complex"]})

    p = disease_landscape.drugs(t).set_index("program_id")

    assert p.target_role.to_dict() == {1: "disease target", 2: "pathogen", 3: "no single target",
                                       4: "general target", 5: "unknown", 6: "general target"}
    assert p.approved.tolist() == [True, False, False, False, False, False]


def test_burden_counts_each_cause_once_shared_among_its_programs():
    from report.disease_burden import weighted
    c = pd.DataFrame({"code": [1, 2], "dalys": [300.0, 100.0]})
    p = pd.DataFrame({"genetics": ["complex", "complex", "complex", "monogenic", "complex"],
                      "target_role": ["disease target", "general target", "general target", "disease target",
                                      "general target"],
                      "code": [1, 1, 1, 2, 0]})

    r = weighted(p, c).set_index("genetics")

    assert r.loc["complex", "dalys"] == 300.0 and r.loc["monogenic", "dalys"] == 100.0
    assert r.loc["complex", "programs"] == 3  # the program on no GHE cause carries no weight
    assert abs(r.loc["complex", "disease target"] - 1 / 3) < 1e-9
    assert r.loc["monogenic", "disease target"] == 1.0
