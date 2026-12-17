"""ORM 객체 → API 응답 스키마 변환."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import Camera, Detection, Inspection, Violation, Zone
from backend.schemas import (
    CameraResponse,
    DetectionOut,
    InspectionResponse,
    InspectionResultResponse,
    ViolationOut,
    ZoneResponse,
)
from backend.services.inspection_service import parse_json


def image_url(inspection_id: int, kind: str) -> str:
    return f"/api/inspections/{inspection_id}/image?kind={kind}"


def to_camera_response(db: Session, camera: Camera) -> CameraResponse:
    zone_count = (
        db.scalar(select(func.count(Zone.id)).where(Zone.camera_id == camera.id, Zone.is_active.is_(True))) or 0
    )
    last_inspected_at = db.scalar(select(func.max(Inspection.inspected_at)).where(Inspection.camera_id == camera.id))
    return CameraResponse(
        id=camera.id,
        name=camera.name,
        source_type=camera.source_type,
        rtsp_url=camera.rtsp_url,
        poll_interval_sec=camera.poll_interval_sec,
        status=camera.status,
        homography=parse_json(camera.homography_json, None),
        created_at=camera.created_at,
        zone_count=zone_count,
        last_inspected_at=last_inspected_at,
    )


def to_zone_response(zone: Zone) -> ZoneResponse:
    return ZoneResponse(
        id=zone.id,
        camera_id=zone.camera_id,
        name=zone.name,
        zone_type=zone.zone_type,
        polygon_json=parse_json(zone.polygon_json, []),
        target_classes=parse_json(zone.target_classes_json, []),
        buffer_px=zone.buffer_px,
        is_active=zone.is_active,
        created_at=zone.created_at,
    )


def to_detection_out(detection: Detection) -> DetectionOut:
    return DetectionOut(
        id=detection.id,
        class_name=detection.class_name,
        confidence=detection.confidence,
        bbox=parse_json(detection.bbox_json, []),
        foot_point=parse_json(detection.foot_point_json, []),
    )


def to_violation_out(violation: Violation) -> ViolationOut:
    return ViolationOut(
        id=violation.id,
        zone_id=violation.zone_id,
        zone_name=violation.zone.name if violation.zone else None,
        zone_type=violation.zone.zone_type if violation.zone else None,
        detection_id=violation.detection_id,
        class_name=violation.detection.class_name if violation.detection else None,
        violation_type=violation.violation_type,
        resolved=violation.resolved,
        memo=violation.memo,
        created_at=violation.created_at,
    )


def to_inspection_summary(inspection: Inspection, boundary_count: int = 0) -> InspectionResponse:
    return InspectionResponse(
        id=inspection.id,
        camera_id=inspection.camera_id,
        camera_name=inspection.camera.name if inspection.camera else "",
        inspected_at=inspection.inspected_at,
        trigger_type=inspection.trigger_type,
        overall_status=inspection.overall_status,
        inference_ms=inspection.inference_ms,
        violation_count=inspection.violation_count,
        boundary_count=boundary_count,
        result_image_url=image_url(inspection.id, "result"),
        raw_image_url=image_url(inspection.id, "raw") if inspection.raw_image_path else None,
    )


def to_inspection_result(inspection: Inspection) -> InspectionResultResponse:
    boundary_count = sum(1 for violation in inspection.violations if violation.violation_type == "BOUNDARY")
    summary = to_inspection_summary(inspection, boundary_count)
    return InspectionResultResponse(
        **summary.model_dump(),
        detections=[to_detection_out(detection) for detection in inspection.detections],
        violations=[to_violation_out(violation) for violation in inspection.violations],
    )
