"""The review page names what a person answered about a rule, instead of calling the whole rule confirmed."""
from __future__ import annotations

import pytest

from app.spec_rules import candidate_json
from core.rule_extraction.candidate import CONFIRMED
from tests.unit.test_rule_extraction import views

LAYERS = ["COMM-CABLE", "POWER-CABLE"]
SENTENCE = "通信線纜架與電力線纜架之水平淨距不得小於 300 mm"
SUBJECT, TARGET = {"layer": "COMM-CABLE"}, {"layer": "POWER-CABLE"}


def answered(text, decision):
    first = views([text], layers=LAYERS)[0]
    v = views([text], layers=LAYERS, decisions={first.id: decision})[0]
    assert v.status == CONFIRMED, v.problems
    out = candidate_json(v)
    assert out["confirmed_by"] == ("user" if out["answered"] else "auto")
    return out["answered"]


@pytest.mark.parametrize("text,decision,items", [
    ("通信線纜架與電力線纜架之水平淨距不得小於 300", {"unit": "mm"}, ["單位"]),
    ("通信線纜架與電力線纜架之水平淨距應為 300 mm", {"operator": ">="}, ["比較方向"]),
    ("通信線纜架與電力線纜架之淨距不得小於 300 mm", {"template_id": "clearance"}, ["水平或垂直"]),
    ("通信線纜架與電力線纜架之水平淨距宜不得小於 300 mm", {"accept": True}, ["以警告處理"]),
    (SENTENCE, {"selectors": {"target": TARGET}}, ["附近物件"]),
    (SENTENCE, {"selectors": {"subject": SUBJECT, "target": TARGET}}, ["檢查對象", "附近物件"]),
    ("通信線纜架與電力線纜架之水平淨距不得小於 300", {"unit": "mm", "selectors": {"subject": SUBJECT}}, ["單位", "檢查對象"]),
])
def test_only_the_answered_items_are_listed(text, decision, items):
    assert answered(text, decision) == items


@pytest.mark.parametrize("decision", [
    {},
    {"unit": "cm", "operator": ">=", "accept": True},              # nothing was open, so nothing was answered
    {"selectors": {"subject": {"layer": "GONE"}}},                 # the drawing no longer has this layer
])
def test_a_decision_that_had_no_effect_is_not_listed(decision):
    assert answered(SENTENCE, decision) == []


def test_choosing_a_conflicting_value_lists_only_the_value():
    texts = [SENTENCE, SENTENCE.replace("300", "500")]
    pick = next(v for v in views(texts, layers=LAYERS) if v.value == 300)
    got = views(texts, layers=LAYERS, choices={pick.conflict_group: pick.raw.semantic_key})
    out = {v.value: candidate_json(v) for v in got}
    assert out[300]["confirmed_by"] == "user" and out[300]["answered"] == ["採用的數值"]
    assert out[500]["answered"] == []
