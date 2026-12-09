"""距離計算（大圓距離 / Haversine）。

執行（在專案根目錄）可檢視實際賽程各段距離：
    .\\.venv\\Scripts\\python.exe src\\distance.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from src.fetch_data import load_calendar  # noqa: E402


def haversine_km(lat1, lon1, lat2, lon2):
    """兩點間大圓距離（km）。可接受純量或 numpy 陣列（會 broadcast）。"""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return 2 * config.EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def road_distance_km(great_circle_km):
    """估計公路距離 = 大圓距離 × ROAD_DETOUR_FACTOR（含繞行與地形因素）。"""
    return great_circle_km * config.ROAD_DETOUR_FACTOR


def distance_matrix(calendar: pd.DataFrame) -> pd.DataFrame:
    """所有分站兩兩之間的距離矩陣（km），行列索引皆為 round。"""
    lat = calendar["lat"].to_numpy()
    lon = calendar["lon"].to_numpy()
    matrix = haversine_km(lat[:, None], lon[:, None], lat[None, :], lon[None, :])
    idx = calendar["round"].to_numpy()
    return pd.DataFrame(matrix, index=idx, columns=idx)


def leg_distances(calendar: pd.DataFrame) -> pd.DataFrame:
    """依 calendar 的列順序，計算相鄰兩站的轉場距離。

    傳入重新排序過的 calendar（例如最佳化賽程）也適用。
    """
    a = calendar.iloc[:-1].reset_index(drop=True)
    b = calendar.iloc[1:].reset_index(drop=True)
    return pd.DataFrame(
        {
            "from_round": a["round"],
            "to_round": b["round"],
            "from_race": a["race_name"],
            "to_race": b["race_name"],
            "from_date": a["date"],
            "to_date": b["date"],
            "from_landmass": a["landmass"],
            "to_landmass": b["landmass"],
            "distance_km": haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]).round(1),
        }
    ).assign(road_km=lambda d: road_distance_km(d["distance_km"]).round(1))


def total_distance_km(calendar: pd.DataFrame) -> float:
    """依 calendar 的列順序，計算整季總移動距離（km）。"""
    return float(leg_distances(calendar)["distance_km"].sum())


def _self_check() -> None:
    """用已知距離驗證公式。"""
    # 倫敦市中心 → 巴黎市中心，約 344 km
    d = float(haversine_km(51.5074, -0.1278, 48.8566, 2.3522))
    assert abs(d - 344) < 5, d
    # 同一點距離為 0、對稱性
    assert float(haversine_km(10, 20, 10, 20)) == 0
    assert np.isclose(haversine_km(1, 2, 3, 4), haversine_km(3, 4, 1, 2))
    print(f"自我檢查通過：倫敦 → 巴黎 = {d:.1f} km")


def main() -> None:
    _self_check()
    calendar = load_calendar()
    legs = leg_distances(calendar)

    matrix = distance_matrix(calendar)
    assert np.allclose(matrix, matrix.T) and np.allclose(np.diag(matrix), 0)

    print(f"\n{config.SEASON} 實際賽程：{len(calendar)} 站、{len(legs)} 段轉場")
    print(
        legs[["from_round", "to_round", "from_race", "to_race", "distance_km", "road_km"]]
        .to_string(index=False)
    )
    print(f"\n總移動距離：{total_distance_km(calendar):,.0f} km")


if __name__ == "__main__":
    main()
