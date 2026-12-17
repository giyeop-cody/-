import { useEffect, useState } from 'react';
import { api } from './api.js';
import InspectPage from './pages/InspectPage.jsx';
import ZonesPage from './pages/ZonesPage.jsx';
import HistoryPage from './pages/HistoryPage.jsx';
import StatsPage from './pages/StatsPage.jsx';
import CamerasPage from './pages/CamerasPage.jsx';

const TABS = [
  { id: 'inspect', label: '점검 실행', Component: InspectPage },
  { id: 'zones', label: '구역 설정', Component: ZonesPage },
  { id: 'history', label: '점검 이력', Component: HistoryPage },
  { id: 'stats', label: '위반 통계', Component: StatsPage },
  { id: 'cameras', label: '카메라', Component: CamerasPage },
];

export default function App() {
  const [tab, setTab] = useState('inspect');
  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState(null);

  useEffect(() => {
    let active = true;
    const check = () => {
      api
        .health()
        .then((result) => {
          if (!active) return;
          setHealth(result);
          setHealthError(null);
        })
        .catch((err) => {
          if (!active) return;
          setHealth(null);
          setHealthError(err.message);
        });
    };
    check();
    const timer = setInterval(check, 15000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);

  const { Component } = TABS.find((item) => item.id === tab);

  return (
    <div className="app">
      <header className="app-header">
        <div>
          <h1>작업장 안전 구역 자동 점검</h1>
          <p>3정 5S 정위치·정품·정리 자동 판정 MVP — 다각형 구역 + 바닥 접지점(foot-point) 판정</p>
        </div>
        <div className="health">
          <span className={`dot ${health ? 'ok' : 'down'}`} />
          {healthError
            ? `백엔드 연결 실패: ${healthError}`
            : health
              ? `API 정상 · 모델 ${health.model_loaded ? '로드됨' : '대기'} · 스케줄러 ${health.scheduler ? '동작 중' : '꺼짐'}`
              : '확인 중…'}
        </div>
      </header>

      <nav className="nav">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={item.id === tab ? 'active' : ''}
            onClick={() => setTab(item.id)}
          >
            {item.label}
          </button>
        ))}
      </nav>

      <main className="main">
        <Component key={tab} />
      </main>
    </div>
  );
}
