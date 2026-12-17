#!/usr/bin/env python3
"""Data and scoring layer for the Hongli V6 replica.

The author's pages only expose results; no formula was published in the posts
we can read. This module implements a transparent proxy model with the same
three dimension maxima (34 / 26 / 40), a 1128-sample historical window, and:

* a one-point monotonic calibration at the 2026-12-14 detail screenshot for
  931468;
* a nine-index board anchored to the 2026-12-09 list screenshot, using damped
  (0.5x) updates from the author's published anchor for the other eight
  indices.

Future dates are model output, not the author's hidden V6 calculation.
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
CONFIG_PATH = ROOT / "config.json"

CN_TZ = timezone(timedelta(hours=8))
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


@dataclass(frozen=True)
class Source:
    key: str
    file: str
    url: str
    referer: str
    kind: str


def _em_url(secid: str) -> str:
    return (
        "https://push2his.eastmoney.com/api/qt/stock/kline/get"
        f"?secid={secid}"
        "&fields1=f1,f2,f3,f4,f5,f6"
        "&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
        "&klt=101&fqt=1&beg=20150101&end=20500101&lmt=100000"
    )


def _csi_pe_url(code: str) -> str:
    return (
        "https://www.csindex.com.cn/csindex-home/perf/indexCsiDsPe"
        f"?indexCode={code}"
    )


def _csi_index_url(code: str) -> str:
    return (
        "https://www.csindex.com.cn/csindex-home/perf/index-perf"
        f"?indexCode={code}&startDate=20150105&endDate=20500101"
    )


def sources_for(config: dict[str, Any]) -> list[Source]:
    """All CSI index/PE sources plus the two Eastmoney macro proxies."""
    codes: list[str] = []
    for item in config.get("list_indices", []):
        code = str(item["code"])
        if code not in codes:
            codes.append(code)
    benchmark_code = str((config.get("benchmark") or {}).get("code") or "000300")
    if benchmark_code not in codes:
        codes.append(benchmark_code)

    specifications: list[Source] = []
    for code in codes:
        specifications.append(
            Source(
                f"index_{code}",
                f"csi_{code}_index.json",
                _csi_index_url(code),
                "https://www.csindex.com.cn/",
                "csi_index",
            )
        )
        specifications.append(
            Source(
                f"pe_{code}",
                f"csi_{code}_pe.json",
                _csi_pe_url(code),
                "https://www.csindex.com.cn/",
                "csi_pe",
            )
        )
    specifications.extend(
        [
            Source(
                "kline_511260",
                "em_511260_kline.json",
                _em_url("1.511260"),
                "https://quote.eastmoney.com/",
                "em_kline",
            ),
            Source(
                "kline_usdcnh",
                "em_usdcnh_kline.json",
                _em_url("133.USDCNH"),
                "https://quote.eastmoney.com/",
                "em_kline",
            ),
        ]
    )
    return specifications


GROUPS: dict[str, dict[str, Any]] = {
    "valuation": {
        "title": "估值面",
        "percentile_title": "估值面历史百分位",
        "max": 34,
        "color": "red",
        "factors": [
            {"key": "pe_cheap", "column": "pe", "inverse": True, "weight": 20, "name": "PE 分位", "hint": "低=便宜"},
            {"key": "pe_chg_cheap", "column": "pe_chg252", "inverse": True, "weight": 14, "name": "PE 一年变化", "hint": "下行=便宜"},
        ],
    },
    "macro": {
        "title": "宏观面",
        "percentile_title": "宏观面历史百分位",
        "max": 26,
        "color": "green",
        "factors": [
            {"key": "broad_cheap", "column": "pe300", "inverse": True, "weight": 10, "name": "沪深300 PE", "hint": "低=环境偏宽"},
            {"key": "bond_up", "column": "bond_mom60", "inverse": False, "weight": 9, "name": "十年国债 ETF 动量", "hint": "价格涨=利率降"},
            {"key": "fx_down", "column": "fx_chg60", "inverse": True, "weight": 7, "name": "USD/CNH 60日", "hint": "人民币偏强"},
        ],
    },
    "technical": {
        "title": "技术面",
        "percentile_title": "技术面历史百分位",
        "max": 40,
        "color": "orange",
        "factors": [
            {"key": "trend", "column": "ma_gap", "inverse": False, "weight": 8, "name": "相对200日均线", "hint": "站上=趋势强"},
            {"key": "ma_cross", "column": "ma_cross", "inverse": False, "weight": 6, "name": "50/200日均线", "hint": "多头=趋势强"},
            {"key": "mom60", "column": "mom60", "inverse": False, "weight": 8, "name": "60日动量", "hint": "涨得稳=强"},
            {"key": "mom20", "column": "mom20", "inverse": False, "weight": 4, "name": "20日动量", "hint": "短期趋势"},
            {"key": "rs60", "column": "rs60", "inverse": False, "weight": 8, "name": "相对沪深300 60日", "hint": "跑赢=强"},
            {"key": "rsi_low", "column": "rsi14", "inverse": True, "weight": 6, "name": "RSI14 低位", "hint": "越低=越超卖"},
        ],
    },
}

FEATURE_COLUMNS = [
    "pe",
    "pe_chg252",
    "pe300",
    "bond_mom60",
    "fx_chg60",
    "ma_gap",
    "ma_cross",
    "mom60",
    "mom20",
    "rs60",
    "rsi14",
]


class ModelError(RuntimeError):
    pass


def now_cn() -> datetime:
    return datetime.now(CN_TZ)


def load_config() -> dict[str, Any]:
    with CONFIG_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _fetch_urllib(url: str, referer: str, timeout: float = 25.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Referer": referer,
            "Accept": "application/json, text/plain, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        raw = response.read()
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("接口不是 JSON 对象")
    return data


def _fetch_curl(url: str, referer: str, timeout: float = 30.0) -> dict[str, Any]:
    """Fallback for sites that drop Python's urllib HTTP/1.1 connections."""
    curl = shutil.which("curl")
    if not curl:
        raise ValueError("urllib 失败且系统没有 curl")
    cmd = [
        curl,
        "-sS",
        "--compressed",
        "--max-time",
        str(int(timeout)),
        "-A",
        UA,
        "-H",
        f"Referer: {referer}",
        "-H",
        "Accept: application/json, text/plain, */*",
        url,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout + 5.0)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("curl 请求超时") from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        raise ValueError(f"curl 退出码 {proc.returncode}: {detail[:200]}")
    data = json.loads(proc.stdout.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("curl 返回的不是 JSON 对象")
    return data


def _fetch(url: str, referer: str, timeout: float = 25.0) -> dict[str, Any]:
    try:
        return _fetch_urllib(url, referer, timeout)
    except (OSError, ValueError, TimeoutError, urllib.error.URLError):
        return _fetch_curl(url, referer, timeout)


def _validate(kind: str, data: dict[str, Any]) -> bool:
    if kind == "em_kline":
        payload = data.get("data")
        return bool(isinstance(payload, dict) and payload.get("klines"))
    if kind in ("csi_pe", "csi_index"):
        payload = data.get("data")
        return bool(isinstance(payload, list) and payload)
    return False


def _merge_source(kind: str, cached: dict[str, Any], latest: dict[str, Any]) -> dict[str, Any]:
    """Keep historical rows when a feed returns only a shorter recent window."""
    if kind == "em_kline":
        rows: dict[str, str] = {}
        for source in (cached, latest):
            for line in (source.get("data") or {}).get("klines") or []:
                date = str(line).split(",", 1)[0]
                rows[date] = line
        merged = dict(latest)
        merged["data"] = dict(latest.get("data") or {})
        merged["data"]["klines"] = [rows[date] for date in sorted(rows)]
        return merged

    if kind in ("csi_pe", "csi_index"):
        rows: dict[str, dict[str, Any]] = {}
        for source in (cached, latest):
            for item in source.get("data") or []:
                if isinstance(item, dict) and item.get("tradeDate"):
                    rows[str(item["tradeDate"])] = item
        merged = dict(latest)
        merged["data"] = [rows[date] for date in sorted(rows)]
        return merged
    return latest


def load_sources(
    offline: bool = False, config: dict[str, Any] | None = None
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    config = config or load_config()
    sources = sources_for(config)
    results: dict[str, dict[str, Any]] = {}
    used_cache: list[str] = []
    for source in sources:
        cache_path = DATA_DIR / source.file
        cached: dict[str, Any] | None = None
        if cache_path.exists():
            try:
                maybe = json.loads(cache_path.read_text(encoding="utf-8"))
                if _validate(source.kind, maybe):
                    cached = maybe
            except (OSError, json.JSONDecodeError):
                cached = None

        latest: dict[str, Any] | None = None
        last_error: Exception | None = None
        if not offline:
            for attempt in range(2):
                try:
                    latest = _fetch(source.url, source.referer)
                    if not _validate(source.kind, latest):
                        raise ValueError("响应结构异常")
                    break
                except (OSError, ValueError, urllib.error.URLError, TimeoutError) as exc:
                    last_error = exc
                    if attempt == 0:
                        time.sleep(0.8)

        if latest is not None:
            if cached is not None:
                latest = _merge_source(source.kind, cached, latest)
            _write_json_atomic(cache_path, latest)
            results[source.key] = latest
        elif cached is not None:
            results[source.key] = cached
            used_cache.append(source.key)
        else:
            raise ModelError(f"无法读取 {source.key}，且没有可用缓存: {last_error}")

    fetch_info = {
        "offline": offline,
        "total": len(sources),
        "used_cache": used_cache,
        "live": len(sources) - len(used_cache),
        "fetched_at": now_cn().strftime("%Y-%m-%d %H:%M"),
    }
    return results, fetch_info


def _kline_series(source: dict[str, Any]) -> pd.Series:
    payload = source.get("data")
    if not isinstance(payload, dict):
        raise ModelError("K 线响应缺少 data")
    rows: dict[pd.Timestamp, float] = {}
    for line in payload.get("klines") or []:
        parts = str(line).split(",")
        if len(parts) < 3:
            continue
        try:
            rows[pd.Timestamp(parts[0])] = float(parts[2])
        except ValueError:
            continue
    if not rows:
        raise ModelError("K 线为空")
    return pd.Series(rows, dtype="float64").sort_index()


def _csi_pe_series(source: dict[str, Any]) -> pd.Series:
    payload = source.get("data")
    if not isinstance(payload, list):
        raise ModelError("中证 PE 响应缺少列表")
    rows: dict[pd.Timestamp, float] = {}
    for item in payload:
        if not isinstance(item, dict):
            continue
        value = item.get("peg")
        date_text = item.get("tradeDate")
        if value in (None, "") or not date_text:
            continue
        try:
            rows[pd.Timestamp(str(date_text))] = float(value)
        except (TypeError, ValueError):
            continue
    if not rows:
        raise ModelError("中证 PE 序列为空")
    return pd.Series(rows, dtype="float64").sort_index()


def _csi_index_series(source: dict[str, Any]) -> pd.Series:
    payload = source.get("data")
    if not isinstance(payload, list):
        raise ModelError("中证指数行情响应缺少列表")
    rows: dict[pd.Timestamp, float] = {}
    for item in payload:
        if not isinstance(item, dict):
            continue
        value = item.get("close")
        date_text = item.get("tradeDate")
        if value in (None, "") or not date_text:
            continue
        try:
            rows[pd.Timestamp(str(date_text))] = float(value)
        except (TypeError, ValueError):
            continue
    if not rows:
        raise ModelError("中证指数行情序列为空")
    return pd.Series(rows, dtype="float64").sort_index()


def _asof_align(series: pd.Series, target_index: pd.DatetimeIndex) -> pd.Series:
    """For each target date use the latest source value on or before it."""
    target = pd.Series(index=target_index, dtype="float64")
    merged = series.combine_first(target).sort_index()
    merged = merged[~merged.index.duplicated(keep="last")]
    return merged.ffill().reindex(target_index)


def build_panel(
    data: dict[str, dict[str, Any]],
    index_code: str = "931468",
    benchmark_code: str = "000300",
) -> pd.DataFrame:
    # Use 931468's CSI trading calendar for every index, so indices that echo a
    # non-trading holiday row are aligned to the same A-share sessions.
    calendar_series = _csi_index_series(data["index_931468"])
    target_index = calendar_series.index
    close_series = _asof_align(_csi_index_series(data[f"index_{index_code}"]), target_index)

    panel = pd.DataFrame(index=target_index)
    panel["close"] = close_series
    panel["csi"] = _asof_align(_csi_index_series(data[f"index_{benchmark_code}"]), target_index)
    panel["bond"] = _asof_align(_kline_series(data["kline_511260"]), target_index)
    panel["fx"] = _asof_align(_kline_series(data["kline_usdcnh"]), target_index)
    panel["pe"] = _asof_align(_csi_pe_series(data[f"pe_{index_code}"]), target_index)
    panel["pe300"] = _asof_align(_csi_pe_series(data[f"pe_{benchmark_code}"]), target_index)

    panel["pe_chg252"] = panel["pe"] / panel["pe"].shift(252) - 1.0
    panel["mom60"] = panel["close"] / panel["close"].shift(60) - 1.0
    panel["mom20"] = panel["close"] / panel["close"].shift(20) - 1.0
    panel["ma50"] = panel["close"].rolling(50).mean()
    panel["ma200"] = panel["close"].rolling(200).mean()
    panel["ma_gap"] = panel["close"] / panel["ma200"] - 1.0
    panel["ma_cross"] = panel["ma50"] / panel["ma200"] - 1.0
    panel["bond_mom60"] = panel["bond"] / panel["bond"].shift(60) - 1.0
    panel["fx_chg60"] = panel["fx"] / panel["fx"].shift(60) - 1.0

    change = panel["close"].diff()
    gain = change.clip(lower=0)
    loss = -change.clip(upper=0)
    up = gain.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    down = loss.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    panel["rsi14"] = 100.0 - 100.0 / (1.0 + up / down)

    panel["csi_ret60"] = panel["csi"] / panel["csi"].shift(60) - 1.0
    panel["rs60"] = panel["mom60"] - panel["csi_ret60"]
    panel.index.name = "date"
    return panel


def _feature_frame(
    panel: pd.DataFrame,
    ref_date: pd.Timestamp,
    sample_size: int,
    min_samples: int | None = None,
) -> tuple[pd.DataFrame, dict[str, pd.Series], dict[str, pd.Series]]:
    valid = panel.dropna(subset=FEATURE_COLUMNS)
    valid = valid.loc[:ref_date]
    if len(valid) == 0:
        raise ModelError(f"{ref_date.date()} 前没有可用于评分的完整样本")
    if min_samples is not None and len(valid) < min_samples:
        raise ModelError(f"{ref_date.date()} 前可用于评分的样本不足 {min_samples} 条")
    sample = valid.tail(sample_size).copy()

    ranks: dict[str, pd.Series] = {}
    base: dict[str, pd.Series] = {}
    for group_key, group in GROUPS.items():
        weighted = pd.Series(0.0, index=sample.index)
        for factor in group["factors"]:
            rank = sample[factor["column"]].rank(method="average", pct=True)
            if factor["inverse"]:
                rank = 1.0 - rank
            ranks[factor["key"]] = rank
            weighted = weighted + factor["weight"] * rank
        base[group_key] = weighted / float(group["max"])
    return sample, ranks, base


def _pct_rank(series: pd.Series, value: float) -> float:
    n = len(series)
    if n == 0:
        raise ModelError("无法计算空序列的分位")
    below = int((series < value).sum())
    equal = int((series == value).sum())
    return (below + 0.5 * equal) / n


def _log_ratio(target: float, observed: float, label: str) -> float:
    if not (0.0 < observed < 1.0):
        raise ModelError(f"{label} 的观测值不在 (0,1) 内: {observed}")
    if not (0.0 < target < 1.0):
        raise ModelError(f"{label} 的目标值不在 (0,1) 内: {target}")
    return math.log(target) / math.log(observed)


def calibrate(panel: pd.DataFrame, config: dict[str, Any]) -> dict[str, Any]:
    anchor = pd.Timestamp(config["anchor_date"])
    sample_size = int(config["sample_size"])
    sample, ranks, base = _feature_frame(panel, anchor, sample_size, min_samples=sample_size)
    if sample.index[-1] != anchor:
        raise ModelError(f"锚点日期 {anchor.date()} 不是可用交易日，实际为 {sample.index[-1].date()}")

    targets = config["anchor_targets"]
    gamma: dict[str, float] = {}
    delta: dict[str, float] = {}
    anchor_p_raw: dict[str, float] = {}

    total_series = pd.Series(0.0, index=sample.index)
    for key, group in GROUPS.items():
        maximum = float(group["max"])
        observed = float(base[key].iloc[-1])
        target_norm = float(targets[f"{key}_raw"]) / maximum
        gamma[key] = _log_ratio(target_norm, observed, f"{key} 原始分校准")
        safe_base = base[key].clip(1e-8, 1.0 - 1e-8)
        raw_series = maximum * (safe_base ** gamma[key])
        p_raw = _pct_rank(raw_series, float(raw_series.iloc[-1]))
        anchor_p_raw[key] = p_raw
        delta[key] = _log_ratio(float(targets[f"{key}_pct"]), p_raw, f"{key} 分位校准")
        total_series = total_series + raw_series

    overall_p_raw = _pct_rank(total_series, float(total_series.iloc[-1]))
    delta["overall"] = _log_ratio(
        float(targets["overall_pct"]), overall_p_raw, "综合分位校准"
    )
    return {
        "anchor_date": anchor,
        "sample_size": sample_size,
        "gamma": gamma,
        "delta": delta,
        "anchor_p_raw": anchor_p_raw,
        "overall_p_raw": overall_p_raw,
        "anchor_sample_start": sample.index[0].date().isoformat(),
    }


def build_snapshot(
    panel: pd.DataFrame,
    ref_date: pd.Timestamp,
    config: dict[str, Any],
    calibration: dict[str, Any],
) -> dict[str, Any]:
    sample_size = int(config["sample_size"])
    sample, ranks, base = _feature_frame(panel, ref_date, sample_size, min_samples=sample_size)

    dimensions: dict[str, Any] = {}
    total_series = pd.Series(0.0, index=sample.index)
    for key, group in GROUPS.items():
        maximum = float(group["max"])
        safe_base = base[key].clip(1e-8, 1.0 - 1e-8)
        raw_series = maximum * (safe_base ** calibration["gamma"][key])
        raw_value = float(raw_series.iloc[-1])
        p_raw = _pct_rank(raw_series, raw_value)
        p_final = p_raw ** calibration["delta"][key]
        total_series = total_series + raw_series

        factors = [
            {
                "key": f["key"],
                "name": f["name"],
                "hint": f["hint"],
                "weight": int(f["weight"]),
                "pct": float(ranks[f["key"]].iloc[-1]),
            }
            for f in group["factors"]
        ]
        dimensions[key] = {
            "key": key,
            "title": group["title"],
            "percentile_title": group["percentile_title"],
            "max": maximum,
            "raw": raw_value,
            "percentile": p_final,
            "percentile_raw": p_raw,
            "factors": factors,
        }

    overall_raw = float(total_series.iloc[-1])
    overall_p_raw = _pct_rank(total_series, overall_raw)
    overall_pct = overall_p_raw ** calibration["delta"]["overall"]
    rating, rating_key = rating_for_score(overall_raw)
    return {
        "date": sample.index[-1].date().isoformat(),
        "sample_start": sample.index[0].date().isoformat(),
        "sample_end": sample.index[-1].date().isoformat(),
        "sample_count": int(len(sample)),
        "overall": {
            "raw": overall_raw,
            "max": 100,
            "percentile": overall_pct,
            "rating": rating,
            "rating_key": rating_key,
        },
        "dimensions": dimensions,
    }


# Replica-only score bands. The 81-point author screenshot maps to 偏强观察.
# The action hints are generic research labels, not the author's rules or
# personalised investment advice.
RATING_BANDS = (
    {
        "min": 90.0,
        "range": "≥ 90",
        "label": "强势信号",
        "key": "strong",
        "action": "积极跟踪",
    },
    {
        "min": 80.0,
        "range": "80–89.99",
        "label": "偏强观察",
        "key": "watch-strong",
        "action": "重点跟踪",
    },
    {
        "min": 70.0,
        "range": "70–79.99",
        "label": "观察",
        "key": "watch",
        "action": "等待确认",
    },
    {
        "min": 55.0,
        "range": "55–69.99",
        "label": "中性",
        "key": "neutral",
        "action": "暂不主动",
    },
    {
        "min": 40.0,
        "range": "40–54.99",
        "label": "偏弱观察",
        "key": "weak",
        "action": "谨慎对待",
    },
    {
        "min": 0.0,
        "range": "0–39.99",
        "label": "回避",
        "key": "avoid",
        "action": "不参与",
    },
)


def rating_band_for_score(score: float) -> dict[str, Any]:
    for band in RATING_BANDS:
        if score >= float(band["min"]):
            return band
    return RATING_BANDS[-1]


def rating_for_score(score: float) -> tuple[str, str]:
    """Visible label is calibrated to 81 -> 偏强观察 in the author screenshot."""
    band = rating_band_for_score(score)
    return str(band["label"]), str(band["key"])


def rating_action_for_score(score: float) -> str:
    return str(rating_band_for_score(score)["action"])


def rating_action_for_key(key: str) -> str:
    for band in RATING_BANDS:
        if band["key"] == key:
            return str(band["action"])
    return ""


def _proxy_snapshot(
    panel: pd.DataFrame,
    ref_date: pd.Timestamp,
    config: dict[str, Any],
    gamma: dict[str, float],
    min_samples: int = 30,
) -> dict[str, Any]:
    """Factor snapshot for the eight non-detail indices (no screenshot raw dims)."""
    sample, ranks, base = _feature_frame(
        panel,
        ref_date,
        int(config["sample_size"]),
        min_samples=min_samples,
    )
    dimensions: dict[str, Any] = {}
    total_series = pd.Series(0.0, index=sample.index)
    for key, group in GROUPS.items():
        maximum = float(group["max"])
        safe_base = base[key].clip(1e-8, 1.0 - 1e-8)
        raw_series = maximum * (safe_base ** gamma[key])
        raw_value = float(raw_series.iloc[-1])
        dimensions[key] = {
            "key": key,
            "title": group["title"],
            "percentile_title": group["percentile_title"],
            "max": maximum,
            "raw": raw_value,
            "percentile_raw": _pct_rank(raw_series, raw_value),
            "factors": [
                {
                    "key": factor["key"],
                    "name": factor["name"],
                    "hint": factor["hint"],
                    "weight": int(factor["weight"]),
                    "pct": float(ranks[factor["key"]].iloc[-1]),
                }
                for factor in group["factors"]
            ],
        }
        total_series = total_series + raw_series
    total_raw = float(total_series.iloc[-1])
    return {
        "date": sample.index[-1].date().isoformat(),
        "sample_start": sample.index[0].date().isoformat(),
        "sample_end": sample.index[-1].date().isoformat(),
        "sample_count": int(len(sample)),
        "total_raw": total_raw,
        "overall_p_raw": _pct_rank(total_series, total_raw),
        "dimensions": dimensions,
    }


def _clip01(value: float) -> float:
    return min(1.0, max(0.0, value))


def _clip_score(value: float) -> float:
    return min(100.0, max(0.0, value))


def build_list(
    raw: dict[str, dict[str, Any]],
    config: dict[str, Any],
    detail_calibration: dict[str, Any],
) -> dict[str, Any]:
    """Build the nine-index board anchored to the 2026-12-09 author screenshot."""
    meta_items = config["list_indices"]
    benchmark_code = str((config.get("benchmark") or {}).get("code") or "000300")
    anchor_date = pd.Timestamp(config["list_anchor_date"])
    damping = float(config.get("list_update_damping", 0.5))
    gamma = detail_calibration["gamma"]

    panels: dict[str, pd.DataFrame] = {}
    last_valid_dates: dict[str, pd.Timestamp] = {}
    for meta in meta_items:
        code = str(meta["code"])
        panel = build_panel(raw, code, benchmark_code)
        valid = panel.dropna(subset=FEATURE_COLUMNS)
        if valid.empty:
            raise ModelError(f"{code} 没有完整特征数据")
        panels[code] = panel
        last_valid_dates[code] = valid.index[-1]
    latest_date = min(last_valid_dates.values())
    if latest_date < anchor_date:
        raise ModelError("最新可用日期早于榜单锚点日期")

    entries: list[dict[str, Any]] = []
    for meta in meta_items:
        code = str(meta["code"])
        panel = panels[code]
        author = meta["author"]
        if meta.get("use_detail"):
            detail_snap = build_snapshot(panel, latest_date, config, detail_calibration)
            dimensions = {
                key: {
                    "key": key,
                    "title": group["title"],
                    "percentile_title": group["percentile_title"],
                    "factors": detail_snap["dimensions"][key]["factors"],
                }
                for key, group in GROUPS.items()
            }
            latest_entry: dict[str, Any] = {
                "score": float(detail_snap["overall"]["raw"]),
                "valuation_pct": float(detail_snap["dimensions"]["valuation"]["percentile"]),
                "macro_pct": float(detail_snap["dimensions"]["macro"]["percentile"]),
                "technical_pct": float(detail_snap["dimensions"]["technical"]["percentile"]),
                "overall_pct": float(detail_snap["overall"]["percentile"]),
                "sample_count": detail_snap["sample_count"],
                "sample_start": detail_snap["sample_start"],
                "sample_end": detail_snap["sample_end"],
                "dimensions": dimensions,
                "method": "detail-calibration",
            }
            anchor_model = None
        else:
            anchor_model = _proxy_snapshot(panel, anchor_date, config, gamma)
            if anchor_model["date"] != anchor_date.date().isoformat():
                raise ModelError(
                    f"{code} 锚点日缺少完整特征，样本止于 {anchor_model['date']}"
                )
            latest_model = _proxy_snapshot(panel, latest_date, config, gamma)
            if latest_model["date"] != latest_date.date().isoformat():
                raise ModelError(f"{code} 最新样本日不是 {latest_date.date()}")

            score = _clip_score(
                float(author["score"])
                + damping * (latest_model["total_raw"] - anchor_model["total_raw"])
            )
            pct_values = {
                "valuation_pct": _clip01(
                    float(author["valuation_pct"])
                    + damping
                    * (
                        latest_model["dimensions"]["valuation"]["percentile_raw"]
                        - anchor_model["dimensions"]["valuation"]["percentile_raw"]
                    )
                ),
                "macro_pct": _clip01(
                    float(author["macro_pct"])
                    + damping
                    * (
                        latest_model["dimensions"]["macro"]["percentile_raw"]
                        - anchor_model["dimensions"]["macro"]["percentile_raw"]
                    )
                ),
                "technical_pct": _clip01(
                    float(author["technical_pct"])
                    + damping
                    * (
                        latest_model["dimensions"]["technical"]["percentile_raw"]
                        - anchor_model["dimensions"]["technical"]["percentile_raw"]
                    )
                ),
                "overall_pct": _clip01(
                    float(author["overall_pct"])
                    + damping
                    * (
                        latest_model["overall_p_raw"]
                        - anchor_model["overall_p_raw"]
                    )
                ),
            }
            dimensions = {
                key: {
                    "key": key,
                    "title": group["title"],
                    "percentile_title": group["percentile_title"],
                    "factors": latest_model["dimensions"][key]["factors"],
                }
                for key, group in GROUPS.items()
            }
            latest_entry = {
                "score": score,
                **pct_values,
                "sample_count": latest_model["sample_count"],
                "sample_start": latest_model["sample_start"],
                "sample_end": latest_model["sample_end"],
                "dimensions": dimensions,
                "method": "anchored-damped",
                "model_total_raw": latest_model["total_raw"],
                "model_p_raw": {
                    "valuation": latest_model["dimensions"]["valuation"]["percentile_raw"],
                    "macro": latest_model["dimensions"]["macro"]["percentile_raw"],
                    "technical": latest_model["dimensions"]["technical"]["percentile_raw"],
                    "overall": latest_model["overall_p_raw"],
                },
            }

        entries.append(
            {
                "code": code,
                "symbol": meta["symbol"],
                "name": meta["name"],
                "family": meta["family"],
                "family_label": meta["family_label"],
                "use_detail": bool(meta.get("use_detail")),
                "author": {
                    "score": float(author["score"]),
                    "valuation_pct": float(author["valuation_pct"]),
                    "macro_pct": float(author["macro_pct"]),
                    "technical_pct": float(author["technical_pct"]),
                    "overall_pct": float(author["overall_pct"]),
                },
                "latest": latest_entry,
                "anchor_model": anchor_model,
            }
        )

    return {
        "anchor_date": anchor_date.date().isoformat(),
        "latest_date": latest_date.date().isoformat(),
        "damping": damping,
        "entries": entries,
        "benchmark_code": benchmark_code,
        "source_article": config.get("list_source_article"),
        "source_title": config.get("list_source_title"),
    }


def prepare_model(
    config: dict[str, Any] | None = None, offline: bool = False
) -> dict[str, Any]:
    config = config or load_config()
    raw, fetch_info = load_sources(offline=offline, config=config)
    panel = build_panel(raw, config.get("index_code", "931468"), str((config.get("benchmark") or {}).get("code") or "000300"))
    calibration = calibrate(panel, config)
    latest_date = panel.dropna(subset=FEATURE_COLUMNS).index[-1]
    anchor_date = pd.Timestamp(config["anchor_date"])
    latest = build_snapshot(panel, latest_date, config, calibration)
    anchor = build_snapshot(panel, anchor_date, config, calibration)
    listing = build_list(raw, config, calibration)
    return {
        "latest": latest,
        "anchor": anchor,
        "list": listing,
        "calibration": calibration,
        "fetch": fetch_info,
        "panel_start": panel.index[0].date().isoformat(),
        "panel_end": latest_date.date().isoformat(),
        "generated_at": now_cn().strftime("%Y-%m-%d %H:%M"),
    }


def main() -> None:  # tiny CLI for checking the model without rendering
    bundle = prepare_model(offline=False)
    print(json.dumps(
        {
            "generated_at": bundle["generated_at"],
            "latest": bundle["latest"],
            "anchor": {
                "date": bundle["anchor"]["date"],
                "overall": bundle["anchor"]["overall"],
                "dimensions": bundle["anchor"]["dimensions"],
            },
            "gamma": bundle["calibration"]["gamma"],
            "delta": bundle["calibration"]["delta"],
            "fetch": bundle["fetch"],
        },
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()
