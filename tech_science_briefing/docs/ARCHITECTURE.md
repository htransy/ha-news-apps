# Kiến trúc

```
Home Assistant                     App (container riêng)
 lịch 06:15, thông báo  --MQTT-->  Bridge --> Controller --> máy trạng thái
 dashboard, nút bấm     <--MQTT--  trạng thái                 |
 thanh bên              <-Ingress- Web (aiohttp)              v
                                               RSS, API khoa học, tìm kiếm, trang gốc
                                               mô hình AI (trích xuất, soạn, phản biện)
                                               SQLite: truy vấn, nguồn, bằng chứng, điểm, nhật ký
```

## Máy trạng thái

`INIT → LOAD_CONFIG → PRECHECK → RESEARCH_R01 … R08 → COVERAGE_CHECK ⇄ TARGETED_RESEARCH_1 → DRAFT → CLAIM_AUDIT → VALIDATE → REMEDIATE_1 → REVALIDATE_1 → REMEDIATE_2 → REVALIDATE_2 → RENDER → PUBLISH_APPROVED | PUBLISH_LIMITED`

Chế độ Miễn phí: `INIT → LOAD_CONFIG → PRECHECK → FREE_COLLECT → FREE_DRAFT → FREE_RENDER → PUBLISH_APPROVED | PUBLISH_LIMITED`. Chế độ ghim vào từng lần chạy (`runs.mode`), cổng chặn không cho đi lẫn hai đường.

Từ mọi bước đều có thể sang `FAILED` hoặc `CANCELLED`. Bảng chuyển nằm ở `state_machine.py`; chuyển sai bị từ chối và ghi nhật ký. Ba cổng chặn đọc lại SQLite, không tin biến trong bộ nhớ:

| Muốn vào | Điều kiện |
|---|---|
| `DRAFT` | Có ma trận bao phủ và không còn mục THIẾU RÀ SOÁT, hoặc nhật ký có giới hạn kỹ thuật đã chạm |
| `RENDER` từ vòng 0 hay 1 | Vòng đó đạt toàn bộ, hoặc hết lượt AI, hết giờ, mô hình AI hỏng |
| `PUBLISH_APPROVED` | Không còn lỗi BLOCKER/CRITICAL, tổng từ 45/50, mỗi tiêu chí từ 8/10, không mục nào thiếu rà soát |

## Đường đi của một dữ kiện

1. RSS, API hoặc tìm kiếm trả ứng viên. Mã loại ngay tin quá 3 ngày, tin tài chính, đính chính, tin đã đưa trong 15 ngày.
2. Mở trang gốc. Ngày trên trang gốc cũ hơn thì dùng ngày trang gốc.
3. AI trích xuất. Mã chỉ nhận khi câu trích có thật trong nguồn, mọi con số có trong nguồn, trạng thái phát hành khớp văn bản.
4. AI soạn từ các bằng chứng đã nhận. Mã kiểm toán từng câu: có dẫn chứng, số khớp, không nhầm thử nghiệm với ổn định, không nhầm công bố với mở bán.
5. Mã chấm điểm bằng công thức. Phản biện AI chỉ được trừ, tối đa 3 điểm mỗi tiêu chí.
6. 18 cổng quyết định đạt hay chưa đạt.

Mục có ít hơn 2 lượt tra cứu thành công hoặc ít hơn 3 nguồn đã kiểm tra mà không có bằng chứng thì là THIẾU RÀ SOÁT, không được ghi "không có tin".

## Chế độ Miễn phí

1. Đọc 42 RSS và 16 truy vấn API, dùng chung bộ lọc ứng viên ở bước 1 phía trên.
2. Mã chọn tối đa 3 tin mỗi lĩnh vực, 2 tin mỗi nơi phát hành, bỏ quảng cáo, bài tổng hợp và tin đã đưa trong 15 ngày.
3. AI Task dịch và tóm tắt theo lô 15 tin, rồi một lượt viết điểm chính. Câu nào có số lạ, sai trạng thái phát hành, không phải tiếng Việt hoặc thiếu nguồn thì mã bỏ.
4. Chấm 10 tiêu chí trong `free/report.py`. Đạt khi từ 7 trở lên và đủ 4 tiêu chí bắt buộc: ít nhất 12 tin, có liên kết và ngày, số khớp nguồn, không lặp.

## Ngân sách

Đếm trong SQLite nên còn nguyên sau khi khởi động lại: 48 truy vấn, 120 lượt tải, 30 lượt AI, 60 phút. 6 truy vấn cuối để dành cho hai vòng khắc phục.

## Dữ liệu trong `/data`

`db/tsb.sqlite`, `reports/NĂM/NGÀY_runN.{md,html,json}`, `reports/latest.json`, `cache/` (văn bản nguồn, tự dọn sau 3 ngày). Báo cáo ghi nguyên tử: tệp tạm, fsync, đổi tên; `latest.json` cập nhật sau cùng.

## MQTT

Trạng thái: `tech_science_briefing/{state,coverage,history,availability,enabled/state}` (retained). Lệnh: `cmd/run`, `cmd/retry`, `cmd/cancel`, `enabled/set`, `schedule/set`, `mode/set`. Lệnh retained bị bỏ qua (trừ giờ chạy) để không tự chạy khi nối lại. Không gửi nội dung báo cáo qua MQTT.
