import { useCallback, useEffect, useState } from 'react';
import { api } from './api.js';

// 카메라 목록을 조회·새로고침하는 공통 훅
export function useCameras() {
  const [cameras, setCameras] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      setCameras(await api.listCameras());
      setError(null);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    reload();
  }, [reload]);

  return { cameras, loading, error, reload };
}
