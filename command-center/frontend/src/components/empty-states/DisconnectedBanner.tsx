import { WifiOff } from 'lucide-react';

export function DisconnectedBanner({ msg = 'WebSocket connection lost', reason }: { msg?: string; reason?: string }) {
  return (
    <div className="disconnected-banner">
      <WifiOff size={16} />
      <span>{msg}</span>
      <span>Reconnecting...</span>
      {reason && <span className="disconnected-banner-reason">{reason}</span>}
    </div>
  );
}
