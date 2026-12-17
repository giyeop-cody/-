import { useCallback, useEffect, useRef, useState } from 'react';

const HIT_RADIUS_PX = 12;
const ZONE_COLORS = {
  KEEP_IN: { fill: 'rgba(22, 163, 74, 0.18)', stroke: '#16a34a' },
  KEEP_OUT: { fill: 'rgba(220, 38, 38, 0.18)', stroke: '#dc2626' },
};
const EDIT_COLOR = { fill: 'rgba(37, 99, 235, 0.25)', stroke: '#2563eb' };

const clamp = (value) => Math.min(1, Math.max(0, value));

/**
 * 기준 이미지 위에 다각형을 그리는 캔버스 편집기.
 * 좌표는 모두 정규화 좌표(0~1)로 관리하므로 이미지 해상도와 무관하다.
 */
export default function ZoneEditor({ imageSrc, zones = [], points, onPointsChange, closed, onClosedChange }) {
  const canvasRef = useRef(null);
  const imageRef = useRef(null);
  const dragIndexRef = useRef(null);
  const [size, setSize] = useState({ width: 1280, height: 720 });
  const [imageTick, setImageTick] = useState(0);
  const [cursor, setCursor] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);

  useEffect(() => {
    setLoadError(null);
    setLoading(true);
    const image = new Image();
    image.onload = () => {
      imageRef.current = image;
      setSize({ width: image.naturalWidth || 1280, height: image.naturalHeight || 720 });
      setLoading(false);
      setImageTick((tick) => tick + 1);
    };
    image.onerror = () => {
      imageRef.current = null;
      setLoadError('기준 이미지를 불러오지 못했습니다.');
      setLoading(false);
      setImageTick((tick) => tick + 1);
    };
    image.src = imageSrc;
  }, [imageSrc]);

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const { width: W, height: H } = size;
    ctx.clearRect(0, 0, W, H);

    if (imageRef.current) {
      ctx.drawImage(imageRef.current, 0, 0, W, H);
    } else {
      ctx.fillStyle = '#e5e7eb';
      ctx.fillRect(0, 0, W, H);
    }

    const tracePolygon = (polygon) => {
      ctx.beginPath();
      polygon.forEach(([x, y], index) => {
        if (index === 0) ctx.moveTo(x * W, y * H);
        else ctx.lineTo(x * W, y * H);
      });
      ctx.closePath();
    };

    // 이미 등록된 구역
    zones.forEach((zone) => {
      const color = ZONE_COLORS[zone.zone_type] || ZONE_COLORS.KEEP_IN;
      tracePolygon(zone.polygon_json);
      ctx.fillStyle = color.fill;
      ctx.fill();
      ctx.strokeStyle = color.stroke;
      ctx.lineWidth = 2;
      ctx.stroke();

      const [x0, y0] = zone.polygon_json[0];
      const label = `${zone.name} [${zone.zone_type}]`;
      ctx.font = '600 18px "Noto Sans KR", sans-serif';
      const textWidth = ctx.measureText(label).width;
      ctx.fillStyle = 'rgba(15, 23, 42, 0.78)';
      ctx.fillRect(x0 * W, y0 * H - 26, textWidth + 12, 24);
      ctx.fillStyle = '#fff';
      ctx.fillText(label, x0 * W + 6, y0 * H - 8);
    });

    if (points.length === 0) return;

    // 편집 중인 다각형
    const px = points.map((point) => [point.x * W, point.y * H]);
    ctx.beginPath();
    ctx.moveTo(px[0][0], px[0][1]);
    px.slice(1).forEach(([x, y]) => ctx.lineTo(x, y));
    if (closed) ctx.closePath();
    if (closed) {
      ctx.fillStyle = EDIT_COLOR.fill;
      ctx.fill();
    }
    ctx.strokeStyle = EDIT_COLOR.stroke;
    ctx.lineWidth = 3;
    ctx.stroke();

    if (!closed && cursor) {
      ctx.setLineDash([6, 6]);
      ctx.beginPath();
      ctx.moveTo(px[px.length - 1][0], px[px.length - 1][1]);
      ctx.lineTo(cursor.x * W, cursor.y * H);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    px.forEach(([x, y], index) => {
      const isFirst = index === 0;
      ctx.beginPath();
      ctx.arc(x, y, isFirst ? 9 : 7, 0, Math.PI * 2);
      ctx.fillStyle = !closed && isFirst && points.length >= 3 ? '#16a34a' : EDIT_COLOR.stroke;
      ctx.fill();
      ctx.strokeStyle = '#fff';
      ctx.lineWidth = 2;
      ctx.stroke();
    });
  }, [points, closed, zones, cursor, size, imageTick]);

  useEffect(() => {
    draw();
  }, [draw]);

  const toNormalized = (event) => {
    const rect = canvasRef.current.getBoundingClientRect();
    return {
      x: clamp((event.clientX - rect.left) / rect.width),
      y: clamp((event.clientY - rect.top) / rect.height),
    };
  };

  const findVertex = (point) => {
    const rect = canvasRef.current.getBoundingClientRect();
    const scale = size.width / rect.width;
    let best = -1;
    let bestDistance = HIT_RADIUS_PX * scale;
    points.forEach((vertex, index) => {
      const distance = Math.hypot((vertex.x - point.x) * size.width, (vertex.y - point.y) * size.height);
      if (distance < bestDistance) {
        best = index;
        bestDistance = distance;
      }
    });
    return best;
  };

  const handlePointerDown = (event) => {
    if (loadError) return;
    const point = toNormalized(event);
    const index = findVertex(point);
    if (index >= 0) {
      if (!closed && index === 0 && points.length >= 3) {
        onClosedChange(true);
        return;
      }
      dragIndexRef.current = index;
      event.currentTarget.setPointerCapture(event.pointerId);
      return;
    }
    if (!closed) onPointsChange([...points, point]);
  };

  const handlePointerMove = (event) => {
    const point = toNormalized(event);
    setCursor(point);
    if (dragIndexRef.current !== null) {
      const index = dragIndexRef.current;
      onPointsChange(points.map((vertex, i) => (i === index ? point : vertex)));
    }
  };

  const handlePointerUp = () => {
    dragIndexRef.current = null;
  };

  const handleDoubleClick = () => {
    if (closed || points.length < 3) return;
    const last = points[points.length - 1];
    const prev = points[points.length - 2];
    const duplicated = Math.hypot(last.x - prev.x, last.y - prev.y) < 0.02;
    onPointsChange(duplicated ? points.slice(0, -1) : points);
    onClosedChange(true);
  };

  const undo = () => {
    if (closed) {
      onClosedChange(false);
      return;
    }
    onPointsChange(points.slice(0, -1));
  };

  const reset = () => {
    onPointsChange([]);
    onClosedChange(false);
  };

  return (
    <div>
      <div className="canvas-wrap">
        <canvas
          ref={canvasRef}
          width={size.width}
          height={size.height}
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerLeave={() => setCursor(null)}
          onDoubleClick={handleDoubleClick}
        />
      </div>

      <div className="toolbar">
        <button type="button" className="btn btn-ghost btn-sm" disabled={points.length === 0} onClick={undo}>
          {closed ? '다시 열기' : '마지막 점 취소'}
        </button>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={closed || points.length < 3}
          onClick={() => onClosedChange(true)}
        >
          다각형 닫기
        </button>
        <button type="button" className="btn btn-ghost btn-sm" disabled={points.length === 0} onClick={reset}>
          새로 그리기
        </button>
        <span className="hint">
          {loading ? '기준 이미지를 불러오는 중…' : `꼭짓점 ${points.length}개${closed ? ' · 완성' : ''}`}
        </span>
      </div>

      <p className="hint">
        이미지를 클릭해 꼭짓점을 추가하세요. 첫 꼭짓점을 다시 클릭하거나 “다각형 닫기”를 누르면 완성됩니다.
        꼭짓점은 드래그로 옮길 수 있습니다.
      </p>
      {loadError && <div className="alert error">{loadError}</div>}
    </div>
  );
}
