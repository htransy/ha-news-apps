# Changelog
## 7.3.1 (24/12/2026)
- Bản Miễn phí: tin nước ngoài do báo trong nước đăng về đúng mục thế giới, không còn nằm trong mục kinh tế Việt Nam.
- Mục Hà Nội chỉ nhận chuyện quy hoạch, hạ tầng, giao thông, nhà đất; tin chỉ nhắc tên Hà Nội về mục khác.
- Tin cùng một chuyện nhưng khác cách viết nhường chỗ cho tin khác. Bỏ tiền tố tên báo ở đầu tóm tắt.
## 7.3.0 (23/12/2026)
- Thanh trượt Miễn phí / Có phí ngay đầu trang Tổng quan, cùng thiết kế với app Bản tin Khoa Học Công Nghệ. Chọn AI miễn phí và 10 tiêu chí cũng hiện ở trang này.
## 7.2.0 (23/12/2026)
- Công tắc **Miễn phí / Có phí**, mặc định Miễn phí. Đổi ở trang Cấu hình hoặc `select.strategic_briefing_v7_mode`. Bản cũ nâng lên sẽ chuyển sang Miễn phí.
- Miễn phí: RSS các báo, số liệu công khai, danh mục tính tại chỗ, bộ tiêu chí riêng thang 10; AI Task của Home Assistant là tùy chọn, có AI dự phòng, hỏng AI vẫn ra bản tin.
- Có phí: luồng cũ, thang 30. Chỉ bật được khi đã có API key; chế độ Miễn phí khóa không cho tạo nhà cung cấp trả phí.
- Package: thông báo ghi đúng thang điểm. Cần chép lại package YAML.
## 7.1.0 (23/12/2026)
- Phát hành qua kho GitHub.
- `handoff.md` không còn kèm trong image: chép vào thư mục cấu hình của app. Trang Tổng quan báo nếu thiếu.
- MQTT topic gốc đổi thành `strategic_briefing_v7`: cập nhật cả package YAML.
## 7.0.1 (23/12/2026)
- `run.sh` chạy qua `with-contenv`: bản 7.0.0 mất `SUPERVISOR_TOKEN` nên không nối được MQTT.
## 7.0.0 (23/12/2026)
- Bản đầu. Trước khi phát hành đã sửa: cổng số liệu báo nhầm cụm "tầm nhìn 100 năm"; mức dùng token bị đếm thiếu khi thử lại; trang Cấu hình có thể âm thầm đổi nhà cung cấp khi đang chạy mock.
