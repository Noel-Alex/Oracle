import { Outlet, useLocation } from 'react-router-dom';
import { TopBar } from './components/layout/TopBar';
import { CommandPalette } from './components/layout/CommandPalette';
import { useWebSocket, type WSStatus } from './hooks/useWebSocket';
import { getWsUrl } from './api/system';
import { useSystemStore } from './store/system-store';

const pageTitleMap: Record<string, string> = {
  launcher: 'Launcher',
  system: 'System',
  ingestion: 'Ingestion',
  investigations: 'Investigations',
  graph: 'Knowledge Graph',
  workers: 'Workers',
  models: 'Models',
  analytics: 'Analytics',
  command: 'Command',
};

function useWsStatus(): WSStatus {
  const { status } = useWebSocket({
    url: getWsUrl(),
    reconnectInterval: 1000,
    maxReconnectDelay: 30000,
  });
  return status;
}

export function App() {
  const ws = useWsStatus();
  const ac = useSystemStore.getState().alerts.filter(a => a.level === 'error' || a.level === 'warning').length;
  const location = useLocation();
  const pathParts = location.pathname.split('/').filter(Boolean);
  const currentPath = pathParts[0] || 'launcher';
  const currentTitle = pageTitleMap[currentPath] || 'Launcher';

  return (
    <div className="app-layout">
      <TopBar title={currentTitle} wsStatus={ws} alertCount={ac} />
      <div className="app-layout__main">
        <div key={location.pathname} className="page-transition">
          <Outlet />
        </div>
      </div>
      <CommandPalette />
    </div>
  );
}
