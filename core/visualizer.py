"""판정 결과 오버레이 드로잉.

구역 다각형(정상=초록, 경계=주황, 위반=빨강)과 BBox·라벨, 바닥 접지점을 원본 위에 그린다.
한글 라벨은 PIL + Noto Sans KR 폰트로, ASCII 라벨은 OpenCV로 그린다.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from core.types import Detection, InspectionJudgement, SEVERITY, Status, Zone, ZoneType

FONT_PATH = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "NotoSansKR-Regular.otf"

COLOR_NORMAL = (80, 200, 80)  # BGR, 초록
COLOR_BOUNDARY = (0, 165, 255)  # BGR, 주황
COLOR_VIOLATION = (60, 60, 235)  # BGR, 빨강
COLOR_IGNORED = (170, 170, 170)  # BGR, 회색 (판정 대상 아님)
LABEL_BG = (20, 20, 20)
ZONE_FILL_ALPHA = 0.22

STATUS_COLORS: dict[Status, tuple[int, int, int]] = {
    Status.NORMAL: COLOR_NORMAL,
    Status.BOUNDARY: COLOR_BOUNDARY,
    Status.VIOLATION: COLOR_VIOLATION,
}


@lru_cache(maxsize=8)
def _font(size: int) -> ImageFont.FreeTypeFont | None:
    try:
        return ImageFont.truetype(str(FONT_PATH), size)
    except OSError:
        return None


def _put_ascii(
    image: np.ndarray,
    text: str,
    org: tuple[int, int],
    color: tuple[int, int, int],
    scale: float,
    with_background: bool,
) -> None:
    (text_width, text_height), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)
    x, y = int(org[0]), int(org[1])
    if with_background:
        cv2.rectangle(image, (x - 3, y - text_height - 3), (x + text_width + 3, y + baseline + 2), LABEL_BG, -1)
    cv2.putText(image, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)


class _TextLayer:
    """텍스트 드로잉 버퍼. 한글 라벨이 하나라도 있으면 PIL로 한 번에 렌더링한다."""

    def __init__(self) -> None:
        self._items: list[tuple[str, tuple[int, int], tuple[int, int, int], float, bool]] = []

    def add(
        self,
        text: str,
        org: tuple[int, int],
        color: tuple[int, int, int],
        scale: float = 0.55,
        with_background: bool = True,
    ) -> None:
        self._items.append((text, (int(org[0]), int(org[1])), color, scale, with_background))

    def render(self, image: np.ndarray) -> np.ndarray:
        if not self._items:
            return image
        if all(text.isascii() for text, *_ in self._items):
            for text, org, color, scale, with_background in self._items:
                _put_ascii(image, text, org, color, scale, with_background)
            return image

        pil_image = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        draw = ImageDraw.Draw(pil_image)
        for text, org, color, scale, with_background in self._items:
            font = _font(max(12, int(round(scale * 34))))
            if font is None:  # 폰트가 없으면 ASCII로 대체
                _put_ascii(image, text.encode("ascii", "replace").decode(), org, color, scale, with_background)
                continue
            rgb = (color[2], color[1], color[0])
            left, top, right, bottom = draw.textbbox(org, text, font=font)
            if with_background:
                draw.rectangle([left - 4, top - 2, right + 4, bottom + 2], fill=(LABEL_BG[2], LABEL_BG[1], LABEL_BG[0]))
            draw.text(org, text, font=font, fill=rgb)
        return cv2.cvtColor(np.asarray(pil_image), cv2.COLOR_RGB2BGR)


def draw_text(
    image: np.ndarray,
    text: str,
    org: tuple[int, int],
    color: tuple[int, int, int] = COLOR_NORMAL,
    scale: float = 0.8,
    with_background: bool = True,
) -> np.ndarray:
    """이미지 위에 텍스트를 그린다 (한글 지원). 원본은 변경하지 않는다."""
    layer = _TextLayer()
    layer.add(text, org, color, scale, with_background)
    return layer.render(image.copy())


def _polygon_points(polygon: object) -> np.ndarray:
    return np.array([[int(round(x)), int(round(y))] for x, y in polygon], dtype=np.int32)  # type: ignore[union-attr]


def _zone_key(zone: Zone) -> object:
    return zone.zone_id if zone.zone_id is not None else ("name", zone.name)


def _worst_status_by_zone(judgement: InspectionJudgement) -> dict[object, Status]:
    result: dict[object, Status] = {}
    for finding in judgement.findings:
        key = finding.zone_id if finding.zone_id is not None else ("name", finding.zone_name)
        current = result.get(key, Status.NORMAL)
        if SEVERITY[finding.status] > SEVERITY[current]:
            result[key] = finding.status
    return result


def _worst_status_by_detection(judgement: InspectionJudgement) -> dict[int, Status]:
    result: dict[int, Status] = {}
    for finding in judgement.findings:
        key = id(finding.detection)
        current = result.get(key)
        if current is None or SEVERITY[finding.status] > SEVERITY[current]:
            result[key] = finding.status
    return result


def render_overlay(
    image_bgr: np.ndarray,
    zones: list[Zone],
    detections: list[Detection],
    judgement: InspectionJudgement,
    show_legend: bool = True,
) -> np.ndarray:
    """구역·BBox·판정 결과를 덧그린 이미지를 반환한다 (원본은 변경하지 않음)."""
    if image_bgr is None or image_bgr.ndim != 3:
        raise ValueError("오버레이 대상 이미지가 올바르지 않습니다.")

    canvas = image_bgr.copy()
    zone_status = _worst_status_by_zone(judgement)
    detection_status = _worst_status_by_detection(judgement)

    # 1) 구역 면 채우기 (반투명)
    zone_polygons = [_polygon_points(zone.polygon) for zone in zones]
    fill_layer = canvas.copy()
    for zone, points in zip(zones, zone_polygons):
        color = STATUS_COLORS[zone_status.get(_zone_key(zone), Status.NORMAL)]
        if len(points) >= 3:
            cv2.fillPoly(fill_layer, [points], color)
    canvas = cv2.addWeighted(fill_layer, ZONE_FILL_ALPHA, canvas, 1 - ZONE_FILL_ALPHA, 0)

    text = _TextLayer()

    # 2) 구역 외곽선 + 라벨
    for zone, points in zip(zones, zone_polygons):
        color = STATUS_COLORS[zone_status.get(_zone_key(zone), Status.NORMAL)]
        if len(points) >= 2:
            cv2.polylines(canvas, [points], True, color, 2, cv2.LINE_AA)
        if zone.name:
            x, y, _w, _h = cv2.boundingRect(points)
            label = f"{zone.name} [{ZoneType(zone.zone_type).value}]"
            text.add(label, (x, max(0, y - 24)), color)

    # 3) BBox + 접지점 + 라벨
    for detection in detections:
        status = detection_status.get(id(detection))
        color = STATUS_COLORS[status] if status is not None else COLOR_IGNORED
        x1, y1, x2, y2 = (int(round(value)) for value in detection.bbox)
        cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
        foot_x, foot_y = detection.foot_point
        center = (int(round(foot_x)), int(round(foot_y)))
        cv2.circle(canvas, center, 6, color, -1, cv2.LINE_AA)
        cv2.circle(canvas, center, 6, (255, 255, 255), 1, cv2.LINE_AA)
        text.add(f"{detection.class_name} {detection.confidence:.2f}", (x1, max(0, y1 - 6)), color)

    # 4) 요약 범례
    if show_legend:
        summary = (
            f"판정 {judgement.overall_status.value}  |  "
            f"위반 {len(judgement.violations)} · 경계 {len(judgement.boundary_warnings)} · 객체 {len(detections)}"
        )
        text.add(summary, (12, max(0, canvas.shape[0] - 38)), STATUS_COLORS[judgement.overall_status])

    return text.render(canvas)
