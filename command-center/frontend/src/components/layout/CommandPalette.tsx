import { useState, useEffect, useRef, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { Search, Command, Monitor, Activity, Brain, GitGraph, Bot, Cpu, Gauge, Network, RefreshCw, Sun, Maximize2, TerminalSquare } from 'lucide-react';
import type { CommandDefinition } from '../../types/models';

const MAX_VISIBLE = 7;

function iconForId(id: string) {
  const map: Record<string, React.ReactNode> = {
    nav_system: <Monitor size={16} />,
    nav_ingestion: <Activity size={16} />,
    nav_investigations: <Brain size={16} />,
    nav_graph: <GitGraph size={16} />,
    nav_workers: <Bot size={16} />,
    nav_models: <Cpu size={16} />,
    nav_analytics: <Gauge size={16} />,
    nav_command: <Network size={16} />,
    refresh: <RefreshCw size={16} />,
    toggle_theme: <Sun size={16} />,
    fullscreen: <Maximize2 size={16} />,
    system_health: <TerminalSquare size={16} />,
  };
  return map[id] ?? <Command size={16} />;
}

const NAV_COMMANDS: CommandDefinition[] = [
  { id: 'nav_system', label: 'Go to System', description: 'System metrics dashboard', category: 'navigation', action: () => {}, shortcut: '1' },
  { id: 'nav_ingestion', label: 'Go to Ingestion', description: 'Data ingestion pipeline', category: 'navigation', action: () => {}, shortcut: '2' },
  { id: 'nav_investigations', label: 'Go to Investigations', description: 'Swarm investigation board', category: 'navigation', action: () => {}, shortcut: '3' },
  { id: 'nav_graph', label: 'Go to Knowledge Graph', description: 'Graph visualization', category: 'navigation', action: () => {}, shortcut: '4' },
  { id: 'nav_workers', label: 'Go to Workers', description: 'Worker fleet status', category: 'navigation', action: () => {}, shortcut: '5' },
  { id: 'nav_models', label: 'Go to Models', description: 'Model management', category: 'navigation', action: () => {}, shortcut: '6' },
  { id: 'nav_analytics', label: 'Go to Analytics', description: 'Performance analytics', category: 'navigation', action: () => {}, shortcut: '7' },
];

export function CommandPalette() {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [selectedIndex, setSelectedIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  function openPalette() {
    setQuery('');
    setSelectedIndex(0);
    setOpen(true);
  }

  // Build commands with actual actions
  const commands = useMemo(() => {
    const navMap: Record<string, string> = {
      nav_system: '/system',
      nav_ingestion: '/ingestion',
      nav_investigations: '/investigations',
      nav_graph: '/graph',
      nav_workers: '/workers',
      nav_models: '/models',
      nav_analytics: '/analytics',
      nav_command: '/command',
    };
    return NAV_COMMANDS.map(c => ({
      ...c,
      action: navMap[c.id] ? () => navigate(navMap[c.id]) : c.action,
    }));
  }, [navigate]);

  // Ctrl+K / Cmd+K to open
  useEffect(() => {
    function handler(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
        e.preventDefault();
        if (open) setOpen(false);
        else openPalette();
      }
      if (e.key === 'Escape') setOpen(false);
      // Number shortcuts when open
      if (open && e.key >= '1' && e.key <= '8') {
        e.preventDefault();
        const idx = parseInt(e.key) - 1;
        const filtered = getFiltered();
        if (idx < filtered.length) {
          filtered[idx].action();
          setOpen(false);
        }
      }
    }
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  });

  function getFiltered() {
    if (!query) return commands;
    const q = query.toLowerCase();
    return commands.filter(c =>
      c.label.toLowerCase().includes(q) ||
      (c.description && c.description.toLowerCase().includes(q)) ||
      c.id.toLowerCase().includes(q)
    );
  }

  const filtered = getFiltered();

  useEffect(() => {
    if (open) {
      setTimeout(() => inputRef.current?.focus(), 50);
    }
  }, [open]);

  function handleSelect(cmd: CommandDefinition) {
    cmd.action();
    setOpen(false);
    setQuery('');
  }

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setSelectedIndex(i => Math.min(i + 1, filtered.length - 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setSelectedIndex(i => Math.max(i - 1, 0));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (filtered[selectedIndex]) handleSelect(filtered[selectedIndex]);
    }
  }

  // Close on outside click
  useEffect(() => {
    function handler(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    if (open) document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [open]);

  if (!open) return null;

  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 9999, display: 'flex', alignItems: 'flex-start', justifyContent: 'center', paddingTop: '12vh' }}>
      <div style={{ position: 'absolute', inset: 0, background: 'rgba(0,0,0,0.6)', backdropFilter: 'blur(4px)' }} />
      <div
        ref={containerRef}
        style={{ position: 'relative', width: '560px', maxWidth: '90vw', background: 'var(--bg-elevated)', border: '1px solid var(--border)', borderRadius: 'var(--radius-lg)', boxShadow: '0 20px 60px rgba(0,0,0,0.5)', overflow: 'hidden' }}
        onKeyDown={handleKeyDown}
        role="dialog"
        aria-label="Command palette"
      >
        {/* Search input */}
        <div style={{ display: 'flex', alignItems: 'center', padding: 'var(--space-3) var(--space-4)', borderBottom: '1px solid var(--border)', gap: 'var(--space-3)' }}>
          <Search size={18} style={{ color: 'var(--text-muted)', flexShrink: 0 }} />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={e => { setQuery(e.target.value); setSelectedIndex(0); }}
            placeholder="Type a command or search..."
            style={{ flex: 1, background: 'none', border: 'none', outline: 'none', color: 'var(--text-primary)', fontSize: '0.9375rem', fontFamily: 'var(--mono)' }}
          />
          <kbd style={{ padding: '2px 6px', background: 'var(--bg-tertiary)', border: '1px solid var(--border)', borderRadius: '4px', fontSize: '0.6875rem', color: 'var(--text-muted)', fontFamily: 'var(--mono)' }}>ESC</kbd>
        </div>

        {/* Results */}
        <div style={{ maxHeight: `${MAX_VISIBLE * 44 + 16}px`, overflowY: 'auto', padding: 'var(--space-2)' }}>
          {filtered.length === 0 ? (
            <div style={{ padding: 'var(--space-6)', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.875rem' }}>
              No commands found
            </div>
          ) : (
            filtered.map((cmd, i) => {
              const isActive = i === selectedIndex;
              return (
                <button
                  key={cmd.id}
                  onClick={() => handleSelect(cmd)}
                  onMouseEnter={() => setSelectedIndex(i)}
                  style={{
                    display: 'flex', alignItems: 'center', gap: 'var(--space-3)',
                    width: '100%', padding: 'var(--space-3)',
                    background: isActive ? 'var(--accent-glow)' : 'transparent',
                    border: 'none', borderRadius: 'var(--radius-md)',
                    cursor: 'pointer', transition: 'background var(--transition-fast)',
                    color: isActive ? 'var(--accent)' : 'var(--text-primary)',
                    textAlign: 'left',
                  }}
                >
                  <span style={{ color: 'inherit', flexShrink: 0 }}>
                    {iconForId(cmd.id)}
                  </span>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ fontSize: '0.875rem', fontWeight: 500 }}>{cmd.label}</div>
                    {cmd.description && (
                      <div style={{ fontSize: '0.6875rem', color: 'var(--text-muted)', marginTop: '1px' }}>{cmd.description}</div>
                    )}
                  </div>
                  {cmd.shortcut && (
                    <kbd style={{ padding: '2px 6px', background: isActive ? 'var(--bg-elevated)' : 'var(--bg-tertiary)', border: '1px solid var(--border)', borderRadius: '4px', fontSize: '0.6875rem', color: 'var(--text-muted)', fontFamily: 'var(--mono)' }}>
                      {cmd.shortcut}
                    </kbd>
                  )}
                  {isActive && cmd.shortcut && (
                    <span style={{ fontSize: '0.6875rem', color: 'var(--text-muted)', fontFamily: 'var(--mono)' }}>↵</span>
                  )}
                </button>
              );
            })
          )}
        </div>

        {/* Footer */}
        <div style={{ padding: 'var(--space-2) var(--space-4)', borderTop: '1px solid var(--border)', display: 'flex', gap: 'var(--space-4)', fontSize: '0.625rem', color: 'var(--text-muted)' }}>
          <span><kbd style={{ ...kbdStyle }}>↑↓</kbd> Navigate</span>
          <span><kbd style={{ ...kbdStyle }}>↵</kbd> Select</span>
          <span><kbd style={{ ...kbdStyle }}>ESC</kbd> Close</span>
        </div>
      </div>
    </div>
  );
}

const kbdStyle = { padding: '1px 4px', background: 'var(--bg-tertiary)', border: '1px solid var(--border)', borderRadius: '3px', fontFamily: 'var(--mono)' };
