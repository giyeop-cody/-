"""점검 실행 및 결과 영속화 서비스."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import datetime

import cv2
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.models import Camera, Detection as DetectionModel, Inspection, Violation, Zone as ZoneModel
from backend.schemas import InspectionEdgePayload
from core.types import ViolationType, Zone
from core.zone_judge import zone_from_normalized
from edge.pipeline import EdgePipeline, PipelineResult


class NotFoundError(LookupError):
    """요청한 리소스가 없음."""


class InvalidPayloadError(ValueError):
    """요청 형식은 맞지만 내용이 잘못됨."""


def parse_json(value: str | None, default):
    """DB에 저장된 JSON 문자열을 파싱한다. 손상된 값이면 기본값을 반환한다."""
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def homography_from_json(value: str | None) -> np.ndarray | None:
    """DB의 homography_json을 3×3 행렬로 변환한다."""
    data = parse_json(value, None)
    if not data:
        return None
    matrix = np.asarray(data, dtype=np.float64)
    if matrix.shape != (3, 3) or not np.isfinite(matrix).all():
        return None
    return matrix


def decode_image(data: bytes) -> np.ndarray:
    """이미지 바이트를 BGR 배열로 디코딩한다."""
    if not data:
        raise ValueError("이미지 데이터가 비어 있습니다.")
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("이미지를 디코딩할 수 없습니다.")
    return image


def decode_base64_image(value: str) -> np.ndarray:
    """base64 인코딩된 이미지를 BGR 배열로 디코딩한다."""
    try:
        data = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise InvalidPayloadError("base64 이미지 디코딩에 실패했습니다.") from exc
    try:
        return decode_image(data)
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc


def zones_for_camera(db: Session, camera_id: int, frame_size: tuple[int, int]) -> list[Zone]:
    """카메라에 활성화된 구역을 판정용 절대 픽셀 구역으로 조회한다."""
    width, height = frame_size
    rows = db.scalars(
        select(ZoneModel)
        .where(ZoneModel.camera_id == camera_id, ZoneModel.is_active.is_(True))
        .order_by(ZoneModel.id)
    ).all()
    return [
        zone_from_normalized(
            row.zone_type,
            parse_json(row.polygon_json, []),
            width,
            height,
            name=row.name,
            zone_id=row.id,
            target_classes=parse_json(row.target_classes_json, []),
            buffer_px=row.buffer_px,
        )
        for row in rows
    ]


def _save_image(
    settings: Settings,
    inspected_at: datetime,
    inspection_id: int,
    kind: str,
    image: np.ndarray,
    quality: int = 90,
) -> str:
    """이미지를 storage/inspections/YYYY-MM-DD/ 에 저장하고 저장소 기준 상대 경로를 반환한다."""
    day_dir = settings.storage_dir / "inspections" / inspected_at.strftime("%Y-%m-%d")
    day_dir.mkdir(parents=True, exist_ok=True)
    path = day_dir / f"insp_{inspection_id:06d}_{kind}.jpg"
    if not cv2.imwrite(str(path), image, [cv2.IMWRITE_JPEG_QUALITY, quality]):
        raise OSError(f"이미지 저장에 실패했습니다: {path}")
    return str(path.relative_to(settings.storage_dir))


def _create_inspection(
    db: Session,
    settings: Settings,
    camera: Camera,
    *,
    inspected_at: datetime,
    trigger_type: str,
    overall_status: str,
    inference_ms: int | None,
    violation_count: int,
    raw_image: np.ndarray | None,
    result_image: np.ndarray,
    detections: list[tuple[str, float, list[float], list[float]]],
    violations: list[tuple[int, int, str]],
) -> Inspection:
    """점검 1건을 이미지·탐지·위반과 함께 한 트랜잭션으로 저장한다.

    detections: [(class_name, confidence, bbox, foot_point)]
    violations: [(zone_id, detection_index, violation_type)]
    """
    inspection = Inspection(
        camera_id=camera.id,
        inspected_at=inspected_at,
        trigger_type=trigger_type,
        overall_status=overall_status,
        inference_ms=inference_ms,
        violation_count=violation_count,
        result_image_path="",
    )
    db.add(inspection)
    db.flush()

    inspection.result_image_path = _save_image(settings, inspected_at, inspection.id, "result", result_image)
    if raw_image is not None:
        inspection.raw_image_path = _save_image(settings, inspected_at, inspection.id, "raw", raw_image)

    detection_ids: list[int] = []
    for class_name, confidence, bbox, foot_point in detections:
        row = DetectionModel(
            inspection_id=inspection.id,
            class_name=class_name,
            confidence=confidence,
            bbox_json=json.dumps(bbox),
            foot_point_json=json.dumps(foot_point),
        )
        db.add(row)
        db.flush()
        detection_ids.append(row.id)

    for zone_id, detection_index, violation_type in violations:
        db.add(
            Violation(
                inspection_id=inspection.id,
                zone_id=zone_id,
                detection_id=detection_ids[detection_index],
                violation_type=violation_type,
                created_at=inspected_at,
            )
        )

    db.commit()
    db.refresh(inspection)
    return inspection


def persist_result(
    db: Session,
    settings: Settings,
    camera: Camera,
    result: PipelineResult,
    *,
    trigger_type: str,
    inspected_at: datetime,
) -> Inspection:
    """파이프라인 실행 결과를 DB와 파일 스토리지에 적재한다."""
    index_of = {id(detection): index for index, detection in enumerate(result.detections)}
    detections = [
        (
            detection.class_name,
            round(detection.confidence, 4),
            [round(value, 1) for value in detection.bbox],
            [round(value, 1) for value in detection.foot_point],
        )
        for detection in result.detections
    ]
    violations: list[tuple[int, int, str]] = []
    for finding in result.judgement.flagged:
        index = index_of.get(id(finding.detection))
        if index is None or finding.zone_id is None or finding.violation_type is None:
            continue
        violations.append((finding.zone_id, index, finding.violation_type.value))

    return _create_inspection(
        db,
        settings,
        camera,
        inspected_at=inspected_at,
        trigger_type=trigger_type,
        overall_status=result.judgement.overall_status.value,
        inference_ms=result.inference_ms,
        violation_count=len(result.judgement.violations),
        raw_image=result.raw_image,
        result_image=result.result_image,
        detections=detections,
        violations=violations,
    )


def run_inspection(
    db: Session,
    settings: Settings,
    pipeline: EdgePipeline,
    camera: Camera,
    frame: np.ndarray,
    trigger_type: str,
    inspected_at: datetime | None = None,
) -> Inspection:
    """원본 프레임 1장에 대해 전처리 → 탐지 → 판정 → 시각화 → 적재를 수행한다."""
    zones = zones_for_camera(db, camera.id, pipeline.frame_size)
    result = pipeline.run(frame, zones, homography_from_json(camera.homography_json))
    return persist_result(
        db,
        settings,
        camera,
        result,
        trigger_type=trigger_type,
        inspected_at=inspected_at or datetime.now(),
    )


def ingest_edge_payload(db: Session, settings: Settings, payload: InspectionEdgePayload) -> Inspection:
    """엣지 수집기가 전송한 판정 결과와 이미지를 적재한다.

    Raises:
        NotFoundError: 카메라가 존재하지 않는 경우.
        InvalidPayloadError: 구역·탐지 참조가 잘못됐거나 이미지를 디코딩할 수 없는 경우.
    """
    camera = db.get(Camera, payload.camera_id)
    if camera is None:
        raise NotFoundError(f"카메라 {payload.camera_id}를 찾을 수 없습니다.")

    zone_ids = set(db.scalars(select(ZoneModel.id).where(ZoneModel.camera_id == camera.id)).all())
    for violation in payload.violations:
        if violation.zone_id not in zone_ids:
            raise InvalidPayloadError(f"구역 {violation.zone_id}는 카메라 {camera.id}에 속하지 않습니다.")
        if violation.detection_index >= len(payload.detections):
            raise InvalidPayloadError(f"detection_index {violation.detection_index}가 detections 범위를 벗어났습니다.")

    result_image = decode_base64_image(payload.result_image_b64)
    raw_image = decode_base64_image(payload.raw_image_b64) if payload.raw_image_b64 else None

    detections = [
        (
            detection.class_name,
            round(detection.confidence, 4),
            [round(value, 1) for value in detection.bbox],
            [round(value, 1) for value in (detection.foot_point or _foot_point(detection.bbox))],
        )
        for detection in payload.detections
    ]
    violations = [
        (violation.zone_id, violation.detection_index, violation.violation_type.value)
        for violation in payload.violations
    ]
    violation_count = sum(
        1 for violation in payload.violations if violation.violation_type is not ViolationType.BOUNDARY
    )

    return _create_inspection(
        db,
        settings,
        camera,
        inspected_at=payload.inspected_at or datetime.now(),
        trigger_type=payload.trigger_type.value,
        overall_status=payload.overall_status.value,
        inference_ms=payload.inference_ms,
        violation_count=violation_count,
        raw_image=raw_image,
        result_image=result_image,
        detections=detections,
        violations=violations,
    )


def _foot_point(bbox: list[float]) -> tuple[float, float]:
    x1, _y1, x2, y2 = bbox
    return ((x1 + x2) / 2.0, y2)
