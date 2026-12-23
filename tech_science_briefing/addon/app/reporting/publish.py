"""Ghi báo cáo nguyên tử: tệp tạm, fsync, đổi tên; con trỏ latest cập nhật sau cùng."""

from __future__ import annotations

import hashlib
import json
import os
import zipfile
from pathlib import Path
from typing import Any

from ..database import Database, utcnow
from .render import to_html_document, to_markdown

CSS_PATH = Path(__file__).parent.parent / "static" / "style.css"


def atomic_write(path: Path, data: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_files(reports_dir: Path, run_id: int, model: dict[str, Any]) -> dict[str, Path]:
    day = model["report_date"]
    base = reports_dir / day[:4] / f"{day}_run{run_id}"
    paths = {ext: base.with_name(f"{base.name}.{ext}") for ext in ("md", "html", "json")}
    atomic_write(paths["md"], to_markdown(model))
    atomic_write(paths["html"], to_html_document(model, CSS_PATH.read_text(encoding="utf-8")))
    atomic_write(paths["json"], json.dumps(model, ensure_ascii=False, indent=1))
    return paths


def register(db: Database, reports_dir: Path, run_id: int, model: dict[str, Any],
             paths: dict[str, Path], approved: bool) -> None:
    digest = hashlib.sha256(paths["md"].read_bytes()).hexdigest()
    rel = {k: v.relative_to(reports_dir).as_posix() for k, v in paths.items()}
    db.run("INSERT OR REPLACE INTO reports (run_id, report_date, title, status, markdown_path, "
           "html_path, json_path, content_hash, published_at) VALUES (?,?,?,?,?,?,?,?,?)",
           run_id, model["report_date"], model["title"], "APPROVED" if approved else "LIMITED",
           rel["md"], rel["html"], rel["json"], digest, utcnow())


def update_latest(reports_dir: Path, run_id: int, model: dict[str, Any],
                  paths: dict[str, Path]) -> None:
    atomic_write(reports_dir / "latest.json", json.dumps(
        {"run_id": run_id, "report_date": model["report_date"], "status": model["status"],
         "dry_run": model["dry_run"],
         **{k: v.relative_to(reports_dir).as_posix() for k, v in paths.items()}},
        ensure_ascii=False))


def export_zip(db: Database, reports_dir: Path, run_id: int, target: Path) -> Path | None:
    """Gói báo cáo, bằng chứng và nhật ký của một lần chạy."""
    report = db.one("SELECT * FROM reports WHERE run_id=?", run_id)
    if report is None:
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    tables = ("queries", "candidates", "evidence", "coverage", "claims", "validation_results",
              "scores", "usage", "audit_log")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for key in ("markdown_path", "html_path", "json_path"):
            z.write(reports_dir / report[key], Path(report[key]).name)
        for t in tables:
            rows = [dict(r) for r in db.all(
                f"SELECT * FROM {t} WHERE run_id=?", run_id)]  # nosec B608
            z.writestr(f"data/{t}.json", json.dumps(rows, ensure_ascii=False, indent=1))
        rows = [dict(r) for r in db.all(
            "SELECT * FROM sources WHERE id IN (SELECT source_id FROM evidence WHERE run_id=?)",
            run_id)]
        z.writestr("data/sources.json", json.dumps(rows, ensure_ascii=False, indent=1))
    return target
