"""Confirming a rule through the HTTP API: stored, kept over a rescan, refused for an outdated page, taken back."""
from __future__ import annotations

import re

import pytest

from .test_api import wait_run
from .test_spec_extraction import by_text, candidates, scan, scanned, specs, write  # noqa: F401

RULE = "SCADA 線纜架與電力線纜架"
PARTS = ("applicability", "requirement")


def rule(live, pid):
    return by_text(candidates(live, pid), RULE)


def patch(live, pid, c, body):
    return live.http.patch(f"/api/projects/{pid}/rule-candidates/{c['id']}", json=body)


def seen(c, *parts):
    return {"confirm": {p: c["confirm"]["parts"][p]["seen"] for p in parts or PARTS}}


def flags(c):
    return tuple(c["confirm"]["parts"][p]["confirmed"] for p in PARTS)


def test_confirm_run_and_take_back(live, scanned):
    pid = scanned["pid"]
    gate = candidates(live, pid)["gate"]
    out = patch(live, pid, rule(live, pid), seen(rule(live, pid), "requirement")).json()
    assert flags(out["candidate"]) == (False, True) and out["gate"] == gate
    out = patch(live, pid, rule(live, pid), seen(rule(live, pid), "applicability")).json()
    assert flags(out["candidate"]) == (True, True) and out["gate"] == gate       # the second answer keeps the first

    r = live.http.post(f"/api/projects/{pid}/runs", json={"drawing_id": scanned["did"]})
    run = wait_run(live, r.json()["id"])
    issues = live.http.get(f"/api/runs/{run['id']}/issues", params={"limit": 50}).json()["items"]
    detail = live.http.get(f"/api/runs/{run['id']}/issues/{issues[0]['issue_id']}").json()
    assert detail["details"]["confidence_reasons"] == ["規則的適用對象與要求已由人工確認"]

    out = patch(live, pid, rule(live, pid), {"confirm": {"requirement": None}}).json()["candidate"]
    assert flags(out) == (True, False)
    out = patch(live, pid, rule(live, pid), {"reset": True}).json()["candidate"]
    assert flags(out) == (False, False) and out["confirmed_by"] == "auto" and out["decision"] == {}


def test_an_outdated_page_cannot_confirm(live, scanned):
    pid = scanned["pid"]
    c = rule(live, pid)
    r = patch(live, pid, c, {"confirm": {"applicability": c["confirm"]["parts"]["applicability"]["seen"], "requirement": "0" * 16}})
    assert r.status_code == 409 and r.json()["error"]["code"] == "RULE_CHANGED"
    assert flags(rule(live, pid)) == (False, False)                               # nothing of it was stored


def test_bad_confirmations_are_refused(live, scanned):
    pid = scanned["pid"]
    c = rule(live, pid)
    for body in ({"confirm": {}}, {"confirm": True}, {"confirm": {"other": "x"}}, {"confirm": {"requirement": True}},
                 {**seen(c), "accept": True}):
        assert patch(live, pid, c, body).status_code == 400, body
    open_one = by_text(candidates(live, pid), "通信線纜架")
    assert open_one["confirm"] is None and patch(live, pid, open_one, seen(c)).status_code == 400


def test_a_rescan_keeps_the_confirmation_until_the_sentence_changes(live, scanned):
    pid, a = scanned["pid"], scanned["specs"] / "A.md"
    text = a.read_text(encoding="utf-8")
    patch(live, pid, rule(live, pid), seen(rule(live, pid)))
    write(scanned["specs"], "A.md", text + "\n新增一段無關的說明。\n")
    scan(live, pid)
    assert flags(rule(live, pid)) == (True, True)
    write(scanned["specs"], "A.md", text.replace("電力線纜架之水平淨距不得小於 300 mm。", "電力線纜架之水平淨距不得小於 300 mm，管溝內除外。", 1))
    scan(live, pid)
    c = rule(live, pid)
    assert flags(c) == (True, False) and c["confirm"]["parts"]["requirement"]["stale"] and c["enabled"]


def test_confirming_after_a_rescan_keeps_the_earlier_answers(live, scanned):
    pid = scanned["pid"]
    c = by_text(candidates(live, pid), "通信線纜架")
    patch(live, pid, c, {"selectors": {"subject": {"layer": "WATER-PIPE"}}})
    a = scanned["specs"] / "A.md"
    write(scanned["specs"], "A.md", a.read_text(encoding="utf-8") + "\n新增一段無關的說明。\n")
    scan(live, pid)
    again = by_text(candidates(live, pid), "通信線纜架")
    assert again["id"] != c["id"] and again["enabled"]                            # another document, the same answer
    out = patch(live, pid, again, seen(again)).json()["candidate"]
    assert out["enabled"] and flags(out) == (True, True) and out["decision"]["selectors"] == {"subject": {"layer": "WATER-PIPE"}}


@pytest.mark.parametrize("back", [{"confirm": dict.fromkeys(PARTS)}, {"reset": True}])
def test_a_confirmation_from_before_a_rescan_can_be_taken_back(live, scanned, back):
    pid, a = scanned["pid"], scanned["specs"] / "A.md"
    patch(live, pid, rule(live, pid), seen(rule(live, pid)))
    for n in (1, 2):
        write(scanned["specs"], "A.md", a.read_text(encoding="utf-8") + f"\n新增第 {n} 段無關的說明。\n")
        scan(live, pid)
        assert flags(rule(live, pid)) == ((True, True) if n == 1 else (False, False))
        if n == 1:
            patch(live, pid, rule(live, pid), back)
            c = rule(live, pid)
            assert flags(c) == (False, False) and c["confirmed_by"] == "auto" and c["decision"] == {}


def analyse(live, scanned):
    r = live.http.post(f"/api/projects/{scanned['pid']}/runs", json={"drawing_id": scanned["did"]})
    run = wait_run(live, r.json()["id"])
    # baseline_state compares a run with the one before it: the first run has none
    items = [{k: v for k, v in i.items() if k != "baseline_state"}
             for i in live.http.get(f"/api/runs/{run['id']}/issues", params={"limit": 200}).json()["items"]]
    reports = {}
    for fmt in ("markdown", "html"):
        out = live.http.post(f"/api/runs/{run['id']}/exports", json={"format": fmt}).json()
        text = live.http.get(out["download_url"]).text
        reports[fmt] = re.sub(r"\\u([0-9a-f]{4})", lambda m: chr(int(m[1], 16)), text)     # the HTML embeds ASCII JSON
    return items, reports


def test_confirming_changes_the_wording_of_the_reports_and_no_result(live, scanned):
    pid = scanned["pid"]
    gate = candidates(live, pid)["gate"]
    before, old = analyse(live, scanned)
    patch(live, pid, rule(live, pid), seen(rule(live, pid)))
    after, new = analyse(live, scanned)
    assert before and before == after and candidates(live, pid)["gate"] == gate
    note, asks = "規則的適用對象與要求已由人工確認", "比較方向與適用對象仍需人工確認"
    for fmt in ("markdown", "html"):
        assert asks in old[fmt] and note not in old[fmt], fmt
        assert note in new[fmt] and asks not in new[fmt], fmt


def test_a_rule_that_cannot_be_confirmed_is_left_as_it_was(live, scanned):
    pid = scanned["pid"]
    good, before = seen(rule(live, pid)), candidates(live, pid)
    others = [c for c in before["items"] if not c["enabled"]]
    assert {c["status"] for c in others} == {"NEEDS_REVIEW", "CONFLICTING", "NOT_ENFORCEABLE"}
    for c in others:
        assert patch(live, pid, c, good).status_code == 400, c["status"]
    assert candidates(live, pid) == before


def test_only_another_line_number_keeps_the_confirmation(live, scanned):
    pid, a = scanned["pid"], scanned["specs"] / "A.md"
    c = rule(live, pid)
    patch(live, pid, c, seen(c))
    write(scanned["specs"], "A.md", "前言\n\n\n" + a.read_text(encoding="utf-8"))
    scan(live, pid)
    moved = rule(live, pid)
    assert moved["evidence"]["ref"] != c["evidence"]["ref"] and flags(moved) == (True, True)


def test_the_same_requirement_in_another_document_needs_its_own_confirmation(live, scanned):
    pid = scanned["pid"]
    patch(live, pid, rule(live, pid), seen(rule(live, pid)))
    write(scanned["specs"], "A.md", "SCADA 線纜架與電力線纜架間，水平淨距至少 300 mm。\n")
    scan(live, pid)
    other = by_text(candidates(live, pid), "水平淨距至少 300 mm")
    assert flags(other) == (True, False) and other["confirm"]["parts"]["requirement"]["stale"]


# ---- one requirement, several sources --------------------------------------------------------------------------------
OUTDOOR = "SCADA 線纜架與電力線纜架之水平淨距，於室外不得小於 300 mm。"
NAMES = "SCADA-CABLE 與 POWER-CABLE 之水平淨距不得小於 300 mm。"                   # the objects in other words
SAME = "SCADA 線纜架與電力線纜架之水平淨距不得小於 300 mm。"


def usable(live, pid):
    hits = [c for c in candidates(live, pid)["items"] if c["confirm"] and c["value"] == 300]
    assert len(hits) == 1
    return hits[0]


def texts(c):
    return [s["text"] for s in c["confirm"]["sources"]]


def add_source(live, scanned, text, first):
    """A second document with the requirement. Sources are read in the order of their import, so editing A.md (an
    unrelated line) puts the new one first."""
    write(scanned["specs"], "Z.md", text + "\n")
    scan(live, scanned["pid"])
    if first:
        a = scanned["specs"] / "A.md"
        write(scanned["specs"], "A.md", a.read_text(encoding="utf-8") + "\n新增一段無關的說明。\n")
        scan(live, scanned["pid"])
    assert (usable(live, scanned["pid"])["evidence"]["document"] == "Z.md") is first


@pytest.mark.parametrize("other", [OUTDOOR, NAMES])
@pytest.mark.parametrize("first", [False, True])
def test_another_wording_is_shown_and_asks_again(live, scanned, first, other):
    pid = scanned["pid"]
    patch(live, pid, usable(live, pid), seen(usable(live, pid)))
    add_source(live, scanned, other, first)
    c = usable(live, pid)
    assert sorted(texts(c)) == sorted([SAME, other]) and all(s["places"] for s in c["confirm"]["sources"])
    assert flags(c) == (True, False) and c["confirm"]["parts"]["requirement"]["stale"] and c["enabled"]
    patch(live, pid, c, seen(c))
    assert flags(usable(live, pid)) == (True, True)
    write(scanned["specs"], "Z.md", other.replace("不得小於", "，於室內不得小於") + "\n")
    scan(live, pid)
    assert flags(usable(live, pid)) == (True, False)


@pytest.mark.parametrize("first", [False, True])
def test_the_same_wording_elsewhere_keeps_the_confirmation(live, scanned, first):
    pid = scanned["pid"]
    patch(live, pid, usable(live, pid), seen(usable(live, pid)))
    add_source(live, scanned, SAME, first)
    c = usable(live, pid)
    assert flags(c) == (True, True) and texts(c) == [SAME] and len(c["confirm"]["sources"][0]["places"]) == 2


@pytest.mark.parametrize("extra", [OUTDOOR, NAMES, SAME])
@pytest.mark.parametrize("back", [{"confirm": dict.fromkeys(PARTS)}, {"reset": True}])
def test_taken_back_for_every_source(live, scanned, back, extra):
    pid = scanned["pid"]
    patch(live, pid, usable(live, pid), seen(usable(live, pid)))
    add_source(live, scanned, extra, first=True)
    assert flags(usable(live, pid))[0]                                      # known, whichever source comes first
    patch(live, pid, usable(live, pid), back)
    c = usable(live, pid)
    assert flags(c) == (False, False) and not any(p["stale"] for p in c["confirm"]["parts"].values())
    (scanned["specs"] / "Z.md").unlink()
    scan(live, pid)
    assert flags(usable(live, pid)) == (False, False)                      # not back when the first source is alone again


def test_a_wording_that_is_gone_asks_again(live, scanned):
    pid = scanned["pid"]
    add_source(live, scanned, OUTDOOR, first=False)
    patch(live, pid, usable(live, pid), seen(usable(live, pid)))
    assert flags(usable(live, pid)) == (True, True)
    (scanned["specs"] / "Z.md").unlink()
    scan(live, pid)
    c = usable(live, pid)
    assert texts(c) == [SAME] and flags(c) == (True, False) and c["confirm"]["parts"]["requirement"]["stale"]
