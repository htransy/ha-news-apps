# HA News Apps

Kho app (add-on) Home Assistant tạo bản tin tự động bằng mô hình ngôn ngữ, có sổ bằng chứng và cổng kiểm định bằng mã.

| App | Mô tả |
|---|---|
| [Bản tin chiến lược V7](strategic_briefing_v7) | Kinh tế, chính sách, thị trường Việt Nam và quốc tế, hằng ngày |

Trạng thái: thử nghiệm. Chưa kiểm chứng chất lượng với mô hình thật; xem [TEST_PLAN.md](TEST_PLAN.md). Bản tin không phải lời khuyên đầu tư.

## Cài
1. Settings > Apps > App store > menu ba chấm > Repositories, thêm `https://github.com/htransy/ha-news-apps`.
2. Cài app, bật "Show in sidebar". Cần Mosquitto broker.
3. Chép [package YAML](home-assistant/packages/strategic_briefing_v7.yaml) vào `/config/packages/`, kiểm tra cấu hình, nạp lại helper và automation.
4. Chép đặc tả của bạn vào `app_configs/<slug của app>/strategic_briefing_v7/handoff.md`. Cấu trúc tối thiểu: [spec_sample.md](strategic_briefing_v7/tests/fixtures/spec_sample.md).
5. Tab Configuration: chọn `provider`, nhập API key, lưu, khởi động lại app. Chọn `mock` để thử không tốn phí.
6. Chạy tay một bản, xem chi phí ở tab Lịch sử, rồi mới bật lịch (mặc định 06:08).

## Nâng cấp
Tăng `version` trong `config.yaml` và `app/__init__.py`, ghi CHANGELOG, đẩy lên nhánh `main`. Home Assistant tự báo có bản mới; bấm Update.

[Kiến trúc](ARCHITECTURE.md) | [Bảo mật](SECURITY.md) | [Gỡ và quay lại](ROLLBACK.md)
