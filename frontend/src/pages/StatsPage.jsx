import { useCallback, useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api } from '../api.js';
import { useCameras } from '../hooks.js';
import { daysAgo, toDateInput, VIOLATION_LABEL } from '../constants.js';

export default function StatsPage() {
  const { cameras } = useCameras();
  const [filters, setFilters] = useState({ from: daysAgo(6), to: toDateInput(new Date()), camera_id: '' });
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setStats(await api.getStats(filters));
      setError(null);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [filters]);

  useEffect(() => {
    load();
  }, [load]);

  const trend = (stats?.by_date || []).map((item) => ({
    date: item.date.slice(5),
    '점검 건수': item.inspections,
    '위반 점검': item.violating_inspections,
  }));
  const byZone = (stats?.by_zone || []).map((item) => ({ name: item.zone_name, 위반: item.count }));
  const byClass = (stats?.by_class || []).map((item) => ({ name: item.class_name, 위반: item.count }));

  return (
    <>
      <div className="card">
        <h2>위반 통계</h2>
        <div className="grid-3">
          <div className="form-row">
            <label>시작일</label>
            <input type="date" value={filters.from} onChange={(event) => setFilters({ ...filters, from: event.target.value })} />
          </div>
          <div className="form-row">
            <label>종료일</label>
            <input type="date" value={filters.to} onChange={(event) => setFilters({ ...filters, to: event.target.value })} />
          </div>
          <div className="form-row">
            <label>카메라</label>
            <select value={filters.camera_id} onChange={(event) => setFilters({ ...filters, camera_id: event.target.value })}>
              <option value="">전체</option>
              {cameras.map((camera) => (
                <option key={camera.id} value={camera.id}>
                  {camera.name}
                </option>
              ))}
            </select>
          </div>
        </div>
        {error && <div className="alert error">{error}</div>}
        {loading && <div className="hint">집계 중…</div>}
      </div>

      {stats && (
        <>
          <div className="kpis">
            <div className="kpi">
              <div className="label">총 점검</div>
              <div className="value">{stats.total_inspections}</div>
            </div>
            <div className="kpi">
              <div className="label">위반 발생 점검</div>
              <div className="value violation">{stats.violating_inspections}</div>
            </div>
            <div className="kpi">
              <div className="label">위반 건수</div>
              <div className="value violation">{stats.total_violations}</div>
            </div>
            <div className="kpi">
              <div className="label">경계 경고</div>
              <div className="value boundary">{stats.total_boundary}</div>
            </div>
            <div className="kpi">
              <div className="label">위반 점검 비율</div>
              <div className="value">{(stats.violation_rate * 100).toFixed(1)}%</div>
            </div>
          </div>

          <div className="card">
            <h2>일자별 점검·위반 추이</h2>
            <div className="chart-box">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={trend} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="date" tick={{ fontSize: 12 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Legend />
                  <Line type="monotone" dataKey="점검 건수" stroke="#2563eb" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="위반 점검" stroke="#dc2626" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="charts-grid">
            <div className="card">
              <h2>구역별 누적 위반</h2>
              {byZone.length === 0 ? (
                <div className="empty">위반 내역이 없습니다.</div>
              ) : (
                <div className="chart-box">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={byZone} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                      <Tooltip />
                      <Bar dataKey="위반" fill="#dc2626" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="card">
              <h2>객체별 누적 위반</h2>
              {byClass.length === 0 ? (
                <div className="empty">위반 내역이 없습니다.</div>
              ) : (
                <div className="chart-box">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={byClass} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                      <Tooltip />
                      <Bar dataKey="위반" fill="#d97706" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>
          </div>

          <div className="card">
            <h2>위반 유형별 집계</h2>
            {stats.by_type.length === 0 ? (
              <div className="empty">위반 내역이 없습니다.</div>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>유형</th>
                      <th>건수</th>
                    </tr>
                  </thead>
                  <tbody>
                    {stats.by_type.map((item) => (
                      <tr key={item.violation_type}>
                        <td>{VIOLATION_LABEL[item.violation_type] || item.violation_type}</td>
                        <td>{item.count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </>
  );
}
