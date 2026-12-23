# Kế hoạch kiểm thử

| Lớp | Tệp | Kiểm điều gì |
|---|---|---|
| Đơn vị | `tests/unit/test_classify.py` | Ngày, độ mới, trạng thái phát hành, tin tài chính, đính chính, trùng tin |
| | `test_textproc.py` | Tách chữ, câu trích, đối chiếu con số, chèn lệnh |
| | `test_net.py` | SSRF, chuyển hướng, giới hạn tải, RSS, robots |
| | `test_providers.py` | Định dạng gọi Anthropic, OpenAI, Gemini, Brave, Tavily, API khoa học (máy chủ giả) |
| | `test_storage.py`, `test_state_and_gates.py` | SQLite, ngân sách, chuyển trạng thái, cổng, chấm điểm |
| | `test_mqtt.py`, `test_homeassistant.py` | Discovery, YAML, mẫu Jinja, lịch |
| Tích hợp | `tests/integration/` | Trọn quy trình với thế giới giả lập: đạt, khắc phục, chưa đạt, hủy, khởi động lại, hết ngân sách |
| | `test_free.py` | Chế độ Miễn phí: công tắc, chặn trả phí, 10 tiêu chí, lọc lời AI, AI lỗi, chạy lại |
| Đầu cuối | `tests/e2e/` | Broker MQTT thật, HTTP thật, mất kết nối, chỉ nhận Ingress, tiến trình thật |
| Nguồn thật | `tools/live_sources.py` | RSS và API khoa học còn hoạt động không |
| Trên thiết bị | Thủ công theo INSTALL | Dựng container, thực thể, lịch, thông báo, dashboard, Ingress |

Đạt khi: mọi kiểm thử qua, ruff không lỗi, bandit không có mức trung bình trở lên, `tools/build_release.py` tự kiểm gói thành công.

Nghiệm thu nội dung thật cần 7 kỳ liên tiếp với khóa API của người dùng.
