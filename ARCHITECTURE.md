# Kiến trúc
```
input_button / giờ hẹn -> automation -> MQTT command -> job_manager (khóa 1 tác vụ, SQLite)
  -> orchestrator: kế hoạch -> 9 mô-đun nghiên cứu -> trích bằng chứng -> đối chiếu trang nguồn
     -> viết -> cổng kiểm định bằng mã + người chấm độc lập -> tối đa 3 vòng sửa -> xuất bản
  -> MQTT state/event -> 9 sensor, select chế độ, thông báo; Ingress -> dashboard
```
Sơ đồ trên là chế độ Có phí. Chế độ Miễn phí thay orchestrator bằng `app/free`: RSS + số liệu công khai -> lọc 24 giờ, gộp tin trùng -> AI Task tóm tắt (tùy chọn, tối đa một lời gọi cho mỗi AI) -> bỏ ý không có nguồn hoặc có số lạ -> chấm 10 tiêu chí -> xuất bản.
- Chế độ được ghim khi lần chạy bắt đầu; bản miễn phí và bản có phí không chặn nhau và không nối HANDOFF của nhau.
- Lịch nằm ở Home Assistant, việc dài nằm trong app; automation không chờ.
- Bảng giá, lãi lỗ, điểm, bảng HANDOFF, dòng mở và kết do mã dựng, không để mô hình viết.
- Bản không qua cổng: `failed` / `not_passed`, không thay bản ĐẠT gần nhất. Provider `mock` luôn mang cờ kiểm thử và không tính là bản thật.
- Lệnh có `command_id` duy nhất; lệnh cũ quá 6 giờ, lệnh retained, lệnh trùng, lệnh chạy song song đều bị từ chối.
- Dữ liệu: `/data/briefing.db` (WAL) và `/data/reports/<ngày>/`. Khởi động lại giữa chừng thì lần chạy thành `aborted`.
- Dashboard News: storage dashboard `dashboard-news`, tạo trên HASS qua giao diện, sửa ở nút bút chì; không nằm trong package.
