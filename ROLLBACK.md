# Gỡ và quay lại
Không tệp có sẵn nào bị ghi đè, nên gỡ là xóa phần thêm vào.
1. Tắt lịch: `input_boolean.strategic_briefing_v7_enabled` về off.
2. Cần giữ báo cáo thì tải Markdown trước: gỡ app sẽ xóa `/data`.
3. Muốn quay về bản trước: khôi phục app từ bản sao lưu tạo lúc cập nhật. Muốn gỡ hẳn: gỡ app; xóa `/config/packages/strategic_briefing_v7.yaml`; `ha core check`; nạp lại helper và automation.
4. Xóa retained topic MQTT `homeassistant/device/strategic_briefing_v7/config` nếu sensor còn sót.
5. Dashboard: Settings > Dashboards > News > Delete.
