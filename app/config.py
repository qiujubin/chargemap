# -*- coding: utf-8 -*-
"""全局配置：端口、路径、高德、限流、业务选项。支持 .env 覆盖。"""
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_env():
    """读取项目根目录的 .env（不覆盖已有环境变量）。"""
    path = os.path.join(BASE_DIR, ".env")
    if not os.path.isfile(path):
        return
    with open(path, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v


_load_env()

# ---- 服务 ----
HOST = os.environ.get("CHARGEMAP_HOST", "0.0.0.0")
PORT = int(os.environ.get("CHARGEMAP_PORT", "8510"))

# ---- 数据与产物 ----
DATA_DIR = os.environ.get("CHARGEMAP_DATA_DIR") or os.path.join(BASE_DIR, "data")
PHOTO_DIR = os.path.join(DATA_DIR, "photos")
EXPORT_DIR = os.path.join(BASE_DIR, "exports")
DB_PATH = os.path.join(DATA_DIR, "chargemap.db")

# ---- 高德开放平台（Web端 JS API 的 key 与安全密钥）----
# 密钥绝不进入前端：前端只通过 /_AMapService 代理访问需要密钥的服务
AMAP_KEY = os.environ.get("AMAP_KEY", "").strip()          # Web端(JS API)：地图加载 + JS API 内部调用
AMAP_SECRET = os.environ.get("AMAP_SECRET", "").strip()    # 上面这把 Key 的安全密钥
AMAP_WEB_KEY = os.environ.get("AMAP_WEB_KEY", "").strip()  # Web服务：后端手工 REST 调用（平台必须匹配）
# 搜索类（输入提示/POI 搜索）个人认证每月免费 5000 次；留余量到上限即停
SEARCH_MONTHLY_CAP = int(os.environ.get("SEARCH_MONTHLY_CAP", "4500"))

# ---- 管理员（首次启动且用户表为空时自动创建）----
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "").strip()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "").strip()

# ---- 上传 ----
PHOTO_MAX_BYTES = 5 * 1024 * 1024      # 原始上传上限
PHOTO_LONG_EDGE = 1600                 # 服务端重转码：长边像素
PHOTO_THUMB_EDGE = 360                 # 缩略图长边

# ---- 限流（进程内）：名称 -> (次数, 窗口秒) ----
RATE_LIMITS = {
    "register": (10, 3600),
    "login": (20, 900),
    "create_station": (100, 86400),
    "review": (50, 86400),
    "upload": (200, 86400),
    "proxy": (240, 60),
}

# ---- 业务选项（前端经 /api/config 拉取）----

# 评价标签：带 side-effect 的标签会同步更新站点状态
REVIEW_TAGS = [
    {"k": "corp_yes", "label": "企业账户可用", "corp": "yes"},
    {"k": "corp_no", "label": "企业账户不可用", "corp": "no"},
    {"k": "truck_ok", "label": "货车可进", "truck": "yes"},
    {"k": "truck_no", "label": "货车进不去", "truck": "no"},
    {"k": "park_free", "label": "免费停车", "parking": "free"},
    {"k": "park_paid", "label": "停车收费", "parking": "paid"},
    {"k": "open", "label": "正常营业", "status": "ok"},
    {"k": "closed", "label": "已关闭", "status": "closed"},
    {"k": "fast", "label": "充电快"},
    {"k": "queue", "label": "要排队"},
    {"k": "broken", "label": "有坏桩"},
    {"k": "occupied", "label": "被油车占位"},
    {"k": "h24", "label": "24小时"},
    {"k": "wc", "label": "有卫生间"},
]

CORP_OPTIONS = [
    {"k": "yes", "label": "可用"},
    {"k": "no", "label": "不可用"},
    {"k": "unknown", "label": "不确定"},
]

YES_NO_OPTIONS = [
    {"k": "yes", "label": "可以"},
    {"k": "no", "label": "不行"},
    {"k": "unknown", "label": "不确定"},
]

PARKING_OPTIONS = [
    {"k": "free", "label": "免费"},
    {"k": "paid", "label": "收费"},
    {"k": "unknown", "label": "不确定"},
]

BRAND_SUGGESTIONS = [
    "特来电", "星星充电", "国家电网", "云快充", "小桔充电", "快电",
    "南方电网", "蔚景", "能链智电", "依威能源", "其他/未知",
]

POWER_PRESETS = [30, 60, 80, 120, 180, 240]
