import {
  LineChart, Line, XAxis, YAxis, Tooltip,
  ReferenceLine, ResponsiveContainer,
} from 'recharts';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
import type { PostureMainStatus } from '@/types/robot';

// 거북목 판정 임계값 (BE posture.py 기준)
const TURTLE_THRESHOLD = -20;

const STATUS_COLOR: Record<PostureMainStatus, string> = {
  normal:       '#22d3ee',
  warning:      '#fbbf24',
  turtle_neck:  '#f87171',
  posture_lean: '#fb923c',
  invalid:      '#9ca3af',
  yaw_invalid:  '#9ca3af',
  distance_invalid: '#9ca3af',
};
const STATUS_LABEL: Record<PostureMainStatus, string> = {
  normal:       '정상',
  warning:      '주의',
  turtle_neck:  '거북목',
  posture_lean: '기울어짐',
  invalid:      '측정 불가',
  yaw_invalid:  '측정 불가',
  distance_invalid: '측정 불가',
};

function fmtTime(ms: number) {
  return new Date(ms).toLocaleTimeString('ko-KR', {
    hour: '2-digit', minute: '2-digit', second: '2-digit',
  });
}

function ChartTooltip({ active, payload }: {
  active?: boolean;
  payload?: { value: number; payload: { t: number; status: PostureMainStatus } }[];
}) {
  if (!active || !payload?.length) return null;
  const { value, payload: p } = payload[0];
  return (
    <div className="bg-zinc-800 border border-zinc-700 rounded-lg px-3 py-2 text-xs shadow-xl">
      <p className="text-zinc-400 mb-0.5">{fmtTime(p.t)}</p>
      <p style={{ color: STATUS_COLOR[p.status] }}>{STATUS_LABEL[p.status]}</p>
      <p className="text-zinc-200 tabular-nums">{value.toFixed(1)}°</p>
    </div>
  );
}

export function PostureChart() {
  const history = usePerceptionStore((s) => s.postureHistory);
  const posture = usePerceptionStore((s) => s.posture);

  const currentStatus = posture.mainStatus;
  const currentColor  = STATUS_COLOR[currentStatus] ?? STATUS_COLOR.invalid;

  // pitchDeg가 없는 포인트는 차트에서 제외
  const data = history.filter((p) => p.pitchDeg !== null);

  return (
    <div className="w-full h-full flex flex-col min-h-0 p-3 gap-2">
      {/* 헤더 */}
      <div className="flex items-center justify-between shrink-0">
        <span className="text-xs font-semibold text-zinc-300">실시간 자세 추이</span>
        <span
          className="text-xs px-2 py-0.5 rounded-full"
          style={{ background: currentColor + '22', color: currentColor }}
        >
          {STATUS_LABEL[currentStatus] ?? STATUS_LABEL.invalid}
          {posture.pitchDeg !== null && ` · ${posture.pitchDeg.toFixed(1)}°`}
        </span>
      </div>

      {/* 차트 */}
      {data.length < 2 ? (
        <div className="flex-1 flex items-center justify-center text-zinc-600 text-xs">
          데이터 수집 중…
        </div>
      ) : (
        <div className="flex-1 min-h-0">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: -16 }}>
              <XAxis
                dataKey="t"
                tickFormatter={fmtTime}
                tick={{ fill: '#52525b', fontSize: 9 }}
                axisLine={false}
                tickLine={false}
                interval="preserveStartEnd"
              />
              <YAxis
                tick={{ fill: '#52525b', fontSize: 10 }}
                axisLine={false}
                tickLine={false}
                tickFormatter={(v) => `${v}°`}
                domain={['auto', 'auto']}
              />
              <Tooltip content={<ChartTooltip />} />

              {/* 거북목 임계선 */}
              <ReferenceLine
                y={TURTLE_THRESHOLD}
                stroke="#f87171"
                strokeDasharray="4 3"
                strokeWidth={1}
                label={{ value: '거북목', fill: '#f87171', fontSize: 9, position: 'insideTopRight' }}
              />

              <Line
                dataKey="pitchDeg"
                type="monotone"
                stroke={currentColor}
                strokeWidth={2}
                dot={false}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}
