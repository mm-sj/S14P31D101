import { createBrowserRouter } from 'react-router-dom';
import { Layout } from '../components/common/Layout';
import DashboardPage from '../pages/DashboardPage';
import ObjectsPage from '../pages/ObjectsPage';
import ReportPage from '../pages/ReportPage';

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
        path: 'objects',
        element: <ObjectsPage />,
      },
      {
        path: 'report',
        element: <ReportPage />,
      },
    ],
  },
]);
