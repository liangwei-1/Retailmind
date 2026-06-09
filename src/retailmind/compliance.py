from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any


@dataclass(frozen=True)
class ComplianceResult:
    passed: bool
    risk_level: str
    issues: list[str]
    action: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ComplianceChecker:
    def __init__(self) -> None:
        self.sensitive_terms = {
            "绝对保证": "避免绝对化承诺",
            "百分百": "避免百分百承诺",
            "最便宜": "价格类绝对化表述",
            "全网最低": "价格类绝对化表述",
            "包治": "医疗化或绝对效果承诺",
            "稳赚": "收益类承诺",
        }
        self.private_terms = {
            "身份证": "可能涉及个人敏感信息",
            "手机号": "可能涉及个人敏感信息",
            "银行卡": "可能涉及金融敏感信息",
        }

    def check(
        self,
        query: str,
        answer: str,
        sources: list[dict[str, Any]],
        intent: dict[str, Any],
    ) -> ComplianceResult:
        joined = f"{query}\n{answer}"
        issues: list[str] = []
        for term, reason in self.sensitive_terms.items():
            if term in joined:
                issues.append(f"{reason}：{term}")
        for term, reason in self.private_terms.items():
            if term in query:
                issues.append(f"{reason}：{term}")

        if intent.get("intent") in {"market_trend"} and "实时销量" not in answer:
            issues.append("热销趋势问题必须提示实时销量数据边界")
        if sources and "证据" not in answer and intent.get("intent") not in {"system"}:
            issues.append("有检索来源时回答应体现证据边界")

        if any("个人敏感" in issue or "金融敏感" in issue for issue in issues):
            return ComplianceResult(False, "high", issues, "handoff")
        if issues:
            return ComplianceResult(True, "medium", issues, "warn")
        return ComplianceResult(True, "low", [], "pass")
