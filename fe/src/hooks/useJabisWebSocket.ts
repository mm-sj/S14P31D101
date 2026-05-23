// ──────────────────────────────────────────────
// useJabisWebSocket — WebSocket 연결 훅 (네이티브 API 사용)
//
// 🔰 쉬운 설명:
// REST API가 "전화 한 번 걸고 끊기"라면,
// WebSocket은 "전화를 계속 연결해둔 채로 실시간 대화"하는 것입니다.
//
// 이 훅은 백엔드와 WebSocket 전화선을 연결하고,
// 로봇 관절 각도, 비전 인식, 졸음 감지 등
// 실시간 데이터를 받아서 Zustand 스토어에 저장해줍니다.
//
// react-use-websocket 라이브러리의 CJS/ESM 호환성 문제로
// 네이티브 WebSocket API를 직접 사용합니다.
// ──────────────────────────────────────────────

import { useEffect, useRef, useCallback } from 'react';
import { useSystemStore } from '@/stores/useSystemStore';
import { useRobotStore } from '@/stores/useRobotStore';
import { usePerceptionStore } from '@/stores/usePerceptionStore';
import { useActionStore } from '@/stores/useActionStore';
import { snakeToCamel } from '@/utils/caseConverter';
import type {
  JointState,
  RobotMode,
  Detection,
  PostureState,
  DrowsinessState,
} from '@/types/robot';
import type { PendingAction, LogEntry } from '@/stores/useActionStore';

// ─── WebSocket 메시지 타입 ───────────────────

/** 백엔드 → 프론트 메시지 공통 구조 */
interface WsMessage {
  type: string;
  data: unknown;
  timestamp?: number;
}

/** 모드 변경 메시지 데이터 */
interface ModeChangeData {
  mode: RobotMode;
}

/** E-Stop 상태 메시지 데이터 */
interface EStopData {
  eStopped: boolean;
}

// ─── 상수 ────────────────────────────────────

/** 최대 재연결 대기 시간 (30초) */
const MAX_RECONNECT_INTERVAL = 30_000;

/** 초기 재연결 대기 시간 (1초) */
const BASE_RECONNECT_INTERVAL = 1_000;

// ─── 훅 본체 ─────────────────────────────────

/**
 * Jabis WebSocket 연결 훅
 *
 * 🔰 사용법:
 * ```tsx
 * function App() {
 *   useJabisWebSocket(); // 이 한 줄이면 연결 완료!
 *   return <Dashboard />;
 * }
 * ```
 *
 * 이 훅이 하는 일:
 * 1. 백엔드와 WebSocket 연결을 열어줌
 * 2. 연결이 끊기면 자동으로 다시 연결 시도 (1초 → 2초 → 4초 → ... 최대 30초)
 * 3. 받은 메시지를 종류별로 분류해서 Zustand 스토어에 저장
 * 4. 연결 상태(연결됨/끊김)를 useSystemStore에 반영
 */
export function useJabisWebSocket() {
  // ── 스토어 액션 가져오기 ──
  const setWsConnected = useSystemStore((s) => s.setWebsocketConnected);
  const setHeartbeat = useSystemStore((s) => s.setHeartbeat);

  const setMode = useRobotStore((s) => s.setMode);
  const setEStopped = useRobotStore((s) => s.setEStopped);

  const setDetections = usePerceptionStore((s) => s.setDetections);
  const setPosture = usePerceptionStore((s) => s.setPosture);
  const setDrowsiness = usePerceptionStore((s) => s.setDrowsiness);

  const addPendingAction = useActionStore((s) => s.addPendingAction);
  const removePendingAction = useActionStore((s) => s.removePendingAction);
  const addLog = useActionStore((s) => s.addLog);

  // ── Refs (컴포넌트 리렌더링과 무관한 값 유지) ──
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectAttemptRef = useRef(0);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isMountedRef = useRef(true);

  // ── 메시지 처리 함수 ──
  const handleMessage = useCallback(
    (event: MessageEvent) => {
      try {
        // 1. JSON 파싱 + snake_case → camelCase 변환
        const raw = JSON.parse(event.data as string);
        const msg = snakeToCamel(raw) as WsMessage;

        // 2. 메시지 type에 따라 해당 스토어에 저장
        switch (msg.type) {
          // 관절 각도 업데이트 (20Hz)
          // 백엔드 포맷: { type: 'joint_state', data: { left?, right? } }
          // 1호기/2호기가 따로 발행할 수 있어 한쪽만 와도 안전하게 부분 업데이트.
          case 'joint_state': {
            const d = msg.data as Partial<JointState>;
            if (d?.left)  useRobotStore.getState().setLeftArm(d.left);
            if (d?.right) useRobotStore.getState().setRightArm(d.right);
            break;
          }

          // 모드 변경 알림
          // jetson_bridge 에서 embedded status → mode_change 변환 후 브로드캐스트
          case 'mode_change': {
            const d = msg.data as ModeChangeData | null;
            if (d?.mode) {
              const prevMode = useRobotStore.getState().mode;
              setMode(d.mode);
              // 모니터링 모드에서 벗어날 때 세션 정리 (ACT 자동 종료 / E-Stop 경로)
              if (['focus', 'movie', 'game'].includes(prevMode)) {
                usePerceptionStore.getState().setFocusSessionRunning(false);
              }
            }
            break;
          }

          // E-Stop 상태 변경
          // 두 경로 모두 도달:
          //  1) BE REST(/api/e-stop) → dashboard.broadcast_estop({eStopped})
          //  2) LCD 터치 → 2호기 server.py broadcast → BE jetson_bridge _relay → FE
          case 'e_stop': {
            const d = msg.data as EStopData | null;
            if (typeof d?.eStopped === 'boolean') {
              setEStopped(d.eStopped);
              if (d.eStopped) {
                useActionStore.getState().clearPendingActions();
                addLog({ level: 'error', message: '[E-STOP] 긴급 정지 발동 — 대기 작업 전체 취소' });
              } else {
                addLog({ level: 'info', message: '[E-STOP] 긴급 정지 해제' });
              }
            }
            break;
          }

          // 시스템 알림 (message가 최상위에 있음)
          case 'notification': {
            const message = (msg as WsMessage & { message?: string }).message;
            addLog({ level: 'info', message: message ?? JSON.stringify(msg) });
            break;
          }

          // YOLO 물체 인식 결과 (objects가 최상위에 있음, msg는 이미 camelCase 변환됨)
          case 'perception': {
            const objects = (msg as WsMessage & { objects?: unknown[] }).objects;
            setDetections(Array.isArray(objects) ? objects as Detection[] : []);
            break;
          }

          // 자세 분석 결과 (백엔드 posture.py: data 자체가 PostureState)
          case 'posture': {
            const d = msg.data as PostureState | null;
            if (d?.mainStatus) setPosture(d);
            break;
          }

          // 졸음 감지 결과 — Jetson → BE → WS 브로드캐스트 경로 확인 필요
          case 'drowsiness': {
            const d = msg.data as DrowsinessState | null;
            if (d && typeof d.isDrowsy === 'boolean') setDrowsiness(d);
            break;
          }

          // 하트비트 (서버가 살아있는지 확인용)
          case 'heartbeat': {
            setHeartbeat({
              lastReceivedAt: Date.now(),
              uptimeSec: (msg.data as { uptimeSec?: number })?.uptimeSec ?? 0,
            });
            break;
          }

          // 액션 진행 알림 (3초 유예, 필요 시 취소 가능)
          case 'action_pending': {
            const d = msg.data as PendingAction;
            addPendingAction({ ...d, requestedAt: Date.now() });
            addLog({
              level: 'ai',
              message: `[승인 요청] ${d.action}${d.targetObject ? ` → ${d.targetObject}` : ''}`,
            });
            break;
          }

          // 시스템 로그 (백엔드에서 보내는 로그 메시지)
          case 'log': {
            const d = msg.data as { level?: LogEntry['level']; message?: string };
            addLog({
              level: d.level ?? 'info',
              message: d.message ?? JSON.stringify(msg.data),
            });
            break;
          }

          // 태스크 상태 변경 → status 별로 분기 (executing 은 진행중 표시만,
          // complete/failed 일 때만 pendingAction 제거)
          case 'task_status': {
            const d = msg.data as {
              taskId: string;
              status?: 'executing' | 'complete' | 'failed';
              target?: string;
              result?: string;
            };
            const detail = d.target ?? d.result;

            if (d.status === 'executing') {
              addLog({
                level: 'info',
                message: `[진행중] ${d.taskId}${detail ? ` — ${detail}` : ''}`,
              });
            } else if (d.status === 'failed') {
              removePendingAction(d.taskId);
              addLog({
                level: 'warn',
                message: `[작업 실패] ${d.taskId}${detail ? ` — ${detail}` : ''}`,
              });
            } else {
              removePendingAction(d.taskId);
              addLog({
                level: 'info',
                message: `[작업 완료] ${d.taskId}${detail ? ` — ${detail}` : ''}`,
              });
            }
            break;
          }

          default:
            if (import.meta.env.DEV) {
              console.log('[WS] 알 수 없는 메시지:', msg.type, msg.data);
            }
        }
      } catch {
        if (import.meta.env.DEV) {
          console.warn('[WS] 메시지 파싱 실패:', event.data);
        }
      }
    },
    [
      setMode,
      setEStopped,
      setDetections,
      setPosture,
      setDrowsiness,
      setHeartbeat,
      addPendingAction,
      removePendingAction,
      addLog,
    ],
  );

  // ── WebSocket 연결 함수 ──
  const connect = useCallback(() => {
    // 이미 연결된 상태면 무시
    if (wsRef.current?.readyState === WebSocket.OPEN) return;

    // 프로덕션(Vercel)은 VITE_WS_URL로 직접 연결, 개발은 Vite 프록시(/ws) 사용
    const wsUrl = import.meta.env.VITE_WS_URL
      ? `${import.meta.env.VITE_WS_URL}/ws`
      : `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}/ws`;

    if (import.meta.env.DEV) {
      console.log('[WS] 연결 시도...', wsUrl);
    }

    const ws = new WebSocket(wsUrl);

    ws.onopen = () => {
      reconnectAttemptRef.current = 0; // 재시도 카운터 리셋
      setWsConnected(true);
      if (import.meta.env.DEV) {
        console.log('[WS] ✅ 연결됨');
      }
    };

    ws.onmessage = handleMessage;

    ws.onclose = () => {
      setWsConnected(false);
      if (import.meta.env.DEV) {
        console.log('[WS] ❌ 연결 해제');
      }

      // 컴포넌트가 아직 마운트 상태면 자동 재연결
      if (isMountedRef.current) {
        const delay = Math.min(
          BASE_RECONNECT_INTERVAL * 2 ** reconnectAttemptRef.current,
          MAX_RECONNECT_INTERVAL,
        );
        reconnectAttemptRef.current += 1;

        if (import.meta.env.DEV) {
          console.log(`[WS] ${delay / 1000}초 후 재연결 시도...`);
        }

        reconnectTimerRef.current = setTimeout(() => {
          if (isMountedRef.current) connect();
        }, delay);
      }
    };

    ws.onerror = () => {
      if (import.meta.env.DEV) {
        console.warn('[WS] ⚠️ 에러 발생');
      }
      // onerror 후 onclose가 자동 호출되므로 여기서 추가 처리 불필요
    };

    wsRef.current = ws;
  }, [handleMessage, setWsConnected]);

  // ── 마운트 시 연결, 언마운트 시 정리 ──
  useEffect(() => {
    isMountedRef.current = true;
    connect();

    return () => {
      isMountedRef.current = false;

      // 재연결 타이머 취소
      if (reconnectTimerRef.current) {
        clearTimeout(reconnectTimerRef.current);
      }

      // WebSocket 정리 (이벤트 핸들러 제거 후 닫기)
      if (wsRef.current) {
        wsRef.current.onopen = null;
        wsRef.current.onmessage = null;
        wsRef.current.onclose = null;
        wsRef.current.onerror = null;
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, [connect]);
}
