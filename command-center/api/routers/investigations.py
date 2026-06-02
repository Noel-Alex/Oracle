"""Investigations REST router and WebSocket handler.

Queries the real PostgreSQL database for investigation state.
No demo or synthetic data — shows empty state when no investigations exist.
"""

import asyncio
import logging
import os

from fastapi import APIRouter, WebSocket, Request

router = APIRouter(prefix="/api/investigations", tags=["investigations"])
logger = logging.getLogger(__name__)

_LEDGER_DSN = os.getenv("ORACLE_LEDGER_DSN", "postgresql://oracle:oracle_pass_2026@localhost:15432/oracle")


async def _get_pool():
    """Lazily create a PostgreSQL connection pool for investigation queries."""
    try:
        import psycopg_pool
        pool = psycopg_pool.AsyncConnectionPool(
            conninfo=_LEDGER_DSN,
            min_size=1,
            max_size=3,
            kwargs={"autocommit": True},
        )
        await pool.open()
        return pool
    except Exception as e:
        logger.warning("investigations_db_unavailable: %s", e)
        return None


async def _query_investigations() -> list[dict]:
    """Query the investigations table for active/complete investigations."""
    pool = await _get_pool()
    if pool is None:
        return []

    try:
        import psycopg
        async with pool.connection() as conn:
            async with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
                await cur.execute("""
                    SELECT id, name, description, status, created_at, updated_at
                    FROM investigations
                    ORDER BY updated_at DESC
                    LIMIT 50
                """)
                rows = await cur.fetchall()
                results = []
                for r in rows:
                    results.append({
                        "id": str(r["id"]),
                        "name": r["name"] or "",
                        "question": r["description"] or "",
                        "status": r["status"] or "unknown",
                        "completion_pct": 0,
                        "created_at": r["created_at"].isoformat() if r["created_at"] else "",
                        "updated_at": r["updated_at"].isoformat() if r["updated_at"] else "",
                    })
                return results
    except Exception as e:
        logger.warning("investigations_query_failed: %s", e)
        return []


async def _query_investigation_detail(inv_id: str) -> dict | None:
    """Fetch a single investigation with its hypotheses."""
    pool = await _get_pool()
    if pool is None:
        return None

    try:
        import psycopg
        async with pool.connection() as conn:
            async with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
                await cur.execute(
                    "SELECT id, name, description, status, created_at, updated_at FROM investigations WHERE id = %s",
                    (inv_id,),
                )
                inv = await cur.fetchone()
                if not inv:
                    return None

                detail = {
                    "id": str(inv["id"]),
                    "name": inv["name"] or "",
                    "question": inv["description"] or "",
                    "status": inv["status"] or "unknown",
                    "completion_pct": 0,
                    "created_at": inv["created_at"].isoformat() if inv["created_at"] else "",
                    "updated_at": inv["updated_at"].isoformat() if inv["updated_at"] else "",
                }

                # Try to fetch hypotheses
                await cur.execute(
                    "SELECT text, confidence, status FROM hypotheses WHERE investigation_id = %s",
                    (inv_id,),
                )
                hyps = await cur.fetchall()
                detail["hypotheses"] = [
                    {
                        "text": h["text"] or "",
                        "confidence": float(h["confidence"]) if h["confidence"] else 0,
                        "status": h["status"] or "proposed",
                    }
                    for h in hyps
                ] if hyps else []

                return detail
    except Exception as e:
        logger.warning("investigation_detail_failed id=%s: %s", inv_id, e)
        return None


@router.get("/")
async def list_investigations() -> list[dict]:
    """Return all investigations from the database (empty list if none exist)."""
    return await _query_investigations()


@router.get("/{inv_id}")
async def get_investigation(inv_id: str) -> dict:
    """Return detail for a single investigation."""
    detail = await _query_investigation_detail(inv_id)
    if detail is None:
        return {"error": f"Investigation '{inv_id}' not found"}
    return {"investigation": detail}


@router.post("/{inv_id}/control")
async def control_investigation(inv_id: str, body: dict) -> dict:
    """Control action for an investigation (not implemented for real DB yet)."""
    action = body.get("action", "unknown")
    return {"action": action, "detail": f"Investigation control not yet implemented for id={inv_id}"}


async def ws_investigations_handler(websocket: WebSocket):
    """WebSocket streaming investigation state."""
    await websocket.accept()
    try:
        while True:
            investigations = await _query_investigations()
            await websocket.send_json({
                "type": "investigations_update",
                "investigations": investigations,
            })
            await asyncio.sleep(5)
    except Exception:
        pass
    finally:
        try:
            await websocket.close()
        except Exception:
            pass
