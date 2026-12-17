import { useCallback, useEffect, useState } from 'react';
import { api } from '../api.js';
import { useCameras } from '../hooks.js';
import { formatDateTime, STATUS_LABEL, TRIGGER_LABEL } from '../constants.js';
import { StatusBadge } from '../components/StatusBadge.jsx';
import InspectionDetail from '../components/InspectionDetail.jsx';

const PAGE_SIZE = 20;

export default function HistoryPage() {
  const { cameras } = useCameras();
  const [filters, setFilters] = useState({ camera_id: '', status: '', start_date: '', end_date: '' });
  const [page, setPage] = useState(0);
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState(null);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const result = await api.listInspections({ ...filters, limit: PAGE_SIZE, offset: page * PAGE_SIZE });
      setItems(result.items);
      setTotal(result.total);
      setError(null);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [filters, page]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!autoRefresh) return undefined;
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [autoRefresh, load]);

  const updateFilter = (key, value) => {
    setPage(0);
    setFilters((prev) => ({ ...prev, [key]: value }));
  };

  async function openDetail(id) {
    try {
      setSelected(await api.getInspection(id));
    } catch (err) {
      setError(err.message);
    }
  }

  const lastPage = Math.max(0, Math.ceil(total / PAGE_SIZE) - 1);

  return (
    <>
      <div className="card">
        <h2>점검 이력</h2>
        <div className="grid-3">
          <div className="form-row">
            <label>카메라</label>
            <select value={filters.camera_id} onChange={(event) => updateFilter('camera_id', event.target.value)}>
              <option value="">전체</option>
              {cameras.map((camera) => (
                <option key={camera.id} value={camera.id}>
                  {camera.name}
                </option>
              ))}
            </select>
          </div>
          <div className="form-row">
            <label>상태</label>
            <select value={filters.status} onChange={(event) => updateFilter('status', event.target.value)}>
              <option value="">전체</option>
              {Object.entries(STATUS_LABEL).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div className="form-row">
            <label>시작일</label>
            <input type="date" value={filters.start_date} onChange={(event) => updateFilter('start_date', event.target.value)} />
          </div>
          <div className="form-row">
            <label>종료일</label>
            <input type="date" value={filters.end_date} onChange={(event) => updateFilter('end_date', event.target.value)} />
          </div>
        </div>

        <div className="toolbar">
          <label className="inline-check">
            <input type="checkbox" checked={autoRefresh} onChange={(event) => setAutoRefresh(event.target.checked)} />
            5초마다 자동 새로고침
          </label>
          <button type="button" className="btn btn-ghost btn-sm" onClick={load} disabled={loading}>
            지금 새로고침
          </button>
          <span className="hint">{loading ? '불러오는 중…' : `총 ${total}건`}</span>
        </div>
        {error && <div className="alert error">{error}</div>}
      </div>

      <div className="card">
        {items.length === 0 ? (
          <div className="empty">조건에 맞는 점검 이력이 없습니다.</div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>점검 일시</th>
                  <th>카메라</th>
                  <th>상태</th>
                  <th>위반</th>
                  <th>경계</th>
                  <th>추론(ms)</th>
                  <th>방식</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr
                    key={item.id}
                    className={`clickable${selected && selected.id === item.id ? ' selected' : ''}`}
                    onClick={() => openDetail(item.id)}
                  >
                    <td>{item.id}</td>
                    <td>{formatDateTime(item.inspected_at)}</td>
                    <td>{item.camera_name}</td>
                    <td>
                      <StatusBadge status={item.overall_status} />
                    </td>
                    <td>{item.violation_count}</td>
                    <td>{item.boundary_count}</td>
                    <td>{item.inference_ms ?? '-'}</td>
                    <td>{TRIGGER_LABEL[item.trigger_type] || item.trigger_type}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="pager">
          <button type="button" className="btn btn-ghost btn-sm" disabled={page === 0} onClick={() => setPage(page - 1)}>
            이전
          </button>
          <span className="hint">
            {page + 1} / {lastPage + 1} 페이지
          </span>
          <button type="button" className="btn btn-ghost btn-sm" disabled={page >= lastPage} onClick={() => setPage(page + 1)}>
            다음
          </button>
        </div>
      </div>

      {selected && <InspectionDetail inspection={selected} onViolationUpdated={setSelected} />}
    </>
  );
}
