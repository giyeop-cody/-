"""백엔드 API 통합 테스트.

Stub 탐지기(MockDetector)를 주입하므로 모델 가중치 없이 실행된다.
"""

from __future__ import annotations

import base64
from datetime import date, datetime

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.config import Settings
from backend.main import create_app
from backend.models import Detection as DetectionModel
from backend.models import Inspection, Violation
from backend.models import Zone as ZoneModel
from core.detector import MockDetector
from core.types import Detection

KEEP_IN_POLYGON = [[0.2, 0.2], [0.6, 0.2], [0.6, 0.7], [0.2, 0.7]]
INSIDE = Detection("suitcase", 0.91, (400, 200, 520, 420))  # 접지점 (460, 420): 구역 내부
OUTSIDE = Detection("suitcase", 0.88, (900, 200, 1020, 420))  # 접지점 (960, 420): 구역 외부
NEAR_LINE = Detection("suitcase", 0.77, (712, 200, 832, 420))  # 접지점 (772, 420): 경계선에서 4px


def _jpeg(width: int = 640, height: int = 480, color: tuple[int, int, int] = (30, 30, 30)) -> bytes:
    ok, buffer = cv2.imencode(".jpg", np.full((height, width, 3), color, np.uint8))
    assert ok
    return buffer.tobytes()


@pytest.fixture
def detector() -> MockDetector:
    return MockDetector()


@pytest.fixture
def client(tmp_path, detector):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        storage_dir=tmp_path / "storage",
        enable_scheduler=False,
        frontend_dist=tmp_path / "dist",
    )
    app = create_app(settings, detector=detector)
    with TestClient(app) as test_client:
        test_client.app_settings = settings
        yield test_client


def _create_camera(client: TestClient, name: str = "작업장_01", **kwargs) -> dict:
    response = client.post("/api/cameras", json={"name": name, **kwargs})
    assert response.status_code == 201, response.text
    return response.json()


def _create_zone(
    client: TestClient,
    camera_id: int,
    name: str = "적재구역",
    zone_type: str = "KEEP_IN",
    polygon: list | str | None = None,
    target_classes: list[str] | None = None,
) -> dict:
    response = client.post(
        "/api/zones",
        json={
            "camera_id": camera_id,
            "name": name,
            "zone_type": zone_type,
            "polygon_json": KEEP_IN_POLYGON if polygon is None else polygon,
            "target_classes": ["box"] if target_classes is None else target_classes,
        },
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


def _upload(client: TestClient, camera_id: int, detector: MockDetector, detections: list[Detection]) -> dict:
    detector.detections = detections
    response = client.post(
        "/api/inspections/upload",
        files={"file": ("frame.jpg", _jpeg(), "image/jpeg")},
        data={"camera_id": str(camera_id)},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _edge_payload(
    camera_id: int,
    zone_id: int,
    *,
    inspected_at: str | None = None,
    overall_status: str = "VIOLATION",
    detections: list[dict] | None = None,
    violations: list[dict] | None = None,
    include_raw: bool = True,
) -> dict:
    payload = {
        "camera_id": camera_id,
        "inspected_at": inspected_at,
        "trigger_type": "SCHEDULED",
        "overall_status": overall_status,
        "inference_ms": 120,
        "detections": detections
        if detections is not None
        else [{"class_name": "suitcase", "confidence": 0.9, "bbox": [900, 200, 1020, 420]}],
        "violations": violations
        if violations is not None
        else [{"zone_id": zone_id, "detection_index": 0, "violation_type": "OUTSIDE_ALLOWED_ZONE"}],
        "result_image_b64": base64.b64encode(_jpeg(color=(0, 200, 0))).decode("ascii"),
    }
    if include_raw:
        payload["raw_image_b64"] = base64.b64encode(_jpeg()).decode("ascii")
    return payload


def _count(client: TestClient, model) -> int:
    with client.app.state.session_factory() as db:
        return db.scalar(select(func.count(model.id))) or 0


# ---------------------------------------------------------------------------
# 헬스 · 카메라
# ---------------------------------------------------------------------------


def test_health(client: TestClient) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["scheduler"] is False
    assert body["database"] == "sqlite"


def test_create_camera_defaults_to_upload(client: TestClient) -> None:
    camera = _create_camera(client, "작업장_01")

    assert camera["source_type"] == "UPLOAD"
    assert camera["status"] == "ACTIVE"
    assert camera["poll_interval_sec"] == 30
    assert camera["rtsp_url"] is None
    assert camera["zone_count"] == 0
    assert camera["last_inspected_at"] is None


def test_rtsp_camera_requires_url(client: TestClient) -> None:
    assert client.post("/api/cameras", json={"name": "cam", "source_type": "RTSP"}).status_code == 422

    camera = _create_camera(client, "모의_RTSP", rtsp_url="rtsp://127.0.0.1:8554/cam1", poll_interval_sec=10)

    assert camera["source_type"] == "RTSP"
    assert camera["rtsp_url"].endswith("/cam1")
    assert camera["poll_interval_sec"] == 10


def test_camera_update_and_delete(client: TestClient) -> None:
    camera = _create_camera(client)
    camera_id = camera["id"]

    response = client.patch(f"/api/cameras/{camera_id}", json={"status": "INACTIVE", "poll_interval_sec": 60})
    assert response.status_code == 200
    assert response.json()["status"] == "INACTIVE"
    assert response.json()["poll_interval_sec"] == 60

    assert client.patch(f"/api/cameras/{camera_id}", json={"poll_interval_sec": 1}).status_code == 422
    assert client.patch(f"/api/cameras/{camera_id}", json={"homography": [[1, 0, 0], [0, 1, 0]]}).status_code == 422

    response = client.patch(
        f"/api/cameras/{camera_id}",
        json={"homography": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]},
    )
    assert response.json()["homography"] == [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]

    assert client.patch("/api/cameras/999", json={"status": "ACTIVE"}).status_code == 404
    assert client.delete(f"/api/cameras/{camera_id}").status_code == 204
    assert client.get(f"/api/cameras/{camera_id}").status_code == 404


def test_delete_camera_cascades(client: TestClient, detector: MockDetector) -> None:
    camera = _create_camera(client)
    _create_zone(client, camera["id"])
    _upload(client, camera["id"], detector, [OUTSIDE])
    assert _count(client, Violation) == 1

    assert client.delete(f"/api/cameras/{camera['id']}").status_code == 204

    assert _count(client, ZoneModel) == 0
    assert _count(client, Inspection) == 0
    assert _count(client, DetectionModel) == 0
    assert _count(client, Violation) == 0


# ---------------------------------------------------------------------------
# 구역
# ---------------------------------------------------------------------------


def test_zone_upsert_and_list(client: TestClient) -> None:
    camera = _create_camera(client)
    zone = _create_zone(client, camera["id"])

    assert zone["zone_type"] == "KEEP_IN"
    assert zone["target_classes"] == ["box"]
    assert zone["buffer_px"] == 8
    assert zone["is_active"] is True

    # 같은 카메라·같은 이름 → 수정 (201이 아닌 200, 동일 ID)
    response = client.post(
        "/api/zones",
        json={
            "camera_id": camera["id"],
            "name": "적재구역",
            "zone_type": "KEEP_IN",
            "polygon_json": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]],
            "target_classes": ["box", "bottle"],
            "buffer_px": 12,
        },
    )
    assert response.status_code == 200
    assert response.json()["id"] == zone["id"]
    assert response.json()["buffer_px"] == 12
    assert response.json()["target_classes"] == ["box", "bottle"]

    zones = client.get("/api/zones", params={"camera_id": camera["id"]}).json()
    assert len(zones) == 1
    assert client.get("/api/cameras").json()[0]["zone_count"] == 1


def test_zone_accepts_json_string_polygon(client: TestClient) -> None:
    camera = _create_camera(client)

    response = client.post(
        "/api/zones",
        json={
            "camera_id": camera["id"],
            "name": "통로",
            "zone_type": "KEEP_OUT",
            "polygon_json": "[[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]]",
        },
    )

    assert response.status_code == 201
    assert response.json()["polygon_json"] == [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]]


@pytest.mark.parametrize(
    "polygon",
    [
        [[0.1, 0.1], [0.5, 0.5]],  # 2점
        [[0.1, 0.1], [0.5, 0.1], [1.5, 0.5]],  # 범위 초과
        [[0.1, 0.1], [0.5, 0.5], [0.5, 0.1], [0.1, 0.5]],  # 자기 교차
        "not-json",
    ],
)
def test_zone_rejects_invalid_polygon(client: TestClient, polygon) -> None:
    camera = _create_camera(client)

    response = client.post(
        "/api/zones",
        json={"camera_id": camera["id"], "name": "bad", "zone_type": "KEEP_OUT", "polygon_json": polygon},
    )

    assert response.status_code == 422


def test_zone_update_by_id(client: TestClient) -> None:
    camera = _create_camera(client)
    zone = _create_zone(client, camera["id"], name="적재구역")
    other = _create_zone(client, camera["id"], name="통로", zone_type="KEEP_OUT")

    response = client.put(
        f"/api/zones/{zone['id']}",
        json={
            "camera_id": camera["id"],
            "name": "적재구역 A",
            "zone_type": "KEEP_IN",
            "polygon_json": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]],
            "target_classes": ["box", "bottle"],
            "buffer_px": 12,
        },
    )
    assert response.status_code == 200
    assert response.json()["name"] == "적재구역 A"
    assert response.json()["buffer_px"] == 12

    # 다른 구역과 이름이 겹치면 409
    conflict = client.put(
        f"/api/zones/{zone['id']}",
        json={"camera_id": camera["id"], "name": "통로", "zone_type": "KEEP_IN", "polygon_json": KEEP_IN_POLYGON},
    )
    assert conflict.status_code == 409

    invalid = client.put(
        f"/api/zones/{zone['id']}",
        json={"camera_id": camera["id"], "name": "적재구역 A", "zone_type": "KEEP_IN", "polygon_json": [[0.1, 0.1]]},
    )
    assert invalid.status_code == 422
    assert client.put("/api/zones/999", json={"camera_id": camera["id"], "name": "x", "zone_type": "KEEP_IN", "polygon_json": KEEP_IN_POLYGON}).status_code == 404
    assert other["id"] != zone["id"]


def test_zone_rejects_unknown_camera_and_type(client: TestClient) -> None:
    assert client.post(
        "/api/zones",
        json={"camera_id": 999, "name": "z", "zone_type": "KEEP_IN", "polygon_json": KEEP_IN_POLYGON},
    ).status_code == 404

    camera = _create_camera(client)
    assert client.post(
        "/api/zones",
        json={"camera_id": camera["id"], "name": "z", "zone_type": "KEEP_SIDE", "polygon_json": KEEP_IN_POLYGON},
    ).status_code == 422


def test_zone_delete_is_soft_when_history_exists(client: TestClient, detector: MockDetector) -> None:
    camera = _create_camera(client)
    used = _create_zone(client, camera["id"], name="적재구역")
    unused = _create_zone(client, camera["id"], name="미사용", zone_type="KEEP_OUT")
    _upload(client, camera["id"], detector, [OUTSIDE])

    response = client.delete(f"/api/zones/{used['id']}").json()
    assert response == {"deleted": False, "deactivated": True, "violation_history": 1}

    response = client.delete(f"/api/zones/{unused['id']}").json()
    assert response == {"deleted": True, "deactivated": False, "violation_history": 0}

    active = client.get("/api/zones", params={"camera_id": camera["id"]}).json()
    assert active == []
    all_zones = client.get("/api/zones", params={"camera_id": camera["id"], "include_inactive": True}).json()
    assert [zone["name"] for zone in all_zones] == ["적재구역"]
    assert all_zones[0]["is_active"] is False
    assert client.delete(f"/api/zones/{unused['id']}").status_code == 404


# ---------------------------------------------------------------------------
# 이미지 업로드 점검
# ---------------------------------------------------------------------------


def test_upload_normal(client: TestClient, detector: MockDetector) -> None:
    camera = _create_camera(client)
    _create_zone(client, camera["id"])

    result = _upload(client, camera["id"], detector, [INSIDE])

    assert result["overall_status"] == "NORMAL"
    assert result["violation_count"] == 0
    assert result["boundary_count"] == 0
    assert result["trigger_type"] == "MANUAL"
    assert result["violations"] == []
    assert len(result["detections"]) == 1
    assert result["detections"][0]["class_name"] == "suitcase"
    assert result["detections"][0]["foot_point"] == [460.0, 420.0]
    assert result["result_image_url"].startswith("/api/inspections/")
    assert result["raw_image_url"] is not None


def test_upload_violation(client: TestClient, detector: MockDetector) -> None:
    camera = _create_camera(client)
    _create_zone(client, camera["id"])

    result = _upload(client, camera["id"], detector, [OUTSIDE])

    assert result["overall_status"] == "VIOLATION"
    assert result["violation_count"] == 1
    assert result["boundary_count"] == 0
    assert len(result["violations"]) == 1
    violation = result["violations"][0]
    assert violation["violation_type"] == "OUTSIDE_ALLOWED_ZONE"
    assert violation["zone_name"] == "적재구역"
    assert violation["zone_type"] == "KEEP_IN"
    assert violation["class_name"] == "suitcase"
    assert violation["resolved"] is False
    assert violation["memo"] is None


def test_upload_boundary(client: TestClient, detector: MockDetector) -> None:
    camera = _create_camera(client)
    _create_zone(client, camera["id"])

    result = _upload(client, camera["id"], detector, [NEAR_LINE])

    assert result["overall_status"] == "BOUNDARY"
    assert result["violation_count"] == 0  # 경계 경고는 위반 건수에 포함하지 않는다
    assert result["boundary_count"] == 1
    assert result["violations"][0]["violation_type"] == "BOUNDARY"


def test_upload_keep_out_violation(client: TestClient, detector: MockDetector) -> None:
    camera = _create_camera(client)
    _create_zone(client, camera["id"], name="소화전 전면", zone_type="KEEP_OUT")

    result = _upload(client, camera["id"], detector, [INSIDE])

    assert result["overall_status"] == "VIOLATION"
    assert result["violations"][0]["violation_type"] == "INSIDE_FORBIDDEN_ZONE"
    assert result["violations"][0]["zone_type"] == "KEEP_OUT"


def test_upload_stores_but_does_not_judge_non_target_detections(client: TestClient, detector: MockDetector) -> None:
    camera = _create_camera(client)
    _create_zone(client, camera["id"])
    person = Detection("person", 0.95, (900, 100, 1000, 420))
    low_confidence = Detection("suitcase", 0.20, (900, 200, 1020, 420))

    result = _upload(client, camera["id"], detector, [person, low_confidence])

    assert result["overall_status"] == "NORMAL"
    assert len(result["detections"]) == 2  # 탐지 로그는 전부 적재
    assert result["violations"] == []


def test_upload_without_zones_is_normal(client: TestClient, detector: MockDetector) -> None:
    camera = _create_camera(client)

    result = _upload(client, camera["id"], detector, [OUTSIDE])

    assert result["overall_status"] == "NORMAL"
    assert result["violations"] == []


def test_upload_rejects_invalid_input(client: TestClient) -> None:
    camera = _create_camera(client)

    response = client.post(
        "/api/inspections/upload",
        files={"file": ("note.txt", b"not an image", "text/plain")},
        data={"camera_id": str(camera["id"])},
    )
    assert response.status_code == 400

    response = client.post(
        "/api/inspections/upload",
        files={"file": ("frame.jpg", _jpeg(), "image/jpeg")},
        data={"camera_id": "999"},
    )
    assert response.status_code == 404

    response = client.post("/api/inspections/upload", files={"file": ("frame.jpg", _jpeg(), "image/jpeg")})
    assert response.status_code == 422


def test_upload_persists_rows_and_files(client: TestClient, detector: MockDetector) -> None:
    camera = _create_camera(client)
    _create_zone(client, camera["id"], target_classes=["box", "bottle"])
    second = Detection("bottle", 0.7, (1000, 300, 1040, 460))

    result = _upload(client, camera["id"], detector, [OUTSIDE, second])

    assert _count(client, Inspection) == 1
    assert _count(client, DetectionModel) == 2
    assert _count(client, Violation) == 2  # 두 객체 모두 적재 구역 외부

    settings: Settings = client.app_settings
    day_dir = settings.storage_dir / "inspections" / datetime.now().strftime("%Y-%m-%d")
    assert (day_dir / f"insp_{result['id']:06d}_raw.jpg").is_file()
    assert (day_dir / f"insp_{result['id']:06d}_result.jpg").is_file()

    with client.app.state.session_factory() as db:
        inspection = db.get(Inspection, result["id"])
        assert inspection.camera_id == camera["id"]
        assert inspection.inference_ms is not None and inspection.inference_ms >= 0


# ---------------------------------------------------------------------------
# 엣지 수집
# ---------------------------------------------------------------------------


def test_edge_ingest(client: TestClient) -> None:
    camera = _create_camera(client)
    zone = _create_zone(client, camera["id"])

    response = client.post("/api/inspections/edge", json=_edge_payload(camera["id"], zone["id"]))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["overall_status"] == "VIOLATION"
    assert body["trigger_type"] == "SCHEDULED"
    assert body["inference_ms"] == 120
    assert body["violation_count"] == 1
    assert body["violations"][0]["zone_name"] == "적재구역"
    assert body["violations"][0]["class_name"] == "suitcase"
    assert body["detections"][0]["foot_point"] == [960.0, 420.0]  # 미전송 시 서버에서 계산
    assert body["raw_image_url"] is not None


def test_edge_boundary_is_not_counted_as_violation(client: TestClient) -> None:
    camera = _create_camera(client)
    zone = _create_zone(client, camera["id"])
    payload = _edge_payload(
        camera["id"],
        zone["id"],
        overall_status="BOUNDARY",
        violations=[{"zone_id": zone["id"], "detection_index": 0, "violation_type": "BOUNDARY"}],
    )

    body = client.post("/api/inspections/edge", json=payload).json()

    assert body["violation_count"] == 0
    assert body["boundary_count"] == 1


def test_edge_rejects_bad_references(client: TestClient) -> None:
    camera = _create_camera(client)
    other = _create_camera(client, "다른 카메라")
    zone = _create_zone(client, camera["id"])
    other_zone = _create_zone(client, other["id"], name="다른 구역")

    assert client.post("/api/inspections/edge", json=_edge_payload(999, zone["id"])).status_code == 404

    payload = _edge_payload(camera["id"], other_zone["id"])
    assert client.post("/api/inspections/edge", json=payload).status_code == 422

    payload = _edge_payload(
        camera["id"],
        zone["id"],
        violations=[{"zone_id": zone["id"], "detection_index": 3, "violation_type": "OUTSIDE_ALLOWED_ZONE"}],
    )
    assert client.post("/api/inspections/edge", json=payload).status_code == 422

    payload = _edge_payload(camera["id"], zone["id"])
    payload["result_image_b64"] = "!!!not-base64!!!"
    assert client.post("/api/inspections/edge", json=payload).status_code == 422

    payload = _edge_payload(camera["id"], zone["id"])
    del payload["result_image_b64"]
    assert client.post("/api/inspections/edge", json=payload).status_code == 422

    assert _count(client, Inspection) == 0


# ---------------------------------------------------------------------------
# 이력 조회
# ---------------------------------------------------------------------------


def test_list_filters_and_paging(client: TestClient) -> None:
    cam1 = _create_camera(client, "카메라1")
    cam2 = _create_camera(client, "카메라2")
    zone1 = _create_zone(client, cam1["id"])
    zone2 = _create_zone(client, cam2["id"], name="구역2")

    records = [
        (cam1["id"], zone1["id"], "2026-12-01T09:00:00", "VIOLATION"),
        (cam1["id"], zone1["id"], "2026-12-01T15:00:00", "NORMAL"),
        (cam1["id"], zone1["id"], "2026-12-02T09:00:00", "VIOLATION"),
        (cam1["id"], zone1["id"], "2026-12-03T09:00:00", "NORMAL"),
        (cam2["id"], zone2["id"], "2026-12-03T10:00:00", "VIOLATION"),
    ]
    for camera_id, zone_id, inspected_at, status in records:
        violations = (
            [{"zone_id": zone_id, "detection_index": 0, "violation_type": "OUTSIDE_ALLOWED_ZONE"}]
            if status == "VIOLATION"
            else []
        )
        response = client.post(
            "/api/inspections/edge",
            json=_edge_payload(camera_id, zone_id, inspected_at=inspected_at, overall_status=status, violations=violations),
        )
        assert response.status_code == 201

    response = client.get("/api/inspections")
    assert response.status_code == 200
    assert response.headers["X-Total-Count"] == "5"
    body = response.json()
    assert len(body) == 5
    assert [item["inspected_at"] for item in body] == sorted((r[2] for r in records), reverse=True)
    assert body[0]["camera_name"] == "카메라2"
    assert body[0]["result_image_url"].endswith("kind=result")

    assert len(client.get("/api/inspections", params={"camera_id": cam1["id"]}).json()) == 4
    assert len(client.get("/api/inspections", params={"status": "VIOLATION"}).json()) == 3
    assert len(client.get("/api/inspections", params={"trigger_type": "SCHEDULED"}).json()) == 5
    assert len(client.get("/api/inspections", params={"start_date": "2026-12-02"}).json()) == 3
    assert len(client.get("/api/inspections", params={"end_date": "2026-12-01"}).json()) == 2
    assert (
        len(client.get("/api/inspections", params={"start_date": "2026-12-02", "end_date": "2026-12-02"}).json()) == 1
    )

    page = client.get("/api/inspections", params={"limit": 2, "offset": 2})
    assert len(page.json()) == 2
    assert page.headers["X-Total-Count"] == "5"

    assert client.get("/api/inspections", params={"start_date": "2026-12-03", "end_date": "2026-12-01"}).status_code == 422
    assert client.get("/api/inspections", params={"limit": 0}).status_code == 422


def test_inspection_detail_and_images(client: TestClient, detector: MockDetector) -> None:
    camera = _create_camera(client)
    zone = _create_zone(client, camera["id"])
    result = _upload(client, camera["id"], detector, [OUTSIDE])

    detail = client.get(f"/api/inspections/{result['id']}")
    assert detail.status_code == 200
    assert detail.json()["id"] == result["id"]
    assert len(detail.json()["violations"]) == 1

    for url in (result["result_image_url"], result["raw_image_url"]):
        response = client.get(url)
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/jpeg"
        assert cv2.imdecode(np.frombuffer(response.content, np.uint8), cv2.IMREAD_COLOR) is not None

    assert client.get(f"/api/inspections/{result['id']}/image", params={"kind": "bogus"}).status_code == 422
    assert client.get("/api/inspections/999").status_code == 404
    assert client.get("/api/inspections/999/image").status_code == 404

    # 원본 이미지가 없는 엣지 점검은 raw 요청 시 404
    edge = client.post("/api/inspections/edge", json=_edge_payload(camera["id"], zone["id"], include_raw=False)).json()
    assert edge["raw_image_url"] is None
    assert client.get(f"/api/inspections/{edge['id']}/image", params={"kind": "raw"}).status_code == 404


# ---------------------------------------------------------------------------
# 위반 조치 · 통계
# ---------------------------------------------------------------------------


def test_violation_update(client: TestClient, detector: MockDetector) -> None:
    camera = _create_camera(client)
    _create_zone(client, camera["id"])
    result = _upload(client, camera["id"], detector, [OUTSIDE])
    violation_id = result["violations"][0]["id"]

    response = client.patch(f"/api/violations/{violation_id}", json={"resolved": True, "memo": " 작업자 이동 조치 완료 "})
    assert response.status_code == 200
    assert response.json()["resolved"] is True
    assert response.json()["memo"] == "작업자 이동 조치 완료"

    response = client.patch(f"/api/violations/{violation_id}", json={"memo": "   "})
    assert response.json()["memo"] is None
    assert response.json()["resolved"] is True

    assert client.patch("/api/violations/999", json={"resolved": True}).status_code == 404


def test_violation_stats(client: TestClient) -> None:
    camera = _create_camera(client)
    keep_in = _create_zone(client, camera["id"], name="적재구역")
    keep_out = _create_zone(client, camera["id"], name="소화전 전면", zone_type="KEEP_OUT")
    two_objects = [
        {"class_name": "suitcase", "confidence": 0.9, "bbox": [900, 200, 1020, 420]},
        {"class_name": "bottle", "confidence": 0.8, "bbox": [1000, 200, 1040, 420]},
    ]

    def post(day: date, hour: int, status: str, violations: list[dict], detections: list[dict] | None = None) -> None:
        payload = _edge_payload(
            camera["id"],
            keep_in["id"],
            inspected_at=f"{day.isoformat()}T{hour:02d}:00:00",
            overall_status=status,
            detections=detections,
            violations=violations,
        )
        assert client.post("/api/inspections/edge", json=payload).status_code == 201

    post(date(2026, 12, 1), 9, "VIOLATION", [
        {"zone_id": keep_in["id"], "detection_index": 0, "violation_type": "OUTSIDE_ALLOWED_ZONE"},
        {"zone_id": keep_in["id"], "detection_index": 1, "violation_type": "OUTSIDE_ALLOWED_ZONE"},
    ], two_objects)
    post(date(2026, 12, 1), 15, "NORMAL", [])
    post(date(2026, 12, 2), 9, "BOUNDARY", [
        {"zone_id": keep_in["id"], "detection_index": 0, "violation_type": "BOUNDARY"},
    ])
    post(date(2026, 12, 5), 9, "VIOLATION", [
        {"zone_id": keep_out["id"], "detection_index": 0, "violation_type": "INSIDE_FORBIDDEN_ZONE"},
    ])

    stats = client.get("/api/stats/violations").json()

    assert stats["total_inspections"] == 4
    assert stats["violating_inspections"] == 2
    assert stats["total_violations"] == 3
    assert stats["total_boundary"] == 1
    assert stats["violation_rate"] == 0.5
    assert [(zone["zone_name"], zone["count"]) for zone in stats["by_zone"]] == [("적재구역", 2), ("소화전 전면", 1)]
    assert [(item["class_name"], item["count"]) for item in stats["by_class"]] == [("suitcase", 2), ("bottle", 1)]
    assert {item["violation_type"]: item["count"] for item in stats["by_type"]} == {
        "OUTSIDE_ALLOWED_ZONE": 2,
        "INSIDE_FORBIDDEN_ZONE": 1,
        "BOUNDARY": 1,
    }
    by_date = {item["date"]: item for item in stats["by_date"]}
    assert by_date["2026-12-01"] == {
        "date": "2026-12-01",
        "inspections": 2,
        "violating_inspections": 1,
        "violations": 2,
    }
    assert by_date["2026-12-03"]["inspections"] == 0  # 빈 날짜는 0으로 채운다
    assert by_date["2026-12-05"]["violations"] == 1

    filtered = client.get("/api/stats/violations", params={"from": "2026-12-02", "to": "2026-12-05"}).json()
    assert filtered["total_inspections"] == 2
    assert filtered["total_violations"] == 1
    assert filtered["start_date"] == "2026-12-02"
    assert len(filtered["by_date"]) == 4

    assert client.get("/api/stats/violations", params={"from": "2026-12-05", "to": "2026-12-01"}).status_code == 422


def test_stats_empty_range(client: TestClient) -> None:
    stats = client.get("/api/stats/violations", params={"from": "2026-01-01", "to": "2026-01-02"}).json()

    assert stats["total_inspections"] == 0
    assert stats["violation_rate"] == 0.0
    assert stats["by_date"] == []


# ---------------------------------------------------------------------------
# 스냅샷 · 정적 파일
# ---------------------------------------------------------------------------


def test_snapshot_placeholder_and_reference(client: TestClient) -> None:
    camera = _create_camera(client)
    url = f"/api/cameras/{camera['id']}/snapshot"

    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["cache-control"] == "no-store"
    image = cv2.imdecode(np.frombuffer(response.content, np.uint8), cv2.IMREAD_COLOR)
    assert image.shape == (720, 1280, 3)

    response = client.post(
        f"/api/cameras/{camera['id']}/reference",
        files={"file": ("ref.jpg", _jpeg(800, 600, (10, 20, 30)), "image/jpeg")},
    )
    assert response.status_code == 204

    response = client.get(url)
    assert response.status_code == 200
    image = cv2.imdecode(np.frombuffer(response.content, np.uint8), cv2.IMREAD_COLOR)
    assert image.shape == (720, 1280, 3)

    assert client.get("/api/cameras/999/snapshot").status_code == 404
    assert client.post(
        "/api/cameras/999/reference", files={"file": ("ref.jpg", _jpeg(), "image/jpeg")}
    ).status_code == 404
    assert client.post(
        f"/api/cameras/{camera['id']}/reference", files={"file": ("ref.txt", b"nope", "text/plain")}
    ).status_code == 400


def test_frontend_serving_and_not_found(tmp_path, detector: MockDetector) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>dashboard</html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('hi')", encoding="utf-8")

    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        storage_dir=tmp_path / "storage",
        enable_scheduler=False,
        frontend_dist=dist,
    )
    with TestClient(create_app(settings, detector=detector)) as client:
        assert client.get("/").text == "<html>dashboard</html>"
        assert client.get("/assets/app.js").text == "console.log('hi')"
        assert client.get("/some/spa/route").text == "<html>dashboard</html>"  # SPA fallback
        assert client.get("/api/unknown").status_code == 404
        assert client.get("/api/health").status_code == 200
        assert client.get("/openapi.json").status_code == 200


def test_frontend_missing_build_returns_404(client: TestClient) -> None:
    assert client.get("/").status_code == 404
    assert client.get("/api/unknown").status_code == 404


def test_demo_samples(client: TestClient) -> None:
    samples = client.get("/api/samples")
    assert samples.status_code == 200
    items = samples.json()
    if not items:  # 데모 자산이 없는 환경에서는 건너뛴다
        pytest.skip("data/samples 에 샘플 이미지가 없습니다.")

    assert all(item["name"].startswith("sample_") and item["label"] for item in items)
    response = client.get(items[0]["url"])
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"

    assert client.get("/api/samples/../backend/main.py").status_code == 404
    assert client.get("/api/samples/nope.jpg").status_code == 404
