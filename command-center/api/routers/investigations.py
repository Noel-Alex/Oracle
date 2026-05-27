"""Investigations REST router and WebSocket handler."""

import asyncio
import random
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket

router = APIRouter(prefix="/api/investigations", tags=["investigations"])

_ACTIVE_INVS: list[dict] = []


def _demo_investigations() -> list[dict]:
    return [
        {
            "id": "inv-001",
            "name": "Quantum ML Architecture Review",
            "question": "What is the best quantum-classical hybrid architecture for financial forecasting?",
            "status": "researching",
            "completion_pct": 67,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "duration_seconds": 18943,
            "agent_count": 4,
            "tokens_consumed": 2849231,
            "cost_usd": 1.47,
        },
        {
            "id": "inv-002",
            "name": "Neo4j Performance Benchmark",
            "question": "How does Neo4j perform under multi-tenancy workloads with 10M+ nodes?",
            "status": "complete",
            "completion_pct": 100,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "duration_seconds": 45200,
            "agent_count": 3,
            "tokens_consumed": 1420392,
            "cost_usd": 0.73,
        },
        {
            "id": "inv-003",
            "name": "CUDA Memory Optimisation",
            "question": "Can we reduce VRAM usage by 30% through kernel fusion and dynamic batching?",
            "status": "initializing",
            "completion_pct": 12,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "duration_seconds": 3842,
            "agent_count": 2,
            "tokens_consumed": 45123,
            "cost_usd": 0.12,
        },
    ]


def _demo_detail(inv_id: str) -> dict:
    inv = next((i for i in _demo_investigations() if i["id"] == inv_id), _demo_investigations()[0])
    return {
        "investigation": inv,
        "hypotheses": [
            {"text": "Hybrid QNN-Transformer outperforms pure classical models on volatile markets", "confidence": 0.83, "status": "testing"},
            {"text": "Kernel fusion reduces VRAM overhead by ~30% but increases compilation time", "confidence": 0.71, "status": "proposed"},
            {"text": "Multi-tenancy sharding scales linearly up to 10M nodes with proper indexing", "confidence": 0.95, "status": "supported"},
            {"text": "Dynamic batching improves throughput by 18% at the cost of latency variability", "confidence": 0.62, "status": "refuted"},
        ],
        "checkpoints": [
            {"step_number": 1, "node_name": "literature_review", "timestamp": datetime.now(timezone.utc).isoformat(), "summary": "Reviewed 47 papers on QML applications"},
            {"step_number": 2, "node_name": "data_ingestion", "timestamp": datetime.now(timezone.utc).isoformat(), "summary": "Ingested 3 datasets for benchmarking"},
            {"step_number": 3, "node_name": "model_design", "timestamp": datetime.now(timezone.utc).isoformat(), "summary": "Designed hybrid QNN-Transformer architecture"},
            {"step_number": 4, "node_name": "training", "timestamp": datetime.now(timezone.utc).isoformat(), "summary": "Training phase: 67% complete, loss 0.0021"},
        ],
        "evidence": [
            {"source": "arXiv:2109.04205", "content_snippet": "We demonstrate that hybrid QNN models achieve...", "type": "paper"},
            {"source": "internal-bench-2025-Q3", "content_snippet": "Neo4j Enterprise 5.x shows linear scaling...", "type": "benchmark"},
        ],
        "contradictions": [
            {"claim_a": "QNN models outperform classical on all financial datasets", "claim_b": "Classical Transformer models outperform QNN on liquid markets", "resolution_status": "in_progress", "resolution_note": "Awaiting larger dataset validation"},
        ],
        "recent_events": [
            {"agent_name": "research-agent", "action": "proposed_hypothesis", "timestamp": datetime.now(timezone.utc).isoformat(), "detail": "Confidence: 0.83"},
            {"agent_name": "benchmark-agent", "action": "ingested_data", "timestamp": datetime.now(timezone.utc).isoformat(), "detail": "3 datasets, 1.2M rows"},
            {"agent_name": "synthesis-agent", "action": "completed_checkpoint", "timestamp": datetime.now(timezone.utc).isoformat(), "detail": "Checkpoint 4 of 6"},
        ],
    }


@router.get("/")
async def list_investigations() -> list[dict]:
    if not _ACTIVE_INVS:
        _ACTIVE_INVS.extend(_demo_investigations())
    return _ACTIVE_INVS


@router.get("/{inv_id}")
async def get_investigation(inv_id: str) -> dict:
    return _demo_detail(inv_id)


@router.post("/{inv_id}/control")
async def control_investigation(inv_id: str, body: dict) -> dict:
    action = body.get("action", "unknown")
    for inv in _ACTIVE_INVS:
        if inv["id"] == inv_id:
            if action == "pause":
                inv["status"] = "paused"
            elif action == "resume":
                inv["status"] = "researching"
            elif action == "cancel":
                inv["status"] = "cancelled"
            break
    return {"action": action, "detail": f"Applied {action} to investigation {inv_id}"}


async def ws_investigations_handler(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            await websocket.send_json({
                "type": "investigations_update",
                "investigations": _demo_investigations(),
            })
            await asyncio.sleep(5)
    except Exception:
        pass
