# Kiểm thử
Chạy tại `strategic_briefing_v7`: `python -m pytest -q`, `ruff check app tests`, `python -m compileall -q app`.

| Kiểm thử | Kết quả 23/12/2026 |
|---|---|
| ruff, compile | ĐẠT |
| 144 test tự động (7 nhóm: calc 16, gates 30, pipeline 18, ledger_security 34, storage_jobs 26, web_mqtt 8, providers 12) | ĐẠT, provider giả, không gọi mạng |
| Build image, cài, cập nhật 7.0.0 lên 7.0.1 trên HASS | ĐẠT |
| `ha core check` với package | ĐẠT |
| Helper, 5 automation, 9 thực thể MQTT Discovery | ĐẠT |
| Nút Chạy ngay -> automation -> MQTT -> app (mock) | ĐẠT, 28/30, không tính là bản thật |
| Khởi động lại app, lịch sử còn nguyên | ĐẠT |
| Ingress desktop trên HASS; desktop và mobile ở máy phát triển | ĐẠT |
| Gọi API thật, chất lượng bản tin thật, chi phí thật | **LIVE E2E CHƯA CHẠY** (thiếu API key) |
| Lịch 06:08 tự kích hoạt, thông báo lỗi trên HASS | CHƯA CHẠY |
| Khởi động lại HASS Core | CHƯA CHẠY |
| Ingress trên điện thoại thật | CHƯA CHẠY |
