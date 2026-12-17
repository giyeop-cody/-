import { useEffect, useState } from 'react';
import { api } from '../api.js';
import { useCameras } from '../hooks.js';
import { SOURCE_LABEL } from '../constants.js';
import InspectionDetail from '../components/InspectionDetail.jsx';

export default function InspectPage() {
  const { cameras, loading, error: cameraError } = useCameras();
  const [cameraId, setCameraId] = useState('');
  const [samples, setSamples] = useState([]);
  const [selectedSample, setSelectedSample] = useState('');
  const [file, setFile] = useState(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);

  useEffect(() => {
    if (!cameraId && cameras.length > 0) setCameraId(String(cameras[0].id));
  }, [cameras, cameraId]);

  useEffect(() => {
    api
      .listSamples()
      .then((items) => {
        setSamples(items);
        if (items.length > 0) setSelectedSample(items[0].name);
      })
      .catch(() => setSamples([]));
  }, []);

  async function runInspection(source) {
    if (!cameraId) {
      setError('카메라를 선택하세요.');
      return;
    }
    setRunning(true);
    setError(null);
    try {
      setResult(await api.uploadInspection(source, Number(cameraId)));
    } catch (err) {
      setError(err.message);
      setResult(null);
    } finally {
      setRunning(false);
    }
  }

  async function runSample() {
    const sample = samples.find((item) => item.name === selectedSample);
    if (!sample) return;
    setRunning(true);
    setError(null);
    try {
      const response = await fetch(sample.url);
      const blob = await response.blob();
      await runInspection(new File([blob], sample.name, { type: blob.type || 'image/jpeg' }));
    } catch (err) {
      setError(err.message);
      setRunning(false);
    }
  }

  return (
    <>
      <div className="card">
        <h2>단일 이미지 점검</h2>
        {cameraError && <div className="alert error">{cameraError}</div>}

        <div className="grid-3">
          <div className="form-row">
            <label>카메라 (구역이 등록된 대상)</label>
            <select value={cameraId} onChange={(event) => setCameraId(event.target.value)} disabled={loading}>
              {cameras.length === 0 && <option value="">등록된 카메라 없음</option>}
              {cameras.map((camera) => (
                <option key={camera.id} value={camera.id}>
                  {camera.name} · {SOURCE_LABEL[camera.source_type]} · 구역 {camera.zone_count}개
                </option>
              ))}
            </select>
          </div>

          <div className="form-row">
            <label>이미지 파일</label>
            <input
              type="file"
              accept="image/*"
              onChange={(event) => setFile(event.target.files?.[0] || null)}
              disabled={running}
            />
          </div>

          <div className="form-row actions">
            <button
              type="button"
              className="btn btn-primary"
              disabled={!file || running || !cameraId}
              onClick={() => runInspection(file)}
            >
              {running ? '판정 중…' : '업로드 점검 실행'}
            </button>
          </div>
        </div>

        {samples.length > 0 && (
          <div className="sample-bar">
            <span className="hint">데모 샘플 (합성 데이터, 평가용 아님)</span>
            <select value={selectedSample} onChange={(event) => setSelectedSample(event.target.value)}>
              {samples.map((sample) => (
                <option key={sample.name} value={sample.name}>
                  {sample.name} — {sample.label}
                </option>
              ))}
            </select>
            <button type="button" className="btn btn-ghost" disabled={running || !cameraId} onClick={runSample}>
              샘플로 실행
            </button>
          </div>
        )}

        {error && <div className="alert error">{error}</div>}
        {!loading && cameras.length === 0 && (
          <div className="alert info">먼저 “카메라” 탭에서 카메라를 등록하고 “구역 설정” 탭에서 구역을 그려 주세요.</div>
        )}
      </div>

      {result ? (
        <InspectionDetail inspection={result} onViolationUpdated={setResult} />
      ) : (
        <div className="card">
          <div className="empty">이미지를 업로드하거나 데모 샘플을 선택해 점검을 실행하면 결과가 여기에 표시됩니다.</div>
        </div>
      )}
    </>
  );
}
