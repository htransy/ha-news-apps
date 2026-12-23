"""Kế hoạch nghiên cứu cố định theo handoff.md: mô-đun, dữ liệu bắt buộc, độ mới, mã HANDOFF, cổng."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DataKey:
    key: str
    label: str
    module: str
    code: str
    criterion: int
    unit: str = ""
    lo: float = 0.0
    hi: float = 0.0  # hi > 0: bắt buộc là số trong khoảng hợp lý (bắt lỗi đơn vị)
    freshness: str = "latest"  # session | days4 | news | latest
    critical: bool = True  # thiếu là lỗi trọng yếu, dù đã chứng minh ba hướng
    required: bool = True  # thiếu mà không có hồ sơ ba hướng là lỗi

    @property
    def numeric(self) -> bool:
        return self.hi > 0


@dataclass(frozen=True)
class Module:
    key: str
    title: str
    parts: tuple[int, ...]
    codes: tuple[str, ...]
    criteria: tuple[int, ...]
    sources: str
    alt_a: str
    alt_b: str
    done: str
    ask: str


M: tuple[Module, ...] = (
    Module(
        "market",
        "Thị trường chứng khoán Việt Nam",
        (5,),
        ("H-20261110-03",),
        (7,),
        "HOSE, HNX, VSDC",
        "CafeF, Vietstock, FireAnt, bản tin phiên của công ty chứng khoán",
        "Trang lịch sử giao dịch theo ngày, truy vấn tiếng Anh 'VN-Index close foreign net'",
        "Có chỉ số, độ rộng, thanh khoản, khối ngoại, phạm vi khớp lệnh/thỏa thuận và chuỗi 5 đến 10 phiên",
        "VN-Index, VN30, HNX-Index, UPCoM; số mã tăng/giảm/đứng giá; giá trị khớp lệnh và thỏa thuận; khối ngoại theo sàn; "
        "tự doanh; mã đóng góp; ngành; chuỗi 5 đến 10 phiên; hỗ trợ/kháng cự có nguồn",
    ),
    Module(
        "stocks",
        "ACB, HPG và danh sách cổ phiếu",
        (6,),
        ("H-20261110-01",),
        (7,),
        "HOSE, VSDC, công bố của ACB và HPG",
        "CafeF, Vietstock, báo cáo công ty chứng khoán",
        "Trang lịch sử giá theo ngày, báo cáo tài chính quý dạng PDF",
        "Có giá đóng cửa ACB và HPG đúng phiên, chỉ tiêu định giá, trạng thái quyền và cổ tức; thêm 3 đến 8 mã đủ dữ liệu",
        "Giá đóng cửa, cao/thấp 1 tháng và 1 năm, vốn hóa, EPS bốn quý, giá trị sổ sách/cp, P/E, P/B, ROE, ROA, tăng trưởng; "
        "ACB: NIM, nợ xấu, bao phủ, CAR, CASA; HPG: biên gộp, EV/EBITDA, nợ ròng/EBITDA; quyền, cổ tức, cổ phiếu thưởng từ "
        "ngày mua ghi trong đặc tả",
    ),
    Module(
        "hedge",
        "Vàng, dầu, tỷ giá, lợi suất, lãi suất",
        (4,),
        ("H-20261110-02", "H-20261111-02"),
        (8,),
        "SJC, Ngân hàng Nhà nước, Vietcombank, Treasury, CME, ICE",
        "DOJI, báo tài chính có giờ cập nhật",
        "Truy vấn tiếng Anh theo tháng hợp đồng, trang lịch sử giá theo ngày",
        "Mỗi giá có ngày, giờ, loại giá, đơn vị; dầu có tháng hợp đồng",
        "Vàng giao ngay USD/oz; SJC mua và bán (đồng/lượng); tỷ giá trung tâm; tỷ giá ngân hàng mua và bán; Brent và WTI kèm "
        "tháng hợp đồng; lợi suất Mỹ 2 và 10 năm; DXY; lãi suất Việt Nam",
    ),
    Module(
        "macro",
        "Kinh tế toàn cầu và Việt Nam",
        (2, 3),
        ("H-20261124-01",),
        (2,),
        "Fed, BEA, BLS, ECB, Eurostat, BOJ, NBS Trung Quốc, Cục Thống kê Việt Nam",
        "Reuters, AP, Bloomberg, báo kinh tế lớn",
        "Truy vấn theo tên báo cáo và kỳ, thông cáo gốc dạng PDF",
        "Có số liệu đúng kỳ của Mỹ, EU, Trung Quốc, Nhật Bản, ASEAN và Việt Nam, có hàm ý Việt Nam",
        "Lạm phát, tăng trưởng, việc làm, chính sách tiền tệ, thuế quan, thương mại từng nền kinh tế; vĩ mô Việt Nam mới nhất",
    ),
    Module(
        "geo",
        "Địa chính trị, quân sự và thời sự quốc tế",
        (2,),
        ("H-20261110-06",),
        (5,),
        "Liên Hợp Quốc, cơ quan chính phủ liên quan",
        "Reuters, AP, AFP, BBC",
        "Tìm riêng từng điểm nóng, đổi ngôn ngữ, đối chiếu nguồn hai phía",
        "Có 4 đến 6 diễn biến, đào sâu 2 đến 3, mỗi điểm nóng có nguồn độc lập",
        "Tìm RIÊNG từng cụm: Nga và Ukraine; Israel, Gaza, Lebanon, Syria, Iran; Biển Đỏ và Yemen; Đài Loan; Biển Đông; "
        "Triều Tiên; Ấn Độ và Pakistan; trừng phạt, thuế quan, đàm phán. Chỉ ở cấp chiến lược",
    ),
    Module(
        "policy",
        "Chính trị, pháp lý, xã hội và dư luận Việt Nam",
        (3,),
        ("H-20261111-01",),
        (6,),
        "chinhphu.vn, quochoi.vn, cổng thông tin các bộ, Công báo",
        "Báo Nhân Dân, TTXVN, VnExpress, Tuổi Trẻ",
        "Tìm theo số văn bản, tên dự thảo, hồ sơ thẩm định",
        "Có 5 đến 8 diễn biến, có văn bản gốc, phân biệt dự thảo và hiệu lực; 2 đến 4 hồ sơ dư luận",
        "Lãnh đạo, nhân sự, ngoại giao; nghị định, thông tư; tín dụng, thuế, ngân sách; vụ án kinh tế; giáo dục, y tế, lao động; "
        "giao thông, môi trường; hồ sơ dư luận cần xác thực",
    ),
    Module(
        "textile",
        "Dệt may, thương mại và chuỗi cung ứng",
        (7,),
        ("H-20261124-02",),
        (8,),
        "OTEXA, Eurostat, Hải quan Việt Nam, Cục Thống kê, VITAS, USTR",
        "Báo ngành dệt may, công bố doanh nghiệp",
        "Truy vấn tiếng Anh theo kỳ, dữ liệu PX/PTA/MEG và cước vận tải",
        "Có số liệu có kỳ về nhu cầu Mỹ/EU, thương mại, nguyên liệu hoặc vận tải",
        "Bán lẻ và nhập khẩu may mặc Mỹ/EU, tồn kho, đơn hàng, thuế, xuất xứ, EVFTA, PX, PTA, MEG, polyester, cước vận tải",
    ),
    Module(
        "hanoi",
        "Hà Nội, hạ tầng, metro, đường sắt, TOD, giao thông xanh, hành chính",
        (8,),
        ("H-20261110-04",),
        (9,),
        "hanoi.gov.vn, Bộ Xây dựng, chủ đầu tư, chinhphu.vn",
        "Hà Nội Mới, Kinh tế & Đô thị, VnExpress",
        "Tìm theo số quyết định, tên dự án, tên nhà thầu",
        "Ma trận 3 đến 5 dự án có pháp lý, vốn, GPMB, tái định cư, nhà thầu, tiến độ, giải ngân, mốc",
        "Cầu Trần Hưng Đạo, Tứ Liên, Ngọc Hồi, Thượng Cát, Vân Phúc, Hồng Hà, Mễ Sở; ven sông Hồng; các vành đai; quy hoạch 100 "
        "năm; metro 2, 2A, 3, 5; đường sắt tốc độ cao; TOD; giao thông xanh; sáp nhập phường",
    ),
    Module(
        "education",
        "Hồ sơ mở: chương trình giáo dục nước ngoài",
        (3,),
        ("H-20261111-01",),
        (6,),
        "Bộ Giáo dục và Đào tạo, Bộ Tư pháp, Công báo",
        "VnExpress ngày 03/12/2026, báo giáo dục",
        "Tìm theo Điều 16, 17, 51, 52 của dự thảo tháng 10/2026; Nghị định 86/2018 và 124/2024",
        "Có trạng thái pháp lý gần nhất có ngày và nguồn",
        "Trạng thái dự thảo nghị định; phạm vi độc lập/tích hợp; chuyển tiếp; cơ chế Hà Nội (Luật Thủ đô 02/2026/QH16, Quyết định 96/2026/QĐ-UBND, Kế hoạch 4071/KH-SGDĐT)",
    ),
)
MODULES = {m.key: m for m in M}

_K = DataKey
D: tuple[DataKey, ...] = (
    _K("vn_index", "VN-Index đóng cửa", "market", "H-20261110-03", 7, "điểm", 300, 10000, "session"),
    _K("vn30", "VN30 đóng cửa", "market", "H-20261110-03", 7, "điểm", 300, 10000, "session", critical=False),
    _K("breadth", "Độ rộng thị trường", "market", "H-20261110-03", 7, freshness="session"),
    _K("liquidity", "Thanh khoản và phạm vi", "market", "H-20261110-03", 7, freshness="session"),
    _K("foreign_flow", "Khối ngoại", "market", "H-20261110-03", 7, freshness="session"),
    _K("prop_trading", "Tự doanh", "market", "H-20261110-03", 7, freshness="session", critical=False),
    _K("acb_close", "Giá đóng cửa ACB", "stocks", "H-20261110-01", 7, "đồng/cổ phiếu", 3000, 300000, "session"),
    _K("hpg_close", "Giá đóng cửa HPG", "stocks", "H-20261110-01", 7, "đồng/cổ phiếu", 3000, 300000, "session"),
    _K("corporate_rights", "Quyền, cổ tức, phí, thuế của ACB và HPG", "stocks", "H-20261110-01", 7),
    _K("acb_eps_ttm", "EPS bốn quý ACB", "stocks", "H-20261110-01", 7, "đồng/cổ phiếu", 1, 100000, critical=False, required=False),
    _K("acb_bvps", "Giá trị sổ sách/cp ACB", "stocks", "H-20261110-01", 7, "đồng/cổ phiếu", 1, 500000, critical=False, required=False),
    _K("hpg_eps_ttm", "EPS bốn quý HPG", "stocks", "H-20261110-01", 7, "đồng/cổ phiếu", 1, 100000, critical=False, required=False),
    _K("hpg_bvps", "Giá trị sổ sách/cp HPG", "stocks", "H-20261110-01", 7, "đồng/cổ phiếu", 1, 500000, critical=False, required=False),
    _K("gold_world", "Vàng quốc tế giao ngay", "hedge", "H-20261110-02", 8, "USD/oz", 500, 30000, "days4"),
    _K("sjc_buy", "SJC mua vào", "hedge", "H-20261110-02", 8, "đồng/lượng", 3e7, 1e9, "days4"),
    _K("sjc_sell", "SJC bán ra", "hedge", "H-20261110-02", 8, "đồng/lượng", 3e7, 1e9, "days4"),
    _K("usdvnd_central", "Tỷ giá trung tâm", "hedge", "H-20261110-02", 8, "đồng/USD", 15000, 60000, "days4"),
    _K("usdvnd_bank_buy", "Tỷ giá ngân hàng mua", "hedge", "H-20261110-02", 8, "đồng/USD", 15000, 60000, "days4", critical=False),
    _K("usdvnd_bank_sell", "Tỷ giá ngân hàng bán", "hedge", "H-20261110-02", 8, "đồng/USD", 15000, 60000, "days4"),
    _K("brent", "Dầu Brent", "hedge", "H-20261111-02", 8, "USD/thùng", 5, 400, "days4"),
    _K("wti", "Dầu WTI", "hedge", "H-20261111-02", 8, "USD/thùng", 5, 400, "days4"),
    _K("ust2y", "Lợi suất Mỹ 2 năm", "hedge", "H-20261111-02", 8, "%", 0.01, 25, "days4", critical=False),
    _K("ust10y", "Lợi suất Mỹ 10 năm", "hedge", "H-20261111-02", 8, "%", 0.01, 25, "days4", critical=False),
    _K("macro_global", "Vĩ mô chính thức quốc tế", "macro", "H-20261124-01", 2),
    _K("macro_vn", "Vĩ mô Việt Nam", "macro", "H-20261124-01", 2),
    _K("intl_news", "Tin quốc tế trọng điểm đa nguồn", "geo", "H-20261110-06", 5, freshness="news"),
    _K("vn_policy", "Hồ sơ chính sách trọng điểm Việt Nam", "policy", "H-20261111-01", 6),
    _K("hotspot", "Điểm nóng dư luận", "policy", "H-20261111-01", 6, critical=False),
    _K("education", "Hồ sơ chương trình giáo dục nước ngoài", "education", "H-20261111-01", 6),
    _K("textile", "Dữ liệu dệt may, chuỗi cung ứng", "textile", "H-20261124-02", 8),
    _K("hanoi_project", "Dự án Hà Nội (3 đến 5 dự án)", "hanoi", "H-20261110-04", 9),
    _K("metro_rail", "Metro, đường sắt, TOD", "hanoi", "H-20261110-04", 9, critical=False),
    _K("green_transport", "Giao thông xanh", "hanoi", "H-20261110-04", 9, critical=False),
    _K("admin_boundary", "Địa giới và hành chính", "hanoi", "H-20261110-04", 9, critical=False),
)
DATA = {d.key: d for d in D}


def keys_for(module: str) -> list[DataKey]:
    return [d for d in D if d.module == module]
