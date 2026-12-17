"""저장소 유지보수: 보관 기간이 지난 이미지 정리.

DB 이력(inspections / detections / violations 행)은 통계의 원천이므로 삭제하지 않고,
용량이 큰 이미지 파일만 삭제한다. 이미지 경로가 사라진 이력은 API에서 404를 반환한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.models import Inspection

VIOLATION_STATUS = "VIOLATION"


@dataclass(frozen=True)
class RetentionPolicy:
    """이미지 보관 정책 (일 단위)."""

    raw_days: int = 7  # 원본 프레임
    result_days: int = 30  # 정상·경계 점검의 오버레이 결과
    violation_result_days: int = 180  # 위반 점검의 오버레이 결과

    def __post_init__(self) -> None:
        if min(self.raw_days, self.result_days, self.violation_result_days) < 1:
            raise ValueError("보관 기간은 1일 이상이어야 합니다.")


@dataclass
class PruneReport:
    """정리 결과 요약."""

    inspected: int = 0
    raw_deleted: int = 0
    result_deleted: int = 0
    bytes_freed: int = 0
    already_missing: int = 0
    errors: list[str] = field(default_factory=list)


def _resolve(settings: Settings, relative: str) -> Path | None:
    """상대 경로를 저장소 내부 경로로 변환한다. 저장소 밖이면 None."""
    path = (settings.storage_dir / relative).resolve()
    return path if path.is_relative_to(settings.storage_dir) else None


def _remove(path: Path | None, relative: str, report: PruneReport, dry_run: bool) -> str:
    """파일을 삭제한다. 반환값: 'deleted' | 'missing' | 'error'."""
    if path is None:
        report.errors.append(f"저장소 밖 경로: {relative}")
        return "error"
    if not path.is_file():
        report.already_missing += 1
        return "missing"
    size = path.stat().st_size
    if not dry_run:
        try:
            path.unlink()
        except OSError as exc:
            report.errors.append(f"{relative}: {exc}")
            return "error"
    report.bytes_freed += size
    return "deleted"


def _remove_empty_dirs(settings: Settings) -> None:
    inspections_dir = settings.storage_dir / "inspections"
    if not inspections_dir.is_dir():
        return
    for day_dir in inspections_dir.iterdir():
        if day_dir.is_dir() and not any(day_dir.iterdir()):
            day_dir.rmdir()


def prune_images(
    db: Session,
    settings: Settings,
    policy: RetentionPolicy | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
) -> PruneReport:
    """보관 기간이 지난 원본·결과 이미지를 삭제한다.

    Args:
        now: 기준 시각 (테스트용).
        dry_run: 실제 삭제 없이 대상만 계산한다.
    """
    policy = policy or RetentionPolicy()
    now = now or datetime.now()
    raw_cutoff = now - timedelta(days=policy.raw_days)
    result_cutoff = now - timedelta(days=policy.result_days)
    violation_cutoff = now - timedelta(days=policy.violation_result_days)

    report = PruneReport()
    # 원본·결과 중 더 늦은 보관 기준보다 오래된 이력을 검사한다
    # (예: 원본 7일, 결과 30일이면 7~30일 지난 이력도 원본 삭제 대상이다).
    newest_cutoff = max(raw_cutoff, result_cutoff)
    inspections = db.scalars(
        select(Inspection).where(Inspection.inspected_at < newest_cutoff).order_by(Inspection.id)
    ).all()

    changed = False
    for inspection in inspections:
        report.inspected += 1

        if inspection.raw_image_path and inspection.inspected_at < raw_cutoff:
            relative = inspection.raw_image_path
            outcome = _remove(_resolve(settings, relative), relative, report, dry_run)
            if outcome == "deleted":
                report.raw_deleted += 1
            if outcome != "error" and not dry_run:
                inspection.raw_image_path = None  # 파일이 없어도 경로 정보는 정리한다
                changed = True

        cutoff = violation_cutoff if inspection.overall_status == VIOLATION_STATUS else result_cutoff
        if inspection.result_image_path and inspection.inspected_at < cutoff:
            relative = inspection.result_image_path
            if _remove(_resolve(settings, relative), relative, report, dry_run) == "deleted":
                report.result_deleted += 1

    if not dry_run:
        if changed:
            db.commit()
        _remove_empty_dirs(settings)
    return report
