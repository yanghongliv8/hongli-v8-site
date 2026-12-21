#!/usr/bin/env python3
"""Rebuild the per-index close-only daily score curves."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import model


ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "data" / "history" / "daily"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--online",
        action="store_true",
        help="重新联网抓取行情/PE 后再回算（默认用本地缓存）",
    )
    args = parser.parse_args()
    config = model.load_config()
    raw, _ = model.load_sources(offline=not args.online, config=config)
    benchmark = str((config.get("benchmark") or {}).get("code") or "000300")
    index_code = str(config.get("index_code", "931468"))
    detail_calibration = model.calibrate(
        model.build_panel(raw, index_code, benchmark), config
    )
    histories = model.build_daily_history(raw, config, detail_calibration)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    generated_at = model.now_cn().strftime("%Y-%m-%d %H:%M")
    for code, history in histories.items():
        history["generated_at"] = generated_at
        history["latest_date"] = (
            history["points"][-1]["date"] if history["points"] else ""
        )
        path = OUT_DIR / f"{code}.json"
        path.write_text(
            json.dumps(history, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        points = history["points"]
        span = (
            f"{points[0]['date']} → {points[-1]['date']}（{len(points)} 天）"
            if points
            else "无数据"
        )
        print(f"[OK] {code} {history['name']}: {span}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
