"""영상 전처리: 해상도 정규화, CLAHE 조도 보정, Homography 평면 보정.

전처리 결과 이미지(기본 1280×720)가 판정 기준 좌표계가 된다.
구역 다각형은 이 기준 좌표계의 정규화 좌표(0~1)로 저장한다.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

#: 판정 기준 해상도 (width, height)
TARGET_SIZE = (1280, 720)


@dataclass(frozen=True)
class PreprocessOptions:
    """전처리 옵션."""

    target_size: tuple[int, int] = TARGET_SIZE
    keep_aspect: bool = True  # True: 종횡비 유지(letterbox), False: 강제 리사이즈
    clahe: bool = True
    clahe_clip_limit: float = 2.0
    clahe_grid_size: tuple[int, int] = (8, 8)


def resize_letterbox(
    image: np.ndarray,
    target_size: tuple[int, int] = TARGET_SIZE,
    pad_color: tuple[int, int, int] = (0, 0, 0),
) -> np.ndarray:
    """종횡비를 유지한 채 target_size 안에 이미지를 맞춘다 (빈 영역은 pad_color)."""
    target_width, target_height = target_size
    height, width = image.shape[:2]
    scale = min(target_width / width, target_height / height)
    new_width = max(1, int(round(width * scale)))
    new_height = max(1, int(round(height * scale)))
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    resized = cv2.resize(image, (new_width, new_height), interpolation=interpolation)
    canvas = np.full((target_height, target_width, image.shape[2]), pad_color, dtype=image.dtype)
    x0 = (target_width - new_width) // 2
    y0 = (target_height - new_height) // 2
    canvas[y0 : y0 + new_height, x0 : x0 + new_width] = resized
    return canvas


def apply_clahe(
    image_bgr: np.ndarray,
    clip_limit: float = 2.0,
    grid_size: tuple[int, int] = (8, 8),
) -> np.ndarray:
    """LAB 색공간의 L 채널에 CLAHE를 적용해 조도 불균형을 보정한다."""
    lab = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB)
    lightness, a_channel, b_channel = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=grid_size)
    merged = cv2.merge((clahe.apply(lightness), a_channel, b_channel))
    return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)


def compute_homography(src_points: np.ndarray, dst_points: np.ndarray) -> np.ndarray:
    """바닥 위 4개 대응점(원본 → 정사투영)으로 3×3 투영 행렬을 계산한다."""
    src = np.asarray(src_points, dtype=np.float32)
    dst = np.asarray(dst_points, dtype=np.float32)
    if src.shape != (4, 2) or dst.shape != (4, 2):
        raise ValueError("Homography 계산에는 4개의 (x, y) 대응점이 필요합니다.")
    return cv2.getPerspectiveTransform(src, dst)


def apply_homography(
    image: np.ndarray,
    matrix: np.ndarray,
    output_size: tuple[int, int] | None = None,
) -> np.ndarray:
    """투영 행렬을 적용해 바닥 평면 정사투영 이미지로 변환한다."""
    homography = np.asarray(matrix, dtype=np.float64)
    if homography.shape != (3, 3) or not np.isfinite(homography).all():
        raise ValueError("Homography 행렬은 유한한 3×3 행렬이어야 합니다.")
    width, height = output_size or (image.shape[1], image.shape[0])
    return cv2.warpPerspective(
        image,
        homography,
        (width, height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
    )


def preprocess(
    image: np.ndarray,
    options: PreprocessOptions | None = None,
    homography: np.ndarray | None = None,
) -> np.ndarray:
    """원본 프레임 → 판정 기준 이미지.

    1) 해상도 정규화 (기본 1280×720)
    2) Homography 평면 보정 (선택)
    3) CLAHE 조도 보정 (선택)
    """
    if image is None or image.ndim != 3:
        raise ValueError("전처리 대상 이미지가 올바르지 않습니다.")
    options = options or PreprocessOptions()
    target_width, target_height = options.target_size

    if options.keep_aspect:
        result = resize_letterbox(image, options.target_size)
    else:
        result = cv2.resize(image, options.target_size, interpolation=cv2.INTER_AREA)

    if homography is not None:
        result = apply_homography(result, homography, (target_width, target_height))
    if options.clahe:
        result = apply_clahe(result, options.clahe_clip_limit, options.clahe_grid_size)
    return result
