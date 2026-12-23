# Khác biệt so với đặc tả

Đặc tả gốc không bị sửa. SHA-256 của bản đã đọc:

- `handoff.md`: `4b6fe4faf4274a30290592f2d86374a782c083c37a8b5aaee5bf6b08a7755962`
- `PROMPT_CLAUDE.md`: `3e01aeb932cbf252a80f191d005efe8d56f86fffb1872aeb8d44206f974001e9`

| Đặc tả | Bản cài đặt | Lý do |
|---|---|---|
| Có `build.yaml` và `rootfs/` | Không có | Supervisor hiện hành không đọc `build.yaml`; app chạy một tiến trình nên không cần `rootfs` |
| Gọi là add-on | Tài liệu dùng "app" | Home Assistant đã đổi tên |
| `input_boolean` mặc định bật, giờ mặc định 06:15 | Automation đặt giá trị ở lần đầu | Dùng `initial:` sẽ xóa lựa chọn của người dùng mỗi lần khởi động lại |
| Bao phủ không đủ thì nghiên cứu bổ sung | Tối đa 3 lượt, giữ lại 6 truy vấn | Tránh lặp vô hạn, để phần cho hai vòng khắc phục |
| `max_remediation_rounds` | Lược đồ chỉ nhận 2 | Không để người dùng vô tình tắt vòng bắt buộc |
| Tìm kiếm web | Tùy chọn; không có khóa thì chỉ dùng RSS và API khoa học | Không cào trang kết quả tìm kiếm. Thiếu tìm kiếm thì mục đồng hồ, kính, camera dễ thiếu rà soát, báo cáo ra bản CHƯA ĐẠT |
| Mọi báo cáo theo chuẩn 45/50 và đủ 21 mục | Chỉ áp dụng cho chế độ Có phí. Chế độ Miễn phí có 17 mục và 10 tiêu chí riêng | Yêu cầu của chủ hệ thống ngày 23/12/2026 |
