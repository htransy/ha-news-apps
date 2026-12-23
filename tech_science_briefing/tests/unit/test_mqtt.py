import json

from app.mqtt import discovery
from app.mqtt.bridge import MqttBridge, MqttConfig
from helpers import controller, run, settings


def test_discovery_is_isolated():
    msgs = discovery.discovery_messages()
    assert len(msgs) == 14
    ids = [m["unique_id"] for m in msgs.values()]
    assert len(set(ids)) == len(ids)
    for topic, m in msgs.items():
        assert m["unique_id"].startswith("tech_science_briefing_")
        assert m["default_entity_id"].split(".")[1] == m["unique_id"]
        assert topic.startswith("homeassistant/")
        for k, v in m.items():
            if k.endswith("_topic"):
                assert v.startswith("tech_science_briefing/")


def test_state_payload_has_no_secret_or_report_text(tmp_path):
    ctl, _ = controller(tmp_path)
    run(ctl)
    body = json.dumps(discovery.state_messages(ctl.snapshot(), ctl.history()), ensure_ascii=False)
    assert "sk-test-secret" not in body
    assert "Dữ liệu giả lập" not in body
    assert len(body) < 6000
    state = json.loads(body)[discovery.STATE]
    assert (state["status"], state["approved"], state["coverage"]) == ("approved", True, 100)
    assert state["last_error"] == "Không có"


def test_commands(tmp_path, monkeypatch):
    ctl, _ = controller(tmp_path)
    started = []
    monkeypatch.setattr(ctl, "start", started.append)
    b = MqttBridge(ctl, MqttConfig("127.0.0.1"))
    b.handle(discovery.CMD["run"], "PRESS", False)
    b.handle(discovery.CMD["run"], "SCHEDULED", False)
    b.handle(discovery.CMD["retry"], "PRESS", False)
    b.handle(discovery.CMD["run"], "PRESS", True)  # lệnh retained bị bỏ qua
    assert started == ["manual", "scheduled", "retry"]
    b.handle(discovery.SCHEDULE_SET, "06:15:00", True)
    assert ctl.next_run().endswith("06:15:00+07:00")
    b.handle(discovery.SCHEDULE_SET, "99:99", False)  # sai định dạng: giữ giá trị cũ
    assert ctl.next_run().endswith("06:15:00+07:00")
    b.handle(discovery.ENABLED_SET, "OFF", False)
    assert not ctl.enabled
    assert ctl.next_run() is None


def test_password_not_in_repr():
    assert "bí mật" not in repr(MqttConfig("h", password="bí mật"))


def test_dry_run_is_never_reported_as_approved(tmp_path):
    ctl, _ = controller(tmp_path, dry_run=True)
    assert settings(tmp_path, dry_run=True).dry_run
    assert run(ctl)["status"] == "approved"
    assert ctl.snapshot()["approved"] is False
