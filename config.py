"""所有參數假設集中於此，方便做敏感度分析。

以下數字為合理推估，並非 F1 或車隊公開的實際數據。
"""

from pathlib import Path

# ── 路徑 ──────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CALENDAR_CSV = DATA_DIR / "calendar_2026.csv"

# ── 資料來源 ──────────────────────────────────────────
SEASON = 2026
JOLPICA_API_URL = f"https://api.jolpi.ca/ergast/f1/{SEASON}.json"

# ── 場地作業時間（天）────────────────────────────────
TEARDOWN_DAYS = 1  # 拆場時間
SETUP_DAYS_CRITICAL = 1        # 關鍵貨物進駐組裝（維修區已由先遣人員搭好）
SETUP_DAYS_INFRASTRUCTURE = 2  # 基礎設施搭建

# ── 卡車 ──────────────────────────────────────────────
TRUCK_KM_PER_DAY = 800      # 每天行駛距離
TRUCK_MAX_DISTANCE_KM = 2500  # 單段距離上限（以公路距離計）
ROAD_DETOUR_FACTOR = 1.45     # 公路距離 = 大圓距離 × 此係數（含繞行與地形因素）

# ── 空運 ──────────────────────────────────────────────
AIR_SPEED_KMH = 800        # 貨機巡航速度（用來估算飛行時間）
AIR_HANDLING_DAYS = 2      # 裝卸與通關

# ── 海運 ──────────────────────────────────────────────
SEA_KM_PER_DAY = 600       # 每天航行距離
SEA_PORT_DAYS = 5          # 港口作業

# ── 運輸方式 ──────────────────────────────────────────
MODE_SEA = "海運"
MODE_TRUCK = "卡車"
MODE_AIR = "空運"

# 依成本由低到高的檢查順序
MODE_ORDER_INFRASTRUCTURE = [MODE_SEA, MODE_TRUCK, MODE_AIR]  # 基礎設施
MODE_ORDER_CRITICAL = [MODE_TRUCK, MODE_AIR]                  # 關鍵貨物跳過海運

# ── 風險標示 ──────────────────────────────────────────
TIGHT_MARGIN_DAYS = 2  # 時間餘裕低於此值視為「緊繃」

# ── 運費（USD / 噸·km，粗略推估）─────────────────────
COST_USD_PER_TONNE_KM = {
    MODE_SEA: 0.02,
    MODE_TRUCK: 0.08,
    MODE_AIR: 0.50,
}

# ── 無法直接走海運的站（以 circuit_id 為鍵）──────────
# 海運先到轉運港，再以卡車接駁（卡車段同樣受 TRUCK_MAX_DISTANCE_KM 限制）。
SEA_INACCESSIBLE = {
    # 巴庫在裡海旁，大洋船無法直達 → 黑海波季港轉卡車
    "baku": {"port": "波季港（喬治亞）", "lat": 42.1462, "lon": 41.6719},
    # 內陸國 → 斯洛維尼亞科佩爾港（中歐內陸國家的主要出海港）轉卡車
    "red_bull_ring": {"port": "科佩爾港（斯洛維尼亞）", "lat": 45.5469, "lon": 13.7294},
    "hungaroring": {"port": "科佩爾港（斯洛維尼亞）", "lat": 45.5469, "lon": 13.7294},
}

# ── 貨物類型 ──────────────────────────────────────────
CARGO_CRITICAL = "關鍵貨物"        # 賽車、引擎、工具
CARGO_INFRASTRUCTURE = "基礎設施"  # 維修區設備、家具

# ── 交替運送 ──────────────────────────────────────────
INFRASTRUCTURE_SETS = 2  # 基礎設施可交替使用的套數（A、B 套）
# 尚未使用的備用設備放在車隊基地（多數車隊位於英國，以銀石附近為代表）
HOME_BASE = {
    "name": "車隊基地（英國）",
    "lat": 52.07,
    "lon": -1.02,
    "landmass": "Eurasia",
}
SPARE_SET_LEAD_DAYS = 30  # 備用設備最早可在開幕戰前幾天從基地出發

# ── 碳排放係數（選用，kg CO2 / 噸·km，粗略估計）────
EMISSION_FACTORS = {
    MODE_SEA: 0.015,
    MODE_TRUCK: 0.1,
    MODE_AIR: 0.6,
}

# ── 地理 ──────────────────────────────────────────────
EARTH_RADIUS_KM = 6371.0

# ── 陸路相連區塊（landmass）────────────────────────────
# 同一區塊內的兩站才可能走卡車（另需符合 TRUCK_MAX_DISTANCE_KM）。
# 以「卡車實際能否開到」分組，而非洲別：
#   - 英國經英法海底隧道接歐陸 → 歐亞
#   - 巴林經法赫德國王大橋接沙烏地 → 歐亞
#   - 新加坡經馬來西亞接亞洲大陸 → 歐亞
#   - 日本為島嶼 → 獨立
#   - 南美與北美間有達里恩地峽，無公路 → 分開
# 鍵為 Jolpica API 回傳的 country 字串。
LANDMASS_BY_COUNTRY = {
    # 歐亞大陸（含中東、東南亞）
    "UK": "Eurasia",
    "Monaco": "Eurasia",
    "Spain": "Eurasia",
    "Austria": "Eurasia",
    "Belgium": "Eurasia",
    "Hungary": "Eurasia",
    "Netherlands": "Eurasia",
    "Italy": "Eurasia",
    "Azerbaijan": "Eurasia",
    "Saudi Arabia": "Eurasia",
    "Bahrain": "Eurasia",
    "Qatar": "Eurasia",
    "UAE": "Eurasia",
    "Singapore": "Eurasia",
    "Malaysia": "Eurasia",
    "China": "Eurasia",
    # 島嶼／獨立大陸
    "Japan": "Japan",
    "Australia": "Australia",
    # 美洲
    "USA": "NorthAmerica",
    "United States": "NorthAmerica",
    "Canada": "NorthAmerica",
    "Mexico": "NorthAmerica",
    "Brazil": "SouthAmerica",
}

# ── 顯示用中文站名（以 circuit_id 為鍵；未列出者沿用英文名）──
CIRCUIT_LABELS_ZH = {
    "albert_park": "澳洲",
    "shanghai": "中國",
    "suzuka": "日本",
    "miami": "邁阿密",
    "villeneuve": "加拿大",
    "monaco": "摩納哥",
    "catalunya": "巴塞隆納",
    "red_bull_ring": "奧地利",
    "silverstone": "英國",
    "spa": "比利時",
    "hungaroring": "匈牙利",
    "zandvoort": "荷蘭",
    "monza": "義大利",
    "madring": "馬德里",
    "baku": "亞塞拜然",
    "sepang": "馬來西亞",
    "marina_bay": "新加坡",
    "americas": "奧斯汀",
    "rodriguez": "墨西哥",
    "interlagos": "巴西",
    "vegas": "拉斯維加斯",
    "losail": "卡達",
    "yas_marina": "阿布達比",
}
HOME_BASE_LABEL_ZH = "英國基地"

# ── 抓取設定 ──────────────────────────────────────────
HTTP_TIMEOUT_SECONDS = 30
