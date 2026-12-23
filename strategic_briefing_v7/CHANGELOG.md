# Changelog
## 7.1.0 (23/12/2026)
- Phát hành qua kho GitHub.
- `handoff.md` không còn kèm trong image: chép vào thư mục cấu hình của app. Trang Tổng quan báo nếu thiếu.
- MQTT topic gốc đổi thành `strategic_briefing_v7`: cập nhật cả package YAML.
## 7.0.1 (23/12/2026)
- `run.sh` chạy qua `with-contenv`: bản 7.0.0 mất `SUPERVISOR_TOKEN` nên không nối được MQTT.
## 7.0.0 (23/12/2026)
- Bản đầu. Trước khi phát hành đã sửa: cổng số liệu báo nhầm cụm "tầm nhìn 100 năm"; mức dùng token bị đếm thiếu khi thử lại; trang Cấu hình có thể âm thầm đổi nhà cung cấp khi đang chạy mock.
