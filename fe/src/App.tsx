import { useEffect } from 'react';
import { RouterProvider } from 'react-router-dom';
import { router } from './routes';
import { useJabisWebSocket } from '@/hooks/useJabisWebSocket';
import { EStopOverlay } from '@/components/common/EStopOverlay';
import { MockSimulator } from '@/components/common/MockSimulator';
import { ActionApproval } from '@/components/dashboard/ActionApproval';
import { getRobotState } from '@/api/robot';
import { useRobotStore } from '@/stores/useRobotStore';
import { useSystemStore } from '@/stores/useSystemStore';

function App() {
  useJabisWebSocket();

  const setMode = useRobotStore((s) => s.setMode);
  const setJointState = useRobotStore((s) => s.setJointState);
  const setRobotEStopped = useRobotStore((s) => s.setEStopped);
  const setSystemEStopped = useSystemStore((s) => s.setEStopped);

  useEffect(() => {
    getRobotState()
      .then((state) => {
        setMode(state.mode);
        setJointState(state.jointState);
        setRobotEStopped(state.eStopped);
        setSystemEStopped(state.eStopped);
      })
      .catch(() => {});
  }, []);

  return (
    <>
      {/* 긴급 정지 시 화면 전체 빨간 경고 */}
      <EStopOverlay />
      <ActionApproval />
      <RouterProvider router={router} />
      {import.meta.env.DEV && <MockSimulator />}
    </>
  );
}

export default App;

