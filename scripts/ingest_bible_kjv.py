#!/usr/bin/env python3
"""
Standalone Bible KJV ingestion — full pipeline to FalkorDB.

Downloads the KJV Bible, parses it, chunks it, extracts entities,
and writes the knowledge graph to FalkorDB.

Records every stage to the IngestionLedger so the file appears
automatically in the command center IngestionPage.

Usage:
    python scripts/ingest_bible_kjv.py [--force-download]
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

# Ensure oracle package is importable
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger("ingest_bible")

BIBLE_URL = "https://www.gutenberg.org/cache/epub/10/pg10.txt"
BIBLE_PATH = _PROJECT_ROOT / "data" / "bible_kjv.txt"

LEDGER_DSN = os.getenv("ORACLE_LEDGER_DSN", "postgresql://oracle:oracle_pass_2026@localhost:15432/oracle")


async def download_bible(force: bool = False) -> Path:
    """Download KJV Bible if not present."""
    BIBLE_PATH.parent.mkdir(parents=True, exist_ok=True)
    if BIBLE_PATH.exists() and not force:
        logger.info("Bible already at %s (%d bytes)", BIBLE_PATH, BIBLE_PATH.stat().st_size)
        return BIBLE_PATH

    logger.info("Downloading Bible KJV from %s ...", BIBLE_URL)
    import httpx
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.get(BIBLE_URL, follow_redirects=True)
        resp.raise_for_status()
        BIBLE_PATH.write_text(resp.text, encoding="utf-8")
    logger.info("Downloaded: %d bytes → %s", len(resp.text), BIBLE_PATH)
    return BIBLE_PATH


async def parse_document(file_path: str) -> dict:
    """Parse the Bible into structured content."""
    from oracle.ingestion.parser import DocumentParser
    parser = DocumentParser()
    parsed = await parser.parse(file_path)
    return {
        "file_path": file_path,
        "success": parsed.success,
        "content_length": len(parsed.content),
        "content": parsed.content,
        "pages": len(parsed.pages) if parsed.pages else 0,
        "tables": len(parsed.tables) if parsed.tables else 0,
        "error": parsed.error if not parsed.success else None,
    }


def chunk_text(text: str, chunk_size: int = 2000, overlap: int = 200) -> List[Dict[str, Any]]:
    """Chunk Bible text into overlapping segments, respecting verse boundaries."""
    chunks = []
    paragraphs = text.split("\n\n")

    current = ""
    seq = 0
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        if len(current) + len(para) > chunk_size and current:
            chunk_id = hashlib.sha256(current.encode()).hexdigest()[:16]
            chunks.append({
                "chunk_id": chunk_id,
                "text": current.strip(),
                "sequence": seq,
            })
            seq += 1
            current = para[-overlap:] + "\n\n" + para if overlap else para
        else:
            current += ("\n\n" if current else "") + para

    if current.strip():
        chunk_id = hashlib.sha256(current.encode()).hexdigest()[:16]
        chunks.append({
            "chunk_id": chunk_id,
            "text": current.strip(),
            "sequence": seq,
        })
    return chunks


async def extract_entities(chunks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Extract named entities from chunks using simple regex-based extraction."""
    import re

    all_entities = []
    # Bible-specific entity patterns
    patterns = {
        "Person": re.compile(
            r"\b(Jesus|Christ|Moses|David|Abraham|Isaac|Jacob|Joseph|Solomon|"
            r"Paul|Peter|John|Matthew|Mark|Luke|Mary|Sarah|Rebecca|Rachel|"
            r"Aaron|Joshua|Samuel|Saul|Daniel|Elijah|Elisha|Isaiah|Jeremiah|"
            r"Ezekiel|Noah|Adam|Eve|Cain|Abel|Judas|Pharaoh|Nebuchadnezzar|"
            r"Gabriel|Michael)\b"
        ),
        "Location": re.compile(
            r"\b(Jerusalem|Israel|Egypt|Babylon|Galilee|Nazareth|Bethlehem|"
            r"Jordan|Canaan|Zion|Sodom|Gomorrah|Jericho|Damascus|"
            r"Mount Sinai|Gethsemane|Golgotha|Rome|Antioch|Ephesus|Corinth|"
            r"Nineveh|Persia|Assyria|Edom|Moab|Philistia)\b"
        ),
        "Concept": re.compile(
            r"\b(salvation|redemption|covenant|righteousness|faith|grace|mercy|"
            r"judgment|prophecy|resurrection|kingdom|atonement|holiness|wisdom|"
            r"law|commandment|blessing|curse|sacrifice|worship|glory|"
            r"sabbath|passover|tabernacle|temple|ark|exodus|exile|"
            r"baptism|communion|Pentecost|creation|paradise|"
            r"sin|repentance|forgiveness|justification|sanctification)\b"
        ),
    }

    for chunk in chunks:
        text = chunk["text"]
        chunk_id = chunk["chunk_id"]
        for entity_type, pattern in patterns.items():
            seen = set()
            for match in pattern.finditer(text):
                name = match.group(1)
                key = (name, entity_type, chunk_id)
                if key not in seen:
                    seen.add(key)
                    all_entities.append({
                        "name": name,
                        "type": entity_type,
                        "entity_type": entity_type,
                        "chunk_id": chunk_id,
                        "confidence": 0.9,
                        "start_position": match.start(),
                        "end_position": match.end(),
                    })

    logger.info("Extracted %d entities from %d chunks", len(all_entities), len(chunks))
    return all_entities


async def write_to_falkordb(file_path: str, chunks: List[Dict], entities: List[Dict]) -> dict:
    """Write document graph to FalkorDB."""
    from oracle.knowledge_graph.adapter import FalkorDBAdapter
    from oracle.knowledge_graph import write_graph

    falkor_host = os.getenv("FALKORDB_HOST", "localhost")
    falkor_port = int(os.getenv("FALKORDB_PORT", "17379"))
    falkor_password = os.getenv("FALKORDB_PASSWORD", "")
    falkor_graph = os.getenv("FALKORDB_GRAPH_NAME", "oracle")

    adapter = FalkorDBAdapter(
        host=falkor_host,
        port=falkor_port,
        password=falkor_password,
        graph_name=falkor_graph,
    )
    await adapter.connect()
    logger.info("Connected to FalkorDB at %s:%s/%s", falkor_host, falkor_port, falkor_graph)

    try:
        result = await write_graph(
            driver=adapter,
            file_path=file_path,
            document_meta={
                "title": "The Holy Bible (King James Version)",
                "file_type": "txt",
                "file_size": Path(file_path).stat().st_size,
            },
            chunks=chunks,
            entities=entities,
            provenance={
                "ingested_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "pipeline_version": "0.1.0",
            },
        )
        logger.info(
            "Graph written: %d nodes created, %d relationships",
            result.nodes_created + result.nodes_matched,
            result.relationships_created + result.relationships_matched,
        )
        return result.to_dict()
    finally:
        await adapter.close()


async def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--force-download", action="store_true")
    parser.add_argument("--chunk-size", type=int, default=2000)
    parser.add_argument("--limit-chunks", type=int, default=0,
                        help="Limit chunks for faster testing (0=all)")
    parser.add_argument("--skip-ledger", action="store_true",
                        help="Skip PostgreSQL ledger recording")
    args = parser.parse_args()

    # ── Ledger ─────────────────────────────────────────────────────
    from oracle.ingestion.ledger import IngestionLedger

    ledger = IngestionLedger(dsn=LEDGER_DSN)
    await ledger.initialize()
    logger.info("Ledger connected to PostgreSQL")

    try:
        # 1. Download
        bible_path = await download_bible(force=args.force_download)
        t0 = time.monotonic()

        # Compute file hash + size for ledger idempotency
        file_bytes = bible_path.read_bytes()
        file_hash = hashlib.sha256(file_bytes).hexdigest()
        file_size = len(file_bytes)
        file_path_str = str(bible_path)

        # Register in ledger (idempotent)
        if not args.skip_ledger:
            entry = await ledger.upsert_file(
                file_path=file_path_str,
                file_hash=file_hash,
                file_size=file_size,
                file_type="txt",
                source="bible_kjv_script",
            )
            logger.info("Ledger entry: %s (status=%s)", entry.id, entry.status)
        else:
            logger.info("Skipping ledger recording (--skip-ledger)")

        # 2. Parse
        logger.info("Parsing Bible...")
        if not args.skip_ledger:
            await ledger.set_stage_status(file_path_str, "parse", "running")
        parsed = await parse_document(file_path_str)
        logger.info("Parsed: %d characters, success=%s", parsed["content_length"], parsed["success"])
        if not args.skip_ledger:
            await ledger.set_stage_status(
                file_path_str, "parse", "complete",
                chunks_count=parsed.get("pages", 0),
            )

        # 3. Chunk
        logger.info("Chunking (size=%d)...", args.chunk_size)
        if not args.skip_ledger:
            await ledger.set_stage_status(file_path_str, "chunk", "running")
        chunks = chunk_text(parsed["content"], chunk_size=args.chunk_size)
        if args.limit_chunks > 0:
            chunks = chunks[:args.limit_chunks]
        logger.info("Chunked: %d chunks", len(chunks))
        if not args.skip_ledger:
            await ledger.set_stage_status(
                file_path_str, "chunk", "complete",
                chunks_count=len(chunks),
            )

        # 4. Extract entities
        logger.info("Extracting entities...")
        if not args.skip_ledger:
            await ledger.set_stage_status(file_path_str, "extract", "running")
        entities = await extract_entities(chunks)
        if not args.skip_ledger:
            await ledger.set_stage_status(
                file_path_str, "extract", "complete",
                chunks_count=len(entities),
            )

        # 5. Write to FalkorDB (graph stage)
        logger.info("Writing graph to FalkorDB...")
        if not args.skip_ledger:
            await ledger.set_stage_status(file_path_str, "graph", "running")
        result = await write_to_falkordb(file_path_str, chunks, entities)
        if not args.skip_ledger:
            await ledger.set_stage_status(
                file_path_str, "graph", "complete",
                metadata={
                    "nodes": result.get("nodes_created", 0) + result.get("nodes_matched", 0),
                    "edges": result.get("relationships_created", 0) + result.get("relationships_matched", 0),
                },
            )
            # Mark stages this script doesn't use as skipped
            await ledger.set_stage_status(file_path_str, "embed", "skipped")
            await ledger.set_stage_status(file_path_str, "qdrant", "skipped")

        elapsed = time.monotonic() - t0
        logger.info("✓ Ingestion complete in %.1fs", elapsed)
        logger.info("  Documents: 1")
        logger.info("  Chunks: %d", len(chunks))
        logger.info("  Entities: %d", len(entities))
        logger.info("  Graph result: %s", result)

    finally:
        await ledger.close()


if __name__ == "__main__":
    asyncio.run(main())
