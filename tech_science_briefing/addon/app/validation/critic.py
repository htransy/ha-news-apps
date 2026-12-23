"""Lượt phản biện AI riêng. Chỉ nêu lỗi hoặc trừ điểm."""

from __future__ import annotations

import json
from typing import Any

from ..budget import LLM, Budget
from ..providers.base import LLMProvider
from ..reporting.draft import Draft, evidence_lines, iter_claims
from ..research.prompts import CRITIC_SCHEMA, CRITIC_SYSTEM
from ..research.textproc import fold


async def run_critic(critic: LLMProvider, budget: Budget, draft: Draft,
                     evidence: list[dict[str, Any]]) -> dict[str, Any]:
    budget.take(LLM)
    claims = list(iter_claims(draft))
    cited = {i for c in claims for i in c["evidence_ids"]}
    body = "\n".join(json.dumps({"muc": c["section_id"], "van_ban": c["text"],
                                 "bang_chung": c["evidence_ids"]}, ensure_ascii=False)
                     for c in claims)
    data = await critic.complete_json(
        purpose="critic", system=CRITIC_SYSTEM,
        user=f"Bản nháp:\n{body}\n\nBằng chứng:\n"
             + evidence_lines([e for e in evidence if e["ref"] in cited]),
        schema=CRITIC_SCHEMA, context={"claims": claims})
    # Lỗi nghiêm trọng phải chỉ đúng câu có thật trong bản nháp, nếu không thì hạ mức.
    texts = [(c["key"], fold(c["text"])) for c in claims]
    for issue in data["issues"]:
        quote = fold(issue["quote"])
        issue["claim_key"] = next((k for k, t in texts if len(quote) >= 10 and quote in t), "")
        if not issue["claim_key"] and issue["severity"] != "MINOR":
            issue["severity"] = "MINOR"
            issue["problem"] += " (hạ mức: không tìm thấy câu được trích)"
    return data
