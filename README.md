# 작업장 안전 구역 자동 점검 시스템 (MVP)

중소 제조 현장의 3정 5S 활동 중 **정위치·정품·정리**를 카메라로 자동 점검하는 시스템입니다.
바닥에 테이프로 구획된 안전 구역(다각형)과 객체의 **바닥 접지점(foot-point)** 을 비교해
구역 이탈·금지 구역 침범을 판정하고, 이력과 통계를 대시보드로 제공합니다.

- 입력: 단일 이미지 업로드 + 모의 RTSP 주기 수집 (스냅샷 기반, 실시간 스트리밍 분석 아님)
- 비전: COCO 사전학습 YOLOv8n (클래스 고정: person, box→suitcase, bottle 등)
- 판정: Shapely 기반 Point-in-Polygon 순수 함수 (TDD, 모델 가중치 불필요)
- 백엔드: FastAPI + SQLAlchemy (SQLite → PostgreSQL 전환 가능) + APScheduler
- 프론트엔드: React + Vite (구역 다각형 편집, 결과 뷰어, 이력, 통계)

| 점검 실행 | 구역 설정 |
| --- | --- |
| ![점검 실행](docs/screenshots/01_inspect.png) | ![구역 설정](docs/screenshots/02_zones.png) |

| 점검 이력 | 위반 통계 |
| --- | --- |
| ![점검 이력](docs/screenshots/03_history.png) | ![위반 통계](docs/screenshots/04_stats.png) |

> 위 화면의 데이터는 **합성 데모 데이터**입니다 (아래 [데모 데이터](#데모-데이터) 참고).

---

## 1. 판정 규칙

판정 좌표는 BBox 중심점이 아니라 **BBox 하단 중앙점(바닥 접지점)** 입니다.
원근 때문에 상자는 구역 밖으로 튀어나와 보여도 바닥 접지점은 구역 안일 수 있기 때문입니다.

```
foot_point = ((x1 + x2) / 2, y2)
```

| 구역 종류 | 접지점 위치 | 판정 |
| --- | --- | --- |
| `KEEP_IN` (적재 구역) | 다각형 내부 | NORMAL |
| `KEEP_IN` (적재 구역) | 다각형 외부 | **VIOLATION** (`OUTSIDE_ALLOWED_ZONE`) |
| `KEEP_OUT` (금지 구역) | 다각형 내부 | **VIOLATION** (`INSIDE_FORBIDDEN_ZONE`) |
| `KEEP_OUT` (금지 구역) | 다각형 외부 | NORMAL |
| 공통 | 경계선 위 또는 경계선에서 `buffer_px`(기본 8px) 이내 | BOUNDARY (경고) |

- 신뢰도 0.40 미만 객체는 판정에서 제외합니다 (TC-10).
- 구역별 `target_classes`에 없는 클래스는 판정하지 않습니다 (예: 적재 구역에서 `person` 무시).
  비어 있으면 모든 클래스가 대상입니다.
- 경고(BOUNDARY)는 DB `violations` 테이블에 적재되지만 `violation_count`와 위반 통계에는 포함하지 않습니다.

---

## 2. 아키텍처

```
[IP CCTV / NVR  또는  MediaMTX 모의 RTSP]
        │  주기마다 연결 → 최신 프레임 1장 → 해제 (RTSP Poller)
        ▼
[엣지 AI 브릿지]  edge/
  전처리(1280×720, CLAHE, Homography) → YOLO 추론 → 구역 판정 → 오버레이
        │  HTTP POST /api/inspections/edge  (단절 시 edge_queue.db 에 버퍼링 후 재전송)
        ▼
[FastAPI 백엔드]  backend/ ──▶ [SQLite/PostgreSQL] + [storage/inspections/YYYY-MM-DD/]
        │
        ▼
[React 대시보드]  frontend/  (같은 포트에서 서빙)
```

실행 모드는 두 가지입니다.

| 모드 | 실행 방법 | 용도 |
| --- | --- | --- |
| 단일 머신 통합 | `python -m backend.main` | 개발·시연. 백엔드 스케줄러(APScheduler)가 엣지 워커를 직접 실행 |
| 사이드카 엣지 | `python -m edge.rtsp_worker --api-url http://백엔드:8000` | 현장 파일럿. 엣지 PC에서 독립 실행, HTTP로 전송 |

두 모드 모두 같은 `EdgePipeline`·`RtspPoller`·`EdgeBuffer`를 공유합니다.

기능별 명세와 네트워크·성능 개선 제안은 [docs/FEATURES_AND_ARCHITECTURE.md](docs/FEATURES_AND_ARCHITECTURE.md), 로컬 LLM Text-to-SQL과 빠른 검색 설계는 [docs/TEXT_TO_SQL_AND_SEARCH.md](docs/TEXT_TO_SQL_AND_SEARCH.md)를 참고하세요.

---

## 3. 디렉터리 구조

```
safety-zone-inspector/
├── core/                     # 프레임워크 독립 비즈니스 엔진 (TDD 대상)
│   ├── types.py              # Detection, Zone, 판정 결과 타입
│   ├── zone_judge.py         # Point-in-Polygon 위반 판정 (순수 함수)
│   ├── detector.py           # YOLO 추론 인터페이스 (MockDetector 지원)
│   └── visualizer.py         # BBox·폴리곤 오버레이 드로잉
├── edge/                     # 엣지 캡처 및 전처리
│   ├── preprocess.py         # 해상도 정규화, CLAHE, Homography
│   ├── pipeline.py           # 전처리 → 탐지 → 판정 → 시각화
│   ├── rtsp_worker.py        # RTSP 폴링·재연결 정책, 단독 실행 CLI
│   ├── worker.py             # 카메라별 주기 점검 + 버퍼 재전송
│   ├── buffer.py             # 로컬 SQLite 전송 대기 큐
│   └── api_client.py         # 엣지 → 백엔드 HTTP 클라이언트
├── backend/                  # FastAPI 애플리케이션
│   ├── main.py               # 엔트리포인트, 스케줄러, 정적 파일 서빙
│   ├── models.py / schemas.py / database.py / config.py
│   ├── services/inspection_service.py
│   └── api/                  # cameras, zones, inspections, violations, stats, samples
├── frontend/                 # React + Vite 대시보드
├── tests/                    # pytest (판정 엔진 TDD + API 통합 + 엣지 모듈 + 운영 스크립트)
├── scripts/                  # 자산 전처리, 합성 데이터, 모의 RTSP, 시드, 평가, 운영(백업·보관·상태 점검·릴리스)
├── deploy/                   # systemd 유닛, Docker 초안
├── docs/                     # 기능 명세·아키텍처, Text-to-SQL 설계, 배포 계획서, 스크린샷
├── data/                     # 데이터셋 (raw / synthetic / eval_real) 및 데모 자산
├── assets/fonts/             # 오버레이 한글 폰트 (Noto Sans KR)
├── models/                   # YOLO 가중치 (Git 제외)
├── storage/                  # DB·결과 이미지 (Git 제외)
└── tools/                    # MediaMTX 바이너리 (Git 제외)
```

---

## 4. 빠른 시작

### 4.1 설치

Python 3.11+, Node.js 18+, (모의 RTSP용) FFmpeg가 필요합니다.

```bash
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate

# torch는 CPU 전용 휠로 먼저 설치 (용량 절감)
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt

# YOLO 가중치 (없으면 첫 실행 때 Ultralytics가 자동 다운로드)
mkdir -p models
curl -L -o models/yolov8n.pt https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt
```

### 4.2 대시보드 빌드

```bash
cd frontend
npm install
npm run build        # dist/ 생성 → FastAPI가 같은 포트에서 서빙
cd ..
```

개발 중에는 `npm run dev` (http://localhost:5173, `/api`는 8000으로 프록시)를 쓰면 됩니다.

### 4.3 데모 데이터 준비 (선택)

```bash
python scripts/prepare_assets.py            # 생성 원본 → 누끼(RGBA)·배경 정규화
python scripts/synth_copy_paste.py --preset demo   # 데모 샘플 5장 + 자동 라벨
python scripts/make_mock_video.py           # 모의 RTSP용 40초 루프 영상
python scripts/seed_demo.py                 # 카메라·구역·최근 7일 이력 시드
```

### 4.4 빠른 테스트 (RTSP 없이)

저장소에 포함된 합성 샘플 이미지를 사용해 업로드 점검만 시험합니다. MediaMTX·FFmpeg는 필요 없습니다.

```bash
# 업로드 카메라 + 구역 2개 + 기준 이미지를 준비 (RTSP 연결·이력 시드 없이 바로 끝남)
python scripts/seed_demo.py --quick

# 서버 실행
python -m backend.main
```

브라우저에서 `http://localhost:8000` → **점검 실행** 탭에서 `작업장_01_빠른테스트`를 선택하고,
`sample_05_mixed.jpg`를 골라 **샘플로 실행**을 누르면 됩니다. 기대 결과는 `VIOLATION` 3건입니다.
이 카메라는 `UPLOAD` 타입이라 스케줄러가 RTSP 연결을 시도하지 않습니다.
다시 초기화하려면 `python scripts/seed_demo.py --quick --reset`을 실행하세요.

> 빠른 모드는 구역 설정·업로드 테스트용입니다. 7일 이력과 통계 데모가 필요하면 아래 전체 시드 `python scripts/seed_demo.py`를 사용하세요.

### 4.5 전체 실행

```bash
python -m backend.main        # http://localhost:8000 (대시보드 + API), Swagger: /docs
```

다른 터미널에서 모의 RTSP를 송출하면 10초 주기로 자동 점검이 쌓입니다.

```bash
./scripts/run_mock_rtsp.sh    # RTSP: rtsp://127.0.0.1:8555/cam1 · 브라우저 미리보기(HLS): http://localhost:8554/
```

카메라를 직접 등록하려면 “카메라” 탭에서 이름·소스 종류·주소를 입력하고,
“구역 설정” 탭에서 기준 이미지 위에 다각형을 그려 저장합니다.

---

## 5. REST API

기획서 4.3의 규격을 그대로 구현했고, 대시보드에 필요한 엔드포인트를 추가했습니다.

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| `POST` | `/api/cameras` | 카메라/모의 소스 등록 |
| `GET` | `/api/cameras` | 카메라 목록·상태·구역 수·최근 점검 시각 |
| `PATCH` | `/api/cameras/{id}` | 상태(ACTIVE/INACTIVE/OFFLINE)·주기·주소·Homography 수정 |
| `DELETE` | `/api/cameras/{id}` | 카메라와 연결 데이터 삭제 |
| `POST` | `/api/cameras/{id}/reference` | 구역 설정용 참조 이미지 업로드 |
| `GET` | `/api/cameras/{id}/snapshot` | 구역 설정용 기준 이미지(전처리 적용) |
| `POST` | `/api/zones` | 구역 등록 (같은 카메라·같은 이름이면 수정) |
| `GET` | `/api/zones?camera_id=` | 구역 목록 |
| `PUT` | `/api/zones/{id}` | 구역 수정 |
| `DELETE` | `/api/zones/{id}` | 구역 삭제 (위반 이력이 있으면 비활성화) |
| `POST` | `/api/inspections/upload` | 단일 이미지 업로드 즉시 점검 (MVP 핵심) |
| `POST` | `/api/inspections/edge` | 엣지 판정 결과·이미지 적재 |
| `GET` | `/api/inspections` | 이력 페이징 (`camera_id, status, start_date, end_date, limit, offset`, `X-Total-Count` 헤더) |
| `GET` | `/api/inspections/{id}` | 이력 상세 (탐지·위반 목록) |
| `GET` | `/api/inspections/{id}/image?kind=result\|raw` | 오버레이/원본 이미지 |
| `PATCH` | `/api/violations/{id}` | 조치 완료 플래그·메모 |
| `GET` | `/api/stats/violations?from=&to=&camera_id=` | 구역별·객체별·유형별·일자별 집계 |
| `GET` | `/api/health` | 상태 확인 |

---

## 6. 테스트 (TDD)

판정 엔진은 **테스트를 먼저 작성(Red) → 최소 구현(Green) → 정리(Refactor)** 순서로 개발했습니다.
`tests/test_zone_judge.py`는 기획서 5.1의 TC-01 ~ TC-12를 1:1로 옮긴 테스트와 보조 회귀 테스트로 구성됩니다.

```bash
pytest -q                              # 전체
pytest tests/test_zone_judge.py -q     # 판정 엔진만 (모델 가중치 불필요, 밀리초 단위)
```

| 파일 | 내용 |
| --- | --- |
| `test_zone_judge.py` | TC-01~12 + 경계·버퍼·별칭·성능 등 |
| `test_api.py` | 엔드포인트 통합 테스트 (Stub 탐지기, 임시 SQLite) |
| `test_worker.py` | 파이프라인·엣지 워커 (주기, 버퍼링, OFFLINE 전환) |
| `test_rtsp_worker.py` | 재연결 백오프 1→2→5→10초, 3회 연속 실패, grab 루프 |
| `test_preprocess.py` / `test_visualizer.py` / `test_detector.py` / `test_buffer.py` | 전처리·오버레이·탐지 인터페이스·버퍼 |

CI(`.github/workflows/ci.yml`)는 pytest 전체 통과와 프론트엔드 빌드를 머지 조건으로 검사합니다.

---

## 7. 데모 데이터

`data/assets/`와 `data/samples/`의 이미지는 **AI로 생성한 배경·객체 이미지를 Copy-Paste로 합성한 데모 데이터**입니다.
실제 공장 촬영본이 아니므로 **인수 평가 데이터셋(`data/eval_real/`)으로 사용할 수 없습니다.**

- `scripts/synth_copy_paste.py`: 배경 위에 누끼 객체를 합성하고, 좌표를 알고 있으므로
  BBox·접지점·구역별 기대 판정 라벨을 자동 생성합니다 (YOLO 형식 `.txt` + 상세 `.json`).
  무작위 합성: `python scripts/synth_copy_paste.py --count 100 --seed 42`
- `scripts/eval_batch.py`: 라벨 폴더를 일괄 판정해 탐지 Precision/Recall과 종단 미탐률·오탐률을 계산합니다.
  `python scripts/eval_batch.py --images data/eval_real --report storage/eval_report.json`
- 합성 시 그림자(알파 0.4)·블러·조도 지터는 OpenCV로 구현했습니다 (Albumentations 대신, 의존성 절감).

실촬영 데이터셋은 팀이 교육장 바닥에 테이프를 부착해 직접 수집해야 하며,
연속 프레임이 학습·평가에 섞이지 않도록 촬영 시간대·장소 기준으로 분리해야 합니다(기획서 8.3).

---

## 8. 환경 변수

| 변수 | 기본값 | 설명 |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///storage/safety_zone.db` | PostgreSQL 전환 시 `postgresql+psycopg://...` |
| `STORAGE_DIR` | `./storage` | DB·이미지 저장 루트 |
| `YOLO_MODEL` | `models/yolov8n.pt` | 모델 가중치 경로 |
| `CONF_THRESHOLD` | `0.40` | 판정 신뢰도 임계값 |
| `DETECTOR_CONF_FLOOR` | `0.40` | 탐지기 단계 신뢰도 하한 |
| `TARGET_WIDTH` / `TARGET_HEIGHT` | `1280` / `720` | 판정 기준 해상도 |
| `ENABLE_CLAHE` | `1` | 조도 보정 사용 여부 |
| `ENABLE_SCHEDULER` | `1` | 통합 모드 자동 점검 스케줄러 |
| `SCHEDULER_TICK_SEC` | `5` | 스케줄러 루프 주기 |
| `FRONTEND_DIST` | `./frontend/dist` | 대시보드 빌드 경로 |

---

## 9. 검증 범위와 한계

이 저장소를 만든 개발 환경(2코어 CPU, 메모리 3.8GB)에서 실제로 확인한 것과 확인하지 못한 것을 구분해 적습니다.

**확인한 것**

- pytest 전체 통과 (판정 엔진 TDD, API 통합, 엣지 모듈)
- 단일 이미지 업로드 → 판정 → 오버레이 저장 → 이력·통계 화면까지 엔드투엔드 동작
- 모의 RTSP(MediaMTX + FFmpeg) 10초 주기 자동 수집, 단선 시 3회 연속 실패 후 `OFFLINE` 전환 및 복구 시 `ACTIVE` 복귀
- 사이드카 엣지 워커의 HTTP 전송 경로 (`/api/inspections/edge`)
- 처리 시간: 1280×720 이미지 1장당 추론+판정 약 70~250ms (CPU, YOLOv8n) — 기준 3초 이내

**확인하지 못한 것**

- **실촬영 데이터셋 기반 인수 기준** (Recall ≥ 0.80, 종단 미탐률 ≤ 15%): 실촬영 데이터가 없어 미검증.
  `data/eval_real/`에 50장 이상을 확보한 뒤 `scripts/eval_batch.py`로 평가해야 합니다.
- **30분 무중단 RTSP 수집**: 재연결 정책은 자동화 테스트로 검증했지만 장시간 실측은 하지 않았습니다.
- 실제 NVR/ONVIF 장비 연결, PostgreSQL 전환, 다중 카메라 동시 운영.

**알려진 한계**

- COCO에는 “상자” 클래스가 없어 `box`를 `suitcase`로 대체했습니다. 실제 종이 상자는 미탐될 수 있습니다(기획서 리스크 2).
  2단계에서 산업용 클래스를 파인튜닝하거나 `data/synthetic` 합성 데이터로 보강해야 합니다.
- Homography 적용 시 정사투영 영상에서 탐지를 수행합니다. 2단계에서는 원본에서 탐지한 뒤 접지점만 투영하는 방식 검토가 필요합니다.
- 인증·권한이 없습니다 (MVP). 운영 배포 전 반드시 추가해야 합니다.
- SQLite는 동시 쓰기에 약합니다. 다중 엣지 운영 시 PostgreSQL로 전환하세요.

---

## 10. 2단계 로드맵 (기획서 기준)

- N회 연속 위반 상태 머신, 물체 체재 시간 추적
- 세그멘테이션(YOLO-seg) 기반 면적·적재 높이 추정 (정량)
- 전통 CV 기반 테이프 손상·바닥 오염 검출 (정돈·청소)
- NLP 연계: 점검 일보 자동 생성, Text-to-SQL 질의, 조치 메모 태깅
- 다중 공장 실 NVR 상시 연동, 클라우드 분리 배치

---

## 11. 라이선스·출처

- **Ultralytics YOLOv8n**: AGPL-3.0. 폐쇄망 상용 배포 시 라이선스 검토가 필요합니다.
- **MediaMTX**: MIT. **FFmpeg**: LGPL/GPL (빌드 옵션에 따라 다름).
- **Noto Sans KR** (`assets/fonts/`): SIL Open Font License 1.1.
- 데모 배경·객체 이미지: AI 생성 이미지 (실제 시설·제품이 아님).

---

## 12. 배포

현장 설치·운영 절차는 [docs/DEPLOYMENT_PLAN.md](docs/DEPLOYMENT_PLAN.md)에 정리했습니다.

- 릴리스 번들: `PYTHON=.venv/bin/python scripts/build_release.sh 0.1.0`
- 서비스 등록: `deploy/systemd/` (API, 엣지 워커, 보관 정리·백업 타이머)
- 운영 스크립트: `scripts/healthcheck.py`, `scripts/backup_storage.py`, `scripts/prune_storage.py`
- Docker 초안: `deploy/Dockerfile`, `deploy/docker-compose.yml` (빌드 미검증)
