"""What the CDE check reads from a registration's detail page, which titles it skips before reading one,
and which NCT ids the matcher may name."""
from __future__ import annotations

import pytest

from pipeline.cde import phase23, screen
from pipeline.china_registry import cells, check_match

DETAIL = """| 登记号 | CTR20211234 | 试验状态 | 已完成 |
| 申请人联系人 | 耿伸 | 首次公示信息日期 | 2021-05-31 |
| 申请人名称 | AstraZeneca AB/<br> MedImmune Pharma BV |
| 试验方案编号 | D3468C00002 | 方案最新版本号 | 版本2.0 |
| 试验分类 | 安全性和有效性 | 试验分期 | II期 | 设计类型 | 平行分组 |
| 随机化 | 随机化 | 盲法 | 双盲 | 试验范围 | 国际多中心试验 |
| 1 | 签署知情同意书。 |
| 第一例受试者签署知情同意书日期 | 国内：2021-07-27； |"""


def test_detail_tables_give_each_label_its_value():
    c = cells(DETAIL)
    assert c["试验分期"] == "II期"
    assert c["试验范围"] == "国际多中心试验"
    assert c["首次公示信息日期"] == "2021-05-31"
    assert c["申请人名称"] == "AstraZeneca AB/; MedImmune Pharma BV"
    assert "1" not in c


@pytest.mark.parametrize("phase,kept", [("II期", True), ("III期", True), ("Ⅱ/Ⅲ期", True), ("I期", False),
                                        ("IV期", False), ("其它", False), (None, False)])
def test_only_phase_2_and_3_are_kept(phase, kept):
    assert phase23(phase) is kept


@pytest.mark.parametrize("title,skipped", [
    ("依巴斯汀片人体生物等效性试验", True),
    ("评估YM-101滴眼液在健康成人中的I期临床研究", True),
    ("评价KN026的Ⅱ/Ⅲ期临床试验", False),
    ("HS-10501片III期临床研究", False),
    ("一项Ib/II期研究", False),
    ("评价玻璃酸钠滴眼液治疗干眼症的有效性和安全性", False)])
def test_title_screen_skips_bioequivalence_and_phase_1_only(title, skipped):
    assert bool(screen(title)) is skipped


def test_matcher_names_only_ids_it_was_given_retrieved_or_registered(monkeypatch):
    monkeypatch.setattr("pipeline.china_registry.registered", lambda n: n == "NCT05009836")
    p = {"candidates": [{"nct_id": "NCT05001698"}]}
    ok = {"twin_nct": "NCT05001698", "program_ncts": ["NCT01234567"],
          "retrieved_urls": ["https://clinicaltrials.gov/study/NCT01234567"]}
    check_match(p, ok)
    check_match(p, {"twin_nct": "NCT05009836", "program_ncts": [], "retrieved_urls": []})
    with pytest.raises(ValueError):
        check_match(p, {"twin_nct": None, "program_ncts": ["NCT07654321"], "retrieved_urls": []})
