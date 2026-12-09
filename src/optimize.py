"""賽程最佳化：最近鄰居法（Nearest Neighbor）+ 2-opt，首站與末站固定。

只以大圓距離為目標（見 README「限制」）。最佳化後的賽程沿用實際賽季的
比賽日期（同樣 23 個週末），只重新安排每個週末在哪一站舉行，
再交給 transport.py 計算運輸方式、可行性與成本。

執行（在專案根目錄）：
    .\\.venv\\Scripts\\python.exe src\\optimize.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from src.distance import distance_matrix, total_distance_km  # noqa: E402
from src.fetch_data import load_calendar  # noqa: E402
from src.transport import plan_season, summarize  # noqa: E402


# ── 路線演算法（以位置索引運作）──────────────────────


def route_length(route: list[int], dist: np.ndarray) -> float:
    return float(sum(dist[a, b] for a, b in zip(route, route[1:])))


def nearest_neighbor(dist: np.ndarray, start: int, end: int) -> list[int]:
    """從 start 出發，每次走到最近的未訪問站，最後接到 end。"""
    unvisited = set(range(len(dist))) - {start, end}
    route = [start]
    while unvisited:
        last = route[-1]
        nxt = min(unvisited, key=lambda j: dist[last, j])
        route.append(nxt)
        unvisited.remove(nxt)
    route.append(end)
    return route


def two_opt(route: list[int], dist: np.ndarray) -> list[int]:
    """反轉中間片段，直到無法再縮短（首末站不動）。"""
    best = list(route)
    improved = True
    while improved:
        improved = False
        for i in range(1, len(best) - 2):
            for k in range(i + 1, len(best) - 1):
                a, b = best[i - 1], best[i]
                c, d = best[k], best[k + 1]
                delta = dist[a, c] + dist[b, d] - dist[a, b] - dist[c, d]
                if delta < -1e-9:
                    best[i : k + 1] = best[i : k + 1][::-1]
                    improved = True
    return best


# ── 套用到賽程 ────────────────────────────────────────


def optimize_calendar(calendar: pd.DataFrame) -> pd.DataFrame:
    """回傳最佳化後的賽程：站點重新排序，日期沿用實際賽季的日期序列。"""
    calendar = calendar.sort_values("round").reset_index(drop=True)
    dist = distance_matrix(calendar).to_numpy()
    start, end = 0, len(calendar) - 1

    route = two_opt(nearest_neighbor(dist, start, end), dist)

    optimized = calendar.iloc[route].reset_index(drop=True)
    optimized = optimized.rename(columns={"round": "original_round"})
    optimized.insert(0, "round", range(1, len(optimized) + 1))
    optimized["date"] = calendar["date"].to_numpy()  # 同樣的比賽週末
    return optimized


COMPARE_ROWS = {
    "distance": "實際運送距離（km）",
    "air_count": "空運比例（段數 %）",
    "air_distance": "空運比例（距離 %）",
    "infeasible": "不可行路段數",
    "tight": "緊繃路段數",
    "margin": "平均時間餘裕（天）",
    "cost": "總運費（USD／噸）",
}


def compare_calendars(
    actual: pd.DataFrame, optimized: pd.DataFrame, cargo: str
) -> pd.DataFrame:
    """README「賽程對比分析」表格（指定貨物類型）。"""

    def metrics(cal: pd.DataFrame) -> dict:
        plan = plan_season(cal)
        legs = plan[plan["cargo"] == cargo]
        k = summarize(plan).loc[cargo]
        tight = (legs["margin_days"] < config.TIGHT_MARGIN_DAYS) & legs["feasible"]
        values = {
            "distance": int(k["shipped_distance_km"]),
            "air_count": k["air_share_count_pct"],
            "air_distance": k["air_share_distance_pct"],
            "infeasible": int(k["infeasible_legs"]),
            "tight": int(tight.sum()),
            "margin": k["avg_margin_days"],
            "cost": int(k["total_cost_usd_per_tonne"]),
        }
        return {COMPARE_ROWS[key]: v for key, v in values.items()}

    a, o = metrics(actual), metrics(optimized)
    df = pd.DataFrame({"實際賽程": a, "最佳化賽程": o})
    df["差異"] = df["最佳化賽程"] - df["實際賽程"]
    df["變化 %"] = (100 * df["差異"] / df["實際賽程"].replace(0, np.nan)).round(1)
    return df


def main() -> None:
    pd.set_option("display.width", 200)
    pd.set_option("display.unicode.east_asian_width", True)

    actual = load_calendar()
    dist = distance_matrix(actual).to_numpy()
    nn = nearest_neighbor(dist, 0, len(actual) - 1)
    print(f"實際賽程：{total_distance_km(actual):,.0f} km")
    print(f"最近鄰居法：{route_length(nn, dist):,.0f} km")

    optimized = optimize_calendar(actual)
    print(f"+ 2-opt：{total_distance_km(optimized):,.0f} km")

    print("\n=== 最佳化賽程（沿用實際比賽日期）===")
    view = optimized[["round", "date", "race_name", "country", "original_round"]].copy()
    view["date"] = view["date"].dt.date
    print(view.to_string(index=False))

    for cargo in (config.CARGO_CRITICAL, config.CARGO_INFRASTRUCTURE):
        print(f"\n=== 賽程對比：{cargo} ===")
        print(compare_calendars(actual, optimized, cargo).to_string())


if __name__ == "__main__":
    main()
