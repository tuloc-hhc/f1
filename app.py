"""F1 2026 賽程物流分析 — Streamlit 介面。

執行（在專案根目錄）：
    .\\.venv\\Scripts\\python.exe -m streamlit run app.py
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import config
from src.fetch_data import load_calendar
from src.optimize import compare_calendars, optimize_calendar
from src.transport import plan_season, summarize, to_display

st.set_page_config(page_title="F1 2026 賽程物流分析", page_icon="🏁", layout="wide")

# ── 視覺設定 ──────────────────────────────────────────
# 類別色板前三格（固定順序，三色皆通過 all-pairs 色盲檢驗）
MODES = [config.MODE_SEA, config.MODE_TRUCK, config.MODE_AIR]
MODE_COLORS = {
    config.MODE_SEA: "#257de0",    # slot 1 blue
    config.MODE_TRUCK: "#f47230",  # slot 2 orange
    config.MODE_AIR: "#00b894",    # slot 3 aqua
}
STATUS_CRITICAL = "#dc3c3d"
VENUE_COLOR = "#666666"

MODE_ICONS = {config.MODE_SEA: "🚢", config.MODE_TRUCK: "🚚", config.MODE_AIR: "✈️"}
WAIT_COLOR = "#9c9c9c"

# ── 圖表互動：固定位置、只用按鈕／框選縮放，滾輪留給網頁捲動 ──
MAP_REGIONS = {
    "全球": dict(center=dict(lat=15, lon=20), projection_scale=1.0),
    "歐洲與中東": dict(center=dict(lat=42, lon=22), projection_scale=3.5),
    "亞太": dict(center=dict(lat=5, lon=125), projection_scale=2.2),
    "美洲": dict(center=dict(lat=12, lon=-85), projection_scale=2.0),
}
GEO_CONFIG = {
    "scrollZoom": False,
    "displayModeBar": True,
    "displaylogo": False,
    "modeBarButtonsToRemove": ["hoverClosestGeo", "select2d", "lasso2d"],
}
XY_CONFIG = {
    "scrollZoom": False,
    "displaylogo": False,
    "modeBarButtonsToRemove": ["pan2d", "select2d", "lasso2d", "autoScale2d"],
}

STATUS_OK = "✔ 正常"
STATUS_TIGHT = "⚠ 緊繃"
STATUS_INFEASIBLE = "✖ 不可行"

# ── 可調參數（側邊欄）────────────────────────────────
# (config 名稱, 標籤, 最小, 最大, 間隔)
PARAMS = [
    ("TEARDOWN_DAYS", "拆場天數", 0, 5, 1),
    ("SETUP_DAYS_CRITICAL", "搭建天數－關鍵貨物", 0, 5, 1),
    ("SETUP_DAYS_INFRASTRUCTURE", "搭建天數－基礎設施", 0, 5, 1),
    ("TRUCK_KM_PER_DAY", "卡車每天行駛（km）", 400, 1200, 50),
    ("TRUCK_MAX_DISTANCE_KM", "卡車單段上限（公路 km）", 1000, 5000, 100),
    ("ROAD_DETOUR_FACTOR", "公路繞行係數", 1.0, 2.0, 0.05),
    ("AIR_HANDLING_DAYS", "空運裝卸與通關（天）", 0, 5, 1),
    ("SEA_KM_PER_DAY", "海運每天航行（km）", 300, 900, 50),
    ("SEA_PORT_DAYS", "海運港口作業（天）", 1, 10, 1),
    ("INFRASTRUCTURE_SETS", "基礎設施套數", 1, 4, 1),
    ("SPARE_SET_LEAD_DAYS", "備用設備提前出發（天）", 0, 60, 5),
]
DEFAULTS = {key: getattr(config, key) for key, *_ in PARAMS}
DEFAULT_COSTS = dict(config.COST_USD_PER_TONNE_KM)


@st.cache_resource
def _config_lock() -> threading.Lock:
    """config 是模組層級的全域設定；計算時暫時覆寫，需上鎖避免多人同時操作互相干擾。"""
    return threading.Lock()


@contextmanager
def overridden_config(params: dict, costs: dict):
    with _config_lock():
        saved = {k: getattr(config, k) for k in params}
        saved_costs = config.COST_USD_PER_TONNE_KM
        try:
            for k, v in params.items():
                setattr(config, k, v)
            config.COST_USD_PER_TONNE_KM = dict(costs)
            yield
        finally:
            for k, v in saved.items():
                setattr(config, k, v)
            config.COST_USD_PER_TONNE_KM = saved_costs


PROJECT_DIR = Path(__file__).resolve().parent


def code_version() -> str:
    """config.py 與 src/*.py 的修改時間。

    st.cache_data 只看 compute() 本身的程式碼；被呼叫的模組改了快取不會失效，
    所以把這些檔案的修改時間當成快取鍵的一部分。
    """
    files = [PROJECT_DIR / "config.py", *sorted((PROJECT_DIR / "src").glob("*.py"))]
    return "|".join(f"{f.name}:{f.stat().st_mtime_ns}" for f in files)


@st.cache_data(show_spinner="計算運輸計畫中…")
def compute(params: tuple, costs: tuple, code_ver: str) -> dict:
    with overridden_config(dict(params), dict(costs)):
        actual = load_calendar()
        optimized = optimize_calendar(actual)
        plan_a = plan_season(actual)
        plan_o = plan_season(optimized)
        return {
            "actual": actual,
            "optimized": optimized,
            "plan_actual": plan_a,
            "plan_optimized": plan_o,
            "kpi_actual": summarize(plan_a),
            "comparison": {
                cargo: compare_calendars(actual, optimized, cargo)
                for cargo in (config.CARGO_CRITICAL, config.CARGO_INFRASTRUCTURE)
            },
        }


# ── 小工具 ────────────────────────────────────────────


LABELS: dict[str, str] = {config.HOME_BASE["name"]: config.HOME_BASE_LABEL_ZH}


def register_labels(calendar: pd.DataFrame) -> None:
    """race_name → 中文短名（依 circuit_id 對照）。"""
    for name, cid in zip(calendar["race_name"], calendar["circuit_id"]):
        LABELS[name] = config.CIRCUIT_LABELS_ZH.get(cid, name.replace(" Grand Prix", ""))


def short(name: str) -> str:
    return LABELS.get(name, name.replace(" Grand Prix", ""))


def status_of(row) -> str:
    if not row["feasible"]:
        return STATUS_INFEASIBLE
    if row["margin_days"] < config.TIGHT_MARGIN_DAYS:
        return STATUS_TIGHT
    return STATUS_OK


def gc_midpoint(lat1, lon1, lat2, lon2) -> tuple[float, float]:
    """大圓中點（跨換日線也正確）。"""
    p = np.radians([lat1, lon1, lat2, lon2])
    v1 = np.array([np.cos(p[0]) * np.cos(p[1]), np.cos(p[0]) * np.sin(p[1]), np.sin(p[0])])
    v2 = np.array([np.cos(p[2]) * np.cos(p[3]), np.cos(p[2]) * np.sin(p[3]), np.sin(p[2])])
    m = v1 + v2
    m /= np.linalg.norm(m)
    return float(np.degrees(np.arcsin(m[2]))), float(np.degrees(np.arctan2(m[1], m[0])))


def leg_hover(r) -> str:
    via = f"（{r.via}）" if r.via else ""
    origin = short(r.ship_from)
    return (
        f"<b>第 {r.leg} 段：{origin} → {short(r.to_race)}</b><br>"
        f"{r.mode}{via}・運輸 {r.transit_days} 天／可用 {r.available_days} 天<br>"
        f"時間餘裕 {r.margin_days} 天・USD {r.cost_usd_per_tonne:,}／噸"
        + (f"<br>設備 {r.set} 套" if r.set != "-" else "")
        + ("<br><b>✖ 不可行</b>" if not r.feasible else "")
    )


# ── 圖表 ──────────────────────────────────────────────


def route_map(
    calendar: pd.DataFrame, plan: pd.DataFrame, cargo: str,
    region: str = "全球", height: int = 480,
) -> go.Figure:
    legs = plan[plan["cargo"] == cargo]
    venues = calendar.set_index("round")
    fig = go.Figure()

    # 圖例：固定順序
    for mode in MODES:
        fig.add_trace(go.Scattergeo(
            lat=[None], lon=[None], mode="lines+markers", name=mode, legendgroup=mode,
            line=dict(color=MODE_COLORS[mode], width=2), marker=dict(size=8, color=MODE_COLORS[mode]),
        ))

    mids = {m: {"lat": [], "lon": [], "text": []} for m in MODES}
    for r in legs.itertuples():
        dest = venues.loc[r.to_round]
        fig.add_trace(go.Scattergeo(
            lat=[r.ship_from_lat, dest["lat"]], lon=[r.ship_from_lon, dest["lon"]],
            mode="lines", legendgroup=r.mode, showlegend=False, hoverinfo="skip",
            line=dict(width=2, color=MODE_COLORS[r.mode], dash="solid" if r.feasible else "dot"),
        ))
        mlat, mlon = gc_midpoint(r.ship_from_lat, r.ship_from_lon, dest["lat"], dest["lon"])
        mids[r.mode]["lat"].append(mlat)
        mids[r.mode]["lon"].append(mlon)
        mids[r.mode]["text"].append(leg_hover(r))

    # 每段中點的 hover 目標
    for mode, d in mids.items():
        if d["lat"]:
            fig.add_trace(go.Scattergeo(
                lat=d["lat"], lon=d["lon"], mode="markers", legendgroup=mode, showlegend=False,
                marker=dict(size=9, color=MODE_COLORS[mode], line=dict(width=2, color="white")),
                hovertext=d["text"], hoverinfo="text",
            ))

    # 賽道
    fig.add_trace(go.Scattergeo(
        lat=calendar["lat"], lon=calendar["lon"], mode="markers+text", name="分站", showlegend=False,
        marker=dict(size=9, color=VENUE_COLOR, line=dict(width=2, color="white")),
        text=calendar["round"].astype(str), textposition="top center", textfont=dict(size=10),
        hovertext=[
            f"<b>第 {r} 站　{short(n)}</b><br>{d:%Y-%m-%d}"
            for r, n, d in zip(calendar["round"], calendar["race_name"], calendar["date"])
        ],
        hoverinfo="text",
    ))

    fig.update_geos(
        projection_type="natural earth", showcountries=True, showframe=False,
        countrycolor="rgba(128,128,128,0.35)", coastlinecolor="rgba(128,128,128,0.5)",
        showland=True, landcolor="rgba(128,128,128,0.12)", bgcolor="rgba(0,0,0,0)",
        **MAP_REGIONS[region],
    )
    fig.update_layout(
        height=height, margin=dict(l=0, r=0, t=10, b=0),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
        dragmode=False,      # 地圖不可拖曳，避免偏移
        uirevision=region,   # 切換區域時重設視角
    )
    return fig


def margin_chart(plan: pd.DataFrame, cargo: str) -> go.Figure:
    legs = plan[plan["cargo"] == cargo].copy()
    legs["origin"] = legs["ship_from"].map(short)
    legs["dest"] = legs["to_race"].map(short)
    legs["status"] = legs.apply(status_of, axis=1)

    fig = go.Figure()
    for mode in MODES:
        sub = legs[legs["mode"] == mode]
        if sub.empty:
            continue
        fig.add_trace(go.Bar(
            x=sub["leg"], y=sub["margin_days"], name=mode,
            marker=dict(color=MODE_COLORS[mode], line=dict(width=0)),
            customdata=sub[["origin", "dest", "transit_days", "available_days", "status"]].to_numpy(),
            hovertemplate=(
                "<b>第 %{x} 段：%{customdata[0]} → %{customdata[1]}</b><br>"
                "運輸 %{customdata[2]} 天／可用 %{customdata[3]} 天<br>"
                "時間餘裕 %{y} 天・%{customdata[4]}<extra>" + mode + "</extra>"
            ),
        ))
    fig.add_hline(
        y=config.TIGHT_MARGIN_DAYS, line=dict(color=STATUS_CRITICAL, width=1, dash="dot"),
        annotation_text=f"⚠ 緊繃門檻 {config.TIGHT_MARGIN_DAYS} 天", annotation_position="top left",
    )
    fig.update_layout(
        barmode="overlay", barcornerradius=4, bargap=0.35, height=340,
        margin=dict(l=0, r=0, t=30, b=0),
        xaxis=dict(title="轉場段", dtick=1),
        yaxis=dict(title="時間餘裕（天）", zeroline=True, fixedrange=True),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
        dragmode="zoom",  # 框選左右範圍放大，雙擊還原；上下固定
    )
    return fig


def _lane_traces(fig, lane: str, rows: pd.DataFrame, setup_days: int, start_node=None) -> None:
    """在一條泳道上畫出：運送段（依方式上色）、提早抵達後的等待、各站節點。"""
    nodes = [start_node] if start_node else []
    for r in rows.itertuples():
        dep = r.depart_date
        arr = dep + pd.Timedelta(days=r.transit_days)
        setup_start = r.race_date - pd.Timedelta(days=setup_days)
        text = leg_hover(r)
        if r.ship_from == config.HOME_BASE["name"]:
            nodes.append((dep, config.HOME_BASE_LABEL_ZH, f"<b>{config.HOME_BASE_LABEL_ZH}</b><br>出發 {dep:%m/%d}"))
        fig.add_trace(go.Scatter(
            x=[dep, dep + (arr - dep) / 2, arr], y=[lane] * 3, mode="lines",
            line=dict(color=MODE_COLORS[r.mode], width=6, dash="solid" if r.feasible else "dot"),
            hovertext=[text] * 3, hoverinfo="text", showlegend=False, legendgroup=r.mode,
        ))
        if arr < setup_start:
            fig.add_trace(go.Scatter(
                x=[arr, setup_start], y=[lane] * 2, mode="lines", showlegend=False,
                line=dict(color=WAIT_COLOR, width=2, dash="dot"), legendgroup="wait",
                hovertext=[f"在{short(r.to_race)}等待 {(setup_start - arr).days} 天"] * 2,
                hoverinfo="text",
            ))
        nodes.append((
            r.race_date, short(r.to_race),
            f"<b>第 {r.to_round} 站　{short(r.to_race)}</b><br>{r.race_date:%Y-%m-%d}",
        ))

    if nodes:
        nodes.sort(key=lambda n: n[0])
        fig.add_trace(go.Scatter(
            x=[n[0] for n in nodes], y=[lane] * len(nodes), mode="markers+text",
            marker=dict(size=12, color=VENUE_COLOR, line=dict(width=2, color="white")),
            text=[n[1] for n in nodes], textfont=dict(size=11),
            textposition=["top center" if i % 2 == 0 else "bottom center" for i in range(len(nodes))],
            hovertext=[n[2] for n in nodes], hoverinfo="text", showlegend=False,
        ))


def flow_chart(
    calendar: pd.DataFrame, plan: pd.DataFrame, params: dict, include_critical: bool
) -> go.Figure:
    """泳道時間軸：每套設備一條線，看它何時從哪裡送到哪裡。"""
    infra = plan[plan["cargo"] == config.CARGO_INFRASTRUCTURE]
    set_names = [chr(ord("A") + k) for k in range(params["INFRASTRUCTURE_SETS"])]
    lanes = [f"{s} 套" for s in set_names] + (["關鍵貨物"] if include_critical else [])

    fig = go.Figure()
    for mode in MODES:
        fig.add_trace(go.Scatter(
            x=[None], y=[None], mode="lines", name=f"{MODE_ICONS[mode]} {mode}", legendgroup=mode,
            line=dict(color=MODE_COLORS[mode], width=6),
        ))
    fig.add_trace(go.Scatter(
        x=[None], y=[None], mode="lines", name="提早抵達、等待搭建", legendgroup="wait",
        line=dict(color=WAIT_COLOR, width=2, dash="dot"),
    ))

    first = calendar.iloc[0]
    opener = (
        pd.Timestamp(first["date"]), short(first["race_name"]),
        f"<b>第 1 站　{short(first['race_name'])}</b><br>{first['date']:%Y-%m-%d}（開幕站）",
    )
    for s, lane in zip(set_names, lanes):
        rows = infra[infra["set"] == s].sort_values("leg")
        _lane_traces(fig, lane, rows, params["SETUP_DAYS_INFRASTRUCTURE"],
                     start_node=opener if s == "A" else None)
    if include_critical:
        crit = plan[plan["cargo"] == config.CARGO_CRITICAL].sort_values("leg")
        _lane_traces(fig, "關鍵貨物", crit, params["SETUP_DAYS_CRITICAL"], start_node=opener)

    fig.update_layout(
        height=120 + 130 * len(lanes), margin=dict(l=0, r=0, t=40, b=0),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
        yaxis=dict(type="category", categoryorder="array", categoryarray=lanes[::-1],
                   title=None, showgrid=False, fixedrange=True),
        xaxis=dict(type="date", tickformat="%m/%d", dtick="M1", title=None),
        hovermode="closest",
        dragmode="zoom",  # 框選日期範圍放大，雙擊還原；泳道固定
    )
    return fig


def flow_summary(plan: pd.DataFrame, n_sets: int) -> list[str]:
    """每套設備的文字流程：起點 →方式→ 下一站 …"""
    infra = plan[plan["cargo"] == config.CARGO_INFRASTRUCTURE]
    lines = []
    for k in range(n_sets):
        s = chr(ord("A") + k)
        rows = infra[infra["set"] == s].sort_values("leg")
        if rows.empty:
            lines.append(f"**{s} 套**：本季未使用")
            continue
        parts = [f"**{short(rows.iloc[0]['ship_from'])}**"]
        for r in rows.itertuples():
            via = "（轉卡車）" if r.via else ""
            parts.append(f"→ {MODE_ICONS[r.mode]}{r.mode}{via} {r.transit_days:.1f} 天 → **{short(r.to_race)}**")
        n_races = len(rows) + (1 if s == "A" else 0)
        lines.append(f"**{s} 套**（負責 {n_races} 站）：" + " ".join(parts))
    return lines


# ── 側邊欄 ────────────────────────────────────────────

with st.sidebar:
    st.header("參數假設")
    st.caption("數字為推估，非 F1 或車隊公開數據。")
    # 參數固定採用 config.py 的值（如需調整請改 config.py）
    params = dict(DEFAULTS)
    st.subheader("目前採用的參數")
    st.markdown("\n".join(
        f"- {label}：**{params[key]}**" for key, label, *_ in PARAMS
    ))

    st.subheader("運費（USD／噸·km）")
    costs = dict(DEFAULT_COSTS)
    st.markdown("\n".join(
        f"- {mode}：**{costs[mode]:.2f}**" for mode in MODES
    ))

result = compute(tuple(params.items()), tuple(costs.items()), code_version())
actual, optimized = result["actual"], result["optimized"]
plan_a, plan_o = result["plan_actual"], result["plan_optimized"]
register_labels(actual)

# ── 主畫面 ────────────────────────────────────────────

st.title("🏁 F1 2026 賽程物流分析")
st.caption(
    f"{config.SEASON} 實際賽程 {len(actual)} 站、{len(actual) - 1} 段轉場。"
    "每段在可用時間內選擇成本最低的運輸方式；關鍵貨物不走海運，基礎設施可多套交替運送。"
)

cargo = st.radio(
    "貨物類型", [config.CARGO_CRITICAL, config.CARGO_INFRASTRUCTURE], horizontal=True,
    help="關鍵貨物：賽車、引擎、工具。基礎設施：維修區設備、家具。",
)

tab_overview, tab_flow, tab_detail, tab_compare, tab_notes = st.tabs(
    ["總覽", "設備流向", "轉場明細", "賽程對比", "假設與限制"]
)

with tab_flow:
    st.caption(
        "基礎設施（維修區設備、家具）有多套，輪流跳站運送：一套在比賽時，另一套已經在路上。"
        "此分頁固定顯示基礎設施，不受上方「貨物類型」切換影響。"
    )
    fc = st.columns([1, 1, 2])
    which = fc[0].radio("賽程", ["實際賽程", "最佳化賽程"], horizontal=True, key="flow_which")
    show_critical = fc[1].toggle("對照關鍵貨物", help="關鍵貨物只有一套，必須每站跟著跑。")
    f_cal, f_plan = (actual, plan_a) if which == "實際賽程" else (optimized, plan_o)

    st.subheader("各套設備的流程")
    for line in flow_summary(f_plan, params["INFRASTRUCTURE_SETS"]):
        st.markdown(line)

    st.subheader("時間軸")
    st.caption(
        "每條橫線是一套設備。粗線＝運送中（顏色代表方式）；灰色虛線＝提早抵達、等待搭建；"
        "圓點＝該套設備負責的分站。A 套開季時已在開幕站，其他套從英國基地出發。"
    )
    st.caption("🔍 框選一段日期可放大，雙擊圖表還原。")
    st.plotly_chart(flow_chart(f_cal, f_plan, params, show_critical), width="stretch",
                    key="flow_chart", config=XY_CONFIG)

with tab_overview:
    legs = plan_a[plan_a["cargo"] == cargo]
    kpi = result["kpi_actual"].loc[cargo]
    n_tight = int(((legs["margin_days"] < config.TIGHT_MARGIN_DAYS) & legs["feasible"]).sum())
    total_km = kpi["shipped_distance_km"]

    # 單位放在標題，數值保持短，避免被截斷
    c = st.columns(6)
    c[0].metric(
        "實際運送距離（km）", f"{total_km:,.0f}",
        help="這類貨物每一段從實際出發地送到下一站的距離加總。"
             "關鍵貨物每站跟著跑，等於賽程站到站距離；基礎設施有交替運送，路線不同。",
    )
    c[1].metric("空運比例（段數 %）", f"{kpi['air_share_count_pct']:.1f}",
                help=f"以距離計：{kpi['air_share_distance_pct']:.1f}%")
    c[2].metric("不可行路段（段）", f"{int(kpi['infeasible_legs'])}")
    c[3].metric(f"緊繃路段（< {config.TIGHT_MARGIN_DAYS} 天）", f"{n_tight}")
    c[4].metric("平均時間餘裕（天）", f"{kpi['avg_margin_days']:.1f}")
    c[5].metric("總運費（USD／噸）", f"{int(kpi['total_cost_usd_per_tonne']):,}")

    st.subheader("轉場路線")
    st.caption(
        "線色＝運輸方式；虛線＝不可行。滑過每段中點可看細節。基礎設施的線從實際出發的那套設備位置畫起。"
        "　🔍 用地圖右上角的 ＋／－ 放大縮小，或直接選區域。"
    )
    region = st.radio("地圖範圍", list(MAP_REGIONS), horizontal=True, key="region_overview")
    st.plotly_chart(route_map(actual, plan_a, cargo, region), width="stretch",
                    key="map_overview", config=GEO_CONFIG)

    st.subheader("各段時間餘裕")
    st.caption("餘裕＝可用天數 − 運輸天數。低於紅色虛線的路段最需要備援。　🔍 框選左右範圍可放大，雙擊還原。")
    st.plotly_chart(margin_chart(plan_a, cargo), width="stretch",
                    key="margin_chart", config=XY_CONFIG)

with tab_detail:
    detail = plan_a[plan_a["cargo"] == cargo].copy()
    detail["狀態"] = detail.apply(status_of, axis=1)
    table = to_display(detail).drop(columns=["貨物類型"])
    table.insert(0, "狀態", detail["狀態"].to_numpy())
    for col in ("起點", "終點", "實際出發地"):
        table[col] = table[col].map(short)
    if cargo == config.CARGO_CRITICAL:
        table = table.drop(columns=["設備套", "實際出發地", "運送距離(km)", "轉運"])

    only_risky = st.toggle("只看緊繃或不可行的路段")
    if only_risky:
        table = table[table["狀態"] != STATUS_OK]

    st.dataframe(table, hide_index=True, width="stretch")
    st.download_button(
        "下載 CSV", table.to_csv(index=False).encode("utf-8-sig"),
        file_name=f"transport_plan_{cargo}.csv", mime="text/csv",
    )

with tab_compare:
    cmp = result["comparison"][cargo]
    st.info(f"目前顯示：**{cargo}**之最佳化方法", icon="📦")
    st.caption(
        "最佳化方法：最近鄰居法 + 2-opt，以總移動距離為目標，首站與末站固定。"
        "沿用實際賽季的比賽日期，只重新安排每個週末在哪一站。"
        "大字是**最佳化賽程**的數值，下方是與實際賽程相比的增減；紅色＝上升、綠色＝下降。"
    )

    def delta_metric(col, label, row, fmt="{:,.0f}"):
        a, o = cmp.loc[row, "實際賽程"], cmp.loc[row, "最佳化賽程"]
        diff = o - a
        help_text = f"最佳化賽程：{fmt.format(o)}　實際賽程：{fmt.format(a)}"
        if abs(diff) < 1e-9:  # 沒有變化：灰色「持平」，不顯示上升箭頭
            col.metric(label, fmt.format(o), "持平", delta_color="off", delta_arrow="off", help=help_text)
            return
        # 開頭保留正負號：Streamlit 依此決定箭頭方向與顏色
        pct = f"（{100 * diff / a:+.1f}%）" if a else ""
        sign = "-" if diff < 0 else "+"
        col.metric(label, fmt.format(o), f"{sign}{fmt.format(abs(diff))}{pct}",
                   delta_color="inverse", help=help_text)  # 上升＝紅色、下降＝綠色

    c = st.columns(5)
    delta_metric(c[0], "實際運送距離（km）", "實際運送距離（km）")
    delta_metric(c[1], "空運比例（段數 %）", "空運比例（段數 %）", "{:.1f}")
    delta_metric(c[2], "不可行路段（段）", "不可行路段數")
    delta_metric(c[3], "平均時間餘裕（天）", "平均時間餘裕（天）", "{:.1f}")
    delta_metric(c[4], "總運費（USD／噸）", "總運費（USD／噸）")

    st.dataframe(
        cmp.reset_index(names="比較項目"), hide_index=True, width="stretch",
        column_config={
            "實際賽程": st.column_config.NumberColumn(format="localized"),
            "最佳化賽程": st.column_config.NumberColumn(format="localized"),
            "差異": st.column_config.NumberColumn(format="localized"),
            "變化 %": st.column_config.NumberColumn(format="%.1f%%"),
        },
    )

    cmp_region = st.radio("地圖範圍", list(MAP_REGIONS), horizontal=True, key="region_compare")
    left, right = st.columns(2)
    with left:
        st.markdown(f"**實際賽程**（{cargo}）")
        st.plotly_chart(route_map(actual, plan_a, cargo, cmp_region, height=380),
                        width="stretch", key="map_actual", config=GEO_CONFIG)
    with right:
        st.markdown(f"**最佳化賽程**（{cargo}）")
        st.plotly_chart(route_map(optimized, plan_o, cargo, cmp_region, height=380),
                        width="stretch", key="map_optimized", config=GEO_CONFIG)

    st.subheader("最佳化後的賽程順序")
    order = optimized[["round", "date", "race_name", "country", "original_round"]].copy()
    order["date"] = order["date"].dt.date
    order["race_name"] = order["race_name"].map(short)
    order.columns = ["新站序", "比賽日期", "分站", "國家", "原本站序"]
    st.dataframe(order, hide_index=True, width="stretch")

with tab_notes:
    st.markdown(
        f"""
**決策規則**
- 可用天數＝兩站相隔天數 − 拆場 {params['TEARDOWN_DAYS']} 天 − 搭建
  （關鍵貨物 {params['SETUP_DAYS_CRITICAL']} 天，維修區已由先遣人員搭好；基礎設施 {params['SETUP_DAYS_INFRASTRUCTURE']} 天）
- 卡車：兩站陸路相連（同一 landmass）且公路距離 ≤ {params['TRUCK_MAX_DISTANCE_KM']:,} km
  （公路距離＝大圓距離 × {params['ROAD_DETOUR_FACTOR']}）
- 海運：只用在卡車到不了的路段；關鍵貨物不走海運。
  巴庫經波季港（喬治亞）轉卡車；奧地利、匈牙利經科佩爾港（斯洛維尼亞）轉卡車
- 在可用時間內選成本最低的方式；全部來不及即為不可行
- 基礎設施共 {params['INFRASTRUCTURE_SETS']} 套；前一站那套只能空運時，改派其他閒置設備

**限制**
- F1 與車隊的實際運輸方式、貨量與成本並未公開，本專案以假設參數模擬。
- 陸路可行性以 landmass 與距離簡化判斷，未考慮邊境、法規與實際路線。
- 賽程最佳化只考慮距離，未納入氣候、合約、商業因素等實際排賽限制。
- 2026 賽程依實際舉辦：巴林站因戰爭改至馬來西亞雪邦賽道舉行。

資料來源：Jolpica F1 API。
"""
    )
