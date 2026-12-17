#!/usr/bin/env python3
"""저장소 백업.

- SQLite DB: 온라인 백업 (서비스 중단 없이 일관된 스냅샷)
- 이미지: --images 옵션으로 inspections/ 폴더를 tar.gz 아카이브 (용량 주의)
- --keep N: 최근 N개 백업만 유지

사용:
    python scripts/backup_storage.py --dest /backup/safety-zone --keep 14
    python scripts/backup_storage.py --dest /backup/safety-zone --images

PostgreSQL을 사용하는 경우 DB 백업은 pg_dump 등 DBMS 도구를 사용하세요.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import tarfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402


def _sqlite_path(database_url: str) -> Path | None:
    if not database_url.startswith("sqlite:///"):
        return None
    return Path(database_url.removeprefix("sqlite:///"))


def _backup_sqlite(source: Path, destination: Path) -> None:
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(destination)) as dst:
        src.backup(dst)


def _archive_images(storage_dir: Path, destination: Path) -> int:
    inspections = storage_dir / "inspections"
    count = 0
    with tarfile.open(destination, "w:gz", compresslevel=1) as archive:
        if inspections.is_dir():
            for path in sorted(inspections.rglob("*")):
                if path.is_file():
                    archive.add(path, arcname=str(path.relative_to(storage_dir)))
                    count += 1
    return count


def _prune_old_backups(dest: Path, prefix: str, keep: int) -> int:
    files = sorted(dest.glob(f"{prefix}-*.sqlite3")) + sorted(dest.glob(f"{prefix}-*.tar.gz"))
    removed = 0
    for path in files[:-keep] if keep > 0 else files:
        path.unlink()
        removed += 1
    return removed


def main() -> int:
    parser = argparse.ArgumentParser(description="저장소 백업")
    parser.add_argument("--dest", type=Path, required=True, help="백업 저장 디렉터리")
    parser.add_argument("--keep", type=int, default=14, help="보관할 백업 개수")
    parser.add_argument("--images", action="store_true", help="결과·원본 이미지도 아카이브")
    args = parser.parse_args()

    settings = Settings.from_env()
    args.dest.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    status = 0

    database_path = _sqlite_path(settings.database_url)
    if database_path is None:
        print("[건너뜀] SQLite가 아니어서 DB 백업을 생략합니다. DBMS의 백업 도구(pg_dump 등)를 사용하세요.")
        status = 1
    elif not database_path.is_file():
        print(f"[오류] DB 파일을 찾을 수 없습니다: {database_path}")
        return 2
    else:
        destination = args.dest / f"db-{stamp}.sqlite3"
        _backup_sqlite(database_path, destination)
        print(f"[DB] {destination} ({destination.stat().st_size / 1024 / 1024:.1f} MB)")

    if args.images:
        destination = args.dest / f"images-{stamp}.tar.gz"
        count = _archive_images(settings.storage_dir, destination)
        print(f"[이미지] {destination} ({count}개 파일, {destination.stat().st_size / 1024 / 1024:.1f} MB)")

    for prefix in ("db", "images"):
        removed = _prune_old_backups(args.dest, prefix, args.keep)
        if removed:
            print(f"[정리] {prefix} 백업 {removed}개 삭제 (최근 {args.keep}개 유지)")
    return status


if __name__ == "__main__":
    sys.exit(main())
