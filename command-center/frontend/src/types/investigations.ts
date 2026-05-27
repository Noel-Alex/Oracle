export interface Investigation {
  id: string;
  name: string;
  question: string;
  status: 'initializing' | 'researching' | 'synthesizing' | 'complete' | 'failed' | 'cancelled';
  completion_pct: number | null;
  created_at: string;
  updated_at: string;
  duration_seconds: number | null;
  agent_count: number | null;
  tokens_consumed: number | null;
  cost_usd: number | null;
}

export interface Hypothesis {
  text: string;
  confidence: number;
  status: 'proposed' | 'testing' | 'supported' | 'refuted';
}

export interface Checkpoint {
  step_number: number;
  node_name: string;
  timestamp: string | null;
  summary: string;
}

export interface AgentEvent {
  agent_name: string;
  action: string;
  timestamp: string;
  detail: string | null;
}

export interface EvidenceItem {
  source: string;
  content_snippet: string;
  type: string;
}

export interface Contradiction {
  claim_a: string;
  claim_b: string;
  resolution_status: string;
  resolution_note: string | null;
}

export interface InvestigationDetailPayload {
  investigation: Investigation;
  hypotheses: Hypothesis[];
  checkpoints: Checkpoint[];
  evidence: EvidenceItem[];
  contradictions: Contradiction[];
  recent_events: AgentEvent[];
}

export type InvestigationDetail = InvestigationDetailPayload;

export interface ReplayState {
  active: boolean;
  currentCheckpointIndex: number;
  speed: number;  // 1x, 2x, 5x, 10x
  playing: boolean;
}
