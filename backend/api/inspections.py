"""점검 API (/api/inspections)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from backend.config import Settings
from backend.deps import get_db, get_pipeline, get_settings
from backend.models import Camera, Inspection, Violation
from backend.presenters import to_inspection_result, to_inspection_summary
from backend.schemas import (
    InspectionEdgePayload,
    InspectionResponse,
    InspectionResultResponse,
    Status,
    TriggerType,
)
from backend.services.inspection_service import (
    InvalidPayloadError,
    NotFoundError,
    decode_image,
    ingest_edge_payload,
    run_inspection,
)
from core.types import ViolationType
from edge.pipeline import EdgePipeline

router = APIRouter(prefix="/api/inspections", tags=["inspections"])


def _get_inspection(db: Session, inspection_id: int) -> Inspection:
    inspection = db.scalar(
        select(Inspection)
        .options(
            joinedload(Inspection.camera),
            joinedload(Inspection.detections),
            joinedload(Inspection.violations).joinedload(Violation.zone),
            joinedload(Inspection.violations).joinedload(Violation.detection),
        )
        .where(Inspection.id == inspection_id)
    )
    if inspection is None:
        raise HTTPException(status_code=404, detail="점검 이력을 찾을 수 없습니다.")
    return inspection


@router.post("/upload", response_model=InspectionResultResponse, status_code=201)
def upload_inspection(
    file: UploadFile = File(...),
    camera_id: int = Form(...),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    pipeline: EdgePipeline = Depends(get_pipeline),
) -> InspectionResultResponse:
    """단일 이미지 업로드 및 즉시 점검 (MVP 핵심)."""
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise HTTPException(status_code=404, detail="카메라를 찾을 수 없습니다.")

    data = file.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="업로드 파일이 너무 큽니다.")
    try:
        frame = decode_image(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="유효한 이미지 파일이 아닙니다.") from exc

    try:
        inspection = run_inspection(db, settings, pipeline, camera, frame, TriggerType.MANUAL.value)
    except ValueError as exc:  # 구역 다각형 설정 오류 등
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return to_inspection_result(_get_inspection(db, inspection.id))


@router.post("/edge", response_model=InspectionResultResponse, status_code=201)
def ingest_edge(
    payload: InspectionEdgePayload,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> InspectionResultResponse:
    """엣지 수집기로부터 전송된 판정 결과 및 메타데이터 적재."""
    try:
        inspection = ingest_edge_payload(db, settings, payload)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidPayloadError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return to_inspection_result(_get_inspection(db, inspection.id))


@router.get("", response_model=list[InspectionResponse])
def list_inspections(
    response: Response,
    camera_id: int | None = None,
    status: Status | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    trigger_type: TriggerType | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> list[InspectionResponse]:
    """필터 조건 기반 점검 이력 페이징 목록 조회.

    전체 건수는 `X-Total-Count` 헤더로 반환한다.
    """
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date는 end_date보다 늦을 수 없습니다.")

    filters = []
    if camera_id is not None:
        filters.append(Inspection.camera_id == camera_id)
    if status is not None:
        filters.append(Inspection.overall_status == status.value)
    if trigger_type is not None:
        filters.append(Inspection.trigger_type == trigger_type.value)
    if start_date is not None:
        filters.append(Inspection.inspected_at >= datetime.combine(start_date, time.min))
    if end_date is not None:
        filters.append(Inspection.inspected_at < datetime.combine(end_date + timedelta(days=1), time.min))

    total = db.scalar(select(func.count(Inspection.id)).where(*filters)) or 0
    inspections = db.scalars(
        select(Inspection)
        .options(joinedload(Inspection.camera))
        .where(*filters)
        .order_by(Inspection.inspected_at.desc(), Inspection.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    boundary_rows = db.execute(
        select(Violation.inspection_id, func.count(Violation.id))
        .where(
            Violation.inspection_id.in_([inspection.id for inspection in inspections]),
            Violation.violation_type == ViolationType.BOUNDARY.value,
        )
        .group_by(Violation.inspection_id)
    ).all()
    boundary_counts = {row[0]: row[1] for row in boundary_rows}

    response.headers["X-Total-Count"] = str(total)
    return [to_inspection_summary(inspection, boundary_counts.get(inspection.id, 0)) for inspection in inspections]


@router.get("/{inspection_id}", response_model=InspectionResultResponse)
def get_inspection(inspection_id: int, db: Session = Depends(get_db)) -> InspectionResultResponse:
    """점검 이력 상세 조회 (탐지 객체·위반 목록 포함)."""
    return to_inspection_result(_get_inspection(db, inspection_id))


@router.get("/{inspection_id}/image")
def get_inspection_image(
    inspection_id: int,
    kind: str = Query("result", pattern="^(result|raw)$"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """오버레이 결과(result) 또는 원본(raw) 이미지 반환."""
    inspection = db.get(Inspection, inspection_id)
    if inspection is None:
        raise HTTPException(status_code=404, detail="점검 이력을 찾을 수 없습니다.")

    relative = inspection.result_image_path if kind == "result" else inspection.raw_image_path
    if not relative:
        raise HTTPException(status_code=404, detail="원본 이미지가 없습니다.")
    path = (settings.storage_dir / relative).resolve()
    if not path.is_relative_to(settings.storage_dir) or not path.is_file():
        raise HTTPException(status_code=404, detail="이미지 파일을 찾을 수 없습니다.")
    return FileResponse(path, media_type="image/jpeg")
