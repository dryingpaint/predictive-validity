import pandas as pd

from report.druggability import approved_areas, drug_direction, gaps


def test_drug_direction_reads_every_action():
    assert drug_direction({"inhibitor", "antagonist"}) == "lowers"
    assert drug_direction({"agonist"}) == "raises"
    assert drug_direction({"inhibitor", "agonist"}) == "mixed"
    assert drug_direction({"inhibitor", "modulator"}) == "mixed"
    assert drug_direction(set()) == "mixed"


def test_gaps_counts_disease_genes_by_need_and_modalities_by_era():
    g = pd.DataFrame({"disease_gene": [True, True, True, False],
                      "need": ["restore", "restore", "block", "unknown"],
                      "pocket": ["no_pocket", "druggable", "druggable", "strong"],
                      "target": [False, True, True, True], "approved_target": [False, False, True, True]})
    dr = pd.DataFrame({"year": [2005, 2010, 2021, 2022, None], "direction": ["lowers", "raises", "lowers", "lowers", "mixed"],
                       "mechanism": ["loss_of_function"] * 4 + ["loss_of_function"],
                       "location": ["intracellular", "cell_surface", "intracellular", "intracellular", "intracellular"],
                       "group": ["small_molecule", "antibody", "gene_therapy", "gene_therapy", "oligonucleotide"]})
    out = gaps(g, dr)
    assert out["disease_genes"] == 3
    assert out["by_need"]["restore"] == {"genes": 2, "target": 0.5, "approved_target": 0.0}
    assert out["by_need"]["block"]["approved_target"] == 1.0
    assert out["drug_direction_2008_2019"] == {"drugs": 1, "raises": 1.0}
    assert out["restore_inside_modalities"] == {"before_2008": {"small_molecule": 1}, "2020_on": {"gene_therapy": 2}}


def test_approved_areas_counts_distinct_areas_per_target():
    a = pd.DataFrame({"symbol": ["NR3C1", "NR3C1", "NR3C1", "PCSK9"],
                      "mondo_id": ["M:1", "M:2", "M:3", "M:4"],
                      "bio_area": ["autoimmune", "respiratory", "autoimmune", "cardiovascular"]})
    out = approved_areas(a)
    assert out["targets"] == 2
    assert out["by_areas"] == {1: 1, 2: 1}
    assert out["single_area_share"] == 0.5
    assert out["most"]["NR3C1"] == {"areas": 2, "diseases": 3}
