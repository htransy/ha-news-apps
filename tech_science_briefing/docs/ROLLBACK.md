# Gỡ và quay lại

## Dừng tạm

Tắt `input_boolean.tech_science_briefing_enabled`. App vẫn mở được, chỉ không tự chạy.

## Gỡ hẳn

1. Xóa `/config/packages/tech_science_briefing.yaml`, kiểm tra cấu hình, nạp lại YAML.
2. Xóa dashboard `lovelace-tech-science`.
3. Gỡ app. Bước này xóa cả báo cáo và CSDL của app; muốn giữ thì tải gói ZIP trong trang Bản tin trước.
4. Xóa thiết bị **Tech Science Briefing** trong tích hợp MQTT. Nếu thực thể còn hiện, xóa các topic retained `homeassistant/+/tech_science_briefing_+/config` và `tech_science_briefing/#` bằng MQTT Explorer.
5. Cài kiểu cục bộ: xóa thư mục `/addons/tech_science_briefing`.

Không phần nào khác của Home Assistant bị sửa nên không cần khôi phục gì thêm.

## Quay lại phiên bản trước

Khôi phục riêng app từ bản sao lưu Home Assistant. CSDL mới hơn phần mềm sẽ bị từ chối mở để tránh hỏng dữ liệu; bản CSDL trước nâng cấp nằm ở `/data/db/tsb.sqlite.vN.bak`.
