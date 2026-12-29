#!/usr/bin/env python3
"""Render the Hongli V6 replica dashboard and its daily report."""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

import model


ROOT = Path(__file__).resolve().parent
TEMPLATE_PATH = ROOT / "template.html"
LIST_TEMPLATE_PATH = ROOT / "list_template.html"
LATEST_TEMPLATE_PATH = ROOT / "latest_template.html"
COMPARE_TEMPLATE_PATH = ROOT / "compare_template.html"
PROXY_DETAIL_TEMPLATE_PATH = ROOT / "detail_proxy_template.html"
BENCHMARK_DETAIL_TEMPLATE_PATH = ROOT / "benchmark_detail_template.html"
OUTPUT_LIST = ROOT / "index.html"
OUTPUT_LATEST = ROOT / "latest.html"
OUTPUT_COMPARE = ROOT / "compare.html"
OUTPUT_DETAIL_931468 = ROOT / "detail-931468.html"
OUTPUT_REPORT = ROOT / "daily_report.md"
OUTPUT_SNAPSHOT = ROOT / "data" / "snapshot.json"
SITE_DIR = ROOT / "site"
SLOT_SNAPSHOT_DIR = ROOT / "data" / "slots"
SITE_REFERENCE_FILES = (
    "author_2026-12-14.jpg",
    "author_list_2026-12-18.jpg",
    "author_list_2026-12-09_bottom.jpg",
    "author_list_2026-12-09_header.jpg",
    "author_list_2026-12-09_top.jpg",
)
SLOT_TIMES = {
    "1440": "14:40",
    "1700": "17:00",
}
SLOT_ORDER = ("1440", "1700")
DAILY_HISTORY_DIR = ROOT / "data" / "history" / "daily"
DAILY_CHART_CSS_PATH = ROOT / "daily_chart.css"
DAILY_CHART_JS_PATH = ROOT / "daily_chart.js"
LOG_RETURN_CHART_JS_PATH = ROOT / "log_return_chart.js"
K_HISTORY_CHART_JS_PATH = ROOT / "k_history_chart.js"
POSITION_MODEL_CSS_PATH = ROOT / "position_model.css"
POSITION_MODEL_JS_PATH = ROOT / "position_model.js"
DAILY_CHART_SERIES = (
    ("score", "综合评分", "分", "#172033"),
    ("valuation_pct", "估值面分位", "%", "#6c43d8"),
    ("macro_pct", "宏观面分位", "%", "#c4822b"),
    ("technical_pct", "技术面分位", "%", "#3e60b8"),
    ("overall_pct", "综合分位", "%", "#248765"),
)
DAILY_CHART_RANGES = (
    ("1m", "近1月"),
    ("3m", "近3月"),
    ("6m", "近6月"),
    ("1y", "近1年"),
    ("all", "全部"),
)

DIM_ORDER = ("valuation", "macro", "technical")
FAMILY_ORDER = (
    ("all", "全部"),
    ("quality", "红利质量"),
    ("dividend", "红利"),
    ("lowvol", "红利低波"),
)
PROXY_METRICS = (
    ("score", "综合评分", "score"),
    ("valuation_pct", "估值面历史百分位", "valuation"),
    ("macro_pct", "宏观面历史百分位", "macro"),
    ("technical_pct", "技术面历史百分位", "technical"),
    ("overall_pct", "综合评分历史百分位", "overall"),
)

RATING_STYLE_HTML = """
<style>
    .rating-legend {
      margin: 0 0 16px;
      padding: 15px 17px 13px;
      border: 1px solid var(--line, rgba(28, 42, 72, .1));
      border-radius: 18px;
      background: rgba(255, 255, 255, .7);
      box-shadow: var(--shadow-soft, none);
    }
    .rating-legend-head {
      display: flex;
      align-items: flex-end;
      justify-content: space-between;
      gap: 18px;
      margin-bottom: 10px;
    }
    .rating-kicker {
      color: var(--purple, #6c43d8);
      font-size: 10px;
      font-weight: 750;
      letter-spacing: .14em;
    }
    .rating-legend-head h2 {
      margin: 4px 0 0;
      color: var(--ink, #172033);
      font-size: 19px;
      line-height: 1.3;
      letter-spacing: -.025em;
    }
    .rating-legend-head p {
      max-width: 540px;
      margin: 0;
      color: var(--muted, #6e788c);
      font-size: 11px;
      line-height: 1.7;
      text-align: right;
    }
    .rating-bands {
      display: grid;
      grid-template-columns: repeat(6, minmax(0, 1fr));
      gap: 8px;
    }
    .rating-band {
      display: flex;
      flex-direction: column;
      gap: 2px;
      padding: 8px 10px;
      border: 1px solid var(--line-soft, rgba(28, 42, 72, .06));
      border-radius: 12px;
      background: rgba(255, 255, 255, .66);
    }
    .rating-range {
      color: #526075;
      font-family: var(--num, "Segoe UI", "Microsoft YaHei", sans-serif);
      font-size: 11px;
      font-weight: 750;
    }
    .rating-band b { font-size: 12px; }
    .rating-action { color: #6a768a; font-size: 11px; }
    .rating-band--strong,
    .rating-band--watch-strong {
      border-color: rgba(36, 135, 101, .18);
      background: rgba(36, 135, 101, .055);
    }
    .rating-band--strong b,
    .rating-band--watch-strong b { color: var(--green, #248765); }
    .rating-band--watch { border-color: rgba(62, 96, 184, .16); background: rgba(62, 96, 184, .055); }
    .rating-band--watch b { color: var(--blue, #3e60b8); }
    .rating-band--neutral b { color: #5c697e; }
    .rating-band--weak { border-color: rgba(196, 130, 43, .2); background: rgba(196, 130, 43, .06); }
    .rating-band--weak b { color: var(--amber, #c4822b); }
    .rating-band--avoid { border-color: rgba(207, 77, 71, .18); background: rgba(207, 77, 71, .055); }
    .rating-band--avoid b { color: var(--red, #cf4d47); }

    .rating-badge {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 2px 8px;
      border-radius: 999px;
      color: #5d697d;
      background: rgba(110, 120, 140, .1);
      font-size: 10px;
      font-weight: 750;
      line-height: 1.5;
      white-space: nowrap;
    }
    .rating-badge--strong,
    .rating-badge--watch-strong {
      color: var(--green, #248765);
      background: rgba(36, 135, 101, .1);
    }
    .rating-badge--watch { color: var(--blue, #3e60b8); background: rgba(62, 96, 184, .1); }
    .rating-badge--neutral { color: #5d697d; background: rgba(110, 120, 140, .11); }
    .rating-badge--weak { color: #98641f; background: rgba(196, 130, 43, .13); }
    .rating-badge--avoid { color: var(--red, #cf4d47); background: rgba(207, 77, 71, .11); }
    .idx-rating { display: flex; flex-wrap: wrap; gap: 6px; margin: 9px 0 0; }
    .rating-action-inline { margin-left: 6px; font-size: 10px; font-weight: 650; opacity: .85; }
    .rating-text--strong,
    .rating-text--watch-strong { color: var(--green, #248765); }
    .rating-text--watch { color: var(--blue, #3e60b8); }
    .rating-text--neutral { color: #5d697d; }
    .rating-text--weak { color: #98641f; }
    .rating-text--avoid { color: var(--red, #cf4d47); }
    .rating-cell-action,
    .m-score-action {
      display: block;
      margin-top: 1px;
      font-family: var(--sans, "Segoe UI", "Microsoft YaHei", sans-serif);
      font-size: 9px;
      font-weight: 750;
      line-height: 1.4;
      white-space: nowrap;
    }
    @media (max-width: 980px) {
      .rating-bands { grid-template-columns: repeat(3, minmax(0, 1fr)); }
    }
    @media (max-width: 560px) {
      .rating-legend { padding: 13px 13px 11px; }
      .rating-legend-head { align-items: flex-start; flex-direction: column; gap: 7px; }
      .rating-legend-head p { max-width: none; text-align: left; }
      .rating-bands { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
    }
</style>
"""


def _rating_style_html() -> str:
    return RATING_STYLE_HTML


def _rating_badge_html(score: float) -> str:
    band = model.rating_band_for_score(float(score))
    text = f"{band['label']} · {band['action']}"
    return (
        f'<span class="rating-badge rating-badge--{band["key"]}">'
        f"{html.escape(text)}</span>"
    )


def _rating_action_html(score: float) -> str:
    band = model.rating_band_for_score(float(score))
    return (
        f'<span class="rating-text--{band["key"]}">'
        f"{html.escape(str(band['action']))}</span>"
    )


def _rating_legend_html() -> str:
    bands = []
    for band in model.RATING_BANDS:
        bands.append(
            f'<div class="rating-band rating-band--{html.escape(str(band["key"]))}">'
            f'<span class="rating-range">{html.escape(str(band["range"]))}</span>'
            f"<b>{html.escape(str(band['label']))}</b>"
            f'<span class="rating-action">{html.escape(str(band["action"]))}</span>'
            "</div>"
        )
    return f"""
    <section class="rating-legend" aria-label="分数对应的研究信号">
      <div class="rating-legend-head">
        <div>
          <div class="rating-kicker">SCORE → ACTION</div>
          <h2>评分信号与操作提示（研究分档）</h2>
        </div>
        <p>按作者补图中的评分信号区间（85 / 70 / 60 / 45 / 30）整理；仅作研究提示，不构成投资建议。买点看 ≥70，卖点看 &lt;45。</p>
      </div>
      <div class="rating-bands">
        {"".join(bands)}
      </div>
    </section>
    """


def fmt_score(value: float) -> str:
    rounded = round(value)
    if abs(value - rounded) < 0.005:
        return str(int(rounded))
    return f"{value:.2f}"


def fmt_pct(value: float) -> str:
    return f"{value * 100:.2f}%"


def fmt_raw(value: float, maximum: float) -> str:
    return f"{value:.2f} / {maximum:g}"


def _dim_card(
    key: str,
    title: str,
    percentile: float,
    raw: float,
    maximum: float,
    sample_count: int,
) -> str:
    return f"""
        <article class="dim-card dim-card--{key}">
          <div class="dim-title">{html.escape(title)}</div>
          <div class="dim-value">{fmt_pct(percentile)}</div>
          <div class="dim-raw">原始得分 <b>{fmt_raw(raw, maximum)}</b></div>
          <div class="dim-samples">可比历史样本 <b>{sample_count}</b> 条</div>
        </article>
    """


def _dim_cards(snapshot: dict[str, Any]) -> str:
    cards = []
    for key in DIM_ORDER:
        dim = snapshot["dimensions"][key]
        cards.append(
            _dim_card(
                key,
                dim["percentile_title"],
                dim["percentile"],
                dim["raw"],
                dim["max"],
                snapshot["sample_count"],
            )
        )
    cards.append(
        _dim_card(
            "overall",
            "综合评分历史百分位",
            snapshot["overall"]["percentile"],
            snapshot["overall"]["raw"],
            snapshot["overall"]["max"],
            snapshot["sample_count"],
        )
    )
    return "\n".join(cards)


def _audit_rows(
    bundle: dict[str, Any], config: dict[str, Any]
) -> tuple[str, bool]:
    author = config["author_display"]
    anchor = bundle["anchor"]
    rows: list[str] = []

    def add(label: str, author_text: str, ours_text: str, ok: bool) -> None:
        badge = (
            '<span class="ok">✓ 一致</span>'
            if ok
            else '<span class="warn">✗ 需复核</span>'
        )
        rows.append(
            "<tr>"
            f"<td>{html.escape(label)}</td>"
            f'<td class="num">{html.escape(author_text)}</td>'
            f'<td class="num">{html.escape(ours_text)}</td>'
            f"<td>{badge}</td>"
            "</tr>"
        )

    author_score = fmt_score(float(author["score"]))
    ours_score = fmt_score(float(anchor["overall"]["raw"]))
    add(
        "综合值博率评分",
        f"{author_score} / {author['overall_max']}",
        f"{ours_score} / {anchor['overall']['max']}",
        author_score == ours_score,
    )

    for key, label, raw_key, max_key in (
        ("valuation", "估值面原始分", "valuation_raw", "valuation_max"),
        ("macro", "宏观面原始分", "macro_raw", "macro_max"),
        ("technical", "技术面原始分", "technical_raw", "technical_max"),
    ):
        dim = anchor["dimensions"][key]
        author_text = f"{float(author[raw_key]):.2f} / {author[max_key]}"
        ours_text = fmt_raw(dim["raw"], dim["max"])
        add(label, author_text, ours_text, author_text == ours_text)

    for key, label, pct_key in (
        ("valuation", "估值面历史百分位", "valuation_pct"),
        ("macro", "宏观面历史百分位", "macro_pct"),
        ("technical", "技术面历史百分位", "technical_pct"),
    ):
        author_text = f"{float(author[pct_key]):.2f}%"
        ours_text = fmt_pct(anchor["dimensions"][key]["percentile"])
        add(label, author_text, ours_text, author_text == ours_text)

    author_overall_pct = f"{float(author['overall_pct']):.2f}%"
    ours_overall_pct = fmt_pct(anchor["overall"]["percentile"])
    add(
        "综合评分历史百分位",
        author_overall_pct,
        ours_overall_pct,
        author_overall_pct == ours_overall_pct,
    )

    author_samples = str(author["sample_count"])
    ours_samples = str(anchor["sample_count"])
    add(
        "可比历史样本",
        f"{author_samples} 条",
        f"{ours_samples} 条",
        author_samples == ours_samples,
    )
    return "\n".join(rows), all("✓ 一致" in row for row in rows)


def _factor_card_markup(
    key: str,
    title: str,
    maximum: float,
    factors: list[dict[str, Any]],
) -> str:
    rows = []
    for factor in factors:
        pct = float(factor["pct"]) * 100.0
        rows.append(
            """
                <div class="factor-row">
                  <div class="factor-name">%s<small>%s · 权重 %s</small></div>
                  <div class="factor-bar"><span style="width:%.2f%%"></span></div>
                  <div class="factor-pct">%.1f%%</div>
                </div>
                """
            % (
                html.escape(factor["name"]),
                html.escape(factor["hint"]),
                factor["weight"],
                min(100.0, max(0.0, pct)),
                pct,
            )
        )
    return f"""
        <article class="factor-card factor-card--{key}">
          <header class="factor-card-head">
            <h3>{html.escape(title)}</h3>
            <span>合计 {maximum:g} 分</span>
          </header>
          <div class="factor-list">
            {''.join(rows)}
          </div>
        </article>
            """


def _factor_cards(snapshot: dict[str, Any]) -> str:
    cards = []
    for key in DIM_ORDER:
        dim = snapshot["dimensions"][key]
        cards.append(
            _factor_card_markup(
                key,
                dim["title"],
                float(dim["max"]),
                dim["factors"],
            )
        )
    return "\n".join(cards)


def _fetch_label(key: str, config: dict[str, Any]) -> str:
    if key == "kline_511260":
        return "十年国债 ETF 行情"
    if key == "kline_usdcnh":
        return "USD/CNH 行情"
    for item in config.get("list_indices", []):
        code = str(item["code"])
        if key == f"index_{code}":
            return f"{item['name']} 行情"
        if key == f"pe_{code}":
            return f"{item['name']} PE"
    benchmark = config.get("benchmark") or {}
    code = str(benchmark.get("code") or "000300")
    if key == f"index_{code}":
        return f"{benchmark.get('name', code)} 行情"
    if key == f"pe_{code}":
        return f"{benchmark.get('name', code)} PE"
    return key


def _fetch_note(fetch: dict[str, Any], config: dict[str, Any]) -> str:
    total = int(fetch["total"])
    used = fetch["used_cache"]
    live = int(fetch["live"])
    if not used:
        return f"数据源：{total}/{total} 实时读取"
    labels = [_fetch_label(key, config) for key in used]
    if len(labels) > 3:
        return (
            f"数据源：实时 {live}/{total}；缓存回退 {len(used)} 项"
            f"（{'、'.join(labels[:3])} 等）"
        )
    return f"数据源：实时 {live}/{total}；缓存回退 {len(used)} 项（{'、'.join(labels)}）"


def _daily_chart_style() -> str:
    return "\n".join(
        (
            DAILY_CHART_CSS_PATH.read_text(encoding="utf-8"),
            POSITION_MODEL_CSS_PATH.read_text(encoding="utf-8"),
        )
    )


def _daily_chart_script() -> str:
    return DAILY_CHART_JS_PATH.read_text(encoding="utf-8").replace(
        "</script>", "<\\/script>"
    )


def _log_return_chart_script() -> str:
    return LOG_RETURN_CHART_JS_PATH.read_text(encoding="utf-8").replace(
        "</script>", "<\\/script>"
    )


def _k_history_chart_script() -> str:
    return K_HISTORY_CHART_JS_PATH.read_text(encoding="utf-8").replace(
        "</script>", "<\\/script>"
    )


def _position_model_script() -> str:
    return POSITION_MODEL_JS_PATH.read_text(encoding="utf-8").replace(
        "</script>", "<\\/script>"
    )


def _load_daily_history(code: str) -> dict[str, Any] | None:
    path = DAILY_HISTORY_DIR / f"{code}.json"
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or not payload.get("points"):
        return None
    return payload


def _daily_chart_html(
    entry: dict[str, Any], listing: dict[str, Any]
) -> str:
    history = _load_daily_history(str(entry["code"]))
    if history is None:
        return (
            '<section class="card daily-chart-card" id="daily-chart" aria-label="每日评分曲线">'
            '<h2>每日 5 个分数</h2>'
            '<p class="chart-empty">该指数的每日历史曲线尚未生成。</p>'
            "</section>"
        )
    points = history["points"]
    series: list[dict[str, Any]] = []
    for key, label, unit, color in DAILY_CHART_SERIES:
        series.append(
            {
                "key": key,
                "label": label,
                "unit": unit,
                "color": color,
                "values": [point[key] for point in points],
            }
        )
    first_date = date.fromisoformat(str(points[0]["date"]))
    last_date = date.fromisoformat(str(points[-1]["date"]))
    span_days = (last_date - first_date).days
    default_range = "all" if span_days < 180 else "1y"
    payload = {
        "dates": [point["date"] for point in points],
        "series": series,
        "default_range": default_range,
    }
    data_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )
    latest = points[-1]
    latest_date = html.escape(str(latest["date"]))
    calibrated = html.escape(str(listing.get("latest_calibration_date") or "12-18"))
    legend_html = "".join(
        '<span class="chart-legend-item">'
        f'<span class="chart-legend-dot" style="background:{color}"></span>'
        f"{html.escape(label)}</span>"
        for _, label, _, color in DAILY_CHART_SERIES
    )
    buttons_html = "".join(
        f'<button type="button" class="chart-range'
        f'{" is-active" if key == default_range else ""}" '
        f'data-chart-range="{key}" aria-pressed="'
        f'{"true" if key == default_range else "false"}">{html.escape(label)}</button>'
        for key, label in DAILY_CHART_RANGES
    )
    summary = (
        f'最新收盘 <span class="chart-summary-date">{latest_date}</span>：'
        f'综合评分 <b>{float(latest["score"]):.2f}</b> / '
        f'估值面 <b>{float(latest["valuation_pct"]):.2f}%</b> / '
        f'宏观面 <b>{float(latest["macro_pct"]):.2f}%</b> / '
        f'技术面 <b>{float(latest["technical_pct"]):.2f}%</b> / '
        f'综合分位 <b>{float(latest["overall_pct"]):.2f}%</b>'
    )
    footnote = (
        "每个交易日只保留 17:00 收盘后的一个点，14:40 盘中不写入曲线。"
        f"曲线为先按原模型计算、再套用 {calibrated} 固定偏移校准的自建结果；"
        "12-18 点采用校准后的历史存档。起点为各指数可用的样本起点。"
    )
    return f"""
      <section class="card daily-chart-card" id="daily-chart" aria-labelledby="daily-chart-title">
        <div class="chart-head">
          <div>
            <span class="chart-kicker">DAILY 5 SCORES</span>
            <h2 id="daily-chart-title">每日 5 个分数 · 17:00 收盘</h2>
            <p class="chart-sub">每个交易日只留 17:00 收盘后的一个点，14:40 盘中数据不进入曲线；虚线为研究阈值：≥70 买点区、&lt;45 卖点区。移动鼠标或点按曲线查看当天 5 个数值。</p>
          </div>
          <div class="chart-controls" role="group" aria-label="时间范围">
            {buttons_html}
          </div>
        </div>
        <div class="chart-summary">{summary}</div>
        <div class="chart-legend" aria-label="五条曲线">{legend_html}</div>
        <div class="chart-wrap">
          <canvas class="chart-canvas" id="daily-chart-canvas" role="img" aria-label="每日综合评分与四个历史分位的收盘曲线"></canvas>
          <div class="chart-tooltip" id="daily-chart-tooltip" hidden></div>
        </div>
        <p class="chart-foot">{footnote}</p>
        <script type="application/json" id="daily-chart-data">{data_json}</script>
      </section>
      <script>
{_daily_chart_script()}
      </script>
    """


def _log_return_chart_html(
    entry: dict[str, Any],
    listing: dict[str, Any],
    intraday_available: bool = False,
    history_override: dict[str, Any] | None = None,
) -> str:
    code = str(entry["code"])
    history = history_override if history_override is not None else _load_daily_history(code)
    empty = (
        '<section class="card daily-chart-card log-return-chart-card" '
        'id="log-return-chart" aria-label="对数收益率曲线">'
        '<h2>对数收益率曲线</h2>'
        '<p class="chart-empty">该指数的对数收益率曲线尚未生成。</p>'
        "</section>"
    )
    if history is None:
        return empty
    points = [
        point
        for point in history.get("points", [])
        if point.get("log_return") is not None
    ]
    if not points:
        return empty

    close_dates = [str(point["date"]) for point in points]
    close_values = [float(point["log_return"]) for point in points]
    chart_dates = list(close_dates)
    chart_values = list(close_values)
    recent = close_values[-252:]
    window_label = "近1年" if len(close_values) >= 252 else "样本内"
    take_profit = float(np.percentile(recent, 95))
    risk_boundary = float(np.percentile(recent, 5))

    intraday: dict[str, Any] | None = None
    latest_data_date = str(listing.get("latest_date") or "")
    if intraday_available and latest_data_date > close_dates[-1]:
        intraday_value = entry.get("latest", {}).get("log_return")
        if intraday_value is not None:
            value = float(intraday_value) * 100.0
            chart_dates.append(latest_data_date)
            chart_values.append(value)
            intraday = {
                "date": latest_data_date,
                "value": value,
                "index": len(chart_dates) - 1,
                "appended": True,
            }
    elif latest_data_date == close_dates[-1]:
        snap = _load_slot_snapshots().get("1440")
        data_date = str(snap.get("data_date") or "") if snap else ""
        if data_date == close_dates[-1]:
            for item in list(snap.get("entries", [])) + list(
                snap.get("benchmark_entries", [])
            ):
                if str(item.get("code")) != code or item.get("log_return") is None:
                    continue
                intraday = {
                    "date": data_date,
                    "value": float(item["log_return"]) * 100.0,
                    "index": len(chart_dates) - 1,
                    "appended": False,
                }
                break

    first_date = date.fromisoformat(chart_dates[0])
    last_date = date.fromisoformat(chart_dates[-1])
    span_days = (last_date - first_date).days
    default_range = "all" if span_days < 180 else "1y"
    guides = [
        {
            "key": "take_profit",
            "label": "止盈线",
            "value": round(take_profit, 4),
            "color": "rgba(180, 83, 9, .78)",
        },
        {
            "key": "risk_boundary",
            "label": "风险边界",
            "value": round(risk_boundary, 4),
            "color": "rgba(207, 77, 71, .68)",
        },
    ]
    payload = {
        "dates": chart_dates,
        "values": [round(value, 4) for value in chart_values],
        "guides": guides,
        "intraday": intraday,
        "default_range": default_range,
    }
    data_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )
    buttons_html = "".join(
        f'<button type="button" class="chart-range'
        f'{" is-active" if key == default_range else ""}" '
        f'data-log-return-range="{key}" aria-pressed="'
        f'{"true" if key == default_range else "false"}">{html.escape(label)}</button>'
        for key, label in DAILY_CHART_RANGES
    )
    latest_close_date = html.escape(close_dates[-1])
    latest_close_value = close_values[-1]
    summary = (
        f'最新 17:00 <span class="chart-summary-date">{latest_close_date}</span>：'
        f'<b>{latest_close_value:+.2f}%</b>'
    )
    if intraday is not None:
        intraday_date = html.escape(str(intraday["date"]))
        intraday_value = float(intraday["value"])
        if intraday["date"] == close_dates[-1]:
            summary += (
                f' / 14:40（{intraday_date}）：'
                f'<b>{intraday_value:+.2f}%</b>'
            )
        else:
            summary += (
                f' / 14:40（{intraday_date}）：'
                f'<b>{intraday_value:+.2f}%</b> / 17:00 待更新'
            )
    summary += (
        f' / 止盈线 <b>{take_profit:+.2f}%</b> / '
        f'风险边界 <b>{risk_boundary:+.2f}%</b>'
    )
    legend_html = (
        '<span class="chart-legend-item">'
        '<span class="chart-legend-dot" style="background:#0e7490"></span>'
        "日对数收益率（17:00）</span>"
        '<span class="chart-legend-item">'
        '<span class="chart-legend-dot" style="background:rgba(180,83,9,.78)"></span>'
        f"止盈线（{window_label}95%分位）</span>"
        '<span class="chart-legend-item">'
        '<span class="chart-legend-dot" style="background:rgba(207,77,71,.68)"></span>'
        f"风险边界（{window_label}5%分位）</span>"
    )
    footnote = (
        "日对数收益率 = 100×ln(当日指数/前一日收盘)，跨期可直接相加。"
        "曲线按每个交易日 17:00 收盘点绘制；当日 14:40 有盘中快照时先补在曲线末端，"
        "17:00 收盘后换成收盘点。"
        f"止盈线/风险边界按{window_label}日对数收益率的 95% / 5% 分位绘制，"
        "仅作研究参考，不是投资建议。下方「仓位纪律模型」给出攻略口径的 k、x1、x2；"
        "那是归一化仓位阈值，不是日收益率百分比。"
    )
    return f"""
      <section class="card daily-chart-card log-return-chart-card" id="log-return-chart" aria-labelledby="log-return-chart-title">
        <div class="chart-head">
          <div>
            <span class="chart-kicker">DAILY LOG RETURN</span>
            <h2 id="log-return-chart-title">对数收益率曲线</h2>
            <p class="chart-sub">日对数收益率；曲线按 17:00 收盘，14:40 盘中快照会提前补在末端。虚线为{window_label} 95% / 5% 分位的止盈线和风险边界。</p>
          </div>
          <div class="chart-controls" role="group" aria-label="对数收益率时间范围">
            {buttons_html}
          </div>
        </div>
        <div class="chart-summary">{summary}</div>
        <div class="chart-legend" aria-label="对数收益率图例">{legend_html}</div>
        <div class="chart-wrap">
          <canvas class="chart-canvas" id="log-return-chart-canvas" role="img" aria-label="每日对数收益率曲线与止盈线、风险边界"></canvas>
          <div class="chart-tooltip" id="log-return-chart-tooltip" hidden></div>
        </div>
        <p class="chart-foot">{footnote}</p>
        <script type="application/json" id="log-return-chart-data">{data_json}</script>
      </section>
      <script>
{_log_return_chart_script()}
      </script>
    """


def _position_band(
    x: float,
    position: dict[str, Any],
) -> tuple[str, str, str]:
    k_cap = float((position.get("parameters") or {}).get("k_cap", 1.0 / 3.0))
    k_cap_label = "1/3" if abs(k_cap - 1.0 / 3.0) < 1e-6 else f"{k_cap:.2f}"
    x1 = float(position["x1"])
    x2 = float(position["x2"])
    two_x1 = float(position["two_x1"])
    if x >= two_x1:
        return (
            "forbidden",
            "禁区 · 2x1 翻倍区",
            "达到 2x1，禁止加仓、禁止翻倍梭哈；优先减仓。",
        )
    if x >= x2:
        return (
            "red",
            "红灯 · 越过盈亏边界 x2",
            "x ≥ x2：减仓，不加仓。",
        )
    if position.get("k_paused"):
        return (
            "yellow",
            f"黄灯 · 暂停加仓（k≥{k_cap_label}）",
            f"今日 k≥{k_cap_label} 触发暂停加仓、只减不加；改小 w/w0 只会改变 x，不会解除这个暂停。",
        )
    if x > x1 + 0.05:
        return (
            "orange",
            "橙灯 · 只持不加",
            "x 在 x1 与 x2 之间：只持有不加仓；反弹时减回 x1 附近。",
        )
    if x >= x1 - 0.05:
        return (
            "yellow",
            "黄灯 · 最优持有 / 停加",
            "x ≈ x1：停止加仓，维持当前仓位。",
        )
    return (
        "green",
        "绿灯 · 可分批加",
        "x 低于 x1：可按计划分批加，直到 x1 对应的仓位上限。",
    )


def _position_model_html(entry: dict[str, Any]) -> str:
    position = entry.get("latest", {}).get("position_model")
    if not isinstance(position, dict):
        return (
            '<section class="card position-model-card" id="position-model">'
            '<span class="position-kicker">POSITION DISCIPLINE · f(x)</span>'
            '<h2 id="position-title">仓位纪律模型</h2>'
            '<p class="chart-empty">该指数的20日仓位模型数据尚未生成。</p>'
            "</section>"
        )
    code = str(entry.get("code", ""))
    x1 = float(position["x1"])
    x2 = float(position["x2"])
    two_x1 = float(position["two_x1"])
    k = float(position["k"])
    k_raw = float(position["k_raw"])
    k_paused = bool(position.get("k_paused"))
    source = html.escape(str(position.get("source", "")))
    data_date = html.escape(str(position.get("date", "")))
    params = position.get("parameters") or {}
    k_cap_value = float(params.get("k_cap", 1.0 / 3.0))
    k_cap_label = "1/3" if abs(k_cap_value - 1.0 / 3.0) < 1e-6 else f"{k_cap_value:.2f}"
    k_cap_root = model._solve_position_roots(k_cap_value)
    min_x1_text = f"{k_cap_root[0]:.4f}" if k_cap_root else "—"
    default_w = float(position.get("default_w_pct", 30.0))
    default_w0 = float(position.get("default_w0_pct", 30.0))
    gauge_max = max(two_x1 * 1.15, x2 * 1.15, 1.0)
    w_initial = default_w
    w0_initial = default_w0
    x_initial = w_initial / w0_initial if w0_initial > 0 else 1.0
    band, band_title, band_hint = _position_band(x_initial, position)
    zone_rows = [
        (
            "add",
            "可分批加",
            x1,
            f"x < x1（仓位 < {x1 * w0_initial:.2f}%）",
        ),
        (
            "hold",
            "只持不加",
            max(0.0, x2 - x1),
            f"x1 ≤ x < x2（仓位 {x1 * w0_initial:.2f}%–{x2 * w0_initial:.2f}%）",
        ),
        (
            "cut",
            "减仓",
            max(0.0, two_x1 - x2),
            f"x2 ≤ x < 2x1（仓位 {x2 * w0_initial:.2f}%–{two_x1 * w0_initial:.2f}%）",
        ),
        (
            "ban",
            "禁区",
            max(0.0, gauge_max - two_x1),
            f"x ≥ 2x1（仓位 ≥ {two_x1 * w0_initial:.2f}%）",
        ),
    ]
    zone_html = "".join(
        f'<span class="position-zone position-zone--{kind}" '
        f'style="width:{max(0.0, width / gauge_max) * 100.0:.3f}%" '
        f'title="{html.escape(title)}">{html.escape(label)}</span>'
        for kind, label, width, title in zone_rows
    )
    marker_left = max(0.0, min(100.0, x_initial / gauge_max * 100.0))
    paused_badge = (
        f'<span class="position-badge">k≥{k_cap_label} 暂停加仓</span>'
        if k_paused
        else ""
    )
    turnover = position.get("turnover_amp")
    turnover_text = (
        f"{float(turnover):.2f}×" if turnover is not None else "—"
    )
    sigma = float(position.get("sigma20", 0.0)) * 100.0
    drawdown = float(position.get("max_drawdown20", 0.0)) * 100.0
    return_20 = float(position.get("return20", 0.0)) * 100.0
    threshold_text = (
        f'x1 最优/停加 <b>{x1 * w0_initial:.1f}%</b>'
        f' · x2 盈亏/减仓 <b>{x2 * w0_initial:.1f}%</b>'
        f' · 2x1 禁区 <b>{two_x1 * w0_initial:.1f}%</b>'
        + ("<br>k 触顶：暂停加仓，只减不加。" if k_paused else "")
    )
    data_payload = {
        "code": code,
        "x1": x1,
        "x2": x2,
        "two_x1": two_x1,
        "k": k,
        "k_paused": k_paused,
        "gauge_max": gauge_max,
    }
    data_json = json.dumps(
        data_payload, ensure_ascii=False, separators=(",", ":")
    ).replace("</", "<\\/")
    c1_text = f"{float(params.get('c1', 3.0)):g}"
    c2_text = f"{float(params.get('c2', 0.03)):g}"
    drawdown_text = f"{float(params.get('drawdown_penalty_per_5pct', 0.02)):g}"
    kcap_text = k_cap_label
    coefficients = (
        f"c1={c1_text}、c2={c2_text}、回撤惩罚={drawdown_text}/5%"
    )
    return f"""
      <section class="card position-model-card" id="position-model" aria-labelledby="position-model-title">
        <div class="position-head">
          <div>
            <span class="position-kicker">POSITION DISCIPLINE · f(x)</span>
            <h2 id="position-model-title">仓位纪律模型</h2>
            <p class="position-sub">按攻略：x = 当前仓位 w ÷ 基准仓位 w0。k 由20日波动、回撤、成交额放大估算；x1 = f'(x) 的零点，x2 = f(x) 的零点。当前 30% / 30% 是示例值，改成你的实际仓位后即时重算。</p>
          </div>
          <div class="position-inputs">
            <label class="position-field">当前仓位 w（%，满仓=100）<input id="position-w" type="number" min="0" max="200" step="0.1" value="{w_initial:.1f}" inputmode="decimal"></label>
            <label class="position-field">基准仓位 w0（%，核心仓位）<input id="position-w0" type="number" min="0.01" max="200" step="0.1" value="{w0_initial:.1f}" inputmode="decimal"></label>
          </div>
        </div>
        <p class="position-unit-hint"><b>w</b> = 当前仓位，<b>w0</b> = 基准/核心仓位；都按“占总资金 %”填写，<b>满仓填 100</b>。x=w/w0 是相对基准的倍数，不是满仓比例，也不是日收益率百分比。改 w/w0 只会改变 x 和对应的区间结果；<b>k、x1、x2 是按当天行情算的，改 w/w0 不会改变它们</b>。当前 k≥{k_cap_label} 时，无论 x 多小都会暂停加仓。</p>
        <div class="position-meta">
          <span>数据日 <b>{data_date}</b></span>
          <span>来源 <b>{source}</b></span>
          <span>σ20（年化） <b>{sigma:.2f}%</b></span>
          <span>20日最大回撤 <b>{drawdown:.2f}%</b></span>
          <span>成交额放大 5/20 <b>{turnover_text}</b></span>
          <span>20日涨跌 <b>{return_20:+.2f}%</b></span>
        </div>
        <div class="position-stats">
          <div class="position-stat"><span>x1 最优 / 停加线</span><b>{x1:.4f}</b><small>f'(x)=0 · 归一化仓位</small></div>
          <div class="position-stat"><span>x2 盈亏 / 减仓线</span><b>{x2:.4f}</b><small>f(x)=0 · 归一化仓位</small></div>
          <div class="position-stat"><span>2x1 翻倍禁区</span><b>{two_x1:.4f}</b><small>2x1 &gt; x2 · 禁止翻倍</small></div>
          <div class="position-stat"><span>k 估算 {paused_badge}</span><b>{k:.3f}</b><small>k_raw={k_raw:.3f} · 上限 {k_cap_value:.4f}</small></div>
        </div>
        <div class="position-gauge">
          <div class="position-gauge-track">{zone_html}</div>
          <span class="position-marker" id="position-marker" style="left:{marker_left:.3f}%"><span class="position-marker-label" id="position-marker-label">x={x_initial:.2f}</span></span>
        </div>
        <div class="position-decision is-{band}" id="position-decision"><span class="position-light"></span><div><b>{band_title}</b><span>{band_hint}</span></div></div>
        <p class="position-readout" id="position-readout">当前归一化仓位 <b>x = {w_initial:.1f} / {w0_initial:.1f} = {x_initial:.2f}</b>；按 w0 折算：{threshold_text}。</p>
        <details class="position-help" id="position-help">
          <summary>参数说明 / W 和 W0 到底怎么填、结果怎么读（点开）</summary>
          <div class="position-help-body">
            <div class="position-help-block">
              <h3>1. 你只需要填 W 和 W0</h3>
              <p><b>w（当前仓位 %）</b>：你现在实际持仓占总资金的比例；满仓填 <b>100</b>，不要填 1。</p>
              <p><b>w0（基准仓位 %）</b>：你自己选的核心/基准仓位，<b>不是满仓</b>；攻略示例用 30%。</p>
              <p class="position-help-formula">x = w / w0。x=1 表示“正好等于你的基准仓位”，不是满仓；x1 也是相对 w0 的倍数，不是满仓比例或收益率百分比。按当前 k≤{k_cap_label} 的设定，x1 最小约 {min_x1_text}，x1 不会等于 1。</p>
            </div>
            <div class="position-help-block">
              <h3>2. k、x1、x2 怎么读</h3>
              <ul class="position-help-list">
                <li><b>k 估算</b>：摩擦系数，由近20日年化波动、20日最大回撤、近5/20日成交额放大估算；k 越大越保守，k≥{k_cap_label} 就暂停加仓。</li>
                <li><b>x1 最优/停加线</b>：x≥x1 停止加仓；x 在 x1 附近是“最优持有”。</li>
                <li><b>x2 盈亏/减仓线</b>：x≥x2 开始减仓；等价的实际仓位是 x2×w0。</li>
                <li><b>2x1 翻倍禁区</b>：x≥2x1 禁止加仓、禁止翻倍。</li>
              </ul>
            </div>
            <div class="position-help-block">
              <h3>3. 红绿灯怎么执行</h3>
              <p><b>绿</b>：可分批加（仅 k&lt;{k_cap_label} 且 x&lt;x1）；<b>黄</b>：停止加仓（x≈x1 或 k≥{k_cap_label}）；<b>橙</b>：只持不加；<b>红</b>：减仓；<b>深色</b>：翻倍禁区。</p>
              <p class="position-help-note">日常先看颜色框就够了：绿色才加；黄色/橙色不加；红色/禁区减仓不加。k 和 x1/x2 是解释和算阈值的，不用每天重算一遍。</p>
              <p class="position-help-note">注意：k 是按当天行情估算的，改 w/w0 只会移动 x 的刻度，不会改变 k 或解除 k≥{k_cap_label} 的暂停；只有当行情让 k 回落到 {k_cap_label} 以下，才可能重新出现绿区可加。</p>
            </div>
            <div class="position-help-block">
              <h3>4. 哪些参数能改</h3>
              <p><b>页面只改 w、w0</b>（即时生效，浏览器记住）。后台 <code>config.json → position_model</code> 可改 <code>c1</code>、<code>c2</code>、<code>drawdown_penalty_per_5pct</code>、<code>k_cap</code>：本页当前 c1={c1_text}、c2={c2_text}、回撤惩罚={drawdown_text}/5%、k_cap={kcap_text}。</p>
              <p><code>c1</code> 是20日波动项系数；<code>c2</code> 是成交额放大项系数；回撤惩罚是每 5% 回撤对 k 的增量。调大更保守，调小更宽松，改完要重新发布页面。</p>
              <p><code>k_cap</code> 达到即暂停加仓；本页当前 k_cap={kcap_text}。<code>default_w_pct</code> / <code>default_w0_pct</code> 只是初始示例值；<code>etf_for_index</code> 是数据映射（930955→515100 ETF，其余暂用指数日线代理）。σ20、回撤、成交额放大、20日涨跌，以及其他非上述参数的数值，都是行情数据或计算结果，不能直接手改。</p>
              <p class="position-help-note">本页数据源：{source}。20日窗口、5/20成交额窗口目前写在代码里。</p>
            </div>
          </div>
        </details>
        <p class="position-foot">攻略口径：x=w/w0；k=min(k_cap, c1×σ20 + c2×max(成交额放大−1,0) + 回撤惩罚×|20日最大回撤|/5%)；{coefficients}；σ20=20日简单收益年化波动。k≥{k_cap_label}暂停加仓、只减不加。上方日收益率图的两条虚线仍是日收益历史分位参考，不是本卡片的仓位阈值。</p>
        <script type="application/json" id="position-model-data">{data_json}</script>
        <script>
{_position_model_script()}
        </script>
      </section>
    """


def _k_history_chart_html(entry: dict[str, Any]) -> str:
    history = entry.get("latest", {}).get("k_history")
    empty = (
        '<section class="card daily-chart-card k-history-chart-card" '
        'id="k-history-chart" aria-label="K 值历史">'
        "<h2>K 值历史</h2>"
        '<p class="chart-empty">该指数的每日 K 值历史尚未生成。</p>'
        "</section>"
    )
    if not isinstance(history, dict):
        return empty
    points = [
        point
        for point in history.get("points", [])
        if point.get("date")
        and point.get("k_raw") is not None
        and point.get("k") is not None
    ]
    if not points:
        return empty
    position = entry.get("latest", {}).get("position_model") or {}
    parameters = position.get("parameters") or {}
    k_cap = float(history.get("k_cap", parameters.get("k_cap", 1.0 / 3.0)))
    k_cap_label = "1/3" if abs(k_cap - 1.0 / 3.0) < 1e-6 else f"{k_cap:.2f}"
    c1 = float(history.get("c1", parameters.get("c1", 3.0)))
    source = html.escape(str(history.get("source") or position.get("source") or ""))
    dates = [str(point["date"]) for point in points]
    first_date = date.fromisoformat(dates[0])
    last_date = date.fromisoformat(dates[-1])
    span_days = (last_date - first_date).days
    default_range = "all" if span_days < 180 else "1y"
    series = [
        {
            "key": "k_raw",
            "label": "k_raw（未封顶估算）",
            "unit": "x",
            "color": "#7c3aed",
            "values": [round(float(point["k_raw"]), 6) for point in points],
        },
        {
            "key": "k",
            "label": "实际 k（封顶后）",
            "unit": "x",
            "color": "#0e7490",
            "values": [round(float(point["k"]), 6) for point in points],
        },
    ]
    guides = [
        {
            "key": "k_cap",
            "label": f"{k_cap_label} 暂停线",
            "value": round(k_cap, 6),
            "color": "rgba(180, 83, 9, .76)",
        }
    ]
    payload = {
        "dates": dates,
        "series": series,
        "guides": guides,
        "default_range": default_range,
    }
    data_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )
    latest = points[-1]
    latest_date = html.escape(str(latest["date"]))
    latest_raw = float(latest["k_raw"])
    latest_k = float(latest["k"])
    paused = bool(latest.get("k_paused"))
    summary = (
        f'最新 17:00 <span class="chart-summary-date">{latest_date}</span>：'
        f'k_raw <b>{latest_raw:.3f}</b> / 实际 k <b>{latest_k:.3f}</b>'
        + (
            f"（封顶，k≥{k_cap_label} 暂停加仓）"
            if paused
            else "（未触发暂停）"
        )
    )
    legend_html = (
        '<span class="chart-legend-item">'
        '<span class="chart-legend-dot" style="background:#7c3aed"></span>'
        "k_raw（未封顶估算）</span>"
        '<span class="chart-legend-item">'
        '<span class="chart-legend-dot" style="background:#0e7490"></span>'
        "实际 k（封顶后）</span>"
        '<span class="chart-legend-item">'
        '<span class="chart-legend-dot" style="background:rgba(180,83,9,.76)"></span>'
        f"{k_cap_label} 暂停线</span>"
    )
    buttons_html = "".join(
        f'<button type="button" class="chart-range'
        f'{" is-active" if key == default_range else ""}" '
        f'data-k-chart-range="{key}" aria-pressed="'
        f'{"true" if key == default_range else "false"}">{html.escape(label)}</button>'
        for key, label in DAILY_CHART_RANGES
    )
    footnote = (
        "K 值按每个交易日 17:00 官方收盘数据重算；14:40 盘中估算不写入。"
        "k_raw 使用滚动 20 日年化波动、20 日最大回撤和近5/20日成交额放大；"
        f"实际 k = min({k_cap:.4f}, k_raw)；本页 c1={c1:.1f}。数据源：{source}。"
        "K、x1、x2 与 w/w0 无关；20日窗口的起点为各序列可用样本起点。"
    )
    return f"""
      <section class="card daily-chart-card k-history-chart-card" id="k-history-chart" aria-labelledby="k-history-chart-title">
        <div class="chart-head">
          <div>
            <span class="chart-kicker">POSITION FRICTION · DAILY K</span>
            <h2 id="k-history-chart-title">K 值历史 · 每日估算</h2>
            <p class="chart-sub">每日 17:00 后按滚动 20 日窗口重算；曲线同时显示 k_raw 和封顶后的实际 k，虚线为 {k_cap_label} 暂停线。移动鼠标或点按曲线查看当天数值。</p>
          </div>
          <div class="chart-controls" role="group" aria-label="K 值时间范围">
            {buttons_html}
          </div>
        </div>
        <div class="chart-summary">{summary}</div>
        <div class="chart-legend" aria-label="K 值图例">{legend_html}</div>
        <div class="chart-wrap">
          <canvas class="chart-canvas" id="k-history-chart-canvas" role="img" aria-label="每日 K 值与封顶后实际 K 的曲线"></canvas>
          <div class="chart-tooltip" id="k-history-chart-tooltip" hidden></div>
        </div>
        <p class="chart-foot">{footnote}</p>
        <script type="application/json" id="k-history-chart-data">{data_json}</script>
      </section>
      <script>
{_k_history_chart_script()}
      </script>
    """


def _market_change_cell(value: float | None) -> str:
    if value is None:
        return '<td class="market-return--flat">—</td>'
    percent = float(value) * 100.0
    css = (
        "market-return--up"
        if percent > 0.004
        else "market-return--down"
        if percent < -0.004
        else "market-return--flat"
    )
    return f'<td class="{css}">{percent:+.2f}%</td>'


def _market_relative_cell(value: float | None) -> str:
    if value is None:
        return '<td class="market-return--flat">—</td>'
    points = float(value) * 100.0
    css = (
        "market-return--up"
        if points > 0.004
        else "market-return--down"
        if points < -0.004
        else "market-return--flat"
    )
    return f'<td class="{css}">{points:+.2f}pp</td>'


def _market_close_cell(value: float | None) -> str:
    if value is None:
        return '<td class="market-return--flat">—</td>'
    return f'<td>{float(value):,.2f}</td>'


def _market_benchmarks_html(
    bundle: dict[str, Any],
    current_code: str | None = None,
) -> str:
    snapshot = bundle.get("market_performance") or {}
    benchmarks = snapshot.get("benchmarks") or []
    if not benchmarks:
        return ""
    performance = snapshot.get("performance") or {}
    current = performance.get(current_code) if current_code else None
    current_return20 = current.get("return20") if current else None
    data_date = html.escape(str(snapshot.get("date") or ""))
    rows = []
    if current:
        name = html.escape(str(current.get("name", current_code or "")))
        symbol = html.escape(str(current.get("symbol", "")))
        rows.append(
            '<tr class="is-current">'
            f'<td><div class="market-benchmarks-name"><b>{name}</b>'
            f'<small>{symbol}</small><span class="market-benchmarks-tag">本页</span></div></td>'
            f"{_market_close_cell(current.get('close'))}"
            f"{_market_change_cell(current.get('daily_return'))}"
            f"{_market_change_cell(current.get('return20'))}"
            f"{_market_change_cell(current.get('return60'))}"
            '<td class="market-return--flat">—</td>'
            "</tr>"
        )
    for item in benchmarks:
        name = html.escape(str(item.get("name", item.get("code", ""))))
        symbol = html.escape(str(item.get("symbol", "")))
        relative = (
            float(item["return20"]) - float(current_return20)
            if item.get("return20") is not None and current_return20 is not None
            else None
        )
        rows.append(
            "<tr>"
            f'<td><div class="market-benchmarks-name"><b>{name}</b><small>{symbol}</small></div></td>'
            f"{_market_close_cell(item.get('close'))}"
            f"{_market_change_cell(item.get('daily_return'))}"
            f"{_market_change_cell(item.get('return20'))}"
            f"{_market_change_cell(item.get('return60'))}"
            f"{_market_relative_cell(relative)}"
            "</tr>"
        )
    if not rows:
        return ""
    relative_head = (
        "<th>20日相对本页</th>" if current else ""
    )
    return f"""
      <section class="market-benchmarks-card" id="market-benchmarks" aria-labelledby="market-benchmarks-title">
        <div class="market-benchmarks-head">
          <div>
            <span class="market-benchmarks-kicker">BROAD MARKET · 收盘表现</span>
            <h2 id="market-benchmarks-title">宽基表现参照</h2>
            <p class="market-benchmarks-sub">中证500 / 中证1000 / 中证2000 的官方日线收盘表现，用来对照红利风格；不参与九只红利的五因子评分，也不改变模型的评分或仓位结论。</p>
          </div>
          <div class="market-benchmarks-date">官方收盘口径<br>数据日 <b>{data_date}</b></div>
        </div>
        <div class="market-benchmarks-wrap">
          <table class="market-benchmarks-table" aria-label="中证500、中证1000、中证2000 宽基表现参照">
            <thead>
              <tr><th>指数</th><th>收盘</th><th>当日涨跌</th><th>近20日</th><th>近60日</th>{relative_head}</tr>
            </thead>
            <tbody>
              {''.join(rows)}
            </tbody>
          </table>
        </div>
        <p class="market-benchmarks-foot">涨跌幅按官方日线收盘价计算；这里只做市场风格参照，不进入九只红利的五因子评分。中证500、中证1000、中证2000 暂不提供同款评分卡。</p>
      </section>
    """


def _daily_history_point_from_entry(
    entry: dict[str, Any], latest_date: str
) -> dict[str, Any]:
    latest = entry["latest"]
    return {
        "date": latest_date,
        "score": round(float(latest["score"]), 2),
        "valuation_pct": round(float(latest["valuation_pct"]) * 100.0, 2),
        "macro_pct": round(float(latest["macro_pct"]) * 100.0, 2),
        "technical_pct": round(float(latest["technical_pct"]) * 100.0, 2),
        "overall_pct": round(float(latest["overall_pct"]) * 100.0, 2),
        "log_return": round(float(latest.get("log_return", 0.0)) * 100.0, 2),
    }


def _upsert_daily_history(
    bundle: dict[str, Any], history_dir: Path | None = None
) -> list[str]:
    """Append the close point to each index's daily five-score curve."""
    target_dir = history_dir or DAILY_HISTORY_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    listing = bundle["list"]
    latest_date = str(listing["latest_date"])
    changed: list[str] = []
    for entry in listing["entries"]:
        code = str(entry["code"])
        path = target_dir / f"{code}.json"
        if path.is_file():
            payload = json.loads(path.read_text(encoding="utf-8"))
        else:
            payload = {
                "code": code,
                "name": str(entry.get("name", code)),
                "symbol": str(entry.get("symbol", "")),
                "method": "fixed-offset",
                "calibration_date": str(listing.get("latest_calibration_date", "")),
                "unit_note": "score: 0-100 points; valuation_pct/macro_pct/technical_pct/overall_pct: 0-100 percent",
                "points": [],
            }
        old_points = payload.get("points", [])
        new_points = [
            point for point in old_points if str(point.get("date")) != latest_date
        ]
        new_points.append(_daily_history_point_from_entry(entry, latest_date))
        new_points.sort(key=lambda point: str(point.get("date")))
        if new_points == old_points and path.is_file():
            continue
        payload["points"] = new_points
        payload["generated_at"] = str(bundle.get("generated_at", ""))
        payload["latest_date"] = latest_date
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        changed.append(code)
    return changed


def _replacements(
    bundle: dict[str, Any],
    config: dict[str, Any],
) -> tuple[dict[str, str], bool]:
    latest = bundle["latest"]
    anchor = bundle["anchor"]
    author = config["author_display"]
    audit_html, all_match = _audit_rows(bundle, config)
    check_badge = (
        f"✓ {config['anchor_date']} 锚点一致"
        if all_match
        else f"⚠ {config['anchor_date']} 锚点需复核"
    )
    overall = latest["overall"]
    page_title = (
        f"红利V6策略看板（复刻） · {config['index_name']} "
        f"{config['index_symbol']} · {latest['date']}"
    )
    list_entry = next(
        entry
        for entry in config.get("list_indices", [])
        if str(entry.get("code")) == str(config.get("index_code"))
    )
    board_entry = next(
        entry
        for entry in bundle["list"]["entries"]
        if str(entry.get("code")) == str(config.get("index_code"))
    )
    list_author = list_entry["author"]
    replacements = {
        "%%PAGE_TITLE%%": html.escape(page_title),
        "%%INDEX_NAME%%": html.escape(config["index_name"]),
        "%%INDEX_SYMBOL%%": html.escape(config["index_symbol"]),
        "%%MODEL_ID%%": html.escape(config["model_id"]),
        "%%LATEST_DATE%%": html.escape(latest["date"]),
        "%%GEN_TIME%%": html.escape(bundle["generated_at"]),
        "%%OVERALL_SCORE%%": fmt_score(float(overall["raw"])),
        "%%RATING%%": html.escape(overall["rating"]),
        "%%RATING_CLASS%%": f"rating--{overall['rating_key']}",
        "%%SCORE_PCT_STYLE%%": f"{float(overall['raw']):.2f}%",
        "%%SCORE_AXIS_LABEL%%": f"{float(overall['raw']):.2f}",
        "%%OVERALL_PCT%%": fmt_pct(float(overall["percentile"])),
        "%%SAMPLE_COUNT%%": str(latest["sample_count"]),
        "%%DIM_CARDS%%": _dim_cards(latest),
        "%%AUTHOR_DATE%%": html.escape(config["anchor_date"]),
        "%%LATEST_ANCHOR_DATE%%": html.escape(
            str(config.get("latest_calibration_date", config.get("list_anchor_date", "")))
        ),
        "%%LATEST_ANCHOR_REF%%": html.escape(
            str(config.get("latest_calibration_reference") or "#"), quote=True
        ),
        "%%AUTHOR_SHORT_DATE%%": html.escape(str(author["date"])),
        "%%CHECK_BADGE%%": html.escape(check_badge),
        "%%CHECK_BADGE_CLASS%%": "" if all_match else "check-badge--warn",
        "%%AUDIT_ROWS%%": audit_html,
        "%%FACTOR_CARDS%%": _factor_cards(latest),
        "%%AUTHOR_SCORE%%": fmt_score(float(author["score"])),
        "%%AUTHOR_VALUATION_RAW%%": f"{float(author['valuation_raw']):.2f}",
        "%%AUTHOR_MACRO_RAW%%": f"{float(author['macro_raw']):.2f}",
        "%%AUTHOR_TECHNICAL_RAW%%": f"{float(author['technical_raw']):.2f}",
        "%%AUTHOR_VALUATION_PCT%%": f"{float(author['valuation_pct']):.2f}%",
        "%%AUTHOR_MACRO_PCT%%": f"{float(author['macro_pct']):.2f}%",
        "%%AUTHOR_TECHNICAL_PCT%%": f"{float(author['technical_pct']):.2f}%",
        "%%AUTHOR_OVERALL_PCT%%": f"{float(author['overall_pct']):.2f}%",
        "%%AUTHOR_SAMPLE_COUNT%%": str(author["sample_count"]),
        "%%AUTHOR_CONTRACT%%": html.escape(config["authors_contract"]),
        "%%SOURCE_ACCOUNT%%": html.escape(config["source_account"]),
        "%%ARTICLE_URL%%": html.escape(config["source_article"], quote=True),
        "%%SAMPLE_START%%": html.escape(latest["sample_start"]),
        "%%SAMPLE_END%%": html.escape(latest["sample_end"]),
        "%%FETCH_NOTE%%": html.escape(_fetch_note(bundle["fetch"], config)),
        "%%LIST_SECOND_DATE%%": html.escape(str(config["list_anchor_date"])),
        "%%LIST_AUTHOR_SCORE%%": f"{float(list_author['score']):.2f}",
        "%%LIST_AUTHOR_VALUATION_PCT%%": fmt_pct(float(list_author["valuation_pct"])),
        "%%LIST_AUTHOR_MACRO_PCT%%": fmt_pct(float(list_author["macro_pct"])),
        "%%LIST_AUTHOR_TECHNICAL_PCT%%": fmt_pct(float(list_author["technical_pct"])),
        "%%LIST_AUTHOR_OVERALL_PCT%%": fmt_pct(float(list_author["overall_pct"])),
        "%%RATING_STYLE%%": _rating_style_html(),
        "%%RATING_LEGEND%%": _rating_legend_html(),
        "%%RATING_ACTION%%": html.escape(
            model.rating_action_for_score(float(overall["raw"]))
        ),
        "%%DAILY_CHART_STYLE%%": _daily_chart_style(),
        "%%DAILY_CHART%%": _daily_chart_html(board_entry, bundle["list"]),
        "%%LOG_RETURN_CHART%%": _log_return_chart_html(
            board_entry,
            bundle["list"],
            bundle.get("capture_kind") == "intraday",
        ),
        "%%POSITION_MODEL%%": _position_model_html(board_entry),
        "%%K_HISTORY_CHART%%": _k_history_chart_html(board_entry),
    }
    return replacements, all_match


def render_detail_html(bundle: dict[str, Any], config: dict[str, Any]) -> tuple[str, bool]:
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    replacements, all_match = _replacements(bundle, config)
    for key, value in replacements.items():
        template = template.replace(key, value)
    unresolved = sorted(set(re.findall(r"%%[A-Z0-9_]+%%", template)))
    if unresolved:
        raise RuntimeError(f"模板仍有未替换占位符: {', '.join(unresolved)}")
    return template, all_match


# Backward-compatible name for the original 931468 detail renderer.
render_html = render_detail_html


def _metric_row_html(
    class_key: str,
    label: str,
    value: float,
    is_percent: bool,
) -> str:
    if is_percent:
        width = min(100.0, max(0.0, value * 100.0))
        display = fmt_pct(value)
    else:
        width = min(100.0, max(0.0, value))
        display = f"{value:.2f}"
    return (
        f'<div class="metric-row metric--{class_key}">'
        f'<span class="metric-label">{html.escape(label)}</span>'
        f'<span class="metric-bar"><span style="width:{width:.2f}%"></span></span>'
        f'<span class="metric-value">{display}</span>'
        "</div>"
    )


def _board_card(entry: dict[str, Any], mode: str) -> str:
    values = entry[mode]
    rows = []
    for field, label, class_key in PROXY_METRICS:
        rows.append(
            _metric_row_html(
                class_key,
                label,
                float(values[field]),
                field != "score",
            )
        )
    attrs = {
        "score": f"{float(values['score']):.4f}",
        "valuation": f"{float(values['valuation_pct']):.6f}",
        "macro": f"{float(values['macro_pct']):.6f}",
        "technical": f"{float(values['technical_pct']):.6f}",
        "overall": f"{float(values['overall_pct']):.6f}",
    }
    return (
        f'<a class="idx-card" href="detail-{html.escape(entry["code"], quote=True)}.html" '
        f'data-code="{html.escape(entry["code"], quote=True)}" '
        f'data-family="{html.escape(entry["family"], quote=True)}" '
        f'data-score="{attrs["score"]}" data-valuation="{attrs["valuation"]}" '
        f'data-macro="{attrs["macro"]}" data-technical="{attrs["technical"]}" '
        f'data-overall="{attrs["overall"]}">'
        '<div class="idx-head">'
        f'<h2>{html.escape(entry["name"])}</h2>'
        f'<span class="idx-code">{html.escape(entry["symbol"])}</span>'
        '<span class="idx-arrow" aria-hidden="true">›</span>'
        '</div>'
        f'<div class="idx-rating">{_rating_badge_html(float(values["score"]))}</div>'
        f'<div class="metric-list">{"".join(rows)}</div>'
        '</a>'
    )


def _sorted_entries(entries: list[dict[str, Any]], mode: str) -> list[dict[str, Any]]:
    return sorted(entries, key=lambda item: float(item[mode]["overall_pct"]), reverse=True)


def _family_filters(entries: list[dict[str, Any]]) -> str:
    counts: dict[str, int] = {}
    for entry in entries:
        counts[entry["family"]] = counts.get(entry["family"], 0) + 1
    buttons = []
    for family, label in FAMILY_ORDER:
        count = len(entries) if family == "all" else counts.get(family, 0)
        active = " is-active" if family == "all" else ""
        buttons.append(
            f'<button type="button" class="chip{active}" data-family="{family}">'
            f'{html.escape(label)} <small>{count}</small></button>'
        )
    return "".join(buttons)


def _merged_931468_section(bundle: dict[str, Any], config: dict[str, Any]) -> str:
    latest = bundle["latest"]
    overall = latest["overall"]
    dims = latest["dimensions"]
    accounts = next(
        entry for entry in bundle["list"]["entries"] if entry["code"] == config["index_code"]
    )
    list_author = accounts["author"]
    detail_author = config["author_display"]
    metrics = "\n".join(
        f'<div class="merged-metric merged-metric--{css_key}">'
        f"<span>{html.escape(title)}</span>"
        f"<b>{fmt_pct(float(dims[key]['percentile']))}</b>"
        "</div>"
        for key, title, css_key in (
            ("valuation", "估值面历史百分位", "valuation"),
            ("macro", "宏观面历史百分位", "macro"),
            ("technical", "技术面历史百分位", "technical"),
        )
    )
    metrics += (
        '<div class="merged-metric merged-metric--overall">'
        "<span>综合评分历史百分位</span>"
        f"<b>{fmt_pct(float(overall['percentile']))}</b>"
        "</div>"
    )
    return f"""
    <section class="merged-card" id="merged-931468" aria-labelledby="merged-931468-title">
      <div class="merged-head">
        <div>
          <div class="eyebrow">MERGED WITH THE PREVIOUS VERSION</div>
          <h2 id="merged-931468-title">931468：上一版 12-14 详细模型（历史保留）</h2>
          <p>931468 的 2026-12-09 九指数榜单行和 2026-12-14 原始维度分详情图保留作历史对照。当前最新模型先按原模型算出数值，再套用 2026-12-18 我们自己的 17:00 结果与博主截图的固定偏移校准；本页历史详细模型保留供核对。</p>
        </div>
        <a class="merged-link" href="detail-931468.html">打开 12-14 历史详细看板 →</a>
      </div>
      <div class="merged-grid">
        <div>
          <div class="merged-kicker">12-14 详细模型回算 · 历史口径（{html.escape(latest["date"])}）</div>
          <div class="merged-score"><span class="big">{fmt_score(float(overall["raw"]))}</span><span class="max">/ 100</span></div>
          <div class="merged-meta">综合分位 {fmt_pct(float(overall["percentile"]))} · {html.escape(overall["rating"])}</div>
        </div>
        <div class="merged-metrics">
          {metrics}
        </div>
      </div>
      <div class="merged-anchors">
        <div class="merged-anchor">
          <span class="merged-anchor-label">2026-12-09 作者九指数榜单行</span>
          综合 <b>{float(list_author["score"]):.2f}</b> · 分位 <b>{fmt_pct(float(list_author["valuation_pct"]))} / {fmt_pct(float(list_author["macro_pct"]))} / {fmt_pct(float(list_author["technical_pct"]))} / {fmt_pct(float(list_author["overall_pct"]))}</b>
        </div>
        <div class="merged-anchor">
          <span class="merged-anchor-label">2026-12-14 作者单指数详情图</span>
          综合 <b>{float(detail_author["score"]):.2f}</b> · 原始维度 <b>{float(detail_author["valuation_raw"]):.2f}/34、{float(detail_author["macro_raw"]):.2f}/26、{float(detail_author["technical_raw"]):.2f}/40</b> · 分位 <b>{float(detail_author["valuation_pct"]):.2f}% / {float(detail_author["macro_pct"]):.2f}% / {float(detail_author["technical_pct"]):.2f}% / {float(detail_author["overall_pct"]):.2f}%</b>
        </div>
      </div>
    </section>
    """


def _list_replacements(
    bundle: dict[str, Any], config: dict[str, Any]
) -> dict[str, str]:
    listing = bundle["list"]
    entries = listing["entries"]
    default_mode = str(config.get("list_default_mode", "author"))
    if default_mode not in ("author", "latest"):
        raise ValueError("list_default_mode 只能是 author 或 latest")
    author_default = default_mode == "author"
    author_cards = "\n".join(
        _board_card(entry, "author") for entry in _sorted_entries(entries, "author")
    )
    latest_cards = "\n".join(
        _board_card(entry, "latest") for entry in _sorted_entries(entries, "latest")
    )
    initial_date = listing["anchor_date"] if author_default else listing["latest_date"]
    initial_label = "作者原榜" if author_default else "最新模型"
    source_title = str(listing.get("source_title") or "")
    source_url = str(listing.get("source_article") or "")
    return {
        "%%PAGE_TITLE%%": "红利V6策略 · 九只红利指数每日评分（复刻）",
        "%%DEFAULT_MODE%%": default_mode,
        "%%INDEX_COUNT%%": str(len(entries)),
        "%%ANCHOR_DATE%%": html.escape(str(listing["anchor_date"])),
        "%%LATEST_ANCHOR_DATE%%": html.escape(str(listing["latest_calibration_date"])),
        "%%LATEST_ANCHOR_REF%%": html.escape(
            str(listing.get("latest_calibration_reference") or "#"), quote=True
        ),
        "%%LATEST_DATE%%": html.escape(str(listing["latest_date"])),
        "%%INITIAL_DATE%%": html.escape(str(initial_date)),
        "%%INITIAL_MODE_LABEL%%": initial_label,
        "%%AUTHOR_TAB_CLASS%%": "is-active" if author_default else "",
        "%%LATEST_TAB_CLASS%%": "" if author_default else "is-active",
        "%%AUTHOR_SELECTED%%": "true" if author_default else "false",
        "%%LATEST_SELECTED%%": "false" if author_default else "true",
        "%%AUTHOR_BOARD_HIDDEN%%": "" if author_default else "hidden",
        "%%LATEST_BOARD_HIDDEN%%": "hidden" if author_default else "",
        "%%AUTHOR_NOTE_HIDDEN%%": "" if author_default else "hidden",
        "%%LATEST_NOTE_HIDDEN%%": "hidden" if author_default else "",
        "%%AUTHOR_BOARD%%": author_cards,
        "%%LATEST_BOARD%%": latest_cards,
        "%%MERGED_931468%%": _merged_931468_section(bundle, config),
        "%%FAMILY_FILTERS%%": _family_filters(entries),
        "%%DAMPING_TEXT%%": f"{float(listing['damping']):g}",
        "%%DETAIL_ANCHOR_DATE%%": html.escape(str(config["anchor_date"])),
        "%%SOURCE_ACCOUNT%%": html.escape(str(config["source_account"])),
        "%%SOURCE_TITLE%%": html.escape(source_title),
        "%%SOURCE_URL%%": html.escape(source_url, quote=True),
        "%%GENERATED_AT%%": html.escape(str(bundle["generated_at"])),
        "%%FETCH_NOTE%%": html.escape(_fetch_note(bundle["fetch"], config)),
        "%%RATING_STYLE%%": _rating_style_html(),
        "%%RATING_LEGEND%%": _rating_legend_html(),
    }


def render_list_html(bundle: dict[str, Any], config: dict[str, Any]) -> str:
    template = LIST_TEMPLATE_PATH.read_text(encoding="utf-8")
    for key, value in _list_replacements(bundle, config).items():
        template = template.replace(key, value)
    unresolved = sorted(set(re.findall(r"%%[A-Z0-9_]+%%", template)))
    if unresolved:
        raise RuntimeError(f"榜单模板仍有未替换占位符: {', '.join(unresolved)}")
    return template


def _latest_replacements(
    bundle: dict[str, Any], config: dict[str, Any]
) -> dict[str, str]:
    listing = bundle["list"]
    entries = listing["entries"]
    latest_cards = "\n".join(
        _board_card(entry, "latest") for entry in _sorted_entries(entries, "latest")
    )
    source_title = str(listing.get("source_title") or "")
    source_url = str(listing.get("source_article") or "")
    return {
        "%%PAGE_TITLE%%": "红利V6 · 九只红利指数最新模型得分",
        "%%INDEX_COUNT%%": str(len(entries)),
        "%%LATEST_DATE%%": html.escape(str(listing["latest_date"])),
        "%%ANCHOR_DATE%%": html.escape(str(listing["anchor_date"])),
        "%%LATEST_ANCHOR_DATE%%": html.escape(str(listing["latest_calibration_date"])),
        "%%LATEST_ANCHOR_REF%%": html.escape(
            str(listing.get("latest_calibration_reference") or "#"), quote=True
        ),
        "%%DETAIL_ANCHOR_DATE%%": html.escape(str(config["anchor_date"])),
        "%%DAMPING_TEXT%%": f"{float(listing['damping']):g}",
        "%%LATEST_BOARD%%": latest_cards,
        "%%FAMILY_FILTERS%%": _family_filters(entries),
        "%%GENERATED_AT%%": html.escape(str(bundle["generated_at"])),
        "%%FETCH_NOTE%%": html.escape(_fetch_note(bundle["fetch"], config)),
        "%%SOURCE_ACCOUNT%%": html.escape(str(config["source_account"])),
        "%%SOURCE_TITLE%%": html.escape(source_title),
        "%%SOURCE_URL%%": html.escape(source_url, quote=True),
        "%%RATING_STYLE%%": _rating_style_html(),
        "%%RATING_LEGEND%%": _rating_legend_html(),
    }


def render_latest_html(bundle: dict[str, Any], config: dict[str, Any]) -> str:
    template = LATEST_TEMPLATE_PATH.read_text(encoding="utf-8")
    for key, value in _latest_replacements(bundle, config).items():
        template = template.replace(key, value)
    unresolved = sorted(set(re.findall(r"%%[A-Z0-9_]+%%", template)))
    if unresolved:
        raise RuntimeError(f"最新模型页模板仍有未替换占位符: {', '.join(unresolved)}")
    return template


def _proxy_metric_rows(entry: dict[str, Any]) -> str:
    values = entry["latest"]
    return "".join(
        _metric_row_html(
            class_key,
            label,
            float(values[field]),
            field != "score",
        )
        for field, label, class_key in PROXY_METRICS
    )


def _delta_cell(delta: float, suffix: str = "") -> str:
    if abs(delta) < 0.005:
        return '<td class="delta delta-flat">0.00' + suffix + "</td>"
    css = "delta-up" if delta > 0 else "delta-down"
    sign = "+" if delta > 0 else "−"
    return f'<td class="delta {css}">{sign}{abs(delta):.2f}{suffix}</td>'


def _proxy_compare_rows(entry: dict[str, Any]) -> str:
    author = entry["author"]
    latest = entry["latest"]
    rows = []
    for field, label, _ in PROXY_METRICS:
        if field == "score":
            author_text = f"{float(author[field]):.2f}"
            latest_text = f"{float(latest[field]):.2f}"
            delta = float(latest[field]) - float(author[field])
            delta_html = _delta_cell(delta)
        else:
            author_text = fmt_pct(float(author[field]))
            latest_text = fmt_pct(float(latest[field]))
            delta = (float(latest[field]) - float(author[field])) * 100.0
            delta_html = _delta_cell(delta, "pp")
        rows.append(
            "<tr>"
            f"<td>{html.escape(label)}</td>"
            f'<td class="author-value">{author_text}</td>'
            f'<td class="num">{latest_text}</td>'
            f"{delta_html}"
            "</tr>"
        )
    return "".join(rows)


def _proxy_factor_cards(entry: dict[str, Any]) -> str:
    cards = []
    for key in DIM_ORDER:
        dim = entry["latest"]["dimensions"][key]
        group = model.GROUPS[key]
        cards.append(
            _factor_card_markup(
                key,
                dim["title"],
                float(group["max"]),
                dim["factors"],
            )
        )
    return "\n".join(cards)


def render_proxy_detail_html(
    entry: dict[str, Any], bundle: dict[str, Any], config: dict[str, Any]
) -> str:
    template = PROXY_DETAIL_TEMPLATE_PATH.read_text(encoding="utf-8")
    listing = bundle["list"]
    replacements = {
        "%%PAGE_TITLE%%": html.escape(
            f"{entry['name']} {entry['symbol']} · 单指数拆解 · 红利V6复刻"
        ),
        "%%NAME%%": html.escape(entry["name"]),
        "%%SYMBOL%%": html.escape(entry["symbol"]),
        "%%FAMILY_LABEL%%": html.escape(entry["family_label"]),
        "%%ANCHOR_DATE%%": html.escape(str(listing["anchor_date"])),
        "%%LATEST_ANCHOR_DATE%%": html.escape(str(listing["latest_calibration_date"])),
        "%%LATEST_ANCHOR_REF%%": html.escape(
            str(listing.get("latest_calibration_reference") or "#"), quote=True
        ),
        "%%LATEST_DATE%%": html.escape(str(listing["latest_date"])),
        "%%LATEST_METRIC_ROWS%%": _proxy_metric_rows(entry),
        "%%COMPARE_ROWS%%": _proxy_compare_rows(entry),
        "%%FACTOR_CARDS%%": _proxy_factor_cards(entry),
        "%%DAMPING_TEXT%%": f"{float(listing['damping']):g}",
        "%%SAMPLE_START%%": html.escape(str(entry["latest"]["sample_start"])),
        "%%SAMPLE_END%%": html.escape(str(entry["latest"]["sample_end"])),
        "%%SAMPLE_COUNT%%": str(entry["latest"]["sample_count"]),
        "%%GENERATED_AT%%": html.escape(str(bundle["generated_at"])),
        "%%FETCH_NOTE%%": html.escape(_fetch_note(bundle["fetch"], config)),
        "%%SOURCE_ACCOUNT%%": html.escape(str(config["source_account"])),
        "%%SOURCE_TITLE%%": html.escape(str(listing.get("source_title") or "")),
        "%%SOURCE_URL%%": html.escape(str(listing.get("source_article") or ""), quote=True),
        "%%RATING_STYLE%%": _rating_style_html(),
        "%%RATING_LEGEND%%": _rating_legend_html(),
        "%%RATING_BADGE%%": _rating_badge_html(float(entry["latest"]["score"])),
        "%%DAILY_CHART_STYLE%%": _daily_chart_style(),
        "%%DAILY_CHART%%": _daily_chart_html(entry, listing),
        "%%LOG_RETURN_CHART%%": _log_return_chart_html(
            entry,
            listing,
            bundle.get("capture_kind") == "intraday",
        ),
        "%%POSITION_MODEL%%": _position_model_html(entry),
        "%%K_HISTORY_CHART%%": _k_history_chart_html(entry),
    }
    for key, value in replacements.items():
        template = template.replace(key, value)
    unresolved = sorted(set(re.findall(r"%%[A-Z0-9_]+%%", template)))
    if unresolved:
        raise RuntimeError(f"{entry['code']} 详情模板仍有未替换占位符: {', '.join(unresolved)}")
    return template


def _signed_market_pct(value: float | None) -> tuple[str, str]:
    if value is None:
        return "—", "benchmark-flat"
    percent = float(value) * 100.0
    css = (
        "benchmark-up"
        if percent > 0.004
        else "benchmark-down"
        if percent < -0.004
        else "benchmark-flat"
    )
    return f"{percent:+.2f}%", css


def render_benchmark_backtest_html(broad: dict[str, Any]) -> str:
    bt = broad.get("backtest")
    if not isinstance(bt, dict):
        return (
            '<section class="card backtest-card" id="strategy-backtest">'
            "<h2>仓位纪律回测</h2>"
            '<p class="benchmark-note">该宽基的回测数据尚未生成。</p>'
            "</section>"
        )
    strategy_text, strategy_class = _signed_market_pct(
        float(bt.get("strategy_return", 0.0))
    )
    index_text, index_class = _signed_market_pct(float(bt.get("index_return", 0.0)))
    static_text, static_class = _signed_market_pct(
        float(bt.get("static_return", 0.0))
    )
    mdd_text, mdd_class = _signed_market_pct(float(bt.get("max_drawdown", 0.0)))
    profit = float(bt.get("profit_per_100k", 0.0))
    profit_class = (
        "benchmark-up"
        if profit > 0
        else "benchmark-down"
        if profit < 0
        else "benchmark-flat"
    )
    profit_text = f"{profit:+,.0f} 元"
    pause_new = int(bt.get("k_paused_days", 0))
    pause_old = int(bt.get("k_paused_days_before_override", 0))
    lookback = int(bt.get("lookback_days", 252))
    avg_exposure = float(bt.get("avg_exposure", 0.0)) * 100.0
    start_date = html.escape(str(bt.get("start_date", "")))
    end_date = html.escape(str(bt.get("end_date", "")))
    base_weight = float(bt.get("base_weight", 0.3)) * 100.0
    initial_weight = float(bt.get("initial_weight", 0.3)) * 100.0
    c1 = float(bt.get("c1", 3.0))
    baseline_c1 = float(bt.get("baseline_c1", 3.0))
    fee = float(bt.get("fee", 0.001)) * 100.0
    sell_profit_target = float(bt.get("sell_profit_target", 0.10)) * 100.0
    max_position = float(bt.get("max_position", 1.0)) * 100.0
    configured_max_position = (
        float(bt.get("configured_max_position", bt.get("max_position", 1.0))) * 100.0
    )
    k_cap = float(bt.get("k_cap", 1.0 / 3.0))
    k_cap_text = "1/3" if abs(k_cap - 1.0 / 3.0) < 1e-6 else f"{k_cap:.2f}"
    buy_count = int(bt.get("buy_count", 0))
    sell_count = int(bt.get("sell_count", 0))
    loss_sell_count = int(bt.get("loss_sell_count", 0))
    trend_exit_count = int(bt.get("trend_exit_count", 0))
    trend_loss_sell_count = int(bt.get("trend_loss_sell_count", 0))
    full_buy_count = int(bt.get("full_buy_count", 0))
    full_sell_count = int(bt.get("full_sell_count", 0))
    full_loss_sell_count = int(bt.get("full_loss_sell_count", 0))
    full_trend_exit_count = int(bt.get("full_trend_exit_count", 0))
    full_trend_loss_sell_count = int(bt.get("full_trend_loss_sell_count", 0))
    full_return_text, full_return_class = _signed_market_pct(
        float(bt.get("full_strategy_return", 0.0))
    )
    full_mdd_text, full_mdd_class = _signed_market_pct(
        float(bt.get("full_max_drawdown", 0.0))
    )
    full_avg_exposure = float(bt.get("full_avg_exposure", 0.0)) * 100.0
    two_month_text, two_month_class = _signed_market_pct(
        bt.get("two_month_return")
    )
    two_month_mdd_text, two_month_mdd_class = _signed_market_pct(
        bt.get("two_month_max_drawdown")
    )
    two_month_days = int(bt.get("two_month_days", 40) or 40)
    two_month_start_date = html.escape(
        str(bt.get("two_month_start_date") or "")
    )
    rolling = bt.get("rolling") or {}
    annual = bt.get("annual") or []
    dynamic = bt.get("dynamic_max_position") or {}
    dynamic_caps = [float(value) for value in dynamic.get("candidates_pct", [])]
    cap_span_text = (
        f"{min(dynamic_caps):g}%–{max(dynamic_caps):g}%"
        if dynamic_caps
        else f"{configured_max_position:g}%"
    )
    cap_current_text = f"{max_position:g}%"
    ma_days = int(bt.get("trend_ma_days", 0) or 0)
    trend_action = str(bt.get("trend_action", "block_buy"))
    cap_lookback = int(dynamic.get("lookback_days", lookback) or lookback)
    hysteresis = float(dynamic.get("hysteresis_pct", 0.0))
    latest_ma = bt.get("trend_ma_latest")
    above_ma = bt.get("above_trend_ma")
    latest_close = bt.get("latest_close")
    ma_text = f"{float(latest_ma):,.2f}" if latest_ma is not None else "—"
    close_text = f"{float(latest_close):,.2f}" if latest_close is not None else "—"
    if above_ma is True:
        ma_state_text = "站上 40 日均线"
    elif above_ma is False:
        ma_state_text = "低于 40 日均线"
    else:
        ma_state_text = "均线数据不足"
    annual_html = ""
    for item in annual:
        if str(item.get("year", "")) < "2016":
            continue
        year_value = float(item.get("return", 0.0))
        year_text, year_class = _signed_market_pct(year_value)
        marker = "*" if item.get("partial") else ""
        annual_html += (
            '<span class="backtest-year">'
            f'<span>{html.escape(str(item.get("year", "")))}{marker}</span>'
            f'<b class="{year_class}">{year_text}</b></span>'
        )
    rolling_html = ""
    if rolling:
        rolling_html = (
            '<p class="benchmark-note">'
            f'历史滚动一年（从 {html.escape(str(bt.get("full_start_date", "")))} '
            "起的全部历史连续执行）："
            f'<b>{int(rolling.get("windows", 0)):,}</b> 个 252 日窗口，'
            f'<b>{float(rolling.get("negative_share", 0.0)) * 100:.1f}%</b> 亏损，'
            f'中位数 <b>{float(rolling.get("median", 0.0)) * 100:+.1f}%</b>，'
            f'最差 <b>{float(rolling.get("worst", 0.0)) * 100:+.1f}%</b>，'
            f'最好 <b>{float(rolling.get("best", 0.0)) * 100:+.1f}%</b>。'
            "</p>"
        )
    dynamic_note = ""
    if dynamic:
        dynamic_note = (
            f"每日用过去 <b>{cap_lookback}</b> 个交易日在 <b>{cap_span_text}</b> "
            f"中重选最大仓位（5% 一档）；新上限的 {cap_lookback} 日策略收益"
            f"需比原上限高出 <b>{hysteresis:g}</b> 个百分点才切换。"
        )
    if ma_days <= 0:
        trend_note = ""
    elif trend_action == "block_buy":
        trend_note = (
            f"收盘价不高于 <b>{ma_days}</b> 日均线时只禁止新增买入，"
            "不会强制卖出已有持仓；重新站上均线后按 K/x 规则买入。"
        )
    else:
        trend_note = (
            f"收盘价不高于 <b>{ma_days}</b> 日均线时，下一交易日收盘清仓；"
            "重新站上均线后按 K/x 规则买入。均线退出可能亏损卖出。"
        )
    candidate_rows = dynamic.get("candidate_returns") or []
    candidate_table = ""
    if candidate_rows:
        selected_cap = max_position
        rows_html = []
        all_zero_returns = True
        for item in candidate_rows:
            cap_pct = float(item.get("cap_pct", 0.0))
            trailing_return = float(item.get("return", 0.0))
            if abs(trailing_return) > 1e-12:
                all_zero_returns = False
            cap_class = "cap-selected" if abs(cap_pct - selected_cap) < 1e-6 else ""
            return_text, return_class = _signed_market_pct(trailing_return)
            rows_html.append(
                f'<tr class="{cap_class}"><td>{cap_pct:g}%</td>'
                f'<td class="{return_class}">{return_text}</td>'
                f'<td>{"当前" if cap_class else ""}</td></tr>'
            )
        zero_note = (
            '<p class="benchmark-note">当前低于均线，各候选上限最近 40 个交易日的'
            "策略收益相同，因此上限保持不变；重新站上均线后才会重新比较。</p>"
            if all_zero_returns and above_ma is False
            else ""
        )
        candidate_table = (
            '<div class="cap-reselect">'
            "<p><b>当前重选依据</b>"
            f"（{html.escape(str(dynamic.get('latest_window_start') or ''))}"
            f" → {end_date}）：候选上限的最近 {cap_lookback} 个交易日策略收益。</p>"
            '<table class="cap-table"><thead><tr>'
            "<th>候选上限</th><th>最近两个月策略收益</th><th>选中</th>"
            f"</tr></thead><tbody>{''.join(rows_html)}</tbody></table>"
            f"{zero_note}</div>"
        )
    history_rows = dynamic.get("history") or []
    history_table = ""
    if history_rows:
        history_html_rows = []
        for item in history_rows[-10:]:
            day = html.escape(str(item.get("date", "")))
            window_start = html.escape(str(item.get("window_start") or "—"))
            item_close = item.get("close")
            item_ma = item.get("ma")
            item_close_text = (
                f"{float(item_close):,.2f}" if item_close is not None else "—"
            )
            item_ma_text = f"{float(item_ma):,.2f}" if item_ma is not None else "—"
            item_above = item.get("above_ma")
            state_text = (
                "站上（可买）"
                if item_above is True
                else "跌破（禁买）"
                if item_above is False
                else "—"
            )
            history_html_rows.append(
                "<tr>"
                f"<td>{day}</td><td>{window_start}</td>"
                f"<td>{item_close_text}</td><td>{item_ma_text}</td>"
                f"<td>{state_text}</td><td>{float(item.get('cap_pct', 0.0)):g}%</td>"
                "</tr>"
            )
        history_table = (
            '<div class="cap-history">'
            "<p><b>最近 10 个交易日的两月窗口与重选上限</b>"
            "（窗口起点为比较回报的 40 日前收盘；日线更新后自动重算）。</p>"
            '<table class="cap-table"><thead><tr>'
            "<th>日期</th><th>窗口起点</th><th>收盘</th><th>40日均线</th>"
            "<th>状态</th><th>重选上限</th>"
            f"</tr></thead><tbody>{''.join(history_html_rows)}</tbody></table></div>"
        )
    if trend_action == "block_buy":
        trend_rule_note = (
            "均线只用于拦截均线下方的买入，不会强制卖出已有持仓。"
        )
        full_trend_note = ""
        assumption_note = (
            "40日均线只禁止在均线下方新增买入、不会强制卖出；"
            "每天用最近40日重选仓位上限"
        )
    elif trend_action == "exit":
        trend_rule_note = "收盘跌破均线是独立的清仓信号，不受“盈利才卖”限制。"
        full_trend_note = (
            f"；均线退出 {full_trend_exit_count} 次，"
            f"其中亏损卖出 {full_trend_loss_sell_count} 次"
        )
        assumption_note = (
            "40日均线退出、每天用最近40日重选仓位上限、均线退出可能亏损卖出"
        )
    else:
        trend_rule_note = ""
        full_trend_note = ""
        assumption_note = "每天用最近40日重选仓位上限"
    return f"""
      <section class="card backtest-card" id="strategy-backtest" aria-labelledby="backtest-title">
        <div class="panel-head">
          <h2 id="backtest-title">仓位纪律回测 · 两月均线 + 每日重选上限</h2>
          <span>{start_date} → {end_date}</span>
        </div>
        <div class="strategy-param-strip">
          <span>动态上限 <b>{cap_span_text}</b>（当前 {cap_current_text}）</span>
          <span>均线窗口 <b>{ma_days}日</b></span>
          <span>重选窗口 <b>{cap_lookback}日</b></span>
          <span>净盈利阈值 <b>{sell_profit_target:g}%</b></span>
          <span>加仓暂停线 <b>k ≥ {k_cap_text}</b></span>
        </div>
        <p class="benchmark-note">以 <b>10 万元总资金</b>、起始 <b>{initial_weight:g}%</b> 仓位（{base_weight:g}% 为 w0）计算。{dynamic_note}{trend_note}有效仓位上限 = <b>min(x1×w0, 当前动态上限)</b>。净盈利达到 {sell_profit_target:g}% 且仓位高于有效上限时，才把超过部分减回有效上限；x2 不再单独触发卖出。K 只决定是否允许加仓和 x1 上限。</p>
        <div class="benchmark-stat-grid">
          <div class="benchmark-stat"><span>近一年策略账户盈亏</span><b class="{strategy_class}">{strategy_text}</b><small>最近 {lookback} 个交易日</small></div>
          <div class="benchmark-stat"><span>10 万元账户盈亏</span><b class="{profit_class}">{profit_text}</b><small>起始 {initial_weight:g}% 指数 + {100 - initial_weight:g}% 现金</small></div>
          <div class="benchmark-stat"><span>最大回撤</span><b class="{mdd_class}">{mdd_text}</b><small>平均仓位 {avg_exposure:.1f}% · 买入 {buy_count} / 卖出 {sell_count}</small></div>
          <div class="benchmark-stat"><span>K≥{k_cap_text} 暂停天数</span><b class="benchmark-flat">{pause_new}/{lookback}</b><small>调整前 {pause_old}/{lookback} · 宽基 c1={c1:.1f}</small></div>
        </div>
        <p class="backtest-line">同期指数 <b class="{index_class}">{index_text}</b>；30% 静态持仓 <b class="{static_class}">{static_text}</b>。当前收盘 {close_text}，40日均线 {ma_text}，<b>{ma_state_text}</b>。最近 {two_month_days} 个交易日（{two_month_start_date} 起）策略账户 <b class="{two_month_class}">{two_month_text}</b>，区间回撤 <b class="{two_month_mdd_class}">{two_month_mdd_text}</b>。最近一年亏损卖出 <b>{loss_sell_count}</b> 次；全历史买入 {full_buy_count} 次、卖出 {full_sell_count} 次，其中亏损卖出 <b>{full_loss_sell_count}</b> 次。历史结果不构成未来收益承诺。</p>
        <details class="backtest-details">
          <summary>回测规则、每日重选记录、年度收益和滚动一年分布（点开）</summary>
          <div class="backtest-body">
            <p><b>策略规则：</b>初始仓位 {initial_weight:g}%、w0={base_weight:g}%；x=w/w0。{dynamic_note}{trend_note}{trend_rule_note}有效上限 = min(x1×w0, 当前动态上限)。若收盘站上均线、k&lt;{k_cap_text} 且当前仓位低于有效上限，按信号买入至有效上限。其他卖出不再使用 x2：只有持仓相对平均成本（含买入费用）的净盈利达到 {sell_profit_target:g}%，且当前仓位高于有效上限时，才按信号把仓位减回有效上限。信号按当日收盘计算，下一交易日收盘成交；盈利减仓执行时仍要求净盈利不低于 {sell_profit_target:g}%，否则取消卖单；买入也只在目标仓位高于当前仓位时执行。单边费用 {fee:g}%；现金无利息；不使用杠杆；用指数价格，不含分红，也不考虑 ETF 跟踪误差。</p>
            <p><b>K 参数：</b>本页宽基使用 c1={c1:.1f}，原全局参数 c1={baseline_c1:.1f}。过去一年 K 触顶暂停天数从 {pause_old}/{lookback} 降到 {pause_new}/{lookback}；这增加了加仓机会，也增加了风险暴露。</p>
            <p><b>全历史连续执行</b>（{html.escape(str(bt.get("full_start_date", "")))} 至 {html.escape(str(bt.get("full_end_date", "")))}）：累计收益 <b class="{full_return_class}">{full_return_text}</b>，最大回撤 <b class="{full_mdd_class}">{full_mdd_text}</b>，平均仓位 {full_avg_exposure:.1f}%{full_trend_note}。</p>
            {candidate_table}
            {history_table}
            {rolling_html}
            {('<p class="benchmark-note">历史自然年策略收益（连续执行，非每年重新起步；带 * 为年内数据）：</p><div class="backtest-years">' + annual_html + "</div>") if annual_html else ""}
            <p class="benchmark-note"><b>口径限制：</b>这套模型的原始规则只规定仓位区间，不规定“分批”的具体金额；{assumption_note}，都是为了得到可复算结果而加入的假设。若改用其他均线窗口、重选窗口、候选上限、切换缓冲、盈利阈值、清仓/固定股数卖出、不同初始仓位或成交时点，结果会变化。回测不是实盘，不是收益承诺。</p>
          </div>
        </details>
      </section>
    """


def render_benchmark_strategy_note(broad: dict[str, Any]) -> str:
    position = broad.get("position_model") or {}
    bt = broad.get("backtest") or {}
    if not position or not isinstance(bt, dict):
        return ""
    try:
        x1 = float(position["x1"])
        k_raw = float(position.get("k_raw", position.get("k", 0.0)))
        w0_demo = float(position.get("default_w0_pct", 30.0))
        w_demo = float(position.get("default_w_pct", 30.0))
    except (KeyError, TypeError, ValueError):
        return ""
    max_position = float(bt.get("max_position", 1.0)) * 100.0
    configured_max_position = (
        float(bt.get("configured_max_position", bt.get("max_position", 1.0))) * 100.0
    )
    profit_target = float(bt.get("sell_profit_target", 0.10)) * 100.0
    k_cap = float(bt.get("k_cap", 1.0 / 3.0))
    k_cap_text = "1/3" if abs(k_cap - 1.0 / 3.0) < 1e-6 else f"{k_cap:.2f}"
    dynamic = bt.get("dynamic_max_position") or {}
    dynamic_caps = [float(value) for value in dynamic.get("candidates_pct", [])]
    cap_span_text = (
        f"{min(dynamic_caps):g}%–{max(dynamic_caps):g}%"
        if dynamic_caps
        else f"{configured_max_position:g}%"
    )
    ma_days = int(bt.get("trend_ma_days", 0) or 0)
    trend_action = str(bt.get("trend_action", "block_buy"))
    above_ma = bt.get("above_trend_ma")
    latest_ma = bt.get("trend_ma_latest")
    latest_close = bt.get("latest_close")
    ma_text = f"{float(latest_ma):,.2f}" if latest_ma is not None else "—"
    close_text = f"{float(latest_close):,.2f}" if latest_close is not None else "—"
    if above_ma is True:
        ma_state_text = "站上均线，允许按 K 规则买入"
    elif above_ma is False:
        ma_state_text = "低于均线，禁止新增买入（不强制卖出）"
    else:
        ma_state_text = "均线数据不足"
    effective_limit = min(x1 * w0_demo, max_position)
    latest_exposure = float(bt.get("latest_exposure", 0.0)) * 100.0
    paused = bool(position.get("k_paused"))
    if above_ma is False:
        if trend_action == "exit":
            signal_text = (
                f"当前收盘 {close_text} 低于 {ma_days} 日均线 {ma_text}，"
                "策略处于清仓状态；重新站上均线后才允许买入。"
            )
        else:
            signal_text = (
                f"当前收盘 {close_text} 低于 {ma_days} 日均线 {ma_text}，"
                "禁止新增买入；已有持仓不会因均线卖出，重新站上均线后才允许加仓。"
            )
    elif paused:
        signal_text = (
            f'当前 k_raw={k_raw:.3f}，达到暂停线，暂停加仓；'
            "若后续已有持仓盈利达标且高于有效上限，仍按规则减仓。"
        )
    else:
        add_room = max(0.0, effective_limit - w_demo)
        if add_room <= 0.005:
            signal_text = (
                f"当前 k_raw={k_raw:.3f}，未触发暂停；按默认 {w_demo:g}% 仓位已在上限，"
                "默认情景下不需要加仓（实际仓位低于上限时再补到上限）。"
            )
        else:
            signal_text = (
                f'当前 k_raw={k_raw:.3f}，未触发暂停；按默认 {w_demo:g}% 仓位，'
                f'最多可加到有效上限（差额约 {add_room:.2f}% 总资金）。'
            )
    return f"""
      <div class="strategy-cap-note" id="strategy-guide">
        <p><b>本页策略参数：</b>动态上限 <b>{cap_span_text}</b>（当前 <b>{max_position:g}%</b>，每天按最近 {int(dynamic.get("lookback_days", 40) or 40)} 个交易日重选）；{ma_days} 日均线只过滤买入、不强制卖出；净盈利 ≥ <b>{profit_target:g}%</b> 才做盈利减仓；加仓暂停线 <b>k ≥ {k_cap_text}</b>。当前模拟仓位约 <b>{latest_exposure:.1f}%</b>；即使仓位高于上限，净盈利未达到 {profit_target:g}% 也不会减仓。</p>
        <p><b>加仓看：</b>先看均线：<b>{ma_state_text}</b>（收盘 {close_text} / {ma_days}日均线 {ma_text}）。只有站上均线、k &lt; {k_cap_text} 且当前仓位低于有效上限时才加仓；有效上限 = min(x1×w0, 当前动态上限 {max_position:g}%)。按默认 w0={w0_demo:g}%，当前有效上限为 <b>{effective_limit:.2f}%</b>。{html.escape(signal_text)}</p>
        <p><b>减仓看：</b>均线不触发卖出；只有净盈利达到 {profit_target:g}%（当前价 ÷ 平均成本 − 1）且仓位高于有效上限，才减回有效上限。每次金额 = 仓位差 × 总资金。</p>
        <p>每天收盘后会用最近 {int(dynamic.get("lookback_days", 40) or 40)} 个交易日重新比较候选上限，再决定第二天的动态上限；页面回测卡里有重选依据和最近 10 个交易日记录。x2 不单独触发卖出。</p>
      </div>
    """


def render_benchmark_detail_html(
    broad: dict[str, Any],
    bundle: dict[str, Any],
    config: dict[str, Any],
) -> str:
    template = BENCHMARK_DETAIL_TEMPLATE_PATH.read_text(encoding="utf-8")
    official = broad.get("official") or {}
    code = str(broad["code"])
    name = str(broad["name"])
    symbol = str(broad["symbol"])
    latest_entry = {
        "code": code,
        "symbol": symbol,
        "name": name,
        "latest": {
            "log_return": broad.get("log_return"),
            "position_model": broad.get("position_model"),
            "k_history": broad.get("k_history"),
        },
    }
    chart_html = _log_return_chart_html(
        latest_entry,
        bundle["list"],
        bundle.get("capture_kind") == "intraday",
        {"points": broad.get("history") or []},
    )
    position_html = _position_model_html(latest_entry)
    backtest_html = render_benchmark_backtest_html(broad)
    strategy_note_html = render_benchmark_strategy_note(broad)
    daily_return, daily_class = _signed_market_pct(official.get("daily_return"))
    return20, return20_class = _signed_market_pct(official.get("return20"))
    return60, return60_class = _signed_market_pct(official.get("return60"))
    latest_date = str(bundle["list"]["latest_date"])
    official_date = str(official.get("date") or latest_date)
    close = (
        f"{float(official['close']):,.2f}"
        if official.get("close") is not None
        else "—"
    )
    replacements = {
        "%%PAGE_TITLE%%": html.escape(
            f"{name} {symbol} · 对数收益率与仓位纪律 · 宽基参照"
        ),
        "%%NAME%%": html.escape(name),
        "%%SYMBOL%%": html.escape(symbol),
        "%%LATEST_DATE%%": html.escape(latest_date),
        "%%OFFICIAL_DATE%%": html.escape(official_date),
        "%%CLOSE%%": html.escape(close),
        "%%DAILY_RETURN%%": html.escape(daily_return),
        "%%DAILY_CLASS%%": daily_class,
        "%%RETURN20%%": html.escape(return20),
        "%%RETURN20_CLASS%%": return20_class,
        "%%RETURN60%%": html.escape(return60),
        "%%RETURN60_CLASS%%": return60_class,
        "%%LOG_RETURN_CHART%%": chart_html,
        "%%POSITION_MODEL%%": position_html,
        "%%K_HISTORY_CHART%%": _k_history_chart_html(latest_entry),
        "%%STRATEGY_CAP_NOTE%%": strategy_note_html,
        "%%BACKTEST%%": backtest_html,
        "%%DAILY_CHART_STYLE%%": _daily_chart_style(),
        "%%GENERATED_AT%%": html.escape(str(bundle["generated_at"])),
        "%%FETCH_NOTE%%": html.escape(_fetch_note(bundle["fetch"], config)),
    }
    for key, value in replacements.items():
        template = template.replace(key, value)
    unresolved = sorted(set(re.findall(r"%%[A-Z0-9_]+%%", template)))
    if unresolved:
        raise RuntimeError(
            f"{code} 宽基详情模板仍有未替换占位符: {', '.join(unresolved)}"
        )
    return template


def build_report(bundle: dict[str, Any], config: dict[str, Any]) -> str:
    latest = bundle["latest"]
    anchor = bundle["anchor"]
    author = config["author_display"]
    overall = latest["overall"]
    listing = bundle["list"]
    lines = [
        "# 红利V6策略看板（复刻） · 每日结果",
        "",
        f"生成时间：{bundle['generated_at']}（Asia/Shanghai）",
        f"数据日期：{latest['date']}（样本 {latest['sample_start']} → {latest['sample_end']}，{latest['sample_count']} 条）",
        "",
        "## 931468 单指数详情",
        "",
        f"综合值博率评分：{fmt_score(float(overall['raw']))} / 100 · {overall['rating']}",
        f"综合评分历史分位：{fmt_pct(float(overall['percentile']))}",
        "",
        "分维度：",
    ]
    for key in DIM_ORDER:
        dim = latest["dimensions"][key]
        lines.append(
            f"- {dim['title']}：原始得分 {fmt_raw(dim['raw'], dim['max'])}，"
            f"历史分位 {fmt_pct(dim['percentile'])}"
        )
    lines.extend(
        [
            "",
            f"作者基准对照（{config['anchor_date']}）：",
            f"- 截图：{fmt_score(float(author['score']))} / 100；"
            f"原始分 {float(author['valuation_raw']):.2f}/34、{float(author['macro_raw']):.2f}/26、{float(author['technical_raw']):.2f}/40；"
            f"历史分位 {author['valuation_pct']:.2f}% / {author['macro_pct']:.2f}% / {author['technical_pct']:.2f}% / {author['overall_pct']:.2f}%。",
            f"- 本模型回算：{fmt_score(float(anchor['overall']['raw']))} / 100；"
            f"历史分位 {fmt_pct(anchor['dimensions']['valuation']['percentile'])} / "
            f"{fmt_pct(anchor['dimensions']['macro']['percentile'])} / "
            f"{fmt_pct(anchor['dimensions']['technical']['percentile'])} / "
            f"{fmt_pct(anchor['overall']['percentile'])}。",
            "",
            "## 九只红利指数总榜",
            "",
            f"### 作者原榜（{listing['anchor_date']}，按综合评分历史百分位降序）",
            "",
        ]
    )
    for entry in _sorted_entries(listing["entries"], "author"):
        values = entry["author"]
        lines.append(
            f"- {entry['name']} {entry['symbol']}：综合评分 {values['score']:.2f}；"
            f"估值面 {fmt_pct(values['valuation_pct'])}；宏观面 {fmt_pct(values['macro_pct'])}；"
            f"技术面 {fmt_pct(values['technical_pct'])}；综合分位 {fmt_pct(values['overall_pct'])}"
        )
    lines.extend(
        [
            "",
            f"### 最新模型（{listing['latest_date']}，按综合评分历史百分位降序）",
            "",
        ]
    )
    for entry in _sorted_entries(listing["entries"], "latest"):
        values = entry["latest"]
        lines.append(
            f"- {entry['name']} {entry['symbol']}：综合评分 {values['score']:.2f}；"
            f"估值面 {fmt_pct(values['valuation_pct'])}；宏观面 {fmt_pct(values['macro_pct'])}；"
            f"技术面 {fmt_pct(values['technical_pct'])}；综合分位 {fmt_pct(values['overall_pct'])}"
        )
    lines.extend(
        [
            "",
            "口径说明：作者没有公开 V6 的子因子、权重和阈值。本页是自建代理模型：",
            f"- 最新模型 9 只指数先按原模型（12-09 作者原榜 + 自建因子变化 × {listing['damping']:g} 阻尼；931468 用 12-14 详细模型）计算，再套用按 {listing['latest_calibration_date']} 我们自己的 17:00 结果与博主截图拟合的固定偏移校准。",
            "- 2026-12-09 作者原榜和 2026-12-14 的 931468 详细模型保留作历史对照；12-18 的基准/目标与偏移见 `data/history/2026-12-18_1700.json`。",
            "- 932315（PE 自 2024-06 起）和 932422（PE 自 2025-04 起）的可用样本较短，历史分位参考性弱于长历史指数。",
            "",
            _fetch_note(bundle["fetch"], config) + "。",
            "仅为个人研究复刻，不构成投资建议。",
        ]
    )
    return "\n".join(lines) + "\n"


def _slot_kind_label(snapshot: dict[str, Any], *, short: bool = False) -> str:
    kind = str(snapshot.get("snapshot_kind") or "")
    if kind == "init" or snapshot.get("initialized"):
        return "初始化快照"
    if kind == "intraday":
        if short:
            return "盘中估算"
        return "盘中估算 · PE为估算"
    if kind == "close":
        return "收盘数据"
    return ""


def _slot_snapshot_payload(
    bundle: dict[str, Any],
    slot: str,
    *,
    init: bool = False,
) -> dict[str, Any]:
    if slot not in SLOT_TIMES:
        raise ValueError(f"未知更新时间点：{slot}")
    entries = []
    for entry in bundle["list"]["entries"]:
        latest = entry["latest"]
        entries.append(
            {
                "code": entry["code"],
                "symbol": entry["symbol"],
                "name": entry["name"],
                "family": entry["family"],
                "family_label": entry.get("family_label", entry["family"]),
                "score": float(latest["score"]),
                "valuation_pct": float(latest["valuation_pct"]),
                "macro_pct": float(latest["macro_pct"]),
                "technical_pct": float(latest["technical_pct"]),
                "overall_pct": float(latest["overall_pct"]),
                "log_return": float(latest.get("log_return", 0.0)),
            }
        )
    kind = "init" if init else str(bundle.get("capture_kind") or "close")
    intraday = bundle.get("intraday") or {}
    capture_time = (
        str(intraday.get("time"))
        if kind == "intraday" and intraday.get("available")
        else None
    )
    return {
        "slot": slot,
        "slot_time": SLOT_TIMES[slot],
        "generated_at": str(bundle["generated_at"]),
        "data_date": str(bundle["list"]["latest_date"]),
        "initialized": bool(init),
        "snapshot_kind": kind,
        "capture_time": capture_time,
        "pe_estimated": bool(kind == "intraday" and intraday.get("pe_estimated")),
        "entries": entries,
        "benchmark_entries": [
            {
                "code": str(item.get("code", "")),
                "symbol": str(item.get("symbol", "")),
                "name": str(item.get("name", "")),
                "log_return": item.get("log_return"),
            }
            for item in bundle.get("broad_indices", [])
        ],
    }


def _write_slot_snapshot(
    bundle: dict[str, Any],
    slot: str,
    *,
    init: bool = False,
) -> dict[str, Any]:
    payload = _slot_snapshot_payload(bundle, slot, init=init)
    SLOT_SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SLOT_SNAPSHOT_DIR / f"{slot}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tmp.replace(path)
    return payload


def _load_slot_snapshots() -> dict[str, dict[str, Any]]:
    snapshots: dict[str, dict[str, Any]] = {}
    for slot in SLOT_TIMES:
        path = SLOT_SNAPSHOT_DIR / f"{slot}.json"
        if not path.is_file():
            continue
        try:
            snapshots[slot] = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"时间点快照文件损坏：{path}") from exc
    return snapshots


def _compare_context(
    snapshots: dict[str, dict[str, Any]],
) -> tuple[str, dict[str, dict[str, Any]]]:
    if not snapshots:
        return "", {}
    compare_date = max(
        str(item.get("generated_at", "")) for item in snapshots.values()
    )[:10]
    # Keep the latest 14:40 and the latest 17:00 even when the 17:00 close is
    # still from the previous trading day.  This is what lets the 14:40 update
    # be compared against yesterday's close until today's close is published.
    active = {
        slot: item
        for slot, item in snapshots.items()
        if slot in SLOT_TIMES
    }
    return compare_date, active


def _slot_summary_html(
    snapshots: dict[str, dict[str, Any]],
    active: dict[str, dict[str, Any]],
) -> str:
    cards = []
    for slot in SLOT_ORDER:
        slot_time = SLOT_TIMES[slot]
        snap = snapshots.get(slot)
        if snap is None:
            state = "is-empty"
            status = "尚未生成"
            meta = "等待首次定时更新"
            foot = ""
        elif slot in active:
            state = "is-ready"
            status = "已更新"
            if (
                slot == "1700"
                and "1440" in active
                and str(snap.get("data_date", ""))
                < str(active["1440"].get("data_date", ""))
            ):
                status = "上一交易日收盘"
            meta = (
                f"更新于 <b>{html.escape(str(snap.get('generated_at', '')))}</b>"
                f"<br>数据日期 <b>{html.escape(str(snap.get('data_date', '')))}</b>"
            )
            if snap.get("capture_time"):
                meta += (
                    f"<br>盘中时点 <b>"
                    f"{html.escape(str(snap.get('capture_time')))}"
                    f"</b>"
                )
            kind = str(snap.get("snapshot_kind") or "")
            if snap.get("initialized") or kind == "init":
                foot = '<span class="init-tag">初始化快照</span>'
            else:
                label = _slot_kind_label(snap, short=False)
                foot = (
                    f'<span class="slot-kind-tag slot-kind-tag--{html.escape(kind)}">'
                    f"{html.escape(label)}</span>"
                    if label
                    else ""
                )
        else:
            state = "is-pending"
            status = "今日待更新"
            meta = (
                f"上次更新 <b>{html.escape(str(snap.get('generated_at', '')))}</b>"
                f"<br>上次数据日期 <b>{html.escape(str(snap.get('data_date', '')))}</b>"
            )
            foot = ""
        foot_html = f'<div class="slot-card-foot">{foot}</div>' if foot else ""
        cards.append(
            f"""
      <div class="slot-card slot-card--{slot} {state}">
        <div class="slot-card-head">
          <span class="slot-time">{slot_time}</span>
          <span class="slot-status">{status}</span>
        </div>
        <div class="slot-card-meta">{meta}</div>
        {foot_html}
      </div>"""
        )
    return "".join(cards)


def _compare_notices_html(
    active: dict[str, dict[str, Any]],
) -> str:
    notices = []
    if not active:
        notices.append(
            '<div class="notice notice--warn"><strong>暂无数据：</strong>'
            "还没有可用的时间点快照；任务会在每天 14:40 和 17:00 生成。</div>"
        )
        return "\n".join(notices)
    if any(item.get("initialized") for item in active.values()):
        notices.append(
            '<div class="notice"><strong>初始化快照：</strong>'
            "当前包含首次正式定时更新前的预览数据；之后每天 14:40 / 17:00 会自动替换。</div>"
        )
    missing_1440 = "1440" not in active
    missing_1700 = "1700" not in active
    if missing_1440 and missing_1700:
        pass
    elif missing_1700:
        notices.append(
            '<div class="notice notice--warn"><strong>17:00 收盘数据待更新：</strong>'
            "今日 17:00 官方收盘数据尚未发布或快照还没生成；数据发布后晚间会自动重试，"
            "补齐后本页会同时显示两个时段的对比。</div>"
        )
    elif missing_1440:
        notices.append(
            '<div class="notice notice--warn"><strong>14:40 无记录：</strong>'
            "今日 14:40 没有可用快照（可能非交易日或分钟行情不可用）；当前只显示 17:00 结果。</div>"
        )
    if not missing_1440 and not missing_1700:
        date_1440 = str(active["1440"].get("data_date", ""))
        date_1700 = str(active["1700"].get("data_date", ""))
        if date_1440 != date_1700:
            if date_1700 < date_1440:
                detail = (
                    "17:00 仍为上一交易日收盘，先与今天的 14:40 快照对比；"
                    "今天 17:00 收盘数据发布后会替换。"
                )
            else:
                detail = "两个时点来自不同日期，请以各自标注为准。"
            notices.append(
                '<div class="notice"><strong>跨日对比：</strong>'
                f"14:40 为 {html.escape(date_1440)}，17:00 为 {html.escape(date_1700)}；"
                f"{detail}</div>"
            )
    return "\n".join(notices)


def _delta_cell(value: float, suffix: str = "") -> str:
    if abs(value) < 0.005:
        cls = "delta-zero"
        sign = ""
    elif value > 0:
        cls = "delta-up"
        sign = "+"
    else:
        cls = "delta-down"
        sign = ""
    return f'<td class="num {cls}">{sign}{value:.2f}{suffix}</td>'


def _compare_table_html(active: dict[str, dict[str, Any]]) -> str:
    slots = [slot for slot in SLOT_ORDER if slot in active]
    if not slots:
        return '<div class="empty-compare">还没有可对比的数据。</div>'
    primary = active[slots[-1]]
    rows = sorted(
        primary.get("entries", []),
        key=lambda item: float(item.get("overall_pct", 0.0)),
        reverse=True,
    )
    by_slot = {
        slot: {
            str(item["code"]): item
            for item in active[slot].get("entries", [])
        }
        for slot in slots
    }
    both = len(slots) == 2
    groups = []
    for slot in slots:
        snap = active[slot]
        kind_label = _slot_kind_label(snap, short=True)
        kind_prefix = f"{html.escape(kind_label)} · " if kind_label else ""
        groups.append(
            f'<th colspan="6" class="slot-head slot-head--{slot}">'
            f"{html.escape(str(snap.get('slot_time', SLOT_TIMES[slot])))} 更新"
            f"<span>{kind_prefix}更新 {html.escape(str(snap.get('generated_at', '')))}"
            f" · 数据 {html.escape(str(snap.get('data_date', '')))}</span></th>"
        )
    delta_head = (
        f'<th colspan="3" rowspan="2" class="delta-head">{SLOT_TIMES["1700"]} − {SLOT_TIMES["1440"]}'
        "<span>综合分 / 综合分位 / 对数收益率</span></th>"
        if both
        else ""
    )
    subheaders = (
        "<th>综合分</th><th>综合分位</th><th>估值分位</th>"
        "<th>宏观分位</th><th>技术分位</th><th>对数收益率</th>"
    ) * len(slots)
    body_rows = []
    for item in rows:
        code = str(item["code"])
        cells = []
        for slot in slots:
            values = by_slot[slot].get(code)
            if values is None:
                cells.append('<td class="num" colspan="6">—</td>')
                continue
            score = float(values["score"])
            band = model.rating_band_for_score(score)
            cells.extend(
                [
                    f'<td class="num score-cell">'
                    f'<span class="score-value">{score:.2f}</span>'
                    f'<span class="rating-cell-action rating-text--{band["key"]}">'
                    f"{html.escape(str(band['action']))}</span></td>",
                    f'<td class="num">{float(values["overall_pct"]) * 100:.2f}%</td>',
                    f'<td class="num">{float(values["valuation_pct"]) * 100:.2f}%</td>',
                    f'<td class="num">{float(values["macro_pct"]) * 100:.2f}%</td>',
                    f'<td class="num">{float(values["technical_pct"]) * 100:.2f}%</td>',
                    '<td class="num">'
                    + (
                        f'{float(values["log_return"]) * 100:+.2f}%'
                        if "log_return" in values
                        else "—"
                    )
                    + "</td>",
                ]
            )
        if both:
            old = by_slot["1440"].get(code)
            new = by_slot["1700"].get(code)
            if old and new:
                cells.append(
                    _delta_cell(
                        float(new["score"]) - float(old["score"]),
                    )
                )
                cells.append(
                    _delta_cell(
                        (float(new["overall_pct"]) - float(old["overall_pct"]))
                        * 100.0,
                        " pp",
                    )
                )
                cells.append(
                    _delta_cell(
                        (float(new.get("log_return", 0.0)) - float(old.get("log_return", 0.0)))
                        * 100.0,
                        " pp",
                    )
                )
            else:
                cells.append('<td class="num" colspan="3">—</td>')
        href = f'detail-{code}.html#daily-chart'
        body_rows.append(
            '<tr><td class="index-cell">'
            f'<a class="index-link" href="{html.escape(href, quote=True)}" '
            f'title="查看{html.escape(str(item.get("name", "")), quote=True)}的每日17:00曲线">'
            f"<b>{html.escape(str(item.get('name', '')))}</b>"
            f"<span>{html.escape(str(item.get('symbol', '')))} · "
            f"{html.escape(str(item.get('family_label', item.get('family', ''))))}</span>"
            '<small class="curve-link">看17:00曲线 →</small>'
            f"</a></td>{''.join(cells)}</tr>"
        )
    columns = len(slots) + 1 + (1 if both else 0)
    mobile_cards = []
    for item in rows:
        code = str(item["code"])
        cells = ['<div class="m-cell m-head">指标</div>']
        for slot in slots:
            cells.append(
                f'<div class="m-cell m-head m-h{slot}">'
                f"{html.escape(SLOT_TIMES[slot])}</div>"
            )
        if both:
            cells.append('<div class="m-cell m-head m-delta-head">变化</div>')
        for label, field, is_pct in (
            ("综合分", "score", False),
            ("综合分位", "overall_pct", True),
            ("估值分位", "valuation_pct", True),
            ("宏观分位", "macro_pct", True),
            ("技术分位", "technical_pct", True),
            ("对数收益率", "log_return", True),
        ):
            cells.append(f'<div class="m-cell m-label">{label}</div>')
            values: dict[str, float] = {}
            for slot in slots:
                values_at_slot = by_slot[slot].get(code)
                if values_at_slot is None:
                    cells.append('<div class="m-cell m-val">—</div>')
                    continue
                value = float(values_at_slot[field])
                values[slot] = value
                if field == "log_return":
                    text = f"{value * 100:+.2f}%"
                else:
                    text = f"{value * 100:.2f}%" if is_pct else f"{value:.2f}"
                if field == "score":
                    band = model.rating_band_for_score(value)
                    cells.append(
                        f'<div class="m-cell m-val m-score">{text}'
                        f'<span class="m-score-action rating-text--{band["key"]}">'
                        f"{html.escape(str(band['action']))}</span></div>"
                    )
                else:
                    cells.append(f'<div class="m-cell m-val">{text}</div>')
            if both:
                if len(values) == 2:
                    delta = values["1700"] - values["1440"]
                    suffix = ""
                    if is_pct:
                        delta *= 100.0
                        suffix = " pp"
                    if abs(delta) < 0.005:
                        delta_class, sign = "delta-zero", ""
                    elif delta > 0:
                        delta_class, sign = "delta-up", "+"
                    else:
                        delta_class, sign = "delta-down", ""
                    cells.append(
                        f'<div class="m-cell m-val {delta_class}">'
                        f"{sign}{delta:.2f}{suffix}</div>"
                    )
                else:
                    cells.append('<div class="m-cell m-val">—</div>')
        href = f'detail-{code}.html#daily-chart'
        mobile_cards.append(
            '<article class="m-cmp-card">'
            '<div class="m-cmp-head">'
            f'<a class="m-cmp-link" href="{html.escape(href, quote=True)}" '
            f'title="查看{html.escape(str(item.get("name", "")), quote=True)}的每日17:00曲线">'
            f'<b>{html.escape(str(item.get("name", "")))}</b>'
            f"<span>{html.escape(str(item.get('symbol', '')))} · "
            f"{html.escape(str(item.get('family_label', item.get('family', ''))))}</span>"
            '<small class="curve-link">看17:00曲线 →</small>'
            "</a></div>"
            f'<div class="m-cmp-grid m-cmp-grid--{columns}">{"".join(cells)}</div>'
            "</article>"
        )
    return (
        '<div class="desktop-compare">'
        '<div class="table-wrap">'
        f'<table class="compare-table" aria-label="{SLOT_TIMES["1440"]} 与 {SLOT_TIMES["1700"]} 九只红利指数对比">'
        "<thead>"
        '<tr><th rowspan="2" class="col-index">指数</th>'
        f"{''.join(groups)}{delta_head}</tr>"
        f"<tr>{subheaders}</tr>"
        "</thead>"
        f"<tbody>{''.join(body_rows)}</tbody>"
        "</table></div>"
        f'<div class="table-foot">综合分变化 = {SLOT_TIMES["1700"]} − {SLOT_TIMES["1440"]}；综合分位变化单位为百分点（pp）。'
        " 对数收益率 = 100×ln(指数/前一交易日收盘)，14:40 用盘中价、17:00 用收盘价；其变化单位为百分点（pp），等于下午时段的对数收益率。"
        "只有同一天两个时段都有快照时才显示两列和变化。</div>"
        "</div>"
        f'<div class="mobile-compare">{"".join(mobile_cards)}</div>'
    )


def _broad_compare_html(
    active: dict[str, dict[str, Any]],
    broad_indices: list[dict[str, Any]] | None,
) -> str:
    """Wide-index reference block for the compare page.

    Broad indices do not have the nine-dividend author scores, so they are
    deliberately kept out of the score table and only show time-slot log
    returns plus links to their own log-return/position pages.
    """
    if not broad_indices:
        return ""
    slots = [slot for slot in SLOT_ORDER if slot in active]
    if not slots:
        return ""
    both = len(slots) == 2
    benchmark_by_slot = {
        slot: {
            str(item.get("code")): item
            for item in active[slot].get("benchmark_entries", [])
        }
        for slot in slots
    }
    group_headers = []
    for slot in slots:
        snap = active[slot]
        kind_label = _slot_kind_label(snap, short=True)
        kind_prefix = f"{html.escape(kind_label)} · " if kind_label else ""
        group_headers.append(
            f'<th class="slot-head slot-head--{slot}">'
            f"{html.escape(SLOT_TIMES[slot])} 更新"
            f"<span>{kind_prefix}更新 "
            f"{html.escape(str(snap.get('generated_at', '')))}"
            f" · 数据 {html.escape(str(snap.get('data_date', '')))}</span></th>"
        )
    delta_head = (
        f'<th rowspan="2" class="delta-head">{SLOT_TIMES["1700"]} − {SLOT_TIMES["1440"]}'
        "<span>对数收益率</span></th>"
        if both
        else ""
    )
    body_rows = []
    mobile_cards = []
    for broad in broad_indices:
        code = str(broad.get("code", ""))
        name = html.escape(str(broad.get("name", code)))
        symbol = html.escape(str(broad.get("symbol", "")))
        href = f"detail-{code}.html#log-return-chart"
        cells = []
        values: dict[str, float] = {}
        for slot in slots:
            value = benchmark_by_slot.get(slot, {}).get(code) or {}
            log_return = value.get("log_return")
            if log_return is None:
                cells.append('<td class="num">—</td>')
            else:
                values[slot] = float(log_return)
                cells.append(
                    f'<td class="num">{float(log_return) * 100:+.2f}%</td>'
                )
        if both:
            if len(values) == 2:
                cells.append(
                    _delta_cell(
                        (values["1700"] - values["1440"]) * 100.0,
                        " pp",
                    )
                )
            else:
                cells.append('<td class="num">—</td>')
        body_rows.append(
            '<tr><td class="index-cell index-cell--benchmark">'
            f'<a class="index-link" href="{html.escape(href, quote=True)}" '
            f'title="查看{name}的对数收益率曲线与仓位纪律模型">'
            f"<b>{name}</b><span>{symbol} · 宽基</span>"
            '<small class="curve-link">看对数收益率/仓位 →</small>'
            f"</a></td>{''.join(cells)}</tr>"
        )
        mobile_cells = ['<div class="m-cell m-head">指标</div>']
        for slot in slots:
            mobile_cells.append(
                f'<div class="m-cell m-head m-h{slot}">'
                f"{html.escape(SLOT_TIMES[slot])}</div>"
            )
        if both:
            mobile_cells.append(
                '<div class="m-cell m-head m-delta-head">变化</div>'
            )
        mobile_cells.append('<div class="m-cell m-label">对数收益率</div>')
        for slot in slots:
            value = values.get(slot)
            mobile_cells.append(
                '<div class="m-cell m-val">'
                + ("—" if value is None else f"{value * 100:+.2f}%")
                + "</div>"
            )
        if both:
            if len(values) == 2:
                delta = (values["1700"] - values["1440"]) * 100.0
                if abs(delta) < 0.005:
                    delta_class, sign = "delta-zero", ""
                elif delta > 0:
                    delta_class, sign = "delta-up", "+"
                else:
                    delta_class, sign = "delta-down", ""
                mobile_cells.append(
                    f'<div class="m-cell m-val {delta_class}">'
                    f"{sign}{delta:.2f} pp</div>"
                )
            else:
                mobile_cells.append('<div class="m-cell m-val">—</div>')
        mobile_columns = 1 + len(slots) + (1 if both else 0)
        mobile_cards.append(
            '<article class="m-cmp-card m-cmp-card--benchmark">'
            '<div class="m-cmp-head">'
            f'<a class="m-cmp-link" href="{html.escape(href, quote=True)}" '
            f'title="查看{name}的对数收益率曲线与仓位纪律模型">'
            f"<b>{name}</b><span>{symbol} · 宽基</span>"
            '<small class="curve-link">看对数收益率/仓位 →</small>'
            "</a></div>"
            f'<div class="m-cmp-grid m-cmp-grid--{mobile_columns}">'
            f'{"".join(mobile_cells)}</div>'
            "</article>"
        )
    return (
        '<section class="broad-compare-section" id="broad-compare" '
        'aria-labelledby="broad-compare-title">'
        '<div class="section-head"><div>'
        '<span class="kicker">BROAD MARKET · TIME-SLOT RETURNS</span>'
        '<h2 id="broad-compare-title">宽基参照 · 两时段对数收益率</h2>'
        "</div><p>中证500 / 中证1000 / 中证2000 没有红利五因子评分，"
        "因此单独成表，只看 14:40 与 17:00 的对数收益率；点击名称进入各自的对数收益率曲线和仓位纪律模型。</p></div>"
        '<div class="desktop-compare">'
        '<div class="table-wrap">'
        '<table class="compare-table compare-table--broad" '
        'aria-label="中证500、中证1000、中证2000 宽基两时段对数收益率">'
        "<thead>"
        '<tr><th rowspan="2" class="col-index">指数</th>'
        f"{''.join(group_headers)}{delta_head}</tr>"
        f"<tr>{'<th>对数收益率</th>' * len(slots)}</tr>"
        "</thead>"
        f"<tbody>{''.join(body_rows)}</tbody>"
        "</table></div>"
        '<div class="table-foot">宽基三只只有对数收益率，没有红利五因子综合评分；'
        "点击名称可查看各自的对数收益率曲线与仓位纪律模型。</div>"
        "</div>"
        f'<div class="mobile-compare">{"".join(mobile_cards)}</div>'
        "</section>"
    )


def render_compare_html(
    bundle: dict[str, Any],
    config: dict[str, Any],
    snapshots: dict[str, dict[str, Any]] | None = None,
) -> str:
    if snapshots is None:
        snapshots = _load_slot_snapshots()
    compare_date, active = _compare_context(snapshots)
    template = COMPARE_TEMPLATE_PATH.read_text(encoding="utf-8")
    replacements = {
        "%%PAGE_TITLE%%": "14:40 盘中 / 17:00 收盘对比 · 九只红利 + 三只宽基",
        "%%GENERATED_AT%%": html.escape(str(bundle["generated_at"])),
        "%%COMPARE_DATE%%": html.escape(compare_date or "—"),
        "%%LATEST_ANCHOR_DATE%%": html.escape(
            str(config.get("latest_calibration_date", config.get("list_anchor_date", "")))
        ),
        "%%LATEST_ANCHOR_REF%%": html.escape(
            str(config.get("latest_calibration_reference") or "#"), quote=True
        ),
        "%%DAMPING_TEXT%%": f"{float(bundle['list']['damping']):g}",
        "%%COMPARE_NOTICES%%": _compare_notices_html(active),
        "%%SLOT_SUMMARY%%": _slot_summary_html(snapshots, active),
        "%%COMPARE_TABLE%%": _compare_table_html(active),
        "%%BROAD_COMPARE%%": _broad_compare_html(
            active, bundle.get("broad_indices") or []
        ),
        "%%FETCH_NOTE%%": html.escape(_fetch_note(bundle["fetch"], config)),
        "%%RATING_STYLE%%": _rating_style_html(),
        "%%RATING_LEGEND%%": _rating_legend_html(),
    }
    for key, value in replacements.items():
        template = template.replace(key, value)
    unresolved = sorted(set(re.findall(r"%%[A-Z0-9_]+%%", template)))
    if unresolved:
        raise RuntimeError(f"时段对比模板仍有未替换占位符: {', '.join(unresolved)}")
    return template


def _sync_site(html_pages: dict[str, str]) -> None:
    """Write the standalone static site, without source/data/docs files."""
    SITE_DIR.mkdir(exist_ok=True)
    for name, content in html_pages.items():
        (SITE_DIR / name).write_text(content, encoding="utf-8")
    for stale in SITE_DIR.glob("*.html"):
        if stale.name not in html_pages:
            stale.unlink()
    reference_dir = SITE_DIR / "reference"
    reference_dir.mkdir(exist_ok=True)
    for name in SITE_REFERENCE_FILES:
        target = reference_dir / name
        if target.exists():
            # A copied screenshot can carry the read-only attribute; clear it
            # before overwriting so repeated builds stay idempotent.
            target.chmod(0o666)
        shutil.copyfile(ROOT / "reference" / name, target)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Hongli V6 replica dashboard.")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="只读取 data/ 中的缓存，不使用网络。",
    )
    parser.add_argument(
        "--slot",
        choices=tuple(SLOT_TIMES),
        help="把本次构建保存为该定时时间点的快照（14:40 盘中估算或 17:00 收盘数据）。",
    )
    parser.add_argument(
        "--init-slots",
        action="store_true",
        help="首次搭建时生成两个带“初始化”标记的时间点快照。",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="强制重写已存在的当天 17:00 快照（用于校准后回填）。",
    )
    args = parser.parse_args()

    slot_written = False
    slot_skip_reason = ""
    try:
        config = model.load_config()
        intraday_requested = args.slot == "1440" and not args.init_slots
        bundle = model.prepare_model(
            config,
            offline=args.offline,
            intraday_at="14:40" if intraday_requested else None,
        )
        if args.slot == "1700" and not args.init_slots:
            try:
                history_changed = _upsert_daily_history(bundle)
                print(
                    f"[OK] 每日5分数曲线：{len(history_changed)} 只指数更新，"
                    f"日期 {bundle['list']['latest_date']}"
                )
            except Exception as exc:  # noqa: BLE001 - keep the scheduled close publish alive
                print(f"[WARN] 每日5分数曲线更新失败：{exc}")
        detail_page, all_match = render_detail_html(bundle, config)
        list_page = render_list_html(bundle, config)
        latest_page = render_latest_html(bundle, config)
        proxy_pages = {
            f"detail-{entry['code']}.html": render_proxy_detail_html(entry, bundle, config)
            for entry in bundle["list"]["entries"]
            if not entry["use_detail"]
        }
        benchmark_pages = {
            f"detail-{broad['code']}.html": render_benchmark_detail_html(
                broad, bundle, config
            )
            for broad in bundle.get("broad_indices", [])
        }
        if args.init_slots:
            for slot in SLOT_ORDER:
                _write_slot_snapshot(bundle, slot, init=True)
        elif args.slot:
            today = model.now_cn().date().isoformat()
            if args.slot == "1440":
                intraday = bundle.get("intraday") or {}
                if intraday.get("available"):
                    _write_slot_snapshot(bundle, "1440", init=False)
                    slot_written = True
                else:
                    slot_skip_reason = (
                        "今日 14:40 分钟行情不可用："
                        f"{intraday.get('reason', '未知原因')}"
                    )
            elif args.slot == "1700":
                latest_date = str(bundle["list"]["latest_date"])
                existing = _load_slot_snapshots().get("1700")
                if latest_date != today:
                    slot_skip_reason = (
                        "今日官方收盘数据尚未齐："
                        f"当前数据日期 {latest_date}"
                    )
                elif (
                    existing is not None
                    and not existing.get("initialized")
                    and str(existing.get("data_date", "")) == today
                    and not args.force
                ):
                    slot_skip_reason = (
                        "今日 17:00 收盘快照已存在："
                        f"更新于 {existing.get('generated_at', '')}"
                    )
                else:
                    _write_slot_snapshot(bundle, "1700", init=False)
                    slot_written = True
        compare_page = render_compare_html(bundle, config)
    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1

    OUTPUT_LIST.write_text(list_page, encoding="utf-8")
    OUTPUT_LATEST.write_text(latest_page, encoding="utf-8")
    OUTPUT_COMPARE.write_text(compare_page, encoding="utf-8")
    OUTPUT_DETAIL_931468.write_text(detail_page, encoding="utf-8")
    for name, page in proxy_pages.items():
        (ROOT / name).write_text(page, encoding="utf-8")
    for name, page in benchmark_pages.items():
        (ROOT / name).write_text(page, encoding="utf-8")
    OUTPUT_REPORT.write_text(build_report(bundle, config), encoding="utf-8")
    _sync_site(
        {
            "index.html": list_page,
            "latest.html": latest_page,
            "compare.html": compare_page,
            "detail-931468.html": detail_page,
            **proxy_pages,
            **benchmark_pages,
        }
    )
    snapshot = {
        "latest": bundle["latest"],
        "anchor": bundle["anchor"],
        "list": bundle["list"],
        "calibration": {
            "gamma": bundle["calibration"]["gamma"],
            "delta": bundle["calibration"]["delta"],
            "anchor_p_raw": bundle["calibration"]["anchor_p_raw"],
            "overall_p_raw": bundle["calibration"]["overall_p_raw"],
            "anchor_sample_start": bundle["calibration"]["anchor_sample_start"],
        },
        "fetch": bundle["fetch"],
        "capture_kind": bundle.get("capture_kind"),
        "intraday": bundle.get("intraday"),
        "author_display": config["author_display"],
        "generated_at": bundle["generated_at"],
    }
    OUTPUT_SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUTPUT_SNAPSHOT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(OUTPUT_SNAPSHOT)

    latest = bundle["latest"]
    overall = latest["overall"]
    print(
        f"[OK] {bundle['generated_at']} {latest['date']} "
        f"综合值博率 {fmt_score(float(overall['raw']))}/100 {overall['rating']} "
        f"（历史分位 {fmt_pct(float(overall['percentile']))}）"
    )
    for key in DIM_ORDER:
        dim = latest["dimensions"][key]
        print(
            f"     {dim['title']}: {fmt_raw(dim['raw'], dim['max'])} "
            f"历史分位 {fmt_pct(dim['percentile'])}"
        )
    print(f"[{'OK' if all_match else 'WARN'}] 作者截图锚点 {config['anchor_date']}: {'一致' if all_match else '需复核'}")
    print(
        f"[OK] wrote {OUTPUT_LIST.name} ({OUTPUT_LIST.stat().st_size} bytes), "
        f"{OUTPUT_LATEST.name} ({OUTPUT_LATEST.stat().st_size} bytes), "
        f"{OUTPUT_COMPARE.name} ({OUTPUT_COMPARE.stat().st_size} bytes), "
        f"{OUTPUT_DETAIL_931468.name} ({OUTPUT_DETAIL_931468.stat().st_size} bytes), "
        f"{len(proxy_pages)} 个单指数详情, {OUTPUT_REPORT.name}, "
        f"{len(benchmark_pages)} 个宽基详情, {SITE_DIR.name}/ 发布目录"
    )
    listing = bundle["list"]
    print(
        f"[OK] 九只指数总榜：作者原榜 {listing['anchor_date']}（{len(listing['entries'])} 只） · "
        f"最新模型 {listing['latest_date']}"
    )
    if bundle["fetch"]["used_cache"]:
        print(f"[CACHE] {', '.join(bundle['fetch']['used_cache'])}")
    if args.offline:
        print("[MODE] offline")
    if args.init_slots:
        print("[OK] 时间点快照：已初始化 14:40 与 17:00")
    elif args.slot:
        if slot_written:
            print(f"[OK] 时间点快照：已更新 {args.slot}（{SLOT_TIMES[args.slot]}）")
        else:
            print(f"[SKIP] {slot_skip_reason}；未写入 {args.slot} 快照")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
