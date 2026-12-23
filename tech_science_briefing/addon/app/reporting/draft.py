"""Soạn bản nháp có cấu trúc. Mỗi đoạn luôn mang danh sách mã bằng chứng."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

from ..budget import LLM, Budget
from ..evidence.store import EvidenceStore
from ..providers.base import LLMProvider
from ..research.catalog import RELEASE_LABELS, SECTIONS, SOURCE_LABELS
from ..research.prompts import DRAFT_SYSTEM, SECTIONS_SCHEMA, SYNTH_SCHEMA, SYNTH_SYSTEM

Draft = dict[str, Any]
BATCHES = [(4, 5, 6), (7, 8, 9), (10, 11, 12, 18), (13, 14, 15), (16, 17)]
PER_SECTION = 6
DEEP_FIELDS = {
    "context": "Bối cảnh và câu hỏi kỹ thuật", "method": "Phương pháp",
    "quantitative": "Số liệu định lượng", "novelty": "Điểm mới",
    "comparison": "So sánh", "limitations": "Giới hạn",
    "reproducibility": "Khả năng tái lập", "application": "Ứng dụng thực tế",
}
_REF = re.compile(r"\s*[\[(]\s*E\d+(\s*[,;]\s*E\d+)*\s*[\])]")


def empty_draft() -> Draft:
    return {"thesis": {"text": "", "evidence_ids": []}, "summary": [], "deep": [],
            "trends": [], "recommendations": [], "sections": {}}


def usable(store: EvidenceStore, section: int) -> list[dict[str, Any]]:
    """Bằng chứng đưa vào báo cáo: không trùng 15 ngày, tối đa 6 mỗi mục."""
    return [e for e in store.evidence(section) if e["novelty_status"] == "NEW"][:PER_SECTION]


def _line(e: dict[str, Any]) -> str:
    data = {
        "id": e["ref"], "muc": e["section_id"], "thuc_the": e["entity_name"], "loai": e["kind"],
        "tuyen_bo": e["claim"], "so_lieu": e["quantitative"], "phuong_phap": e["method_summary"],
        "co_mau": e["sample_size"], "doi_chung": e["control_summary"],
        "gioi_han": e["limitations"], "diem_moi": e["novelty"],
        "ung_dung": e["application_value"], "tai_lap": e["reproducibility_status"],
        "trang_thai": RELEASE_LABELS[e["release_state"]], "ngay_dang": e["published_at"],
        "ngay_su_kien": e["event_date"], "nguon": SOURCE_LABELS[e["source_type"]],
        "xac_minh": e["verification_status"],
        **{k: v for k, v in e["details"].items() if v and v != "KHONG_AP_DUNG"}}
    return json.dumps({k: v for k, v in data.items() if v}, ensure_ascii=False)


def evidence_lines(rows: list[dict[str, Any]]) -> str:
    return "\n".join(_line(e) for e in rows)


def _blocks(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [dict(b, text=_REF.sub("", b["text"]).strip()) for b in items if b["text"].strip()]


class Drafter:
    def __init__(self, store: EvidenceStore, budget: Budget, llm: LLMProvider):
        self.store, self.budget, self.llm = store, budget, llm

    async def sections(self, draft: Draft, wanted: set[int], feedback: str = "") -> set[int]:
        """Viết lại các mục được yêu cầu, trả về các mục đã viết."""
        done: set[int] = set()
        for batch in BATCHES:
            rows = {s: usable(self.store, s) for s in batch if s in wanted}
            rows = {s: r for s, r in rows.items() if r}
            for s in set(batch) & wanted - set(rows):
                draft["sections"].pop(str(s), None)
            if not rows:
                continue
            self.budget.take(LLM)
            user = ("Các mục cần viết:\n" + "\n".join(f"- {s}: {SECTIONS[s]}" for s in rows)
                    + "\n\nBằng chứng:\n"
                    + evidence_lines([e for r in rows.values() for e in r]) + feedback)
            data = await self.llm.complete_json(
                purpose="draft_sections", system=DRAFT_SYSTEM, user=user, schema=SECTIONS_SCHEMA,
                context={"sections": rows})
            for sec in data["sections"]:
                if sec["section_id"] in rows:
                    draft["sections"][str(sec["section_id"])] = _blocks(sec["blocks"])[:5]
                    done.add(sec["section_id"])
        return done

    async def synthesis(self, draft: Draft, feedback: str = "") -> None:
        rows = [e for s in range(4, 19) for e in usable(self.store, s)]
        if not rows:
            return
        self.budget.take(LLM)
        data = await self.llm.complete_json(
            purpose="synthesis", system=SYNTH_SYSTEM,
            user="Bằng chứng:\n" + evidence_lines(rows) + feedback, schema=SYNTH_SCHEMA,
            context={"evidence": rows})
        draft["thesis"] = dict(data["thesis"], text=_REF.sub("", data["thesis"]["text"]).strip())
        draft["summary"] = _blocks(data["summary"])[:8]
        draft["deep"] = [{k: _REF.sub("", v).strip() if isinstance(v, str) else v
                          for k, v in t.items()} for t in data["deep"]][:5]
        draft["trends"] = _blocks(data["trends"])[:5]
        draft["recommendations"] = _blocks(data["recommendations"])[:6]

    def fallback_summary(self, draft: Draft) -> None:
        """Khi AI không chạy được: tóm lược bằng chính các tuyên bố đã kiểm chứng."""
        rows = sorted((e for s in range(4, 19) for e in usable(self.store, s)),
                      key=lambda e: -e["confidence"])
        if not draft["summary"]:
            draft["summary"] = [{"text": e["claim"], "evidence_ids": [e["ref"]]} for e in rows[:8]]


def iter_claims(draft: Draft) -> Iterator[dict[str, Any]]:
    """Mọi tuyên bố trong bản nháp với khóa ổn định để đối chiếu và loại bỏ."""
    def claim(key: str, section: int, text: str, ids: list[str]) -> dict[str, Any]:
        return {"key": key, "section_id": section, "text": text, "evidence_ids": ids}

    if draft["thesis"]["text"]:
        yield claim("thesis", 1, draft["thesis"]["text"], draft["thesis"]["evidence_ids"])
    for i, b in enumerate(draft["summary"]):
        yield claim(f"summary.{i}", 1, b["text"], b["evidence_ids"])
    for i, t in enumerate(draft["deep"]):
        text = " ".join(t[k] for k in ("title", *DEEP_FIELDS) if t[k])
        yield claim(f"deep.{i}", 3, text, t["evidence_ids"])
    for s, blocks in sorted(draft["sections"].items(), key=lambda x: int(x[0])):
        for i, b in enumerate(blocks):
            yield claim(f"sections.{s}.{i}", int(s), b["text"], b["evidence_ids"])
    for i, b in enumerate(draft["trends"]):
        yield claim(f"trends.{i}", 19, b["text"], b["evidence_ids"])
    for i, b in enumerate(draft["recommendations"]):
        yield claim(f"recommendations.{i}", 20, b["text"], b["evidence_ids"])


def drop_claims(draft: Draft, keys: set[str]) -> int:
    """Loại các tuyên bố không có căn cứ khỏi bản nháp."""
    removed = 0
    if "thesis" in keys:
        draft["thesis"] = {"text": "", "evidence_ids": []}
        removed += 1

    def keep(prefix: str, items: list[Any]) -> list[Any]:
        nonlocal removed
        kept = [x for i, x in enumerate(items) if f"{prefix}.{i}" not in keys]
        removed += len(items) - len(kept)
        return kept

    for name in ("summary", "deep", "trends", "recommendations"):
        draft[name] = keep(name, draft[name])
    for s in list(draft["sections"]):
        draft["sections"][s] = keep(f"sections.{s}", draft["sections"][s])
    return removed
