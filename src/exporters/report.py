"""Everything an export needs, read once from the database."""
from __future__ import annotations

from dataclasses import dataclass, field

from core.models.results import CONFIDENCE_ZH, STATUS_ZH
from core.rules.schema import MEASUREMENT_ZH
from core.version import SOFTWARE_VERSION
from persistence.db import utcnow
from persistence.repo import Repo

STATUS_ORDER = ("FAIL", "WARNING", "UNKNOWN", "PASS")
# which object group of a rule was empty in the drawing (rule_stats.not_applicable_group)
EMPTY_GROUP_ZH = {"subject": "檢查對象", "target": "目標物件", "zone": "區域"}
NOT_APPLICABLE_HINT = "圖面中找不到符合條件的物件，請確認圖層或系統名稱是否正確，或本圖確實不含此項目"
BASELINE_ZH = {"NEW": "新增", "CHANGED": "有變化", "UNCHANGED": "未變", None: "", "": ""}


class ExportError(Exception):
    """A problem the user can understand; ``message`` is shown as is."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass
class Report:
    project: dict
    drawing: dict
    run: dict
    summary: dict
    issues: list[dict]
    evidence: dict[str, dict]
    rules: dict[str, dict]
    extent: tuple[float, float, float, float] | None
    generated_at: str = field(default_factory=utcnow)
    software_version: str = SOFTWARE_VERSION

    @property
    def counts(self) -> dict[str, int]:
        return self.summary.get("counts", {})

    @property
    def coverage(self) -> dict:
        return self.summary.get("coverage", {})

    @property
    def coverage_complete(self) -> bool:
        c = self.coverage
        return bool(c.get("applicable")) and c.get("evaluated") == c.get("applicable")

    @property
    def coverage_notice(self) -> str:
        if self.coverage_complete:
            return "規則覆蓋率僅以本次已載入且適用的規則計算；未建模或未載入的工程要求不在本次判定範圍。"
        return "本次分析僅覆蓋部分工程規則，不代表整體工程設計合格。"

    @property
    def not_applicable_rules(self) -> list[dict]:
        """[{"id", "name", "group"}] of the rules whose object group is empty in this drawing (none for older runs)."""
        return [{"id": s["rule_id"], "name": s["name"],
                 "group": EMPTY_GROUP_ZH.get(s.get("not_applicable_group"), "未記錄")}
                for s in self.summary.get("rule_stats", []) if s.get("execution") == "not_applicable"]

    @property
    def unexecuted(self) -> dict[str, int | None]:
        """``skipped`` split in two without counting a rule twice. Runs stored before the split was recorded have
        ``notApplicable`` None: their rules that did not apply are still among ``other``."""
        c = self.coverage
        na = c.get("not_applicable")
        return {"notApplicable": na, "other": c.get("skipped", 0) - (na or 0)}

    def issues_by_status(self, *statuses: str) -> list[dict]:
        return [i for i in self.issues if i["status"] in statuses]

    def evidence_of(self, issue: dict) -> dict | None:
        return self.evidence.get(issue.get("evidence_id") or "")

    def required_text(self, issue: dict) -> str:
        return required_text(issue)

    def measured_text(self, issue: dict) -> str:
        return measured_text(issue)

    def evidence_ref_text(self, issue: dict) -> str:
        return evidence_ref_text(self.evidence_of(issue))


def _unit_suffix(issue: dict) -> str:
    if issue["unit"] == "deg":
        return "°"
    return f" {issue['unit']}" if issue["unit"] not in ("", "count", None) else ""


# Zone rules measure a yes/no flag (1 = yes). The words below describe which flag value the rule accepts.
ZONE_REQUIREMENT_WORDS = {
    "outside_zone": {1: "必須在區域外", 0: "必須進入區域（不在區域外）"},
    "inside_zone": {1: "必須完全在區域內", 0: "不得完全在區域內"},
}
_FLAG_TESTS = {">=": lambda a, b: a >= b, ">": lambda a, b: a > b, "<=": lambda a, b: a <= b,
               "<": lambda a, b: a < b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b}


def _zone_requirement(measurement: str, op: str, value: float) -> str:
    test = _FLAG_TESTS.get(op)
    if test is None:
        return f"{op} {value:g}"
    accepted = [flag for flag in (0, 1) if test(flag, value)]
    if len(accepted) == 2:
        return "任何結果都符合（沒有限制）"
    if not accepted:
        return "沒有任何結果能符合"
    return ZONE_REQUIREMENT_WORDS[measurement][accepted[0]]


def required_text(issue: dict) -> str:
    if issue["required_value"] is None:
        return ""
    m = issue.get("measurement")
    if m in ZONE_REQUIREMENT_WORDS:
        return _zone_requirement(m, issue["required_op"], issue["required_value"])
    if m == "intersection":
        return f"交叉數 {issue['required_op']} {issue['required_value']:g}"
    return f"{issue['required_op']} {issue['required_value']:g}{_unit_suffix(issue)}"


def measured_text(issue: dict) -> str:
    """The measurement in words a person reads. Zone and crossing rules measure a yes/no flag (1 = yes)."""
    if issue["measured"] is None:
        return ""
    m, v = issue.get("measurement"), issue["measured"]
    if m == "outside_zone":
        return "在區域外" if v >= 1 else "進入了區域"
    if m == "inside_zone":
        return "完全在區域內" if v >= 1 else "不在（或未完全在）區域內"
    if m == "intersection":
        return "有交叉" if v >= 1 else "沒有交叉"
    return f"{v:g}{_unit_suffix(issue)}"


def evidence_ref_text(ev: dict | None) -> str:
    """'spec.pdf 第3頁 第12-14行' for an evidence row (empty when there is none)."""
    if not ev:
        return ""
    page = f" 第{ev['page']}頁" if ev["page"] is not None else ""
    lines = (f"第{ev['line_start']}行" if ev["line_start"] == ev["line_end"]
             else f"第{ev['line_start']}-{ev['line_end']}行")
    return f"{ev['filename']}{page} {lines}"


def status_zh(status: str) -> str:
    return STATUS_ZH.get(status, status)


def confidence_zh(c: str) -> str:
    return CONFIDENCE_ZH.get(c, c)


def measurement_zh(m: str) -> str:
    return MEASUREMENT_ZH.get(m, m)


def build_report(repo: Repo, run_id: str) -> Report:
    run = repo.get_run(run_id)
    if run is None:
        raise ExportError("找不到這次分析。")
    if run["status"] != "completed":
        raise ExportError("這次分析尚未完成，無法匯出。")
    project = repo.get_project(run["project_id"])
    drawing = repo.get_drawing(run["drawing_id"])
    if project is None or drawing is None:
        raise ExportError("這次分析所屬的專案或圖面已被刪除。")
    issues = repo.all_issues(run_id)
    evidence = {}
    snapshot = (run["summary"] or {}).get("evidence_snapshot", {})
    for eid in sorted({i["evidence_id"] for i in issues if i["evidence_id"]}):
        row = snapshot.get(eid) or repo.get_evidence(project["id"], eid)
        if row:
            evidence[eid] = row
    rules = {r["id"]: r for r in repo.run_ruleset(run_id).get("rules", [])}
    return Report(project=project, drawing=drawing, run=run, summary=run["summary"] or {}, issues=issues,
                  evidence=evidence, rules=rules, extent=repo.drawing_extent(drawing["id"]))
