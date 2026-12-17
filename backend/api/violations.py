"""위반 조치 API (/api/violations)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.deps import get_db
from backend.models import Violation
from backend.presenters import to_violation_out
from backend.schemas import ViolationOut, ViolationUpdate

router = APIRouter(prefix="/api/violations", tags=["violations"])


@router.patch("/{violation_id}", response_model=ViolationOut)
def update_violation(
    violation_id: int,
    payload: ViolationUpdate,
    db: Session = Depends(get_db),
) -> ViolationOut:
    """현장 조치 완료 플래그와 운영자 메모를 수정한다 (습관화 이력 관리)."""
    violation = db.get(Violation, violation_id)
    if violation is None:
        raise HTTPException(status_code=404, detail="위반 기록을 찾을 수 없습니다.")

    if payload.resolved is not None:
        violation.resolved = payload.resolved
    if payload.memo is not None:
        violation.memo = payload.memo.strip() or None
    db.commit()
    db.refresh(violation)
    return to_violation_out(violation)
