# Cấu hình

Mở **Cài đặt → Ứng dụng → Tech Science Briefing → Cấu hình**. Lưu xong phải khởi động lại app.

## Chế độ

Đổi bằng thanh trượt trong trang app hoặc `select.tech_science_briefing_mode`. Có hiệu lực từ lần chạy sau; lần đang chạy giữ chế độ cũ. Bản Miễn phí không dùng `llm_*`, `search_*`, `critic_*`. AI cho bản Miễn phí chọn trong trang app (AI chính và AI dự phòng), dùng khoảng 4 lượt gọi mỗi bản tin. AI quá tải thì app chờ rồi gọi lại tối đa 3 lần, bản tin thường ra trễ thêm khoảng 3 phút rưỡi; nếu AI treo không trả lời thì có thể trễ gần 15 phút.

## Tùy chọn

| Tùy chọn | Mặc định | Ý nghĩa |
|---|---|---|
| `dry_run` | tắt | Dữ liệu giả lập, không gọi mạng, không tốn phí. Báo cáo ghi rõ CHẠY THỬ và không bao giờ báo "đạt" ra Home Assistant |
| `llm_provider` | none | `anthropic`, `openai`, `gemini`. Bắt buộc cho chế độ Có phí |
| `llm_api_key`, `llm_model` | trống | Khóa và đúng tên mô hình theo tài liệu nhà cung cấp |
| `search_provider`, `search_api_key` | none | `brave` hoặc `tavily`. Nên có |
| `search_fallback_provider`, `search_fallback_api_key` | none | Dùng khi dịch vụ chính lỗi |
| `critic_provider` | same | `same`: cùng nhà cung cấp, lượt gọi riêng. `none`: báo cáo không thể đạt. Chọn nhà cung cấp khác thì nhập thêm `critic_api_key`, `critic_model` |
| `max_llm_calls` | 30 | Giới hạn chi phí. Lần chạy đạt ngay dùng khoảng 18 lượt trong kiểm thử giả lập |
| `max_search_queries` | 48 | Gồm cả truy vấn API khoa học; lượt đầu dùng 38 |
| `max_source_fetches` | 120 | Lượt tải RSS và trang gốc |
| `max_runtime_minutes` | 60 | Quá giờ thì dừng nghiên cứu và ghi nhật ký |
| `max_runs_per_day` | 3 | Chỉ tính lần chạy thật, đếm riêng cho mỗi chế độ |
| `active_context_days` | 15 | Số ngày so trùng tin |
| `source_cache_days` | 3 | Giữ văn bản nguồn tạm |
| `max_concurrent_fetches`, `source_fetch_timeout_seconds`, `provider_retry_count` | 6, 30, 3 | Mạng |
| `log_level` | info | |

`options.example.json` chỉ để tham khảo; Home Assistant tự tạo `/data/options.json`.

Chi phí ở chế độ Có phí do nhà cung cấp tính. Bản này chưa đo chi phí thật.
