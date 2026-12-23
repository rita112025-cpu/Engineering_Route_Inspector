"""A rule for which only the unit was supplied is not shown as confirmed by the user."""
from __future__ import annotations

from .conftest import shot
from .test_ui_review import CONFIRMED_ONLY, start


def test_supplying_only_the_unit_names_only_the_unit(ui, sample_dxf, tmp_path):
    text = CONFIRMED_ONLY + "SCADA 線纜架與電力線纜架之垂直淨距不得小於 500。\n"
    page, srv, errors = start(ui, sample_dxf, tmp_path, text)
    page.click("#review-open")
    page.wait_for_selector("#review-dialog[open] .rv-card.NEEDS_REVIEW")
    page.select_option('.rv-card.NEEDS_REVIEW select[data-fix="unit"]', "mm")
    page.wait_for_function("() => !document.querySelector('.rv-card.NEEDS_REVIEW')")
    heads = page.locator(".rv-card.CONFIRMED .rv-head").all_inner_texts()
    assert len(heads) == 2
    assert sum("由你確認的項目：單位" in h for h in heads) == 1          # the rule that passed by itself has no such note
    assert not any("已由你確認" in h for h in heads)
    shot(page, "review-answered-items")
    assert errors == [], errors
