// ──────────────────────────────────────────────
// CameraStream — MJPEG 카메라 스트림 뷰어
// 백엔드가 카메라 끊김 시 NO SIGNAL 화면을 자체 송출하므로
// 프론트는 <img>에 src만 꽂아두면 끝.
// ──────────────────────────────────────────────

import { mediaUrl } from '@/lib/utils';

interface CameraStreamProps {
  /** /api/vision/stream/top 등 백엔드 스트림 경로 */
  src: string;
  /** 화면 좌상단 표시 라벨 */
  label: string;
}

export function CameraStream({ src, label }: CameraStreamProps) {
  return (
    <div className="relative h-full bg-zinc-900 rounded-xl border border-zinc-800 overflow-hidden flex items-center justify-center">
      <img
        src={mediaUrl(src)}
        alt={label}
        className="w-full h-full object-cover"
      />
      <span className="absolute top-2 left-2 bg-zinc-800/80 text-zinc-300 text-xs px-2 py-0.5 rounded border border-zinc-700/50 backdrop-blur-sm">
        {label}
      </span>
    </div>
  );
}
