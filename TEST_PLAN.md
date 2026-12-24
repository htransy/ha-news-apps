# Kiểm thử
Chạy tại `strategic_briefing_v7`: `python -m pytest -q`, `ruff check app tests`, `python -m compileall -q app`.

| Kiểm thử | Kết quả 23/12/2026 |
|---|---|
| ruff, compile | ĐẠT |
| 169 test tự động, trong đó 25 test chế độ Miễn phí | ĐẠT, provider giả, không gọi mạng |
| Build image, cài, cập nhật 7.0.0 lên 7.0.1 trên HASS | ĐẠT |
| `ha core check` với package | ĐẠT |
| Helper, 5 automation, 9 thực thể MQTT Discovery | ĐẠT |
| Nút Chạy ngay -> automation -> MQTT -> app (mock) | ĐẠT, 28/30, không tính là bản thật |
| Khởi động lại app, lịch sử còn nguyên | ĐẠT |
| Ingress desktop trên HASS; desktop và mobile ở máy phát triển | ĐẠT |
| Miễn phí 7.2.0, tin và số liệu thật, không AI, ở máy phát triển | ĐẠT 9/10, 38 tin, 9/9 chỉ số, 5 giây |
| Miễn phí 7.2.0 trên HASS, tóm tắt bằng AI Task thật | CHƯA CHẠY |
| Có phí: gọi API thật, chất lượng bản tin thật, chi phí thật | **LIVE E2E CHƯA CHẠY** (thiếu API key) |
| Lịch 06:08 tự kích hoạt trên HASS (7.3.0, 24/12/2026) | ĐẠT |
| Thông báo lỗi trên HASS | CHƯA CHẠY |
| Khởi động lại HASS Core | CHƯA CHẠY |
| Ingress trên điện thoại thật | CHƯA CHẠY |
