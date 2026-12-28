#!/usr/bin/env python3
"""Fast local update for the 14:40 and 17:00 snapshots.

This script is meant to run on the laptop:
1. Build the selected snapshot locally (same model as build.py).
2. Upload the generated site/ directory, slot snapshot and model snapshot.
3. Dispatch the deploy-only GitHub Actions workflow that publishes site/.
4. Wait for the deployment and verify the new timestamp is visible.

The GitHub token stays in the local secrets directory and is never printed.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import publish_github as gh


ROOT = Path(__file__).resolve().parent
BUILD_SCRIPT = ROOT / "build.py"
SITE_DIR = ROOT / "site"
SNAPSHOT_FILE = ROOT / "data" / "snapshot.json"
LOG_DIR = ROOT / "logs"
LOG_FILE = LOG_DIR / "local-update.log"
DEPLOY_WORKFLOW_PATH = ".github/workflows/deploy-pages.yml"
UPDATE_WORKFLOW_PATH = ".github/workflows/update-dashboard.yml"
CN_TZ = timezone(timedelta(hours=8))
SLOT_TIMES = {"1440": "14:40", "1700": "17:00"}
SLOT_KINDS = {"1440": "intraday", "1700": "close"}


def now_cn() -> datetime:
    return datetime.now(CN_TZ)


def log(message: str) -> None:
    stamp = now_cn().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {message}"
    print(line, flush=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def run_local_build(
    slot: str, force: bool = False
) -> tuple[float, dict[str, Any] | None, bool]:
    slot_file = ROOT / "data" / "slots" / f"{slot}.json"
    started = time.monotonic()
    log(f"开始本地构建 --slot {slot}")
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    command = [sys.executable, str(BUILD_SCRIPT), "--slot", slot]
    if force:
        command.append("--force")
    proc = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=480,
        env=env,
    )
    elapsed = time.monotonic() - started
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    for line in output.splitlines():
        log(f"  build | {line}")
    if proc.returncode != 0:
        raise RuntimeError(f"build.py 失败（exit {proc.returncode}）")
    if "[SKIP]" in output and "未写入" in output:
        if slot == "1700":
            log("官方收盘数据尚未发布或 17:00 快照已存在，本次不写入")
            return elapsed, None, True
        raise RuntimeError("本地构建未写入 14:40 快照（非交易日或分钟行情不可用）")
    if not slot_file.is_file():
        raise RuntimeError(f"没有生成 {slot} 快照文件")
    payload = json.loads(slot_file.read_text(encoding="utf-8"))
    expected_kind = SLOT_KINDS[slot]
    if payload.get("snapshot_kind") != expected_kind:
        raise RuntimeError(
            f"{slot} 快照类型异常：{payload.get('snapshot_kind')!r}，应为 {expected_kind}"
        )
    if payload.get("data_date") != now_cn().date().isoformat():
        raise RuntimeError(
            f"{slot} 数据日期不是今天：{payload.get('data_date')!r}"
        )
    log(
        f"本地构建完成：{elapsed:.1f} 秒；{slot} 快照 generated_at="
        f"{payload.get('generated_at')}，capture_time={payload.get('capture_time')}"
    )
    return elapsed, payload, False


def sync_remote_slots(token: str) -> None:
    """Make the local compare page use the latest remote 17:00 close slot."""
    client = gh.GitHubClient(token)
    repo_path = f"/repos/{gh.OWNER}/{gh.REPO}"
    for slot in ("1440", "1700"):
        try:
            content = client.request(
                "GET",
                f"{repo_path}/contents/data/slots/{slot}.json?ref={gh.BRANCH}",
            )
        except RuntimeError as exc:
            if "404" in str(exc):
                log(f"远端没有 {slot} 快照，保留本地文件")
                continue
            raise
        target = ROOT / "data" / "slots" / f"{slot}.json"
        target.write_bytes(base64.b64decode(content["content"]))
        log(f"已同步远端 {slot} 快照到本地")


def sync_remote_daily_history(token: str, remote_close_date: str = "") -> None:
    """Pull the latest per-index close series before appending today's point."""
    local_dir = ROOT / "data" / "history" / "daily"
    local_files = sorted(local_dir.glob("*.json")) if local_dir.is_dir() else []
    if remote_close_date and len(local_files) == 9:
        try:
            latest_dates = []
            for path in local_files:
                payload = json.loads(path.read_text(encoding="utf-8"))
                points = payload.get("points", [])
                latest_dates.append(str(points[-1]["date"]) if points else "")
            if latest_dates and min(latest_dates) >= remote_close_date:
                log(
                    f"本地每日曲线已包含 {remote_close_date}，跳过远端历史同步"
                )
                return
        except (OSError, json.JSONDecodeError, KeyError, IndexError):
            pass
    client = gh.GitHubClient(token)
    repo_path = f"/repos/{gh.OWNER}/{gh.REPO}"
    try:
        items = client.request(
            "GET", f"{repo_path}/contents/data/history/daily?ref={gh.BRANCH}"
        )
    except RuntimeError as exc:
        if "404" in str(exc):
            log("远端还没有每日曲线目录，保留本地历史文件")
            return
        raise
    if not isinstance(items, list):
        return
    target_dir = local_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for item in items:
        if item.get("type") != "file" or not str(item.get("name", "")).endswith(".json"):
            continue
        content = None
        last_error: RuntimeError | None = None
        for attempt in range(3):
            try:
                content = client.request(
                    "GET", f"{repo_path}/contents/{item['path']}?ref={gh.BRANCH}"
                )
                break
            except RuntimeError as exc:
                last_error = exc
                if "返回非 JSON" not in str(exc):
                    raise
                log(
                    f"同步远端曲线 {item['name']} 响应异常，"
                    f"第 {attempt + 1} 次重试"
                )
                time.sleep(2)
        if content is None:
            raise last_error or RuntimeError(
                f"同步远端曲线失败：{item.get('name', '?')}"
            )
        (target_dir / item["name"]).write_bytes(base64.b64decode(content["content"]))
        count += 1
    log(f"已同步远端每日曲线 {count} 个文件到本地")


def collect_files(slot: str) -> list[tuple[str, bytes]]:
    if not (SITE_DIR / "index.html").is_file():
        raise RuntimeError("site/index.html 不存在，无法发布")
    slot_file = ROOT / "data" / "slots" / f"{slot}.json"
    files: list[tuple[str, bytes]] = []
    for path in sorted(p for p in SITE_DIR.rglob("*") if p.is_file()):
        rel = path.relative_to(SITE_DIR).as_posix()
        files.append((f"site/{rel}", path.read_bytes()))
    for path, remote in (
        (slot_file, f"data/slots/{slot}.json"),
        (SNAPSHOT_FILE, "data/snapshot.json"),
    ):
        if not path.is_file():
            raise RuntimeError(f"缺少待上传文件：{path}")
        files.append((remote, path.read_bytes()))
    history_root = ROOT / "data" / "history"
    if history_root.is_dir():
        for path in sorted(history_root.rglob("*.json")):
            files.append((path.relative_to(ROOT).as_posix(), path.read_bytes()))
    return files


def upload_files(
    token: str, files: list[tuple[str, bytes]], slot: str
) -> tuple[str, list[str], int]:
    client = gh.GitHubClient(token)
    repo_path = f"/repos/{gh.OWNER}/{gh.REPO}"
    last_error: Exception | None = None
    for attempt in range(1, 4):
        ref = client.request("GET", f"{repo_path}/git/ref/heads/{gh.BRANCH}")
        head_sha = ref["object"]["sha"]
        head_commit = client.request("GET", f"{repo_path}/git/commits/{head_sha}")
        base_tree_sha = head_commit["tree"]["sha"]
        remote_tree = client.request(
            "GET", f"{repo_path}/git/trees/{base_tree_sha}?recursive=1"
        )
        remote_sha = {
            item["path"]: item.get("sha", "")
            for item in remote_tree.get("tree", [])
            if item.get("type") == "blob"
        }
        pending: list[tuple[str, bytes]] = []
        for remote_path, content in files:
            local_sha = gh._git_blob_sha(content)
            if remote_sha.get(remote_path) == local_sha:
                continue
            pending.append((remote_path, content))
        changed = [remote_path for remote_path, _ in pending]

        def make_entry(item: tuple[str, bytes]) -> dict[str, Any]:
            remote_path, content = item
            blob = client.request(
                "POST",
                f"{repo_path}/git/blobs",
                {
                    "content": base64.b64encode(content).decode("ascii"),
                    "encoding": "base64",
                },
            )
            return {
                "path": remote_path,
                "mode": "100644",
                "type": "blob",
                "sha": blob["sha"],
            }

        with ThreadPoolExecutor(max_workers=6) as executor:
            entries = list(executor.map(make_entry, pending))
        if not entries:
            log("GitHub 仓库已是最新，没有需要上传的文件")
            return head_sha, changed, 0
        message = f"本地快速更新 {slot} {now_cn().strftime('%Y-%m-%d %H:%M')}"
        tree = client.request(
            "POST",
            f"{repo_path}/git/trees",
            {"base_tree": base_tree_sha, "tree": entries},
        )
        commit = client.request(
            "POST",
            f"{repo_path}/git/commits",
            {"message": message, "tree": tree["sha"], "parents": [head_sha]},
        )
        try:
            client.request(
                "PATCH",
                f"{repo_path}/git/refs/heads/{gh.BRANCH}",
                {"sha": commit["sha"], "force": False},
            )
            return commit["sha"], changed, attempt - 1
        except RuntimeError as exc:
            last_error = exc
            log(f"第 {attempt} 次提交遇到并发更新，准备重试：{str(exc)[:180]}")
            time.sleep(2)
    raise RuntimeError(f"GitHub 提交连续失败：{last_error}")


def find_workflow_id(
    client: gh.GitHubClient, workflow_path: str = DEPLOY_WORKFLOW_PATH
) -> int:
    repo_path = f"/repos/{gh.OWNER}/{gh.REPO}"
    workflows = client.request("GET", f"{repo_path}/actions/workflows")
    for item in workflows.get("workflows", []):
        if item.get("path") == workflow_path:
            return int(item["id"])
    raise RuntimeError(f"找不到工作流：{workflow_path}")


def dispatch_cloud_intraday_fallback() -> None:
    """Ask GitHub Actions to rebuild 14:40 from its own network path."""
    token = gh.load_token()
    client = gh.GitHubClient(token)
    repo_path = f"/repos/{gh.OWNER}/{gh.REPO}"
    workflow_id = find_workflow_id(client, UPDATE_WORKFLOW_PATH)
    client.request(
        "POST",
        f"{repo_path}/actions/workflows/{workflow_id}/dispatches",
        {
            "ref": gh.BRANCH,
            "inputs": {"slot": "1440", "initialize": False},
        },
    )


def dispatch_and_wait_deploy(
    token: str, timeout_seconds: float = 300.0
) -> tuple[int, float]:
    client = gh.GitHubClient(token)
    repo_path = f"/repos/{gh.OWNER}/{gh.REPO}"
    workflow_id = find_workflow_id(client)
    runs = client.request(
        "GET",
        f"{repo_path}/actions/workflows/{workflow_id}/runs"
        "?event=workflow_dispatch&per_page=5",
    )
    before = max(
        (int(item["id"]) for item in runs.get("workflow_runs", [])), default=0
    )
    started = time.monotonic()
    client.request(
        "POST",
        f"{repo_path}/actions/workflows/{workflow_id}/dispatches",
        {"ref": gh.BRANCH},
    )
    run_id: int | None = None
    deadline = started + timeout_seconds
    while time.monotonic() < deadline:
        time.sleep(2)
        runs = client.request(
            "GET",
            f"{repo_path}/actions/workflows/{workflow_id}/runs"
            "?event=workflow_dispatch&per_page=5",
        )
        candidates = [
            item
            for item in runs.get("workflow_runs", [])
            if int(item["id"]) > before
        ]
        if candidates:
            run_id = int(max(candidates, key=lambda item: int(item["id"]))["id"])
            break
    if run_id is None:
        raise RuntimeError("发布工作流没有在等待时间内创建运行")
    log(f"已触发发布工作流，run_id={run_id}")
    while time.monotonic() < deadline:
        run = client.request("GET", f"{repo_path}/actions/runs/{run_id}")
        status = run.get("status")
        if status == "completed":
            elapsed = time.monotonic() - started
            if run.get("conclusion") != "success":
                raise RuntimeError(
                    f"发布工作流失败：conclusion={run.get('conclusion')} "
                    f"run={run.get('html_url')}"
                )
            log(f"发布工作流完成：{elapsed:.1f} 秒")
            return run_id, elapsed
        time.sleep(3)
    raise RuntimeError(f"等待发布工作流超时（run_id={run_id}）")


def wait_until_visible(marker: str, timeout_seconds: float = 120.0) -> float:
    started = time.monotonic()
    deadline = started + timeout_seconds
    while time.monotonic() < deadline:
        proc = gh._run_curl(
            [
                "-L",
                "-A",
                "Mozilla/5.0",
                f"{gh.PAGES_URL}compare.html?local={int(time.time())}",
            ],
            timeout=30,
        )
        if marker and marker in (proc.stdout or ""):
            elapsed = time.monotonic() - started
            log(f"公开页面已显示本次更新时间：{elapsed:.1f} 秒")
            return elapsed
        time.sleep(5)
    raise RuntimeError("发布成功，但公开页面在等待时间内尚未显示本次更新时间")


def main() -> int:
    parser = argparse.ArgumentParser(description="本地快速更新红利V6看板快照")
    parser.add_argument(
        "--slot",
        choices=tuple(SLOT_TIMES),
        default="1440",
        help="要计算发布的快照时段（默认 1440）",
    )
    parser.add_argument(
        "--skip-weekend",
        action="store_true",
        help="周末直接跳过（计划任务使用）",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="强制重写已存在的当天 14:40 / 17:00 快照（回填时使用）",
    )
    parser.add_argument(
        "--no-cloud-fallback",
        action="store_true",
        help="14:40 本机失败时不自动请求云端补跑（手动调试用）",
    )
    args = parser.parse_args()
    slot = args.slot
    started = time.monotonic()
    if args.skip_weekend and now_cn().weekday() >= 5:
        log(f"周末休市，跳过本地 {slot} 更新")
        return 0
    try:
        token = gh.load_token()
        sync_remote_slots(token)
        slot_file = ROOT / "data" / "slots" / f"{slot}.json"
        today = now_cn().date().isoformat()
        if slot_file.is_file() and not args.force:
            current = json.loads(slot_file.read_text(encoding="utf-8"))
            if (
                current.get("snapshot_kind") == SLOT_KINDS[slot]
                and current.get("data_date") == today
                and not current.get("initialized")
            ):
                label = "收盘快照" if slot == "1700" else "盘中快照"
                log(f"远端 {SLOT_TIMES[slot]} {label}已是今天的数据，本次无需重跑")
                return 0
        remote_close_date = ""
        close_file = ROOT / "data" / "slots" / "1700.json"
        if close_file.is_file():
            close_payload = json.loads(close_file.read_text(encoding="utf-8"))
            if close_payload.get("snapshot_kind") == "close":
                remote_close_date = str(close_payload.get("data_date", ""))
        sync_remote_daily_history(token, remote_close_date)
        build_seconds, payload, skipped = run_local_build(slot, force=args.force)
        if skipped:
            if slot == "1700":
                log("17:00 官方收盘数据尚未发布，等待后续重试")
                return 0
            raise RuntimeError("14:40 分钟快照未写入")
        if payload is None:
            raise RuntimeError(f"{slot} 构建没有返回快照数据")
        generated_at = str(payload.get("generated_at", ""))
        marker = generated_at

        upload_started = time.monotonic()
        files = collect_files(slot)
        commit, changed, retries = upload_files(token, files, slot)
        upload_seconds = time.monotonic() - upload_started
        log(
            f"上传完成：{upload_seconds:.1f} 秒，{len(changed)} 个文件有变化，"
            f"提交={commit[:10]}，提交重试={retries}"
        )

        deploy_seconds = 0.0
        try:
            deploy_run_id, deploy_seconds = dispatch_and_wait_deploy(token)
        except RuntimeError as exc:
            if "发布工作流失败" not in str(exc):
                raise
            log("发布工作流失败，10 秒后重试一次")
            time.sleep(10)
            deploy_run_id, deploy_seconds = dispatch_and_wait_deploy(token)
            deploy_seconds += 10
        visible_seconds = wait_until_visible(marker)

        total = time.monotonic() - started
        log(
            f"[OK] 本地快速更新 {slot} 完成：总 {total:.1f} 秒 = 构建 {build_seconds:.1f} + "
            f"上传 {upload_seconds:.1f} + 部署 {deploy_seconds:.1f} + "
            f"页面可见 {visible_seconds:.1f}；run_id={deploy_run_id}；"
            f"公开页面：{gh.PAGES_URL}compare.html"
        )
        return 0
    except Exception as exc:  # noqa: BLE001 - logged for scheduled runs
        total = time.monotonic() - started
        log(f"[ERROR] 本地快速更新失败（{total:.1f} 秒）：{exc}")
        if (
            slot == "1440"
            and not args.no_cloud_fallback
            and "14:41" <= now_cn().strftime("%H:%M") <= "15:35"
        ):
            marker = LOG_DIR / f"cloud-fallback-{now_cn().date().isoformat()}-1440.json"
            if marker.is_file():
                log("今天已经自动请求过云端 14:40 兜底，本次不重复请求")
            else:
                try:
                    dispatch_cloud_intraday_fallback()
                    marker.write_text(
                        json.dumps(
                            {
                                "slot": "1440",
                                "requested_at": now_cn().isoformat(),
                                "error": str(exc),
                            },
                            ensure_ascii=False,
                        ),
                        encoding="utf-8",
                    )
                    log(
                        "已自动请求云端 14:40 兜底（GitHub Actions）；"
                        "云端会用历史分钟线取 14:40 价格，完成后自动发布"
                    )
                except Exception as fallback_exc:  # noqa: BLE001
                    log(f"自动请求云端 14:40 兜底失败：{fallback_exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
