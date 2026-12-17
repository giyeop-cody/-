"""전처리 모듈 테스트."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from edge.preprocess import (
    TARGET_SIZE,
    PreprocessOptions,
    apply_clahe,
    apply_homography,
    compute_homography,
    preprocess,
    resize_letterbox,
)


def test_resize_letterbox_keeps_aspect_and_pads() -> None:
    image = np.full((768, 1376, 3), 255, np.uint8)

    result = resize_letterbox(image, TARGET_SIZE)

    assert result.shape == (720, 1280, 3)
    # 1376×768 → 배율 0.930 → 1280×714 → 위아래 3px씩 패딩
    assert result[0].max() == 0
    assert result[-1].max() == 0
    assert result[10].min() == 255


def test_resize_letterbox_no_padding_for_matching_aspect() -> None:
    image = np.full((1080, 1920, 3), 200, np.uint8)

    result = resize_letterbox(image, TARGET_SIZE)

    assert result.shape == (720, 1280, 3)
    assert result.min() == 200


def test_apply_clahe_increases_local_contrast() -> None:
    gradient = np.linspace(40, 90, 256, dtype=np.uint8)
    image = np.tile(gradient, (256, 1))
    image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    image[:, 100:140] += 12  # 국소적으로 밝은 띠

    result = apply_clahe(image)

    before = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32).std()
    after = cv2.cvtColor(result, cv2.COLOR_BGR2GRAY).astype(np.float32).std()
    assert after > before
    assert result.shape == image.shape


def test_homography_maps_floor_points_to_rectangle() -> None:
    image = np.zeros((720, 1280, 3), np.uint8)
    src = np.array([[200, 300], [800, 280], [900, 600], [100, 620]], np.float32)
    dst = np.array([[100, 100], [700, 100], [700, 500], [100, 500]], np.float32)
    for x, y in src:
        cv2.circle(image, (int(x), int(y)), 6, (255, 255, 255), -1)

    matrix = compute_homography(src, dst)
    warped = apply_homography(image, matrix, (800, 600))

    assert matrix.shape == (3, 3)
    for x, y in dst:
        assert warped[int(y), int(x)].max() > 128


def test_homography_validation() -> None:
    with pytest.raises(ValueError):
        compute_homography([[0, 0], [1, 0], [1, 1]], [[0, 0], [1, 0], [1, 1], [0, 1]])
    with pytest.raises(ValueError):
        apply_homography(np.zeros((10, 10, 3), np.uint8), np.eye(2))


def test_preprocess_default_options() -> None:
    image = np.full((480, 640, 3), 120, np.uint8)

    result = preprocess(image)

    assert result.shape == (720, 1280, 3)
    assert result.dtype == np.uint8


def test_preprocess_stretch_and_clahe_toggle() -> None:
    image = np.full((480, 640, 3), 120, np.uint8)

    stretched = preprocess(image, PreprocessOptions(keep_aspect=False, clahe=False))
    plain = preprocess(image, PreprocessOptions(keep_aspect=False, clahe=False))

    assert stretched.shape == (720, 1280, 3)
    assert np.array_equal(stretched, plain)  # 결정적 처리


def test_preprocess_with_homography_changes_image() -> None:
    image = np.zeros((720, 1280, 3), np.uint8)
    cv2.rectangle(image, (300, 300), (500, 500), (255, 255, 255), -1)
    matrix = compute_homography(
        [[300, 300], [500, 300], [500, 500], [300, 500]],
        [[100, 100], [600, 100], [600, 400], [100, 400]],
    )

    result = preprocess(image, PreprocessOptions(clahe=False), homography=matrix)

    assert result.shape == (720, 1280, 3)
    assert result[300, 350].max() > 200
    assert not np.array_equal(result, image)


def test_preprocess_rejects_invalid_image() -> None:
    with pytest.raises(ValueError):
        preprocess(None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        preprocess(np.zeros((10, 10), np.uint8))
