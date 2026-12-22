"""analyses/model-system-atlas/class_audit.py register: which drugs of a disease count as one mechanism."""
import importlib.util
import json
import os

import pandas as pd

HERE = os.path.join(os.path.dirname(__file__), "..", "analyses", "model-system-atlas")
spec = importlib.util.spec_from_file_location("class_audit", os.path.join(HERE, "class_audit.py"))
class_audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(class_audit)


def member(entity, target, action, disease="D1", selectivity="selective"):
    return {"mondo_id_named": disease, "moiety_id": entity, "entity": entity, "drug": f"drug{entity}", "db_target": target,
            "db_action": action, "chembl_mechanism": None, "verified_target": target, "verified_action": action,
            "selectivity": selectivity, "modality_group": "small molecule", "modality_group_db": "small molecule",
            "novel_verified": True, "furthest_phase_reached": 2}


def draw(rows, tmp_path, monkeypatch, tiles=()):
    monkeypatch.setattr(class_audit, "TILES", str(tmp_path / "tiles.json"))
    monkeypatch.setattr(class_audit, "TILES_SECOND", str(tmp_path / "tiles_two.json"))
    (tmp_path / "tiles.json").write_text(json.dumps(list(tiles)))
    named = pd.DataFrame([{"mondo_id": d, "label": d, "area": "x", "n": 10} for d in {r["mondo_id_named"] for r in rows}])
    reg, m = class_audit.register(pd.DataFrame(rows), named)
    return reg.set_index(["mondo_id_named", "c_target"]).sort_index(), m


def test_every_way_of_blocking_a_target_counts_as_one_mechanism(tmp_path, monkeypatch):
    rows = [member(1, "MET", "inhibitor"), member(2, "MET", "binder_neutralizer"), member(3, "MET", "binder_neutralizer"),
            member(4, "GLP1R", "agonist"), member(5, "GLP1R", "antagonist"), member(6, "GLP1R", "agonist"),
            member(7, "CD22", "depleter"), member(8, "CD22", "binder_neutralizer"), member(9, "CD22", "depleter")]
    reg, m = draw(rows, tmp_path, monkeypatch)
    met = reg.loc[[("D1", "MET")]].iloc[0]
    assert len(reg.loc[[("D1", "MET")]]) == 1 and met.n == 3 and met.tracked and met.mechanism_key == "MET|binder_neutralizer" and met.mechanism == "MET blockers"
    assert set(m[m.c_target == "MET"].mechanism_key) == {"MET|binder_neutralizer"}
    # an agonist is not a blocker, and a drug that kills the cells carrying a target does not test the target's function
    assert sorted(reg.loc[("D1", "GLP1R")].n) == [1, 2] and sorted(reg.loc[("D1", "CD22")].n) == [1, 2]
    assert not reg.loc[("D1", "GLP1R")].tracked.any() and not reg.loc[("D1", "CD22")].tracked.any()


def test_a_pooled_mechanism_keeps_the_key_of_the_tile_already_drawn_for_it(tmp_path, monkeypatch):
    rows = [member(1, "MET", "inhibitor"), member(2, "MET", "binder_neutralizer"), member(3, "MET", "binder_neutralizer"),
            member(4, "MET", "inhibitor", disease="D2"), member(5, "MET", "binder_neutralizer", disease="D2")]
    (tmp_path / "d1-met-inhibitors.json").write_text("{}")  # the tile's draft: it is drawn
    reg, _ = draw(rows, tmp_path, monkeypatch, tiles=[{"mondo_id": "D1", "mechanism_key": "MET|inhibitor", "slug": "d1-met-inhibitors"}])
    one = reg.loc[[("D1", "MET")]].iloc[0]
    assert one.mechanism_key == "MET|inhibitor" and one.mechanism == "MET blockers" and one.n == 3
    assert reg.loc[[("D2", "MET")]].n.tolist() == [2]  # counted per disease


def test_a_drafted_tile_keeps_its_slug_when_its_mechanism_is_renamed(tmp_path, monkeypatch):
    rows = [member(1, "MET", "inhibitor"), member(2, "MET", "binder_neutralizer"), member(3, "MET", "binder_neutralizer"),
            member(4, "KIT", "inhibitor"), member(5, "KIT", "antagonist"), member(6, "KIT", "inhibitor")]
    (tmp_path / "d1-anti-met-antibodies.json").write_text("{}")
    listed = [{"mondo_id": "D1", "mechanism_key": "MET|binder_neutralizer", "slug": "d1-anti-met-antibodies", "order": 7}]
    reg, m = draw(rows, tmp_path, monkeypatch, tiles=listed)
    out = reg.reset_index().rename(columns={"mondo_id_named": "mondo_id", "mechanism": "class", "n": "class_programs",
                                            "share": "class_share", "groups": "modality_groups", "furthest": "furthest_phase"})
    class_audit.write_tiles(out, m, str(tmp_path / "tiles.json"), 0)
    tiles = {t["mechanism_key"]: t for t in json.loads((tmp_path / "tiles.json").read_text())}
    met, kit = tiles["MET|binder_neutralizer"], tiles["KIT|inhibitor"]
    assert (met["slug"], met["mechanism"], met["order"]) == ("d1-anti-met-antibodies", "MET blockers", 7)
    assert (kit["slug"], kit["mechanism"]) == ("d1-kit-blockers", "KIT blockers")
