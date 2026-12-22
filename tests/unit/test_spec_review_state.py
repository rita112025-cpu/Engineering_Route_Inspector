"""What a person confirmed about a rule read from the specification: the objects it applies to and the requirement
are recorded separately, and answering one question about it is not a review of the whole rule."""
from __future__ import annotations

import pytest

from app.spec_rules import build_rule
from core.rule_extraction.candidate import CONFIRMED
from core.rules.engine import build_context, evaluate_rule
from core.rules.schema import normalize_rule
from tests.unit.test_rule_extraction import chunk, views

LAYERS = ["COMM-CABLE", "POWER-CABLE"]
FULL_NOTE = "規則的適用對象與要求已由人工確認"
SENTENCE = "通信線纜架與電力線纜架之水平淨距不得小於 300 mm"
BOTH = {"subject": {"layer": "COMM-CABLE"}, "target": {"layer": "POWER-CABLE"}}
NONE = {"applicability": "unconfirmed", "requirement": "unconfirmed"}
OBJECTS = {"applicability": "confirmed", "requirement": "unconfirmed", "by": "user"}


def decided(text, decision, layers=LAYERS, **kw):
    first = views([text], layers=layers, **kw)[0]
    v = views([text], layers=layers, decisions={first.id: decision}, **kw)[0]
    assert v.status == CONFIRMED, v.problems
    assert v.confirmed_by == "user"                      # what the review page shows keeps its meaning
    return v


def reasons(v, text, ef):
    """The explanation a result of this rule carries, evaluated on a small drawing with the evidence linked."""
    ev = chunk(text)
    rule = normalize_rule(build_rule(v, set()))
    ctx = build_context([ef.line("COMM-CABLE", (0, 0), (5000, 0)), ef.line("POWER-CABLE", (0, 250), (5000, 250))],
                        evidence_by_id={ev.id: ev})
    res = evaluate_rule(rule, ctx)
    assert res and all(r.status != "UNKNOWN" for r in res)
    return "；".join(res[0].details["confidence_reasons"]), res[0].confidence


@pytest.mark.parametrize("text,decision", [
    ("通信線纜架與電力線纜架之水平淨距不得小於 300", {"unit": "mm"}),
    ("通信線纜架與電力線纜架之水平淨距應為 300 mm", {"operator": ">="}),
    ("通信線纜架與電力線纜架之淨距不得小於 300 mm", {"template_id": "clearance"}),
    ("通信線纜架與電力線纜架之水平淨距宜不得小於 300 mm", {"accept": True}),
])
def test_one_answer_about_the_requirement_confirms_neither_part(ef, text, decision):
    v = decided(text, decision)
    assert build_rule(v, set())["review"] == NONE
    note, confidence = reasons(v, text, ef)
    assert FULL_NOTE not in note and "已由人工確認" not in note
    if confidence == "CONFIRMED":
        assert "仍需人工確認" in note


def test_picking_every_object_confirms_only_the_objects(ef):
    v = decided(SENTENCE, {"selectors": BOTH})
    assert build_rule(v, set())["review"] == OBJECTS
    note, _ = reasons(v, SENTENCE, ef)
    assert FULL_NOTE not in note and "適用對象已由人工確認" in note and "要求" in note and "尚未人工確認" in note


def test_picking_only_one_of_two_objects_does_not_confirm_the_objects(ef):
    v = decided(SENTENCE, {"selectors": {"target": BOTH["target"]}})
    assert build_rule(v, set())["review"] == NONE
    note, _ = reasons(v, SENTENCE, ef)
    assert "仍需人工確認" in note and "已由人工確認" not in note


def test_objects_and_unit_still_name_the_part_that_is_open(ef):
    text = "通信線纜架與電力線纜架之水平淨距不得小於 300"
    v = decided(text, {"selectors": BOTH, "unit": "mm"})
    assert build_rule(v, set())["review"] == OBJECTS
    note, confidence = reasons(v, text, ef)                # the sentence has no unit, so the confidence is INFERRED
    assert confidence == "INFERRED" and "適用對象已由人工確認" in note and "尚未人工確認" in note


def test_a_single_object_rule_is_confirmed_by_picking_that_object():
    text = "通信線纜架之單段長度不得大於 500 mm"
    v = decided(text, {"selectors": {"subject": BOTH["subject"]}})
    assert build_rule(v, set())["review"] == OBJECTS


def test_an_object_that_no_longer_exists_does_not_count_as_picked():
    first = views([SENTENCE], layers=LAYERS)[0]
    v = views([SENTENCE], layers=LAYERS,
              decisions={first.id: {"selectors": {**BOTH, "subject": {"layer": "GONE"}}, "accept": True}})[0]
    assert v.status == CONFIRMED and v.review["applicability"] == "unconfirmed"


def test_choosing_a_conflicting_value_confirms_neither_part(ef):
    texts = [SENTENCE, SENTENCE.replace("300", "500")]
    first = views(texts, layers=LAYERS)
    pick = next(v for v in first if v.value == 300)
    got = views(texts, layers=LAYERS, choices={pick.conflict_group: pick.raw.semantic_key})
    v = next(x for x in got if x.value == 300)
    assert v.status == CONFIRMED and v.confirmed_by == "user"
    assert build_rule(v, set())["review"] == NONE
    note, _ = reasons(v, SENTENCE, ef)
    assert "仍需人工確認" in note and "已由人工確認" not in note


def test_a_rule_that_passed_by_itself_keeps_the_reminder(ef):
    v = views([SENTENCE], layers=LAYERS)[0]
    assert v.confirmed_by == "auto" and "review" not in build_rule(v, set())
    note, _ = reasons(v, SENTENCE, ef)
    assert note == "規範原文含相同的數值與單位（比較方向與適用對象仍需人工確認）"


def test_the_note_names_the_open_part_and_only_a_full_review_removes_the_reminder(ef):
    ev = chunk("長度不得小於 1 mm。")
    ctx = build_context([ef.line("A", (0, 0), (10, 0))], evidence_by_id={ev.id: ev})

    def note(review, **extra):
        raw = {"id": "L", "subject": {"layer_equals": "A"}, "measurement": "length", "operator": ">=", "value": 1,
               "unit": "mm", "evidence_id": ev.id, "review": review, **extra}
        return "；".join(evaluate_rule(normalize_rule(raw), ctx)[0].details["confidence_reasons"])

    only_objects = note({"applicability": "confirmed", "requirement": "unconfirmed"})
    only_requirement = note({"applicability": "unconfirmed", "requirement": "confirmed"})
    assert "適用對象已由人工確認" in only_objects and "要求（檢查類型、比較方向與數值）尚未人工確認" in only_objects
    assert "要求已由人工確認" in only_requirement and "適用對象尚未人工確認" in only_requirement
    assert note({"applicability": "confirmed", "requirement": "confirmed"}) == FULL_NOTE
