import { CAMERA_STATUS_LABEL, STATUS_LABEL, VIOLATION_LABEL } from '../constants.js';

export function StatusBadge({ status }) {
  return <span className={`badge ${status}`}>{STATUS_LABEL[status] || status}</span>;
}

export function ViolationBadge({ type }) {
  const tone = type === 'BOUNDARY' ? 'BOUNDARY' : 'VIOLATION';
  return <span className={`badge ${tone}`}>{VIOLATION_LABEL[type] || type}</span>;
}

export function CameraStatusBadge({ status }) {
  return <span className={`badge ${status}`}>{CAMERA_STATUS_LABEL[status] || status}</span>;
}
