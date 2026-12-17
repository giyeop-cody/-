#!/usr/bin/env python3
"""배포 상태 점검 (모니터링 연동용).

종료 코드: 0 = 정상, 1 = 경고, 2 = 심각

사용:
    python scripts/healthcheck.py
    python scripts/healthcheck.py --api-url http://127.0.0.1:8000 --storage-dir /opt/safety-zone-inspector/storage

Zabbix/Nagios 등의 HTTP·스크립트 체크에 그대로 연결할 수 있다.
"""

from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

import requests

OK, WARNING, CRITICAL = 0, 1, 2
LEVEL_NAME = {OK: "OK", WARNING: "WARN", CRITICAL: "CRIT"}


class Reporter:
    def __init__(self) -> None:
        self.level = OK
        self.lines: list[str] = []

    def add(self, level: int, message: str) -> None:
        self.level = max(self.level, level)
        self.lines.append(f"[{LEVEL_NAME[level]}] {message}")


def _check_api(reporter: Reporter, api_url: str, timeout: float) -> list[dict] | None:
    try:
        health = requests.get(f"{api_url}/api/health", timeout=timeout).json()
        cameras = requests.get(f"{api_url}/api/cameras", timeout=timeout).json()
    except (requests.RequestException, ValueError) as exc:
        reporter.add(CRITICAL, f"API 응답 없음 ({api_url}): {exc}")
        return None

    if health.get("status") == "ok":
        reporter.add(OK, "API 정상")
    else:
        reporter.add(CRITICAL, f"API 상태 이상: {health}")
    if not health.get("model_loaded"):
        reporter.add(WARNING, "탐지 모델이 아직 로드되지 않았습니다 (첫 점검 시 로드됩니다).")
    return cameras


def _check_cameras(reporter: Reporter, cameras: list[dict], max_age_sec: int) -> None:
    now = datetime.now()
    for camera in cameras:
        name = f"카메라 {camera['id']} ({camera['name']})"
        if camera["source_type"] == "UPLOAD" or camera["status"] == "INACTIVE":
            continue
        if camera["status"] == "OFFLINE":
            reporter.add(CRITICAL, f"{name}: OFFLINE — 스트림 연결 실패가 계속되고 있습니다.")
            continue
        last = camera.get("last_inspected_at")
        if not last:
            reporter.add(WARNING, f"{name}: 아직 점검 이력이 없습니다.")
            continue
        age = (now - datetime.fromisoformat(last)).total_seconds()
        threshold = max(max_age_sec, camera["poll_interval_sec"] * 3)
        if age > threshold:
            reporter.add(CRITICAL, f"{name}: 최근 점검이 {age:.0f}초 전입니다 (허용 {threshold}초).")
        else:
            reporter.add(OK, f"{name}: {camera['status']}, 최근 점검 {age:.0f}초 전")


def _check_buffer(reporter: Reporter, buffer_path: Path | None) -> None:
    if buffer_path is None or not buffer_path.is_file():
        return
    try:
        with closing(sqlite3.connect(buffer_path)) as connection:
            pending = connection.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
    except sqlite3.Error as exc:
        reporter.add(WARNING, f"엣지 버퍼를 읽을 수 없습니다 ({buffer_path}): {exc}")
        return
    if pending == 0:
        reporter.add(OK, "엣지 버퍼 비어 있음")
    elif pending < 100:
        reporter.add(WARNING, f"엣지 버퍼에 전송 대기 {pending}건이 쌓여 있습니다 (백엔드 연결 확인).")
    else:
        reporter.add(CRITICAL, f"엣지 버퍼에 전송 대기 {pending}건이 쌓여 있습니다.")


def _check_disk(reporter: Reporter, storage_dir: Path | None, warn_pct: float, crit_pct: float) -> None:
    if storage_dir is None or not storage_dir.exists():
        return
    usage = shutil.disk_usage(storage_dir)
    pct = usage.used / usage.total * 100
    free_gb = usage.free / 1024**3
    if pct >= crit_pct:
        reporter.add(CRITICAL, f"저장소 디스크 사용률 {pct:.1f}% (여유 {free_gb:.1f} GB)")
    elif pct >= warn_pct:
        reporter.add(WARNING, f"저장소 디스크 사용률 {pct:.1f}% (여유 {free_gb:.1f} GB)")
    else:
        reporter.add(OK, f"저장소 디스크 사용률 {pct:.1f}% (여유 {free_gb:.1f} GB)")


def main() -> int:
    parser = argparse.ArgumentParser(description="배포 상태 점검")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--max-age", type=int, default=300, help="최근 점검 허용 경과 시간(초)")
    parser.add_argument("--buffer-path", type=Path, help="엣지 버퍼 DB 경로 (예: storage/edge_queue.db)")
    parser.add_argument("--storage-dir", type=Path, help="저장소 루트 (디스크 사용률 점검)")
    parser.add_argument("--disk-warn", type=float, default=80.0)
    parser.add_argument("--disk-crit", type=float, default=90.0)
    args = parser.parse_args()

    reporter = Reporter()
    cameras = _check_api(reporter, args.api_url.rstrip("/"), args.timeout)
    if cameras is not None:
        _check_cameras(reporter, cameras, args.max_age)
    _check_buffer(reporter, args.buffer_path)
    _check_disk(reporter, args.storage_dir, args.disk_warn, args.disk_crit)

    print("\n".join(reporter.lines))
    return reporter.level


if __name__ == "__main__":
    sys.exit(main())
