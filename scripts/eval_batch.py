#!/usr/bin/env python3
"""종단 판정 일괄 평가 (기획서 9장).

라벨 JSON이 있는 이미지 폴더를 일괄 판정해 탐지 Precision/Recall과
종단 판정 혼동행렬(미탐률·오탐률)을 계산한다.

라벨 형식 (scripts/synth_copy_paste.py가 생성하는 <stem>.json):
    {
      "image": "x.jpg",
      "zones": [{"name": "...", "zone_type": "KEEP_IN", "polygon": [[x, y], ...]}],
      "objects": [{"class": "suitcase", "bbox": [x1, y1, x2, y2],
                   "zones": [{"zone": "...", "expected_status": "VIOLATION"}]}]
    }

사용:
    python scripts/eval_batch.py --images data/eval_real --report storage/eval_report.json
    python scripts/eval_batch.py --images data/samples            # 데모 샘플 동작 확인

주의: data/samples 는 합성 데모 데이터이므로 인수 평가 결과로 사용할 수 없다.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.detector import YoloDetector  # noqa: E402
from core.types import Detection, Status, Zone, canonical_class  # noqa: E402
from core.zone_judge import judge  # noqa: E402
from edge.preprocess import PreprocessOptions, preprocess  # noqa: E402

IOU_THRESHOLD = 0.5
#: MVP 인수 기준 (기획서 9장)
ACCEPT_RECALL = 0.80
ACCEPT_FN_RATE = 0.15


def iou(a: list[float], b: tuple[float, float, float, float]) -> float:
    x1 = max(a[0], b[0])
    y1 = max(a[1], b[1])
    x2 = min(a[2], b[2])
    y2 = min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def load_zones(label: dict) -> list[Zone]:
    return [
        Zone(zone_type=zone["zone_type"], polygon=tuple(tuple(p) for p in zone["polygon"]), name=zone["name"])
        for zone in label.get("zones", [])
    ]


def evaluate_image(image_path: Path, label: dict, detector: YoloDetector, options: PreprocessOptions) -> dict:
    image = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"이미지를 읽을 수 없습니다: {image_path}")
    processed = preprocess(image, options)
    detections: list[Detection] = detector.detect(processed)
    zones = load_zones(label)
    judgement = judge(zones, detections)

    violated_detections = {
        id(finding.detection) for finding in judgement.findings if finding.status is Status.VIOLATION
    }

    # 탐지 매칭 (클래스 일치 + IoU ≥ 0.5, 그리디)
    matched_detection: dict[int, int] = {}
    used: set[int] = set()
    for gt_index, gt in enumerate(label.get("objects", [])):
        best_index, best_iou = -1, IOU_THRESHOLD
        for det_index, detection in enumerate(detections):
            if det_index in used or canonical_class(detection.class_name) != canonical_class(gt["class"]):
                continue
            score = iou(gt["bbox"], detection.bbox)
            if score >= best_iou:
                best_index, best_iou = det_index, score
        if best_index >= 0:
            matched_detection[gt_index] = best_index
            used.add(best_index)

    tp = len(matched_detection)
    fp = len(detections) - tp
    fn = len(label.get("objects", [])) - tp

    # 종단 판정 (객체 단위): 정답이 위반인지, 예측이 위반인지
    end_to_end = {"tp": 0, "fn": 0, "fp": 0, "tn": 0}
    for gt_index, gt in enumerate(label.get("objects", [])):
        gt_violation = any(zone["expected_status"] == "VIOLATION" for zone in gt.get("zones", []))
        det_index = matched_detection.get(gt_index)
        pred_violation = det_index is not None and id(detections[det_index]) in violated_detections
        key = ("tp" if pred_violation else "fn") if gt_violation else ("fp" if pred_violation else "tn")
        end_to_end[key] += 1
    # 정답에 없는 탐지가 위반을 일으킨 경우도 오탐으로 센다
    for det_index, detection in enumerate(detections):
        if det_index not in used and id(detection) in violated_detections:
            end_to_end["fp"] += 1

    return {
        "image": image_path.name,
        "objects": len(label.get("objects", [])),
        "detections": len(detections),
        "detection": {"tp": tp, "fp": fp, "fn": fn},
        "end_to_end": end_to_end,
        "overall_status": judgement.overall_status.value,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="종단 판정 일괄 평가")
    parser.add_argument("--images", type=Path, required=True, help="이미지와同名 .json 라벨이 있는 폴더")
    parser.add_argument("--model", default="models/yolov8n.pt")
    parser.add_argument("--conf", type=float, default=0.40)
    parser.add_argument("--report", type=Path, help="결과 JSON 저장 경로")
    args = parser.parse_args()

    label_paths = sorted(args.images.glob("*.json"))
    label_paths = [path for path in label_paths if path.name != "classes.txt"]
    if not label_paths:
        print(f"라벨 JSON이 없습니다: {args.images}")
        return 1

    detector = YoloDetector(args.model)
    options = PreprocessOptions()

    per_image = []
    totals = {"tp": 0, "fp": 0, "fn": 0}
    end_to_end = {"tp": 0, "fn": 0, "fp": 0, "tn": 0}
    for label_path in label_paths:
        label = json.loads(label_path.read_text(encoding="utf-8"))
        image_path = args.images / label.get("image", f"{label_path.stem}.jpg")
        if not image_path.is_file():
            print(f"[skip] 이미지 없음: {image_path}")
            continue
        result = evaluate_image(image_path, label, detector, options)
        per_image.append(result)
        for key in totals:
            totals[key] += result["detection"][key]
        for key in end_to_end:
            end_to_end[key] += result["end_to_end"][key]
        print(
            f"{result['image']:28s} objects={result['objects']} detections={result['detections']} "
            f"det(TP/FP/FN)={result['detection']['tp']}/{result['detection']['fp']}/{result['detection']['fn']} "
            f"e2e(TP/FN/FP/TN)={result['end_to_end']['tp']}/{result['end_to_end']['fn']}/"
            f"{result['end_to_end']['fp']}/{result['end_to_end']['tn']}"
        )

    precision = totals["tp"] / (totals["tp"] + totals["fp"]) if totals["tp"] + totals["fp"] else 0.0
    recall = totals["tp"] / (totals["tp"] + totals["fn"]) if totals["tp"] + totals["fn"] else 0.0
    fn_rate = end_to_end["fn"] / (end_to_end["tp"] + end_to_end["fn"]) if end_to_end["tp"] + end_to_end["fn"] else 0.0
    fp_rate = (
        end_to_end["fp"] / (end_to_end["fp"] + end_to_end["tn"]) if end_to_end["fp"] + end_to_end["tn"] else 0.0
    )

    summary = {
        "images": len(per_image),
        "detection": {**totals, "precision": round(precision, 4), "recall": round(recall, 4)},
        "end_to_end": {**end_to_end, "false_negative_rate": round(fn_rate, 4), "false_positive_rate": round(fp_rate, 4)},
        "acceptance": {
            "recall_ge_0.80": recall >= ACCEPT_RECALL,
            "false_negative_rate_le_0.15": fn_rate <= ACCEPT_FN_RATE,
        },
        "per_image": per_image,
    }

    print("\n=== 요약 ===")
    print(f"이미지 {summary['images']}장")
    print(f"탐지   Precision {precision:.3f} / Recall {recall:.3f}  (기준 Recall ≥ {ACCEPT_RECALL})")
    print(f"종단   미탐률(FNR) {fn_rate:.3f} / 오탐률(FPR) {fp_rate:.3f}  (기준 FNR ≤ {ACCEPT_FN_RATE})")
    if args.images.resolve() == (ROOT / "data" / "samples").resolve():
        print("주의: 합성 데모 샘플 기준 결과입니다. 인수 평가에는 100% 실촬영 data/eval_real 을 사용하세요.")

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"리포트 저장: {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
