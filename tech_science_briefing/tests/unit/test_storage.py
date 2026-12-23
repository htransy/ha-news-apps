import json
import shutil
import sqlite3

import pytest
from app.config import RedactFilter, load_settings
from app.database import MIGRATIONS_DIR, Database, MigrationError
from app.reporting import publish
from helpers import controller, settings


def test_migration_is_idempotent(tmp_path):
    p = tmp_path / "a.sqlite"
    db = Database(p)
    v = db.schema_version
    db.set_state("k", "1")
    db.close()
    db = Database(p)
    assert db.schema_version == v >= 1
    assert db.get_state("k") == "1"
    assert db.value("PRAGMA journal_mode") == "wal"
    assert db.value("PRAGMA foreign_keys") == 1


LATEST = int(sorted(MIGRATIONS_DIR.glob("[0-9]*.sql"))[-1].name[:3])


def _folder(tmp_path, sql):
    folder = tmp_path / "m"
    shutil.copytree(MIGRATIONS_DIR, folder)
    (folder / f"{LATEST + 1:03}_next.sql").write_text(sql, encoding="utf-8")
    return folder


def test_upgrade_makes_backup(tmp_path):
    p = tmp_path / "a.sqlite"
    db = Database(p)
    db.set_state("k", "cũ")
    db.close()
    db = Database(p, _folder(tmp_path, "CREATE TABLE extra (id INTEGER);"))
    assert db.schema_version == LATEST + 1
    old = sqlite3.connect(tmp_path / f"a.sqlite.v{LATEST}.bak")
    assert old.execute("SELECT value FROM settings_state").fetchone()[0] == "cũ"
    old.close()


def test_upgrade_from_1_0_0_keeps_runs_as_paid(tmp_path):
    folder = tmp_path / "v1"
    folder.mkdir()
    shutil.copy(MIGRATIONS_DIR / "001_init.sql", folder)
    db = Database(tmp_path / "a.sqlite", folder)
    db.insert("runs", trigger_type="manual", report_date="2026-12-22", started_at="2026-12-22T00:00:00+00:00",
              status="approved", phase="PUBLISH_APPROVED", dry_run=1, prompt_version="x", software_version="1.0.0")
    db.close()
    db = Database(tmp_path / "a.sqlite")
    assert db.one("SELECT mode, status FROM runs")["mode"] == "paid"
    assert (tmp_path / "a.sqlite.v1.bak").exists()
    db.close()


def test_failed_migration_rolls_back(tmp_path):
    p = tmp_path / "a.sqlite"
    db = Database(p)
    db.set_state("k", "giữ")
    db.close()
    with pytest.raises(MigrationError):
        Database(p, _folder(tmp_path, "CREATE TABLE extra (id INTEGER); INSERT INTO nope VALUES (1);"))
    db = Database(p)  # bản cũ vẫn chạy được, dữ liệu còn nguyên
    assert db.schema_version == LATEST
    assert db.get_state("k") == "giữ"
    assert not db.value("SELECT COUNT(*) FROM sqlite_master WHERE name='extra'")


def test_newer_database_is_refused(tmp_path):
    db = Database(tmp_path / "a.sqlite")
    db.conn.execute("PRAGMA user_version = 99")
    db.close()
    with pytest.raises(MigrationError):
        Database(tmp_path / "a.sqlite")


def test_audit_log_is_append_only(tmp_path):
    db = Database(tmp_path / "a.sqlite")
    db.audit(None, "IDLE", "X", "m")
    for sql in ("UPDATE audit_log SET message='y'", "DELETE FROM audit_log"):
        with pytest.raises(sqlite3.DatabaseError):
            db.conn.execute(sql)


def test_atomic_write_keeps_old_file_on_error(tmp_path, monkeypatch):
    f = tmp_path / "latest.json"
    publish.atomic_write(f, "cũ")

    def boom(*_a):
        raise OSError("mất điện")
    monkeypatch.setattr(publish.os, "replace", boom)
    with pytest.raises(OSError, match="mất điện"):
        publish.atomic_write(f, "mới")
    assert f.read_text(encoding="utf-8") == "cũ"
    assert list(tmp_path.iterdir()) == [f]


def test_only_one_active_run(tmp_path):
    ctl, _ = controller(tmp_path)
    cols = {"trigger_type": "manual", "report_date": "2026-12-23", "started_at": "2026-12-23T00:00:00+00:00",
            "status": "precheck", "phase": "INIT", "active": 1, "dry_run": 0, "prompt_version": "x",
            "software_version": "x"}
    ctl.db.insert("runs", **cols)
    with pytest.raises(sqlite3.IntegrityError):
        ctl.db.insert("runs", **cols)


def test_options_and_redaction(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("TSB_DATA_DIR", str(tmp_path))
    (tmp_path / "options.json").write_text(json.dumps(
        {"llm_provider": "openai", "llm_api_key": "sk-very-secret", "llm_model": "m",
         "unknown_key": 1, "search_api_key": None}), encoding="utf-8")
    s = load_settings()
    assert s.problems() == []
    assert "sk-very-secret" not in repr(s)
    import logging
    rec = logging.LogRecord("x", 20, "f", 1, "gửi %s", ("sk-very-secret",), None)
    RedactFilter(s.secrets).filter(rec)
    assert rec.getMessage() == "gửi ***"


def test_missing_configuration_is_explained(tmp_path):
    assert settings(tmp_path, llm_provider="none").problems()
    assert settings(tmp_path, llm_model="").problems()
    assert settings(tmp_path, search_provider="brave").problems()
    assert not settings(tmp_path, llm_provider="none", dry_run=True).problems()
