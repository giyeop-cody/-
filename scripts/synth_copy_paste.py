#!/usr/bin/env python3
"""Copy-Paste 합성 데이터 생성기 (기획서 8.2).

바닥 배경 이미지 위에 누끼 처리된 객체(RGBA PNG)를 합성하고, 합성 좌표를 알고 있으므로
BBox·접지점(foot_point)·구역 포함 여부 라벨을 코드로 자동 생성한다.

사용:
    # 데모용 고정 배치 샘플 (data/samples/)
    python scripts/synth_copy_paste.py --preset demo

    # 무작위 합성 데이터 N장 (data/synthetic/)
    python scripts/synth_copy_paste.py --count 100 --seed 42

출력 (이미지 1장당):
    <stem>.jpg   합성 이미지 (1280×720)
    <stem>.json  객체별 BBox·접지점·구역별 기대 판정
    <stem>.txt   YOLO 형식 라벨 (class cx cy w h, 정규화)
    classes.txt  클래스 인덱스 정의
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.types import Zone, canonical_class  # noqa: E402
from core.zone_judge import build_zone_polygon, judge_point, zone_from_normalized  # noqa: E402

ASSETS_DIR = ROOT / "data" / "assets"
CANONICAL_SIZE = (1280, 720)
#: 원근 배율 1.0일 때의 클래스별 객체 높이(px)
REFERENCE_HEIGHTS = {"suitcase": 230, "box": 170, "bottle": 95}
DEFAULT_REFERENCE_HEIGHT = 150
#: 바닥으로 간주하는 세로 범위(px) — 원근 배율 계산에 사용
FLOOR_Y_RANGE = (300, 700)
SHADOW_ALPHA = 0.4


@dataclass(frozen=True)
class Cutout:
    """누끼 처리된 객체."""

    class_name: str
    image: np.ndarray  # BGRA


@dataclass(frozen=True)
class Placement:
    """객체 배치 명세."""

    class_name: str
    foot: tuple[float, float]  # 접지점 (x, y)
    flip: bool = False
    height: float | None = None  # None이면 원근 규칙으로 자동 결정


#: 데모용 고정 배치 (기획서 UC-1, UC-2 시연)
DEMO_PRESETS: dict[str, list[Placement]] = {
    "sample_01_normal": [Placement("suitcase", (520, 400)), Placement("bottle", (660, 430))],
    "sample_02_outside": [Placement("suitcase", (330, 610))],
    "sample_03_forbidden": [Placement("bottle", (1040, 640), height=160)],
    "sample_04_boundary": [Placement("suitcase", (776, 420))],
    "sample_05_mixed": [Placement("suitcase", (330, 610), flip=True), Placement("bottle", (1040, 640), height=160)],
}


def perspective_scale(y: float) -> float:
    """카메라에 가까울수록(화면 아래쪽일수록) 객체를 크게 보이게 하는 배율."""
    y0, y1 = FLOOR_Y_RANGE
    return 0.85 + 0.45 * float(np.clip((y - y0) / (y1 - y0), 0.0, 1.0))


def load_cutouts() -> dict[str, Cutout]:
    cutouts: dict[str, Cutout] = {}
    for path in sorted((ASSETS_DIR / "objects").glob("*.png")):
        if path.stem.endswith("_src"):
            continue
        image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if image is None or image.ndim != 3 or image.shape[2] != 4:
            print(f"[skip] RGBA 누끼가 아님: {path}")
            continue
        cutouts[path.stem] = Cutout(class_name=path.stem, image=image)
    if not cutouts:
        raise SystemExit("객체 누끼가 없습니다. 먼저 scripts/prepare_assets.py를 실행하세요.")
    return cutouts


def load_backgrounds() -> list[tuple[str, np.ndarray, list[Zone]]]:
    """배경 이미지와 구역 정의(동명 JSON 사이드카)를 읽는다."""
    backgrounds = []
    for path in sorted((ASSETS_DIR / "backgrounds").glob("*.jpg")):
        image = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if image is None:
            continue
        if (image.shape[1], image.shape[0]) != CANONICAL_SIZE:
            image = cv2.resize(image, CANONICAL_SIZE, interpolation=cv2.INTER_AREA)
        zones: list[Zone] = []
        sidecar = path.with_suffix(".json")
        if sidecar.is_file():
            data = json.loads(sidecar.read_text(encoding="utf-8"))
            for zone in data.get("zones", []):
                zones.append(
                    zone_from_normalized(
                        zone["zone_type"],
                        zone["polygon"],
                        CANONICAL_SIZE[0],
                        CANONICAL_SIZE[1],
                        name=zone["name"],
                        target_classes=zone.get("target_classes", []),
                    )
                )
        backgrounds.append((path.stem, image, zones))
    if not backgrounds:
        raise SystemExit("배경 이미지가 없습니다.")
    return backgrounds


def _jitter(obj: np.ndarray, rng: random.Random) -> np.ndarray:
    """합성 경계의 인공적인 느낌을 줄이기 위한 가벼운 블러·조도 변화."""
    result = obj.copy()
    gain = 1.0 + rng.uniform(-0.12, 0.12)
    bias = rng.uniform(-10.0, 10.0)
    result[:, :, :3] = np.clip(result[:, :, :3].astype(np.float32) * gain + bias, 0, 255).astype(np.uint8)
    if rng.random() < 0.4:
        sigma = rng.uniform(0.6, 1.2)
        result[:, :, :3] = cv2.GaussianBlur(result[:, :, :3], (0, 0), sigma)
    return result


def _draw_shadow(canvas: np.ndarray, foot: tuple[float, float], width: int, height: int) -> None:
    """객체 하단에 타원형 반투명 그림자를 덧그린다."""
    overlay = canvas.copy()
    center = (int(round(foot[0])), int(round(foot[1] - height * 0.03)))
    axes = (int(width * 0.55), max(3, int(height * 0.07)))
    cv2.ellipse(overlay, center, axes, 0, 0, 360, (0, 0, 0), -1, cv2.LINE_AA)
    overlay = cv2.GaussianBlur(overlay, (0, 0), max(1.0, width * 0.03))
    cv2.addWeighted(overlay, SHADOW_ALPHA, canvas, 1 - SHADOW_ALPHA, 0, dst=canvas)


def paste_object(
    canvas: np.ndarray,
    cutout: Cutout,
    placement: Placement,
    rng: random.Random,
    jitter: bool = True,
) -> tuple[tuple[float, float, float, float], tuple[float, float]]:
    """객체를 합성하고 (BBox, 접지점)을 반환한다."""
    src = cutout.image[:, ::-1] if placement.flip else cutout.image
    reference = REFERENCE_HEIGHTS.get(cutout.class_name, DEFAULT_REFERENCE_HEIGHT)
    height = placement.height or reference * perspective_scale(placement.foot[1])
    scale = height / src.shape[0]
    width = max(1, int(round(src.shape[1] * scale)))
    height = max(1, int(round(height)))
    obj = cv2.resize(src, (width, height), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    if jitter:
        obj = _jitter(obj, rng)

    x0 = int(round(placement.foot[0] - width / 2))
    y0 = int(round(placement.foot[1] - height))
    _draw_shadow(canvas, placement.foot, width, height)

    # 화면 밖으로 벗어난 부분은 잘라낸다
    canvas_h, canvas_w = canvas.shape[:2]
    sx0, sy0 = max(0, -x0), max(0, -y0)
    sx1, sy1 = min(width, canvas_w - x0), min(height, canvas_h - y0)
    if sx1 <= sx0 or sy1 <= sy0:
        raise ValueError(f"객체가 화면 밖입니다: {placement}")

    alpha = obj[sy0:sy1, sx0:sx1, 3:4].astype(np.float32) / 255.0
    roi = canvas[y0 + sy0 : y0 + sy1, x0 + sx0 : x0 + sx1].astype(np.float32)
    canvas[y0 + sy0 : y0 + sy1, x0 + sx0 : x0 + sx1] = (
        obj[sy0:sy1, sx0:sx1, :3] * alpha + roi * (1.0 - alpha)
    ).astype(np.uint8)
    return (x0, y0, x0 + width, y0 + height), (x0 + width / 2.0, y0 + height)


def label_object(class_name: str, bbox: tuple, foot: tuple, zones: list[Zone]) -> dict:
    """합성 좌표로부터 BBox·접지점·구역별 기대 판정을 생성한다.

    판정 엔진과 동일하게, 구역의 감시 대상 클래스가 아닌 객체는 해당 구역의 라벨을 만들지 않는다.
    """
    per_zone = []
    for zone in zones:
        targets = {canonical_class(name) for name in zone.target_classes}
        if targets and canonical_class(class_name) not in targets:
            continue
        result = judge_point(build_zone_polygon(zone.polygon), foot, zone.zone_type, zone.buffer_px)
        per_zone.append(
            {
                "zone": zone.name,
                "zone_type": zone.zone_type.value,
                "inside": result.inside,
                "distance_px": round(result.distance_px, 1),
                "expected_status": result.status.value,
            }
        )
    return {
        "class": class_name,
        "bbox": [round(float(value), 1) for value in bbox],
        "foot_point": [round(float(foot[0]), 1), round(float(foot[1]), 1)],
        "zones": per_zone,
    }


def synthesize(
    background: np.ndarray,
    zones: list[Zone],
    placements: list[Placement],
    cutouts: dict[str, Cutout],
    rng: random.Random,
    jitter: bool = True,
) -> tuple[np.ndarray, list[dict]]:
    """배경 위에 객체를 합성하고 라벨 목록을 반환한다."""
    canvas = background.copy()
    labels = []
    for placement in sorted(placements, key=lambda p: p.foot[1]):  # 가까운 객체를 나중에 붙인다
        bbox, foot = paste_object(canvas, cutouts[placement.class_name], placement, rng, jitter)
        labels.append(label_object(placement.class_name, bbox, foot, zones))
    return canvas, labels


def write_outputs(out_dir: Path, stem: str, image: np.ndarray, labels: list[dict], zones: list[Zone]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    height, width = image.shape[:2]
    cv2.imwrite(str(out_dir / f"{stem}.jpg"), image, [cv2.IMWRITE_JPEG_QUALITY, 92])

    classes = sorted({label["class"] for label in labels})
    class_index = {name: index for index, name in enumerate(classes)}
    yolo_lines = []
    for label in labels:
        x1, y1, x2, y2 = label["bbox"]
        yolo_lines.append(
            f"{class_index[label['class']]} {(x1 + x2) / 2 / width:.6f} {(y1 + y2) / 2 / height:.6f} "
            f"{(x2 - x1) / width:.6f} {(y2 - y1) / height:.6f}"
        )
    (out_dir / f"{stem}.txt").write_text("\n".join(yolo_lines) + "\n", encoding="utf-8")
    (out_dir / "classes.txt").write_text("\n".join(classes) + "\n", encoding="utf-8")

    document = {
        "image": f"{stem}.jpg",
        "size": [width, height],
        "zones": [
            {"name": zone.name, "zone_type": zone.zone_type.value, "polygon": [list(p) for p in zone.polygon]}
            for zone in zones
        ],
        "objects": labels,
    }
    (out_dir / f"{stem}.json").write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")


def random_placements(cutouts: dict[str, Cutout], rng: random.Random, count: int) -> list[Placement]:
    placements: list[Placement] = []
    names = sorted(cutouts)
    attempts = 0
    while len(placements) < count and attempts < 300:
        attempts += 1
        x = rng.uniform(90, 1190)
        y = rng.uniform(*FLOOR_Y_RANGE)
        if any(abs(x - p.foot[0]) < 150 and abs(y - p.foot[1]) < 60 for p in placements):
            continue
        placements.append(Placement(rng.choice(names), (x, y), flip=rng.random() < 0.5))
    return placements


def main() -> int:
    parser = argparse.ArgumentParser(description="Copy-Paste 합성 데이터 생성기")
    parser.add_argument("--preset", choices=["demo"], help="고정 배치 데모 샘플 생성")
    parser.add_argument("--count", type=int, default=0, help="무작위 합성 이미지 장수")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--min-objects", type=int, default=1)
    parser.add_argument("--max-objects", type=int, default=4)
    parser.add_argument("--out", type=Path, help="출력 디렉터리 (기본: preset=demo → data/samples, 그 외 data/synthetic)")
    args = parser.parse_args()

    if not args.preset and args.count <= 0:
        parser.error("--preset 또는 --count 중 하나를 지정하세요.")

    rng = random.Random(args.seed)
    cutouts = load_cutouts()
    backgrounds = load_backgrounds()
    out_dir = args.out or (ROOT / "data" / "samples" if args.preset else ROOT / "data" / "synthetic")

    if args.preset == "demo":
        name, background, zones = backgrounds[0]
        for stem, placements in DEMO_PRESETS.items():
            image, labels = synthesize(background, zones, placements, cutouts, rng, jitter=False)
            write_outputs(out_dir, stem, image, labels, zones)
            statuses = [zone["expected_status"] for label in labels for zone in label["zones"]]
            print(f"[demo] {stem}.jpg  objects={len(labels)}  expected={statuses}")
        return 0

    for index in range(1, args.count + 1):
        name, background, zones = backgrounds[(index - 1) % len(backgrounds)]
        count = rng.randint(args.min_objects, args.max_objects)
        placements = random_placements(cutouts, rng, count)
        image, labels = synthesize(background, zones, placements, cutouts, rng)
        write_outputs(out_dir, f"synth_{index:04d}", image, labels, zones)
        if index % 20 == 0 or index == args.count:
            print(f"[synthetic] {index}/{args.count}")

    print(f"완료: {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
