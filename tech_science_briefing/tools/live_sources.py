"""Thử nguồn tin thật, không cần khóa và không gọi mô hình AI: RSS, API khoa học, mở trang gốc.

Dùng: python tools/live_sources.py THƯ_MỤC_TẠM [R01 R04 ...]
"""

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "addon"))

from app.budget import Budget  # noqa: E402
from app.config import Settings  # noqa: E402
from app.database import Database, utcnow  # noqa: E402
from app.evidence.store import EvidenceStore  # noqa: E402
from app.providers.factory import build_providers  # noqa: E402
from app.research.catalog import GROUPS  # noqa: E402
from app.research.pipeline import Researcher  # noqa: E402


async def main(folder: Path) -> None:
    s = Settings(data_dir=folder, source_fetch_timeout_seconds=15, provider_retry_count=1)
    db = Database(s.db_path)
    rid = db.insert("runs", trigger_type="live", report_date=utcnow()[:10], started_at=utcnow(),
                    status="researching", phase="RESEARCH_R01", active=1, dry_run=0,
                    prompt_version="live", software_version="live")
    pv = build_providers(s)
    store, budget = EvidenceStore(db, rid, s.cache_dir), Budget(db, rid, s)
    r = Researcher(store, budget, pv, s, lambda: None)
    await asyncio.gather(*(r.research(g) for g in sys.argv[2:] or GROUPS))
    await pv.close()
    print("TRA CỨU")
    for q in db.all("SELECT kind, status, COUNT(*) n, SUM(result_count) k FROM queries GROUP BY 1,2"):
        print(" ", *q)
    for q in db.all("SELECT group_id, kind, query_text, error_code FROM queries WHERE status<>'OK' "
                    "OR result_count=0"):
        print("  không có kết quả:", *q)
    print("ỨNG VIÊN theo nhóm, mục, trạng thái")
    for q in db.all("SELECT group_id, section_id, SUM(status='NEW'), SUM(status='FETCHED'), "
                    "SUM(status='REJECTED'), SUM(status='FETCH_FAILED') FROM candidates GROUP BY 1,2"):
        print("  %s/%s: còn %s, đã mở %s, loại %s, lỗi %s" % tuple(q))
    for q in db.all("SELECT url, reason FROM candidates WHERE status='FETCH_FAILED'"):
        print("  mở lỗi:", *q)
    print("NGUỒN ĐÃ MỞ")
    for q in db.all("SELECT source_type, substr(published_at,1,16), http_status, title FROM sources"):
        print("  %s | %s | %s | %.90s" % tuple(q))


asyncio.run(main(Path(sys.argv[1])))
