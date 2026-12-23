# Cài đặt trên Home Assistant OS

Cần: Home Assistant OS từ 2026.4, app Mosquitto broker đang chạy, tích hợp MQTT đã thêm. Nên tạo bản sao lưu trước.

## Bước 1. Cài app

**Cách A, từ kho GitHub (dễ nâng cấp nhất).**

1. **Cài đặt → Ứng dụng → Kho ứng dụng → ⋮ → Kho lưu trữ**, dán `https://github.com/htransy/ha-news-apps`.
2. Tìm **Tech Science Briefing**, bấm **Cài đặt**. Khi có phiên bản mới, Home Assistant hiện nút **Cập nhật**.

**Cách B, cài từ tệp ZIP.**

1. Giải nén, chép toàn bộ nội dung thư mục `addon` vào `/addons/tech_science_briefing` (qua Samba, thư mục chia sẻ `addons`).
2. **Kho ứng dụng → ⋮ → Kiểm tra cập nhật**, mở mục **Ứng dụng cục bộ**, bấm **Cài đặt**.

Hai cách tạo ra hai app khác nhau, dữ liệu không dùng chung. Chỉ chạy một app tại một thời điểm vì cả hai dùng chung tên thực thể MQTT: gỡ app cũ (đã sao lưu) trước khi khởi động app mới.

## Bước 2. Chạy bản Miễn phí

Bấm **Khởi động**, bật **Hiển thị ở thanh bên**, mở **Bản tin KHCN**. Thanh trượt phải sáng ở **Miễn phí**. Chọn **AI chính** nếu Home Assistant đã có AI Task, rồi bấm **Chạy ngay**. Sau vài phút có bản tin 17 mục.

## Bước 3. Bản Có phí (không bắt buộc)

Thẻ **Cấu hình**: chọn `llm_provider`, nhập `llm_api_key`, `llm_model`; nên thêm `search_provider` và khóa. Lưu, khởi động lại app, gạt thanh trượt sang **Có phí**.

## Bước 4. Lịch chạy và thông báo

1. Chép `homeassistant/packages/tech_science_briefing.yaml` vào `/config/packages/`.
2. Nếu chưa dùng packages, thêm vào `configuration.yaml`:
   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```
3. **Công cụ nhà phát triển → YAML → Kiểm tra cấu hình**. Hợp lệ thì khởi động lại Home Assistant, hoặc nạp lại input boolean, input datetime, input text rồi automation.
4. Lần đầu, automation tự đặt giờ 06:15 và bật lịch.
5. Tùy chọn: điền dịch vụ gửi thông báo, ví dụ `notify.mobile_app_ten_may`, vào ô **dịch vụ gửi thông báo thêm**.

## Bước 5. Dashboard

**Cách không cần khởi động lại:** **Cài đặt → Dashboard → Thêm dashboard → Dashboard mới từ đầu**, đặt URL `lovelace-tech-science`, mở **Chỉnh sửa → ⋮ → Trình chỉnh sửa mã nguồn** và dán nội dung `homeassistant/dashboards/tech_science_briefing.yaml`.

**Cách YAML:** chép tệp vào `/config/dashboards/`, thêm vào `configuration.yaml` rồi khởi động lại:

```yaml
lovelace:
  dashboards:
    lovelace-tech-science:
      mode: yaml
      title: Bản tin KHCN
      icon: mdi:newspaper-variant-outline
      show_in_sidebar: true
      filename: dashboards/tech_science_briefing.yaml
```

## Nâng cấp

App tự sao lưu CSDL trước khi đổi lược đồ. Cách A: bấm **Cập nhật**. Cách B: chép đè thư mục, bấm **Kiểm tra cập nhật** rồi **Cập nhật**.
