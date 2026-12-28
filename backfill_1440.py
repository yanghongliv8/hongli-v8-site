#!/usr/bin/env python3
"""Backfill a missing 14:40 intraday snapshot after the open.

The regular 14:40 task should write this slot live.  If every live attempt
fails, the later cloud 17:00 retry workflow calls this script before building
the official close pages.  A successful historical-minute backfill writes the
14:40 slot only; the following 17:00 build renders the official pages so the
site is not regressed to intraday state.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import build  # noqa: E402
import model  # noqa: E402


def current_1440_snapshot(today: str) -> bool:
    path = ROOT / "data" / "slots" / "1440.json"
    if not path.is_file():
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return (
        payload.get("snapshot_kind") == "intraday"
        and str(payload.get("data_date", "")) == today
        and not payload.get("initialized")
    )


def main() -> int:
    now = model.now_cn()
    today = now.date().isoformat()
    if now.weekday() >= 5:
        print("[SKIP] 周末，不补 14:40 快照")
        return 0
    if current_1440_snapshot(today):
        print("[SKIP] 今日 14:40 快照已存在，无需回填")
        return 0
    print(f"[INFO] 今日 14:40 快照缺失，尝试从历史分钟线回填（当前 {now.strftime('%H:%M')}）")
    try:
        config = model.load_config()
        bundle = model.prepare_model(
            config,
            offline=False,
            intraday_at="14:40",
        )
    except Exception as exc:  # noqa: BLE001 - retry comes from later cloud slots
        print(f"[WARN] 14:40 回填取数失败：{exc}")
        return 0
    intraday = bundle.get("intraday") or {}
    if not intraday.get("available"):
        print(
            "[WARN] 14:40 分钟行情仍不可用："
            f"{intraday.get('reason', '未知原因')}"
        )
        return 0
    if str(bundle.get("list", {}).get("latest_date", "")) != today:
        print(
            "[WARN] 盘中构建的数据日期不是今天："
            f"{bundle.get('list', {}).get('latest_date', '')}"
        )
        return 0
    payload = build._write_slot_snapshot(bundle, "1440", init=False)
    print(
        "[OK] 已补写今日 14:40 快照："
        f"capture_time={payload.get('capture_time')}，"
        f"data_date={payload.get('data_date')}，"
        f"generated_at={payload.get('generated_at')}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
