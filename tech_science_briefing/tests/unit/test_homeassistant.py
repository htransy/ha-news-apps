"""Kiểm tra tĩnh khai báo app, package, dashboard: tên riêng, thực thể có thật, mẫu chạy được."""

import re
from pathlib import Path

import pytest
import yaml
from app.config import Settings
from app.mqtt import discovery
from app.providers.mock import MockFreeAI
from app.version import SOFTWARE_VERSION
from helpers import controller, run
from jinja2 import Environment

ROOT = Path(__file__).parents[2]
NS = "tech_science_briefing"
PACKAGE = ROOT / f"homeassistant/packages/{NS}.yaml"
DASHBOARD = ROOT / f"homeassistant/dashboards/{NS}.yaml"


def load(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def provided():
    ids = {m["default_entity_id"] for m in discovery.discovery_messages().values()}
    pkg = load(PACKAGE)
    for domain in ("input_boolean", "input_datetime", "input_text"):
        ids |= {f"{domain}.{k}" for k in pkg[domain]}
    return ids


def test_config_matches_code():
    cfg = load(ROOT / "addon/config.yaml")
    assert cfg["version"] == SOFTWARE_VERSION == (ROOT / "VERSION").read_text().strip()
    assert cfg["slug"] == NS
    assert set(cfg["options"]) <= set(cfg["schema"]) <= set(Settings.__dataclass_fields__)
    for k, v in cfg["options"].items():
        assert k == "dry_run" or getattr(Settings(), k) == v, k
    assert all(cfg["schema"][k] == "password?" for k in cfg["schema"] if k.endswith("_key"))
    for lang in ("vi", "en"):
        assert set(load(ROOT / f"addon/translations/{lang}.yaml")["configuration"]) == set(cfg["schema"])
    assert not {"ports", "host_network", "privileged", "full_access", "map"} & set(cfg)


def test_everything_is_namespaced():
    pkg = load(PACKAGE)
    for domain in ("input_boolean", "input_datetime", "input_text"):
        assert all(k.startswith(NS) for k in pkg[domain])
    assert all(a["id"].startswith(NS) for a in pkg["automation"])
    text = PACKAGE.read_text(encoding="utf-8")
    assert all(t.startswith(NS + "/") for t in re.findall(r"topic: (\S+)", text))


@pytest.mark.parametrize("path", [PACKAGE, DASHBOARD])
def test_referenced_entities_exist(path):
    text = re.sub(r"#.*", "", path.read_text(encoding="utf-8"))
    found = set(re.findall(rf"\b(?:sensor|binary_sensor|button|switch|select|input_\w+)\.{NS}\w*", text))
    assert found
    assert found <= provided()
    others = set(re.findall(r"entity(?:_id)?: ([a-z_]+\.\w+)", text))
    assert all(f".{NS}" in e for e in others)


@pytest.mark.parametrize("path", [PACKAGE, DASHBOARD])
def test_no_private_data(path):
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b|https?://|token|password|telegram", text, re.I)


def test_dashboard_uses_builtin_cards_only():
    def cards(node):
        if isinstance(node, dict):
            if "type" in node:
                yield node["type"]
            node = [v for k, v in node.items() if k != "features"]
        if isinstance(node, list):
            for x in node:
                yield from cards(x)
    assert set(cards(load(DASHBOARD))) <= {"sections", "grid", "heading", "tile", "markdown", "button",
                                           "entities", "history-graph"}


@pytest.mark.parametrize("mode", ["paid", "free"])
def test_dashboard_markdown_renders(tmp_path, mode):
    """Dựng thẻ bằng trạng thái MQTT thật của một lần chạy, như Home Assistant sẽ làm."""
    ctl, _ = controller(tmp_path, mode=mode, ai=MockFreeAI())
    ctl.set_ai(["ai_task.gia_lap"])
    run(ctl)
    msg = discovery.state_messages(ctl.snapshot(), ctl.history())
    st = msg[discovery.STATE]
    attrs = {"status": st, "coverage": msg[discovery.COVERAGE], "last_score": st["criteria"],
             "last_run": msg[discovery.HISTORY]}
    st = {**st, "mode": st["mode_name"]}
    keys = {"last_score": "score"}

    def key(e):
        return e.split(".")[1].removeprefix(NS + "_")
    env = Environment(trim_blocks=False, autoescape=False)
    env.globals.update(states=lambda e: str(st[keys.get(key(e), key(e))]),
                       state_attr=lambda e, a: attrs[key(e)].get(a))
    texts = [c["content"] for s in load(DASHBOARD)["views"][0]["sections"] for c in s["cards"]
             if c["type"] == "markdown"]
    out = [env.from_string(t).render() for t in texts]
    joined = "\n".join(out)
    assert "Chưa có" not in joined
    assert "(/app/local_tech_science_briefing)" in joined
    r07 = r"1/1" if mode == "paid" else r"[1-9]\d* tin"
    assert re.search(rf"\| R07 \| Y học, sinh học, công nghệ sinh học \| {r07} \|", joined)
    assert joined.count("| Đạt |") >= 5
    for table in re.findall(r"(?:^\|.*\n?)+", joined, re.M):
        rows = table.strip().split("\n")
        assert len(rows) >= 3  # bảng không bị dòng trống cắt đôi
        assert len({r.count("|") for r in rows}) == 1


def test_panel_path(monkeypatch):
    for host, want in (("local-tech-science-briefing", "/app/local_tech_science_briefing"),
                       ("a1b2c3d4-tech-science-briefing", "/app/a1b2c3d4_tech_science_briefing"),
                       ("evil/../x", "/app/local_tech_science_briefing")):
        monkeypatch.setenv("HOSTNAME", host)
        assert discovery.panel_path() == want


def test_notification_waits_for_the_other_sensors():
    """Lỗi từng gặp trên máy thật: đọc điểm ngay khi trạng thái đổi thì ra điểm của lần trước."""
    notify = next(a for a in load(PACKAGE)["automation"] if a["id"] == f"{NS}_notify")
    assert "delay" in notify["actions"][0]
