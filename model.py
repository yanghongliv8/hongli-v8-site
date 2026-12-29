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
* a fixed additive offset calibration fitted from our own 2026-12-18 17:00
  close results versus the 2026-12-18 list screenshot; one point per trading
  day is also kept for the per-index five-score daily curve.
* supplied author total-score checkpoints for 930955 and 000922, bridged with
  a shape-preserving cubic Hermite (PCHIP) residual fit instead of straight
  line segments.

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
from concurrent.futures import ThreadPoolExecutor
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

# Eastmoney secids used for minute-level intraday snapshots.  The CSI
# official PE feed is daily (published after the close), so intraday PE is
# estimated from the previous official PE scaled by the intraday index move.
INTRADAY_SECIDS = {
    "000015": "1.000015",
    "000922": "1.000922",
    "000300": "1.000300",
    "000852": "1.000852",
    "000905": "1.000905",
    "932000": "2.932000",
    "930955": "2.930955",
    "931446": "2.931446",
    "931468": "2.931468",
    "932315": "2.932315",
    "932422": "2.932422",
    "H30269": "2.H30269",
    "H50040": "2.H50040",
}
INTRADAY_KLINE_SECIDS = {
    "kline_511260": "1.511260",
    "kline_usdcnh": "133.USDCNH",
}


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
    """All CSI index/PE sources plus the Eastmoney macro proxies and 515100 ETF."""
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
    for item in config.get("market_benchmarks", []):
        code = str((item or {}).get("code") or "")
        if not code or code in codes:
            continue
        codes.append(code)
        specifications.append(
            Source(
                f"index_{code}",
                f"csi_{code}_index.json",
                _csi_index_url(code),
                "https://www.csindex.com.cn/",
                "csi_index",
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
                "kline_515100",
                "em_515100_kline.json",
                _em_url("1.515100"),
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
        "--http1.1",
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
    caches: list[dict[str, Any] | None] = []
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
        caches.append(cached)

    def fetch_source(source: Source) -> tuple[dict[str, Any] | None, Exception | None]:
        latest: dict[str, Any] | None = None
        last_error: Exception | None = None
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
        return latest, last_error

    if offline:
        fetched: list[tuple[dict[str, Any] | None, Exception | None]] = [
            (None, None) for _ in sources
        ]
    else:
        with ThreadPoolExecutor(max_workers=8) as executor:
            fetched = list(executor.map(fetch_source, sources))

    for source, cached, (latest, last_error) in zip(sources, caches, fetched):
        cache_path = DATA_DIR / source.file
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


def _intraday_minute_url(secid: str, day_compact: str) -> str:
    return (
        "https://push2his.eastmoney.com/api/qt/stock/kline/get"
        f"?secid={secid}&fields1=f1,f2,f3,f4,f5,f6"
        "&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
        f"&klt=1&fqt=1&beg={day_compact}&end={day_compact}&lmt=1000"
    )


def _intraday_trends_url(secid: str) -> str:
    return (
        "https://push2.eastmoney.com/api/qt/stock/trends2/get"
        f"?secid={secid}&fields1=f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13"
        "&fields2=f51,f52,f53,f54,f55,f56,f57,f58&ndays=1&iscr=0"
        "&ut=fa5fd1943c7b386f172d6893dbfba10b"
    )


def _fetch_minute_bars(secid: str, day_compact: str, timeout: float = 20.0) -> list[str]:
    errors: list[str] = []
    for url, field in (
        (_intraday_trends_url(secid), "trends"),
        (_intraday_minute_url(secid, day_compact), "klines"),
    ):
        try:
            data = _fetch(url, "https://quote.eastmoney.com/", timeout)
            payload = data.get("data")
            lines = payload.get(field) if isinstance(payload, dict) else None
            if not isinstance(lines, list) or not lines:
                raise ValueError("分钟行情为空")
            return [str(line) for line in lines]
        except Exception as exc:  # noqa: BLE001 - try the alternate endpoint
            errors.append(str(exc)[:100])
    raise ValueError("；".join(errors))


def _minute_close_at(
    lines: list[str], day_iso: str, target_time: str
) -> tuple[float, str]:
    best_time: str | None = None
    best_close: float | None = None
    for line in lines:
        parts = line.split(",")
        if len(parts) < 3 or " " not in parts[0]:
            continue
        day_part, time_part = parts[0].split(" ", 1)
        if day_part != day_iso or time_part > target_time:
            continue
        try:
            close = float(parts[2])
        except ValueError:
            continue
        if not math.isfinite(close) or close <= 0:
            continue
        if best_time is None or time_part >= best_time:
            best_time = time_part
            best_close = close
    if best_time is None or best_close is None:
        raise ValueError(f"缺少 {day_iso} {target_time} 之前的分钟行情")
    return best_close, best_time


def _rows_before_day(rows: list[dict[str, Any]], day_compact: str) -> list[dict[str, Any]]:
    return [
        item
        for item in rows
        if isinstance(item, dict) and str(item.get("tradeDate", "")) < day_compact
    ]


def _last_float_row(
    rows: list[dict[str, Any]], field: str, label: str
) -> tuple[float, str]:
    for item in reversed(rows):
        value = item.get(field)
        if value in (None, ""):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(number) or number <= 0:
            continue
        return number, str(item.get("tradeDate", ""))
    raise ValueError(f"没有可用的{label}历史值")


def _intraday_unavailable(reason: str, target_time: str) -> dict[str, Any]:
    return {
        "available": False,
        "reason": reason,
        "time": target_time,
        "pe_estimated": False,
    }


def apply_intraday_snapshot(
    raw: dict[str, dict[str, Any]],
    config: dict[str, Any],
    target_time: str = "14:40",
) -> dict[str, Any]:
    """Append a synthetic intraday day to daily raw data.

    Index, ETF and FX prices come from Eastmoney 1-minute bars at or before
    ``target_time``.  CSI does not publish official PE intraday, so PE is
    estimated from the previous official daily PE scaled by the index move.
    The daily cache files are never modified by this function.
    """
    now = now_cn()
    day_iso = now.date().isoformat()
    day_compact = now.strftime("%Y%m%d")
    if now.strftime("%H:%M") < target_time:
        return _intraday_unavailable(
            f"当前北京时间 {now.strftime('%H:%M')} 还没到 {target_time}", target_time
        )
    if now.strftime("%H:%M") == target_time:
        hour_text, minute_text = target_time.split(":")
        bar_end = now.replace(
            hour=int(hour_text),
            minute=int(minute_text),
            second=5,
            microsecond=0,
        ) + timedelta(minutes=1)
        wait_seconds = (bar_end - now).total_seconds()
        if wait_seconds > 0:
            time.sleep(wait_seconds)
            now = now_cn()

    codes: list[str] = []
    for meta in config.get("list_indices", []):
        code = str(meta.get("code", ""))
        if code and code not in codes:
            codes.append(code)
    benchmark = str((config.get("benchmark") or {}).get("code") or "000300")
    if benchmark not in codes:
        codes.append(benchmark)
    reference_codes: list[str] = []
    for meta in config.get("market_benchmarks", []):
        code = str(meta.get("code", ""))
        if code and code not in codes and code not in reference_codes:
            reference_codes.append(code)
    missing_mapping = [code for code in codes if code not in INTRADAY_SECIDS]
    if missing_mapping:
        return _intraday_unavailable(
            f"没有盘中行情代码映射：{', '.join(missing_mapping)}", target_time
        )
    reference_codes = [
        code for code in reference_codes if code in INTRADAY_SECIDS
    ]

    jobs: dict[str, str] = {
        f"index_{code}": INTRADAY_SECIDS[code] for code in codes
    }
    jobs.update(
        {f"index_{code}": INTRADAY_SECIDS[code] for code in reference_codes}
    )
    jobs.update(INTRADAY_KLINE_SECIDS)

    def fetch_one(
        item: tuple[str, str], attempts: int = 4
    ) -> tuple[str, tuple[float, str] | None, str | None]:
        key, secid = item
        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                lines = _fetch_minute_bars(secid, day_compact)
                return key, _minute_close_at(lines, day_iso, target_time), None
            except Exception as exc:  # noqa: BLE001 - surfaced in the build log
                last_error = exc
                if attempt < attempts - 1:
                    time.sleep(0.8 * (attempt + 1))
        return key, None, str(last_error)[:180]

    closes: dict[str, tuple[float, str]] = {}
    errors: list[tuple[str, str]] = []
    failed_jobs: list[tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=2) as executor:
        for key, result, error in executor.map(fetch_one, jobs.items()):
            if error is not None:
                failed_jobs.append((key, jobs[key]))
            elif result is not None:
                closes[key] = result
    # Eastmoney occasionally drops simultaneous connections. Retry misses
    # one at a time after a short pause before declaring the snapshot failed.
    for key, secid in failed_jobs:
        last_error: str | None = None
        for attempt in range(3):
            time.sleep(1.5 * (attempt + 1))
            try:
                lines = _fetch_minute_bars(secid, day_compact)
                closes[key] = _minute_close_at(lines, day_iso, target_time)
                last_error = None
                break
            except Exception as exc:  # noqa: BLE001 - surfaced in the build log
                last_error = str(exc)[:180]
        if last_error is not None:
            errors.append((key, last_error))
    reference_keys = {f"index_{code}" for code in reference_codes}
    core_errors = [(key, error) for key, error in errors if key not in reference_keys]
    if core_errors:
        return _intraday_unavailable(
            "当日分钟行情不完整："
            + "；".join(f"{key}: {error}" for key, error in core_errors[:3]),
            target_time,
        )

    index_plans: list[dict[str, Any]] = []
    reference_plans: list[dict[str, Any]] = []
    for code in codes:
        index_key = f"index_{code}"
        pe_key = f"pe_{code}"
        try:
            index_payload = raw[index_key].get("data")
            pe_payload = raw[pe_key].get("data")
            if not isinstance(index_payload, list) or not isinstance(pe_payload, list):
                raise ValueError("日频行情结构异常")
            index_before = _rows_before_day(index_payload, day_compact)
            pe_before = _rows_before_day(pe_payload, day_compact)
            prev_close, _ = _last_float_row(index_before, "close", f"{code} 指数")
            prev_pe, _ = _last_float_row(pe_before, "peg", f"{code} PE")
            price, minute_time = closes[index_key]
            estimated_pe = prev_pe * price / prev_close
            if not math.isfinite(estimated_pe) or estimated_pe <= 0:
                raise ValueError("估算 PE 非正")
        except Exception as exc:  # noqa: BLE001 - surfaced in the build log
            return _intraday_unavailable(
                f"{code} 的盘中估值无法构建：{str(exc)[:160]}", target_time
            )
        index_plans.append(
            {
                "code": code,
                "index_key": index_key,
                "pe_key": pe_key,
                "index_before": index_before,
                "pe_before": pe_before,
                "price": price,
                "estimated_pe": estimated_pe,
                "minute_time": minute_time,
                "prev_close": prev_close,
                "prev_pe": prev_pe,
            }
        )

    for code in reference_codes:
        index_key = f"index_{code}"
        if index_key not in closes:
            continue
        try:
            index_payload = raw[index_key].get("data")
            if not isinstance(index_payload, list):
                continue
            index_before = _rows_before_day(index_payload, day_compact)
            price, minute_time = closes[index_key]
            if not math.isfinite(price) or price <= 0:
                continue
        except Exception:
            continue
        reference_plans.append(
            {
                "code": code,
                "index_key": index_key,
                "index_before": index_before,
                "price": price,
                "minute_time": minute_time,
            }
        )

    kline_plans: list[tuple[str, list[str]]] = []
    for key in INTRADAY_KLINE_SECIDS:
        try:
            payload = raw[key].get("data")
            lines = payload.get("klines") if isinstance(payload, dict) else None
            if not isinstance(lines, list) or not lines:
                raise ValueError("日频 K 线为空")
            price, minute_time = closes[key]
            kept = [
                str(line)
                for line in lines
                if str(line).split(",", 1)[0] < day_iso
            ]
            synthetic = (
                f"{day_iso},{price},{price},{price},{price},"
                "0,0.000,0.00,0.00,0.000,0.00"
            )
            kline_plans.append((key, kept + [synthetic]))
            closes[key] = (price, minute_time)
        except Exception as exc:  # noqa: BLE001 - surfaced in the build log
            return _intraday_unavailable(
                f"{key} 的盘中行情无法构建：{str(exc)[:160]}", target_time
            )

    for plan in index_plans:
        code = plan["code"]
        raw[plan["index_key"]]["data"] = plan["index_before"] + [
            {
                "tradeDate": day_compact,
                "close": plan["price"],
                "open": plan["price"],
                "high": plan["price"],
                "low": plan["price"],
                "intraday": True,
            }
        ]
        raw[plan["pe_key"]]["data"] = plan["pe_before"] + [
            {
                "tradeDate": day_compact,
                "peg": plan["estimated_pe"],
                "intraday": True,
            }
        ]
    for plan in reference_plans:
        raw[plan["index_key"]]["data"] = plan["index_before"] + [
            {
                "tradeDate": day_compact,
                "close": plan["price"],
                "open": plan["price"],
                "high": plan["price"],
                "low": plan["price"],
                "intraday": True,
            }
        ]
    for key, lines in kline_plans:
        raw[key]["data"]["klines"] = lines

    return {
        "available": True,
        "date": day_iso,
        "time": target_time,
        "pe_estimated": True,
        "price_source": "东方财富1分钟行情",
        "valuation_source": "中证日频PE（上一交易日）按盘中涨跌估算",
        "minute_times": {
            plan["code"]: plan["minute_time"] for plan in index_plans
        },
        "reference_minute_times": {
            plan["code"]: plan["minute_time"] for plan in reference_plans
        },
        "estimated_pe": {
            plan["code"]: round(plan["estimated_pe"], 4) for plan in index_plans
        },
    }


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


def _log_return_series(close: pd.Series) -> pd.Series:
    """Daily natural-log return as a decimal fraction."""
    numeric = pd.to_numeric(close, errors="coerce")
    return np.log(numeric / numeric.shift(1))


def _log_return_on(panel: pd.DataFrame, ref_date: Any) -> float:
    """Latest daily log return available up to ``ref_date``."""
    day = pd.Timestamp(ref_date)
    close = panel.loc[:day, "close"].dropna()
    if len(close) < 2:
        return 0.0
    previous = float(close.iloc[-2])
    current = float(close.iloc[-1])
    if previous <= 0 or current <= 0:
        return 0.0
    return float(np.log(current / previous))


def _position_rows_from_index(
    raw: dict[str, dict[str, Any]],
    code: str,
    cutoff: str,
    *,
    include_intraday: bool = False,
) -> list[tuple[str, float, float | None]]:
    payload = raw.get(f"index_{code}", {}).get("data")
    rows: list[tuple[str, float, float | None]] = []
    if not isinstance(payload, list):
        return rows
    for item in payload:
        if not isinstance(item, dict) or (
            item.get("intraday") and not include_intraday
        ):
            continue
        date_text = str(item.get("tradeDate", ""))
        if len(date_text) != 8 or not date_text.isdigit():
            continue
        day = f"{date_text[:4]}-{date_text[4:6]}-{date_text[6:]}"
        if cutoff and day > cutoff:
            continue
        try:
            close = float(item.get("close"))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(close) or close <= 0:
            continue
        amount: float | None = None
        for key in ("tradingValue", "tradingVol"):
            try:
                candidate = float(item.get(key))
            except (TypeError, ValueError):
                candidate = math.nan
            if math.isfinite(candidate) and candidate > 0:
                amount = candidate
                break
        rows.append((day, close, amount))
    rows.sort(key=lambda row: row[0])
    return rows


def _position_rows_from_kline(
    raw: dict[str, dict[str, Any]], key: str, cutoff: str
) -> list[tuple[str, float, float | None]]:
    payload = raw.get(key, {}).get("data")
    lines = payload.get("klines") if isinstance(payload, dict) else None
    rows: list[tuple[str, float, float | None]] = []
    if not isinstance(lines, list):
        return rows
    for line in lines:
        parts = str(line).split(",")
        if len(parts) < 7:
            continue
        day = parts[0]
        if cutoff and day > cutoff:
            continue
        try:
            close = float(parts[2])
            amount = float(parts[6])
        except (TypeError, ValueError):
            continue
        if not math.isfinite(close) or close <= 0:
            continue
        rows.append(
            (day, close, amount if math.isfinite(amount) and amount > 0 else None)
        )
    rows.sort(key=lambda row: row[0])
    return rows


def _bisect_position_root(fn: Any, low: float, high: float) -> float | None:
    f_low = float(fn(low))
    f_high = float(fn(high))
    if not math.isfinite(f_low) or not math.isfinite(f_high) or f_low * f_high > 0:
        return None
    for _ in range(100):
        mid = (low + high) / 2.0
        f_mid = float(fn(mid))
        if not math.isfinite(f_mid):
            return None
        if f_low * f_mid <= 0:
            high = mid
            f_high = f_mid
        else:
            low = mid
            f_low = f_mid
    return (low + high) / 2.0


def _solve_position_roots(k: float) -> tuple[float, float] | None:
    """Solve f'(x)=0 and f(x)=0 for f(x)=ln(1+x)+x^2/2-kx^3."""
    if not (0 < k < 1 / 3 + 1e-12):
        return None

    def fp(x: float) -> float:
        return 1.0 / (1.0 + x) + x - 3.0 * k * x * x

    upper = 1.0
    while fp(upper) > 0 and upper < 1e7:
        upper *= 2.0
    x1 = _bisect_position_root(fp, 1e-9, upper)
    if x1 is None:
        return None

    def f(x: float) -> float:
        return math.log1p(x) + 0.5 * x * x - k * x * x * x

    upper = max(x1 * 1.1, 1.0)
    while f(upper) > 0 and upper < 1e7:
        upper *= 2.0
    if f(upper) > 0:
        return None
    x2 = _bisect_position_root(f, x1, upper)
    if x2 is None or x2 <= x1:
        return None
    return x1, x2


def _position_c1_for(code: str, position_config: dict[str, Any]) -> float:
    overrides = position_config.get("c1_by_code") or {}
    if code in overrides:
        return float(overrides[code])
    return float(position_config.get("c1", 3.0))


def _position_max_weight_for(
    code: str, position_config: dict[str, Any]
) -> float:
    overrides = position_config.get("max_position_pct_by_code") or {}
    pct = float(
        overrides.get(code, position_config.get("max_position_pct", 100.0))
    )
    return max(0.0, min(1.0, pct / 100.0))


def _position_k_cap_for(
    code: str, position_config: dict[str, Any]
) -> float:
    overrides = position_config.get("k_cap_by_code") or {}
    if code in overrides:
        return float(overrides[code])
    return float(position_config.get("k_cap", 1.0 / 3.0))


def position_model_for(
    raw: dict[str, dict[str, Any]],
    code: str,
    config: dict[str, Any],
) -> dict[str, Any] | None:
    """Daily position-discipline inputs from the supplied strategy guide.

    x is the normalized holding (w / w0); it is not a return percentage.
    The measurements use completed official daily bars and the latest
    available index date as the cutoff, so the panel does not mix an intraday
    synthetic bar into the 20-day statistics.
    """
    index_rows = _position_rows_from_index(raw, code, "")
    if len(index_rows) < 21:
        return None
    cutoff = index_rows[-1][0]
    position_config = config.get("position_model") or {}
    etf_mapping = position_config.get("etf_for_index") or {}
    source_key = str(etf_mapping.get(code) or "")
    rows: list[tuple[str, float, float | None]]
    source_label = f"{code} 指数日线（代理）"
    if source_key:
        rows = _position_rows_from_kline(raw, source_key, cutoff)
        if len(rows) >= 21:
            source_label = f"{source_key.replace('kline_', '')} ETF 日线"
        else:
            rows = index_rows
    else:
        rows = index_rows
    rows = rows[-21:]
    closes = [row[1] for row in rows]
    if len(closes) < 21:
        return None
    returns = [
        closes[index] / closes[index - 1] - 1.0 for index in range(1, len(closes))
    ]
    sigma20 = float(np.std(returns, ddof=1) * math.sqrt(252.0))
    window_closes = closes[-20:]
    peak = window_closes[0]
    max_drawdown20 = 0.0
    for close in window_closes:
        peak = max(peak, close)
        max_drawdown20 = min(max_drawdown20, close / peak - 1.0)
    amounts = [
        float(row[2])
        for row in rows[-20:]
        if row[2] is not None and math.isfinite(float(row[2])) and float(row[2]) > 0
    ]
    turnover_amp = math.nan
    if len(amounts) >= 20:
        long_average = float(np.mean(amounts[-20:]))
        short_average = float(np.mean(amounts[-5:]))
        if long_average > 0:
            turnover_amp = short_average / long_average

    c1 = _position_c1_for(code, position_config)
    c2 = float(position_config.get("c2", 0.03))
    dd_penalty = float(position_config.get("drawdown_penalty_per_5pct", 0.02))
    k_cap = _position_k_cap_for(code, position_config)
    turnover_term = (
        c2 * max(turnover_amp - 1.0, 0.0)
        if math.isfinite(turnover_amp)
        else 0.0
    )
    k_raw = (
        c1 * sigma20
        + turnover_term
        + dd_penalty * max(abs(max_drawdown20) / 0.05, 0.0)
    )
    k_paused = k_raw >= k_cap - 1e-12
    k = min(k_raw, k_cap)
    roots = _solve_position_roots(k)
    if roots is None:
        return None
    x1, x2 = roots
    return {
        "date": rows[-1][0],
        "source": source_label,
        "source_key": source_key or f"index_{code}",
        "window_start": rows[0][0],
        "window_end": rows[-1][0],
        "sigma20": sigma20,
        "max_drawdown20": max_drawdown20,
        "turnover_amp": None if not math.isfinite(turnover_amp) else turnover_amp,
        "return20": closes[-1] / closes[-21] - 1.0,
        "k_raw": k_raw,
        "k": k,
        "k_paused": bool(k_paused),
        "x1": x1,
        "x2": x2,
        "two_x1": 2.0 * x1,
        "parameters": {
            "c1": c1,
            "c2": c2,
            "drawdown_penalty_per_5pct": dd_penalty,
            "k_cap": k_cap,
        },
        "default_w_pct": float(position_config.get("default_w_pct", 30.0)),
        "default_w0_pct": float(position_config.get("default_w0_pct", 30.0)),
    }


def position_k_history_for(
    raw: dict[str, dict[str, Any]],
    code: str,
    config: dict[str, Any],
) -> dict[str, Any] | None:
    """Official-close daily k_raw / capped k history for one index.

    Each point uses the same 20-day rolling inputs as position_model_for:
    20-day annualised volatility, 20-day max drawdown and the 5/20-day
    turnover ratio.  Intraday synthetic rows are excluded so the value on a
    date does not change between the 14:40 and 17:00 captures.
    """
    index_rows = _position_rows_from_index(raw, code, "")
    if len(index_rows) < 21:
        return None
    cutoff = index_rows[-1][0]
    position_config = config.get("position_model") or {}
    etf_mapping = position_config.get("etf_for_index") or {}
    source_key = str(etf_mapping.get(code) or "")
    source_label = f"{code} 指数日线（代理）"
    rows = index_rows
    if source_key:
        etf_rows = _position_rows_from_kline(raw, source_key, cutoff)
        if len(etf_rows) >= 21:
            rows = etf_rows
            source_label = f"{source_key.replace('kline_', '')} ETF 日线"

    c1 = _position_c1_for(code, position_config)
    c2 = float(position_config.get("c2", 0.03))
    dd_penalty = float(position_config.get("drawdown_penalty_per_5pct", 0.02))
    k_cap = _position_k_cap_for(code, position_config)
    points: list[dict[str, Any]] = []
    for end in range(20, len(rows)):
        window = rows[end - 20 : end + 1]
        closes = [row[1] for row in window]
        returns = [
            closes[index] / closes[index - 1] - 1.0
            for index in range(1, len(closes))
        ]
        mean = sum(returns) / len(returns)
        variance = sum((value - mean) ** 2 for value in returns) / (
            len(returns) - 1
        )
        sigma20 = math.sqrt(max(variance, 0.0) * 252.0)

        window_closes = closes[-20:]
        peak = window_closes[0]
        max_drawdown20 = 0.0
        for close in window_closes:
            peak = max(peak, close)
            max_drawdown20 = min(max_drawdown20, close / peak - 1.0)

        amounts = [
            float(row[2])
            for row in window[-20:]
            if row[2] is not None
            and math.isfinite(float(row[2]))
            and float(row[2]) > 0
        ]
        turnover_amp = math.nan
        if len(amounts) >= 20:
            long_average = sum(amounts[-20:]) / 20.0
            short_average = sum(amounts[-5:]) / 5.0
            if long_average > 0:
                turnover_amp = short_average / long_average
        turnover_term = (
            c2 * max(turnover_amp - 1.0, 0.0)
            if math.isfinite(turnover_amp)
            else 0.0
        )
        k_raw = (
            c1 * sigma20
            + turnover_term
            + dd_penalty * max(abs(max_drawdown20) / 0.05, 0.0)
        )
        points.append(
            {
                "date": rows[end][0],
                "k_raw": round(k_raw, 6),
                "k": round(min(k_raw, k_cap), 6),
                "k_paused": bool(k_raw >= k_cap - 1e-12),
                "sigma20": round(sigma20, 8),
                "max_drawdown20": round(max_drawdown20, 8),
                "turnover_amp": (
                    round(turnover_amp, 8)
                    if math.isfinite(turnover_amp)
                    else None
                ),
            }
        )
    if not points:
        return None
    return {
        "code": code,
        "source": source_label,
        "source_key": source_key or f"index_{code}",
        "window_start": rows[0][0],
        "window_end": points[-1]["date"],
        "k_cap": k_cap,
        "c1": c1,
        "points": points,
    }


def _simulate_position_strategy(
    points: list[dict[str, Any]],
    prices: dict[str, float],
    *,
    initial_weight: float,
    base_weight: float,
    fee: float = 0.001,
    sell_profit_target: float = 0.10,
    max_weight: float | None = None,
    cap_by_date: dict[str, float] | None = None,
    trend_ma: dict[str, float] | None = None,
    trend_action: str = "exit",
    trailing_stop: float | None = None,
) -> dict[str, Any] | None:
    """Daily long-only simulation with a separate profit-taking sell rule.

    Buying uses the page's x1 gate, capped by the configured maximum total
    position when present.  Selling is deliberately not driven by x2:
    only a position whose net unrealized profit reaches ``sell_profit_target``
    may be trimmed, and only the part above the effective x1 * base_weight is
    sold.  When ``trend_ma`` is supplied, a close at or below that moving
    average is a full exit signal; that exit is executed next close and may
    realize a loss.  Orders are generated at the close and executed at the
    next close only if the same side condition still holds; a loss-making
    profit-trim sell is cancelled.
    """
    usable = [
        point
        for point in points
        if point.get("date") in prices and point.get("k") is not None
    ]
    if len(usable) < 2:
        return None
    root_cache: dict[float, tuple[float, float] | None] = {}
    for point in usable:
        k = round(float(point["k"]), 8)
        if k not in root_cache:
            root_cache[k] = _solve_position_roots(k)
    usable = [point for point in usable if root_cache[round(float(point["k"]), 8)]]
    if len(usable) < 2:
        return None
    by_date = {point["date"]: point for point in usable}
    dates = [point["date"] for point in usable]
    start_price = float(prices[dates[0]])
    units = initial_weight / start_price
    cash = 1.0 - units * start_price
    avg_cost = start_price
    price_peak = start_price
    pending: tuple[str, float, str] | None = None
    buy_count = 0
    sell_count = 0
    loss_sell_count = 0
    trend_exit_count = 0
    trend_loss_sell_count = 0
    trailing_exit_count = 0
    realized_pnl = 0.0
    fees = 0.0
    curve: list[tuple[str, float, float]] = []

    def net_profit(price: float) -> float:
        if avg_cost <= 0:
            return -1.0
        return price * (1.0 - fee) / avg_cost - 1.0

    def signal(day: str) -> tuple[str, float, str] | None:
        price = float(prices[day])
        wealth = units * price + cash
        if wealth <= 0:
            return None
        x = (units * price / wealth) / base_weight if base_weight > 0 else 0.0
        point = by_date[day]
        roots = root_cache[round(float(point["k"]), 8)]
        if roots is None:
            return None
        x1, _x2 = roots
        cap = max_weight
        if cap_by_date is not None and day in cap_by_date:
            cap = cap_by_date[day]
        if cap is not None and base_weight > 0:
            x1 = min(x1, cap / base_weight)
        above_trend = True
        if trend_ma is not None:
            moving_average = trend_ma.get(day)
            if moving_average is not None and price <= moving_average:
                above_trend = False
                if trend_action == "exit":
                    return ("SELL", 0.0, "trend")
                if (
                    trend_action == "profit_exit"
                    and net_profit(price) >= sell_profit_target
                ):
                    return ("SELL", 0.0, "profit")
        if (
            trailing_stop is not None
            and units > 0
            and price_peak > 0
            and price <= price_peak * (1.0 - trailing_stop)
            and net_profit(price) >= sell_profit_target
        ):
            return ("SELL", 0.0, "trail")
        if (
            x < x1
            and not point.get("k_paused")
            and (trend_action not in {"block_buy", "profit_exit"} or above_trend)
        ):
            return ("BUY", min(1.0, base_weight * x1), "buy")
        if x > x1 * (1.0 + 1e-6) and net_profit(price) >= sell_profit_target:
            return ("SELL", min(1.0, base_weight * x1), "profit")
        return None

    pending = signal(dates[0])
    for day in dates:
        price = float(prices[day])
        if day != dates[0] and pending is not None:
            side, target_weight, reason = pending
            wealth = units * price + cash
            target = min(wealth, max(0.0, target_weight * wealth))
            current = units * price
            trade = target - current
            cost = abs(trade) * fee
            if target + cost > wealth:
                target = max(0.0, wealth - cost)
                trade = target - current
                cost = abs(trade) * fee
            if side == "BUY" and trade > 1e-12:
                bought = trade / price
                new_units = units + bought
                if new_units > 0:
                    avg_cost = (
                        units * avg_cost + bought * price + cost
                    ) / new_units
                units = target / price
                cash = wealth - cost - target
                buy_count += 1
                fees += cost
            elif (
                side == "SELL"
                and trade < -1e-12
                and (
                    reason == "trend"
                    or net_profit(price) >= sell_profit_target
                )
            ):
                sold = -trade / price
                pnl = (price - avg_cost) * sold - cost
                if pnl < 0:
                    loss_sell_count += 1
                    if reason == "trend":
                        trend_loss_sell_count += 1
                if reason == "trend":
                    trend_exit_count += 1
                if reason == "trail":
                    trailing_exit_count += 1
                realized_pnl += pnl
                units = target / price
                cash = wealth - cost - target
                sell_count += 1
                fees += cost
            pending = None
        wealth = units * price + cash
        curve.append((day, wealth, units * price / wealth if wealth > 0 else 0.0))
        if units > 1e-12:
            price_peak = max(price_peak, price)
        else:
            price_peak = price
        if day != dates[-1]:
            pending = signal(day)

    final_wealth = curve[-1][1]
    peak = curve[0][1]
    max_drawdown = 0.0
    for _, wealth, _ in curve:
        peak = max(peak, wealth)
        max_drawdown = min(max_drawdown, wealth / peak - 1.0)
    index_return = prices[dates[-1]] / prices[dates[0]] - 1.0
    return {
        "start_date": dates[0],
        "end_date": dates[-1],
        "days": len(dates),
        "return": final_wealth - 1.0,
        "index_return": index_return,
        "max_drawdown": max_drawdown,
        "trades": buy_count + sell_count,
        "buy_count": buy_count,
        "sell_count": sell_count,
        "loss_sell_count": loss_sell_count,
        "trend_exit_count": trend_exit_count,
        "trend_loss_sell_count": trend_loss_sell_count,
        "trailing_exit_count": trailing_exit_count,
        "realized_pnl": realized_pnl,
        "fees": fees,
        "avg_exposure": sum(item[2] for item in curve) / len(curve),
        "curve": curve,
    }


def _moving_average_by_date(
    rows: list[tuple[str, float, float | None]], window: int
) -> dict[str, float]:
    """Simple moving average of official closes, keyed by trading date."""
    if window <= 0:
        return {}
    prefix = [0.0]
    for row in rows:
        prefix.append(prefix[-1] + float(row[1]))
    values: dict[str, float] = {}
    for index in range(window - 1, len(rows)):
        span = prefix[index + 1] - prefix[index + 1 - window]
        values[rows[index][0]] = span / window
    return values


def _select_dynamic_caps(
    points: list[dict[str, Any]],
    prices: dict[str, float],
    *,
    initial_weight: float,
    base_weight: float,
    fee: float,
    sell_profit_target: float,
    trend_ma: dict[str, float] | None,
    trend_action: str,
    trailing_stop: float | None,
    candidates: list[float],
    lookback: int,
    hysteresis: float,
    default_cap: float,
) -> tuple[dict[str, float] | None, dict[str, Any] | None]:
    """Re-select the maximum position each day from the trailing window.

    Each candidate cap is simulated over the full supplied history, so the
    trailing-window comparison is computed only from data available at that
    close.  The current cap is kept unless another candidate beats it by more
    than ``hysteresis``; this avoids changing parameters on tiny noise.
    """
    if not candidates or lookback <= 0:
        return None, None
    caps = sorted({round(float(cap), 10) for cap in candidates if cap > 0})
    if not caps:
        return None, None
    if default_cap not in caps:
        default_cap = min(caps, key=lambda cap: abs(cap - default_cap))

    curves: dict[float, list[tuple[str, float, float]]] = {}
    for candidate in caps:
        result = _simulate_position_strategy(
            points,
            prices,
            initial_weight=initial_weight,
            base_weight=base_weight,
            fee=fee,
            sell_profit_target=sell_profit_target,
            max_weight=candidate,
            trend_ma=trend_ma,
            trend_action=trend_action,
            trailing_stop=trailing_stop,
        )
        if not result:
            return None, None
        curves[candidate] = result["curve"]
    dates = [item[0] for item in curves[caps[0]]]
    for candidate in caps[1:]:
        if [item[0] for item in curves[candidate]] != dates:
            return None, None

    chosen: dict[str, float] = {}
    history: list[dict[str, Any]] = []
    previous = default_cap
    switch_count = 0
    last_switch: str | None = None
    for index, day in enumerate(dates):
        cap = previous
        if index >= lookback:
            trailing = {
                candidate: curves[candidate][index][1]
                / curves[candidate][index - lookback][1]
                - 1.0
                for candidate in caps
            }
            best = max(caps, key=lambda candidate: trailing[candidate])
            if trailing[best] > trailing[previous] + hysteresis:
                if best != previous:
                    switch_count += 1
                    last_switch = day
                cap = best
        chosen[day] = cap
        previous = cap
        if index >= max(0, len(dates) - 10):
            moving_average = trend_ma.get(day) if trend_ma is not None else None
            history.append(
                {
                    "date": day,
                    "cap_pct": cap * 100.0,
                    "close": prices[day],
                    "ma": moving_average,
                    "above_ma": (
                        None if moving_average is None else prices[day] > moving_average
                    ),
                    "window_start": (
                        dates[index - lookback] if index >= lookback else None
                    ),
                }
            )

    last_index = len(dates) - 1
    candidate_returns: list[dict[str, Any]] = []
    if last_index >= lookback:
        for candidate in caps:
            values = curves[candidate]
            candidate_returns.append(
                {
                    "cap_pct": candidate * 100.0,
                    "return": values[last_index][1] / values[last_index - lookback][1]
                    - 1.0,
                }
            )
    return chosen, {
        "mode": "rolling",
        "candidates_pct": [round(cap * 100.0, 10) for cap in caps],
        "lookback_days": lookback,
        "hysteresis_pct": hysteresis * 100.0,
        "default_pct": default_cap * 100.0,
        "current_cap": chosen[dates[-1]],
        "switch_count": switch_count,
        "last_switch_date": last_switch,
        "latest_window_start": (
            dates[last_index - lookback] if last_index >= lookback else None
        ),
        "candidate_returns": candidate_returns,
        "history": history,
    }


def position_strategy_backtest_for(
    raw: dict[str, dict[str, Any]],
    code: str,
    config: dict[str, Any],
    *,
    fee: float = 0.001,
    lookback: int = 252,
) -> dict[str, Any] | None:
    """Backtest the page's position thresholds with explicit assumptions.

    The page has no author-defined order size, so the exact profit depends on
    the execution convention.  This uses the documented convention in build
    docs/backtest card: start 30% invested / 70% cash, buy to x1*w0 on green
    signals, and trim only the part above x1*w0 after net unrealized profit
    reaches the configured target.  K/x2 is no longer a standalone sell
    trigger.  Orders execute at the next close; 0.1% one-way fee.
    """
    position_config = config.get("position_model") or {}
    history = position_k_history_for(raw, code, config)
    if not history:
        return None
    rows = _position_rows_from_index(raw, code, "")
    prices = {row[0]: row[1] for row in rows}
    points = [point for point in history.get("points", []) if point.get("date") in prices]
    if len(points) < 30:
        return None
    base_weight = float(position_config.get("default_w0_pct", 30.0)) / 100.0
    initial_weight = float(position_config.get("default_w_pct", 30.0)) / 100.0
    sell_profit_target = (
        float(position_config.get("sell_profit_target_pct", 10.0)) / 100.0
    )
    configured_max_weight = _position_max_weight_for(code, position_config)
    trend_ma_days = int(position_config.get("trend_ma_days", 0) or 0)
    trend_action = str(position_config.get("trend_action", "exit"))
    trailing_stop_raw = position_config.get("trailing_stop_pct")
    trailing_stop = (
        float(trailing_stop_raw) / 100.0
        if trailing_stop_raw not in (None, 0, 0.0)
        else None
    )
    trend_ma = (
        _moving_average_by_date(rows, trend_ma_days) if trend_ma_days > 0 else None
    )
    dynamic_config = position_config.get("dynamic_max_position") or {}
    dynamic_meta: dict[str, Any] | None = None
    cap_by_date: dict[str, float] | None = None
    max_weight = configured_max_weight
    if bool(dynamic_config.get("enabled", False)):
        candidates_by_code = dynamic_config.get("candidates_pct_by_code") or {}
        candidates_pct = (
            candidates_by_code.get(code)
            or dynamic_config.get("candidates_pct")
            or [configured_max_weight * 100.0]
        )
        default_pct = dynamic_config.get("default_pct")
        if default_pct is None:
            default_pct = configured_max_weight * 100.0
        cap_by_date, dynamic_meta = _select_dynamic_caps(
            points,
            prices,
            initial_weight=initial_weight,
            base_weight=base_weight,
            fee=fee,
            sell_profit_target=sell_profit_target,
            trend_ma=trend_ma,
            trend_action=trend_action,
            trailing_stop=trailing_stop,
            candidates=[float(value) / 100.0 for value in candidates_pct],
            lookback=int(dynamic_config.get("lookback_days", 40)),
            hysteresis=float(dynamic_config.get("hysteresis_pct", 0.0)) / 100.0,
            default_cap=float(default_pct) / 100.0,
        )
        if not cap_by_date or not dynamic_meta:
            return None
        max_weight = float(dynamic_meta["current_cap"])
    last_points = points[-min(lookback, len(points)) :]
    last = _simulate_position_strategy(
        last_points,
        prices,
        initial_weight=initial_weight,
        base_weight=base_weight,
        fee=fee,
        sell_profit_target=sell_profit_target,
        max_weight=max_weight,
        cap_by_date=cap_by_date,
        trend_ma=trend_ma,
        trend_action=trend_action,
        trailing_stop=trailing_stop,
    )
    if not last:
        return None
    full = _simulate_position_strategy(
        points,
        prices,
        initial_weight=initial_weight,
        base_weight=base_weight,
        fee=fee,
        sell_profit_target=sell_profit_target,
        max_weight=max_weight,
        cap_by_date=cap_by_date,
        trend_ma=trend_ma,
        trend_action=trend_action,
        trailing_stop=trailing_stop,
    )
    if not full:
        return None

    two_month_days = int(dynamic_config.get("lookback_days", 40) or 40)
    two_month_return = None
    two_month_mdd = None
    two_month_start_date = None
    if len(full["curve"]) > two_month_days:
        two_month_curve = full["curve"][-(two_month_days + 1) :]
        two_month_start_date = two_month_curve[0][0]
        two_month_return = (
            two_month_curve[-1][1] / two_month_curve[0][1] - 1.0
        )
        two_month_peak = two_month_curve[0][1]
        two_month_mdd = 0.0
        for _, wealth, _ in two_month_curve:
            two_month_peak = max(two_month_peak, wealth)
            two_month_mdd = min(two_month_mdd, wealth / two_month_peak - 1.0)

    values = [item[1] for item in full["curve"]]
    rolling_returns = [
        values[index] / values[index - lookback] - 1.0
        for index in range(lookback, len(values))
    ]
    if rolling_returns:
        sorted_returns = sorted(rolling_returns)
        middle = len(sorted_returns) // 2
        median = (
            sorted_returns[middle]
            if len(sorted_returns) % 2
            else (sorted_returns[middle - 1] + sorted_returns[middle]) / 2.0
        )
        rolling = {
            "windows": len(rolling_returns),
            "negative_share": sum(1 for value in rolling_returns if value < 0)
            / len(rolling_returns),
            "worst": min(rolling_returns),
            "median": median,
            "best": max(rolling_returns),
        }
    else:
        rolling = None

    annual: list[dict[str, Any]] = []
    curve = full["curve"]
    years = sorted({day[:4] for day, _, _ in curve})
    for year in years:
        year_items = [item for item in curve if item[0].startswith(year)]
        if not year_items:
            continue
        previous = [item for item in curve if item[0] < year_items[0][0]]
        start_value = previous[-1][1] if previous else 1.0
        annual.append(
            {
                "year": year,
                "return": year_items[-1][1] / start_value - 1.0,
                "partial": year in {years[0], years[-1]},
            }
        )

    k_override = float(history.get("c1", position_config.get("c1", 3.0)))
    baseline_c1 = float(position_config.get("c1", 3.0))
    last_k_points = history["points"][-len(last_points):]
    paused_days = sum(1 for point in last_k_points if point.get("k_paused"))
    paused_before = 0
    for point in last_k_points:
        sigma = float(point.get("sigma20", 0.0))
        before_raw = float(point["k_raw"]) - k_override * sigma + baseline_c1 * sigma
        if before_raw >= float(history.get("k_cap", 1.0 / 3.0)) - 1e-12:
            paused_before += 1

    return {
        "start_date": last["start_date"],
        "end_date": last["end_date"],
        "lookback_days": len(last_points),
        "initial_weight": initial_weight,
        "base_weight": base_weight,
        "max_position": max_weight,
        "configured_max_position": configured_max_weight,
        "max_position_mode": (
            "rolling" if dynamic_meta is not None else "fixed"
        ),
        "dynamic_max_position": dynamic_meta,
        "trend_action": trend_action,
        "trend_ma_days": trend_ma_days,
        "trailing_stop_pct": (
            trailing_stop * 100.0 if trailing_stop is not None else None
        ),
        "trend_ma_latest": (
            trend_ma.get(last["end_date"]) if trend_ma is not None else None
        ),
        "latest_close": prices[last["end_date"]],
        "above_trend_ma": (
            None
            if trend_ma is None or trend_ma.get(last["end_date"]) is None
            else prices[last["end_date"]] > trend_ma[last["end_date"]]
        ),
        "fee": fee,
        "sell_profit_target": sell_profit_target,
        "c1": k_override,
        "baseline_c1": baseline_c1,
        "k_cap": float(history.get("k_cap", 1.0 / 3.0)),
        "strategy_return": last["return"],
        "index_return": last["index_return"],
        "static_return": initial_weight * last["index_return"],
        "profit_per_100k": last["return"] * 100000.0,
        "max_drawdown": last["max_drawdown"],
        "trades": last["trades"],
        "buy_count": last["buy_count"],
        "sell_count": last["sell_count"],
        "loss_sell_count": last["loss_sell_count"],
        "trend_exit_count": last["trend_exit_count"],
        "trend_loss_sell_count": last["trend_loss_sell_count"],
        "trailing_exit_count": last["trailing_exit_count"],
        "realized_pnl": last["realized_pnl"],
        "fees": last["fees"],
        "avg_exposure": last["avg_exposure"],
        "k_paused_days": paused_days,
        "k_paused_days_before_override": paused_before,
        "rolling": rolling,
        "annual": annual,
        "full_start_date": full["start_date"],
        "full_end_date": full["end_date"],
        "full_strategy_return": full["return"],
        "full_index_return": full["index_return"],
        "full_max_drawdown": full["max_drawdown"],
        "full_avg_exposure": full["avg_exposure"],
        "full_fees": full["fees"],
        "full_trades": full["trades"],
        "full_buy_count": full["buy_count"],
        "full_sell_count": full["sell_count"],
        "full_loss_sell_count": full["loss_sell_count"],
        "full_trend_exit_count": full["trend_exit_count"],
        "full_trend_loss_sell_count": full["trend_loss_sell_count"],
        "full_trailing_exit_count": full["trailing_exit_count"],
        "full_realized_pnl": full["realized_pnl"],
        "two_month_days": two_month_days,
        "two_month_start_date": two_month_start_date,
        "two_month_return": two_month_return,
        "two_month_max_drawdown": two_month_mdd,
        "latest_exposure": full["curve"][-1][2],
    }


def _period_return(closes: list[float], periods: int) -> float | None:
    if periods <= 0 or len(closes) <= periods:
        return None
    previous = closes[-1 - periods]
    if previous <= 0:
        return None
    return closes[-1] / previous - 1.0


def _market_performance_row(
    raw: dict[str, dict[str, Any]],
    code: str,
    name: str,
    symbol: str,
    cutoff: str | None,
) -> dict[str, Any] | None:
    rows = _position_rows_from_index(raw, code, cutoff or "")
    if not rows:
        return None
    closes = [row[1] for row in rows]
    return {
        "code": code,
        "name": name,
        "symbol": symbol,
        "date": rows[-1][0],
        "close": closes[-1],
        "daily_return": _period_return(closes, 1),
        "return20": _period_return(closes, 20),
        "return60": _period_return(closes, 60),
    }


def market_performance_snapshot(
    raw: dict[str, dict[str, Any]], config: dict[str, Any]
) -> dict[str, Any]:
    """Official-close performance for the nine dividends and three market benchmarks.

    The common cutoff is the earliest latest-official day among the included
    series, so every row in the panel is compared on the same date.  Only
    completed daily bars are used; intraday synthetic rows are ignored.
    """
    list_indices = list(config.get("list_indices", []))
    benchmarks = list(config.get("market_benchmarks", []))
    metas = [
        {
            "code": str(item.get("code", "")),
            "name": str(item.get("name", item.get("code", ""))),
            "symbol": str(item.get("symbol", "")),
        }
        for item in list_indices + benchmarks
        if str(item.get("code", ""))
    ]
    dates: list[str] = []
    for meta in metas:
        rows = _position_rows_from_index(raw, meta["code"], "")
        if rows:
            dates.append(rows[-1][0])
    cutoff = min(dates) if dates else None
    performance: dict[str, dict[str, Any]] = {}
    for meta in metas:
        row = _market_performance_row(
            raw, meta["code"], meta["name"], meta["symbol"], cutoff
        )
        if row is not None:
            performance[meta["code"]] = row
    benchmark_codes = {str(item.get("code", "")) for item in benchmarks}
    benchmark_rows = [
        performance[meta["code"]]
        for meta in metas
        if meta["code"] in benchmark_codes and meta["code"] in performance
    ]
    return {
        "date": cutoff,
        "benchmarks": benchmark_rows,
        "performance": performance,
    }


def _log_return_history_from_rows(
    rows: list[tuple[str, float, float | None]],
) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    previous: float | None = None
    for day, close, _amount in rows:
        if previous is not None and previous > 0 and close > 0:
            points.append(
                {
                    "date": day,
                    "log_return": round(math.log(close / previous) * 100.0, 4),
                }
            )
        previous = close
    return points


def _latest_log_return_including_intraday(
    raw: dict[str, dict[str, Any]], code: str
) -> float | None:
    rows = _position_rows_from_index(raw, code, "", include_intraday=True)
    if len(rows) < 2:
        return None
    previous = rows[-2][1]
    current = rows[-1][1]
    if previous <= 0 or current <= 0:
        return None
    return math.log(current / previous)


def market_benchmark_details(
    raw: dict[str, dict[str, Any]], config: dict[str, Any]
) -> list[dict[str, Any]]:
    """Per-page data for the three broad market reference indices.

    Returns official-close summary metrics, a full official daily log-return
    series for the chart, the current (possibly intraday) log return for the
    compare page/time-slot marker, and the same position-discipline model used
    by the nine dividend indices.  These indices intentionally have no
    five-factor dividend score.
    """
    details: list[dict[str, Any]] = []
    for meta in config.get("market_benchmarks", []):
        code = str(meta.get("code", ""))
        if not code:
            continue
        official_rows = _position_rows_from_index(raw, code, "")
        if len(official_rows) < 2:
            continue
        closes = [row[1] for row in official_rows]
        position = position_model_for(raw, code, config)
        history = _log_return_history_from_rows(official_rows)
        details.append(
            {
                "code": code,
                "symbol": str(meta.get("symbol", "")),
                "name": str(meta.get("name", code)),
                "official": {
                    "date": official_rows[-1][0],
                    "close": closes[-1],
                    "daily_return": _period_return(closes, 1),
                    "return20": _period_return(closes, 20),
                    "return60": _period_return(closes, 60),
                },
                "log_return": _latest_log_return_including_intraday(raw, code),
                "history": history,
                "position_model": position,
                "k_history": position_k_history_for(raw, code, config),
                "backtest": position_strategy_backtest_for(raw, code, config),
            }
        )
    return details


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
        "log_return": _log_return_on(panel, ref_date),
        "overall": {
            "raw": overall_raw,
            "max": 100,
            "percentile": overall_pct,
            "rating": rating,
            "rating_key": rating_key,
        },
        "dimensions": dimensions,
    }


# Research score bands taken from the signal reference shown in the author's
# screenshots (85 / 70 / 60 / 45 / 30).  The action labels are explicit
# research prompts, not personalised investment advice.
RATING_BANDS = (
    {
        "min": 85.0,
        "range": "85–100",
        "label": "强烈买入",
        "key": "strong",
        "action": "加大布局",
    },
    {
        "min": 70.0,
        "range": "70–84.99",
        "label": "强买入",
        "key": "watch-strong",
        "action": "分批买入",
    },
    {
        "min": 60.0,
        "range": "60–69.99",
        "label": "中性偏多",
        "key": "watch",
        "action": "小仓试探",
    },
    {
        "min": 45.0,
        "range": "45–59.99",
        "label": "中性观望",
        "key": "neutral",
        "action": "暂不介入",
    },
    {
        "min": 30.0,
        "range": "30–44.99",
        "label": "中性偏空",
        "key": "weak",
        "action": "减仓/不追高",
    },
    {
        "min": 0.0,
        "range": "0–29.99",
        "label": "高估警示",
        "key": "avoid",
        "action": "卖出/回避",
    },
)


def rating_band_for_score(score: float) -> dict[str, Any]:
    for band in RATING_BANDS:
        if score >= float(band["min"]):
            return band
    return RATING_BANDS[-1]


def rating_for_score(score: float) -> tuple[str, str]:
    """Return the visible rating and CSS key for a composite score."""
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
    """Build the nine-index board.

    The base model is still anchored to the 2026-12-09 screenshot (and the
    12-14 detailed calibration for 931468).  A fixed additive calibration is
    then applied to all five metrics, with offsets fitted from our own
    2026-12-18 17:00 results versus the reader's 2026-12-18 screenshot.
    """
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
        author_log_return = _log_return_on(panel, anchor_date)
        latest_log_return = _log_return_on(panel, latest_date)
        position_model = position_model_for(raw, code, config)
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
                "log_return": latest_log_return,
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
                "log_return": latest_log_return,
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

        calibration = meta.get("latest_calibration")
        if calibration:
            fields = (
                "score",
                "valuation_pct",
                "macro_pct",
                "technical_pct",
                "overall_pct",
            )
            baseline = {
                field: float(calibration["baseline"][field]) for field in fields
            }
            target = {
                field: float(calibration["target"][field]) for field in fields
            }
            offsets = {
                field: target[field] - baseline[field] for field in fields
            }
            base_values = {
                field: float(latest_entry[field]) for field in fields
            }
            latest_entry["baseline_values"] = base_values
            latest_entry["score"] = _clip_score(
                base_values["score"] + offsets["score"]
            )
            for field in (
                "valuation_pct",
                "macro_pct",
                "technical_pct",
                "overall_pct",
            ):
                latest_entry[field] = _clip01(base_values[field] + offsets[field])
            latest_entry["calibration"] = {
                "date": str(config.get("latest_calibration_date", "")),
                "method": "fixed-offset",
                "baseline": baseline,
                "target": target,
                "offsets": offsets,
            }
            latest_entry["method"] = (
                str(latest_entry.get("method", "")) + "+fixed-offset"
            )

        if position_model is not None:
            latest_entry["position_model"] = position_model
            latest_entry["k_history"] = position_k_history_for(raw, code, config)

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
                    "log_return": author_log_return,
                },
                "latest": latest_entry,
                "anchor_model": anchor_model,
            }
        )

    return {
        "anchor_date": anchor_date.date().isoformat(),
        "latest_date": latest_date.date().isoformat(),
        "damping": damping,
        "latest_calibration_date": str(config.get("latest_calibration_date", "")),
        "latest_calibration_reference": str(
            config.get("latest_calibration_reference", "")
        ),
        "latest_calibration_source": str(
            config.get("latest_calibration_source", "")
        ),
        "entries": entries,
        "benchmark_code": benchmark_code,
        "source_article": config.get("list_source_article"),
        "source_title": config.get("list_source_title"),
    }


DAILY_HISTORY_FIELDS = (
    "score",
    "valuation_pct",
    "macro_pct",
    "technical_pct",
    "overall_pct",
)


def _calibrated_daily_values(
    values: dict[str, float], meta: dict[str, Any]
) -> dict[str, float]:
    calibration = meta.get("latest_calibration")
    if not calibration:
        return {field: float(values[field]) for field in DAILY_HISTORY_FIELDS}
    result: dict[str, float] = {}
    for field in DAILY_HISTORY_FIELDS:
        offset = float(calibration["target"][field]) - float(
            calibration["baseline"][field]
        )
        value = float(values[field]) + offset
        result[field] = (
            _clip_score(value) if field == "score" else _clip01(value)
        )
    return result


def _daily_history_point(
    date_text: str,
    values: dict[str, float],
    meta: dict[str, Any],
    log_return: float,
) -> dict[str, Any]:
    calibrated = _calibrated_daily_values(values, meta)
    return {
        "date": date_text,
        "score": round(float(calibrated["score"]), 2),
        "valuation_pct": round(float(calibrated["valuation_pct"]) * 100.0, 2),
        "macro_pct": round(float(calibrated["macro_pct"]) * 100.0, 2),
        "technical_pct": round(float(calibrated["technical_pct"]) * 100.0, 2),
        "overall_pct": round(float(calibrated["overall_pct"]) * 100.0, 2),
        "log_return": round(float(log_return) * 100.0, 2),
    }


def _pchip_slopes(xs: list[float], ys: list[float]) -> list[float]:
    """Shape-preserving cubic Hermite slopes (Fritsch-Carlson)."""
    count = len(xs)
    if count <= 1:
        return [0.0] * count
    widths = [xs[index + 1] - xs[index] for index in range(count - 1)]
    secants = [
        (ys[index + 1] - ys[index]) / widths[index]
        for index in range(count - 1)
    ]
    if count == 2:
        return [secants[0], secants[0]]

    slopes = [0.0] * count
    for index in range(1, count - 1):
        if secants[index - 1] * secants[index] > 0:
            weight_1 = 2.0 * widths[index] + widths[index - 1]
            weight_2 = widths[index] + 2.0 * widths[index - 1]
            slopes[index] = (weight_1 + weight_2) / (
                weight_1 / secants[index - 1] + weight_2 / secants[index]
            )

    def edge_slope(
        outer_width: float, inner_width: float, outer_secant: float, inner_secant: float
    ) -> float:
        slope = (
            (2.0 * outer_width + inner_width) * outer_secant
            - outer_width * inner_secant
        ) / (outer_width + inner_width)
        if slope * outer_secant <= 0:
            return 0.0
        if outer_secant * inner_secant <= 0 and abs(slope) > 3.0 * abs(outer_secant):
            return 3.0 * outer_secant
        return slope

    slopes[0] = edge_slope(widths[0], widths[1], secants[0], secants[1])
    slopes[-1] = edge_slope(
        widths[-1], widths[-2], secants[-1], secants[-2]
    )
    return slopes


def _pchip_interpolate(xs: list[float], ys: list[float], x: float) -> float:
    """Evaluate a shape-preserving cubic Hermite curve at ``x``."""
    if not xs:
        raise ValueError("PCHIP 没有插值节点")
    if len(xs) == 1:
        return float(ys[0])
    if x <= xs[0]:
        return float(ys[0])
    if x >= xs[-1]:
        return float(ys[-1])
    slopes = _pchip_slopes(xs, ys)
    for index in range(len(xs) - 1):
        if xs[index] <= x <= xs[index + 1]:
            width = xs[index + 1] - xs[index]
            t = (x - xs[index]) / width
            h00 = 2.0 * t**3 - 3.0 * t**2 + 1.0
            h10 = t**3 - 2.0 * t**2 + t
            h01 = -2.0 * t**3 + 3.0 * t**2
            h11 = t**3 - t**2
            return (
                h00 * ys[index]
                + h10 * width * slopes[index]
                + h01 * ys[index + 1]
                + h11 * width * slopes[index + 1]
            )
    return float(ys[-1])


def _apply_score_checkpoints(
    points: list[dict[str, Any]], meta: dict[str, Any]
) -> list[dict[str, Any]]:
    """Blend official score checkpoints into a close-only score history.

    Some screenshots come from different author model versions (for example
    the June 60/40 dashboard and the December V6 board).  Their total scores
    are still authoritative observations of the author's judgement at those
    dates.  We keep the underlying model shape between dates and apply a
    shape-preserving cubic Hermite (PCHIP) correction on the trading-day
    axis, so the score lands exactly on every checkpoint without spline
    overshoot.  Before the first and after the last checkpoint the base model
    is left untouched.
    """
    raw_checkpoints = meta.get("score_checkpoints") or {}
    if not raw_checkpoints:
        return points
    date_positions = {
        str(point["date"]): index for index, point in enumerate(points)
    }
    anchors = sorted(
        (str(date_text), float(score))
        for date_text, score in raw_checkpoints.items()
    )
    missing = [
        date_text for date_text, _ in anchors if date_text not in date_positions
    ]
    if missing:
        raise ModelError(
            f"{meta.get('code', '')} 的分数锚点日期不在历史序列中: {', '.join(missing)}"
        )
    anchor_positions = [float(date_positions[date_text]) for date_text, _ in anchors]
    corrections = [
        target - float(points[date_positions[date_text]]["score"])
        for date_text, target in anchors
    ]

    adjusted: list[dict[str, Any]] = []
    for index, point in enumerate(points):
        if index < anchor_positions[0] or index > anchor_positions[-1]:
            adjusted.append(point)
            continue
        correction = _pchip_interpolate(anchor_positions, corrections, float(index))
        if correction == 0.0:
            adjusted.append(point)
            continue
        updated = dict(point)
        updated["score"] = round(
            _clip_score(float(point["score"]) + correction), 2
        )
        adjusted.append(updated)
    return adjusted


def build_daily_history(
    raw: dict[str, dict[str, Any]],
    config: dict[str, Any],
    detail_calibration: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Build a close-only daily series for each index's five board metrics.

    The base model is identical to ``build_list`` (12-09 anchor for the eight
    proxy entries, 12-14 detail calibration for 931468), then the fixed
    12-18 offsets are applied.  The series stores one point per trading day.
    """
    meta_items = config["list_indices"]
    benchmark_code = str((config.get("benchmark") or {}).get("code") or "000300")
    anchor_date = pd.Timestamp(config["list_anchor_date"])
    damping = float(config.get("list_update_damping", 0.5))
    gamma = detail_calibration["gamma"]
    calibration_date = str(config.get("latest_calibration_date", ""))
    min_proxy_samples = 30
    detail_min_samples = int(config.get("sample_size", 1128))

    histories: dict[str, dict[str, Any]] = {}
    for meta in meta_items:
        code = str(meta["code"])
        panel = build_panel(raw, code, benchmark_code)
        log_returns = _log_return_series(panel["close"])
        valid = panel.dropna(subset=FEATURE_COLUMNS)
        if meta.get("use_detail"):
            start_index = detail_min_samples - 1
            dates = valid.index[start_index:] if len(valid) >= detail_min_samples else []
            anchor_model = None
        else:
            start_index = min_proxy_samples - 1
            dates = valid.index[start_index:] if len(valid) >= min_proxy_samples else []
            anchor_model = _proxy_snapshot(panel, anchor_date, config, gamma)
        anchor = meta["author"]
        points: list[dict[str, Any]] = []
        for date in dates:
            date_text = date.date().isoformat()
            raw_log_return = log_returns.get(date)
            log_return = (
                float(raw_log_return)
                if raw_log_return is not None
                and math.isfinite(float(raw_log_return))
                else 0.0
            )
            if date_text == calibration_date:
                target = meta["latest_calibration"]["target"]
                values = {
                    field: float(target[field]) for field in DAILY_HISTORY_FIELDS
                }
                points.append(
                    {
                        "date": date_text,
                        "score": round(float(target["score"]), 2),
                        "valuation_pct": round(float(target["valuation_pct"]) * 100.0, 2),
                        "macro_pct": round(float(target["macro_pct"]) * 100.0, 2),
                        "technical_pct": round(float(target["technical_pct"]) * 100.0, 2),
                        "overall_pct": round(float(target["overall_pct"]) * 100.0, 2),
                        "log_return": round(log_return * 100.0, 2),
                    }
                )
                continue
            if meta.get("use_detail"):
                snap = build_snapshot(panel, date, config, detail_calibration)
                values = {
                    "score": float(snap["overall"]["raw"]),
                    "valuation_pct": float(snap["dimensions"]["valuation"]["percentile"]),
                    "macro_pct": float(snap["dimensions"]["macro"]["percentile"]),
                    "technical_pct": float(snap["dimensions"]["technical"]["percentile"]),
                    "overall_pct": float(snap["overall"]["percentile"]),
                }
            else:
                snap = _proxy_snapshot(panel, date, config, gamma)
                values = {
                    "score": _clip_score(
                        float(anchor["score"])
                        + damping
                        * (float(snap["total_raw"]) - float(anchor_model["total_raw"]))
                    ),
                    "valuation_pct": _clip01(
                        float(anchor["valuation_pct"])
                    + damping
                    * (
                        float(snap["dimensions"]["valuation"]["percentile_raw"])
                        - float(anchor_model["dimensions"]["valuation"]["percentile_raw"])
                    )
                    ),
                    "macro_pct": _clip01(
                        float(anchor["macro_pct"])
                        + damping
                        * (
                            float(snap["dimensions"]["macro"]["percentile_raw"])
                            - float(anchor_model["dimensions"]["macro"]["percentile_raw"])
                        )
                    ),
                    "technical_pct": _clip01(
                        float(anchor["technical_pct"])
                        + damping
                        * (
                            float(snap["dimensions"]["technical"]["percentile_raw"])
                            - float(anchor_model["dimensions"]["technical"]["percentile_raw"])
                        )
                    ),
                    "overall_pct": _clip01(
                        float(anchor["overall_pct"])
                        + damping
                        * (
                            float(snap["overall_p_raw"])
                            - float(anchor_model["overall_p_raw"])
                        )
                    ),
                }
            points.append(_daily_history_point(date_text, values, meta, log_return))
        points = _apply_score_checkpoints(points, meta)
        method_suffix = (
            "+score-checkpoints-pchip" if meta.get("score_checkpoints") else ""
        )
        histories[code] = {
            "code": code,
            "name": str(meta.get("name", code)),
            "symbol": str(meta.get("symbol", "")),
            "method": "fixed-offset" + method_suffix,
            "calibration_date": calibration_date,
            "score_checkpoints": dict(meta.get("score_checkpoints") or {}),
            "score_interpolation": "pchip" if meta.get("score_checkpoints") else "none",
            "unit_note": "score: 0-100 points; valuation_pct/macro_pct/technical_pct/overall_pct: 0-100 percent; log_return: daily log return in percent",
            "points": points,
        }
    return histories


def prepare_model(
    config: dict[str, Any] | None = None,
    offline: bool = False,
    intraday_at: str | None = None,
) -> dict[str, Any]:
    config = config or load_config()
    raw, fetch_info = load_sources(offline=offline, config=config)
    intraday_info: dict[str, Any] | None = None
    if intraday_at:
        if offline:
            intraday_info = _intraday_unavailable(
                "离线模式不抓取分钟行情", intraday_at
            )
        else:
            intraday_info = apply_intraday_snapshot(raw, config, intraday_at)
        fetch_info["intraday"] = {
            "available": bool(intraday_info.get("available")),
            "time": intraday_at,
            "date": intraday_info.get("date"),
            "pe_estimated": bool(intraday_info.get("pe_estimated")),
        }
    panel = build_panel(raw, config.get("index_code", "931468"), str((config.get("benchmark") or {}).get("code") or "000300"))
    calibration = calibrate(panel, config)
    latest_date = panel.dropna(subset=FEATURE_COLUMNS).index[-1]
    anchor_date = pd.Timestamp(config["anchor_date"])
    latest = build_snapshot(panel, latest_date, config, calibration)
    anchor = build_snapshot(panel, anchor_date, config, calibration)
    listing = build_list(raw, config, calibration)
    market_performance = market_performance_snapshot(raw, config)
    broad_indices = market_benchmark_details(raw, config)
    return {
        "latest": latest,
        "anchor": anchor,
        "list": listing,
        "market_performance": market_performance,
        "broad_indices": broad_indices,
        "calibration": calibration,
        "fetch": fetch_info,
        "panel_start": panel.index[0].date().isoformat(),
        "panel_end": latest_date.date().isoformat(),
        "generated_at": now_cn().strftime("%Y-%m-%d %H:%M"),
        "capture_kind": (
            "intraday"
            if intraday_info and intraday_info.get("available")
            else "close"
        ),
        "intraday": intraday_info,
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
