from datetime import UTC, datetime

import pytest
from app.research import classify as c

NOW = datetime(2026, 12, 23, 23, 15, tzinfo=UTC)


@pytest.mark.parametrize(("raw", "want"), [
    ("2026-12-23T09:00:00+07:00", "2026-12-23T02:00:00+00:00"),
    ("2026-12-23T09:00:00Z", "2026-12-23T09:00:00+00:00"),
    ("Wed, 23 Dec 2026 06:15:00 +0700", "2026-12-22T23:15:00+00:00"),
    ("2026/12/5", "2026-12-05"), ("December 5, 2026", "2026-12-05"), ("5 Dec 2026", "2026-12-05"),
    ("05/12/2026", None),  # mơ hồ ngày/tháng: không đoán
    ("2026-02-30", None), ("hôm qua", None), ("", None), (None, None)])
def test_parse_date(raw, want):
    assert c.parse_date(raw) == want


@pytest.mark.parametrize(("raw", "want"), [
    ("2026-12-23T00:00:00+00:00", "H24"), ("2026-12-21T12:00:00+00:00", "D3"),
    ("2026-12-19T00:00:00+00:00", "BACKGROUND"), ("2026-12-23", "H24"), ("2026-12-24", "H24"),
    ("2026-12-27", "FUTURE"), (None, "UNKNOWN")])
def test_freshness(raw, want):
    assert c.freshness(raw, NOW) == want


def test_event_after_publication():
    assert c.event_after_publication("2026-12-30", "2026-12-23", "STABLE")
    assert not c.event_after_publication("2026-12-24", "2026-12-23", "STABLE")  # lệch múi giờ
    assert not c.event_after_publication("2026-12-30", "2026-12-23", "ANNOUNCED")


@pytest.mark.parametrize("text", ["Home Assistant 2026.12.0b3", "iOS 27 beta 2", "v2.0.0-rc.1",
                                  "Android Developer Preview", "bản thử nghiệm", "1.4.0-dev2"])
def test_beta_detected(text):
    assert c.is_beta(text)


@pytest.mark.parametrize("text", ["Home Assistant 2026.12.3", "ESPHome 2026.12", "Model 3b released"])
def test_stable_not_beta(text):
    assert not c.is_beta(text)


@pytest.mark.parametrize(("proposed", "title", "text", "want"), [
    ("STABLE", "App 2.0 beta 3", "The beta is released.", "BETA"),
    ("STABLE", "App 2.0", "App 2.0 is generally available.", "STABLE"),
    ("STABLE", "New app", "The company announced a new app.", "ANNOUNCED"),
    ("ON_SALE", "Watch", "The watch was announced today.", "ANNOUNCED"),
    ("ON_SALE", "Watch", "Preorders open today.", "PREORDER"),
    ("ON_SALE", "Watch", "The watch is available now for $199.", "ON_SALE"),
    ("SHIPPING", "Watch", "The watch goes on sale Friday.", "ON_SALE"),
    ("SHIPPING", "Watch", "It is now shipping.", "SHIPPING"),
    ("PREORDER", "Watch", "It was announced.", "ANNOUNCED")])
def test_release_state(proposed, title, text, want):
    assert c.verify_release_state(proposed, title, text, "product")[0] == want


@pytest.mark.parametrize(("claim", "states", "want"), [
    ("Hãng đã phát hành bản ổn định 2.0", {"BETA"}, "STABLE_VS_BETA"),
    ("Hãng đã phát hành bản ổn định 2.0", {"STABLE"}, ""),
    ("Chưa có bản ổn định", {"BETA"}, ""),
    ("Đồng hồ đã mở bán tại châu Á", {"ANNOUNCED"}, "ANNOUNCED_VS_SALE"),
    ("Đồng hồ đang bán tại châu Á", {"PREORDER"}, "ANNOUNCED_VS_SALE"),
    ("Đồng hồ đã mở bán tại châu Á", {"ON_SALE"}, "")])
def test_release_conflict(claim, states, want):
    assert c.release_conflict(claim, states) == want


@pytest.mark.parametrize(("url", "title", "hint", "want"), [
    ("https://www.nature.com/articles/s41586-026-1", "A result", "", "PEER_REVIEWED"),
    ("https://www.nature.com/articles/d41586-026-1", "A result", "", "COMMENTARY"),
    ("https://www.nature.com/articles/s41586-026-1", "News & Views: x", "", "COMMENTARY"),
    ("https://arxiv.org/abs/2612.1", "x", "", "PREPRINT"),
    ("https://phys.org/news/1", "x", "", "AGGREGATOR"),
    ("https://fccid.io/ABC", "x", "", "CERTIFICATION"),
    ("https://unknown-blog.example/x", "x", "", "UNKNOWN"),
    ("https://physics.mit.edu/x", "x", "", "OFFICIAL"),
    ("https://evil-nature.com/x", "x", "", "UNKNOWN"),
    ("https://nature.com.evil.example/x", "x", "", "UNKNOWN")])
def test_source_type(url, title, hint, want):
    assert c.source_type(url, title, hint) == want


@pytest.mark.parametrize("text", ["Cổ phiếu hãng chip tăng", "NASDAQ closed higher", "giá mục tiêu mới",
                                  "Shares jumped after the launch", "vốn hóa vượt mốc"])
def test_finance_rejected(text):
    assert c.finance_terms(text)


@pytest.mark.parametrize("text", ["Pin mới tăng 20% dung lượng", "Hãng công bố giá bán 199 USD",
                                  "Mô hình chia sẻ dữ liệu cảm biến", "a shared memory pool"])
def test_technical_text_is_not_finance(text):
    assert not c.finance_terms(text)


def test_vietnamese():
    assert c.is_vietnamese("Nhóm nghiên cứu công bố loại pin mới có tuổi thọ dài hơn")
    assert not c.is_vietnamese("The team published a new battery with a longer life span")


@pytest.mark.parametrize(("title", "want"), [
    ("EcoFlow TITAN power station $1,834 off at new low", True), ("Road to VR’s Favorite VR Games of 2026", True),
    ("[Infographic] From Smart TV to AI Screens", True), ("Chip Industry Technical Paper Roundup: Dec. 23", True),
    ("70 of our most helpful tips and prompts of 2026", True), ("Introducing OpenAI Voyager", False),
    ("NASA Sets Artemis III Short Stack Rollout", False), ("New battery keeps 80% of capacity at low temperature", False)])
def test_filler_titles(title, want):
    assert c.is_filler(title) is want
