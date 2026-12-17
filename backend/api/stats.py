"""통계 API (/api/stats)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from backend.deps import get_db
from backend.models import Detection, Inspection, Violation, Zone
from backend.schemas import (
    ClassStat,
    DateStat,
    TypeStat,
    ViolationStatsResponse,
    ZoneStat,
)
from core.types import ViolationType

router = APIRouter(prefix="/api/stats", tags=["stats"])

MAX_DAYS = 366


def _to_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value[:10])
    return None


@router.get("/violations", response_model=ViolationStatsResponse)
def violation_stats(
    start_date: date | None = Query(None, alias="from", description="조회 시작일 (포함)"),
    end_date: date | None = Query(None, alias="to", description="조회 종료일 (포함)"),
    camera_id: int | None = None,
    db: Session = Depends(get_db),
) -> ViolationStatsResponse:
    """구역별/객체별/일자별 누적 위반 통계 집계.

    `total_violations`, `by_zone`, `by_class`는 BOUNDARY(경고)를 제외한 명백한 위반만 집계한다.
    """
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="from은 to보다 늦을 수 없습니다.")

    filters = []
    if camera_id is not None:
        filters.append(Inspection.camera_id == camera_id)
    if start_date is not None:
        filters.append(Inspection.inspected_at >= datetime.combine(start_date, time.min))
    if end_date is not None:
        filters.append(Inspection.inspected_at < datetime.combine(end_date + timedelta(days=1), time.min))

    total_inspections = db.scalar(select(func.count(Inspection.id)).where(*filters)) or 0
    violating_inspections = (
        db.scalar(select(func.count(Inspection.id)).where(Inspection.violation_count > 0, *filters)) or 0
    )

    strict = Violation.violation_type != ViolationType.BOUNDARY.value
    joined = select(Violation).join(Inspection, Violation.inspection_id == Inspection.id).where(*filters)
    total_violations = db.scalar(select(func.count()).select_from(joined.where(strict).subquery())) or 0
    total_boundary = (
        db.scalar(
            select(func.count())
            .select_from(joined.where(Violation.violation_type == ViolationType.BOUNDARY.value).subquery())
        )
        or 0
    )

    by_zone_rows = db.execute(
        select(Zone.id, Zone.name, Zone.zone_type, func.count(Violation.id))
        .join(Violation, Violation.zone_id == Zone.id)
        .join(Inspection, Violation.inspection_id == Inspection.id)
        .where(strict, *filters)
        .group_by(Zone.id, Zone.name, Zone.zone_type)
        .order_by(func.count(Violation.id).desc(), Zone.id)
    ).all()
    by_class_rows = db.execute(
        select(Detection.class_name, func.count(Violation.id))
        .join(Violation, Violation.detection_id == Detection.id)
        .join(Inspection, Violation.inspection_id == Inspection.id)
        .where(strict, *filters)
        .group_by(Detection.class_name)
        .order_by(func.count(Violation.id).desc(), Detection.class_name)
    ).all()
    by_type_rows = db.execute(
        select(Violation.violation_type, func.count(Violation.id))
        .join(Inspection, Violation.inspection_id == Inspection.id)
        .where(*filters)
        .group_by(Violation.violation_type)
        .order_by(func.count(Violation.id).desc())
    ).all()

    day = func.date(Inspection.inspected_at)
    daily_rows = db.execute(
        select(
            day.label("day"),
            func.count(Inspection.id),
            func.coalesce(func.sum(case((Inspection.violation_count > 0, 1), else_=0)), 0),
            func.coalesce(func.sum(Inspection.violation_count), 0),
        )
        .where(*filters)
        .group_by(day)
        .order_by(day)
    ).all()
    daily: dict[date, tuple[int, int, int]] = {}
    for row in daily_rows:
        parsed = _to_date(row[0])
        if parsed is not None:
            daily[parsed] = (int(row[1]), int(row[2]), int(row[3]))

    by_date: list[DateStat] = []
    if daily:
        first = start_date or min(daily)
        last = end_date or max(daily)
        span = min((last - first).days, MAX_DAYS - 1)
        for offset in range(span + 1):
            current = first + timedelta(days=offset)
            inspections, violating, violations = daily.get(current, (0, 0, 0))
            by_date.append(
                DateStat(
                    date=current,
                    inspections=inspections,
                    violating_inspections=violating,
                    violations=violations,
                )
            )

    return ViolationStatsResponse(
        start_date=start_date,
        end_date=end_date,
        total_inspections=total_inspections,
        violating_inspections=violating_inspections,
        total_violations=total_violations,
        total_boundary=total_boundary,
        violation_rate=round(violating_inspections / total_inspections, 4) if total_inspections else 0.0,
        by_zone=[
            ZoneStat(zone_id=row[0], zone_name=row[1], zone_type=row[2], count=row[3]) for row in by_zone_rows
        ],
        by_class=[ClassStat(class_name=row[0], count=row[1]) for row in by_class_rows],
        by_type=[TypeStat(violation_type=row[0], count=row[1]) for row in by_type_rows],
        by_date=by_date,
    )
