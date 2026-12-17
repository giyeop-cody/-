"""객체 탐지 인터페이스.

- YoloDetector : Ultralytics YOLO (COCO 사전학습) 추론
- MockDetector : 테스트·오프라인 데모용 고정 결과 반환 (가중치 불필요)

추론 결과는 COCO 원본 클래스명 그대로 반환한다. 도메인 별칭("box" → "suitcase")은
core.types.canonical_class가 판정 시점에 정규화한다.
"""

from __future__ import annotations

import abc
from collections.abc import Iterable
from pathlib import Path

import numpy as np

from core.types import Detection

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL_PATH = "models/yolov8n.pt"
#: 탐지기 단계의 신뢰도 하한 (기획서 기본 임계값 0.40).
#: 판정 엔진(zone_judge)도 같은 임계값으로 한 번 더 걸러 준다.
DEFAULT_CONF_FLOOR = 0.40
DEFAULT_IMGSZ = 640


class Detector(abc.ABC):
    """탐지기 공통 인터페이스."""

    @abc.abstractmethod
    def detect(self, image_bgr: np.ndarray) -> list[Detection]:
        """BGR 이미지에서 객체를 탐지한다."""


def resolve_model_path(model_path: str) -> str:
    """모델 경로를 해석한다.

    상대 경로는 현재 작업 디렉터리 → 프로젝트 루트 순서로 찾고,
    어디에도 없으면 Ultralytics 자동 다운로드가 가능한 파일명만 반환한다.
    """
    path = Path(model_path)
    if path.exists():
        return str(path)
    candidate = ROOT / model_path
    if candidate.exists():
        return str(candidate)
    return path.name


class YoloDetector(Detector):
    """Ultralytics YOLO 단일 추론기 (CPU 기본)."""

    def __init__(
        self,
        model_path: str = DEFAULT_MODEL_PATH,
        conf_floor: float = DEFAULT_CONF_FLOOR,
        imgsz: int = DEFAULT_IMGSZ,
        device: str = "cpu",
        class_filter: Iterable[str] | None = None,
    ) -> None:
        from ultralytics import YOLO  # 지연 임포트: 테스트에서 torch 로드를 피하기 위함

        self.model_path = resolve_model_path(model_path)
        self.conf_floor = conf_floor
        self.imgsz = imgsz
        self.device = device
        self.class_filter = frozenset(class_filter) if class_filter is not None else None
        self._model = YOLO(self.model_path)

    def detect(self, image_bgr: np.ndarray) -> list[Detection]:
        if image_bgr is None or image_bgr.size == 0:
            raise ValueError("탐지할 이미지가 비어 있습니다.")

        results = self._model.predict(
            source=image_bgr,
            conf=self.conf_floor,
            imgsz=self.imgsz,
            device=self.device,
            verbose=False,
        )
        detections: list[Detection] = []
        for result in results:
            names = result.names
            for box in result.boxes:
                class_name = names[int(box.cls.item())]
                if self.class_filter is not None and class_name not in self.class_filter:
                    continue
                x1, y1, x2, y2 = (float(value) for value in box.xyxy[0].tolist())
                detections.append(
                    Detection(
                        class_name=class_name,
                        confidence=float(box.conf.item()),
                        bbox=(x1, y1, x2, y2),
                    )
                )
        return detections


class MockDetector(Detector):
    """고정된 탐지 결과를 반환하는 테스트용 탐지기."""

    def __init__(self, detections: Iterable[Detection] | None = None) -> None:
        self.detections = list(detections or [])
        self.calls = 0

    def detect(self, image_bgr: np.ndarray) -> list[Detection]:
        self.calls += 1
        return list(self.detections)
