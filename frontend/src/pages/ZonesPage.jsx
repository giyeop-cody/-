import { useCallback, useEffect, useState } from 'react';
import { api } from '../api.js';
import { useCameras } from '../hooks.js';
import { SOURCE_LABEL, TARGET_CLASS_OPTIONS, ZONE_TYPE_LABEL } from '../constants.js';
import ZoneEditor from '../components/ZoneEditor.jsx';

const DEFAULT_FORM = { name: '', zone_type: 'KEEP_IN', target_classes: ['box', 'bottle'], buffer_px: 8 };

export default function ZonesPage() {
  const { cameras, loading, reload: reloadCameras } = useCameras();
  const [cameraId, setCameraId] = useState('');
  const [zones, setZones] = useState([]);
  const [nonce, setNonce] = useState(() => Date.now());
  const [points, setPoints] = useState([]);
  const [closed, setClosed] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState(DEFAULT_FORM);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [message, setMessage] = useState(null);

  const camera = cameras.find((item) => String(item.id) === String(cameraId));

  useEffect(() => {
    if (!cameraId && cameras.length > 0) setCameraId(String(cameras[0].id));
  }, [cameras, cameraId]);

  const loadZones = useCallback(async () => {
    if (!cameraId) return;
    try {
      setZones(await api.listZones(cameraId));
    } catch (err) {
      setError(err.message);
    }
  }, [cameraId]);

  const resetEditor = useCallback(() => {
    setPoints([]);
    setClosed(false);
    setEditingId(null);
    setForm(DEFAULT_FORM);
  }, []);

  useEffect(() => {
    resetEditor();
    setError(null);
    setMessage(null);
    loadZones();
  }, [cameraId, loadZones, resetEditor]);

  const toggleClass = (value) => {
    setForm((prev) => ({
      ...prev,
      target_classes: prev.target_classes.includes(value)
        ? prev.target_classes.filter((item) => item !== value)
        : [...prev.target_classes, value],
    }));
  };

  async function saveZone(event) {
    event.preventDefault();
    setError(null);
    setMessage(null);
    if (!form.name.trim()) {
      setError('구역 이름을 입력하세요.');
      return;
    }
    if (points.length < 3 || !closed) {
      setError('다각형을 완성하세요 (꼭짓점 3개 이상 + “다각형 닫기”).');
      return;
    }

    setBusy(true);
    try {
      const payload = {
        camera_id: Number(cameraId),
        name: form.name.trim(),
        zone_type: form.zone_type,
        polygon_json: points.map((point) => [Number(point.x.toFixed(4)), Number(point.y.toFixed(4))]),
        target_classes: form.target_classes,
        buffer_px: Number(form.buffer_px),
      };
      if (editingId) {
        await api.updateZone(editingId, payload);
        setMessage('구역을 수정했습니다.');
      } else {
        await api.createZone(payload);
        setMessage('구역을 등록했습니다.');
      }
      resetEditor();
      await loadZones();
      reloadCameras();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function startEdit(zone) {
    setEditingId(zone.id);
    setPoints(zone.polygon_json.map(([x, y]) => ({ x, y })));
    setClosed(true);
    setForm({
      name: zone.name,
      zone_type: zone.zone_type,
      target_classes: zone.target_classes,
      buffer_px: zone.buffer_px,
    });
    setError(null);
    setMessage(null);
  }

  async function removeZone(zone) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const result = await api.deleteZone(zone.id);
      setMessage(result.deactivated ? '위반 이력이 있어 구역을 비활성화했습니다.' : '구역을 삭제했습니다.');
      if (editingId === zone.id) resetEditor();
      await loadZones();
      reloadCameras();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function uploadReference(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      await api.uploadReference(cameraId, file);
      setNonce(Date.now());
      setMessage('참조 이미지를 업로드했습니다.');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
      event.target.value = '';
    }
  }

  return (
    <>
      <div className="card">
        <h2>안전 구역 설정</h2>
        <div className="grid-3">
          <div className="form-row">
            <label>카메라</label>
            <select value={cameraId} onChange={(event) => setCameraId(event.target.value)} disabled={loading}>
              {cameras.length === 0 && <option value="">등록된 카메라 없음</option>}
              {cameras.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name} · {SOURCE_LABEL[item.source_type]}
                </option>
              ))}
            </select>
          </div>

          {camera && camera.source_type === 'UPLOAD' && (
            <div className="form-row">
              <label>참조 이미지 (구역을 그릴 기준 이미지)</label>
              <input type="file" accept="image/*" onChange={uploadReference} disabled={busy} />
            </div>
          )}

          {camera && camera.source_type !== 'UPLOAD' && (
            <div className="form-row">
              <label>스트림 스냅샷</label>
              <button type="button" className="btn btn-ghost" onClick={() => setNonce(Date.now())}>
                현재 프레임 다시 가져오기
              </button>
            </div>
          )}
        </div>

        {error && <div className="alert error">{error}</div>}
        {message && <div className="alert success">{message}</div>}
        {!loading && cameras.length === 0 && (
          <div className="alert info">“카메라” 탭에서 카메라를 먼저 등록하세요.</div>
        )}
      </div>

      {cameraId && (
        <div className="grid-2">
          <div className="card">
            <h2>다각형 그리기</h2>
            <ZoneEditor
              imageSrc={api.snapshotUrl(cameraId, nonce)}
              zones={zones.filter((zone) => zone.id !== editingId)}
              points={points}
              onPointsChange={setPoints}
              closed={closed}
              onClosedChange={setClosed}
            />
          </div>

          <div>
            <form className="card" onSubmit={saveZone}>
              <h2>{editingId ? '구역 수정' : '새 구역 등록'}</h2>

              <div className="form-row">
                <label>구역 이름</label>
                <input
                  type="text"
                  value={form.name}
                  placeholder="예: 원자재 적재구역"
                  onChange={(event) => setForm({ ...form, name: event.target.value })}
                />
              </div>

              <div className="form-row">
                <label>구역 종류</label>
                <select value={form.zone_type} onChange={(event) => setForm({ ...form, zone_type: event.target.value })}>
                  {Object.entries(ZONE_TYPE_LABEL).map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
                <span className="hint">
                  {form.zone_type === 'KEEP_IN'
                    ? '대상 객체가 구역 밖으로 나가면 위반'
                    : '대상 객체가 구역 안에 들어오면 위반'}
                </span>
              </div>

              <div className="form-row">
                <label>감시 대상 클래스 (선택하지 않으면 모든 클래스)</label>
                <div className="checkbox-group">
                  {TARGET_CLASS_OPTIONS.map((option) => (
                    <label key={option.value}>
                      <input
                        type="checkbox"
                        checked={form.target_classes.includes(option.value)}
                        onChange={() => toggleClass(option.value)}
                      />
                      {option.label}
                    </label>
                  ))}
                </div>
              </div>

              <div className="form-row">
                <label>경계 완충값 buffer_px (경계선 ±N픽셀은 경고로 분류)</label>
                <input
                  type="number"
                  min="0"
                  max="100"
                  value={form.buffer_px}
                  onChange={(event) => setForm({ ...form, buffer_px: event.target.value })}
                />
              </div>

              <div className="toolbar">
                <button type="submit" className="btn btn-primary" disabled={busy}>
                  {editingId ? '수정 저장' : '구역 저장'}
                </button>
                {editingId && (
                  <button type="button" className="btn btn-ghost" onClick={resetEditor} disabled={busy}>
                    취소
                  </button>
                )}
              </div>
            </form>

            <div className="card">
              <h2>등록된 구역 ({zones.length})</h2>
              {zones.length === 0 ? (
                <div className="empty">등록된 구역이 없습니다. 왼쪽에서 다각형을 그려 저장하세요.</div>
              ) : (
                <ul className="zone-list">
                  {zones.map((zone) => (
                    <li key={zone.id}>
                      <div>
                        <div className="zone-name">{zone.name}</div>
                        <div className="zone-sub">
                          {zone.zone_type} · 대상 {zone.target_classes.join(', ') || '전체'} · buffer {zone.buffer_px}px ·
                          꼭짓점 {zone.polygon_json.length}개
                        </div>
                      </div>
                      <div className="zone-actions">
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => startEdit(zone)} disabled={busy}>
                          편집
                        </button>
                        <button type="button" className="btn btn-danger btn-sm" onClick={() => removeZone(zone)} disabled={busy}>
                          삭제
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
