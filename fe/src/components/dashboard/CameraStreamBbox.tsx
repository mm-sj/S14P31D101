import { useEffect, useRef } from 'react';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
import { mediaUrl } from '@/lib/utils';

interface CameraStreamBboxProps {
  src: string;
  label: string;
}

export function CameraStreamBbox({ src, label }: CameraStreamBboxProps) {
  const imgRef = useRef<HTMLImageElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const detections = usePerceptionStore((s) => s.detections);

  useEffect(() => {
    const canvas = canvasRef.current;
    const img = imgRef.current;
    if (!canvas || !img) return;

    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    canvas.width = img.clientWidth;
    canvas.height = img.clientHeight;
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    const scaleX = img.clientWidth / (img.naturalWidth || img.clientWidth);
    const scaleY = img.clientHeight / (img.naturalHeight || img.clientHeight);

    detections.forEach((det) => {
      if (!det.bbox) return;
      const [x1, y1, x2, y2] = det.bbox;

      const rx = x1 * scaleX;
      const ry = y1 * scaleY;
      const rw = (x2 - x1) * scaleX;
      const rh = (y2 - y1) * scaleY;

      ctx.strokeStyle = det.isDisplaced ? '#f97316' : '#22d3ee';
      ctx.lineWidth = 1.5;
      ctx.strokeRect(rx, ry, rw, rh);

      const label = `${det.name} ${Math.round(det.confidence * 100)}%`;
      ctx.font = '11px monospace';
      const textW = ctx.measureText(label).width;
      ctx.fillStyle = det.isDisplaced ? '#f97316' : '#22d3ee';
      ctx.fillRect(rx, ry - 16, textW + 6, 16);
      ctx.fillStyle = '#000';
      ctx.fillText(label, rx + 3, ry - 3);
    });
  }, [detections]);

  return (
    <div className="relative bg-zinc-900 rounded-xl border border-zinc-800 overflow-hidden flex items-center justify-center">
      <img
        ref={imgRef}
        src={mediaUrl(src)}
        alt={label}
        className="w-full h-full object-cover"
      />
      <canvas
        ref={canvasRef}
        className="absolute inset-0 w-full h-full pointer-events-none"
      />
      <span className="absolute top-2 left-2 bg-zinc-800/80 text-zinc-300 text-xs px-2 py-0.5 rounded border border-zinc-700/50 backdrop-blur-sm">
        {label}
      </span>
    </div>
  );
}
