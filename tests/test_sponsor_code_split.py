from pipeline.programs import code_items, split_names


def test_only_codes_written_by_several_sponsors_are_checked():
    uses = {"av101": {"VistaGen": ["4-Cl-KYN"], "Aerovate": ["AV-101 (imatinib) inhaled"]},
            "mk3475": {"Merck": ["pembrolizumab"]}, "placebo": {"A": ["x"], "B": ["y"]}}
    items = code_items(uses, {"av101": "AV-101", "mk3475": "MK-3475", "placebo": "Placebo"})
    assert list(items) == ["av101"]
    assert [u["sponsor"] for u in items["av101"]["sponsors"]] == ["Aerovate", "VistaGen"]


def test_the_group_with_most_trials_keeps_the_code_and_every_other_group_gets_its_own_name():
    decided = [("av101", 7, {"groups": [{"sponsors": ["Aerovate"], "drug": "imatinib"},
                                        {"sponsors": ["VistaGen", "Stanford"], "drug": "4-chlorokynurenine"}]}),
               ("mk3475", 8, {"groups": [{"sponsors": ["Merck", "NCI"], "drug": "pembrolizumab"}]})]
    trials = {("av101", "Aerovate"): 2, ("av101", "VistaGen"): 5, ("av101", "Stanford"): 1}
    out = split_names(decided, trials, {"av101": "AV-101", "mk3475": "MK-3475"})
    assert out == {("av101", "Aerovate"): ("av101aerovate", "AV-101 [Aerovate]", 7)}
