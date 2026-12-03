from pipeline.targets import partner_checks


def test_a_target_a_combination_partner_also_carries_is_checked_and_others_are_not():
    primary = {1: {"CA2", "CNR1"}, 2: {"CNR1"}, 3: {"PDCD1"}, 4: set()}
    shared = {1: {2: {"IHL-42X"}}, 2: {1: {"IHL-42X"}}, 4: {3: {"pembrolizumab and berahyaluronidase alfa"}},
              3: {4: {"pembrolizumab and berahyaluronidase alfa"}}}
    checks = {m: check for m, _, check in partner_checks(primary, shared)}
    assert checks == {1: {"CNR1"}, 2: {"CNR1"}}


def test_partners_on_different_targets_need_no_check():
    assert partner_checks({1: {"DDC"}, 2: {"DRD1", "DRD2"}}, {1: {2: {"carbidopa/levodopa"}}}) == []
