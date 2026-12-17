#!/usr/bin/env python3
"""데모 자산 전처리 스크립트.

생성된 원본 이미지(data/assets/objects/*_src.png)를 누끼(RGBA) 처리해
Copy-Paste 합성기에 바로 쓸 수 있게 하고, 배경 이미지를 판정 기준 해상도
(1280×720, 16:9)로 정규화한다.

누끼 방식은 배경색을 보고 자동 선택한다.
- 크로마키(녹색) 배경: 색상(Hue) 기반 키잉 + 그린 스필 제거 (그림자·바닥까지 제거)
- 흰색 배경: 테두리 색 차이 + GrabCut

사용:
    python scripts/prepare_assets.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OBJECTS_DIR = ROOT / "data" / "assets" / "objects"
BACKGROUNDS_DIR = ROOT / "data" / "assets" / "backgrounds"
CANONICAL_SIZE = (1280, 720)  # (width, height)

GREEN_HUE_RANGE = (35, 75)  # OpenCV HSV 색상(H) 범위: 0~179 (순수 녹색 ≈ 60)


def _border_pixels(image: np.ndarray) -> np.ndarray:
    return np.concatenate([image[0], image[-1], image[:, 0], image[:, -1]])


def _is_green_screen(image: np.ndarray) -> bool:
    border = _border_pixels(image).reshape(-1, 1, 3)
    hsv = cv2.cvtColor(border, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    hue, saturation, value = np.median(hsv, axis=0)
    return GREEN_HUE_RANGE[0] <= hue <= GREEN_HUE_RANGE[1] and saturation >= 90 and value >= 100


def _largest_component(mask: np.ndarray) -> np.ndarray:
    """가장 큰 연결 요소만 남긴다 (그림자·작은 노이즈 제거)."""
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if num_labels <= 1:
        return mask
    largest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return np.where(labels == largest, 255, 0).astype(np.uint8)


def _fill_holes(foreground: np.ndarray) -> np.ndarray:
    """테두리와 연결되지 않은 배경 구멍을 전경으로 채운다 (객체 내부의 반투명 영역 보호)."""
    height, width = foreground.shape
    padded = cv2.copyMakeBorder(foreground, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    flood_mask = np.zeros((height + 4, width + 4), np.uint8)
    cv2.floodFill(padded, flood_mask, (0, 0), 255)
    holes = cv2.bitwise_not(padded)[1:-1, 1:-1]
    return cv2.bitwise_or(foreground, holes)


def _crop_rgba(image_bgr: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    ys, xs = np.where(alpha > 8)
    if len(xs) == 0:
        raise ValueError("누끼 결과가 비어 있습니다.")
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    return np.dstack([image_bgr[y0:y1, x0:x1], alpha[y0:y1, x0:x1]])


def key_out_chroma(image_bgr: np.ndarray) -> np.ndarray:
    """크로마키(녹색) 배경에서 객체를 분리한다.

    녹색 계열이면서 충분히 밝은 픽셀만 배경으로 본다. 어두운 녹색 반사(검은 플라스틱의 반사광)는
    전경으로 유지되고, 손잡이 사이 틈처럼 순수 녹색인 영역은 그대로 투명해진다.
    """
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
    hue, saturation, value = cv2.split(hsv)
    background = (
        (hue >= GREEN_HUE_RANGE[0])
        & (hue <= GREEN_HUE_RANGE[1])
        & (saturation >= 50)
        & (value >= 90)
    ).astype(np.uint8) * 255
    background = cv2.morphologyEx(background, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    alpha = _largest_component(cv2.bitwise_not(background))
    alpha = cv2.erode(alpha, np.ones((3, 3), np.uint8), iterations=1)
    alpha = cv2.GaussianBlur(alpha, (0, 0), 0.9)

    # 그린 스필 제거: 녹색 채널을 R/B 중 큰 값 이하로 제한
    blue, green, red = cv2.split(image_bgr.astype(np.float32))
    green = np.minimum(green, np.maximum(red, blue))
    cleaned = cv2.merge([blue, green, red]).astype(np.uint8)
    return _crop_rgba(cleaned, alpha)


def key_out_grabcut(image_bgr: np.ndarray, margin: int = 12) -> np.ndarray:
    """단색(흰색) 배경의 제품 사진에서 객체를 분리한다."""
    height, width = image_bgr.shape[:2]
    background_color = np.median(_border_pixels(image_bgr).astype(np.float32), axis=0)
    diff = np.linalg.norm(image_bgr.astype(np.float32) - background_color, axis=2)
    rough = _largest_component((diff > 24).astype(np.uint8) * 255)

    ys, xs = np.where(rough > 0)
    x0, x1 = max(0, int(xs.min()) - margin), min(width, int(xs.max()) + 1 + margin)
    y0, y1 = max(0, int(ys.min()) - margin), min(height, int(ys.max()) + 1 + margin)

    mask = np.zeros((height, width), np.uint8)
    bgd_model = np.zeros((1, 65), np.float64)
    fgd_model = np.zeros((1, 65), np.float64)
    cv2.grabCut(image_bgr, mask, (x0, y0, x1 - x0, y1 - y0), bgd_model, fgd_model, 6, cv2.GC_INIT_WITH_RECT)
    alpha = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    alpha = _fill_holes(_largest_component(alpha))
    alpha = cv2.erode(alpha, np.ones((3, 3), np.uint8), iterations=1)
    alpha = cv2.GaussianBlur(alpha, (0, 0), 1.0)
    return _crop_rgba(image_bgr, alpha)


def key_out_object(image_bgr: np.ndarray) -> np.ndarray:
    """배경색을 보고 적절한 누끼 방식을 선택한다."""
    if _is_green_screen(image_bgr):
        return key_out_chroma(image_bgr)
    return key_out_grabcut(image_bgr)


def crop_to_aspect(image: np.ndarray, aspect: float) -> np.ndarray:
    """이미지를 가운데 기준 지정 종횡비로 잘라낸다."""
    height, width = image.shape[:2]
    if width / height > aspect:
        new_width = int(round(height * aspect))
        x0 = (width - new_width) // 2
        return image[:, x0 : x0 + new_width]
    new_height = int(round(width / aspect))
    y0 = (height - new_height) // 2
    return image[y0 : y0 + new_height, :]


def main() -> int:
    OBJECTS_DIR.mkdir(parents=True, exist_ok=True)
    BACKGROUNDS_DIR.mkdir(parents=True, exist_ok=True)

    for src_path in sorted(OBJECTS_DIR.glob("*_src.png")):
        src = cv2.imread(str(src_path), cv2.IMREAD_COLOR)
        if src is None:
            print(f"[skip] 읽기 실패: {src_path}")
            continue
        method = "chroma" if _is_green_screen(src) else "grabcut"
        cutout = key_out_object(src)
        dst_path = OBJECTS_DIR / f"{src_path.stem.removesuffix('_src')}.png"
        cv2.imwrite(str(dst_path), cutout)
        print(f"[object] {dst_path.relative_to(ROOT)} {cutout.shape[1]}x{cutout.shape[0]} ({method})")

    for src_path in sorted(BACKGROUNDS_DIR.glob("*.png")):
        src = cv2.imread(str(src_path), cv2.IMREAD_COLOR)
        if src is None:
            print(f"[skip] 읽기 실패: {src_path}")
            continue
        cropped = crop_to_aspect(src, CANONICAL_SIZE[0] / CANONICAL_SIZE[1])
        resized = cv2.resize(cropped, CANONICAL_SIZE, interpolation=cv2.INTER_AREA)
        dst_path = BACKGROUNDS_DIR / f"{src_path.stem}_{CANONICAL_SIZE[0]}x{CANONICAL_SIZE[1]}.jpg"
        cv2.imwrite(str(dst_path), resized, [cv2.IMWRITE_JPEG_QUALITY, 95])
        print(f"[background] {dst_path.relative_to(ROOT)} {resized.shape[1]}x{resized.shape[0]}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
