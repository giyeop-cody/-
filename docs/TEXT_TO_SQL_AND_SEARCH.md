# 로컬 LLM Text-to-SQL 및 빠른 검색 설계안

## 1. 범위와 현재 상태

원 기획서에서 NLP는 **MVP에서는 인터페이스·스키마 설계까지만**, 2단계에서는 점검 일보·Text-to-SQL·조치 메모 태깅으로 확장하는 범위였습니다. 로컬 LLM 사용 여부와 모델은 확정돼 있지 않았습니다.

현재 구현된 것:

- `GET /api/inspections`: 카메라·상태·기간 필터와 페이지네이션
- `GET /api/stats/violations`: 고정된 구역·객체·유형·일자 집계
- 위반 조치 완료 및 메모 저장

현재 **구현되지 않은 것**: 자연어 질의 입력, LLM 런타임, Text-to-SQL API, SQL 생성/검증 계층, 임의 메모 전문 검색.

이 문서는 현장 폐쇄망을 전제로 한 제안입니다. 우선 고정 검색을 빠르게 만들고, 이후에 로컬 LLM을 질의 해석기로 추가합니다. LLM이 DB에 직접 연결하거나 임의 SQL을 실행하도록 하지 않습니다.

---

## 2. Text-to-SQL이 하는 일

Text-to-SQL은 사용자의 자연어 질문을 데이터베이스 조회로 바꾸는 기능입니다.

예를 들어:

| 사용자 질문 | 의도/질의 계획 |
| --- | --- |
| “이번 주 위반이 많은 구역 상위 5개” | 날짜 범위=이번 주, 지표=위반 건수, 그룹=구역, 내림차순, limit=5 |
| “오늘 아직 조치하지 않은 소화전 침범” | 오늘, 유형=`INSIDE_FORBIDDEN_ZONE`, `resolved=false`, 해당 구역 |
| “지난 7일 카메라별 위반 추이” | 7일 범위, 그룹=일자·카메라, 지표=위반 점검/건수 |
| “A구역에서 가장 많이 탐지된 객체” | 구역=A, 그룹=객체 클래스, 지표=탐지/위반 건수 |

이 기능은 YOLO 영상 판정을 대체하지 않습니다. 저장된 이력과 집계값을 **자연어로 검색**하는 별도 질의 계층입니다.

### 권장 요청 흐름

```mermaid
sequenceDiagram
  actor User as 관리자
  participant UI as React 대시보드
  participant API as FastAPI 질의 API
  participant Catalog as 지표·스키마 카탈로그
  participant LLM as 로컬 LLM (선택)
  participant Guard as 검증기·SQL 빌더
  participant DB as 읽기 전용 분석 DB/뷰

  User->>UI: 한국어 질문
  UI->>API: POST /api/query
  API->>Catalog: 용어·지표·동의어 검색
  Catalog-->>API: 허용 가능한 지표와 필터
  API->>LLM: 스키마 요약 + 질문 → JSON 질의 계획
  LLM-->>API: metric / group_by / filters / limit
  API->>Guard: 형식·권한·기간·limit 검증
  Guard->>DB: SQLAlchemy 바인드 파라미터로 SELECT
  DB-->>Guard: 집계 결과
  Guard-->>API: 결과 + 실행 시간 + 질의 요약
  API-->>UI: 답변·표/차트·질의 근거
```

로컬 LLM을 쓸 때도 LLM에는 **스키마 설명과 질문만** 주고, SQL 실행 권한은 주지 않습니다. API가 검증된 질의 계획을 SQLAlchemy로 변환해 read-only 연결에서 실행합니다.

---

## 3. 권장 로컬 LLM 구성

### 3.1 배치 위치

- **권장(B2)**: 영상 추론용 엣지 박스와 분리된 사내 백엔드/분석 서버에서 로컬 LLM 실행. YOLO 추론과 RAM·CPU 경쟁을 줄이고, 카메라망과 사용자망을 분리하기 쉽습니다.
- **파일럿(B1)**: 같은 엣지 박스에서 실행해야 한다면, 질의 요청 때만 호출하고 작은 양자화 모델부터 벤치마크합니다. 상시 응답을 위해 모델을 메모리에 고정하면 YOLO용 메모리·CPU를 압박할 수 있습니다.
- **망 경계**: Ollama 또는 llama.cpp 서버는 `127.0.0.1` 또는 분석 VLAN 내부에만 바인딩합니다. 추론 서비스 포트(예: Ollama 기본 11434)를 사용자/카메라 VLAN이나 인터넷에 공개하지 않습니다.

### 3.2 모델 선택

모델을 지금 확정하기보다, 실제 질문 50~100개로 후보를 비교합니다.

- 한국어 질문 이해와 JSON 형식 준수 성능을 우선합니다.
- 시작 후보: 3B~8B급 Instruct 모델, 4-bit 양자화. 모델명·라이선스·하드웨어 요구사항은 선정 전에 별도 확인합니다.
- 모델 가중치는 Git 저장소에 커밋하지 않습니다. 릴리스 번들이나 사내 모델 저장소로 별도 배포하고 SHA256을 검증합니다.
- 자유형 SQL보다 JSON 질의 계획을 생성하게 하면 파싱·보안·오류 복구가 단순해집니다.

예시 질의 계획:

```json
{
  "metric": "violation_count",
  "group_by": ["zone"],
  "filters": {
    "date_range": "this_week",
    "violation_type": null,
    "resolved": false
  },
  "order_by": {"field": "value", "direction": "desc"},
  "limit": 5
}
```

모델 출력은 Pydantic 스키마로 검증합니다. 날짜 표현(“이번 주”, “어제”)과 구역·유형 동의어는 서버의 명시적 사전으로 정규화합니다. 질문이 지원 범위 밖이면 SQL을 억지로 만들지 말고 “지원하지 않는 질의”로 응답합니다.

### 3.3 SQL 안전장치 (필수)

1. 분석용 **read-only DB 계정/연결** 사용. SQLite라면 `mode=ro` 연결 옵션을 둡니다.
2. 허용 테이블/뷰를 제한합니다. 예: `inspection_summary`, `violation_summary`; RTSP URL·파일 경로·민감한 원본 데이터는 질의 스키마에서 제외합니다.
3. `SELECT`만 허용하고 DDL/DML, 다중 문장, 시스템 테이블, 임의 함수는 거부합니다.
4. 값을 SQL 문자열에 이어 붙이지 말고 SQLAlchemy 바인드 파라미터를 사용합니다.
5. 기간 상한(예: 기본 90일), 결과 상한(예: 최대 500행), 쿼리 타임아웃을 둡니다.
6. 생성된 질의 계획, 실제 SQL 템플릿, 실행자, 실행 시간, 결과 행 수를 감사 로그에 남깁니다. 원문 질문의 개인정보 포함 여부도 정책에 따라 제한합니다.
7. 위험하거나 느린 질의는 `EXPLAIN` 검사 후 거부하거나 사용자에게 범위를 좁히도록 안내합니다.

**권장 단계**: 우선 LLM이 제한된 JSON 계획만 출력 → 서버가 SQL을 조립합니다. 임의 SQL 생성을 지원해야 할 근거가 생긴 뒤에만 SQL 파서(예: SQLGlot)와 별도 보안 검증을 검토합니다.

---

## 4. 빠른 검색을 위한 조치

Text-to-SQL의 답변 속도는 **LLM이 질문을 해석하는 시간**과 **DB가 검색·집계하는 시간**으로 나눠야 합니다. 빠른 검색을 원한다면 모든 질문마다 큰 모델을 부르는 것보다 고정 API·인덱스·캐시를 먼저 최적화합니다.

### 4.1 지금 적용하기 쉬운 순서

| 순서 | 조치 | 기대 효과 | 주의 |
| --- | --- | --- | --- |
| 1 | 기존 필터 API를 우선 사용: 카메라·상태·기간 필터 | LLM 호출 없이 빠르고 예측 가능 | 현재 이력 화면에서 지원 |
| 2 | 복합 인덱스 추가: `(camera_id, inspected_at, id)`, `(overall_status, inspected_at, id)` 등 | 기간/카메라별 이력 조회와 정렬 가속 | 현재 단일 컬럼 인덱스는 일부 있음. 스키마 변경 전 Alembic 도입 권장 |
| 3 | 깊은 페이지의 `OFFSET` 대신 keyset pagination (`inspected_at,id` 커서) | 뒤쪽 페이지에서 스캔·건너뛰는 행 감소 | UI/API 응답 계약 변경 필요 |
| 4 | 조치 메모 전문 검색은 SQLite FTS5, PostgreSQL은 GIN/trigram | 메모·구역명·클래스 키워드 검색 가속 | FTS 인덱스 갱신 트리거/재색인 필요 |
| 5 | 반복 통계 쿼리는 30~60초 TTL 캐시 | 여러 관리자가 같은 통계를 반복 조회할 때 DB 부하 감소 | 새 점검 적재 시 cache key 무효화; 단일 프로세스는 메모리 캐시부터 |
| 6 | 이력 목록은 필요한 열만 반환, 결과 행 수 제한, N+1 쿼리 회피 | 응답 크기·DB 왕복 감소 | 현재 limit 상한과 eager/grouped 조회가 일부 적용됨 |
| 7 | 큰 데이터에서는 일자/카메라/구역 rollup 집계 테이블 | 수백만 행 통계 집계 가속 | 정합성·갱신 지연 설계 필요; 파일럿 초기에는 불필요 |

### 4.2 인덱스 후보

현재 모델은 `inspected_at`, 카메라·외래키 등 **단일 컬럼 인덱스**가 있습니다. 실제 `EXPLAIN QUERY PLAN`으로 병목을 확인하고 Alembic migration으로 추가합니다.

```sql
-- 카메라별 시간순 이력 / 상태별 기간 필터
CREATE INDEX ix_inspections_camera_time_id
  ON inspections(camera_id, inspected_at DESC, id DESC);
CREATE INDEX ix_inspections_status_time_id
  ON inspections(overall_status, inspected_at DESC, id DESC);

-- 구역별 위반 추이 / 미조치 목록
CREATE INDEX ix_violations_zone_created_id
  ON violations(zone_id, created_at DESC, id DESC);
CREATE INDEX ix_violations_resolved_created_id
  ON violations(resolved, created_at DESC, id DESC);

-- 객체 클래스별 분석
CREATE INDEX ix_detections_class_inspection
  ON detections(class_name, inspection_id);
```

이 DDL을 운영 DB에 바로 붙여 넣는 대신, DB 백업 후 migration으로 적용하고 대표 쿼리의 실행 계획·p95를 전후 비교합니다.

### 4.3 자연어 검색을 빠르게 하는 방법

- 자주 쓰는 질문은 **질의 템플릿/의도 카탈로그**로 직접 매핑합니다. 예: 오늘 미조치 위반, 최근 7일 구역별 위반, 카메라별 추이.
- 질문은 300~500ms 디바운스 후 전송하고, 정규화한 질문+필터 조합을 짧은 TTL(예: 60초)로 캐시합니다.
- 스키마 설명 전체를 매번 LLM에 넣지 않습니다. 구역·유형·날짜 동의어 사전을 앱 메모리에 올리고, 질문과 관련된 최소 스키마만 모델에 전달합니다.
- 반복 질의에서 cache hit이면 LLM 호출을 건너뛰고 검증된 질의 계획을 재사용합니다.
- “빠른 검색” UI(날짜/카메라/상태 선택)는 현재 REST API로 즉시 처리하고, 자연어 입력은 별도 버튼/화면으로 둡니다. LLM 응답을 기다리는 동안 기본 검색을 막지 않습니다.
- 벡터 DB는 구조화된 점검·위반 질의에 필수 아닙니다. 자유형 조치 메모 의미 검색이 실제 필요해질 때만 별도 검토합니다.

### 4.4 성능 목표와 검증

파일럿에서 우선 다음 목표를 제안합니다. 이는 현재 보장값이 아니라 **현장 측정 후 확정할 목표치**입니다.

- 인덱스된 고정 검색/집계: 10만 점검 행 기준 p95 0.5초 이내
- 자연어 질의 계획 생성: 선택한 로컬 모델에서 p95 5초 이내 (첫 cold start 별도 측정)
- 쿼리 안전: 쓰기 SQL·허용되지 않은 테이블 실행 0건
- 검색 정확도: 한국어 질문 50~100개의 golden set에서 의도/집계 결과 일치율 95% 이상
- 쿼리 검증: 대표 쿼리에 `EXPLAIN QUERY PLAN`/`EXPLAIN ANALYZE`를 남기고 full scan 여부를 확인

모델 응답 시간과 DB 실행 시간을 별도 계측해야 어느 쪽이 병목인지 판단할 수 있습니다.

---

## 5. 단계별 구현 제안

### P0: 현재 MVP + 즉시 검색 최적화

- 정형 필터 API와 기간·카메라·상태 인덱스 확인
- 검색 p50/p95·행 수·실행계획 측정
- 필요한 복합 인덱스는 Alembic 도입 후 migration
- 페이지 크기 유지, 깊은 이력은 keyset pagination으로 전환 검토

### P1: 로컬 LLM Text-to-SQL 파일럿

- 사내 분석 서버에 로컬 LLM runtime 배치 (엣지 추론 박스와 분리 권장)
- `/api/query`는 한국어 질문을 받아 허용된 JSON 질의 계획만 생성
- 10~20개 선호 질문 템플릿부터 시작: 오늘/이번주, 카메라별, 구역별, 미조치, 유형별
- read-only DB 연결, whitelist, bind parameter, 최대 기간·행 수·timeout 적용
- 50~100개 질문 golden set으로 일치율과 p95 측정

### P2: 검색 규모 확대

- 조치 메모 전문검색(FTS5/GIN), 통계 rollup, cache invalidation
- 여러 엣지/프로세스가 붙으면 PostgreSQL, 큐/배치 집계 도입
- 모델을 엣지에 둬야 한다면 quantized 소형 모델을 on-demand로만 호출하고, YOLO latency/Recall 변화 측정

---

## 6. 결정이 필요한 항목

- LLM은 **로컬 전용**으로 확정할지, B2 사내 서버에 따로 둘지
- 모델 라이선스·한국어 SQL 계획 정확도·메모리/응답시간 비교 기준
- Text-to-SQL이 조회할 수 있는 질문 범위(허용 지표·그룹·기간·결과 수)
- 운영 DB 전환 시점(PostgreSQL/Alembic)
- 위반 증거 이미지를 중앙 서버로 보낼 조건과 보관·개인정보 정책
