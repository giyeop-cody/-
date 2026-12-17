"""구역 판정 엔진 단위 테스트 (TDD 대상).

기획서 5.1의 TC-01 ~ TC-12를 1:1로 옮긴 테스트와 보조 회귀 테스트로 구성한다.
모델 가중치를 로드하지 않고 순수 기하 좌표 입력만으로 실행되므로 밀리초 단위로 검증된다.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import pytest

from core.types import Detection, Status, ViolationType, Zone, ZoneType
from core.zone_judge import (
    DEFAULT_BUFFER_PX,
    DEFAULT_CONF_THRESHOLD,
    denormalize_bbox,
    denormalize_polygon,
    foot_point_from_bbox,
    judge,
    normalize_bbox,
    normalize_polygon,
)

SQUARE = [(100, 100), (300, 100), (300, 300), (100, 300)]
#: L자 오목 다각형: (200~300, 200~300) 영역은 구역 밖(파여 있는 부분)이다.
L_SHAPE = [(100, 100), (300, 100), (300, 200), (200, 200), (200, 300), (100, 300)]


def keep_out(**kwargs) -> Zone:
    kwargs.setdefault("name", "금지구역")
    return Zone(zone_type=ZoneType.KEEP_OUT, polygon=SQUARE, **kwargs)


def keep_in(**kwargs) -> Zone:
    kwargs.setdefault("name", "적재구역")
    kwargs.setdefault("target_classes", ("box",))
    return Zone(zone_type=ZoneType.KEEP_IN, polygon=SQUARE, **kwargs)


def detection(cls: str = "box", conf: float = 0.9, foot: tuple[float, float] = (200, 250)) -> Detection:
    """접지점(foot_point)이 주어진 좌표가 되도록 BBox(폭 100, 높이 100)를 만든다."""
    x, y = foot
    return Detection(class_name=cls, confidence=conf, bbox=(x - 50, y - 100, x + 50, y))


# ---------------------------------------------------------------------------
# TC-01 ~ TC-12 (기획서 5.1)
# ---------------------------------------------------------------------------


def test_tc01_keep_out_inside_is_violation() -> None:
    """TC-01 금지 구역 침범 검출."""
    result = judge([keep_out()], [detection(foot=(200, 200))])

    assert result.overall_status is Status.VIOLATION
    assert len(result.violations) == 1
    violation = result.violations[0]
    assert violation.violation_type is ViolationType.INSIDE_FORBIDDEN_ZONE
    assert violation.zone_name == "금지구역"
    assert violation.detection.foot_point == (200, 200)


def test_tc02_keep_out_outside_is_normal() -> None:
    """TC-02 금지 구역 외부 정상."""
    result = judge([keep_out()], [detection(foot=(400, 200))])

    assert result.overall_status is Status.NORMAL
    assert result.violations == []
    assert len(result.findings) == 1
    assert result.findings[0].status is Status.NORMAL


def test_tc03_keep_in_inside_is_normal() -> None:
    """TC-03 보관 구역 내부 정상."""
    result = judge([keep_in()], [detection(foot=(200, 200))])

    assert result.overall_status is Status.NORMAL
    assert result.violations == []


def test_tc04_keep_in_outside_is_violation() -> None:
    """TC-04 보관 구역 외부 이탈."""
    result = judge([keep_in()], [detection(foot=(400, 200))])

    assert result.overall_status is Status.VIOLATION
    assert len(result.violations) == 1
    assert result.violations[0].violation_type is ViolationType.OUTSIDE_ALLOWED_ZONE


@pytest.mark.parametrize(
    ("zone_factory", "foot"),
    [
        (keep_in, (104, 200)),  # 경계선 안쪽 4px
        (keep_out, (104, 200)),
        (keep_in, (100, 200)),  # 경계선 위
        (keep_out, (100, 200)),
        (keep_in, (96, 200)),  # 경계선 바깥 4px
        (keep_out, (96, 200)),
    ],
)
def test_tc05_boundary_buffer(zone_factory: Callable[..., Zone], foot: tuple[float, float]) -> None:
    """TC-05 경계선 버퍼 판정: 선상 및 buffer_px=8 이내 접지점은 BOUNDARY."""
    result = judge([zone_factory()], [detection(foot=foot)])

    assert result.overall_status is Status.BOUNDARY
    assert result.violations == []
    assert len(result.boundary_warnings) == 1
    warning = result.boundary_warnings[0]
    assert warning.violation_type is ViolationType.BOUNDARY
    assert warning.distance_px <= DEFAULT_BUFFER_PX


@pytest.mark.parametrize(
    ("zone_factory", "expected"),
    [(keep_in, Status.NORMAL), (keep_out, Status.VIOLATION)],
)
def test_tc06_uses_foot_point_not_bbox_top(zone_factory: Callable[..., Zone], expected: Status) -> None:
    """TC-06 원근 하단 중앙점 검증: BBox 상단은 구역 밖, 접지점만 구역 안."""
    top_outside = Detection(class_name="box", confidence=0.9, bbox=(250, 20, 290, 200))

    result = judge([zone_factory()], [top_outside])

    assert result.overall_status is expected


def test_tc06b_center_point_would_be_wrong() -> None:
    """TC-06 보조: BBox 중심점 기준이면 오판하는 배치에서도 접지점 기준으로 판정한다."""
    # 중심 (270, 95)는 구역 밖, 접지점 (270, 200)은 구역 안
    center_outside = Detection(class_name="box", confidence=0.9, bbox=(250, -10, 290, 200))

    assert judge([keep_out()], [center_outside]).overall_status is Status.VIOLATION
    assert judge([keep_in()], [center_outside]).overall_status is Status.NORMAL


def test_tc07_non_target_class_is_ignored() -> None:
    """TC-07 비대상 객체 필터링: 감시 대상이 아닌 클래스는 판정에서 제외."""
    result = judge([keep_in(target_classes=("box",))], [detection(cls="person", foot=(400, 200))])

    assert result.overall_status is Status.NORMAL
    assert result.findings == ()


@pytest.mark.parametrize(
    ("zone_type", "expected"),
    [(ZoneType.KEEP_OUT, Status.NORMAL), (ZoneType.KEEP_IN, Status.VIOLATION)],
)
def test_tc08_concave_polygon_notch_is_outside(zone_type: ZoneType, expected: Status) -> None:
    """TC-08 오목 다각형(L자) 판정: 파여 있는 영역은 오탐 없이 외부로 판정."""
    zone = Zone(zone_type=zone_type, polygon=L_SHAPE, name="L자", target_classes=("box",))

    result = judge([zone], [detection(foot=(250, 250))])

    assert result.overall_status is expected
    assert result.findings[0].inside is False


def test_tc08b_concave_polygon_arm_is_inside() -> None:
    """TC-08 보조: L자의 안쪽 팔 영역은 내부로 판정."""
    zone = Zone(zone_type=ZoneType.KEEP_OUT, polygon=L_SHAPE, name="L자")

    result = judge([zone], [detection(foot=(150, 250))])

    assert result.overall_status is Status.VIOLATION
    assert result.findings[0].inside is True


def test_tc09_no_detections_is_normal() -> None:
    """TC-09 탐지 객체 부재: 예외 없이 NORMAL."""
    result = judge([keep_out()], [])

    assert result.overall_status is Status.NORMAL
    assert result.findings == ()
    assert judge([], []).overall_status is Status.NORMAL


def test_tc10_low_confidence_is_filtered() -> None:
    """TC-10 저신뢰도 객체 필터: 임계값(0.40) 미만은 판정 대상에서 제외."""
    result = judge([keep_out()], [detection(conf=0.25, foot=(200, 200))])

    assert result.overall_status is Status.NORMAL
    assert result.findings == ()


def test_tc10b_threshold_is_inclusive_and_configurable() -> None:
    """TC-10 보조: 임계값과 같은 신뢰도는 포함, 사용자 임계값도 적용된다."""
    assert DEFAULT_CONF_THRESHOLD == 0.40
    assert judge([keep_out()], [detection(conf=0.40, foot=(200, 200))]).overall_status is Status.VIOLATION
    assert judge([keep_out()], [detection(conf=0.50, foot=(200, 200))], conf_threshold=0.6).overall_status is Status.NORMAL


def test_tc11_multiple_zones_multiple_violations() -> None:
    """TC-11 다중 구역 동시 위반: 위반 항목이 리스트로 반환된다."""
    zone_a = Zone(zone_type=ZoneType.KEEP_OUT, polygon=SQUARE, name="소화전", zone_id=1, target_classes=("box",))
    zone_b = Zone(
        zone_type=ZoneType.KEEP_IN,
        polygon=[(500, 100), (700, 100), (700, 300), (500, 300)],
        name="적재",
        zone_id=2,
        target_classes=("bottle",),
    )
    box = detection(cls="box", foot=(200, 200))  # 금지 구역 내부
    bottle = detection(cls="bottle", foot=(800, 200))  # 적재 구역 외부

    result = judge([zone_a, zone_b], [box, bottle])

    assert result.overall_status is Status.VIOLATION
    assert isinstance(result.violations, list)
    assert len(result.violations) == 2
    by_zone = {v.zone_id: v for v in result.violations}
    assert by_zone[1].violation_type is ViolationType.INSIDE_FORBIDDEN_ZONE
    assert by_zone[2].violation_type is ViolationType.OUTSIDE_ALLOWED_ZONE
    assert {v.detection for v in result.violations} == {box, bottle}


@pytest.mark.parametrize(
    "polygon",
    [
        [],  # 빈 배열
        [(100, 100)],  # 1점
        [(100, 100), (300, 300)],  # 2점
        [(0, 0), (100, 0), (200, 0)],  # 일직선 (면적 0)
        [(0, 0), (100, 100), (100, 0), (0, 100)],  # 자기 교차 (bow-tie)
        [(0, 0), (100, 0), (float("nan"), 50)],  # 비정상 좌표
    ],
)
def test_tc12_invalid_polygon_raises_value_error(polygon: list) -> None:
    """TC-12 잘못된 다각형 예외 처리: 점 2개 이하 등 비정상 좌표는 ValueError."""
    with pytest.raises(ValueError):
        judge([Zone(zone_type=ZoneType.KEEP_OUT, polygon=polygon)], [detection(foot=(50, 50))])
    # 탐지 객체가 없어도 구역 검증은 수행한다.
    with pytest.raises(ValueError):
        judge([Zone(zone_type=ZoneType.KEEP_OUT, polygon=polygon)], [])


# ---------------------------------------------------------------------------
# 보조 회귀 테스트
# ---------------------------------------------------------------------------


def test_valid_triangle_polygon() -> None:
    """TC-12 보조: 정상 삼각형은 유효한 다각형으로 처리된다."""
    zone = Zone(zone_type=ZoneType.KEEP_OUT, polygon=[(0, 0), (100, 0), (100, 100)])

    assert judge([zone], [detection(foot=(80, 20))]).overall_status is Status.VIOLATION
    assert judge([zone], [detection(foot=(20, 80))]).overall_status is Status.NORMAL


def test_overall_status_priority() -> None:
    """위반이 하나라도 있으면 BOUNDARY보다 우선한다."""
    zone = keep_out()
    inside = detection(foot=(200, 200))
    near_line = detection(foot=(104, 200))

    assert judge([zone], [near_line]).overall_status is Status.BOUNDARY
    assert judge([zone], [inside, near_line]).overall_status is Status.VIOLATION
    assert judge([zone], [detection(foot=(400, 200)), near_line]).overall_status is Status.BOUNDARY


def test_zero_buffer_disables_boundary_band() -> None:
    """buffer_px=0이면 완충 구간이 사라지고, 선 위만 BOUNDARY로 본다."""
    zone = keep_out(buffer_px=0)

    assert judge([zone], [detection(foot=(104, 200))]).overall_status is Status.VIOLATION
    assert judge([zone], [detection(foot=(100, 200))]).overall_status is Status.BOUNDARY


def test_class_alias_box_matches_suitcase() -> None:
    """구역의 target_classes가 'box'여도 COCO 'suitcase' 탐지를 감시 대상으로 본다."""
    zone = keep_in(target_classes=("box",))

    assert judge([zone], [detection(cls="suitcase", foot=(400, 200))]).overall_status is Status.VIOLATION
    assert judge([zone], [detection(cls="SUITCASE", foot=(400, 200))]).overall_status is Status.VIOLATION
    assert judge([zone], [detection(cls="bottle", foot=(400, 200))]).overall_status is Status.NORMAL


def test_empty_target_classes_means_all_classes() -> None:
    """target_classes가 비어 있으면 모든 클래스를 감시 대상으로 본다."""
    zone = keep_in(target_classes=())

    assert judge([zone], [detection(cls="person", foot=(400, 200))]).overall_status is Status.VIOLATION


def test_one_detection_can_violate_two_zones() -> None:
    """겹친 두 금지 구역에 걸친 객체는 구역별로 각각 판정된다."""
    zone_a = keep_out(zone_id=1, name="A")
    zone_b = keep_out(zone_id=2, name="B")

    result = judge([zone_a, zone_b], [detection(foot=(200, 200))])

    assert len(result.violations) == 2
    assert {v.zone_name for v in result.violations} == {"A", "B"}


def test_invalid_zone_type_raises_value_error() -> None:
    """zone_type이 KEEP_IN/KEEP_OUT이 아니면 ValueError."""
    zone = Zone(zone_type="KEEP_SIDE", polygon=SQUARE)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        judge([zone], [])


def test_negative_buffer_raises_value_error() -> None:
    with pytest.raises(ValueError):
        judge([keep_out(buffer_px=-1)], [detection()])


def test_findings_report_distance_and_inside() -> None:
    """판정 항목에 경계선 거리와 내부 여부가 기록된다."""
    result = judge([keep_out()], [detection(foot=(150, 200))])

    finding = result.findings[0]
    assert finding.inside is True
    assert finding.distance_px == pytest.approx(50.0)
    assert finding.violation_type is ViolationType.INSIDE_FORBIDDEN_ZONE


def test_foot_point_is_bottom_center() -> None:
    assert foot_point_from_bbox((10, 20, 30, 120)) == (20.0, 120.0)
    assert Detection("box", 0.9, (10, 20, 30, 120)).foot_point == (20.0, 120.0)


def test_polygon_coordinate_conversions() -> None:
    """정규화 좌표(0~1) ↔ 절대 픽셀 좌표 변환."""
    normalized = normalize_polygon([(0, 0), (640, 0), (640, 360)], 1280, 720)

    assert normalized == [(0.0, 0.0), (0.5, 0.0), (0.5, 0.5)]
    assert denormalize_polygon(normalized, 1280, 720) == [(0.0, 0.0), (640.0, 0.0), (640.0, 360.0)]
    assert normalize_bbox((0, 0, 640, 360), 1280, 720) == (0.0, 0.0, 0.5, 0.5)
    assert denormalize_bbox((0.0, 0.0, 0.5, 0.5), 1280, 720) == (0.0, 0.0, 640.0, 360.0)


def test_judge_does_not_mutate_inputs() -> None:
    """판정 함수는 입력을 변경하지 않는다 (순수 함수)."""
    zones = [keep_out()]
    detections = [detection(foot=(200, 200))]
    zones_snapshot = [Zone(z.zone_type, z.polygon, z.name, z.zone_id, z.target_classes, z.buffer_px) for z in zones]
    detections_snapshot = list(detections)

    judge(zones, detections)

    assert zones == zones_snapshot
    assert detections == detections_snapshot


def test_judge_is_fast_for_many_detections() -> None:
    """객체 1,000개 × 구역 3개 판정이 1초 이내에 끝난다 (밀리초 단위 검증)."""
    zones = [Zone(zone_type=ZoneType.KEEP_OUT, polygon=SQUARE, zone_id=i) for i in range(3)]
    detections = [detection(foot=(i % 500, 50 + (i % 300))) for i in range(1000)]

    started = time.perf_counter()
    result = judge(zones, detections)
    elapsed = time.perf_counter() - started

    assert len(result.findings) == 3000
    assert elapsed < 1.0
