"""Confirming a rule against its sentence: the two parts are separate, and a confirmation counts only while what the
person saw is unchanged."""
from __future__ import annotations

import pytest

from app.spec_rules import build_rule, candidate_json
from core.rule_extraction import validator
from core.rule_extraction.candidate import CONFIRMED, CONFLICTING
from core.rules.engine import build_context, evaluate_rule
from core.rules.schema import normalize_rule
from tests.unit.test_rule_extraction import chunk, views

LAYERS = ["COMM-CABLE", "POWER-CABLE"]
SENTENCE = "通信線纜架與電力線纜架之水平淨距不得小於 300 mm"
PARTS = ("applicability", "requirement")
SYSTEM = [{"name": "通信", "layer_regex": "^COMM"}]


def one(text=SENTENCE, decision=None, layers=LAYERS, **kw):
    first = views([text], layers=layers, **kw)[0]
    return views([text], layers=layers, decisions={first.id: decision or {}}, **kw)[0]


def confirmed(v, *parts):
    return {"confirmed": {**{p: v.seen[p] for p in parts}, "at": "2026-12-25"}}


def state(v):
    return tuple(v.review[p] == "confirmed" for p in PARTS)


@pytest.mark.parametrize("parts,items", [
    (("applicability",), ["適用對象"]), (("requirement",), ["整條要求"]), (PARTS, ["適用對象", "整條要求"])])
def test_each_part_is_confirmed_on_its_own(parts, items):
    assert state(one()) == (False, False) and one().confirmed_by == "auto"
    v = one(decision=confirmed(one(), *parts))
    assert state(v) == tuple(p in parts for p in PARTS) and v.stale == []
    assert v.confirmed_by == "user" and candidate_json(v)["answered"] == items
    review = build_rule(v, set())["review"]
    assert review == {**v.review, "by": "user", "at": "2026-12-25"}


def test_a_fully_confirmed_rule_no_longer_asks_for_a_person(ef):
    ev = chunk(SENTENCE)
    ctx = build_context([ef.line("COMM-CABLE", (0, 0), (5000, 0)), ef.line("POWER-CABLE", (0, 250), (5000, 250))],
                        evidence_by_id={ev.id: ev})
    before, after = one(), one(decision=confirmed(one(), *PARTS))
    a, b = (evaluate_rule(normalize_rule(build_rule(v, set())), ctx) for v in (before, after))
    assert [(r.status, r.confidence, r.measured) for r in a] == [(r.status, r.confidence, r.measured) for r in b]
    assert b[0].details["confidence_reasons"] == ["規則的適用對象與要求已由人工確認"]
    assert "仍需人工確認" in a[0].details["confidence_reasons"][0]
    assert (before.status, before.bucket, before.enabled) == (after.status, after.bucket, after.enabled)


def test_a_new_layer_of_the_same_system_ends_only_the_confirmation_of_the_objects():
    v = one(systems=SYSTEM)
    assert v.subject_selector == {"system": "通信"}
    later = one(decision=confirmed(v, *PARTS), layers=LAYERS + ["COMM-NEW"], systems=SYSTEM)
    assert later.status == CONFIRMED and state(later) == (False, True) and later.stale == ["applicability"]
    unrelated = one(decision=confirmed(v, *PARTS), layers=LAYERS + ["WATER"], systems=SYSTEM)
    assert state(unrelated) == (True, True) and unrelated.stale == []


@pytest.mark.parametrize("changed", [
    SENTENCE + "，管溝內除外", SENTENCE.replace("300", "350"), SENTENCE.replace("水平", "垂直")])
def test_another_sentence_ends_only_the_confirmation_of_the_requirement(changed):
    later = one(changed, decision=confirmed(one(), *PARTS))
    assert later.status == CONFIRMED and state(later) == (True, False) and later.stale == ["requirement"]


def test_another_unit_ends_the_confirmation_of_the_requirement():
    text = SENTENCE.replace(" mm", "")
    mm = one(text, {"unit": "mm"})
    assert state(one(text, {"unit": "mm", **confirmed(mm, *PARTS)})) == (True, True)
    cm = one(text, {"unit": "cm", **confirmed(mm, *PARTS)})
    assert cm.value == 3000 and state(cm) == (True, False) and cm.stale == ["requirement"]


def test_a_lapsed_confirmation_leaves_no_trace_on_the_rule():
    later = one(SENTENCE + "，管溝內除外", decision=confirmed(one(), "requirement"))
    assert later.confirmed_by == "auto" and later.answered == [] and "review" not in build_rule(later, set())


def test_picking_every_object_still_confirms_the_objects():
    sel = {"selectors": {"subject": {"layer": "COMM-CABLE"}, "target": {"layer": "POWER-CABLE"}}}
    v = one(decision=sel)
    view = candidate_json(v)["confirm"]["parts"]
    assert view["applicability"]["picked"] and view["applicability"]["confirmed"] and not view["requirement"]["confirmed"]
    both = one(decision={**sel, **confirmed(v, "requirement")})
    assert state(both) == (True, True)


def test_a_new_conflict_stops_a_confirmed_rule_and_choosing_a_value_is_not_a_confirmation():
    texts = [SENTENCE, SENTENCE.replace("300", "500")]
    decision = {one().id: confirmed(one(), *PARTS)}
    got = views(texts, layers=LAYERS, decisions=decision)
    assert all(v.status == CONFLICTING and not v.enabled and candidate_json(v)["confirm"] is None for v in got)
    pick = next(v for v in got if v.value == 500)
    chosen = next(v for v in views(texts, layers=LAYERS, decisions=decision, choices={pick.conflict_group: pick.raw.semantic_key})
                  if v.value == 500)
    assert chosen.enabled and state(chosen) == (False, False)


def test_only_a_usable_rule_offers_the_confirmation():
    assert candidate_json(one("管線應保持適當距離"))["confirm"] is None
    assert candidate_json(one(SENTENCE.replace(" mm", "")))["confirm"] is None
    assert candidate_json(one(decision={"disabled": True}))["confirm"] is None
    c = candidate_json(one())["confirm"]
    assert c["check"] == "水平淨距" and [o["layers"] for o in c["objects"]] == [["COMM-CABLE"], ["POWER-CABLE"]]
    assert not any(p["confirmed"] or p["stale"] or p["picked"] for p in c["parts"].values())


def test_another_severity_ends_only_the_confirmation_of_the_requirement(monkeypatch):
    """The sentence decides the severity, so the two change together; here only the severity does."""
    decision = confirmed(one(), *PARTS)
    assess = validator._assess

    def as_warning(*args):
        v = assess(*args)
        v.severity = "WARNING"
        return v
    monkeypatch.setattr(validator, "_assess", as_warning)
    later = one(decision=decision)
    assert later.status == CONFIRMED and later.raw.sentence == one().raw.sentence
    assert state(later) == (True, False) and later.stale == ["requirement"]


def test_an_inferred_result_stays_inferred_and_keeps_its_reason(ef):
    ev = chunk(SENTENCE)
    ctx = build_context([ef.line("COMM-CABLE", (0, 0), (5000, 0)), ef.line("POWER-CABLE", (0, 250), (5000, 250))],
                        evidence_by_id={ev.id: ev})
    ctx.units_assumed = True
    before, after = (evaluate_rule(normalize_rule(build_rule(v, set())), ctx)[0]
                     for v in (one(), one(decision=confirmed(one(), *PARTS))))
    assert before.confidence == after.confidence == "INFERRED" and before.status == after.status
    reason = "圖面未宣告單位（$INSUNITS），以 mm 推定"
    assert before.details["confidence_reasons"] == [reason, "比較方向與適用對象仍需人工確認"]
    assert after.details["confidence_reasons"] == [reason]


def test_a_single_source_keeps_the_fingerprint_it_had():
    """Confirmations stored before several sources were compared must stay valid."""
    v = one()
    assert v.seen["requirement"] == validator._fingerprint(SENTENCE, v.template_id, v.measurement, v.operator, "300", "mm", "FAIL")
