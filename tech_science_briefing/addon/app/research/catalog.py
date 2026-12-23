"""Danh mục cố định: 21 mục, 8 nhóm, truy vấn, RSS, tên miền. Lấy từ handoff.md V3.0."""

from __future__ import annotations

from dataclasses import dataclass

SECTIONS: dict[int, str] = {
    1: "Tóm lược",
    2: "Dòng thời gian 24 giờ",
    3: "Phân tích sâu 3 đến 5 chủ đề",
    4: "AI và mô hình mới",
    5: "AI lập trình, tác nhân và tự động hóa",
    6: "Bán dẫn và hạ tầng tính toán",
    7: "Robot và AI hiện thân",
    8: "Điện thoại, máy tính và phần cứng",
    9: "Nhà thông minh, Home Assistant và IoT",
    10: "Đồng hồ, vòng đeo và sức khỏe",
    11: "Kính thông minh AR/VR/XR",
    12: "Camera, máy ảnh và sáng tạo nội dung",
    13: "Xe điện, tự hành và giao thông",
    14: "Pin, lưu trữ và vật liệu",
    15: "Năng lượng và môi trường",
    16: "Y học, sinh học và công nghệ sinh học",
    17: "Vật lý, lượng tử, toán học và không gian",
    18: "Sản phẩm và sự kiện sắp ra mắt",
    19: "Xu hướng và lộ trình công nghệ",
    20: "Khuyến nghị ứng dụng",
    21: "Tự đánh giá và đối chiếu hoàn thành",
}
RESEARCH_SECTIONS = range(4, 19)
SCIENCE_SECTIONS = {14, 15, 16, 17}


@dataclass(frozen=True)
class Group:
    id: str
    name: str
    sections: tuple[int, ...]
    initial_queries: int  # số truy vấn tìm kiếm + API ở lượt đầu


# Tổng 38 truy vấn lượt đầu; R06 + R07 + R08 = 18 (47%), còn 10 truy vấn cho rà bổ sung.
GROUPS: dict[str, Group] = {g.id: g for g in (
    Group("R01", "AI và lập trình", (4, 5), 4),
    Group("R02", "Bán dẫn, điện thoại, máy tính", (6, 8, 18), 4),
    Group("R03", "Robot", (7,), 3),
    Group("R04", "Nhà thông minh và camera giám sát", (9, 12), 4),
    Group("R05", "Thiết bị đeo, kính, camera sáng tạo", (10, 11, 12, 18), 5),
    Group("R06", "Xe điện, pin, vật liệu, năng lượng", (13, 14, 15), 8),
    Group("R07", "Y học, sinh học, công nghệ sinh học", (16,), 5),
    Group("R08", "Vật lý, lượng tử, toán học, không gian", (17,), 5),
)}
# Mọi nhóm đều được nộp bằng chứng lộ trình sản phẩm cho mục 18.
COVERAGE_PAIRS = [(g.id, s) for g in GROUPS.values() for s in g.sections]


@dataclass(frozen=True)
class Query:
    group: str
    section: int
    text: str  # {my} = tháng năm hiện tại
    api: str = ""  # rỗng: dùng search provider; khác rỗng: tên API khoa học


def _q(group: str, section: int, *texts: str, api: str = "") -> list[Query]:
    return [Query(group, section, t, api) for t in texts]


# Trong mỗi mục, truy vấn đứng trước chạy ở lượt đầu; phần sau dành cho rà bổ sung và khắc phục.
QUERIES: list[Query] = [
    *_q("R01", 4, "new AI model release OpenAI Anthropic Google DeepMind Meta xAI {my}",
        "DeepSeek Qwen Z.ai Mistral new model weights benchmark {my}",
        "Microsoft AI multimodal model technical report {my}",
        "large language model independent evaluation context window {my}"),
    *_q("R01", 5, "AI coding agent release software engineering benchmark {my}",
        "AI agent computer use browser automation new version {my}",
        "coding agent regression testing long-running project memory {my}"),
    *_q("R02", 6, "Qualcomm Snapdragon X AMD Ryzen AI Intel Panther Lake NVIDIA AI PC announcement {my}",
        "HBM advanced packaging foundry process node technical {my}",
        "Apple Silicon chip NPU GPU benchmark {my}"),
    *_q("R02", 8, "Samsung Xiaomi Huawei Honor Oppo Vivo OnePlus Nothing Pixel phone launch {my}",
        "Apple iPhone Mac new hardware announced {my}",
        "smartphone laptop hands-on review battery test {my}"),
    *_q("R02", 18, "FCC TENAA 3C BIS certification upcoming phone {my}",
        "upcoming product launch event date official {my}"),
    *_q("R03", 7, "humanoid robot Tesla Optimus Figure Agility Unitree deployment {my}",
        "Boston Dynamics Apptronik Sanctuary XPENG robot autonomous success rate {my}",
        "robot teleoperation versus autonomous intervention rate study {my}"),
    *_q("R03", 7, "cat:cs.RO", "cat:cs.RO AND abs:humanoid", api="arxiv"),
    *_q("R04", 9, "Matter Thread Zigbee Z-Wave smart home update Aqara {my}",
        "Alexa Google Home Apple Home new feature local control {my}",
        "smart home security vulnerability camera MQTT {my}",
        "mmWave presence radar smoke fire detection local AI {my}"),
    *_q("R04", 12, "Reolink Hikvision Dahua EZVIZ IMOU security camera new {my}",
        "Hanet AI camera face recognition update {my}",
        "security camera firmware local processing release {my}"),
    *_q("R05", 10, "Garmin Oura WHOOP Amazfit Withings new device firmware {my}",
        "wearable heart rate accuracy validation study {my}",
        "Apple Watch Galaxy Watch racket sport pickleball tracking {my}"),
    *_q("R05", 11, "smart glasses Meta XREAL Rokid RayNeo Snap Google XR Samsung XR {my}",
        "Apple Vision AR glasses field of view weight battery {my}"),
    *_q("R05", 12, "DJI GoPro Insta360 new camera release {my}",
        "Canon Sony Nikon Fujifilm Panasonic camera announced {my}",
        "action camera overheating 4K60 continuous recording test {my}"),
    *_q("R05", 18, "FCC filing DJI GoPro Garmin Meta upcoming device {my}",
        "Bluetooth SIG Wi-Fi Alliance certification wearable glasses {my}"),
    *_q("R06", 13, "Tesla BYD Xiaomi Huawei CATL Rivian Lucid EV autonomous driving {my}",
        "robotaxi driverless safety data remote assistance {my}",
        "electric vehicle fast charging battery new model specifications {my}"),
    *_q("R06", 14, 'JOURNAL:"Nature Energy" OR JOURNAL:"Joule" OR JOURNAL:"Nature Materials"',
        '(TITLE:"solid-state battery" OR TITLE:"sodium-ion" OR TITLE:"lithium metal")',
        api="europepmc"),
    *_q("R06", 14, "solid-state sodium-ion battery energy density cycle life {my}",
        "grid energy storage battery commissioning technology {my}",
        "new electrode electrolyte material capacity retention cycles {my}"),
    *_q("R06", 15, "(TITLE:perovskite OR TITLE:fusion OR TITLE:\"carbon capture\" OR TITLE:hydrogen)",
        '(TITLE:"solar cell" OR TITLE:"wind energy" OR TITLE:biodiversity)', api="europepmc"),
    *_q("R06", 15, "nuclear fusion solar cell record efficiency {my}",
        "carbon capture hydrogen offshore wind technology milestone {my}",
        "climate environment technology new study {my}"),
    *_q("R07", 16, 'JOURNAL:"Nature Medicine" OR JOURNAL:"N Engl J Med" OR JOURNAL:"Lancet"',
        'JOURNAL:"Cell" OR JOURNAL:"Nat Biotechnol" OR JOURNAL:"Nat Cell Biol"',
        'TITLE:"randomized" AND (TITLE:trial)',
        'JOURNAL:"Proc Natl Acad Sci U S A"',
        'JOURNAL:"Nat Commun" AND (TITLE:gene OR TITLE:cell OR TITLE:protein)',
        api="europepmc"),
    *_q("R07", 16, "clinical trial results randomized published {my}",
        "gene editing cell therapy biotechnology breakthrough study {my}"),
    *_q("R08", 17, "cat:quant-ph", "cat:hep-ex", "cat:cond-mat.supr-con", "cat:math.NT",
        "cat:astro-ph.EP", api="arxiv"),
    *_q("R08", 17, "quantum computing error correction experiment published {my}",
        "NASA ESA mission update spacecraft {my}",
        "mathematics proof verified theorem {my}",
        "CERN particle physics measurement result {my}"),
    *_q("R08", 17, "Nature Physics", api="crossref"),
]


@dataclass(frozen=True)
class Feed:
    url: str
    group: str
    sections: tuple[int, ...]
    publisher: str
    source_type: str


# Mọi địa chỉ dưới đây đã trả HTTP 200 và có mục tin khi thử ngày 23/12/2026.
FEEDS: list[Feed] = [
    Feed("https://openai.com/news/rss.xml", "R01", (4, 5), "OpenAI", "OFFICIAL"),
    Feed("https://blog.google/technology/ai/rss/", "R01", (4, 5), "Google", "OFFICIAL"),
    Feed("https://huggingface.co/blog/feed.xml", "R01", (4, 5), "Hugging Face", "OFFICIAL"),
    Feed("https://github.blog/changelog/feed/", "R01", (5,), "GitHub", "OFFICIAL"),
    Feed("github:anthropics/claude-code", "R01", (5,), "Anthropic", "OFFICIAL"),
    Feed("github:openai/codex", "R01", (5,), "OpenAI", "OFFICIAL"),
    Feed("https://nvidianews.nvidia.com/releases.xml", "R02", (6,), "NVIDIA", "OFFICIAL"),
    Feed("https://semiengineering.com/feed/", "R02", (6,), "Semiconductor Engineering", "INDUSTRY"),
    Feed("https://www.trendforce.com/news/feed/", "R02", (6,), "TrendForce", "PRESS"),
    Feed("https://www.apple.com/newsroom/rss-feed.rss", "R02", (8, 18), "Apple", "OFFICIAL"),
    Feed("https://news.samsung.com/global/feed", "R02", (8, 18), "Samsung", "OFFICIAL"),
    Feed("https://www.androidauthority.com/feed/", "R02", (8, 18), "Android Authority", "INDUSTRY"),
    Feed("https://spectrum.ieee.org/feeds/topic/robotics.rss", "R03", (7,), "IEEE Spectrum", "PRESS"),
    Feed("https://blogs.nvidia.com/feed/", "R03", (7,), "NVIDIA", "OFFICIAL"),
    Feed("github:home-assistant/core", "R04", (9,), "Home Assistant", "OFFICIAL"),
    Feed("github:home-assistant/operating-system", "R04", (9,), "Home Assistant", "OFFICIAL"),
    Feed("github:home-assistant/supervisor", "R04", (9,), "Home Assistant", "OFFICIAL"),
    Feed("https://www.home-assistant.io/atom.xml", "R04", (9,), "Home Assistant", "OFFICIAL"),
    Feed("github:esphome/esphome", "R04", (9,), "ESPHome", "OFFICIAL"),
    Feed("github:blakeblackshear/frigate", "R04", (9, 12), "Frigate", "OFFICIAL"),
    Feed("github:Koenkk/zigbee2mqtt", "R04", (9,), "Zigbee2MQTT", "OFFICIAL"),
    Feed("https://csa-iot.org/feed/", "R04", (9,), "Connectivity Standards Alliance", "OFFICIAL"),
    Feed("https://www.dcrainmaker.com/feed", "R05", (10,), "DC Rainmaker", "INDUSTRY"),
    Feed("https://www.uploadvr.com/rss/", "R05", (11,), "UploadVR", "INDUSTRY"),
    Feed("https://www.roadtovr.com/feed/", "R05", (11,), "Road to VR", "INDUSTRY"),
    Feed("https://www.dpreview.com/feeds/news.xml", "R05", (12,), "DPReview", "INDUSTRY"),
    Feed("https://dronedj.com/feed/", "R05", (12, 18), "DroneDJ", "INDUSTRY"),
    Feed("https://www.bluetooth.com/feed/", "R05", (18, 10), "Bluetooth SIG", "OFFICIAL"),
    Feed("https://electrek.co/feed/", "R06", (13,), "Electrek", "INDUSTRY"),
    Feed("https://www.energy-storage.news/feed/", "R06", (14,), "Energy-Storage.news", "INDUSTRY"),
    Feed("https://www.nature.com/nenergy.rss", "R06", (14, 15), "Nature Energy", "PEER_REVIEWED"),
    Feed("https://www.nature.com/nmat.rss", "R06", (14,), "Nature Materials", "PEER_REVIEWED"),
    Feed("https://www.pv-magazine.com/feed/", "R06", (15,), "pv magazine", "INDUSTRY"),
    Feed("https://www.nature.com/nm.rss", "R07", (16,), "Nature Medicine", "PEER_REVIEWED"),
    Feed("https://www.nature.com/nbt.rss", "R07", (16,), "Nature Biotechnology", "PEER_REVIEWED"),
    Feed("https://www.cell.com/cell/current.rss", "R07", (16,), "Cell", "PEER_REVIEWED"),
    Feed("https://www.nature.com/nphys.rss", "R08", (17,), "Nature Physics", "PEER_REVIEWED"),
    Feed("https://www.nature.com/npjqi.rss", "R08", (17,), "npj Quantum Information", "PEER_REVIEWED"),
    Feed("https://feeds.aps.org/rss/recent/prl.xml", "R08", (17,), "Physical Review Letters", "PEER_REVIEWED"),
    Feed("https://www.nasa.gov/feed/", "R08", (17,), "NASA", "OFFICIAL"),
    Feed("https://www.esa.int/rssfeed/Our_Activities/Space_Science", "R08", (17,), "ESA", "OFFICIAL"),
    Feed("https://www.quantamagazine.org/feed/", "R08", (17,), "Quanta Magazine", "AGGREGATOR"),
]

# Từ khóa để xếp tin vào đúng mục khi một nguồn phục vụ nhiều mục.
SECTION_WORDS: dict[int, str] = {
    4: r"model|gpt|claude|gemini|llama|qwen|deepseek|mistral|multimodal|weights",
    5: r"cod(e|ing)|agent|copilot|codex|developer|workflow|automation|cli",
    6: r"chip|gpu|cpu|npu|semiconductor|foundry|hbm|wafer|packaging|silicon|data cent",
    8: r"phone|galaxy|iphone|pixel|laptop|macbook|tablet|ipad|display|foldable",
    9: r"home assistant|zigbee|z-wave|matter|thread|mqtt|esphome|smart home|supervisor|alexa",
    10: r"watch|band|ring|wearable|garmin|oura|whoop|heart rate|sleep|fitness",
    11: r"glasses|headset|xr|vr|ar\b|vision pro|quest",
    12: r"camera|lens|gimbal|drone|dji|gopro|insta360|nvr|frigate|video",
    13: r"\bev\b|electric|tesla|byd|vehicle|autonomous|robotaxi|charging",
    14: r"batter|electrolyte|cathode|anode|lithium|sodium|storage|material|alloy|polymer",
    15: r"solar|photovoltaic|wind|fusion|nuclear|hydrogen|carbon|climate|perovskite|emission",
    18: r"upcoming|leak|launch date|fcc|certification|pre-?order|roadmap|coming|unveil|tease",
}

_OFFICIAL = """openai.com anthropic.com deepmind.google blog.google microsoft.com meta.com x.ai
deepseek.com qwen.ai mistral.ai z.ai huggingface.co github.com github.blog nvidia.com amd.com
intel.com qualcomm.com apple.com samsung.com mi.com huawei.com honor.com oppo.com vivo.com
oneplus.com nothing.tech tsmc.com skhynix.com micron.com tesla.com figure.ai agilityrobotics.com
unitree.com sanctuary.ai apptronik.com xpeng.com bostondynamics.com home-assistant.io esphome.io
frigate.video csa-iot.org threadgroup.org aqara.com amazon.com garmin.com ouraring.com whoop.com
amazfit.com withings.com snap.com xreal.com rokid.com rayneo.com dji.com gopro.com insta360.com
canon.com sony.com nikon.com fujifilm.com panasonic.com skydio.com autelrobotics.com ezviz.com
imou.com dahuasecurity.com hanet.com reolink.com hikvision.com byd.com catl.com rivian.com
lucidmotors.com nasa.gov esa.int cern.ch iter.org nih.gov who.int fda.gov energy.gov nrel.gov"""
_JOURNALS = """nature.com science.org cell.com pnas.org thelancet.com nejm.org aps.org ieee.org
doi.org sciencedirect.com wiley.com acs.org rsc.org springer.com iop.org jamanetwork.com bmj.com
plos.org europepmc.org"""
_PRESS = """reuters.com bloomberg.com nikkei.com wsj.com theinformation.com apnews.com digitimes.com
trendforce.com counterpointresearch.com canalys.com idc.com spectrum.ieee.org bbc.com ft.com
nytimes.com technologyreview.com theverge.com arstechnica.com"""
_CERT = "fcc.gov fccid.io tenaa.com.cn bis.gov.in bluetooth.com wi-fi.org cqc.com.cn"
_PREPRINT = "arxiv.org biorxiv.org medrxiv.org chemrxiv.org researchsquare.com ssrn.com"
_AGGREGATOR = """phys.org medicalxpress.com techxplore.com eurekalert.org sciencedaily.com
quantamagazine.org newatlas.com interestingengineering.com livescience.com news.mit.edu"""
_RUMOR = """gsmarena.com 9to5mac.com 9to5google.com macrumors.com wccftech.com notebookcheck.net
sammobile.com weibo.com reddit.com x.com twitter.com"""

DOMAIN_TYPES: dict[str, str] = {}
for _names, _kind in ((_OFFICIAL, "OFFICIAL"), (_JOURNALS, "PEER_REVIEWED"), (_PRESS, "PRESS"),
                      (_CERT, "CERTIFICATION"), (_PREPRINT, "PREPRINT"),
                      (_AGGREGATOR, "AGGREGATOR"), (_RUMOR, "INDUSTRY")):
    DOMAIN_TYPES.update(dict.fromkeys(_names.split(), _kind))

SOURCE_LABELS = {
    "OFFICIAL": "Chính thức", "PEER_REVIEWED": "Tạp chí phản biện", "PREPRINT": "Bản thảo",
    "CERTIFICATION": "Chứng nhận", "PRESS": "Báo chí", "INDUSTRY": "Nguồn ngành",
    "AGGREGATOR": "Nguồn thứ cấp", "COMMENTARY": "Bài bình luận", "RUMOR": "Tin đồn",
    "UNKNOWN": "Chưa phân loại",
}
PRIMARY_TYPES = {"OFFICIAL", "PEER_REVIEWED", "PREPRINT", "CERTIFICATION"}
# Loại nguồn không được coi là công trình gốc.
SECONDARY_TYPES = {"AGGREGATOR", "COMMENTARY"}
WEAK_TYPES = {"RUMOR", "UNKNOWN"}

COVERAGE_LABELS = {
    "SUFFICIENT_EVIDENCE": "ĐỦ BẰNG CHỨNG",
    "REVIEWED_NO_QUALIFYING_NEWS": "ĐÃ RÀ SOÁT KHÔNG CÓ TIN ĐỦ CHUẨN",
    "MISSING_REVIEW": "THIẾU RÀ SOÁT",
}
RELEASE_LABELS = {
    "RUMOR": "Tin đồn", "ANNOUNCED": "Đã công bố", "PREORDER": "Nhận đặt trước",
    "ON_SALE": "Đã mở bán", "SHIPPING": "Đang giao hàng", "BETA": "Bản thử nghiệm",
    "STABLE": "Bản ổn định", "PROPOSAL": "Đề xuất chưa phát hành", "PROTOTYPE": "Nguyên mẫu",
    "CERTIFIED": "Hồ sơ chứng nhận", "PRODUCTION_CHANGE": "Thay đổi sản xuất",
    "RESEARCH": "Kết quả nghiên cứu", "UNKNOWN": "Chưa rõ",
}
