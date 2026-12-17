import { useEffect, useState } from 'react';
import { api } from '../api.js';
import { formatDateTime, TRIGGER_LABEL } from '../constants.js';
import { StatusBadge, ViolationBadge } from './StatusBadge.jsx';

function ViolationRow({ violation, onUpdated }) {
  const [memo, setMemo] = useState(violation.memo || '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  async function patch(payload) {
    setSaving(true);
    setError(null);
    try {
      const updated = await api.updateViolation(violation.id, payload);
      setMemo(updated.memo || '');
      onUpdated(updated);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  const saveMemo = () => {
    if ((violation.memo || '') !== memo) patch({ memo });
  };

  return (
    <tr>
      <td>
        <ViolationBadge type={violation.violation_type} />
      </td>
      <td>{violation.zone_name || `#${violation.zone_id}`}</td>
      <td>{violation.class_name || '-'}</td>
      <td>
        <input
          type="checkbox"
          checked={violation.resolved}
          disabled={saving}
          onChange={(event) => patch({ resolved: event.target.checked })}
          title="현장 조치 완료"
        />
      </td>
      <td>
        <input
          className="memo-input"
          type="text"
          value={memo}
          placeholder="조치 메모 (향후 NLP 분석 대상)"
          disabled={saving}
          onChange={(event) => setMemo(event.target.value)}
          onBlur={saveMemo}
          onKeyDown={(event) => {
            if (event.key === 'Enter') event.currentTarget.blur();
          }}
        />
        {error && <div className="hint error-text">{error}</div>}
      </td>
    </tr>
  );
}

export default function InspectionDetail({ inspection, onViolationUpdated }) {
  const [kind, setKind] = useState('result');
  const [imageFailed, setImageFailed] = useState(false);
  const showRaw = kind === 'raw' && inspection.raw_image_url;
  const imageUrl = showRaw ? inspection.raw_image_url : api.imageUrl(inspection.id, 'result');

  useEffect(() => {
    setImageFailed(false);
  }, [imageUrl]);
  const strictCount = inspection.violations.filter((item) => item.violation_type !== 'BOUNDARY').length;
  const boundaryCount = inspection.violations.length - strictCount;

  const handleUpdated = (updated) => {
    if (!onViolationUpdated) return;
    onViolationUpdated({
      ...inspection,
      violations: inspection.violations.map((item) => (item.id === updated.id ? updated : item)),
    });
  };

  return (
    <div className="card">
      <h2>
        점검 결과 #{inspection.id}
        <StatusBadge status={inspection.overall_status} />
      </h2>
      <div className="detail-meta">
        카메라 {inspection.camera_name} · {formatDateTime(inspection.inspected_at)} ·{' '}
        {TRIGGER_LABEL[inspection.trigger_type] || inspection.trigger_type} · 추론 {inspection.inference_ms ?? '-'} ms
      </div>

      <div className="kpis">
        <div className="kpi">
          <div className="label">위반</div>
          <div className="value violation">{strictCount}</div>
        </div>
        <div className="kpi">
          <div className="label">경계 경고</div>
          <div className="value boundary">{boundaryCount}</div>
        </div>
        <div className="kpi">
          <div className="label">탐지 객체</div>
          <div className="value">{inspection.detections.length}</div>
        </div>
      </div>

      <div className="toolbar">
        <button
          type="button"
          className={`btn btn-sm ${kind === 'result' ? 'btn-primary' : 'btn-ghost'}`}
          onClick={() => setKind('result')}
        >
          판정 오버레이
        </button>
        <button
          type="button"
          className={`btn btn-sm ${kind === 'raw' ? 'btn-primary' : 'btn-ghost'}`}
          disabled={!inspection.raw_image_url}
          onClick={() => setKind('raw')}
        >
          원본
        </button>
      </div>
      {imageFailed ? (
        <div className="empty">보관 기간이 지나 이미지가 삭제되었거나 불러올 수 없습니다.</div>
      ) : (
        <img className="result-image" src={imageUrl} alt="점검 결과 이미지" onError={() => setImageFailed(true)} />
      )}

      <h3>위반 · 경계 ({inspection.violations.length})</h3>
      {inspection.violations.length === 0 ? (
        <div className="empty">위반 항목이 없습니다.</div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>유형</th>
                <th>구역</th>
                <th>객체</th>
                <th>조치</th>
                <th>메모</th>
              </tr>
            </thead>
            <tbody>
              {inspection.violations.map((violation) => (
                <ViolationRow key={violation.id} violation={violation} onUpdated={handleUpdated} />
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h3>탐지 객체 ({inspection.detections.length})</h3>
      {inspection.detections.length === 0 ? (
        <div className="empty">탐지된 객체가 없습니다.</div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>클래스</th>
                <th>신뢰도</th>
                <th>BBox [x1, y1, x2, y2]</th>
                <th>접지점 (foot-point)</th>
              </tr>
            </thead>
            <tbody>
              {inspection.detections.map((detection) => (
                <tr key={detection.id}>
                  <td>{detection.class_name}</td>
                  <td>{detection.confidence.toFixed(2)}</td>
                  <td>[{detection.bbox.map((value) => Math.round(value)).join(', ')}]</td>
                  <td>
                    ({Math.round(detection.foot_point[0])}, {Math.round(detection.foot_point[1])})
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
