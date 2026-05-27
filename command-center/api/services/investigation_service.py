"""Investigation service — queries PostgreSQL for investigation state and checkpoints."""
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class InvestigationRecord:
    id: str
    name: str
    question: str
    status: str
    completion_pct: float | None = None
    created_at: str | None = None
    updated_at: str | None = None
    duration_seconds: int | None = None
    agent_count: int | None = None
    tokens_consumed: int | None = None
    cost_usd: float | None = None


@dataclass
class HypothesisRecord:
    id: str
    investigation_id: str
    text: str
    confidence: float
    status: str
    created_at: str | None = None
    updated_at: str | None = None
    evidence_count: int | None = None
    supporting_ids: list[str] = field(default_factory=list)
    attacking_ids: list[str] = field(default_factory=list)


@dataclass
class CheckpointRecord:
    id: str
    investigation_id: str
    step_number: int
    node_name: str
    timestamp: str | None = None
    summary: str = ""
    state_delta: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentEventRecord:
    id: str
    investigation_id: str
    agent_name: str
    action: str
    timestamp: str | None = None
    detail: str | None = None


class InvestigationService:
    def __init__(self, db_dsn: str | None = None):
        self._db_dsn = db_dsn

    async def list_investigations(self) -> list[InvestigationRecord]:
        try:
            return await self._query_investigations()
        except Exception:
            logger.warning("Falling back to mock investigations", exc_info=True)
            return self._mock_investigations()

    async def get_investigation_detail(self, inv_id: str) -> dict[str, Any] | None:
        try:
            return await self._query_detail(inv_id)
        except Exception:
            logger.warning("Falling back to mock detail for %s", inv_id, exc_info=True)
            return self._mock_detail(inv_id)

    async def get_checkpoints(self, inv_id: str) -> list[CheckpointRecord]:
        try:
            return await self._query_checkpoints(inv_id)
        except Exception:
            return self._mock_checkpoints(inv_id)

    async def get_agent_events(self, inv_id: str | None = None) -> list[AgentEventRecord]:
        return self._mock_agent_events(inv_id or "inv-001")

    async def _get_conn(self):
        if not self._db_dsn:
            raise ConnectionError("No DSN configured")
        import asyncpg
        return await asyncpg.connect(dsn=self._db_dsn)

    async def _query_investigations(self) -> list[InvestigationRecord]:
        conn = await self._get_conn()
        rows = await conn.fetch("SELECT * FROM investigations ORDER BY created_at DESC")
        await conn.close()
        return [InvestigationRecord(**{k: v.isoformat() if isinstance(v, datetime) else v for k, v in dict(r).items()}) for r in rows]

    async def _query_detail(self, inv_id: str) -> dict[str, Any] | None:
        conn = await self._get_conn()
        inv_row = await conn.fetchrow("SELECT * FROM investigations WHERE id = $1", inv_id)
        if not inv_row:
            await conn.close()
            return None
        hyps = await conn.fetch("SELECT * FROM hypotheses WHERE investigation_id = $1", inv_id)
        await conn.close()
        inv_dict = {k: v.isoformat() if isinstance(v, datetime) else v for k, v in dict(inv_row).items()}
        return {
            "investigation": InvestigationRecord(**inv_dict),
            "hypotheses": [HypothesisRecord(**{k: v.isoformat() if isinstance(v, datetime) else v for k, v in dict(h).items()}) for h in hyps],
            "checkpoints": await self._query_checkpoints(inv_id),
        }

    async def _query_checkpoints(self, inv_id: str) -> list[CheckpointRecord]:
        conn = await self._get_conn()
        rows = await conn.fetch("SELECT * FROM langgraph_checkpoints WHERE thread_id = $1 ORDER BY checkpoint_id", inv_id)
        await conn.close()
        out = []
        for i, r in enumerate(rows, 1):
            meta = dict(r.get("metadata", {})) or {}
            out.append(CheckpointRecord(
                id=r["checkpoint_id"], investigation_id=r["thread_id"],
                step_number=i, node_name=meta.get("step", "unknown"),
                timestamp=meta.get("timestamp"), summary=meta.get("summary", ""),
            ))
        return out

    @staticmethod
    def _mock_investigations() -> list[InvestigationRecord]:
        now = datetime.utcnow().isoformat()
        return [
            InvestigationRecord(id="inv-001", name="Climate Impact on Agriculture",
                question="How will changing precipitation patterns affect crop yields in sub-Saharan Africa by 2050?",
                status="researching", completion_pct=42.3, created_at="2025-06-12T08:00:00",
                updated_at=now, duration_seconds=14520, agent_count=3, tokens_consumed=125_000, cost_usd=0.87),
            InvestigationRecord(id="inv-002", name="LLM Safety Benchmarks Survey",
                question="Which evaluation frameworks most reliably detect hallucination in medical advice models?",
                status="synthesizing", completion_pct=78.1, created_at="2025-06-11T14:30:00",
                updated_at=now, duration_seconds=28_800, agent_count=2, tokens_consumed=310_000, cost_usd=2.15),
            InvestigationRecord(id="inv-003", name="Supply Chain Disruption Analysis",
                question="What were the root causes of the 2024 semiconductor shortage?",
                status="complete", completion_pct=100.0, created_at="2025-06-10T09:00:00",
                updated_at=now, duration_seconds=43_200, agent_count=4, tokens_consumed=520_000, cost_usd=3.60),
            InvestigationRecord(id="inv-004", name="Urban Heat Island Mitigation",
                question="Which green infrastructure interventions reduce urban heat most cost-effectively?",
                status="initializing", completion_pct=5.0, created_at="2025-06-13T06:15:00",
                updated_at=now, duration_seconds=1200, agent_count=1, tokens_consumed=8_000, cost_usd=0.05),
            InvestigationRecord(id="inv-005", name="Antibiotic Resistance Gene Flow",
                question="What are the primary transmission pathways of AMR genes from agricultural environments to clinical settings?",
                status="failed", completion_pct=23.5, created_at="2025-06-09T11:00:00",
                updated_at=now, duration_seconds=7200, agent_count=2, tokens_consumed=95_000, cost_usd=0.65),
        ]

    @staticmethod
    def _mock_detail(inv_id: str) -> dict[str, Any] | None:
        mocks = {i.id: i for i in InvestigationService._mock_investigations()}
        inv = mocks.get(inv_id)
        if not inv:
            return None
        hypothesis_map: dict[str, list[HypothesisRecord]] = {
            "inv-001": [
                HypothesisRecord(id="h-001", investigation_id="inv-001", text="Drought frequency will increase by 40% in the Sahel region",
                    confidence=0.72, status="testing", evidence_count=7, created_at="2025-06-12T09:00:00"),
                HypothesisRecord(id="h-002", investigation_id="inv-001", text="Maize yields will decline 15-25% without irrigation investment",
                    confidence=0.85, status="supported", evidence_count=12, created_at="2025-06-12T09:15:00"),
                HypothesisRecord(id="h-003", investigation_id="inv-001", text="Smallholder farmers will fully adopt drought-resistant varieties by 2035",
                    confidence=0.31, status="refuted", evidence_count=4, created_at="2025-06-12T10:00:00"),
                HypothesisRecord(id="h-004", investigation_id="inv-001", text="Micro-irrigation subsidies yield 3x ROI over 10 years",
                    confidence=0.55, status="proposed", evidence_count=2, created_at="2025-06-12T11:00:00"),
            ],
            "inv-002": [
                HypothesisRecord(id="h-005", investigation_id="inv-002", text="TruthfulQA is the most discriminating benchmark for medical hallucination",
                    confidence=0.68, status="testing", evidence_count=9),
                HypothesisRecord(id="h-006", investigation_id="inv-002", text="No single benchmark captures all failure modes",
                    confidence=0.91, status="supported", evidence_count=15),
            ],
        }
        hypotheses = hypothesis_map.get(inv_id, [])
        return {
            "investigation": inv,
            "hypotheses": hypotheses,
            "checkpoints": InvestigationService._mock_checkpoints(inv_id),
            "agent_events": InvestigationService._mock_agent_events(inv_id),
        }

    @staticmethod
    def _mock_checkpoints(inv_id: str) -> list[CheckpointRecord]:
        now = datetime.utcnow().isoformat()
        return [
            CheckpointRecord(id="cp-001", investigation_id=inv_id, step_number=1, node_name="generate_plan", timestamp=now,
                summary="Generated investigation plan with 4 research sub-questions"),
            CheckpointRecord(id="cp-002", investigation_id=inv_id, step_number=2, node_name="dispatch_researchers", timestamp=now,
                summary="Dispatched 3 specialist researcher agents"),
            CheckpointRecord(id="cp-003", investigation_id=inv_id, step_number=3, node_name="collect_evidence", timestamp=now,
                summary="Collected 47 evidence items from corpus search"),
            CheckpointRecord(id="cp-004", investigation_id=inv_id, step_number=4, node_name="propose_hypotheses", timestamp=now,
                summary="Proposed 4 hypotheses with confidence scores"),
            CheckpointRecord(id="cp-005", investigation_id=inv_id, step_number=5, node_name="evaluate_hypotheses", timestamp=now,
                summary="Evaluated hypotheses — 1 supported, 1 refuted, 2 in progress"),
        ]

    @staticmethod
    def _mock_agent_events(inv_id: str) -> list[AgentEventRecord]:
        now = datetime.utcnow().isoformat()
        return [
            AgentEventRecord(id="ev-001", investigation_id=inv_id, agent_name="researcher-alpha", action="search",
                timestamp=now, detail="Searched vector store: drought + Sahel + precipitation"),
            AgentEventRecord(id="ev-002", investigation_id=inv_id, agent_name="analyst-beta", action="hypothesis_proposed",
                timestamp=now, detail="Proposed: Micro-irrigation subsidies yield 3x ROI"),
            AgentEventRecord(id="ev-003", investigation_id=inv_id, agent_name="verifier-gamma", action="evidence_evaluated",
                timestamp=now, detail="Evaluated h-002 confidence from 0.72 → 0.85"),
            AgentEventRecord(id="ev-004", investigation_id=inv_id, agent_name="researcher-alpha", action="heartbeat",
                timestamp=now, detail="Processed 142 documents"),
            AgentEventRecord(id="ev-005", investigation_id=inv_id, agent_name="analyst-beta", action="contradiction_found",
                timestamp=now, detail="Conflicting evidence on smallholder adoption rates"),
        ]
