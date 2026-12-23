# Bảo mật
- API key chỉ ở option kiểu `password`; bị che khỏi log và trang cấu hình. Lưu ý: bản sao lưu HASS có chứa option này.
- App không được đọc `/config` của HASS, không mở cổng ra ngoài, không quyền đặc biệt. Chỉ chấp nhận truy cập qua Ingress; lệnh ghi cần mã CSRF.
- `homeassistant_api: true`: app dùng để đọc và đổi giờ, công tắc của chính nó; liệt kê và gọi AI Task đã chọn.
- Chế độ Miễn phí chỉ gửi cho AI tiêu đề, trích đoạn RSS và số liệu công khai; không gửi danh mục hay `handoff.md`.
- Trang web tải về là dữ liệu, không phải lệnh: nguồn có dấu hiệu prompt injection bị loại. Chặn địa chỉ nội bộ, ghim IP khi tải (chống SSRF). Markdown được làm sạch, có CSP.
- `handoff.md` là tệp riêng của bạn (có thể chứa danh mục đầu tư): không nằm trong kho này, `.gitignore` chặn nó, và nội dung được gửi tới nhà cung cấp mô hình khi chạy thật.
