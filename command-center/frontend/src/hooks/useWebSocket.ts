import { useEffect, useRef, useState } from 'react';

export type WSStatus = 'connecting' | 'connected' | 'disconnected';

interface UseWSSettings {
  url: string;
  reconnectInterval?: number;
  maxReconnectDelay?: number;
  onMessage?: (data: unknown) => void;
}

interface UseWSResult {
  status: WSStatus;
  lastMessage: unknown | null;
  messageCount: number;
}

export function useWebSocket({ url, reconnectInterval = 1000, maxReconnectDelay = 30000, onMessage }: UseWSSettings): UseWSResult {
  const wsRef = useRef<WebSocket | null>(null);
  const tRef = useRef<number | null>(null);
  const attRef = useRef(0);
  const shouldRef = useRef(true);
  const mountRef = useRef(true);

  const [status, setStatus] = useState<WSStatus>('connecting');
  const [lastMsg, setLastMsg] = useState<unknown | null>(null);
  const [msgCount, setMsgCount] = useState(0);

  useEffect(() => {
    function clearTimer() {
      if (tRef.current !== null) {
        clearTimeout(tRef.current);
        tRef.current = null;
      }
    }

    function closeConnection() {
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      clearTimer();
    }

    function connect() {
      if (!mountRef.current) return;
      clearTimer();
      try {
        const ws = new WebSocket(url);
        wsRef.current = ws;
        ws.onopen = () => {
          if (mountRef.current) {
            attRef.current = 0;
            setStatus('connected');
          }
        };
        ws.onmessage = (ev) => {
          if (!mountRef.current) return;
          setMsgCount(p => p + 1);
          try {
            const data = JSON.parse(ev.data);
            setLastMsg(data);
            onMessage?.(data);
          } catch {
            setLastMsg(ev.data);
            onMessage?.(ev.data);
          }
        };
        ws.onclose = () => {
          if (!mountRef.current) return;
          setStatus('disconnected');
          wsRef.current = null;
          if (shouldRef.current) {
            const delay = Math.min(reconnectInterval * Math.pow(2, attRef.current), maxReconnectDelay);
            attRef.current += 1;
            tRef.current = window.setTimeout(connect, delay);
          }
        };
        ws.onerror = () => {
          if (mountRef.current) setStatus('disconnected');
        };
      } catch {
        setStatus('disconnected');
      }
    }

    mountRef.current = true;
    shouldRef.current = true;
    connect();
    return () => {
      mountRef.current = false;
      shouldRef.current = false;
      closeConnection();
    };
  }, [url, reconnectInterval, maxReconnectDelay, onMessage]);

  return { status, lastMessage: lastMsg, messageCount: msgCount };
}
