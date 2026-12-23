"""Đóng gói bản phát hành: MANIFEST.json, SHA256SUMS.txt, dist/*.zip rồi tự kiểm tra lại gói.

Dùng: python tools/build_release.py
"""

import hashlib
import json
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).parents[1]
SKIP = {"dist", "__pycache__", ".git", ".ruff_cache", ".pytest_cache"}
GENERATED = {"MANIFEST.json", "SHA256SUMS.txt"}
STAMP = (2026, 1, 1, 0, 0, 0)  # thời gian cố định để gói dựng lại giống hệt


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    version = (ROOT / "VERSION").read_text().strip()
    files = {}
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT)
        if SKIP & set(rel.parts) or p.is_dir() or rel.as_posix() in GENERATED:
            continue
        assert not p.is_symlink(), f"Có liên kết tượng trưng: {rel}"
        data = p.read_bytes()
        assert b"\r\n" not in data, f"Tệp dùng xuống dòng Windows: {rel}"
        files[rel.as_posix()] = data
    manifest = {"name": "tech_science_briefing", "version": version, "files": [
        {"path": k, "size": len(v), "sha256": sha(v)} for k, v in files.items()]}
    files["MANIFEST.json"] = (json.dumps(manifest, indent=1) + "\n").encode()
    files["SHA256SUMS.txt"] = "".join(f"{sha(v)}  {k}\n" for k, v in files.items()).encode()
    for name in GENERATED:
        (ROOT / name).write_bytes(files[name])

    top = f"tech_science_briefing-{version}"
    target = ROOT / "dist" / f"{top}.zip"
    target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in sorted(files.items()):
            info = zipfile.ZipInfo(f"{top}/{k}", STAMP)
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o100644 << 16
            z.writestr(info, v)

    with zipfile.ZipFile(target) as z:
        names = z.namelist()
        assert len(names) == len(set(names)) == len(files), "Có tệp trùng tên"
        for i in z.infolist():
            path = PurePosixPath(i.filename)
            assert not path.is_absolute(), i.filename
            assert ".." not in path.parts, i.filename
            assert (i.external_attr >> 28) == 0o10, i.filename  # tệp thường, không phải liên kết
            assert sha(z.read(i)) == sha(files[i.filename.split("/", 1)[1]]), i.filename
    digest = sha(target.read_bytes())
    target.with_suffix(".zip.sha256").write_text(f"{digest}  {target.name}\n", newline="\n")
    print(f"{target.name}: {len(names)} tệp, {target.stat().st_size} byte\nSHA-256 {digest}")


main()
