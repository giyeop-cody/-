"""시각화 모듈 테스트."""

from __future__ import annotations

import cv2
import numpy as np

from core.types import Detection, Status, Zone, ZoneType
from core.visualizer import COLOR_IGNORED, draw_text, render_overlay
from core.zone_judge import judge

SQUARE = [(100, 100), (300, 100), (300, 300), (100, 300)]


def _image() -> np.ndarray:
    return np.full((480, 640, 3), 255, np.uint8)


def test_render_overlay_keeps_shape_and_original() -> None:
    image = _image()
    zone = Zone(ZoneType.KEEP_OUT, SQUARE, name="금지구역", zone_id=1)
    detection = Detection("suitcase", 0.9, (150, 150, 250, 250))
    judgement = judge([zone], [detection])

    result = render_overlay(image, [zone], [detection], judgement)

    assert result.shape == image.shape
    assert result.dtype == np.uint8
    assert np.array_equal(image, _image())  # 원본은 변경하지 않는다


def test_violating_zone_is_filled_red_and_normal_green() -> None:
    zone = Zone(ZoneType.KEEP_OUT, SQUARE, name="금지구역", zone_id=1)
    inside = Detection("suitcase", 0.9, (150, 150, 250, 250))
    outside = Detection("suitcase", 0.9, (450, 150, 550, 250))

    violated = render_overlay(_image(), [zone], [inside], judge([zone], [inside]))
    normal = render_overlay(_image(), [zone], [outside], judge([zone], [outside]))

    # 구역 내부 픽셀: 위반 시 빨강(R) 우세, 정상 시 초록(G) 우세
    assert violated[200, 200][2] > violated[200, 200][1]
    assert normal[200, 200][1] > normal[200, 200][2]
    # 배경(구역 밖)은 흰색 유지
    assert normal[400, 500].min() > 240


def test_detection_box_color_follows_status() -> None:
    zone = Zone(ZoneType.KEEP_IN, SQUARE, name="적재구역", zone_id=1, target_classes=("box",))
    inside = Detection("suitcase", 0.9, (150, 150, 250, 250))
    outside = Detection("suitcase", 0.9, (450, 150, 550, 250))

    normal = render_overlay(_image(), [zone], [inside], judge([zone], [inside]))
    violated = render_overlay(_image(), [zone], [outside], judge([zone], [outside]))

    # 라벨 배경과 겹치지 않도록 BBox 왼쪽 변의 중간 지점을 확인한다
    assert normal[200, 150][1] > normal[200, 150][2]  # 초록 테두리
    assert violated[200, 450][2] > violated[200, 450][1]  # 빨강 테두리


def test_unjudged_detection_is_drawn_gray() -> None:
    zone = Zone(ZoneType.KEEP_IN, SQUARE, name="적재구역", zone_id=1, target_classes=("box",))
    person = Detection("person", 0.9, (450, 150, 550, 250))
    judgement = judge([zone], [person])

    result = render_overlay(_image(), [zone], [person], judgement, show_legend=False)

    blue, green, red = result[150, 450]
    assert abs(int(blue) - COLOR_IGNORED[0]) < 40
    assert abs(int(green) - COLOR_IGNORED[1]) < 40
    assert abs(int(red) - COLOR_IGNORED[2]) < 40


def test_korean_labels_are_rendered() -> None:
    zone = Zone(ZoneType.KEEP_OUT, SQUARE, name="소화전 전면 금지구역", zone_id=1)
    detection = Detection("suitcase", 0.9, (150, 150, 250, 250))

    result = render_overlay(_image(), [zone], [detection], judge([zone], [detection]))

    assert result.shape == (480, 640, 3)
    assert not np.array_equal(result, _image())


def test_render_overlay_without_zones_or_detections() -> None:
    result = render_overlay(_image(), [], [], judge([], []))

    assert result.shape == (480, 640, 3)


def test_render_overlay_rejects_invalid_image() -> None:
    import pytest

    with pytest.raises(ValueError):
        render_overlay(np.zeros((10, 10), np.uint8), [], [], judge([], []))


def test_draw_text_supports_korean() -> None:
    image = _image()

    result = draw_text(image, "판정 완료", (20, 40))

    assert result.shape == image.shape
    assert not np.array_equal(result, image)


def test_overlay_is_deterministic() -> None:
    zone = Zone(ZoneType.KEEP_OUT, SQUARE, name="금지구역", zone_id=1)
    detection = Detection("suitcase", 0.9, (150, 150, 250, 250))
    judgement = judge([zone], [detection])

    first = render_overlay(_image(), [zone], [detection], judgement)
    second = render_overlay(_image(), [zone], [detection], judgement)

    assert np.array_equal(first, second)


def test_status_enum_values_match_overlay_colors() -> None:
    # 상태 이름이 API/DB 값과 동일해야 한다 (프론트엔드·DB 연동 계약)
    assert Status.NORMAL.value == "NORMAL"
    assert Status.BOUNDARY.value == "BOUNDARY"
    assert Status.VIOLATION.value == "VIOLATION"
