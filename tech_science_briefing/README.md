# Tech Science Briefing

App (add-on) cho Home Assistant OS: mỗi sáng tự nghiên cứu, kiểm chứng và xuất bản tin **Công nghệ & Khoa học** tiếng Việt.

Hai chế độ, đổi bằng một thanh trượt:

| | Miễn phí (mặc định) | Có phí |
|---|---|---|
| Nguồn | RSS và API khoa học công khai | Thêm Brave Search hoặc Tavily |
| AI | AI Task có sẵn của Home Assistant, chỉ dịch và tóm tắt | Anthropic, OpenAI hoặc Gemini bằng khóa của bạn |
| Nội dung | Tin 3 ngày theo 15 lĩnh vực | 21 mục, phân tích sâu, xu hướng, khuyến nghị |
| Chuẩn | 10 tiêu chí riêng, đạt từ 7 | 45/50, 18 cổng nghiệm thu, 2 vòng khắc phục |

Điểm khác với việc giao thẳng cho AI viết: trình tự, giới hạn, đối chiếu số liệu và quyết định đạt hay không đạt đều do **mã** thực hiện. AI chỉ làm từng việc nhỏ (trích xuất, soạn, phản biện) và không thể tự nâng điểm hay tự duyệt.

- 8 nhóm nghiên cứu (R01 đến R08), chung cho cả hai chế độ.
- Nguồn: 42 RSS và kho phát hành, Europe PMC, arXiv, Crossref; tùy chọn Brave Search hoặc Tavily.
- Đọc qua Ingress, điều khiển bằng MQTT, lịch do Home Assistant giữ. Không cần HACS.

## Cài đặt

Xem [hướng dẫn từng bước](docs/INSTALL_HOME_ASSISTANT_OS_VI.md). App cài xong ở chế độ Miễn phí, không cần khóa nào.

## Tài liệu

| Tệp | Nội dung |
|---|---|
| [ARCHITECTURE](docs/ARCHITECTURE.md) | Kiến trúc, máy trạng thái, cổng, dữ liệu |
| [CONFIGURATION_VI](docs/CONFIGURATION_VI.md) | Từng tùy chọn |
| [SECURITY](docs/SECURITY.md) | Mô hình đe dọa và biện pháp |
| [DECISION_LOG](docs/DECISION_LOG.md) | Các quyết định kiến trúc |
| [HANDOFF_IMPLEMENTATION_DELTA](docs/HANDOFF_IMPLEMENTATION_DELTA.md) | Khác biệt so với bản đặc tả V3.0 |
| [TASK_REGISTER](docs/TASK_REGISTER.md) | Trạng thái từng việc và bằng chứng |
| [TEST_PLAN](docs/TEST_PLAN.md), [TEST_REPORT](docs/TEST_REPORT.md) | Kiểm thử |
| [ROLLBACK](docs/ROLLBACK.md), [TROUBLESHOOTING_VI](docs/TROUBLESHOOTING_VI.md) | Gỡ, quay lại, xử lý lỗi |

## Phát triển

```
pip install -r tests/requirements.txt
pytest
ruff check addon tests tools
python tools/build_release.py
```
