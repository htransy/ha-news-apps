# Nhật ký quyết định

| ID | Quyết định | Lý do | Đánh đổi |
|---|---|---|---|
| ADR-01 | Chạy thành app riêng, không dùng script hay custom component | Thư viện và lỗi tách khỏi Home Assistant Core; gỡ không để lại dấu vết | Cần Home Assistant OS hoặc Supervised |
| ADR-02 | SQLite, một tệp, WAL | Một tiến trình ghi, có transaction, không cần máy chủ CSDL | Không ghi đồng thời từ nhiều máy |
| ADR-03 | Home Assistant giữ lịch, app không có cron | Người dùng sửa giờ, tắt, xem dấu vết ở nơi quen thuộc; chỉ có một nơi quyết định giờ chạy | Home Assistant tắt lúc 06:15 thì hôm đó không chạy |
| ADR-04 | MQTT Discovery thay vì REST API của Home Assistant | App không cần quyền vào Home Assistant; thực thể tự gỡ được | Cần broker |
| ADR-05 | Bản tin đầy đủ chỉ đọc qua Ingress | Có đăng nhập của Home Assistant, không mở cổng | Không có liên kết công khai |
| ADR-06 | Cổng cứng và điểm tính bằng mã | Bản V3.0 chạy tay từng ghi đạt khi chưa đạt | Công thức cần chỉnh khi đổi tiêu chí |
| ADR-07 | Không ghi vào `/config/www` | Thư mục đó phục vụ công khai, không cần đăng nhập | Không |
| ADR-08 | Không dùng thẻ HACS | Bớt một thứ có thể hỏng khi nâng cấp | Dashboard đơn giản hơn |
| ADR-09 | Bỏ `build.yaml`, ghim ảnh nền trong Dockerfile bằng digest | Supervisor từ 2026.04 không còn đọc tệp này | Khác cây thư mục trong đặc tả |
| ADR-10 | Sao lưu kiểu `cold` | CSDL luôn nhất quán; lần chạy dở tự tiếp tục, tối đa 2 lần | App dừng ngắn trong lúc sao lưu |
| ADR-11 | Bản phát hành GitHub đọc qua REST API công khai | robots.txt của GitHub cấm đọc trang releases | Giới hạn 60 lượt mỗi giờ khi không có khóa, app dùng 8 |
| ADR-12 | Dành 6 truy vấn cho hai vòng khắc phục | Kiểm thử cho thấy bước tìm bù có thể dùng hết ngân sách, khiến vòng khắc phục không tra cứu được gì | Bước tìm bù có ít lượt hơn |
| ADR-13 | Thư viện khóa phiên bản và mã băm | Bản dựng lặp lại được, chặn gói bị tráo | Phải sinh lại tệp khóa khi nâng cấp |
| ADR-14 | Hai chế độ, mặc định Miễn phí, mỗi chế độ một luồng và một chuẩn riêng | Chủ hệ thống yêu cầu bản miễn phí không phải theo chuẩn 45/50; hai thang điểm không so với nhau | Hai luồng phải bảo trì |
| ADR-15 | AI miễn phí gọi qua AI Task của Home Assistant | App không giữ thêm khóa; dùng lại AI đã có. Cùng cách với bản tin kinh tế | Cần `homeassistant_api`, điều chỉnh ADR-04 |
| ADR-16 | Chặn trả phí bằng cách gỡ mọi khóa khỏi cấu hình của lần chạy, và luồng Miễn phí từ chối chạy nếu thấy nhà cung cấp trả phí | Không phụ thuộc vào việc từng chỗ gọi nhớ kiểm tra chế độ | Không |
| ADR-17 | Bản Miễn phí chạy lại trong ngày không coi tin của ngày đó là trùng | Chạy lại là làm mới bản của ngày, không phải kỳ mới | Hai bản cùng ngày có thể giống nhau |
