import { createBrowserRouter, Navigate } from 'react-router-dom';
import { App } from './App';
import { LauncherPage } from './pages/LauncherPage';
import { SystemPage } from './pages/SystemPage';
import { IngestionPage } from './pages/IngestionPage';
import { InvestigationsPage } from './pages/InvestigationsPage';
import { GraphPage } from './pages/GraphPage';
import { WorkersPage } from './pages/WorkersPage';
import { ModelsPage } from './pages/ModelsPage';
import { AnalyticsPage } from './pages/AnalyticsPage';

export const router = createBrowserRouter([
  {
    path: '/',
    element: <App />,
    children: [
      { index: true, element: <LauncherPage /> },
      { path: 'system', element: <SystemPage /> },
      { path: 'ingestion', element: <IngestionPage /> },
      { path: 'investigations', element: <InvestigationsPage /> },
      { path: 'investigations/:id', element: <InvestigationsPage /> },
      { path: 'graph', element: <GraphPage /> },
      { path: 'workers', element: <WorkersPage /> },
      { path: 'models', element: <ModelsPage /> },
      { path: 'analytics', element: <AnalyticsPage /> },
      { path: '*', element: <Navigate to="/system" replace /> },
    ],
  },
]);
