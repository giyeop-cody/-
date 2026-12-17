import { useState } from 'react';
import { api } from '../api.js';
import { useCameras } from '../hooks.js';
import { formatDateTime, SOURCE_LABEL } from '../constants.js';
import { CameraStatusBadge } from '../components/StatusBadge.jsx';

const DEFAULT_FORM = { name: '', source_type: 'UPLOAD', rtsp_url: '', poll_interval_sec: 30 };

export default function CamerasPage() {
  const { cameras, loading, error: loadError, reload } = useCameras();
  const [form, setForm] = useState(DEFAULT_FORM);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [message, setMessage] = useState(null);

  const needsSource = form.source_type !== 'UPLOAD';

  async function createCamera(event) {
    event.preventDefault();
    setError(null);
    setMessage(null);
    if (!form.name.trim()) {
      setError('카메라 이름을 입력하세요.');
      return;
    }
    if (needsSource && !form.rtsp_url.trim()) {
      setError('RTSP 주소(또는 동영상 파일 경로)를 입력하세요.');
      return;
    }
    setBusy(true);
    try {
      await api.createCamera({
        name: form.name.trim(),
        source_type: form.source_type,
        rtsp_url: needsSource ? form.rtsp_url.trim() : null,
        poll_interval_sec: Number(form.poll_interval_sec),
      });
      setForm(DEFAULT_FORM);
      setMessage('카메라를 등록했습니다.');
      await reload();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function toggleStatus(camera) {
    setBusy(true);
    setError(null);
    try {
      await api.updateCamera(camera.id, { status: camera.status === 'ACTIVE' ? 'INACTIVE' : 'ACTIVE' });
      await reload();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function removeCamera(camera) {
    if (!window.confirm(`'${camera.name}' 카메라와 연결된 구역·점검 이력을 모두 삭제할까요?`)) return;
    setBusy(true);
    setError(null);
    try {
      await api.deleteCamera(camera.id);
      setMessage('카메라를 삭제했습니다.');
      await reload();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="card">
        <h2>카메라 · 스트림 소스</h2>
        {loadError && <div className="alert error">{loadError}</div>}
        {error && <div className="alert error">{error}</div>}
        {message && <div className="alert success">{message}</div>}

        {cameras.length === 0 && !loading ? (
          <div className="empty">등록된 카메라가 없습니다.</div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>이름</th>
                  <th>소스</th>
                  <th>주소</th>
                  <th>주기(초)</th>
                  <th>상태</th>
                  <th>구역</th>
                  <th>최근 점검</th>
                  <th>관리</th>
                </tr>
              </thead>
              <tbody>
                {cameras.map((camera) => (
                  <tr key={camera.id}>
                    <td>{camera.id}</td>
                    <td>{camera.name}</td>
                    <td>{SOURCE_LABEL[camera.source_type] || camera.source_type}</td>
                    <td>{camera.rtsp_url || '-'}</td>
                    <td>{camera.source_type === 'UPLOAD' ? '-' : camera.poll_interval_sec}</td>
                    <td>
                      <CameraStatusBadge status={camera.status} />
                    </td>
                    <td>{camera.zone_count}</td>
                    <td>{formatDateTime(camera.last_inspected_at)}</td>
                    <td>
                      <div className="toolbar" style={{ margin: 0 }}>
                        {camera.source_type !== 'UPLOAD' && (
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            disabled={busy}
                            onClick={() => toggleStatus(camera)}
                          >
                            {camera.status === 'ACTIVE' ? '비활성화' : '활성화'}
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          disabled={busy}
                          onClick={() => removeCamera(camera)}
                        >
                          삭제
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <form className="card" onSubmit={createCamera}>
        <h2>새 카메라 등록</h2>
        <div className="grid-3">
          <div className="form-row">
            <label>이름</label>
            <input
              type="text"
              value={form.name}
              placeholder="예: 작업장_소화전_01"
              onChange={(event) => setForm({ ...form, name: event.target.value })}
            />
          </div>
          <div className="form-row">
            <label>소스 종류</label>
            <select value={form.source_type} onChange={(event) => setForm({ ...form, source_type: event.target.value })}>
              {Object.entries(SOURCE_LABEL).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div className="form-row">
            <label>점검 주기(초)</label>
            <input
              type="number"
              min="5"
              max="86400"
              value={form.poll_interval_sec}
              disabled={!needsSource}
              onChange={(event) => setForm({ ...form, poll_interval_sec: event.target.value })}
            />
          </div>
        </div>

        {needsSource && (
          <div className="form-row">
            <label>{form.source_type === 'RTSP' ? 'RTSP 주소 (읽기 전용)' : '동영상 파일 경로'}</label>
            <input
              type="text"
              value={form.rtsp_url}
              placeholder="rtsp://viewer:passwd@192.168.1.100:554/ch1/main"
              onChange={(event) => setForm({ ...form, rtsp_url: event.target.value })}
            />
            <span className="hint">
              개발 시뮬레이션: scripts/run_mock_rtsp.sh 가 송출하는 rtsp://127.0.0.1:8555/cam1 을 등록하세요.
            </span>
          </div>
        )}

        <button type="submit" className="btn btn-primary" disabled={busy}>
          등록
        </button>
      </form>
    </>
  );
}
