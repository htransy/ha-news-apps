from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.config import Config
from app.job_manager import JobManager
from app.orchestrator import Orchestrator
from app.providers.mock_provider import MockProvider
from app.storage import Storage

ROOT = Path(__file__).parent.parent
SPEC = ROOT / "tests" / "fixtures" / "spec_sample.md"
TZ = ZoneInfo("Asia/Bangkok")


class FakeReal(MockProvider):
    """Như mock nhưng không mang cờ kiểm thử, để kiểm tra luồng latest_success."""

    name = "fake"


def no_net(url):
    raise AssertionError(f"test không được gọi mạng: {url}")


@pytest.fixture
def cfg(tmp_path):
    return Config(mode="paid", provider="mock", data_dir=tmp_path / "data", spec_path=tmp_path / "cfg" / "handoff.md", seed_spec_path=SPEC)


@pytest.fixture
def db(cfg):
    s = Storage(cfg.data_dir)
    yield s
    s.close()


@pytest.fixture
def env(cfg, db):
    """Trả về (jobs, providers, run): chạy đồng bộ một lệnh."""
    made = []
    box = {"scenario": "ok", "cls": FakeReal, "events": []}

    def factory(c, meter):
        p = box["cls"](c, meter)
        p.scenario = box["scenario"]
        made.append(p)
        return p

    # Sáng hôm nay 06:08 để ngày báo cáo trùng ngày của hàng đợi.
    now = lambda: datetime.now(TZ).replace(hour=6, minute=8, second=0)  # noqa: E731
    jobs = JobManager(cfg, db, Orchestrator(cfg, db, factory, no_net, now), on_finish=box["events"].append, backoff_s=0.01)

    def run(action="run", cid=None, **kw):
        res = jobs.submit({"action": action, "command_id": cid or f"t-{len(db.runs())}-{len(made)}", **kw})
        if not res["accepted"]:
            return res
        return jobs.execute(db.run(res["run_id"]))

    return jobs, made, run, box
