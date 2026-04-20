import { RouterProvider } from 'react-router-dom';
import { router } from './routes';
import { useJabisWebSocket } from '@/hooks/useJabisWebSocket';
import { EStopOverlay } from '@/components/common/EStopOverlay';
import { MockSimulator } from '@/components/common/MockSimulator';
import { ActionApproval } from '@/components/dashboard/ActionApproval';

function App() {
  // 🔰 이 한 줄로 백엔드와 WebSocket "실시간 전화선"이 연결됩니다.
  // 받은 데이터는 자동으로 Zustand 스토어에 저장됩니다.
  useJabisWebSocket();

  return (
    <>
      {/* 긴급 정지 시 화면 전체 빨간 경고 */}
      <EStopOverlay />
      <ActionApproval />
      <RouterProvider router={router} />
      <MockSimulator />
    </>
  );
}

export default App;

