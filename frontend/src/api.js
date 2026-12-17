// 백엔드 REST API 클라이언트.
// 같은 origin에서 FastAPI가 API와 정적 파일을 함께 서빙하므로 상대 경로를 사용한다.

const BASE = import.meta.env.VITE_API_BASE || '';

function query(params = {}) {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') search.set(key, value);
  });
  const text = search.toString();
  return text ? `?${text}` : '';
}

function json(method, body) {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
}

async function request(path, options = {}) {
  const response = await fetch(BASE + path, options);
  if (!response.ok) {
    let detail = `요청 실패 (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body.detail === 'string') detail = body.detail;
      else if (Array.isArray(body.detail)) detail = body.detail.map((item) => item.msg).join(', ');
    } catch {
      // JSON이 아닌 오류 응답은 상태 코드만 표시
    }
    throw new Error(detail);
  }
  if (response.status === 204) return null;
  return response.json();
}

export const api = {
  health: () => request('/api/health'),

  // 카메라
  listCameras: () => request('/api/cameras'),
  createCamera: (payload) => request('/api/cameras', json('POST', payload)),
  updateCamera: (id, payload) => request(`/api/cameras/${id}`, json('PATCH', payload)),
  deleteCamera: (id) => request(`/api/cameras/${id}`, { method: 'DELETE' }),
  uploadReference: (id, file) => {
    const form = new FormData();
    form.append('file', file);
    return request(`/api/cameras/${id}/reference`, { method: 'POST', body: form });
  },
  snapshotUrl: (id, nonce = Date.now()) => `${BASE}/api/cameras/${id}/snapshot?t=${nonce}`,

  // 구역
  listZones: (cameraId) => request(`/api/zones${query({ camera_id: cameraId })}`),
  createZone: (payload) => request('/api/zones', json('POST', payload)),
  updateZone: (id, payload) => request(`/api/zones/${id}`, json('PUT', payload)),
  deleteZone: (id) => request(`/api/zones/${id}`, { method: 'DELETE' }),

  // 점검
  uploadInspection: (file, cameraId) => {
    const form = new FormData();
    form.append('file', file);
    form.append('camera_id', String(cameraId));
    return request('/api/inspections/upload', { method: 'POST', body: form });
  },
  async listInspections(params) {
    const response = await fetch(`${BASE}/api/inspections${query(params)}`);
    if (!response.ok) throw new Error(`이력 조회 실패 (${response.status})`);
    return { items: await response.json(), total: Number(response.headers.get('X-Total-Count') || 0) };
  },
  getInspection: (id) => request(`/api/inspections/${id}`),
  imageUrl: (id, kind = 'result') => `${BASE}/api/inspections/${id}/image?kind=${kind}`,
  updateViolation: (id, payload) => request(`/api/violations/${id}`, json('PATCH', payload)),

  // 통계
  getStats: (params) => request(`/api/stats/violations${query(params)}`),

  // 데모 샘플 (합성 데이터)
  listSamples: () => request('/api/samples'),
};
