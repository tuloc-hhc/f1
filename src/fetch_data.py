"""抓取 2026 賽程與賽道座標，輸出至 data/calendar_2026.csv。

執行（在專案根目錄）：
    .\\.venv\\Scripts\\python.exe src\\fetch_data.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import requests

# 讓 `python src/fetch_data.py` 也能 import 根目錄的 config
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402

COLUMNS = [
    "round",
    "race_name",
    "circuit_id",
    "circuit",
    "locality",
    "country",
    "lat",
    "lon",
    "date",
    "landmass",
]


def load_calendar(path: Path = config.CALENDAR_CSV) -> pd.DataFrame:
    """讀取賽程 CSV（依 round 排序），date 轉為 datetime。"""
    df = pd.read_csv(path)
    df["date"] = pd.to_datetime(df["date"])
    return df.sort_values("round").reset_index(drop=True)


def fetch_races(url: str = config.JOLPICA_API_URL) -> list[dict]:
    """從 Jolpica API 取得賽季所有分站的原始資料。"""
    resp = requests.get(
        url,
        params={"limit": 100},
        headers={"User-Agent": "f1-logistics-analysis"},
        timeout=config.HTTP_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    return resp.json()["MRData"]["RaceTable"]["Races"]


def races_to_dataframe(races: list[dict]) -> pd.DataFrame:
    """把 API 回傳的 JSON 整理成表格，並標上 landmass。"""
    rows = []
    for race in races:
        circuit = race["Circuit"]
        loc = circuit["Location"]
        country = loc["country"]
        rows.append(
            {
                "round": int(race["round"]),
                "race_name": race["raceName"],
                "circuit_id": circuit["circuitId"],
                "circuit": circuit["circuitName"],
                "locality": loc["locality"],
                "country": country,
                "lat": float(loc["lat"]),
                "lon": float(loc["long"]),
                "date": race["date"],
                "landmass": config.LANDMASS_BY_COUNTRY.get(country, "UNKNOWN"),
            }
        )
    df = pd.DataFrame(rows, columns=COLUMNS).sort_values("round").reset_index(drop=True)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    return df


def validate(df: pd.DataFrame) -> list[str]:
    """基本檢查，回傳問題清單（空清單代表沒問題）。"""
    problems = []
    if df.empty:
        problems.append("沒有任何分站資料")
        return problems
    if df["round"].duplicated().any():
        problems.append("round 有重複")
    if df[["lat", "lon"]].isna().any().any():
        problems.append("有分站缺少經緯度")
    unknown = df.loc[df["landmass"] == "UNKNOWN", "country"].unique()
    if len(unknown):
        problems.append(
            "以下國家不在 config.LANDMASS_BY_COUNTRY，請補上：" + ", ".join(unknown)
        )
    dates = pd.to_datetime(df["date"])
    if not dates.is_monotonic_increasing:
        problems.append("日期順序與 round 不一致")
    return problems


def main() -> int:
    print(f"抓取 {config.SEASON} 賽程：{config.JOLPICA_API_URL}")
    try:
        races = fetch_races()
    except (requests.RequestException, KeyError, ValueError) as exc:
        print(f"抓取失敗：{exc}")
        print(f"未覆寫既有檔案；也可手動整理 {config.CALENDAR_CSV}")
        return 1

    df = races_to_dataframe(races)
    problems = validate(df)

    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(config.CALENDAR_CSV, index=False, encoding="utf-8")

    print(f"已寫入 {len(df)} 站 → {config.CALENDAR_CSV}")
    print(df[["round", "race_name", "country", "date", "landmass"]].to_string(index=False))

    if problems:
        print("\n⚠ 需要檢查：")
        for p in problems:
            print(f"  - {p}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
