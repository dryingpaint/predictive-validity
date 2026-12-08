import pandas as pd
import pytest

from pipeline.pathogen_origin import canonical_names, outcome, pathogen_molecules, target_key, validate_label


def test_an_organisms_spellings_of_one_molecule_share_a_key():
    canon = canonical_names([("hiv 1", 1, {"names": [{"name": "gp120", "canonical": "envelope glycoprotein gp120"},
                                                      {"name": "Env gp120", "canonical": "envelope glycoprotein gp120"}]})])
    keys = {target_key("HIV-1", canon[("hiv 1", n)]) for n in ("gp120", "Env gp120")}
    assert keys == {"hiv 1 | envelope glycoprotein gp120"}


def test_a_molecule_is_established_only_by_an_approval_before_its_first_entry_for_any_disease():
    programs = pd.DataFrame({"target_key": ["k", "k", "j"], "organism": ["o"] * 3, "molecule": ["m"] * 3,
                             "program_id": [1, 2, 3], "moiety_id": [10, 11, 12], "mondo_id": ["D", "E", "D"]})
    entry = pd.DataFrame({"program_id": [1, 2, 3], "entry": pd.to_datetime(["2012-01-01", "2006-01-01", "2010-01-01"])})
    approvals = pd.DataFrame({"target_key": ["k", "j"], "first_fda_approval": pd.to_datetime(["2001-05-01", "2015-01-01"])})
    m = pathogen_molecules(programs, entry, approvals).set_index("target_key")
    assert m.at["k", "programs"] == 2 and m.at["k", "first_entry"] == pd.Timestamp("2006-01-01")
    assert m.at["k", "first_mondo_id"] == "E" and m.at["k", "first_moiety_id"] == 11
    assert m.at["k", "established_at_entry"] and not m.at["j", "established_at_entry"]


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


def test_a_molecule_no_approved_drug_acted_on_is_not_established():
    programs = pd.DataFrame({"target_key": ["k"], "organism": ["o"], "molecule": ["m"], "program_id": [1],
                             "moiety_id": [10], "mondo_id": ["D"]})
    entry = pd.DataFrame({"program_id": [1], "entry": pd.to_datetime(["2012-01-01"])})
    empty = pd.DataFrame({"target_key": pd.Series(dtype=str), "first_fda_approval": pd.Series(dtype="datetime64[ns]")})
    assert not bool(pathogen_molecules(programs, entry, empty).established_at_entry.iloc[0])


def test_a_licence_answer_needs_a_retrieved_source_and_a_year_before_the_cutoff():
    from pipeline.pathogen_origin import validate_licence
    good = {"licensed": True, "product": "Typhim Vi", "year": 1994, "quote": "licensed in 1994",
            "sources": ["https://a.org/vi"], "retrieved_urls": ["https://a.org/vi"]}
    validate_licence({"cutoff_year": 2010}, good)
    validate_licence({"cutoff_year": 2010}, {"licensed": False, "product": "", "year": None, "quote": "",
                                             "sources": []})
    for bad, cutoff in (({**good, "year": 2010}, 2010), ({**good, "retrieved_urls": []}, 2010),
                        ({**good, "licensed": False}, 2010), ({**good, "quote": ""}, 2010)):
        with pytest.raises(ValueError):
            validate_licence({"cutoff_year": cutoff}, bad)
