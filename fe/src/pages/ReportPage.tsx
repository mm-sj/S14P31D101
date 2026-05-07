import { useState, useEffect, useCallback, useMemo } from 'react';
import {
  LineChart, Line, XAxis, YAxis, Tooltip, Legend,
  ResponsiveContainer, PieChart, Pie,
} from 'recharts';
import { getPostureHistory, getPostureSummary } from '@/api/history';
import type { PostureRecord, PostureSummaryData, PostureHourlyStat } from '@/types/robot';

// ── 상수 ──────────────────────────────────────
type PostureStatus = PostureRecord['status'];

const STATUS_COLOR: Record<PostureStatus, string> = {
  good:    '#22d3ee',
  warning: '#fbbf24',
  bad:     '#f87171',
};
const STATUS_LABEL: Record<PostureStatus, string> = {
  good:    '정상',
  warning: '주의',
  bad:     '거북목',
};

// ── 유틸 ──────────────────────────────────────
function toLocalDate(d: Date) {
  return d.toLocaleDateString('sv-SE'); // YYYY-MM-DD
}

/** PostureRecord[] → 시간대별 집계 */
function aggregateHourly(records: PostureRecord[]): PostureHourlyStat[] {
  const map = Array.from({ length: 24 }, (_, h) => ({
    hour: h, good: 0, warning: 0, bad: 0,
  }));
  for (const r of records) {
    const h = parseInt(r.time.split(':')[0], 10);
    if (h >= 0 && h < 24) map[h][r.status]++;
  }
  return map.filter((s) => s.good + s.warning + s.bad > 0);
}

// ── [DEV] Mock 데이터 ──────────────────────────
function generateMockRecords(): PostureRecord[] {
  const statuses: PostureStatus[] = ['good', 'good', 'good', 'warning', 'bad'];
  const records: PostureRecord[] = [];
  for (let h = 9; h <= 18; h++) {
    const slots = h >= 14 && h <= 16 ? 12 : 6; // 오후 피로 시뮬
    for (let i = 0; i < slots; i++) {
      const status = statuses[Math.floor(Math.random() * statuses.length)];
      records.push({
        time: `${String(h).padStart(2, '0')}:${String(i * 5).padStart(2, '0')}`,
        status,
        neckAngle: status === 'bad' ? -(20 + Math.random() * 15) : -(5 + Math.random() * 10),
      });
    }
  }
  return records;
}

const MOCK_SUMMARY: PostureSummaryData = {
  goodPostureRatio: 62.0,
  turtleNeckCount: 14,
  worstTimeRange: '14:00~15:00',
};

// ── 커스텀 툴팁 ──────────────────────────────
function ChartTooltip({ active, payload, label }: {
  active?: boolean;
  payload?: { name: string; value: number; color: string }[];
  label?: string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-zinc-800 border border-zinc-700 rounded-lg px-3 py-2 text-xs shadow-xl">
      <p className="text-zinc-300 mb-1 font-medium">{label}시</p>
      {payload.map((p) => (
        <p key={p.name} style={{ color: p.color }}>{p.name}: {p.value}회</p>
      ))}
    </div>
  );
}

// ── 요약 카드 ──────────────────────────────
function StatCard({ label, value, sub, color }: {
  label: string; value: string; sub?: string; color?: string;
}) {
  return (
    <div className="bg-zinc-800/60 border border-zinc-700/50 rounded-xl px-4 py-3 flex flex-col gap-1">
      <span className="text-xs text-zinc-400">{label}</span>
      <span className={`text-2xl font-bold tabular-nums ${color ?? 'text-zinc-100'}`}>{value}</span>
      {sub && <span className="text-xs text-zinc-500">{sub}</span>}
    </div>
  );
}

// ── 메인 페이지 ──────────────────────────────
export default function ReportPage() {
  const [date, setDate]           = useState(toLocalDate(new Date()));
  const [records, setRecords]     = useState<PostureRecord[]>([]);
  const [summary, setSummary]     = useState<PostureSummaryData | null>(null);
  const [loading, setLoading]     = useState(false);
  const [useMock, setUseMock]     = useState(false);

  const loadData = useCallback(async (d: string, mock: boolean) => {
    if (mock) {
      setLoading(false);
      setRecords(generateMockRecords());
      setSummary(MOCK_SUMMARY);
      return;
    }
    setLoading(true);
    try {
      const [hist, sum] = await Promise.all([
        getPostureHistory(d),
        getPostureSummary(d),
      ]);
      setRecords(hist);
      setSummary(sum);
    } catch {
      setRecords([]);
      setSummary(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadData(date, useMock); }, [date, useMock, loadData]);

  const hourly  = useMemo(() => aggregateHourly(records), [records]);
  const pieData = useMemo(() => {
    const counts: Record<PostureStatus, number> = { good: 0, warning: 0, bad: 0 };
    for (const r of records) counts[r.status]++;
    return (['good', 'warning', 'bad'] as const)
      .filter((s) => counts[s] > 0)
      .map((s) => ({ name: STATUS_LABEL[s], value: counts[s], fill: STATUS_COLOR[s] }));
  }, [records]);

  const isEmpty = !loading && records.length === 0;

  return (
    <div className="w-full h-full flex flex-col gap-4 overflow-y-auto">

      {/* ── 헤더 ── */}
      <header className="flex justify-between items-center bg-zinc-900 px-5 py-4 rounded-xl border border-zinc-800 shrink-0">
        <div>
          <h1 className="text-xl font-bold">자세 리포트</h1>
          <p className="text-sm text-zinc-400 mt-0.5">거북목·자세 이상 누적 통계</p>
        </div>
        <div className="flex items-center gap-3">
          {/* [DEV] mock 토글 */}
          <button
            onClick={() => setUseMock((v) => !v)}
            className={`text-xs px-2 py-1 rounded transition-colors ${useMock ? 'bg-violet-700 text-violet-200' : 'bg-zinc-700 text-zinc-400'}`}
          >
            {useMock ? 'Mock ON' : 'Mock OFF'}
          </button>
          <input
            type="date"
            value={date}
            max={toLocalDate(new Date())}
            onChange={(e) => setDate(e.target.value)}
            className="bg-zinc-800 border border-zinc-700 rounded-lg px-3 py-1.5 text-sm text-zinc-100 focus:outline-none focus:border-cyan-600 transition-colors"
          />
        </div>
      </header>

      {loading ? (
        <div className="flex-1 flex items-center justify-center text-zinc-500 text-sm">로딩 중…</div>
      ) : isEmpty ? (
        <div className="flex-1 flex flex-col items-center justify-center gap-2 text-zinc-500">
          <span className="text-4xl select-none">🧘</span>
          <span className="text-sm">해당 날짜의 자세 기록이 없습니다</span>
        </div>
      ) : (
        <>
          {/* ── 요약 카드 ── */}
          <div className="grid grid-cols-3 gap-3 shrink-0">
            <StatCard
              label="정상 자세 비율"
              value={summary ? `${summary.goodPostureRatio.toFixed(1)}%` : '—'}
              color={summary && summary.goodPostureRatio >= 70 ? 'text-emerald-400' : 'text-amber-400'}
            />
            <StatCard
              label="거북목 감지 횟수"
              value={summary ? `${summary.turtleNeckCount}회` : '—'}
              color={summary && summary.turtleNeckCount > 10 ? 'text-red-400' : 'text-zinc-100'}
            />
            <StatCard
              label="최다 이상 시간대"
              value={summary?.worstTimeRange ?? '—'}
              color="text-amber-400"
            />
          </div>

          {/* ── 시간대별 차트 ── */}
          <div className="bg-zinc-900 border border-zinc-800 rounded-xl p-5 shrink-0">
            <h2 className="text-sm font-semibold text-zinc-300 mb-4">시간대별 자세 상태</h2>
            <ResponsiveContainer width="100%" height={220}>
              <LineChart data={hourly}>
                <XAxis
                  dataKey="hour"
                  tickFormatter={(v) => `${v}시`}
                  tick={{ fill: '#71717a', fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  tick={{ fill: '#71717a', fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                  allowDecimals={false}
                />
                <Tooltip content={<ChartTooltip />} />
                <Legend
                  wrapperStyle={{ fontSize: 11, paddingTop: 8 }}
                  formatter={(v) => <span style={{ color: '#a1a1aa' }}>{v}</span>}
                />
                <Line dataKey="good"    name="정상"   type="monotone" stroke={STATUS_COLOR.good}    strokeWidth={2} dot={false} />
                <Line dataKey="warning" name="주의"   type="monotone" stroke={STATUS_COLOR.warning} strokeWidth={2} dot={false} />
                <Line dataKey="bad"     name="거북목" type="monotone" stroke={STATUS_COLOR.bad}     strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>

          {/* ── 하단: 분포 + 최근 이상 목록 ── */}
          <div className="grid grid-cols-2 gap-3 shrink-0 pb-4">

            {/* 자세 분포 */}
            <div className="bg-zinc-900 border border-zinc-800 rounded-xl p-5">
              <h2 className="text-sm font-semibold text-zinc-300 mb-3">자세 분포</h2>
              <div className="flex items-center gap-4">
                <ResponsiveContainer width={140} height={140}>
                  <PieChart>
                    <Pie
                      data={pieData}
                      cx="50%"
                      cy="50%"
                      innerRadius={40}
                      outerRadius={65}
                      paddingAngle={2}
                      dataKey="value"
                    />

                    <Tooltip
                      formatter={(v) => [`${v ?? 0}회`, '']}
                      contentStyle={{ background: '#27272a', border: '1px solid #3f3f46', borderRadius: 8, fontSize: 12 }}
                    />
                  </PieChart>
                </ResponsiveContainer>
                <div className="flex flex-col gap-2 flex-1">
                  {pieData.map((d) => (
                    <div key={d.name} className="flex items-center justify-between text-xs">
                      <div className="flex items-center gap-1.5">
                        <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: d.fill }} />
                        <span className="text-zinc-300">{d.name}</span>
                      </div>
                      <span className="text-zinc-400 tabular-nums">{d.value}회</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {/* 최근 이상 감지 목록 */}
            <div className="bg-zinc-900 border border-zinc-800 rounded-xl p-5 flex flex-col min-h-0">
              <h2 className="text-sm font-semibold text-zinc-300 mb-3">최근 이상 감지</h2>
              <div className="overflow-y-auto flex-1 space-y-1">
                {records
                  .filter((r) => r.status !== 'good')
                  .slice(-20)
                  .reverse()
                  .map((r, i) => (
                    <div key={i} className="flex items-center justify-between text-xs py-1.5 border-b border-zinc-800/60">
                      <div className="flex items-center gap-2">
                        <span
                          className="text-xs px-2 py-0.5 rounded-full"
                          style={{ background: STATUS_COLOR[r.status] + '22', color: STATUS_COLOR[r.status] }}
                        >
                          {STATUS_LABEL[r.status]}
                        </span>
                        {r.neckAngle !== null && (
                          <span className="text-zinc-500">{r.neckAngle.toFixed(1)}°</span>
                        )}
                      </div>
                      <span className="text-zinc-500 tabular-nums">{r.time}</span>
                    </div>
                  ))}
                {records.filter((r) => r.status !== 'good').length === 0 && (
                  <p className="text-zinc-600 text-xs">이상 감지 없음</p>
                )}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
