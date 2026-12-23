# Xử lý lỗi

Xem trang **Chẩn đoán** trong app trước, rồi tới thẻ **Nhật ký**.

| Hiện tượng | Nguyên nhân và cách xử lý |
|---|---|
| Gạt sang Có phí, thanh tự trượt về Miễn phí | Chưa nhập khóa mô hình AI, xem CONFIGURATION_VI |
| Bản Miễn phí không có tiếng Việt | Chưa chọn AI chính, hoặc AI hết lượt. Mục Tự đánh giá ghi rõ mã lỗi |
| `HA_HTTP_500` ở bản Miễn phí | AI Task bị lỗi hoặc hết hạn mức; chọn thêm AI dự phòng |
| Thực thể không xuất hiện | Kiểm tra Mosquitto và tích hợp MQTT. Nhật ký phải có "Đã kết nối MQTT" |
| Trạng thái `unavailable` | App đang dừng hoặc mất broker; app tự nối lại |
| `AUTH_OR_FORBIDDEN` | Khóa sai hoặc hết quyền |
| `MODEL_NOT_FOUND` | Sai tên mô hình |
| `RATE_LIMITED`, `QUOTA_EXCEEDED` | Hết hạn mức của nhà cung cấp |
| Báo cáo CHƯA ĐẠT, có mục THIẾU RÀ SOÁT | Không đủ nguồn. Thêm dịch vụ tìm kiếm hoặc tăng `max_search_queries` |
| "Đã chạy N lần hôm nay" | Đạt `max_runs_per_day` |
| "Đang có một lần chạy khác" | Chờ xong hoặc bấm Hủy an toàn |
| `INTERRUPTED` | App khởi động lại quá 2 lần hoặc quá giờ trong một lần chạy |
| Không chạy lúc 06:15 | Kiểm tra công tắc lịch, giờ chạy và dấu vết automation "Bản tin KHCN, chạy hằng ngày" |
| "CSDL ở phiên bản N, mới hơn phần mềm" | Cài lại bản app mới hơn hoặc khôi phục sao lưu |
