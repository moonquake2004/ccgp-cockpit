from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
DETAIL_DIR = DATA_DIR / "details"
DB_PATH = DATA_DIR / "ccgp.db"
LIST_JSON = DATA_DIR / "list_index.json"
OUTPUT_DIR = ROOT_DIR / "outputs"
REPORT_HTML = OUTPUT_DIR / "ccgp_sample_cockpit.html"
VENDOR_DIR = ROOT_DIR / "vendor"

BASE_URL = "http://www.ccgp.gov.cn"

# 官方 HTTP 静态中央公告栏目（共 9 个实测可用 2026 栏目，零验证码、无搜索频控）
CHANNELS = {
    "公开招标": "cggg/zygg/gkzb",
    "中标公告": "cggg/zygg/zbgg",
    "成交公告": "cggg/zygg/cjgg",
    "更正公告": "cggg/zygg/gzgg",
    "询价公告": "cggg/zygg/xjgg",
    "竞争性谈判": "cggg/zygg/jzxtpgg",
    "单一来源": "cggg/zygg/dylygg",
    "资格预审": "cggg/zygg/zgysgg",
    "其他公告": "cggg/zygg/qtgg",
}

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
