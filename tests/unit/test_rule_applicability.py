import pytest

from core.analysis.pipeline import run_analysis
from core.models.results import EvidenceChunk
from core.rules.engine import build_context, evaluate_rule, evaluate_rule_ex
from core.rules.schema import RuleError, normalize_rule


def _pair(**extra):
    raw = {"id": "P", "subject": {"layer_equals": "A"}, "target": {"layer_equals": "B"},
           "measurement": "minimum_distance", "operator": ">=", "value": 5, "unit": "mm"}
    raw.update(extra)
    return normalize_rule(raw)


def _zone(**extra):
    raw = {"id": "Z", "subject": {"layer_equals": "A"}, "zone": {"layer_equals": "ZONE"},
           "measurement": "outside_zone"}
    raw.update(extra)
    return normalize_rule(raw)


def _single(**extra):
    raw = {"id": "L", "subject": {"layer_equals": "A"}, "measurement": "length", "operator": ">=",
           "value": 1, "unit": "mm"}
    raw.update(extra)
    return normalize_rule(raw)


def _connectivity(**extra):
    raw = {"id": "C", "subject": {"layer_equals": "PATH"}, "measurement": "connectivity",
           "snap_tolerance_mm": 1}
    raw.update(extra)
    return normalize_rule(raw)


def test_defaults_keep_missing_target_and_zone_unknown(ef):
    ents = [ef.line("A", (0, 0), (10, 0))]
    res, empty = evaluate_rule_ex(_pair(), build_context(ents))
    assert empty is None and [r.status for r in res] == ["UNKNOWN"]
    assert res[0].details["unknown_kind"] == "no_target"
    res, empty = evaluate_rule_ex(_zone(), build_context(ents))
    assert empty is None and res[0].details["unknown_kind"] == "no_zone"


@pytest.mark.parametrize("make,group", [
    (lambda: _pair(applicability={"target": "optional"}), "target"),
    (lambda: _zone(applicability={"zone": "optional"}), "zone"),
])
def test_optional_group_that_is_empty_means_not_applicable(ef, make, group):
    ents = [ef.line("A", (0, 0), (10, 0))]
    res, empty = evaluate_rule_ex(make(), build_context(ents))
    assert res == [] and empty == group


@pytest.mark.parametrize("make", [_pair, _zone, _single, _connectivity])
def test_empty_subject_is_not_applicable_by_default_for_every_measurement(ef, make):
    res, empty = evaluate_rule_ex(make(), build_context([ef.line("OTHER", (0, 0), (10, 0))]))
    assert res == [] and empty == "subject"


@pytest.mark.parametrize("make", [_pair, _zone, _single, _connectivity])
def test_required_subject_reports_unknown_no_subject(ef, make):
    rule = make(applicability={"subject": "required"})
    res = evaluate_rule(rule, build_context([ef.line("OTHER", (0, 0), (10, 0))]))
    assert [r.status for r in res] == ["UNKNOWN"] and res[0].details["unknown_kind"] == "no_subject"


def test_unknown_kind_for_missing_elevation_and_unsupported_geometry(ef):
    rule = _pair(measurement="vertical_clearance")
    ents = [ef.line("A", (0, 0), (10, 0)), ef.line("B", (5, -5), (5, 5))]
    res = evaluate_rule(rule, build_context(ents))
    assert res and res[0].status == "UNKNOWN" and res[0].details["unknown_kind"] == "no_elevation"
    angle = normalize_rule({"id": "G", "subject": {"layer_equals": "A"}, "measurement": "angle",
                            "operator": "==", "value": 0, "unit": "deg"})
    res = evaluate_rule(angle, build_context([ef.circle("A", (0, 0), 5)]))
    assert res[0].details["unknown_kind"] == "unsupported_geometry"


def test_pipeline_records_not_applicable_rules_and_keeps_applicable_meaning(ef):
    rules = [_single(id="HAS"), _single(id="NONE", subject={"layer_equals": "NOPE"}),
             _pair(id="NOTARGET", applicability={"target": "optional"})]
    out = run_analysis([ef.line("A", (0, 0), (10, 0))], {"systems": [], "rules": rules}, drawing_key="x")
    stats = {s["rule_id"]: s for s in out.rule_stats}
    assert stats["HAS"]["execution"] == "evaluated"
    assert (stats["NONE"]["execution"], stats["NONE"]["not_applicable_group"]) == ("not_applicable", "subject")
    assert (stats["NOTARGET"]["execution"], stats["NOTARGET"]["not_applicable_group"]) == ("not_applicable", "target")
    c = out.coverage
    assert (c["applicable"], c["evaluated"], c["skipped"], c["not_applicable"], c["in_scope"]) == (3, 1, 2, 2, 1)


@pytest.mark.parametrize("raw,fragment", [
    ({"applicability": {"zone": "optional"}}, "沒有 zone"),
    ({"applicability": {"target": "prohibited"}}, "prohibited"),
    ({"applicability": {"target": "maybe"}}, "optional 或 required"),
    ({"applicability": {"nope": "optional"}}, "未知欄位"),
    ({"applicability": "optional"}, "必須是物件"),
    ({"review": {"requirement": "yes"}}, "confirmed 或 unconfirmed"),
    ({"review": {"extra": 1}}, "未知欄位"),
    ({"review": {"by": 3}}, "必須是文字"),
])
def test_applicability_and_review_are_validated(raw, fragment):
    with pytest.raises(RuleError) as exc:
        _pair(**raw)
    assert fragment in str(exc.value)


def test_target_applicability_is_rejected_on_non_pair_measurements():
    with pytest.raises(RuleError):
        _single(applicability={"target": "optional"})


def test_valid_applicability_and_review_round_trip():
    rule = _pair(applicability={"subject": "required", "target": "optional"},
                 review={"applicability": "confirmed", "requirement": "unconfirmed", "by": "user", "at": "2026-10-15"})
    assert rule["applicability"]["target"] == "optional" and rule["review"]["by"] == "user"


def test_confirmed_review_replaces_the_needs_manual_check_note(ef):
    ev = EvidenceChunk("EV-1", "x", "spec.md", 1, 1, 1, "", "管線長度不得小於 1 mm。", "h")
    ctx = build_context([ef.line("A", (0, 0), (10, 0))], evidence_by_id={"EV-1": ev})
    note = "規則的適用對象與要求已由人工確認"
    plain = evaluate_rule(_single(evidence_id="EV-1"), ctx)[0]
    half = evaluate_rule(_single(evidence_id="EV-1", review={"applicability": "confirmed",
                                                             "requirement": "unconfirmed"}), ctx)[0]
    full = evaluate_rule(_single(evidence_id="EV-1", review={"applicability": "confirmed",
                                                             "requirement": "confirmed", "by": "user"}), ctx)[0]
    assert plain.confidence == full.confidence == "CONFIRMED"
    assert note not in plain.details["confidence_reasons"] + half.details["confidence_reasons"]
    assert full.details["confidence_reasons"] == [note]
