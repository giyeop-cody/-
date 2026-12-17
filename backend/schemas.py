"""Pydantic 요청/응답 스키마 (기획서 4.3 REST API 규격)."""

from __future__ import annotations

import json
from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.types import Status, ViolationType, ZoneType

#: 정규화 다각형 좌표 [[x, y], ...] (0.0~1.0)
Polygon = list[list[float]]


class SourceType(str, Enum):
    UPLOAD = "UPLOAD"
    RTSP = "RTSP"
    VIDEO_FILE = "VIDEO_FILE"


class CameraStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    OFFLINE = "OFFLINE"


class TriggerType(str, Enum):
    MANUAL = "MANUAL"
    SCHEDULED = "SCHEDULED"


# ---------------------------------------------------------------------------
# 카메라
# ---------------------------------------------------------------------------


class CameraCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    source_type: SourceType | None = None
    rtsp_url: str | None = Field(default=None, max_length=255)
    poll_interval_sec: int = Field(default=30, ge=5, le=86400)

    @model_validator(mode="after")
    def _resolve_source_type(self) -> CameraCreate:
        if self.source_type is None:
            self.source_type = SourceType.RTSP if self.rtsp_url else SourceType.UPLOAD
        if self.source_type in (SourceType.RTSP, SourceType.VIDEO_FILE) and not self.rtsp_url:
            raise ValueError("RTSP/VIDEO_FILE 소스는 rtsp_url(또는 파일 경로)이 필요합니다.")
        return self


class CameraUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    status: CameraStatus | None = None
    rtsp_url: str | None = Field(default=None, max_length=255)
    poll_interval_sec: int | None = Field(default=None, ge=5, le=86400)
    homography: list[list[float]] | None = None


class CameraResponse(BaseModel):
    id: int
    name: str
    source_type: SourceType
    rtsp_url: str | None
    poll_interval_sec: int
    status: CameraStatus
    homography: list[list[float]] | None
    created_at: datetime
    zone_count: int = 0
    last_inspected_at: datetime | None = None


# ---------------------------------------------------------------------------
# 구역
# ---------------------------------------------------------------------------


class ZoneCreate(BaseModel):
    camera_id: int
    name: str = Field(min_length=1, max_length=100)
    zone_type: ZoneType
    polygon_json: Polygon
    target_classes: list[str] = Field(default_factory=lambda: ["box", "bottle"])
    buffer_px: int = Field(default=8, ge=0, le=100)
    is_active: bool = True

    @field_validator("polygon_json", mode="before")
    @classmethod
    def _parse_json_string(cls, value: object) -> object:
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError("polygon_json이 올바른 JSON이 아닙니다.") from exc
        return value

    @field_validator("polygon_json")
    @classmethod
    def _validate_polygon(cls, value: list[list[float]]) -> list[list[float]]:
        if len(value) < 3:
            raise ValueError("다각형은 최소 3개의 꼭짓점이 필요합니다.")
        points: list[list[float]] = []
        for point in value:
            if len(point) != 2:
                raise ValueError("꼭짓점은 [x, y] 형태여야 합니다.")
            x, y = float(point[0]), float(point[1])
            if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                raise ValueError("정규화 좌표는 0.0~1.0 범위여야 합니다.")
            points.append([x, y])
        return points

    @field_validator("target_classes")
    @classmethod
    def _clean_target_classes(cls, value: list[str]) -> list[str]:
        return [name.strip() for name in value if name.strip()]


class ZoneResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    camera_id: int
    name: str
    zone_type: ZoneType
    polygon_json: Polygon
    target_classes: list[str]
    buffer_px: int
    is_active: bool
    created_at: datetime


# ---------------------------------------------------------------------------
# 점검
# ---------------------------------------------------------------------------


class DetectionIn(BaseModel):
    class_name: str = Field(max_length=50)
    confidence: float = Field(ge=0.0, le=1.0)
    bbox: list[float] = Field(min_length=4, max_length=4)
    foot_point: list[float] | None = Field(default=None, min_length=2, max_length=2)


class ViolationIn(BaseModel):
    zone_id: int
    detection_index: int = Field(ge=0)
    violation_type: ViolationType


class InspectionEdgePayload(BaseModel):
    """엣지 수집기가 전송하는 판정 결과 및 메타데이터."""

    camera_id: int
    inspected_at: datetime | None = None
    trigger_type: TriggerType = TriggerType.SCHEDULED
    overall_status: Status
    inference_ms: int | None = Field(default=None, ge=0)
    detections: list[DetectionIn] = Field(default_factory=list)
    violations: list[ViolationIn] = Field(default_factory=list)
    raw_image_b64: str | None = None
    result_image_b64: str


class DetectionOut(BaseModel):
    id: int
    class_name: str
    confidence: float
    bbox: list[float]
    foot_point: list[float]


class ViolationOut(BaseModel):
    id: int
    zone_id: int
    zone_name: str | None
    zone_type: ZoneType | None
    detection_id: int
    class_name: str | None
    violation_type: ViolationType
    resolved: bool
    memo: str | None
    created_at: datetime


class InspectionResponse(BaseModel):
    id: int
    camera_id: int
    camera_name: str
    inspected_at: datetime
    trigger_type: TriggerType
    overall_status: Status
    inference_ms: int | None
    violation_count: int
    boundary_count: int = 0
    result_image_url: str
    raw_image_url: str | None


class InspectionResultResponse(InspectionResponse):
    detections: list[DetectionOut]
    violations: list[ViolationOut]


class ViolationUpdate(BaseModel):
    resolved: bool | None = None
    memo: str | None = Field(default=None, max_length=2000)


# ---------------------------------------------------------------------------
# 통계
# ---------------------------------------------------------------------------


class ZoneStat(BaseModel):
    zone_id: int
    zone_name: str
    zone_type: ZoneType
    count: int


class ClassStat(BaseModel):
    class_name: str
    count: int


class TypeStat(BaseModel):
    violation_type: ViolationType
    count: int


class DateStat(BaseModel):
    date: date
    inspections: int
    violating_inspections: int
    violations: int


class ViolationStatsResponse(BaseModel):
    start_date: date | None
    end_date: date | None
    total_inspections: int
    violating_inspections: int
    total_violations: int
    total_boundary: int
    violation_rate: float
    by_zone: list[ZoneStat]
    by_class: list[ClassStat]
    by_type: list[TypeStat]
    by_date: list[DateStat]
