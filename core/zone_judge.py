"""구역 기하 판정 엔진 (기획서 3.1 · 5장 TDD 대상).

모든 함수는 순수 함수이며 모델 가중치·DB·웹 프레임워크에 의존하지 않는다.
판정 좌표는 BBox 중심점이 아니라 바닥 접지점(하단 중앙점, foot_point)을 사용한다.

판정 규칙
---------
- KEEP_IN  (적재 구역): 대상 객체의 접지점이 다각형 외부 → VIOLATION (OUTSIDE_ALLOWED_ZONE)
- KEEP_OUT (금지 구역): 대상 객체의 접지점이 다각형 내부 → VIOLATION (INSIDE_FORBIDDEN_ZONE)
- 경계선 위 또는 경계선에서 buffer_px 이내 → BOUNDARY (경고 수준)
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from shapely.errors import ShapelyError
from shapely.geometry import Point as ShapelyPoint
from shapely.geometry import Polygon

from core.types import (
    BBox,
    Detection,
    InspectionJudgement,
    Point,
    SEVERITY,
    Status,
    ViolationType,
    Zone,
    ZoneFinding,
    ZoneType,
    canonical_class,
)

DEFAULT_CONF_THRESHOLD = 0.40
DEFAULT_BUFFER_PX = 8.0
#: 부동소수점 오차까지 경계선 위로 간주하는 허용치
BOUNDARY_EPSILON = 1e-9


@dataclass(frozen=True)
class PointJudgement:
    """접지점 1개에 대한 구역 판정 결과."""

    status: Status
    violation_type: ViolationType | None
    distance_px: float
    inside: bool


# ---------------------------------------------------------------------------
# 좌표 변환 유틸리티
# ---------------------------------------------------------------------------


def _check_size(width: float, height: float) -> None:
    if width <= 0 or height <= 0:
        raise ValueError("이미지 크기는 0보다 커야 합니다.")


def foot_point_from_bbox(bbox: BBox) -> Point:
    """BBox (x1, y1, x2, y2) → 바닥 접지점 (하단 중앙점)."""
    x1, _y1, x2, y2 = bbox
    return ((x1 + x2) / 2.0, float(y2))


def normalize_point(point: Sequence[float], width: float, height: float) -> Point:
    _check_size(width, height)
    x, y = point
    return (x / width, y / height)


def denormalize_point(point: Sequence[float], width: float, height: float) -> Point:
    _check_size(width, height)
    x, y = point
    return (x * width, y * height)


def normalize_bbox(bbox: BBox, width: float, height: float) -> BBox:
    """절대 픽셀 BBox → 정규화 BBox (0.0~1.0)."""
    _check_size(width, height)
    x1, y1, x2, y2 = bbox
    return (x1 / width, y1 / height, x2 / width, y2 / height)


def denormalize_bbox(bbox: BBox, width: float, height: float) -> BBox:
    """정규화 BBox (0.0~1.0) → 절대 픽셀 BBox."""
    _check_size(width, height)
    x1, y1, x2, y2 = bbox
    return (x1 * width, y1 * height, x2 * width, y2 * height)


def normalize_polygon(points: Iterable[Sequence[float]], width: float, height: float) -> list[Point]:
    """절대 픽셀 다각형 → 정규화 다각형 (0.0~1.0)."""
    _check_size(width, height)
    return [(x / width, y / height) for x, y in points]


def denormalize_polygon(points: Iterable[Sequence[float]], width: float, height: float) -> list[Point]:
    """정규화 다각형 (0.0~1.0) → 절대 픽셀 다각형."""
    _check_size(width, height)
    return [(x * width, y * height) for x, y in points]


def zone_from_normalized(
    zone_type: ZoneType | str,
    polygon: Iterable[Sequence[float]],
    width: float,
    height: float,
    *,
    name: str = "",
    zone_id: int | None = None,
    target_classes: Iterable[str] = (),
    buffer_px: float = DEFAULT_BUFFER_PX,
) -> Zone:
    """DB/API의 정규화 좌표 구역을 판정용 절대 픽셀 구역으로 변환한다."""
    return Zone(
        zone_type=ZoneType(zone_type),
        polygon=tuple(denormalize_polygon(polygon, width, height)),
        name=name,
        zone_id=zone_id,
        target_classes=tuple(target_classes),
        buffer_px=float(buffer_px),
    )


# ---------------------------------------------------------------------------
# 다각형 검증 및 점 판정
# ---------------------------------------------------------------------------


def build_zone_polygon(points: Iterable[Sequence[float]]) -> Polygon:
    """꼭짓점 목록으로 Shapely Polygon을 만든다.

    Raises:
        ValueError: 꼭짓점이 3개 미만, 좌표가 비정상(비유한 값), 자기 교차,
            또는 면적이 0인 경우.
    """
    try:
        coords = [(float(x), float(y)) for x, y in points]
    except (TypeError, ValueError) as exc:
        raise ValueError("다각형 좌표는 (x, y) 쌍의 목록이어야 합니다.") from exc
    if len(coords) < 3:
        raise ValueError(f"다각형은 최소 3개의 꼭짓점이 필요합니다 (입력: {len(coords)}개).")
    if not all(math.isfinite(value) for coord in coords for value in coord):
        raise ValueError("다각형 좌표에는 유한한 숫자만 사용할 수 있습니다.")

    try:
        polygon = Polygon(coords)
    except (ShapelyError, TypeError, ValueError) as exc:
        raise ValueError("다각형을 생성할 수 없는 좌표입니다.") from exc
    if not polygon.is_valid:
        raise ValueError("다각형이 올바르지 않습니다 (자기 교차 여부를 확인하세요).")
    if polygon.is_empty or polygon.area <= 0:
        raise ValueError("다각형의 면적이 0입니다 (꼭짓점이 일직선 위에 있음).")
    return polygon


def judge_point(
    polygon: Polygon,
    point: Sequence[float],
    zone_type: ZoneType | str,
    buffer_px: float = DEFAULT_BUFFER_PX,
) -> PointJudgement:
    """접지점 1개가 구역에 대해 어떤 상태인지 판정한다."""
    zone_type = ZoneType(zone_type)
    if buffer_px < 0:
        raise ValueError("buffer_px는 0 이상이어야 합니다.")
    x, y = float(point[0]), float(point[1])
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError("접지점 좌표가 유한하지 않습니다.")

    shapely_point = ShapelyPoint(x, y)
    distance = float(polygon.exterior.distance(shapely_point))
    inside = bool(polygon.contains(shapely_point))

    if distance <= BOUNDARY_EPSILON or distance <= buffer_px:
        return PointJudgement(Status.BOUNDARY, ViolationType.BOUNDARY, distance, inside)
    if inside:
        if zone_type is ZoneType.KEEP_OUT:
            return PointJudgement(Status.VIOLATION, ViolationType.INSIDE_FORBIDDEN_ZONE, distance, True)
        return PointJudgement(Status.NORMAL, None, distance, True)
    if zone_type is ZoneType.KEEP_IN:
        return PointJudgement(Status.VIOLATION, ViolationType.OUTSIDE_ALLOWED_ZONE, distance, False)
    return PointJudgement(Status.NORMAL, None, distance, False)


# ---------------------------------------------------------------------------
# 객체·프레임 판정
# ---------------------------------------------------------------------------


def _canonical_targets(target_classes: Iterable[str]) -> frozenset[str]:
    return frozenset(canonical_class(name) for name in target_classes)


def judge_detection(
    zones: Sequence[Zone],
    detection: Detection,
    polygons: Sequence[Polygon] | None = None,
) -> list[ZoneFinding]:
    """객체 1개를 모든 구역에 대해 판정한다.

    구역의 target_classes에 포함되지 않는 클래스는 판정하지 않는다.
    polygons를 미리 넘기면 다각형 생성을 생략한다 (프레임 단위 판정용).
    """
    findings: list[ZoneFinding] = []
    for index, zone in enumerate(zones):
        targets = _canonical_targets(zone.target_classes)
        if targets and canonical_class(detection.class_name) not in targets:
            continue
        polygon = polygons[index] if polygons is not None else build_zone_polygon(zone.polygon)
        result = judge_point(polygon, detection.foot_point, zone.zone_type, zone.buffer_px)
        findings.append(
            ZoneFinding(
                zone_id=zone.zone_id,
                zone_name=zone.name,
                zone_type=ZoneType(zone.zone_type),
                detection=detection,
                status=result.status,
                violation_type=result.violation_type,
                distance_px=result.distance_px,
                inside=result.inside,
            )
        )
    return findings


def overall_status(findings: Iterable[ZoneFinding]) -> Status:
    """항목 중 가장 심각한 상태를 종합 상태로 반환한다 (VIOLATION > BOUNDARY > NORMAL)."""
    status = Status.NORMAL
    for finding in findings:
        if SEVERITY[finding.status] > SEVERITY[status]:
            status = finding.status
    return status


def judge(
    zones: Iterable[Zone],
    detections: Iterable[Detection],
    conf_threshold: float = DEFAULT_CONF_THRESHOLD,
) -> InspectionJudgement:
    """프레임 단위 구역 판정.

    1) 모든 구역 다각형을 먼저 검증한다 (탐지 객체가 없어도 ValueError 발생).
    2) 신뢰도가 conf_threshold 미만인 객체는 판정에서 제외한다.
    3) 남은 객체의 접지점을 각 구역에 대해 판정한다.
    """
    zone_list = list(zones)
    for zone in zone_list:
        ZoneType(zone.zone_type)  # 유효하지 않은 구역 종류는 ValueError
    polygons = [build_zone_polygon(zone.polygon) for zone in zone_list]

    findings: list[ZoneFinding] = []
    for detection in detections:
        if detection.confidence < conf_threshold:
            continue
        findings.extend(judge_detection(zone_list, detection, polygons))

    return InspectionJudgement(overall_status=overall_status(findings), findings=tuple(findings))
