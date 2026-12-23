# Báo cáo kiểm thử

## Bản 1.1.2, ngày 23/12/2026

235 kiểm thử đạt: đơn vị 172, tích hợp 60 (free 35), đầu cuối 3. ruff và bandit không báo lỗi.

Lỗi được sửa: trên Home Assistant thật, bản 1.1.1 gặp AI treo không trả lời quá 4 phút và bỏ qua lượt đó mà không gọi lại. Hai kiểm thử mới dựng lại lỗi này. Chưa kiểm trên máy thật.

## Bản 1.1.1, ngày 23/12/2026

233 kiểm thử đạt: đơn vị 172, tích hợp 58 (free 33), đầu cuối 3. ruff và bandit không báo lỗi.

Lỗi được sửa: trên Home Assistant thật, Google AI trả 503 ở lượt gọi cuối nên bản tin 1.1.0 thiếu Điểm chính (9/10). Ba kiểm thử mới dựng lại lỗi này, trường hợp AI hỏng hẳn và lỗi không nên thử lại. Việc chờ thật khi Google quá tải chưa gặp lại trên máy thật.

Cũng trên máy thật: cài 1.1.0 từ kho GitHub đạt; thông báo ghi đúng điểm "9.0/10".

## Bản 1.1.0, ngày 23/12/2026

| Nhóm | Kết quả |
|---|---|
| Đơn vị | 172 đạt: classify 71, textproc 21, net 35, providers 8, storage 10, mqtt 5, homeassistant 11, state_and_gates 11 |
| Tích hợp | 55 đạt: flow 6, lifecycle 8, content 6, regression 5, free 30 |
| Đầu cuối | 3 đạt, gồm đổi chế độ qua MQTT và chạy bản Miễn phí |
| ruff, bandit | 0 lỗi; 0 cao, 0 trung bình, 12 thấp (B101) |
| Nguồn thật, không AI, trên máy tính | 59/59 nguồn, 39 tin, 9/10 tiêu chí, 133 giây |

Trên Home Assistant thật:

| Việc | Kết quả |
|---|---|
| Nâng cấp 1.0.0 lên 1.1.0, CSDL lên phiên bản 2 | Đạt, giữ 2 lần chạy cũ |
| Thanh trượt; ấn Có phí khi chưa có khóa | Đạt, tự trượt về Miễn phí kèm lý do |
| Bản Miễn phí với tin thật và Google AI Task | Đạt 10/10: 38 tin, 21 nguồn phát hành, 14/15 lĩnh vực, 38/38 tin có tiếng Việt, 4 lượt AI, 4 phút 27 giây |
| Dashboard, thực thể chế độ | Đạt |
| Thông báo | Lần đầu ghi sai "50.0/10" vì đọc điểm trước khi cảm biến điểm cập nhật. Đã thêm 3 giây chờ, đã nạp lên máy, **chưa thấy lại bằng một lần chạy thật** |

Chưa kiểm ở 1.1.0: lịch tự nổ 06:15, thanh trượt trong ứng dụng điện thoại (mới thử khung 375 px), AI dự phòng trên máy thật, chế độ Có phí với khóa thật.

## Bản 1.0.0, ngày 23/12/2026

### Tự động (Windows 11, Python 3.13.17)

| Nhóm | Kết quả |
|---|---|
| Đơn vị | 161 đạt: classify 63, textproc 21, net 35, providers 8, storage 9, mqtt 5, homeassistant 9, state_and_gates 11 |
| Tích hợp | 25 đạt: flow 6, lifecycle 8, content 6, regression 5 |
| Đầu cuối | 3 đạt |
| ruff | 0 lỗi |
| bandit 1.9.4 | 0 cao, 0 trung bình, 9 thấp. Cả 9 là B101 (`assert` dùng để khẳng định kiểu, không phải kiểm tra bảo mật) |
| Gói | Không trùng tên, không đường dẫn thoát, không liên kết tượng trưng, mã băm từng tệp khớp |

Nhóm providers có một ca mất 131 giây trên máy này do nạp thư viện Anthropic từ ổ đĩa chậm. Lần chạy đầu bị giới hạn 110 giây cắt ngang; chạy lại đủ thời gian thì đạt 8/8.

### Nguồn thật (không khóa, không AI)

Lượt đầu 34/42 RSS và 13/16 API trả dữ liệu. Sau khi sửa danh sách nguồn, chạy lại đủ 8 nhóm: 42/42 RSS, 16/16 API, không lỗi tải trang gốc.

Khi chưa có dịch vụ tìm kiếm, hôm đó mục 10 (đồng hồ, vòng đeo) và mục 9 (nhà thông minh) không còn tin nào sau khi lọc, mục 11 còn 1. Vì vậy nên có khóa Brave hoặc Tavily.

### Trên Home Assistant thật (Core 2026.12.3, Supervisor 2026.12.4, OS 18.4, x86-64)

| Việc | Kết quả |
|---|---|
| Supervisor dựng container từ Dockerfile | Đạt, 2 lần |
| App khởi động, kết nối MQTT | Đạt |
| 13 thực thể MQTT | Đạt |
| Kiểm tra cấu hình sau khi thêm package | Đạt |
| Nạp lại YAML, không khởi động lại Home Assistant | Đạt: 279 thực thể cùng loại có sẵn không mất, không đổi trạng thái; thêm 6 |
| Lần đầu tự đặt 06:15 và bật lịch | Đạt |
| Chạy thử bằng nút | Đạt, 50/50, bao phủ 100%, cờ "đạt nghiệm thu" vẫn tắt vì là dữ liệu giả lập |
| Kích hoạt automation hằng ngày bằng tay | Đạt, tạo lần chạy số 2 |
| Thông báo kết quả | Đạt |
| Dashboard và trang app qua Ingress | Đạt, xem bằng Chrome trên máy tính |

Lỗi tìm ra và đã sửa khi thử trên thiết bị: liên kết mở trình đọc báo 404 nếu app chưa bật hiển thị ở thanh bên; thông báo thiếu một dấu cách.

### Chưa kiểm

- Chưa có lần chạy nào với tin thật: Anthropic, OpenAI, Gemini, Brave, Tavily mới chỉ thử với máy chủ giả.
- Chưa đo chi phí và thời gian một lần chạy thật.
- Lịch tự nổ đúng 06:15, khởi động lại Home Assistant, khôi phục từ sao lưu.
- Chạy trên aarch64 (mới xác nhận đủ thư viện dựng sẵn).
- Ứng dụng Home Assistant trên điện thoại (mới thử khung 375 px trong trình duyệt).
- Quy trình GitHub Actions.
