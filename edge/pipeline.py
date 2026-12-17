"""엣지 판정 파이프라인: 전처리 → 탐지 → 구역 판정 → 오버레이.

백엔드의 수동 업로드 점검과 엣지 워커의 자동 점검이 같은 파이프라인을 공유한다.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime
from time import perf_counter

import cv2
import numpy as np

from core.detector import Detector
from core.types import Detection, InspectionJudgement, Zone
from core.visualizer import render_overlay
from core.zone_judge import DEFAULT_CONF_THRESHOLD, judge
from edge.preprocess import PreprocessOptions, preprocess


@dataclass
class PipelineResult:
    """한 프레임에 대한 파이프라인 실행 결과."""

    raw_image: np.ndarray
    processed_image: np.ndarray
    detections: list[Detection]
    judgement: InspectionJudgement
    result_image: np.ndarray
    inference_ms: int
    preprocess_ms: int
    render_ms: int

    @property
    def total_ms(self) -> int:
        return self.preprocess_ms + self.inference_ms + self.render_ms


class EdgePipeline:
    """전처리·탐지·판정·시각화를 묶은 실행기."""

    def __init__(
        self,
        detector: Detector,
        conf_threshold: float = DEFAULT_CONF_THRESHOLD,
        options: PreprocessOptions | None = None,
    ) -> None:
        self.detector = detector
        self.conf_threshold = conf_threshold
        self.options = options or PreprocessOptions()

    @property
    def frame_size(self) -> tuple[int, int]:
        """판정 기준 좌표계 크기 (width, height)."""
        return self.options.target_size

    def run(
        self,
        frame_bgr: np.ndarray,
        zones: list[Zone],
        homography: np.ndarray | None = None,
    ) -> PipelineResult:
        started = perf_counter()
        processed = preprocess(frame_bgr, self.options, homography)
        after_preprocess = perf_counter()

        detections = self.detector.detect(processed)
        judgement = judge(zones, detections, self.conf_threshold)
        after_inference = perf_counter()

        result_image = render_overlay(processed, list(zones), detections, judgement)
        finished = perf_counter()

        return PipelineResult(
            raw_image=frame_bgr,
            processed_image=processed,
            detections=detections,
            judgement=judgement,
            result_image=result_image,
            inference_ms=round((after_inference - after_preprocess) * 1000),
            preprocess_ms=round((after_preprocess - started) * 1000),
            render_ms=round((finished - after_inference) * 1000),
        )


def encode_jpeg(image: np.ndarray, quality: int = 88) -> bytes:
    """이미지를 JPEG 바이트로 인코딩한다."""
    ok, buffer = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("JPEG 인코딩에 실패했습니다.")
    return buffer.tobytes()


def build_edge_payload(
    camera_id: int,
    result: PipelineResult,
    trigger_type: str = "SCHEDULED",
    inspected_at: datetime | None = None,
    jpeg_quality: int = 88,
) -> dict:
    """엣지 → 백엔드(/api/inspections/edge) 전송용 JSON 페이로드를 만든다.

    이미지 2장(원본·결과)은 base64로 인코딩한다.
    """
    index_of = {id(detection): index for index, detection in enumerate(result.detections)}
    violations = []
    for finding in result.judgement.flagged:
        index = index_of.get(id(finding.detection))
        if index is None or finding.violation_type is None or finding.zone_id is None:
            continue
        violations.append(
            {
                "zone_id": finding.zone_id,
                "detection_index": index,
                "violation_type": finding.violation_type.value,
            }
        )

    return {
        "camera_id": camera_id,
        "inspected_at": (inspected_at or datetime.now()).isoformat(timespec="seconds"),
        "trigger_type": trigger_type,
        "overall_status": result.judgement.overall_status.value,
        "inference_ms": result.inference_ms,
        "detections": [
            {
                "class_name": detection.class_name,
                "confidence": round(detection.confidence, 4),
                "bbox": [round(value, 1) for value in detection.bbox],
                "foot_point": [round(value, 1) for value in detection.foot_point],
            }
            for detection in result.detections
        ],
        "violations": violations,
        "raw_image_b64": base64.b64encode(encode_jpeg(result.raw_image, jpeg_quality)).decode("ascii"),
        "result_image_b64": base64.b64encode(encode_jpeg(result.result_image, jpeg_quality)).decode("ascii"),
    }
