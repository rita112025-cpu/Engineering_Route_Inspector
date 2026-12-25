"""Confirming a rule on the review page: read the sentence, tick each part, save; and what an outdated page does."""
from __future__ import annotations

from .conftest import shot
from .test_ui_review import CONFIRMED_ONLY, start


def test_confirm_a_rule_part_by_part(ui, sample_dxf, tmp_path):
    page, srv, errors = start(ui, sample_dxf, tmp_path, CONFIRMED_ONLY)
    page.click("#review-open")
    page.click('[data-confirm="open"]')
    box = page.locator(".rv-confirm")
    text = box.inner_text()
    for needle in ("規範原文", "不得小於 300 mm", "SCADA-CABLE", "POWER-CABLE", "檢查類型：水平淨距", "水平淨距 ≥ 300 mm", "不合格"):
        assert needle in text, needle
    ticks = page.locator(".rv-confirm input[data-part]")
    assert ticks.count() == 2 and not any(t.is_checked() for t in ticks.all())       # nothing is ticked in advance
    page.check('.rv-confirm input[data-part="requirement"]')
    shot(page, "confirm-1-panel")
    page.click('[data-confirm="save"]')
    page.wait_for_function("() => document.querySelector('.rv-head').textContent.includes('由你確認的項目：整條要求')")

    page.click('[data-confirm="open"]')
    assert page.is_checked('.rv-confirm input[data-part="requirement"]')
    page.check('.rv-confirm input[data-part="applicability"]')
    page.click('[data-confirm="save"]')
    page.wait_for_function("() => document.querySelector('.rv-head').textContent.includes('適用對象與要求已由你確認')")
    shot(page, "confirm-2-both")

    page.click('[data-confirm="open"]')                                               # and take one back
    page.uncheck('.rv-confirm input[data-part="applicability"]')
    page.click('[data-confirm="save"]')
    page.wait_for_function("() => document.querySelector('.rv-head').textContent.includes('由你確認的項目：整條要求')")
    assert errors == [], errors


def test_a_rule_that_changed_meanwhile_is_not_confirmed(ui, sample_dxf, tmp_path):
    page, srv, errors = start(ui, sample_dxf, tmp_path, CONFIRMED_ONLY)
    page.click("#review-open")
    page.click('[data-confirm="open"]')
    page.check('.rv-confirm input[data-part="requirement"]')
    pid = page.evaluate("() => window.eri.app.project.id")
    cand = srv.http.get(f"/api/projects/{pid}/rule-candidates").json()["items"][0]
    # the page sends the fingerprint of content that is no longer current
    page.route("**/rule-candidates/cand_*", lambda r: r.continue_(
        post_data=r.request.post_data.replace(cand["confirm"]["parts"]["requirement"]["seen"], "0" * 16)))
    page.click('[data-confirm="save"]')
    page.wait_for_function("() => [...document.querySelectorAll('.toast .msg')].some(t => t.textContent.includes('請重新核對'))")
    assert "由你確認" not in page.inner_text(".rv-head")
