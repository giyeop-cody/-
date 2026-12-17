# 기능 명세 및 네트워크·성능 아키텍처

이 문서는 MVP의 **기능 범위와 각 기능의 필요 기술**을 한 곳에 정리하고, 현장 적용 시의 네트워크 구성과 컴퓨팅 효율 개선안을 제안합니다.
상태 표시는 `✅ MVP 구현`, `🟡 일부 구현·제한 있음`, `⬜ 후속 단계`를 뜻합니다.

## 1. 요약

- **파일럿 권장 구성**: 단일 작업장 안에 엣지 PC 1대를 설치하고, NVR의 RTSP를 읽기 전용으로 받아 백엔드·추론·대시보드를 같은 PC에서 구동합니다.
- **네트워크 원칙**: 연속 영상을 서버/클라우드로 중계하지 않고, 엣지에서 정해진 주기로 스냅샷을 판정해 메타데이터와 필요한 증거 이미지만 전송합니다.
- **속도 원칙**: 모델을 한 번만 메모리에 올리고, 먼저 카메라별 주기 분산·서브스트림·증거 이미지 전송량을 최적화합니다. 품질을 희생하는 해상도 축소나 모션 스킵은 실촬영 평가셋으로 검증한 뒤 적용합니다.
- **현 상태**: 단일 이미지 업로드·YOLOv8n·foot-point 판정·이력/통계·모의 RTSP는 구현됨. 수량 상한, 연속 위반 상태 머신, 세그멘테이션, 테이프/오염 검출, NLP는 아직 후속 과제입니다.

---

## 2. 기능 명세 및 기능별 필요 기술

| ID | 기능 | 동작·입출력 | 필요 기술 | 상태 / 구현 위치 |
| --- | --- | --- | --- | --- |
| F-01 | 카메라 등록·상태 | `UPLOAD`, `RTSP`, `VIDEO_FILE` 소스 등록, 주기·상태 관리 | FastAPI, Pydantic, SQLAlchemy | ✅ `POST/GET/PATCH /api/cameras`, `backend/api/cameras.py` |
| F-02 | 기준 이미지·스냅샷 | 업로드 카메라는 참조 이미지 사용, RTSP 카메라는 현재 프레임 캡처 | OpenCV, JPEG 인코딩 | ✅ `POST /reference`, `GET /snapshot` |
| F-03 | 다각형 구역 설정 | 카메라별 `KEEP_IN/KEEP_OUT`, 정규화 꼭짓점, 감시 클래스, `buffer_px`; 잘못된/자기 교차 다각형 거부 | React Canvas, Pydantic 검증, Shapely `Polygon.is_valid` | ✅ 구역 UI/API, `backend/api/zones.py` |
| F-04 | 이미지 수동 점검 | 이미지 업로드 → 전처리 → 탐지 → 판정 → 오버레이 → DB/파일 저장 | FastAPI multipart, OpenCV, YOLO, SQLAlchemy | ✅ `POST /api/inspections/upload` |
| F-05 | 객체 탐지 | COCO 사전학습 YOLOv8n, 기본 신뢰도 0.40; 도메인 별칭 `box → suitcase` | Ultralytics, PyTorch CPU/GPU | 🟡 COCO 클래스 한정; 실제 종이 상자·드럼통 탐지는 보장하지 않음 |
| F-06 | 구역 판정 | BBox 하단 중앙 `((x1+x2)/2, y2)` 기준으로 KEEP_IN/KEEP_OUT·경계 버퍼 판정 | Shapely Point-in-Polygon, 순수 함수, pytest TDD | ✅ `core/zone_judge.py`, TC-01~12 및 회귀 테스트 |
| F-07 | 오버레이·증거 저장 | 구역 정상/위반 색상, BBox·클래스·접지점 표시; 일자별 파일 저장 | OpenCV, Pillow/Noto Sans KR, 로컬 파일 스토리지 | ✅ `core/visualizer.py`, `storage/inspections/YYYY-MM-DD/` |
| F-08 | RTSP 정주기 수집 | 폴링 시 연결해 최신 프레임을 읽고 닫음; 1→2→5→10초 재시도, 3회 연속 실패 시 OFFLINE | OpenCV FFmpeg, APScheduler, bounded polling | ✅ 통합 스케줄러 및 `python -m edge.rtsp_worker` 사이드카 |
| F-09 | 장애 버퍼·재전송 | 백엔드 연결 실패 시 payload를 로컬 SQLite outbox에 저장하고 복구 후 재전송 | SQLite, HTTP client, 재시도 정책 | 🟡 `edge_queue.db` 구현; 큐 용량 상한·중복 방지 키는 후속 보강 필요 |
| F-10 | 이력·상세 조회 | 카메라/상태/날짜 필터, 페이지네이션, 원본·결과 이미지, 탐지·위반 상세 | FastAPI, SQLAlchemy, React | ✅ `GET /api/inspections`, `GET /{id}` |
| F-11 | 조치·통계 | 위반 조치완료·메모, 기간/구역/객체/유형별 집계 | SQLAlchemy 집계, React/Recharts | ✅ `PATCH /api/violations/{id}`, `/api/stats/violations` |
| F-12 | 수량 상한 | 구역 내 물체 수가 설정한 한도를 넘는지 판정 | 탐지 결과의 구역별 카운트, `max_count` 규칙 | ⬜ 현재 구역별 허용 수량 필드·API/UI 없음 |
| F-13 | 반복 위반·체류 시간 | N회 연속 위반, 물체 체류 시간 기반 경보 | 카메라별 상태 머신, 객체 추적/IoU·ByteTrack | ⬜ MVP는 스냅샷 1회 판정, 객체 ID 추적 없음 |
| F-14 | 테이프·바닥 이상 | 테이프 손상, 바닥 오염·누유 검출 | HSV/Canny/Hough, YOLO-seg 또는 semantic segmentation | ⬜ 2단계 |
| F-15 | NLP 리포트·질의 | 점검 일보, 자연어 통계 질의, 조치 메모 분류 | LLM 배치 미확정 (로컬 우선 제안), JSON 질의 계획, SQL allowlist | ⬜ 미구현; 상세 제안은 [Text-to-SQL 설계](TEXT_TO_SQL_AND_SEARCH.md) |
| F-16 | 운영 보조 | 상태 점검, SQLite 백업, 이미지 보관 정리, 오프라인 번들 | Python, SQLite backup API, systemd timers | ✅ `healthcheck.py`, `backup_storage.py`, `prune_storage.py` |

### 2.1 3정 5S 적용 범위

| 3정 5S | MVP 적용 | 후속 확장 |
| --- | --- | --- |
| 정위치 (Right Place) | KEEP_IN 이탈·KEEP_OUT 침범, foot-point + Polygon | 원근/가림 오차 보정, 카메라별 Homography 평가 |
| 정품 (Right Item) | COCO 클래스와 구역별 `target_classes` | 산업용 박스·드럼·전용 장비 파인튜닝 |
| 정량 (Right Quantity) | 탐지 로그를 통해 수량 통계는 가능 | 구역별 `max_count`, 적재 높이·면적 상한은 미구현 |
| 정리 (Seiri) | 금지 구역의 방치물을 단일 점검에서 적발 | N회 연속 위반·체류시간 필터 |
| 정돈 (Seiton) | 구역·결과 오버레이 | 테이프 파손/표시선 탐지 |
| 청소 (Seiso) | 미구현 | 바닥 오염·누유·파편 분할 |
| 청결 (Seiketsu) | 주기 점검과 구역 규칙 표준화 | 현장 간 규칙 템플릿·야간 프로파일 |
| 습관화 (Shitsuke) | 이력·통계·조치 메모 | 주간 리포트·자연어 질의 |

---

## 3. 네트워크 아키텍처

### 3.1 파일럿 권장: B1 단일 엣지 박스

```mermaid
flowchart LR
  subgraph CAM[카메라 VLAN]
    NVR[NVR / IP CCTV\nRTSP read-only]
  end
  subgraph EDGE[작업장 관리 VLAN]
    P[RTSP Poller\nlatest-frame capture]
    AI[Preprocess + YOLO + Zone Judge]
    DB[(SQLite + 로컬 이미지 저장소)]
    API[FastAPI + Dashboard\n포트 8000]
    NVR -->|Edge → NVR TCP 554\n주기 스냅샷, 연속 영상 미중계| P
    P --> AI --> DB
    AI --> API
    DB --> API
  end
  OP[관리자 PC] -->|HTTP 8000\n관리 PC IP만 허용| API
  TIME[NTP 서버] -. UDP 123 .-> EDGE
```

- RTSP 연결은 엣지 박스가 NVR에 **나가는 방향**으로 시작합니다. NVR을 인터넷에 노출하거나 NVR 쪽 inbound 포트를 열지 않습니다.
- API/UI와 SQLite를 엣지 박스에 함께 두면 파일럿에서 별도 서버·방화벽 승인을 최소화할 수 있습니다.
- 프로덕션에서는 개발용 HLS 미리보기(8554)와 MediaMTX 테스트 서버를 외부에 열지 않습니다. 작업자가 보는 것은 API/UI 포트만으로 충분합니다.

### 3.2 확장: 엣지 박스와 온프렘 백엔드 분리

```mermaid
flowchart LR
  NVR1[NVR 1] -->|RTSP 554| E1[엣지 워커 1\n추론·로컬 버퍼]
  NVR2[NVR 2] -->|RTSP 554| E2[엣지 워커 2\n추론·로컬 버퍼]
  E1 -->|HTTPS 443\n결과 메타데이터 + 증거| S[온프렘 API 서버\nFastAPI + PostgreSQL]
  E2 -->|HTTPS 443\n결과 메타데이터 + 증거| S
  S --> O[(이미지 저장소)]
  U[관리자 PC] -->|HTTPS 443| S
  T[NTP] -.-> E1
  T -.-> E2
```

- 실영상은 카메라 VLAN 안의 엣지에서만 읽고, 중앙 서버에는 추론 결과와 승인된 증거 이미지만 보냅니다.
- B2부터는 SQLite 단일 파일 대신 PostgreSQL, 로컬 파일 경로 대신 NAS/S3 호환 object storage를 검토합니다.
- 엣지→백엔드 트래픽은 HTTPS 443 + 장치별 인증(mTLS 또는 장치 토큰)을 권장합니다. 현재 `/api/inspections/edge`는 HTTP JSON이며 인증 기능은 없으므로, B2 전에 인증·TLS를 추가해야 합니다.

### 3.3 포트·방화벽 최소 허용표

| 포트 | 흐름 | 용도 | 배포 권장 |
| --- | --- | --- | --- |
| NVR RTSP 포트 (기본 554/TCP) | 엣지 → NVR | 읽기 전용 스트림 수집 | NVR 모델별 포트 확인, NVR inbound 공개 금지 |
| 8000/TCP | 관리자 PC → API/UI (B1), 엣지 → API (B2 개발망) | 대시보드·REST API | 파일럿은 관리 VLAN/IP로 제한; 운영 분리망은 TLS reverse proxy 443 권장 |
| 443/TCP | 엣지 → 백엔드, 관리자 PC → 백엔드 | B2 HTTPS API/UI | 운영 시 권장, 인증서·장치 인증 적용 |
| 123/UDP | 엣지 → 사내 NTP | 시각 동기화 | 사내 NTP 주소만 허용 |
| 8555/TCP, 8888/TCP | 로컬 루프백 | 개발용 RTSP/HLS upstream | 현재 모의 테스트 포트, 운영 방화벽에 공개하지 않음 |
| 8554/TCP | 브라우저 → mock HLS preview | 모의 CCTV 브라우저 보기 | 개발 전용; 운영 배포에서 `run_mock_rtsp.sh`를 실행하지 않음 |
| 22/TCP | 관리망 → 엣지 | SSH | 관리 호스트만 허용, 키 인증 |

> NVR/카메라가 제공하는 저해상도 서브스트림을 우선 사용해 네트워크 부하를 줄이고, 원본 메인 스트림은 녹화 장비에 그대로 둡니다.

### 3.4 트래픽 추산과 개선안

개발 샘플에서 JPEG 1장이 약 180KB로 관측됐습니다. 현장 카메라·조명·품질 설정에 따라 달라지므로 파일럿에서 실제 바이트를 계측해야 합니다.

| 항목 | 카메라 1대, 30초 점검 주기 기준 (추산) |
| --- | ---: |
| 저장 이미지 2장 (원본 + 결과) | 약 360KB/점검 ≈ 1.0GB/일 |
| Base64 JSON 전송 (약 33% 인코딩 부가량 포함) | 약 480KB/점검 ≈ 1.3GB/일 |
| 10대 평균 전송률 (RTSP 버스트 제외) | 약 0.16MB/s, 약 1.3Mbps 수준 |

10대가 동시에 같은 시각에 점검하지 않도록 시작 시점에 **poll jitter/stagger**를 두고, NVR 메인 스트림 대신 640×360 등 서브스트림으로 시작하는 것을 권장합니다.
이 수치는 계획용 상한 추산이며, RTSP 캡처 시 실제 전송되는 프레임 수와 JPEG 크기를 현장에서 측정해 보정합니다.

**네트워크 개선 순서**

1. **현재**: 엣지가 주기적으로 RTSP 스냅샷을 받고, 판정 메타데이터 + 원본/오버레이 JPEG를 Base64 JSON으로 백엔드에 전송합니다.
2. **P1**: JSON Base64 대신 multipart/binary 업로드로 바꿔 인코딩 부가량(약 25%의 전송 절감 가능)을 줄입니다.
3. **P1**: 정상 점검은 메타데이터만 전송하고, 위반·경계 및 일부 감사 샘플만 이미지 전송합니다. 이를 위해 `result_image_path` 선택 저장, API 스키마 변경, UI의 이미지 없음 상태 처리가 필요합니다.
4. **P1**: 엣지 outbox에 재전송 횟수·최대 디스크 사용량·중복 방지 키를 추가합니다. 현재는 로컬 SQLite 재전송은 있지만 queue cap/idempotency key는 없습니다.
5. **B2**: 엣지별 자격증명과 TLS/mTLS 적용, RTSP 암호를 API 응답·로그에서 마스킹합니다. 현재 RTSP URL은 DB와 카메라 응답에 평문으로 존재합니다.

---

## 4. 컴퓨팅·속도 개선 아키텍처

### 4.1 현재 처리 흐름과 기준선

```text
주기 도래
 → RTSP 연결
 → grab() 반복 후 최신 프레임 retrieve()
 → 1280×720(letterbox) + 선택 CLAHE/Homography
 → YOLOv8n (imgsz=640, conf=0.40)
 → Shapely foot-point 판정
 → 오버레이·JPEG 인코딩
 → SQLite + 파일 저장 (엣지 전송 시 Base64 payload)
```

현재 코드의 `inference_ms`는 **탐지+판정 시간**만 기록하며, RTSP 연결/대기·전처리·렌더·DB 저장은 포함하지 않습니다.
개발 환경(2 vCPU)에서 관측한 추론+판정은 약 70–250ms, RTSP 전체 주기 지연은 대략 2–4초였습니다.
실제 현장 성능 기준으로 사용하기 전, 아래 항목을 별도로 계측해야 합니다.

- `capture_ms`, `preprocess_ms`, `inference_ms`, `render_encode_ms`, `persist_ms`, 전체 `end_to_end_ms`
- 평균뿐 아니라 p50/p95, 카메라별 처리 지연·주기 누락률, CPU/RAM, RTSP 재연결 횟수

**용량 계획용 근사식**

- 점검 1회의 CPU 점유율 근사: `U ≈ N × t_cpu / (T_poll × C)` (N=카메라 수, t_cpu=점검당 CPU 초, T_poll=주기 초, C=사용 가능한 CPU 코어)
- 현재 워커는 카메라를 순차 처리하므로 벽시계 기준 due 작업량은 `N × T_cycle`입니다. 30초 주기, 카메라당 RTSP 대기 포함 3초라면 8대에서 약 24초가 걸려 여유가 작습니다. 카메라 수가 늘면 주기 분산 또는 bounded worker pool이 필요합니다.
- 도입 전에는 실제 NVR의 GOP·서브스트림·네트워크를 포함해 1~2대에서 재고, 5대·10대 단계로 늘리는 방식이 안전합니다.

### 4.2 우선순위별 최적화

| 우선순위 | 개선 | 기대 효과 | 품질·구현 주의 |
| --- | --- | --- | --- |
| P0 | YOLO 모델 프로세스당 1회 로드·warm-up, 현재처럼 shared pipeline 사용 | 매 요청 모델 재로드 방지 | ✅ 모델은 앱 상태에 캐시됨 |
| P0 | NVR 서브스트림, GOP 1~2초, RTSP read timeout, 최신 프레임만 retrieve | 연결 대기·NVR 트래픽 감소 | GOP가 너무 길면 재연결 때 키프레임 대기 |
| P0 | 카메라별 poll jitter/stagger | 여러 카메라의 동시 추론·동시 업로드 스파이크 완화 | 현재 스케줄러에 분산 시작 기능 추가 필요 |
| P0 | 제한된 worker pool + camera lock + bounded queue | 순차 처리 병목·중복 점검 제어 | CPU-only 4코어에서는 max workers 1~2부터 측정; SQLite 쓰기 경합 주의 |
| P0 | 이미지 품질·해상도별 성능 측정, JPEG 품질 정책 | 저장·망 부하 감소 | 품질/Recall 저하가 없는 최소 품질을 실촬영 평가로 결정 |
| P1 | 정상 점검은 메타데이터 위주, 위반·경계만 증거 이미지 전송 | 네트워크·저장소 절감 | 현재 result image 필수 스키마를 선택 저장으로 변경해야 함 |
| P1 | 저해상도 프레임 변화 감지(SSIM/프레임 차) + N회마다 강제 full inference | 변화 없는 장면의 추론 횟수 감소 | 안전 물체는 정지 상태가 정상적일 수 있어 변화 없음만으로 계속 스킵하면 안 됨; 주기 감사 필수 |
| P1 | ROI crop (구역+완충 여백)에서 탐지 후 좌표 offset 복원 | 탐지 픽셀 감소 | KEEP_IN 이탈 객체가 ROI 밖에 있을 수 있어 ROI를 좁히면 미탐 증가. 실촬영 검증 전 적용 금지 |
| P2 | ONNX Runtime/OpenVINO INT8 (Intel), TensorRT FP16 (NVIDIA) | CPU/GPU 추론량 절감·속도 향상 가능 | 변환 전후 Recall/미탐률 비교, 현장별 재검증 필요 |
| P2 | GPU micro-batch (다중 카메라 프레임 묶음) | GPU 유휴 시간 감소 | 단일 이미지·CPU 환경에서는 이득이 작거나 지연만 증가 |
| P2 | N회 연속 위반·추적 | 순간 오탐·중복 알람 감소 | 상태 머신/track ID를 추가하고 DB/API 스키마 확장 |

### 4.3 권장 단계

**파일럿 전 (품질 저하 없는 개선)**

1. NVR 서브스트림과 GOP를 확인하고, 1~2대 카메라의 `capture_ms`와 실제 전송량을 기록합니다.
2. 카메라 시작 폴링 시각을 분산하고, worker queue를 bounded로 유지합니다. 한 카메라가 밀려도 다른 카메라를 무한정 막지 않도록 per-camera lock/timeout을 둡니다.
3. 모델 로드는 프로세스당 1회로 유지하고, YOLO `imgsz=640`·임계값 0.40을 기준선으로 고정해 실촬영 평가셋을 만듭니다.
4. `inference_ms`와 별개로 전체 end-to-end 지연을 대시보드/로그에 남깁니다.

**파일럿 데이터 확보 후**

1. 50~200장 실촬영 평가셋으로 Recall·미탐·오탐을 기준선과 비교합니다.
2. 정상 이미지 전송 생략, 프레임 변화 감지, ROI crop을 각각 feature flag로 시험하고, 미탐률이 기준을 넘으면 즉시 원복합니다.
3. CPU가 병목이면 ONNX/OpenVINO INT8을 시험하고, GPU가 있는 박스에서만 TensorRT/배치를 검토합니다.

### 4.4 저장·망 용량과 보관

현재 저장소에서 관측한 이미지 크기(장당 약 180KB)를 기준으로, 30초 주기의 카메라 한 대는 원본+결과를 모두 보관할 때 약 1GB/일을 씁니다.
따라서 `scripts/prune_storage.py`의 기본 정책(원본 7일, 정상·경계 결과 30일, 위반 결과 180일)을 파일럿 시작 전에 적용하고, 디스크 80% 경보를 켭니다.

---

## 5. 제안 목표 구성

| 규모 | 권장 구성 | 확장 조건 |
| --- | --- | --- |
| 개발/시연 | 현재 통합 앱 + mock RTSP/HLS | 동작·UI 확인 |
| 파일럿 1~2대 | B1 엣지 PC 1대, SQLite, 30~60초 점검, 로컬 이미지 보관 | 실제 클래스 매핑·RTSP 안정성 확인 |
| 3~10대 / 여러 엣지 | B2, PostgreSQL, HTTPS, bounded worker pool, NAS/object storage | 전체 부하·장애 시험 후 결정 |
| 여러 사업장 | Edge inference + 중앙 HTTPS API, site ID, 중앙 집계 | 개인정보·영상 반출 승인 후 |

**엣지 PC 참고 사양**: 4코어 이상 CPU, 16GB RAM, 512GB NVMe, 기가비트 NIC, UPS. 1~2대 파일럿은 CPU로 시작하고, GPU는 실제 end-to-end 기준이 부족할 때만 추가합니다.

---

## 6. 도입 전 확인 체크리스트

- [ ] 실제 물품이 COCO에서 어떤 클래스로 탐지되는지 확인 (상자→`suitcase` proxy가 맞는지)
- [ ] NVR 읽기 전용 URL, 동시 세션 제한, GOP, 서브스트림 해상도 확인
- [ ] API 인증·TLS 계획 확정 (현재 MVP에는 인증이 없음)
- [ ] 정상/위반 이미지 보관 기간과 네트워크 업로드 정책 합의
- [ ] 실촬영 평가셋 및 오탐 허용량(카메라 1대·1일) 설정
- [ ] `ENABLE_SCHEDULER`, RTSP URL, poll interval, NTP, 방화벽 규칙 확정
- [ ] 장애 복구·백업 복원 훈련 1회 수행

---

## 7. 후속 개발 순서 제안

1. **관측성**: capture/preprocess/inference/render/persist 단계별 지연과 bytes를 저장하고 p95 대시보드 추가.
2. **네트워크 절감**: binary/multipart 전송, 위반 증거만 중앙 업로드, outbox 용량 상한 + idempotency key.
3. **부하 분산**: poll jitter, per-camera worker, bounded queue, SQLite 단일 writer/백엔드 분리.
4. **추론 최적화**: 서브스트림 → ROI/프레임 변화 감지 → ONNX/OpenVINO INT8 순으로 하나씩 A/B 평가.
5. **현장 정확도**: 실촬영 데이터에 맞춘 COCO 클래스 매핑 또는 산업용 모델 파인튜닝.

각 최적화는 `data/eval_real`에서 recall·미탐률을 비교하고, 판정 정확도가 나빠지면 적용하지 않습니다.
