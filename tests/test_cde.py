"""What pipeline.cde reads from a CDE detail page, and which existing entity a registry drug's names match."""
from __future__ import annotations

from pipeline.cde import detail, match_moiety, norm

PAGE = """<html><body><table>
<tr><td>登记号</td><td>CTR20132870</td><td>试验状态</td><td>已完成</td></tr>
<tr><td>申请人联系人</td><td>张</td><td>首次公示信息日期</td><td>2014-04-30</td></tr>
<tr><td>申请人名称</td><td>Bayer Schering Pharma AG/ 拜耳医药保健有限公司</td></tr>
<tr><td>药物类型</td><td>化学药物</td></tr>
<tr><td>试验专业题目</td><td>卡培他滨联合索拉非尼的III期研究</td></tr>
<tr><td>试验方案编号</td><td>12444</td><td>方案最新版本号</td><td></td></tr>
<tr><td>试验分类</td><td>安全性和有效性</td><td>试验分期</td><td>III期</td><td>设计类型</td><td>平行分组</td></tr>
<tr><td>随机化</td><td>随机化</td><td>盲法</td><td>双盲</td><td>试验范围</td><td>国际多中心试验</td></tr>
<tr><td>1</td><td>签署知情同意书。</td></tr>
<tr><td>第一例受试者签署知情同意书日期</td><td>国内：2012-08-14；</td></tr>
</table>
<p>1、试验目的 比较卡培他滨联合索拉非尼与安慰剂。 2、试验设计</p>
<p>4、试验分组 试验药 索拉非尼(多吉美, BAY43-9006) 5、终点指标</p>
</body></html>"""


def test_detail_page_gives_phase_scope_dates_and_sections():
    d = detail(PAGE)
    assert d["phase"] == "III期"
    assert d["scope"] == "国际多中心试验"
    assert d["protocol_no"] == "12444"
    assert d["first_posted"] == "2014-04-30"
    assert d["first_consent"] == "2012-08-14"
    assert d["first_enrolled"] is None
    assert d["purpose"] == "比较卡培他滨联合索拉非尼与安慰剂。"
    assert "BAY43-9006" in d["arms"]


def test_a_drug_is_an_entity_only_when_its_names_match_exactly_one():
    index = {norm("sorafenib"): {7}, norm("BAY 43-9006"): {7}, norm("AB-1"): {1, 2}}
    assert match_moiety(["Sorafenib", "BAY43-9006"], index) == 7
    assert match_moiety(["AB1"], index) is None
    assert match_moiety(["unknown drug"], index) is None
