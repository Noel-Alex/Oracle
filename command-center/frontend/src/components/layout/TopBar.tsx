import { useState } from 'react';
import { NavLink } from 'react-router-dom';
import { Sun, Moon } from 'lucide-react';
import type { WSStatus } from '../../hooks/useWebSocket';
import { useTheme } from '../../hooks/useTheme';

interface TopBarProps {
  title: string; // Left for compatibility
  wsStatus: WSStatus;
  alertCount?: number; // Left for compatibility
}

export function TopBar({ wsStatus }: TopBarProps) {
  const [liveLogEnabled, setLiveLogEnabled] = useState(true);
  const { theme, toggle } = useTheme();

  const handleCmdKClick = () => {
    const event = new KeyboardEvent('keydown', {
      key: 'k',
      ctrlKey: true,
      metaKey: true,
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(event);
  };

  return (
    <header className="top-bar">
      {/* Left: Logo block */}
      <div className="top-bar-left">
        <span className="logo-dot" />
        <div className="logo-text-group">
          <h1 className="logo-title">ORACLE SWARM</h1>
          <span className="logo-subtitle">Graph RAG control surface</span>
        </div>
      </div>

      {/* Center: Navigation pills */}
      <nav className="top-bar-nav">
        <NavLink to="/" end className={({ isActive }) => `nav-pill${isActive ? ' active' : ''}`}>
          LAUNCHER
        </NavLink>
        <NavLink to="/system" className={({ isActive }) => `nav-pill${isActive ? ' active' : ''}`}>
          SYSTEM
        </NavLink>
        <NavLink to="/ingestion" className={({ isActive }) => `nav-pill${isActive ? ' active' : ''}`}>
          INGESTION
        </NavLink>
        <NavLink to="/investigations" className={({ isActive }) => `nav-pill${isActive ? ' active' : ''}`}>
          INVESTIGATIONS
        </NavLink>
        <NavLink to="/graph" className={({ isActive }) => `nav-pill${isActive ? ' active' : ''}`}>
          GRAPH
        </NavLink>
        <NavLink to="/workers" className={({ isActive }) => `nav-pill${isActive ? ' active' : ''}`}>
          WORKERS
        </NavLink>
        <NavLink to="/analytics" className={({ isActive }) => `nav-pill${isActive ? ' active' : ''}`}>
          ANALYTICS
        </NavLink>
      </nav>

      {/* Right: Theme toggle, Cmd+K and Live log toggle */}
      <div className="top-bar-right">
        <button
          className="theme-toggle-btn"
          onClick={toggle}
          aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}
          title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}
        >
          {theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
        </button>
        <button className="cmd-k-btn" onClick={handleCmdKClick} aria-label="Open command palette">
          <span className="cmd-k-icon">⌘</span>
          <span className="cmd-k-text">K</span>
        </button>
        <button
          className={`live-log-btn${liveLogEnabled ? ' active' : ''}`}
          onClick={() => setLiveLogEnabled(!liveLogEnabled)}
          aria-label="Toggle live log"
        >
          <span className={`ws-dot ${wsStatus}${wsStatus === 'connected' && liveLogEnabled ? ' pulse-connected' : ''}`} />
          <span>Live log</span>
        </button>
      </div>
      <div className="top-bar-gradient-line" />
    </header>
  );
}
