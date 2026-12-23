# Bảng công việc

| ID | Phạm vi | Trạng thái | Bằng chứng | Phụ thuộc, vướng mắc | Tiêu chí đóng | Bước tiếp |
|---|---|---|---|---|---|---|
| TSB-01 | Bộ điều phối, máy trạng thái, SQLite, ngân sách | HOÀN THÀNH | `test_storage`, `test_state_and_gates`, `integration/` | | | |
| TSB-02 | Lọc tin, bằng chứng, 18 cổng, chấm điểm | HOÀN THÀNH | `test_classify`, `test_textproc`, `test_content`, `test_regression` | | | |
| TSB-03 | Bộ nối RSS và API khoa học | HOÀN THÀNH | `tools/live_sources.py`: 42/42 RSS, 16/16 API | | | |
| TSB-04 | Bộ nối AI và tìm kiếm | HOÀN THÀNH MỘT PHẦN | `test_providers` với máy chủ giả | Cần khóa API do chủ hệ thống nhập | Một lần chạy thật thành công | Chỉ làm nếu dùng chế độ Có phí |
| TSB-05 | Trang Ingress và báo cáo 21 mục | HOÀN THÀNH | `test_e2e`, xem trên thiết bị | | | |
| TSB-06 | MQTT, package lịch và thông báo, dashboard | HOÀN THÀNH | TEST_REPORT, phần trên thiết bị | | | Xem lần tự chạy 06:15 ngày 24/12/2026 |
| TSB-07 | Dựng container | HOÀN THÀNH | Supervisor dựng trên x86-64 | Chưa thử aarch64 | | |
| TSB-08 | Tài liệu, gói phát hành | HOÀN THÀNH | `tools/build_release.py`, `SHA256SUMS.txt` | | | |
| TSB-09 | Phát hành qua GitHub | CHỜ DUYỆT | Đã đồng ý đưa lên kho ha-news-apps, nhánh riêng | Chủ hệ thống gộp Pull Request, chọn giấy phép | Home Assistant cài và cập nhật được từ kho | Chờ duyệt |
| TSB-10 | Nghiệm thu nội dung 7 kỳ liên tiếp | CHƯA HOÀN THÀNH | | TSB-04 | 7 báo cáo thật liên tiếp đạt | Sau TSB-04 |
| TSB-11 | Chế độ Miễn phí / Có phí, 10 tiêu chí riêng | HOÀN THÀNH | `test_free`, `test_e2e`, TEST_REPORT | | | |
