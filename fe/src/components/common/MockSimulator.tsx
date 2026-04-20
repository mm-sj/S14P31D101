// ──────────────────────────────────────────────
// MockSimulator — UI 테스트용 가상 데이터 생성기
//
// 🔰 개발 환경(DEV)에서만 활성화되는 컴포넌트입니다.
// 좌측 하단의 버튼을 눌러 시뮬레이션을 켜면,
// 백엔드가 없어도 로봇 관절이 움직이고 빈번하게 로그가 찍힙니다.
// ──────────────────────────────────────────────

import { useState, useEffect } from 'react';
import { FlaskConical, Square } from 'lucide-react';
import { useRobotStore } from '@/stores/useRobotStore';
import { useSystemStore } from '@/stores/useSystemStore';
import { useActionStore } from '@/stores/useActionStore';
import type { ArmJointState } from '@/types/robot';


export function MockSimulator() {
  const [running, setRunning] = useState(false);

  useEffect(() => {
    if (!running) {
      useSystemStore.getState().setWebsocketConnected(false);
      return;
    }

    // 1. 상태 연결됨으로 강제 변경
    useSystemStore.getState().setWebsocketConnected(true);

    // 2. 60Hz 부드러운 로봇 움직임 시뮬레이션
    let tick = 0;
    const jointTimer = setInterval(() => {
      tick += 0.01; // 속도를 5배 늦춤
      
      // 조인트별로 그럴싸한 가동 범위와 위상을 다르게 줌
      const pan = Math.sin(tick * 0.5) * 0.8;                     // 좌우 회전 (-45° ~ 45°)
      const lift = Math.sin(tick * 0.8 + 1) * 0.4 - 0.2;          // 어깨 상하 이동
      const elbow = Math.cos(tick * 0.9) * 0.6 + 0.6;             // 팔꿈치 굽힘
      const wristLift = Math.sin(tick * 1.2 + 2) * 0.5;           // 손목 까딱까딱
      const wristRoll = Math.cos(tick * 0.4) * 0.3;               // 손목 회전 (천천히)
      
      const left: ArmJointState = {
        angles: [pan, lift, elbow, wristLift, wristRoll, 0],
        gripper: (Math.sin(tick * 1.5) + 1) / 2, // 0 ~ 1 사이로 부드럽게 열고 닫힘
      };
      
      // 오른쪽 팔은 왼쪽과 반대 방향(대칭) 느낌으로 움직이게
      const right: ArmJointState = {
        angles: [-pan, lift, elbow, -wristLift, -wristRoll, 0],
        gripper: (Math.cos(tick * 1.5) + 1) / 2,
      };

      const setJoint = useRobotStore.getState().setJointState;
      setJoint({ left, right });
    }, 1000 / 60);

    // 3. 2.5초마다 랜덤 로그 투척
    const logTimer = setInterval(() => {
      const addLog = useActionStore.getState().addLog;
      const msgs = [
        '[Vision] yolo_v8_model 추론 소요시간: 45ms',
        '[IK] 관절 역기구학 해 탐색 성공 (iters=12)',
        '[Motion] 부드러운 궤적 생성 완료',
        '[System] 쿨링팬 RPM 증가 경고',
      ];
      const levels: ('info' | 'warn' | 'ai')[] = ['info', 'info', 'warn', 'ai'];
      const r = Math.floor(Math.random() * msgs.length);
      
      addLog({ level: levels[r], message: msgs[r] });
    }, 2500);

    // 4. 10초마다 액션 진행 알림 → 5초 후 자동 완료(소멸)
    const actionTimer = setInterval(() => {
      const store = useActionStore.getState();
      const taskId = `t-${Date.now()}`;

      store.addPendingAction({
        taskId,
        action: 'pick_and_place',
        targetObject: '텀블러',
        arm: 'both',
        ttsText: '텀블러를 조심스럽게 집어 올립니다.',
        priority: 1,
        requestedAt: Date.now(),
      });

      // 5초 후 자동 완료 (백엔드 task_status 메시지를 흉내냄)
      setTimeout(() => {
        useActionStore.getState().removePendingAction(taskId);
        useActionStore.getState().addLog({
          level: 'info',
          message: `[작업 완료] ${taskId} — pick_and_place 성공`,
        });
      }, 5000);
    }, 10000);

    return () => {
      clearInterval(jointTimer);
      clearInterval(logTimer);
      clearInterval(actionTimer);
      useSystemStore.getState().setWebsocketConnected(false);
    };
  }, [running]);

  // 프로덕션 빌드에서는 아예 렌더링하지 않음
  if (!import.meta.env.DEV) return null;

  return (
    <div className="fixed bottom-4 left-4 z-[9999]">
      <button
        onClick={() => setRunning(!running)}
        className={`flex items-center gap-2 px-4 py-2 rounded-full shadow-lg font-bold text-sm transition-all ${
          running
            ? 'bg-red-500 hover:bg-red-600 text-white animate-pulse'
            : 'bg-emerald-500 hover:bg-emerald-600 text-white'
        }`}
      >
        {running ? <Square size={16} fill="currentColor" /> : <FlaskConical size={16} />}
        {running ? '시뮬레이션 중지' : 'UI 테스트 가동'}
      </button>
    </div>
  );
}
