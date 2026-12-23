"""Trích xuất bằng chứng bằng AI rồi kiểm chứng từng trường bằng mã trước khi lưu."""

from __future__ import annotations

import json
import logging
from typing import Any

from ..providers.base import LLMProvider
from ..research import classify
from ..research.catalog import GROUPS, SECONDARY_TYPES, SECTIONS, WEAK_TYPES
from ..research.prompts import EXTRACT_SCHEMA, EXTRACT_SYSTEM
from ..research.textproc import quote_found, strip_injection, unsupported_numbers
from .store import EvidenceStore

LOG = logging.getLogger(__name__)
SOURCE_CHARS = 3500
TEXT_FIELDS = ("method", "sample_size", "control", "limitations", "novelty", "application",
               "specs", "comparison", "independent_test", "price")


def build_prompt(group: str, sources: list[dict[str, Any]]) -> str:
    allowed = sorted({*GROUPS[group].sections, 18})
    lines = ["Các mục được giao (section_id):", *(f"- {s}: {SECTIONS[s]}" for s in allowed), ""]
    for s in sources:
        lines += [f'<nguon key="{s["key"]}">', f"Tiêu đề: {s['title']}",
                  f"Nơi đăng: {s['publisher']} ({s['source_type']})",
                  f"Ngày đăng: {s['published_at'] or 'không rõ'}", s["text"][:SOURCE_CHARS],
                  "</nguon>", ""]
    return "\n".join(lines)


def verify_item(item: dict[str, Any], src: dict[str, Any], group: str,
                corrections: list[str]) -> tuple[dict[str, Any] | None, str]:
    """Trả về (bằng chứng hợp lệ, "") hoặc (None, lý do loại)."""
    title, text = src["title"], src["text"]
    support = f"{title}\n{text}\n{src['published_at'] or ''}"
    allowed = {*GROUPS[group].sections, 18}
    section = item["section_id"]
    if section not in allowed:
        return None, f"Mục {section} không thuộc nhóm {group}"
    claim = item["claim"].strip()
    if not claim or not item["entity"].strip():
        return None, "Thiếu tuyên bố hoặc thực thể"
    if not quote_found(item["quote"], f"{title}\n{text}"):
        return None, "Trích dẫn không có trong nguồn"
    if bad := unsupported_numbers(claim, support):
        return None, f"Số liệu không có trong nguồn: {', '.join(bad)}"
    if classify.finance_terms(claim):
        return None, "Nội dung tài chính ngoài phạm vi"
    if not classify.is_vietnamese(claim):
        return None, "Tuyên bố không viết bằng tiếng Việt"
    out = dict(item, claim=claim)
    for name in TEXT_FIELDS:
        value = item[name].strip()
        if value and (unsupported_numbers(value, support) or classify.finance_terms(value)):
            corrections.append(f"{src['key']}: bỏ trường {name} vì có số liệu ngoài nguồn")
            value = ""
        out[name] = value
    out["quantitative"] = [
        q for q in item["quantitative"]
        if q["value"].strip() and any(c.isdigit() for c in q["value"])
        and not unsupported_numbers(q["value"], support, strict=True)]
    if len(out["quantitative"]) < len(item["quantitative"]):
        corrections.append(f"{src['key']}: bỏ số liệu không có trong nguồn")
    state, why = classify.verify_release_state(item["release_state"], title, text, item["kind"])
    if why:
        corrections.append(f"{src['key']}: {item['release_state']} -> {state}. {why}")
    out["release_state"] = state
    out["event_date"] = event = classify.parse_date(item["event_date"])
    if event and (unsupported_numbers(str(int(event[8:10])), support, strict=True) or (
            event[:4] not in support and event[:4] != (src["published_at"] or event)[:4])):
        corrections.append(f"{src['key']}: bỏ ngày sự kiện không có trong nguồn")
        out["event_date"] = None
    if classify.event_after_publication(out["event_date"], src["published_at"], state):
        corrections.append(f"{src['key']}: {state} -> ANNOUNCED vì ngày sự kiện sau ngày đăng")
        out["release_state"] = "ANNOUNCED"
    kind = src["source_type"]
    if kind in SECONDARY_TYPES and item["kind"] == "research":
        out["kind"] = "news"
        corrections.append(f"{src['key']}: nguồn thứ cấp, không tính là nghiên cứu gốc")
    if kind == "PREPRINT":
        out["reproducibility"] = "NOT_REVIEWED"
    return out, ""


def verification_status(kind: str, published: str | None) -> str:
    if kind in WEAK_TYPES | SECONDARY_TYPES:
        return "INSUFFICIENT"
    if kind in ("OFFICIAL", "PEER_REVIEWED", "CERTIFICATION") and published:
        return "VERIFIED"
    return "PARTIAL"


async def extract_batch(store: EvidenceStore, llm: LLMProvider, group: str,
                        sources: list[dict[str, Any]], rnd: int) -> int:
    """sources: id, key, title, text, publisher, source_type, published_at, candidate_id."""
    db = store.db
    phase = db.value("SELECT phase FROM runs WHERE id=?", store.run_id)
    for s in sources:
        s["text"], dropped = strip_injection(s["text"])
        if dropped:
            db.audit(store.run_id, phase, "PROMPT_INJECTION_SUSPECTED",
                     f"Bỏ {dropped} dòng có dấu hiệu chèn lệnh", url=s["url"])
    data = await llm.complete_json(
        purpose="extract", system=EXTRACT_SYSTEM, user=build_prompt(group, sources),
        schema=EXTRACT_SCHEMA, context={"group": group, "sources": sources})
    by_key = {s["key"]: s for s in sources}
    reasons: dict[str, str] = {r["source_key"]: r["reason"][:300] for r in data["rejected"]}
    corrections: list[str] = []
    accepted: dict[str, int] = {}
    with db.tx():
        for item in data["evidence"]:
            src = by_key.get(item["source_key"])
            if src is None:
                corrections.append(f"Bỏ bằng chứng dẫn nguồn không tồn tại: {item['source_key']}")
                continue
            if accepted.get(src["key"], 0) >= 3:
                continue
            ev, why = verify_item(item, src, group, corrections)
            if ev is None:
                reasons.setdefault(src["key"], why)
                corrections.append(f"{src['key']}: loại bằng chứng. {why}")
                continue
            _save(store, ev, src, group, rnd)
            accepted[src["key"]] = accepted.get(src["key"], 0) + 1
        for s in sources:
            store.set_candidate(
                s["candidate_id"], "EXTRACTED",
                None if s["key"] in accepted else reasons.get(s["key"], "Không có dữ kiện đủ chuẩn"))
        if corrections:
            db.audit(store.run_id, phase, "EXTRACTION_CORRECTED",
                     f"{len(corrections)} chỗ bị mã sửa hoặc loại", items=corrections)
    return sum(accepted.values())


def _save(store: EvidenceStore, ev: dict[str, Any], src: dict[str, Any], group: str,
          rnd: int) -> None:
    status = verification_status(src["source_type"], src["published_at"])
    duplicate = store.is_duplicate(ev["claim"], ev["entity"], src["canonical_url"])
    base = {"VERIFIED": 0.7, "PARTIAL": 0.45, "INSUFFICIENT": 0.2}[status]
    importance = min(5, max(1, ev["importance"]))
    store.db.insert(
        "evidence", run_id=store.run_id, group_id=group, section_id=ev["section_id"],
        source_id=src["id"], entity_name=ev["entity"][:200], kind=ev["kind"], claim=ev["claim"],
        quote=ev["quote"][:300],
        quantitative_result_json=json.dumps(ev["quantitative"], ensure_ascii=False),
        method_summary=ev["method"], sample_size=ev["sample_size"],
        control_summary=ev["control"], limitations=ev["limitations"], novelty=ev["novelty"],
        reproducibility_status=ev["reproducibility"], application_value=ev["application"],
        release_state=ev["release_state"], event_date=ev["event_date"],
        details_json=json.dumps({k: ev[k] for k in (
            "specs", "comparison", "independent_test", "price", "product_class",
            "upgrade_advice")}, ensure_ascii=False),
        verification_status=status, novelty_status="DUPLICATE" if duplicate else "NEW",
        freshness=classify.freshness(src["published_at"], store.now),
        confidence=round(base + importance * 0.05, 2), remediation_round=rnd)
