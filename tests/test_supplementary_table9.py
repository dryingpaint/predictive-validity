"""report.paper_figures supplementary_table9: origin_by_class.csv in, the table's numbers and cells out. No database."""
import os

import pandas as pd

from report import paper_figures


def test_table9_pools_classes_and_groups_origins_by_what_the_evidence_tests(tmp_path, monkeypatch):
    out, paper = tmp_path / "output", tmp_path / "paper"
    os.makedirs(out / "target_origin")
    os.makedirs(paper)
    pd.DataFrame([("monogenic", "human_genetics", 3), ("monogenic", "clinical_observation", 1),
                  ("chromosomal", "diseased_tissue", 4), ("complex", "animal_model_pharmacology", 6),
                  ("complex", "phenotypic_screen", 2), ("grouping", "mouse_genetics", 5)],
                 columns=["genetics", "origin", "targets"]).assign(share=0.0).to_csv(
        out / "target_origin" / "origin_by_class.csv", index=False)
    monkeypatch.setattr(paper_figures, "OUT", str(out))
    monkeypatch.setattr(paper_figures, "PAPER", str(paper))

    paper_figures.supplementary_table9()

    n = pd.read_csv(paper / "supplementary_table9.csv").set_index(["disease_class", "evidence"])
    assert n.loc[("All diseases", "Tests causation in people"), "targets"] == 4
    assert n.loc[("All diseases", "Tests causation in people"), "class_targets"] == 21
    pooled = n.loc[("Monogenic and Mendelian", "Tests causation in people")]
    assert (pooled.targets, pooled.class_targets, pooled.share) == (4, 8, 0.5)
    assert n.loc[("Monogenic", "Tests causation in people"), "share"] == 1.0
    assert n.loc[("Complex and acquired", "Other"), "targets"] == 2
    assert n.loc[("Disease groupings", "Tests it in another species"), "targets"] == 5
    text = (paper / "supplementary_table9.md").read_text()
    assert "| Monogenic and Mendelian | 8 | 4 (50%) | 4 (50%) |" in text
    assert "Infectious disease" not in text
