# HA News Apps

Kho app (add-on) Home Assistant tạo bản tin tự động, có nguồn cho từng tin và cổng kiểm định bằng mã.

| App | Mô tả |
|---|---|
| [Bản tin chiến lược V7](strategic_briefing_v7) | Kinh tế, chính sách, thị trường Việt Nam và quốc tế, hằng ngày |
| [Tech Science Briefing](tech_science_briefing) | Công nghệ và khoa học, hằng ngày; có [hướng dẫn cài riêng](tech_science_briefing/docs/INSTALL_HOME_ASSISTANT_OS_VI.md) |

Trạng thái: thử nghiệm. Chưa kiểm chứng chất lượng với mô hình thật; xem [TEST_PLAN.md](TEST_PLAN.md). Bản tin không phải lời khuyên đầu tư.

## Cài Bản tin chiến lược V7
1. Settings > Apps > App store > menu ba chấm > Repositories, thêm `https://github.com/htransy/ha-news-apps`.
2. Cài app, bật "Show in sidebar". Cần Mosquitto broker.
3. Chép [package YAML](home-assistant/packages/strategic_briefing_v7.yaml) vào `/config/packages/`, kiểm tra cấu hình, nạp lại helper và automation.
4. Chép đặc tả của bạn vào `app_configs/<slug của app>/strategic_briefing_v7/handoff.md`. Cấu trúc tối thiểu: [spec_sample.md](strategic_briefing_v7/tests/fixtures/spec_sample.md).
5. Mở app, trang Cấu hình, chọn chế độ (bảng dưới). Chạy tay một bản rồi mới bật lịch (mặc định 06:08).

| | Miễn phí (mặc định) | Có phí |
|---|---|---|
| Nguồn | RSS các báo, số liệu công khai | AI tự tìm và đọc web |
| AI | Tùy chọn, qua AI Task của Home Assistant | Anthropic hoặc OpenAI, cần API key ở tab Configuration |
| handoff.md | Chỉ cần cho mục danh mục | Bắt buộc |
| Chuẩn | 10 tiêu chí riêng, đạt từ 7 | Thang 30, đạt từ 27 |

Dùng Google AI ở bản Miễn phí: chỉ thật sự miễn phí khi API key thuộc project chưa bật thanh toán. App không tự kiểm tra được điều này.

## Nâng cấp
Tăng `version` trong `config.yaml` và `app/__init__.py`, ghi CHANGELOG, đẩy lên nhánh `main`. Home Assistant tự báo có bản mới; bấm Update.

[Kiến trúc](ARCHITECTURE.md) | [Bảo mật](SECURITY.md) | [Gỡ và quay lại](ROLLBACK.md)
