// 화면 공통 상수·유틸리티

export const STATUS_LABEL = { NORMAL: '정상', BOUNDARY: '경계', VIOLATION: '위반' };

export const VIOLATION_LABEL = {
  INSIDE_FORBIDDEN_ZONE: '금지 구역 침범',
  OUTSIDE_ALLOWED_ZONE: '적재 구역 이탈',
  BOUNDARY: '경계선 근접',
};

export const ZONE_TYPE_LABEL = {
  KEEP_IN: '적재 구역 (KEEP_IN)',
  KEEP_OUT: '금지 구역 (KEEP_OUT)',
};

export const TRIGGER_LABEL = { MANUAL: '수동 업로드', SCHEDULED: '자동 수집' };

export const SOURCE_LABEL = { UPLOAD: '수동 업로드', RTSP: 'RTSP 스트림', VIDEO_FILE: '동영상 파일' };

export const CAMERA_STATUS_LABEL = { ACTIVE: '정상', INACTIVE: '비활성', OFFLINE: '연결 끊김' };

// MVP는 COCO 사전학습 클래스를 고정 사용한다 (기획서 1.2, 11장 리스크 2).
export const TARGET_CLASS_OPTIONS = [
  { value: 'box', label: '상자 (COCO: suitcase)' },
  { value: 'bottle', label: '병 (bottle)' },
  { value: 'person', label: '사람 (person)' },
  { value: 'chair', label: '의자 (chair)' },
  { value: 'backpack', label: '배낭 (backpack)' },
  { value: 'handbag', label: '핸드백 (handbag)' },
];

export function formatDateTime(iso) {
  if (!iso) return '-';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString('ko-KR', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  });
}

export function toDateInput(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

export function daysAgo(days) {
  const date = new Date();
  date.setDate(date.getDate() - days);
  return toDateInput(date);
}
