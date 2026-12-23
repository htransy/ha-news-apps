# Tech Science Briefing

1. Khởi động app rồi mở trang app. Thanh trượt ở đầu trang cho biết đang dùng bản **Miễn phí** hay **Có phí**; bên đang dùng sáng lên.
2. Bản Miễn phí chạy được ngay, không cần khóa. Ở mục **AI miễn phí**, chọn một AI Task của Home Assistant để có phần dịch và tóm tắt tiếng Việt. Không chọn thì bản tin vẫn ra, giữ nguyên ngôn ngữ gốc.
3. Bản Có phí: vào thẻ **Cấu hình**, chọn `llm_provider`, nhập `llm_api_key` và `llm_model`, lưu, khởi động lại app rồi gạt thanh trượt sang **Có phí**.
4. Để chạy tự động mỗi sáng: chép package `tech_science_briefing.yaml` theo hướng dẫn trong thư mục `docs` của kho mã.

AI Task có miễn phí hay không tùy tài khoản bạn đã nối với Home Assistant; app không tự kiểm tra được. Khóa API chỉ nằm trong cấu hình app; không ghi vào nhật ký, CSDL, MQTT hay báo cáo.
