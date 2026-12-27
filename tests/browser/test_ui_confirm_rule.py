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


def wait_head(page, text: str, there: bool = True):
    page.wait_for_function("([t, there]) => document.querySelector('.rv-head')?.textContent.includes(t) === there", arg=[text, there])


def test_save_needs_a_tick_and_a_confirmation_can_be_withdrawn(ui, sample_dxf, tmp_path):
    page, srv, errors = start(ui, sample_dxf, tmp_path, CONFIRMED_ONLY)
    page.click("#review-open")
    page.click('[data-confirm="open"]')
    text = page.inner_text(".rv-confirm")
    assert "要求與原文相符" in text and "對象正確" in text
    save = '[data-confirm="save"]'
    page.wait_for_selector(save + ":disabled")
    assert page.locator('[data-confirm="withdraw"]').count() == 0                     # nothing to withdraw yet
    for part in ("applicability", "requirement"):
        page.check(f'.rv-confirm input[data-part="{part}"]')
        page.wait_for_selector(save + ":enabled")
    page.click(save)
    wait_head(page, "適用對象與要求已由你確認")

    page.reload()                                                                      # still there after a restart of the page
    page.wait_for_selector("#drawing-list li")
    page.wait_for_function("() => !document.querySelector('#review-open').disabled")
    page.click("#review-open")
    wait_head(page, "適用對象與要求已由你確認")
    page.click('[data-confirm="open"]')
    page.wait_for_selector(save + ":disabled")                                        # nothing changed
    for part in ("applicability", "requirement"):
        page.uncheck(f'.rv-confirm input[data-part="{part}"]')
    page.wait_for_selector(save + ":disabled")                                        # no box ticked: withdrawing is its own button
    shot(page, "confirm-3-withdraw")
    page.click('[data-confirm="withdraw"]')
    wait_head(page, "由你確認", there=False)
    wait_head(page, "可直接使用")
    assert errors == [], errors


def test_a_changed_sentence_asks_for_a_new_confirmation(ui, sample_dxf, tmp_path):
    page, srv, errors = start(ui, sample_dxf, tmp_path, CONFIRMED_ONLY)
    page.click("#review-open")
    page.click('[data-confirm="open"]')
    page.check('.rv-confirm input[data-part="requirement"]')
    page.click('[data-confirm="save"]')
    wait_head(page, "由你確認的項目：整條要求")
    pid = page.evaluate("() => window.eri.app.project.id")
    changed = CONFIRMED_ONLY.replace("300 mm。", "300 mm，管溝內除外。", 1)
    assert changed != CONFIRMED_ONLY
    (tmp_path / "規範" / "A.md").write_text(changed, encoding="utf-8")
    assert srv.http.post(f"/api/projects/{pid}/spec-scan", json={"wait": True}).json()["state"] == "done"
    page.reload()
    page.wait_for_selector("#drawing-list li")
    page.wait_for_function("() => !document.querySelector('#review-open').disabled")
    page.click("#review-open")
    page.wait_for_selector('.rv-card [data-stale="requirement"]')
    assert "內容已變更，請重新確認：要求" in page.inner_text(".rv-card")
    assert errors == [], errors


def test_the_panel_shows_the_wording_of_every_source(ui, sample_dxf, tmp_path):
    folder = tmp_path / "規範"
    folder.mkdir()
    (folder / "B.md").write_text(CONFIRMED_ONLY.replace("水平淨距不得", "水平淨距，於室外不得"), encoding="utf-8")
    page, srv, errors = start(ui, sample_dxf, tmp_path, CONFIRMED_ONLY)
    page.click("#review-open")
    page.click('[data-confirm="open"]')
    assert page.locator(".rv-confirm q").count() == 2
    text = page.inner_text(".rv-confirm")
    assert "於室外不得小於 300 mm" in text and "水平淨距不得小於 300 mm" in text and "A.md" in text and "B.md" in text
    shot(page, "confirm-4-sources")
    page.check('.rv-confirm input[data-part="requirement"]')
    page.click('[data-confirm="save"]')
    wait_head(page, "由你確認的項目：整條要求")
    assert errors == [], errors
