# Nhật ký thay đổi

## 1.1.2 (23/12/2026)

- Bản Miễn phí: AI treo không trả lời cũng được chờ rồi gọi lại như khi báo quá tải. Mỗi lượt gọi chờ tối đa 2 phút thay vì 4 phút.

## 1.1.1 (23/12/2026)

- Bản Miễn phí: khi AI quá tải, app chờ 20, 60 rồi 120 giây và gọi lại, thay vì bỏ luôn phần Điểm chính. Có AI dự phòng thì gọi AI dự phòng trước, không phải chờ.

## 1.1.0 (23/12/2026)

- Thanh trượt **Miễn phí / Có phí** ở đầu trang Tổng quan, mặc định Miễn phí. Chưa có khóa thì không bật được Có phí.
- Chế độ Miễn phí: tin từ RSS và API khoa học công khai, AI Task có sẵn của Home Assistant dịch và tóm tắt, 10 tiêu chí riêng (đạt từ 7). Mọi khóa trả phí bị gỡ khỏi lần chạy.
- Thêm thực thể `select.tech_science_briefing_mode`; điểm hiển thị theo thang 10 hoặc 50.
- App xin thêm quyền gọi Home Assistant API, chỉ để đọc danh sách AI Task và gọi `ai_task.generate_data`.
- `dry_run` mặc định tắt vì chế độ Miễn phí chạy được ngay, không cần khóa.
- CSDL tự nâng lên phiên bản 2, có sao lưu trước. Các lần chạy cũ được ghi là Có phí.

## 1.0.0 (23/12/2026)

Bản đầu tiên.

- Bộ điều phối và máy trạng thái V3.0 với hai vòng khắc phục bắt buộc, khóa chạy, hủy an toàn, tự tiếp tục sau khi khởi động lại.
- Kho bằng chứng SQLite, so trùng 15 ngày, 18 cổng nghiệm thu, chấm điểm bằng công thức.
- Trình đọc Ingress, 13 thực thể MQTT, package lịch chạy và thông báo, dashboard bằng thẻ có sẵn.
- Chế độ chạy thử với dữ liệu giả lập.
