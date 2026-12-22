"""A rule whose layer name is wrong must be visible on the results page, also when it produced no issue at all."""
from __future__ import annotations

import json

from .conftest import shot
from .test_ui_flow import drop_file, wait_idle

NAME = "<img src=x onerror=alert(1)> 路徑連續"
RULES = [
    {"id": "CONN", "name": NAME, "subject": {"layer_equals": "SCADA_CABLE"}, "measurement": "connectivity",
     "snap_tolerance_mm": 1},
    {"id": "TGT", "name": "淨距", "subject": {"layer_equals": "SCADA-CABLE"}, "target": {"layer_equals": "NOPE"},
     "applicability": {"target": "optional"}, "measurement": "horizontal_clearance", "operator": ">=", "value": 300,
     "unit": "mm"},
    {"id": "ZON", "name": "禁設區", "subject": {"layer_equals": "SCADA-CABLE"}, "zone": {"layer_equals": "NOPE"},
     "applicability": {"zone": "optional"}, "measurement": "outside_zone"},
]


def _run(ui, sample_dxf):
    page, srv, errors = ui
    page.goto(srv.base + "/")
    page.wait_for_selector("#project-select option", state="attached")
    drop_file(page, "#drop-drawing", "plan.dxf", sample_dxf.read_bytes())
    page.wait_for_selector("#drawing-list li")
    pid = page.evaluate("() => window.eri.app.project.id")
    r = srv.http.put(f"/api/projects/{pid}/rules", json={"systems": [], "rules": RULES})
    assert r.status_code == 200, r.text
    page.reload()
    page.wait_for_function("() => { const b = document.querySelector('#run-btn'); return b && !b.disabled; }")
    page.click("#run-btn")
    wait_idle(page)
    page.wait_for_selector("#coverage-summary:not([hidden])")
    return page, srv, errors


def test_rules_that_do_not_apply_are_listed_on_the_page(ui, sample_dxf):
    page, srv, errors = _run(ui, sample_dxf)
    text = page.inner_text("#coverage-summary")
    assert "不適用 3、其他未執行 0" in text
    assert "請確認圖層或系統名稱是否正確" in text
    items = [i.inner_text() for i in page.locator("#coverage-summary .na-rules li").all()]
    assert items == [f"CONN {NAME}：檢查對象是空的", "TGT 淨距：目標物件是空的", "ZON 禁設區：區域是空的"]
    assert page.locator("#coverage-summary img").count() == 0                    # the name is text, not markup
    shot(page, "not-applicable")
    assert errors == [], errors


def test_a_run_from_before_these_fields_still_opens(ui, sample_dxf):
    page, srv, errors = _run(ui, sample_dxf)

    def as_old(route):
        resp = route.fetch()
        body = resp.json()
        for run in body.get("runs", [body]):
            summary = run.get("summary") or {}
            for key in ("not_applicable", "in_scope"):
                (summary.get("coverage") or {}).pop(key, None)
            for s in summary.get("rule_stats", []):
                s.pop("not_applicable_group", None)
                s["execution"] = "skipped"
        route.fulfill(response=resp, body=json.dumps(body))

    page.route("**/api/**/runs*", as_old)
    page.route("**/api/runs/*", as_old)
    page.reload()
    page.wait_for_selector("#coverage-summary:not([hidden])")
    text = page.inner_text("#coverage-summary")
    assert "未執行 3" in text and "未區分" in text and "undefined" not in text and "NaN" not in text
    assert page.locator("#coverage-summary .na-rules").count() == 0
    assert errors == [], errors
