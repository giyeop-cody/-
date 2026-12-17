"""프레임워크 독립 데이터 타입.

판정 엔진(zone_judge), 탐지기(detector), 시각화(visualizer), 엣지 파이프라인이 공유한다.
DB·API 스키마와 분리된 순수 dataclass이므로 이 모듈만으로 TDD가 가능하다.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

Point = tuple[float, float]
BBox = tuple[float, float, float, float]

#: 도메인 클래스 별칭 → COCO 사전학습 클래스명.
#: MVP는 COCO 기본 클래스를 고정 사용하므로 "box"는 "suitcase"로 대응시킨다.
CLASS_ALIASES: dict[str, str] = {
    "box": "suitcase",
    "상자": "suitcase",
    "박스": "suitcase",
}


def canonical_class(name: str) -> str:
    """클래스명을 비교 가능한 표준형으로 변환한다 (별칭·대소문자 정규화)."""
    key = str(name).strip().lower()
    return CLASS_ALIASES.get(key, key)


class ZoneType(str, Enum):
    """구역 종류."""

    KEEP_IN = "KEEP_IN"  # 적재 구역: 대상 객체가 안에 있어야 정상
    KEEP_OUT = "KEEP_OUT"  # 금지 구역: 대상 객체가 안에 있으면 위반


class Status(str, Enum):
    """판정 상태."""

    NORMAL = "NORMAL"
    BOUNDARY = "BOUNDARY"  # 경계 완충 영역 (경고 수준)
    VIOLATION = "VIOLATION"


class ViolationType(str, Enum):
    """위반 유형 (DB violations.violation_type과 동일)."""

    INSIDE_FORBIDDEN_ZONE = "INSIDE_FORBIDDEN_ZONE"
    OUTSIDE_ALLOWED_ZONE = "OUTSIDE_ALLOWED_ZONE"
    BOUNDARY = "BOUNDARY"


#: 상태 심각도 (overall_status 결정에 사용)
SEVERITY: dict[Status, int] = {Status.NORMAL: 0, Status.BOUNDARY: 1, Status.VIOLATION: 2}


@dataclass(frozen=True)
class Detection:
    """객체 탐지 결과 1건."""

    class_name: str
    confidence: float
    bbox: BBox  # (x1, y1, x2, y2) 절대 픽셀 좌표

    @property
    def foot_point(self) -> Point:
        """바닥 접지점 = BBox 하단 중앙점."""
        x1, _y1, x2, y2 = self.bbox
        return ((x1 + x2) / 2.0, float(y2))


@dataclass(frozen=True)
class Zone:
    """안전 구역 다각형 (절대 픽셀 좌표)."""

    zone_type: ZoneType
    polygon: tuple[Point, ...]
    name: str = ""
    zone_id: int | None = None
    target_classes: tuple[str, ...] = ()  # 비어 있으면 모든 클래스가 감시 대상
    buffer_px: float = 8.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "polygon", tuple((float(x), float(y)) for x, y in self.polygon))
        targets = (self.target_classes,) if isinstance(self.target_classes, str) else self.target_classes
        object.__setattr__(self, "target_classes", tuple(targets))


@dataclass(frozen=True)
class ZoneFinding:
    """객체 1개 × 구역 1개에 대한 판정 결과."""

    zone_id: int | None
    zone_name: str
    zone_type: ZoneType
    detection: Detection
    status: Status
    violation_type: ViolationType | None = None
    distance_px: float = 0.0  # 구역 경계선까지의 거리
    inside: bool = False  # 경계선 기준 내부 여부 (경계선 위는 False)


@dataclass(frozen=True)
class InspectionJudgement:
    """한 프레임에 대한 종합 판정."""

    overall_status: Status
    findings: tuple[ZoneFinding, ...] = ()

    @property
    def violations(self) -> list[ZoneFinding]:
        """명백한 위반 항목만 반환한다."""
        return [f for f in self.findings if f.status is Status.VIOLATION]

    @property
    def boundary_warnings(self) -> list[ZoneFinding]:
        """경계 완충 영역에 걸친 경고 항목만 반환한다."""
        return [f for f in self.findings if f.status is Status.BOUNDARY]

    @property
    def flagged(self) -> list[ZoneFinding]:
        """DB violations 테이블에 적재되는 항목 (위반 + 경계)."""
        return [f for f in self.findings if f.status is not Status.NORMAL]
