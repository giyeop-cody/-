"""탐지기 인터페이스 테스트."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from core.detector import DEFAULT_CONF_FLOOR, MockDetector, YoloDetector, resolve_model_path
from core.types import Detection, canonical_class

ROOT = Path(__file__).resolve().parent.parent


def test_mock_detector_returns_configured_detections() -> None:
    detections = [Detection("suitcase", 0.9, (10, 20, 30, 40))]
    detector = MockDetector(detections)

    result = detector.detect(np.zeros((10, 10, 3), np.uint8))

    assert result == detections
    assert result is not detections  # 호출마다 새 리스트
    assert detector.calls == 1


def test_detection_foot_point_is_bottom_center() -> None:
    assert Detection("box", 0.5, (10, 20, 30, 40)).foot_point == (20.0, 40.0)


def test_canonical_class_aliases() -> None:
    assert canonical_class("box") == "suitcase"
    assert canonical_class(" Box ") == "suitcase"
    assert canonical_class("상자") == "suitcase"
    assert canonical_class("bottle") == "bottle"


def test_resolve_model_path() -> None:
    existing = ROOT / "core" / "detector.py"
    assert resolve_model_path(str(existing)) == str(existing)
    assert resolve_model_path("models/__missing__.pt") == "__missing__.pt"  # 자동 다운로드 가능한 파일명


@pytest.mark.skipif(not (ROOT / "models" / "yolov8n.pt").exists(), reason="YOLO 가중치가 없어 건너뜀")
def test_yolo_detector_runs_on_blank_image() -> None:
    detector = YoloDetector()

    result = detector.detect(np.full((720, 1280, 3), 128, np.uint8))

    assert isinstance(result, list)
    assert all(isinstance(detection, Detection) for detection in result)
    assert all(detection.confidence >= DEFAULT_CONF_FLOOR for detection in result)


def test_yolo_detector_rejects_empty_image() -> None:
    detector = object.__new__(YoloDetector)  # 모델 로드 없이 유효성 검사만 확인

    with pytest.raises(ValueError):
        detector.detect(np.zeros((0, 0, 3), np.uint8))
