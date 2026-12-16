import numpy as np
import pandas as pd

from report import model_failures


def test_share_gap_gives_the_two_shares_and_their_ratio():
    f = pd.DataFrame({"slug": ["a"] * 4 + ["b"] * 4 + ["c"] * 4,
                      "carries": [True, True, False, False] * 3,
                      "failed_target": [False, False, True, False,
                                        False, True, True, True,
                                        False, False, False, True]})
    t = model_failures.share_gap(f, "failed_target", "carries", False, np.random.default_rng(0))
    assert (t["k"], t["n"], t["k_rest"], t["n_rest"]) == (4, 6, 1, 6)
    assert t["ratio"] == 4.0
    assert t["diff_lo"] <= t["diff"] <= t["diff_hi"]


def test_every_reason_of_the_rubric_has_a_group():
    text = model_failures.rubric()
    assert text.startswith("You decide why")
    for reason in model_failures.REASONS:
        assert f"- {reason}:" in text
        assert model_failures.GROUP_OF[reason] in model_failures.GROUPS
