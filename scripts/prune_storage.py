#!/usr/bin/env python3
"""보관 기간이 지난 이미지를 정리한다 (DB 이력은 유지).

사용:
    python scripts/prune_storage.py --dry-run
    python scripts/prune_storage.py --raw-days 7 --result-days 30 --violation-days 180

자동 실행은 deploy/systemd/safety-zone-prune.timer (매일 03:30) 참고.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.database import make_engine, make_session_factory  # noqa: E402
from backend.services.maintenance import RetentionPolicy, prune_images  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="저장소 이미지 보관 정책 적용")
    parser.add_argument("--raw-days", type=int, default=7, help="원본 이미지 보관 기간(일)")
    parser.add_argument("--result-days", type=int, default=30, help="정상·경계 결과 이미지 보관 기간(일)")
    parser.add_argument("--violation-days", type=int, default=180, help="위반 결과 이미지 보관 기간(일)")
    parser.add_argument("--dry-run", action="store_true", help="실제 삭제 없이 대상만 출력")
    args = parser.parse_args()

    try:
        policy = RetentionPolicy(
            raw_days=args.raw_days,
            result_days=args.result_days,
            violation_result_days=args.violation_days,
        )
    except ValueError as exc:
        print(f"잘못된 보관 정책: {exc}")
        return 2

    settings = Settings.from_env()
    engine = make_engine(settings.database_url)
    session_factory = make_session_factory(engine)

    with session_factory() as db:
        report = prune_images(db, settings, policy, dry_run=args.dry_run)

    mode = "[DRY-RUN] " if args.dry_run else ""
    print(f"{mode}검사한 이력 {report.inspected}건")
    print(f"{mode}원본 삭제 {report.raw_deleted}건 · 결과 삭제 {report.result_deleted}건")
    print(f"{mode}확보 용량 {report.bytes_freed / 1024 / 1024:.1f} MB")
    if report.already_missing:
        print(f"{mode}파일이 이미 없던 항목 {report.already_missing}건")
    for error in report.errors:
        print(f"[오류] {error}")
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
