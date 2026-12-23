"""Kho bằng chứng: truy vấn, nguồn, ứng viên, bằng chứng và so trùng 15 ngày."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ..database import Database, utcnow
from ..providers.base import Hit
from ..research import classify
from ..research.catalog import PRIMARY_TYPES
from ..research.textproc import canonical_url, same_story, similarity

CACHE_CHARS = 12000
DUPLICATE_SIMILARITY = 0.6


class EvidenceStore:
    def __init__(self, db: Database, run_id: int, cache_dir: Path, context_days: int = 15):
        self.db, self.run_id, self.cache_dir = db, run_id, cache_dir
        cache_dir.mkdir(parents=True, exist_ok=True)
        run = db.one("SELECT started_at, dry_run, mode, report_date FROM runs WHERE id=?", run_id)
        assert run is not None
        self.now = datetime.fromisoformat(run["started_at"])
        since = (self.now - timedelta(days=context_days)).isoformat(timespec="seconds")
        # Chỉ so với bằng chứng trong báo cáo thật của cửa sổ. Chạy thử dùng dữ liệu cố định nên
        # luôn trùng với chính nó; không so để kết quả chạy thử lặp lại được.
        self.recent = [] if run["dry_run"] else db.all(
            "SELECT DISTINCT e.claim, e.entity_name, s.canonical_url FROM evidence e "
            "JOIN sources s ON s.id=e.source_id JOIN runs r ON r.id=e.run_id "
            "JOIN reports p ON p.run_id=r.id "
            "WHERE r.id<>? AND r.dry_run=0 AND r.started_at>=? AND r.mode=? "
            # Bản Miễn phí chạy lại trong ngày là làm mới bản của ngày đó, không phải kỳ mới.
            "AND (r.mode='paid' OR r.report_date<>?)", run_id, since, run["mode"], run["report_date"])
        self._recent_urls = {r["canonical_url"] for r in self.recent}

    # -- Truy vấn --------------------------------------------------------------
    def start_query(self, group: str, sections: tuple[int, ...], kind: str, text: str,
                    provider: str, rnd: int) -> int:
        return self.db.insert(
            "queries", run_id=self.run_id, group_id=group, section_id=sections[0],
            section_ids="," + ",".join(map(str, sections)) + ",", kind=kind, query_text=text,
            provider=provider, started_at=utcnow(), status="RUNNING", remediation_round=rnd)

    def finish_query(self, qid: int, status: str, count: int = 0, error: str | None = None,
                     provider: str | None = None) -> None:
        self.db.run("UPDATE queries SET finished_at=?, status=?, result_count=?, error_code=?, "
                    "provider=COALESCE(?, provider) WHERE id=?",
                    utcnow(), status, count, error, provider, qid)

    def query_done(self, kind: str, text: str) -> bool:
        """Đã chạy thành công trong lần này (dùng để tiếp tục sau khi khởi động lại)."""
        return bool(self.db.value(
            "SELECT 1 FROM queries WHERE run_id=? AND kind=? AND query_text=? AND status='OK'",
            self.run_id, kind, text))

    # -- Ứng viên ----------------------------------------------------------------
    def add_candidate(self, group: str, section: int, qid: int, hit: Hit) -> bool:
        """Lưu kết quả và loại ngay các trường hợp loại được bằng quy tắc. True nếu còn dùng."""
        canon = canonical_url(hit.url)
        published = classify.parse_date(hit.published)
        kind = classify.source_type(hit.url, hit.title, hit.source_type)
        fresh = classify.freshness(published, self.now)
        reason = None
        if fresh == "BACKGROUND":
            reason = f"Cũ hơn 3 ngày (đăng {str(published)[:10]})"
        elif fresh == "FUTURE":
            reason = f"Ngày đăng ở tương lai ({str(published)[:10]})"
        elif classify.finance_terms(hit.title):
            reason = "Nội dung tài chính ngoài phạm vi"
        elif classify.is_correction(hit.title):
            reason = "Thông báo đính chính, không phải kết quả mới"
        elif canon in self._recent_urls:
            reason = "Đã đưa trong 15 ngày gần nhất"
        try:
            self.db.insert(
                "candidates", run_id=self.run_id, group_id=group, section_id=section,
                query_id=qid, canonical_url=canon, url=hit.url, title=hit.title[:400],
                snippet=hit.snippet[:4000], published_at=published, publisher=hit.publisher,
                source_type=kind, status="REJECTED" if reason else "NEW", reason=reason,
                priority=self._priority(kind, fresh, hit))
        except sqlite3.IntegrityError:
            return False  # trùng URL trong cùng lần chạy
        return reason is None

    @staticmethod
    def _priority(kind: str, fresh: str, hit: Hit) -> float:
        score = {"PEER_REVIEWED": 4, "OFFICIAL": 4, "CERTIFICATION": 4, "PRESS": 3,
                 "PREPRINT": 2.5, "INDUSTRY": 2, "AGGREGATOR": 1.5}.get(kind, 0.5)
        score += {"H24": 2, "D3": 1}.get(fresh, 0)
        return score + (1 if hit.full_text else 0) + min(len(hit.snippet), 600) / 1200

    def set_candidate(self, cid: int, status: str, reason: str | None = None,
                      source_id: int | None = None) -> None:
        self.db.run("UPDATE candidates SET status=?, reason=COALESCE(?, reason), "
                    "source_id=COALESCE(?, source_id) WHERE id=?", status, reason, source_id, cid)

    # -- Nguồn -------------------------------------------------------------------
    def save_source(self, *, url: str, title: str, publisher: str, kind: str,
                    published: str | None, text: str, http_status: int) -> int:
        """Lưu siêu dữ liệu. Văn bản chỉ vào cache ngắn hạn, không vào CSDL."""
        digest = hashlib.sha256(text.encode()).hexdigest()
        (self.cache_dir / f"{digest}.txt").write_text(text[:CACHE_CHARS], encoding="utf-8")
        canon = canonical_url(url)
        lang = "vi" if classify.is_vietnamese(text[:2000]) else "en"
        values = (url, title[:400], publisher, kind, published, utcnow(), digest, http_status,
                  lang, int(kind in PRIMARY_TYPES), int(kind == "PEER_REVIEWED"),
                  int(kind in ("OFFICIAL", "CERTIFICATION")))
        self.db.run(
            "INSERT INTO sources (url, title, publisher, source_type, published_at, fetched_at, "
            "content_hash, http_status, language, is_primary, is_peer_reviewed, is_official, "
            "canonical_url) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(canonical_url) DO "
            "UPDATE SET url=excluded.url, title=excluded.title, publisher=excluded.publisher, "
            "source_type=excluded.source_type, published_at=excluded.published_at, "
            "fetched_at=excluded.fetched_at, content_hash=excluded.content_hash, "
            "http_status=excluded.http_status, language=excluded.language, "
            "is_primary=excluded.is_primary, is_peer_reviewed=excluded.is_peer_reviewed, "
            "is_official=excluded.is_official", *values, canon)
        return self.db.value("SELECT id FROM sources WHERE canonical_url=?", canon)

    def source_text(self, content_hash: str) -> str:
        path = self.cache_dir / f"{content_hash}.txt"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    # -- Bằng chứng --------------------------------------------------------------
    def is_duplicate(self, claim: str, entity: str, canon: str) -> bool:
        return canon in self._recent_urls or any(
            similarity(f"{entity} {claim}", f"{r['entity_name']} {r['claim']}")
            >= DUPLICATE_SIMILARITY for r in self.recent)

    def is_repeat(self, title: str, canon: str) -> bool:
        """Tin đã đưa ở kỳ trước, so bằng tiêu đề gốc (bản Miễn phí)."""
        return canon in self._recent_urls or any(
            same_story(title, r["claim"], versions=True) for r in self.recent)

    def evidence(self, section: int | None = None) -> list[dict[str, Any]]:
        sql = ("SELECT e.*, s.url, s.title, s.publisher, s.source_type, s.published_at, "
               "s.is_primary, s.http_status, s.fetched_at FROM evidence e "
               "JOIN sources s ON s.id=e.source_id WHERE e.run_id=?")
        args: list[Any] = [self.run_id]
        if section is not None:
            sql, args = sql + " AND e.section_id=?", [*args, section]
        rows = []
        for r in self.db.all(sql + " ORDER BY e.confidence DESC, e.id", *args):
            d = dict(r)
            d["ref"] = f"E{d['id']}"
            d["quantitative"] = json.loads(d.pop("quantitative_result_json"))
            d["details"] = json.loads(d.pop("details_json"))
            rows.append(d)
        return rows


def support_text(ev: dict[str, Any]) -> str:
    """Toàn bộ nội dung đã kiểm chứng của một bằng chứng, dùng để đối chiếu số liệu trong bài."""
    quant = " ".join(f"{q['label']} {q['value']} {q['unit']}" for q in ev["quantitative"])
    keys = ("entity_name", "claim", "quote", "method_summary", "sample_size", "control_summary",
            "limitations", "novelty", "application_value", "event_date", "title", "published_at")
    return " ".join([quant, *(str(ev.get(k) or "") for k in keys),
                     *(str(v) for v in ev["details"].values())])


def clean_cache(cache_dir: Path, days: int, max_mb: int = 200) -> int:
    """Chỉ dọn cache văn bản nguồn. Không đụng tới báo cáo hay bằng chứng."""
    if not cache_dir.exists():
        return 0
    limit = datetime.now(UTC).timestamp() - days * 86400
    files = sorted(cache_dir.glob("*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
    total, removed = 0, 0
    for f in files:
        st = f.stat()
        total += st.st_size
        if st.st_mtime < limit or total > max_mb * 1_000_000:
            f.unlink()
            removed += 1
    return removed
