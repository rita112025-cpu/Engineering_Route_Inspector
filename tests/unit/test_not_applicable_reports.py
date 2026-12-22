"""Rules that do not apply to the drawing are named in the reports: which rule, and which object group is empty."""
from __future__ import annotations

import json
import re

import pytest

from core.analysis.pipeline import run_analysis
from core.rules.schema import normalize_rule
from exporters.html_report import render_html
from exporters.markdown import render_markdown
from exporters.report import Report

HINT = "圖面中找不到符合條件的物件，請確認圖層或系統名稱是否正確，或本圖確實不含此項目"


def _connectivity(layer="SCADA_CT", **extra):
    return normalize_rule({"id": "CONN", "name": "SCADA 路徑連續", "subject": {"layer_equals": layer},
                           "measurement": "connectivity", "snap_tolerance_mm": 1, **extra})


def _pair(**extra):
    return normalize_rule({"id": "PAIR", "name": "與電力的淨距", "subject": {"layer_equals": "SCADA-CT"},
                           "target": {"layer_equals": "POWER"}, "measurement": "minimum_distance", "operator": ">=",
                           "value": 5, "unit": "mm", **extra})


def _zone(**extra):
    return normalize_rule({"id": "ZONE", "name": "不得進入機房", "subject": {"layer_equals": "SCADA-CT"},
                           "zone": {"layer_equals": "ROOM"}, "measurement": "outside_zone", **extra})


def _report(summary):
    return Report(project={"name": "P"}, drawing={"logical_name": "x.dxf", "sha256": "a" * 64},
                  run={"id": "run", "finished_at": "now", "ruleset_sha256": "b" * 64},
                  summary={"unit_to_mm": 1, "units_assumed": False, "warnings": [], **summary},
                  issues=[], evidence={}, rules={}, extent=(0, 0, 1, 1))


def _analyse(ef, *rules):
    ents = [ef.line("SCADA-CT", (0, 0), (10, 0)), ef.line("SCADA-CT", (10, 0), (20, 0))]
    out = run_analysis(ents, {"systems": [], "rules": list(rules)}, drawing_key="x")
    return out, _report({"counts": out.counts, "coverage": out.coverage, "rule_stats": out.rule_stats})


def _html_data(report):
    page = render_html(report, []).decode("utf-8")
    return page, json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', page, re.S).group(1))


def _md_section(report):
    md = render_markdown(report).decode("utf-8")
    assert "## 不適用的規則" in md
    return md.split("## 不適用的規則", 1)[1].split("\n## ", 1)[0]


def test_a_mistyped_layer_name_is_visible_in_both_reports(ef):
    out, report = _analyse(ef, _connectivity())
    assert out.results == [] and out.coverage["not_applicable"] == 1              # still no UNKNOWN issue
    section = _md_section(report)
    assert "| CONN | SCADA 路徑連續 | 檢查對象 |" in section and HINT in section
    _, data = _html_data(report)
    assert data["notApplicable"] == {"hint": HINT, "rules": [{"id": "CONN", "name": "SCADA 路徑連續", "group": "檢查對象"}]}


@pytest.mark.parametrize("make,group", [
    (_connectivity, "檢查對象"),
    (lambda: _pair(applicability={"target": "optional"}), "目標物件"),
    (lambda: _zone(applicability={"zone": "optional"}), "區域"),
])
def test_each_kind_of_empty_group_is_named(ef, make, group):
    rule = make()
    _, report = _analyse(ef, rule)
    assert f"| {rule['id']} | {rule['name']} | {group} |" in _md_section(report)
    assert _html_data(report)[1]["notApplicable"]["rules"] == [{"id": rule["id"], "name": rule["name"], "group": group}]


def test_the_statistics_table_does_not_show_zeros_for_a_rule_that_did_not_apply(ef):
    _, report = _analyse(ef, _connectivity(), _connectivity("SCADA-CT", id="REAL", name="真的有檢查"))
    md = render_markdown(report).decode("utf-8")
    assert "| CONN SCADA 路徑連續（不適用） | — | — | — | — |" in md
    assert "| REAL 真的有檢查 | 0 | 0 | 0 | 1 |" in md
    assert "REAL" not in _md_section(report)


def test_not_applicable_and_other_unexecuted_rules_are_counted_once():
    stats = [{"rule_id": f"R{i}", "name": "n", "FAIL": 0, "WARNING": 0, "UNKNOWN": 0, "PASS": 0, "execution": ex,
              "not_applicable_group": g} for i, (ex, g) in enumerate([("not_applicable", "subject"),
                                                                    ("not_applicable", "target"), ("skipped", None)])]
    report = _report({"counts": {}, "rule_stats": stats,
                      "coverage": {"loaded": 5, "applicable": 5, "evaluated": 2, "skipped": 3, "not_applicable": 2,
                                   "in_scope": 3, "percent": 40.0}})
    md = render_markdown(report).decode("utf-8")
    assert "| 已載入規則 | 已啟用規則 | 已執行 | 不適用 | 其他未執行 | 覆蓋率 |" in md
    assert "| 5 | 5 | 2 | 2 | 1 | 40% |" in md
    data = _html_data(report)[1]
    assert data["unexecuted"] == {"notApplicable": 2, "other": 1} and len(data["notApplicable"]["rules"]) == 2
    assert data["coverage"]["skipped"] == 3                                      # the stored field keeps its meaning


def test_a_summary_from_before_these_fields_still_exports():
    stat = {"rule_id": "OLD", "name": "舊規則", "FAIL": 0, "WARNING": 0, "UNKNOWN": 0, "PASS": 0, "execution": "skipped",
            "outcome": None, "skip_reason": "no matching subject entities"}
    old = _report({"counts": {}, "rule_stats": [stat],
                   "coverage": {"loaded": 1, "applicable": 1, "evaluated": 0, "skipped": 1, "percent": 0.0}})
    md = render_markdown(old).decode("utf-8")
    assert "## 不適用的規則" not in md and "| OLD 舊規則 | 0 | 0 | 0 | 0 |" in md
    assert "| 1 | 1 | 0 | 未區分 | 1 | 0% |" in md                                  # nothing is invented for the old record
    data = _html_data(old)[1]
    assert data["unexecuted"] == {"notApplicable": None, "other": 1} and data["notApplicable"]["rules"] == []
    for bare in ({}, {"counts": {}}, {"rule_stats": [{k: v for k, v in stat.items() if k != "execution"}]}):
        assert render_markdown(_report(bare)) and render_html(_report(bare), [])


def test_special_characters_in_a_rule_name_do_not_break_the_reports(ef):
    name = "</script><img src=x onerror=alert(1)>|*粗*_底_`c`[a](b)\n__DATA__ __SVG__"
    _, report = _analyse(ef, _connectivity(name=name))
    rows = [ln for ln in _md_section(report).splitlines() if ln.startswith("| CONN")]
    assert len(rows) == 1 and "<img" not in rows[0]
    assert len(re.findall(r"(?<!\\)\|", rows[0])) == 4                              # three cells, whatever the name holds
    assert r"\*粗\*\_底\_\`c\`\[a\](b)<br>" in rows[0]
    page, data = _html_data(report)
    assert "<img" not in page and page.count("</script>") == 2
    assert data["notApplicable"]["rules"][0]["name"] == name
