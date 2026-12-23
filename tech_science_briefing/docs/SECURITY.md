# Bảo mật

## Quyền của app

Xin dịch vụ MQTT và, từ bản 1.1.0, quyền gọi Home Assistant API (`homeassistant_api`). Mã chỉ dùng hai lệnh: đọc trạng thái để lọc ra `ai_task.*`, và gọi `ai_task.generate_data`. Không có quyền Supervisor API mở rộng, thư mục cấu hình, mạng máy chủ hay chế độ đặc quyền. Không mở cổng. Tiến trình chạy bằng root bên trong container vì `/data/options.json` chỉ root đọc được; AppArmor mặc định vẫn bật.

## Mô hình đe dọa

| Mối đe dọa | Biện pháp | Kiểm thử |
|---|---|---|
| Trang web chèn lệnh cho AI | Nguồn đặt trong thẻ dữ liệu, bỏ dòng đáng ngờ; quan trọng hơn, mã đối chiếu mọi câu trích và con số với nguồn | `test_08_prompt_injection` |
| Nguồn dẫn app vào mạng nội bộ (SSRF) | Chỉ http/https cổng chuẩn; chặn IP nội bộ, tên máy nội bộ, IP viết lạ; kiểm IP lúc kết nối để chống DNS rebinding; kiểm lại sau mỗi lần chuyển hướng | `test_net.py` |
| HTML độc trong nguồn | Chỉ lấy chữ; escape khi dựng; CSP không cho script ngoài | `test_textproc.py`, `test_e2e.py` |
| XML bom | `defusedxml` | `test_feeds` |
| Tệp quá lớn, sai loại | Giới hạn 3 MB, danh sách MIME | `test_fetcher_limits` |
| Người trong mạng gọi thẳng app | Chỉ nhận kết nối từ cổng Ingress `172.30.32.2`; không tin `X-Forwarded-For` | `test_ingress_only` |
| Trang khác giả lệnh chạy (CSRF) | Lệnh POST cần tiêu đề riêng | `test_dry_run_end_to_end` |
| Lộ khóa API | Che trong nhật ký, không vào CSDL, MQTT, báo cáo, URL | `test_options_and_redaction`, `test_mqtt.py` |
| Bản Miễn phí vô tình gọi dịch vụ trả phí | Gỡ mọi khóa khỏi cấu hình của lần chạy; luồng Miễn phí dừng nếu thấy nhà cung cấp trả phí | `test_paid_keys_never_reach_free_providers`, `test_free_session_refuses_paid_provider` |
| Lặp tốn tiền | Ngân sách trong SQLite, giới hạn lần chạy mỗi ngày, ngắt mạch | `test_llm_budget_is_respected` |
| Thư viện bị tráo | Khóa mã băm, ảnh nền ghim digest | Bước dựng ảnh |

## Rủi ro còn lại

- AI có thể diễn giải sai ý dù con số và câu trích đúng. Phản biện giảm bớt, không loại bỏ được. Tin y khoa không thay lời bác sĩ.
- Ai có quyền gửi vào broker MQTT đều có thể ra lệnh chạy; giới hạn số lần mỗi ngày chặn thiệt hại.
- Mọi người dùng Home Assistant mở được trang app đều đọc được bản tin và bấm chạy.
- Văn bản nguồn được gửi tới nhà cung cấp mô hình AI bạn chọn. App không gửi dữ liệu nào của Home Assistant.
- Quyền `homeassistant_api` của Supervisor không chia nhỏ được: nếu app bị chiếm quyền, kẻ tấn công điều khiển được Home Assistant. Đổi lại, app không mở cổng, không chạy mã từ nguồn tin.
- AI Task có thể tính phí nếu tài khoản phía sau đã bật thanh toán. App không kiểm tra được.
