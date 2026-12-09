"""運輸方式決策規則（成本最低且來得及，含基礎設施交替運送）。

規則（見 README「運輸規則」）：
- 可用天數 = 兩站相隔天數 − 拆場天數 − 搭建天數
- 卡車：兩站同一 landmass，且公路距離 ≤ TRUCK_MAX_DISTANCE_KM
- 海運：只用在卡車到不了的路段；關鍵貨物不走海運
  港口無法直達的站（config.SEA_INACCESSIBLE）→ 海運到轉運港再轉卡車
- 在可用天數內，選成本最低的方式；全部來不及 → 不可行，列出最快方式
- 基礎設施：前一站那套設備只能空運（或不可行）時，改派其他閒置設備

執行（在專案根目錄）：
    .\\.venv\\Scripts\\python.exe src\\transport.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
from src.distance import haversine_km, road_distance_km  # noqa: E402
from src.fetch_data import load_calendar  # noqa: E402


# ── 基本計算 ──────────────────────────────────────────


def setup_days(cargo: str) -> int:
    if cargo == config.CARGO_CRITICAL:
        return config.SETUP_DAYS_CRITICAL
    return config.SETUP_DAYS_INFRASTRUCTURE


def available_days(depart_date, arrive_date, cargo: str, teardown: bool = True) -> int:
    """可用天數 = 相隔天數 − 拆場（若從賽道出發）− 搭建（依貨物類型）。"""
    gap = (pd.Timestamp(arrive_date) - pd.Timestamp(depart_date)).days
    return gap - (config.TEARDOWN_DAYS if teardown else 0) - setup_days(cargo)


def truck_allowed(distance_km: float, same_landmass: bool) -> bool:
    return same_landmass and road_distance_km(distance_km) <= config.TRUCK_MAX_DISTANCE_KM


def _gc(p, q) -> float:
    return float(haversine_km(p["lat"], p["lon"], q["lat"], q["lon"]))


@dataclass
class Option:
    """某一種運送方式的估算結果（成本以每噸計）。"""

    mode: str
    transit_days: float
    cost_per_tonne: float
    via: str = ""


def truck_option(origin, dest) -> Option | None:
    km = _gc(origin, dest)
    if not truck_allowed(km, origin["landmass"] == dest["landmass"]):
        return None
    road = road_distance_km(km)
    return Option(
        config.MODE_TRUCK,
        road / config.TRUCK_KM_PER_DAY,
        road * config.COST_USD_PER_TONNE_KM[config.MODE_TRUCK],
    )


def air_option(origin, dest) -> Option:
    km = _gc(origin, dest)
    return Option(
        config.MODE_AIR,
        km / config.AIR_SPEED_KMH / 24 + config.AIR_HANDLING_DAYS,
        km * config.COST_USD_PER_TONNE_KM[config.MODE_AIR],
    )


def sea_option(origin, dest) -> Option | None:
    """海運；起點或終點港口無法直達時，經轉運港並以卡車接駁。"""
    legs_truck_km = 0.0
    ports = []
    ends = []
    for end in (origin, dest):
        port = config.SEA_INACCESSIBLE.get(end.get("circuit_id"))
        if port is None:
            ends.append(end)
            continue
        port_loc = {"lat": port["lat"], "lon": port["lon"], "landmass": end["landmass"]}
        km = _gc(end, port_loc)
        if not truck_allowed(km, True):
            return None
        legs_truck_km += road_distance_km(km)
        ports.append(port["port"])
        ends.append(port_loc)

    sea_km = _gc(ends[0], ends[1])
    transit = (
        sea_km / config.SEA_KM_PER_DAY
        + config.SEA_PORT_DAYS
        + legs_truck_km / config.TRUCK_KM_PER_DAY
    )
    cost = (
        sea_km * config.COST_USD_PER_TONNE_KM[config.MODE_SEA]
        + legs_truck_km * config.COST_USD_PER_TONNE_KM[config.MODE_TRUCK]
    )
    via = f"經{'、'.join(ports)}轉卡車" if ports else ""
    return Option(config.MODE_SEA, transit, cost, via)


def candidate_options(origin, dest, cargo: str) -> list[Option]:
    """依規則列出這段可考慮的運送方式。"""
    options = []
    truck = truck_option(origin, dest)
    if truck is not None:
        options.append(truck)
    options.append(air_option(origin, dest))
    # 海運：只給基礎設施，且只在卡車到不了時
    if cargo == config.CARGO_INFRASTRUCTURE and truck is None:
        sea = sea_option(origin, dest)
        if sea is not None:
            options.append(sea)
    return options


@dataclass
class Choice:
    option: Option
    available_days: int
    feasible: bool

    @property
    def mode(self) -> str:
        return self.option.mode

    @property
    def margin_days(self) -> float:
        return self.available_days - self.option.transit_days

    @property
    def key(self) -> tuple:
        """越小越好：先比可行，再比成本。"""
        return (not self.feasible, self.option.cost_per_tonne)


def choose_mode(origin, dest, avail: int, cargo: str) -> Choice:
    """在可用天數內選成本最低的方式；都來不及就列出最快的。"""
    options = candidate_options(origin, dest, cargo)
    feasible = [o for o in options if o.transit_days <= avail]
    if feasible:
        return Choice(min(feasible, key=lambda o: o.cost_per_tonne), avail, True)
    return Choice(min(options, key=lambda o: o.transit_days), avail, False)


# ── 各貨物類型的運輸計畫 ──────────────────────────────


def _row(leg, a, b, cargo, set_name, origin, choice: Choice, depart_date) -> dict:
    return {
        "depart_date": pd.Timestamp(depart_date),
        "race_date": pd.Timestamp(b["date"]),
        "leg": leg,
        "from_round": a["round"],
        "to_round": b["round"],
        "from_race": a["race_name"],
        "to_race": b["race_name"],
        "distance_km": round(_gc(a, b), 1),
        "cargo": cargo,
        "set": set_name,
        "ship_from": origin["name"],
        "ship_from_lat": float(origin["lat"]),
        "ship_from_lon": float(origin["lon"]),
        "ship_distance_km": round(_gc(origin, b), 1),
        "mode": choice.mode,
        "via": choice.option.via,
        "transit_days": round(choice.option.transit_days, 1),
        "available_days": choice.available_days,
        "margin_days": round(choice.margin_days, 1),
        "cost_usd_per_tonne": round(choice.option.cost_per_tonne),
        "feasible": choice.feasible,
    }


def _location(race) -> dict:
    return {
        "name": race["race_name"],
        "circuit_id": race["circuit_id"],
        "lat": race["lat"],
        "lon": race["lon"],
        "landmass": race["landmass"],
    }


def plan_critical(calendar: pd.DataFrame) -> pd.DataFrame:
    """關鍵貨物：每段都從前一站直接送往下一站。"""
    rows = []
    for i in range(1, len(calendar)):
        a, b = calendar.iloc[i - 1], calendar.iloc[i]
        origin = _location(a)
        cargo = config.CARGO_CRITICAL
        choice = choose_mode(
            origin, _location(b), available_days(a["date"], b["date"], cargo), cargo
        )
        depart = pd.Timestamp(a["date"]) + pd.Timedelta(days=config.TEARDOWN_DAYS)
        rows.append(_row(i, a, b, cargo, "-", origin, choice, depart))
    return pd.DataFrame(rows)


def plan_infrastructure(
    calendar: pd.DataFrame, n_sets: int | None = None
) -> pd.DataFrame:
    """基礎設施：模擬多套設備交替運送。

    第一套設備（A）在開幕站；其餘設備在車隊基地，
    最早於開幕戰前 SPARE_SET_LEAD_DAYS 天出發。
    每一站：優先由前一站那套設備送；若它只能空運或來不及，
    改派其他閒置設備中「可行、不走空運、成本最低」的那套。
    """
    if n_sets is None:
        n_sets = config.INFRASTRUCTURE_SETS
    first = calendar.iloc[0]
    spare_depart = pd.Timestamp(first["date"]) - pd.Timedelta(days=config.SPARE_SET_LEAD_DAYS)

    sets = []
    for k in range(n_sets):
        if k == 0:
            loc = _location(first) | {"depart": first["date"], "at_track": True}
        else:
            loc = {**config.HOME_BASE, "circuit_id": None,
                   "depart": spare_depart, "at_track": False}
        sets.append(loc | {"set": chr(ord("A") + k)})
    current = sets[0]

    rows = []
    for i in range(1, len(calendar)):
        a, b = calendar.iloc[i - 1], calendar.iloc[i]
        dest = _location(b)

        def evaluate(s):
            avail = available_days(
                s["depart"], b["date"], config.CARGO_INFRASTRUCTURE, teardown=s["at_track"]
            )
            return choose_mode(s, dest, avail, config.CARGO_INFRASTRUCTURE)

        chosen, choice = current, evaluate(current)
        if not choice.feasible or choice.mode == config.MODE_AIR:
            for s in sets:
                if s is current:
                    continue
                alt = evaluate(s)
                if alt.feasible and alt.mode != config.MODE_AIR and alt.key < choice.key:
                    chosen, choice = s, alt

        depart = pd.Timestamp(chosen["depart"]) + pd.Timedelta(
            days=config.TEARDOWN_DAYS if chosen["at_track"] else 0
        )
        rows.append(
            _row(i, a, b, config.CARGO_INFRASTRUCTURE, chosen["set"], dict(chosen), choice, depart)
        )
        chosen.update(dest | {"depart": b["date"], "at_track": True})
        current = chosen

    return pd.DataFrame(rows)


def plan_season(calendar: pd.DataFrame) -> pd.DataFrame:
    """整季運輸計畫（關鍵貨物 + 基礎設施），依 calendar 的列順序。"""
    return pd.concat(
        [plan_critical(calendar), plan_infrastructure(calendar)], ignore_index=True
    )


def compare_options(origin, dest, avail: int, cargo: str) -> pd.DataFrame:
    """列出某段所有候選方式的天數、成本與是否來得及（供檢查用）。"""
    return pd.DataFrame(
        [
            {
                "運輸方式": o.mode + (f"（{o.via}）" if o.via else ""),
                "運輸天數": round(o.transit_days, 1),
                "可用天數": avail,
                "來得及": "是" if o.transit_days <= avail else "否",
                "成本(USD/噸)": round(o.cost_per_tonne),
            }
            for o in candidate_options(origin, dest, cargo)
        ]
    ).sort_values("成本(USD/噸)")


# ── KPI ───────────────────────────────────────────────


def summarize(plan: pd.DataFrame) -> pd.DataFrame:
    """各貨物類型的 KPI。"""
    out = {}
    for cargo, g in plan.groupby("cargo", sort=False):
        air = g["mode"] == config.MODE_AIR
        out[cargo] = {
            "segments": len(g),
            # 實際運送距離：各段從「實際出發地」到下一站（基礎設施含交替運送路線）
            "shipped_distance_km": round(float(g["ship_distance_km"].sum())),
            "air_share_count_pct": round(100 * air.mean(), 1),
            "air_share_distance_pct": round(
                100 * g.loc[air, "ship_distance_km"].sum() / g["ship_distance_km"].sum(), 1
            ),
            "infeasible_legs": int((~g["feasible"]).sum()),
            "avg_margin_days": round(g["margin_days"].mean(), 1),
            "total_cost_usd_per_tonne": int(g["cost_usd_per_tonne"].sum()),
        }
    return pd.DataFrame(out).T


DISPLAY_COLUMNS = {
    "leg": "段",
    "from_race": "起點",
    "to_race": "終點",
    "distance_km": "距離(km)",
    "cargo": "貨物類型",
    "set": "設備套",
    "ship_from": "實際出發地",
    "ship_distance_km": "運送距離(km)",
    "mode": "運輸方式",
    "via": "轉運",
    "transit_days": "運輸天數",
    "available_days": "可用天數",
    "margin_days": "時間餘裕",
    "cost_usd_per_tonne": "成本(USD/噸)",
    "feasible": "是否可行",
}


def to_display(plan: pd.DataFrame) -> pd.DataFrame:
    df = plan[list(DISPLAY_COLUMNS)].rename(columns=DISPLAY_COLUMNS)
    df["是否可行"] = df["是否可行"].map({True: "是", False: "否"})
    return df


def main() -> None:
    pd.set_option("display.width", 250)
    pd.set_option("display.unicode.east_asian_width", True)
    calendar = load_calendar()
    plan = plan_season(calendar)
    display = to_display(plan)

    base = ["段", "起點", "終點", "運輸方式", "運輸天數", "可用天數", "時間餘裕", "成本(USD/噸)", "是否可行"]
    for cargo in (config.CARGO_CRITICAL, config.CARGO_INFRASTRUCTURE):
        cols = list(base)
        if cargo == config.CARGO_INFRASTRUCTURE:
            cols[3:3] = ["設備套", "實際出發地"]
            cols.insert(cols.index("運輸方式") + 1, "轉運")
        print(f"\n=== {cargo} ===")
        print(display[display["貨物類型"] == cargo][cols].to_string(index=False))

    print("\n=== KPI ===")
    print(summarize(plan).to_string())

    # 港口無法直達的站：列出各方式比較
    infra = plan[plan["cargo"] == config.CARGO_INFRASTRUCTURE]
    for _, row in calendar[calendar["circuit_id"].isin(config.SEA_INACCESSIBLE)].iterrows():
        leg = infra[infra["to_round"] == row["round"]].iloc[0]
        prev = calendar[calendar["race_name"] == leg["ship_from"]]
        if prev.empty:
            continue
        p = prev.iloc[-1]
        print(f"\n=== 方式比較：{leg['ship_from']} → {row['race_name']}（基礎設施）===")
        print(
            compare_options(
                _location(p), _location(row), int(leg["available_days"]),
                config.CARGO_INFRASTRUCTURE,
            ).to_string(index=False)
        )


if __name__ == "__main__":
    main()
