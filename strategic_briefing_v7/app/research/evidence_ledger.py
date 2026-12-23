"""Sổ nguồn và sổ bằng chứng. Mã nguồn S### chỉ sinh từ URL do công cụ web trả về."""

from __future__ import annotations

import hashlib
import re
import threading
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from ..providers.base import RawSource
from ..util import iso
from . import source_policy as sp
from .modules import DATA
from .numbers import all_numbers, near, parse, supported

DIRECTIONS = ("A", "B", "C")
RANK = {"official": 0, "primary": 1, "secondary": 2}


def as_date(text: str) -> date | None:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", text or "")
    try:
        return date(*map(int, m.groups())) if m else None
    except ValueError:
        return None


class Ledger:
    def __init__(self, report_date: date, session: date, max_sources: int = 300) -> None:
        self.report_date, self.session, self.max_sources = report_date, session, max_sources
        self.sources: dict[str, dict[str, Any]] = {}
        self.evidence: list[dict[str, Any]] = []
        self.missing: dict[str, dict[str, Any]] = {}
        self.conflicts: list[dict[str, Any]] = []
        self.rejected: list[dict[str, Any]] = []
        self._by_url: dict[str, str] = {}
        self._numbers: dict[str, set[float]] = {}
        self._lock = threading.RLock()

    # --- nguồn ---
    def add_sources(self, raw: list[RawSource]) -> dict[str, dict[str, Any]]:
        """Ghi nguồn, gộp trùng theo URL chuẩn hóa. Trả về các nguồn của lần gọi này."""
        out = {}
        with self._lock:
            for r in raw:
                if not sp.syntactically_public(r.url):
                    continue
                canon = sp.canonical(r.url)
                sid = self._by_url.get(canon)
                if sid is None:
                    if len(self.sources) >= self.max_sources:
                        continue
                    sid = f"S{len(self.sources) + 1:03d}"
                    self._by_url[canon] = sid
                    self.sources[sid] = {
                        "id": sid,
                        "title": r.title or sp.host_of(r.url),
                        "url": r.url,
                        "publisher": sp.host_of(r.url),
                        "published_at": r.published_at,
                        "accessed_at": iso(),
                        "source_type": sp.source_type(r.url),
                        "cited": [],
                        "text": "",
                        "content_hash": "",
                        "duplicate_of": "",
                        "suspicious": False,
                        "check": "",
                    }
                s = self.sources[sid]
                s["cited"] += [c for c in r.cited if c not in s["cited"]]
                if len(r.text) > len(s["text"]):
                    self.set_text(sid, r.text)
                s["suspicious"] = s["suspicious"] or sp.looks_injected(" ".join([s["title"], *s["cited"]]))
                self._numbers.pop(sid, None)
                out[sid] = s
        return out

    def set_text(self, sid: str, text: str) -> None:
        with self._lock:
            s = self.sources[sid]
            s["text"] = text
            s["suspicious"] = s["suspicious"] or sp.looks_injected(text)
            words = re.findall(r"\w+", text.casefold())
            if len(words) >= 80:  # bài đăng lại nguyên văn: cùng dấu vân tay nội dung
                s["content_hash"] = hashlib.sha256(" ".join(words[:400]).encode()).hexdigest()[:16]
                first = next((o for o in self.sources.values() if o["content_hash"] == s["content_hash"] and o["id"] != sid and not o["duplicate_of"]), None)
                s["duplicate_of"] = first["id"] if first else ""
            self._numbers.pop(sid, None)

    def independent(self, sids: set[str]) -> int:
        """Số nguồn độc lập: khác tên miền và không phải bản đăng lại."""
        return len({self.sources[i]["publisher"] for i in sids if i in self.sources and not self.sources[i]["duplicate_of"]})

    def _source_numbers(self, sid: str) -> set[float]:
        if sid not in self._numbers:
            s = self.sources[sid]
            self._numbers[sid] = all_numbers(" ".join([s["text"], *s["cited"]]))
        return self._numbers[sid]

    # --- bằng chứng ---
    def add_evidence(self, module: str, items: list[dict[str, Any]], round_no: int = 0) -> list[str]:
        """Nhận bằng chứng do mô hình trích. Nguồn lạ, số ngoài khoảng, ngày tương lai đều bị loại và ghi lý do."""
        added = []
        with self._lock:
            for it in items:
                why = self._reject_reason(it)
                if why:
                    self.rejected.append({"module": module, "round": round_no, "reason": why, "item": it})
                    continue
                key = it.get("data_key") or ""
                sig = (key, it["claim"].strip().casefold(), it["source_id"])
                if any((e["data_key"], e["claim"].strip().casefold(), e["source_id"]) == sig for e in self.evidence):
                    continue
                s = self.sources[it["source_id"]]
                num = parse(it.get("value_number", ""))
                e = {
                    "evidence_id": f"E-{len(self.evidence) + 1:04d}",
                    "module": module,
                    "data_key": key,
                    "subject": it.get("subject", ""),
                    "claim": it["claim"].strip(),
                    "value": it.get("value", ""),
                    "value_number": num,
                    "unit": it.get("unit", ""),
                    "period": it.get("period", ""),
                    "event_date": it.get("event_date", ""),
                    "published_at": it.get("published_at") or s["published_at"],
                    "accessed_at": s["accessed_at"],
                    "source_id": s["id"],
                    "source_type": s["source_type"],
                    "confidence": it.get("confidence") if it.get("confidence") in ("high", "medium", "low") else "low",
                    "conflict_group": None,
                    "notes": it.get("notes", ""),
                    "round": round_no,
                    "support": "",
                    "freshness": self.freshness(it.get("event_date") or it.get("published_at") or ""),
                }
                self.evidence.append(e)
                self.refresh_support(e)
                added.append(e["evidence_id"])
        return added

    def _reject_reason(self, it: dict[str, Any]) -> str:
        s = self.sources.get(it.get("source_id", ""))
        if s is None:
            return "source_id không có trong sổ nguồn"
        if s["suspicious"]:
            return "nguồn có dấu hiệu prompt injection"
        if not str(it.get("claim", "")).strip():
            return "thiếu nội dung"
        d = as_date(it.get("event_date", ""))
        key = it.get("data_key") or ""
        if key and key not in DATA:
            return "data_key lạ"
        if key and DATA[key].freshness in ("session", "days4", "news"):
            if d is None:
                return "thiếu ngày dữ liệu"
            if d > self.report_date:
                return "ngày dữ liệu ở tương lai"
        if key and DATA[key].numeric:
            v = parse(it.get("value_number", ""))
            if v is None:
                return "thiếu giá trị số"
            if not DATA[key].lo <= v <= DATA[key].hi:
                return f"giá trị {v} ngoài khoảng hợp lý, có thể sai đơn vị ({DATA[key].unit})"
            if DATA[key].freshness == "session" and d and d > self.session:
                return "phiên chưa hoàn tất hoặc ở tương lai"
        return ""

    def freshness(self, text: str) -> str:
        d = as_date(text)
        if d is None:
            return "không rõ ngày"
        age = (self.report_date - d).days
        return "24 giờ" if age <= 1 else "72 giờ" if age <= 3 else "dữ liệu nền"

    def refresh_support(self, e: dict[str, Any]) -> None:
        if e["value_number"] is None:
            s = self.sources[e["source_id"]]
            e["support"] = "text" if s["text"] or s["cited"] else "url_only"
        else:
            e["support"] = "number_found" if supported(e["value_number"], self._source_numbers(e["source_id"])) else "not_found"

    def verify_pages(self, fetch: Callable[[str], str], limit: int = 40) -> dict[str, int]:
        """Tự mở trang nguồn của số liệu bắt buộc chưa đối chiếu được, độc lập với mô hình."""
        todo = {e["source_id"] for e in self.evidence if e["data_key"] and DATA[e["data_key"]].numeric and e["support"] == "not_found"}
        stats = {"opened": 0, "failed": 0}
        for sid in sorted(todo)[:limit]:
            s = self.sources[sid]
            if s["check"]:
                continue
            try:
                text = fetch(s["url"])
                s["check"] = "opened"
                stats["opened"] += 1
                self.set_text(sid, (s["text"] + "\n" + text)[:400_000])
            except (sp.BlockedURL, ValueError) as err:
                s["check"] = f"không mở được: {err}"
                stats["failed"] += 1
        for e in self.evidence:
            self.refresh_support(e)
        return stats

    # --- thiếu dữ liệu ---
    def add_missing(self, module: str, items: list[dict[str, Any]], round_no: int = 0) -> None:
        with self._lock:
            for it in items:
                key = it.get("data_key", "")
                if key not in DATA:
                    continue
                rec = self.missing.setdefault(key, {"data_key": key, "label": DATA[key].label, "module": module, "attempts": [], "reason": "", "impact": ""})
                for a in it.get("attempts", []):
                    if a.get("direction") in DIRECTIONS and a.get("method", "").strip() and a.get("result", "").strip():
                        rec["attempts"].append({**a, "round": round_no})
                rec["reason"] = it.get("reason") or rec["reason"]
                rec["impact"] = it.get("impact") or rec["impact"]

    def proven_missing(self, key: str) -> bool:
        """Đủ ba hướng A, B, C và ba phương pháp khác nhau."""
        a = self.missing.get(key, {}).get("attempts", [])
        return {x["direction"] for x in a} == set(DIRECTIONS) and len({x["method"].strip().casefold() for x in a}) >= 3

    # --- chọn giá trị và xung đột ---
    def settle_session(self) -> date:
        """Ngày nghỉ chưa khai báo: nếu cả ba mã chỉ có dữ liệu ở cùng một phiên sớm hơn thì dùng phiên đó."""
        seen = {k: {as_date(e["event_date"]) for e in self.evidence if e["data_key"] == k} for k in ("vn_index", "acb_close", "hpg_close")}
        if all(seen.values()) and not any(self.session in v for v in seen.values()):
            common = set.intersection(*seen.values()) - {None}
            if common and (self.session - max(common)) <= timedelta(days=10):
                self.session = max(common)
        return self.session

    def candidates(self, key: str) -> list[dict[str, Any]]:
        k, out = DATA[key], []
        for e in self.evidence:
            if e["data_key"] != key or e["support"] == "not_found":
                continue
            d = as_date(e["event_date"])
            if k.freshness == "session" and d != self.session:
                continue
            if k.freshness == "days4" and (d is None or not 0 <= (self.report_date - d).days <= 4):
                continue
            if k.freshness == "news" and (d is None or (self.report_date - d).days > 3):
                continue
            out.append(e)
        return out

    def resolve(self) -> None:
        """Cùng khóa, cùng ngày mà lệch: chọn theo đa số nguồn độc lập; không có đa số thì giữ cả hai."""
        old = {c["group"]: c for c in self.conflicts}
        self.conflicts = []
        for e in self.evidence:
            e["conflict_group"] = None
        for key, k in DATA.items():
            if not k.numeric:
                continue
            cand = self.candidates(key)
            if not cand:
                continue
            if k.freshness == "days4":  # giá biến động trong ngày: chỉ so trong cùng ngày mới nhất
                last = max(as_date(e["event_date"]) for e in cand)
                cand = [e for e in cand if as_date(e["event_date"]) == last]
            tol = 1e-3 if k.freshness == "session" else 0.02 if k.freshness == "days4" else 0.05
            clusters: list[list[dict[str, Any]]] = []
            for e in cand:
                home = next((c for c in clusters if near(c[0]["value_number"], e["value_number"], tol)), None)
                home.append(e) if home else clusters.append([e])
            if len(clusters) < 2:
                continue
            clusters.sort(key=lambda c: -self.independent({e["source_id"] for e in c}))
            a, b = (self.independent({e["source_id"] for e in c}) for c in clusters[:2])
            gid = f"C-{key}"
            for c in clusters:
                for e in c:
                    e["conflict_group"] = gid
            self.conflicts.append(
                {
                    "group": gid,
                    "data_key": key,
                    "label": k.label,
                    "resolved": a >= 2 and a > b,
                    "values": [{"value": c[0]["value_number"], "sources": sorted({e["source_id"] for e in c})} for c in clusters],
                    "explanation": "Chọn giá trị được nhiều nguồn độc lập hơn xác nhận" if a >= 2 and a > b else old.get(gid, {}).get("explanation", ""),
                }
            )

    def best(self, key: str) -> dict[str, Any] | None:
        cand = self.candidates(key)
        conflict = next((c for c in self.conflicts if c["data_key"] == key), None)
        if conflict:
            if not conflict["resolved"]:
                return None
            keep = set(conflict["values"][0]["sources"])
            cand = [e for e in cand if e["source_id"] in keep and e["conflict_group"]]
        if not cand:
            return None
        return min(cand, key=lambda e: (-(as_date(e["event_date"]) or date.min).toordinal(), RANK[e["source_type"]], e["evidence_id"]))

    # --- xuất ---
    def public_sources(self) -> list[dict[str, Any]]:
        return [{k: v for k, v in s.items() if k != "text"} for s in self.sources.values()]

    def dump(self) -> dict[str, Any]:
        return {
            "session": self.session.isoformat(),
            "sources": list(self.sources.values()),
            "evidence": self.evidence,
            "missing": self.missing,
            "conflicts": self.conflicts,
            "rejected": self.rejected,
        }

    def load(self, d: dict[str, Any]) -> None:
        self.session = date.fromisoformat(d["session"])
        self.sources = {s["id"]: s for s in d["sources"]}
        self._by_url = {sp.canonical(s["url"]): s["id"] for s in d["sources"]}
        self.evidence, self.missing = d["evidence"], d["missing"]
        self.conflicts, self.rejected = d["conflicts"], d["rejected"]
