"""An INFERRED result of a rule nobody confirmed says that a person still has to check it, like a CONFIRMED one does."""
from __future__ import annotations

import pytest

from core.rules.engine import build_context, evaluate_rule
from core.rules.schema import normalize_rule
from tests.unit.test_rule_extraction import chunk

NUMERIC = "比較方向與適用對象仍需人工確認"
OTHER = "適用對象與方向仍需人工確認"
LENGTH = {"measurement": "length", "operator": ">=", "value": 1, "unit": "mm"}
COUNT = {"measurement": "entity_count", "operator": ">=", "value": 1}


def result(ef, rule, text=None, **ctx):
    ev = chunk(text) if text else None
    raw = {"id": "R", "subject": {"layer_equals": "A"}, **rule, **({"evidence_id": ev.id} if ev else {})}
    context = build_context([ef.line("A", (0, 0), (10, 0))], evidence_by_id={ev.id: ev} if ev else {}, **ctx)
    res = evaluate_rule(normalize_rule(raw), context)
    assert len(res) == 1
    return res[0].confidence, res[0].details["confidence_reasons"]


@pytest.mark.parametrize("rule,text,cause,reminder", [
    (LENGTH, None, "規則未連結到已匯入的規範證據", NUMERIC),
    (LENGTH, "長度不得小於 5 mm。", "不一致", NUMERIC),
    (COUNT, None, "規則未連結到已匯入的規範證據", OTHER),
])
def test_an_unconfirmed_inferred_rule_carries_the_reminder_after_the_cause(ef, rule, text, cause, reminder):
    confidence, reasons = result(ef, rule, text)
    assert confidence == "INFERRED"
    assert len(reasons) == 2 and cause in reasons[0] and reasons[1] == reminder


def test_explicitly_unconfirmed_is_the_same_as_no_review(ef):
    review = {"applicability": "unconfirmed", "requirement": "unconfirmed"}
    assert result(ef, {**LENGTH, "review": review}) == result(ef, LENGTH)


@pytest.mark.parametrize("review,expected", [
    ({"applicability": "confirmed", "requirement": "unconfirmed"}, "尚未人工確認"),
    ({"applicability": "unconfirmed", "requirement": "confirmed"}, "尚未人工確認"),
    ({"applicability": "confirmed", "requirement": "confirmed"}, None),
])
def test_what_a_person_confirmed_is_not_asked_for_again(ef, review, expected):
    confidence, reasons = result(ef, {**LENGTH, "review": review})
    assert confidence == "INFERRED" and not any("仍需人工確認" in r for r in reasons)
    assert any("尚未人工確認" in r for r in reasons) == bool(expected)


def test_a_confirmed_result_keeps_one_reminder(ef):
    confidence, reasons = result(ef, LENGTH, "長度不得小於 1 mm。")
    assert confidence == "CONFIRMED" and reasons == [f"規範原文含相同的數值與單位（{NUMERIC}）"]
