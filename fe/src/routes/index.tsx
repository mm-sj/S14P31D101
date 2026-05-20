import { createBrowserRouter } from 'react-router-dom';
import { Layout } from '../components/common/Layout';
import DashboardPage from '../pages/DashboardPage';
import ReportPage from '../pages/ReportPage';
import CinematicPage from '../pages/CinematicPage';

export const router = createBrowserRouter([
  {
    path: '/',
    element: <Layout />,
    children: [
      {
        index: true,
        element: <DashboardPage />,
      },
      {
        path: 'report',
        element: <ReportPage />,
      },
    ],
  },
  // 영상 촬영용 임시 페이지 — Layout(GNB/배경 tint) 밖에 두어 완전 검은 배경 유지
  {
    path: '/cinematic',
    element: <CinematicPage />,
  },
]);
