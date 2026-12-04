import pandas as pd
import pytest

from pipeline.pathogen_origin import canonical_names, outcome, pathogen_pairs, target_key, validate_label


def test_an_organisms_spellings_of_one_molecule_share_a_key():
    canon = canonical_names([("hiv 1", 1, {"names": [{"name": "gp120", "canonical": "envelope glycoprotein gp120"},
                                                      {"name": "Env gp120", "canonical": "envelope glycoprotein gp120"}]})])
    keys = {target_key("HIV-1", canon[("hiv 1", n)]) for n in ("gp120", "Env gp120")}
    assert keys == {"hiv 1 | envelope glycoprotein gp120"}


def test_a_pair_is_validated_at_entry_only_by_an_approval_before_its_first_entry():
    programs = pd.DataFrame({"target_key": ["k", "k", "j"], "organism": ["o"] * 3, "molecule": ["m"] * 3,
                             "program_id": [1, 2, 3], "moiety_id": [10, 11, 12], "mondo_id": ["D", "D", "D"],
                             "approved": ["yes", "no", "yes"],
                             "first_approval_date": pd.to_datetime(["2009-01-01", None, "2015-01-01"]),
                             "date_basis": ["dated", "none", "dated"]})
    entry = pd.DataFrame({"program_id": [1, 2, 3], "entry": pd.to_datetime(["2006-01-01", "2012-01-01", "2010-01-01"])})
    p = pathogen_pairs(programs, entry).set_index("target_key")
    assert p.at["k", "programs"] == 2 and p.at["k", "first_entry"] == pd.Timestamp("2006-01-01")
    assert not p.at["k", "validated_at_entry"] and not p.at["j", "validated_at_entry"]


def test_a_check_supports_a_label_only_when_every_field_holds():
    assert outcome({"quote_found": "yes", "year_ok": "yes", "origin_follows": "yes"}) == "supported"
    assert outcome({"quote_found": "could_not_open", "year_ok": "yes", "origin_follows": "yes"}) == "unverified"
    assert outcome({"quote_found": "yes", "year_ok": "no", "origin_follows": "yes"}) == "unsupported"


def test_a_label_may_cite_only_retrieved_sources_dated_before_the_cutoff():
    good = {"origin": "target_biochemistry", "grade": "stated", "origin_year": 2001, "quote": "the protease",
            "sources": ["https://a.org/x", "PMID:1"], "source_years": [2001, 1999], "retrieved_urls": ["https://a.org/x"]}
    validate_label({"cutoff_year": 2010}, good)
    with pytest.raises(ValueError):
        validate_label({"cutoff_year": 2000}, good)
    with pytest.raises(ValueError):
        validate_label({"cutoff_year": 2010}, {**good, "retrieved_urls": []})


def test_an_earlier_approval_on_the_target_validates_a_later_pair_even_when_its_program_never_entered():
    programs = pd.DataFrame({"target_key": ["k", "k"], "organism": ["o"] * 2, "molecule": ["m"] * 2,
                             "program_id": [1, 2], "moiety_id": [10, 11], "mondo_id": ["D", "D"],
                             "approved": ["yes", "no"], "first_approval_date": pd.to_datetime([None, None]),
                             "date_basis": ["before_letters", "none"]})
    entry = pd.DataFrame({"program_id": [2], "entry": pd.to_datetime(["2012-01-01"])})
    assert bool(pathogen_pairs(programs, entry).validated_at_entry.iloc[0])
