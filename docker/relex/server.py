#!/usr/bin/env python3
"""
GLiNER-Relex Joint NER+RE GPU Inference Server
Serves REST API on port 8004 for entity extraction + relation classification.
Single forward pass: encodes text + labels → extracts entities → classifies relations.

Uses knowledgator/gliner-relex-large-v1.0 (530M params, ~3GB VRAM at fp16).
"""

import os
import gc
import torch
from contextlib import asynccontextmanager
from fastapi import FastAPI
from pydantic import BaseModel
from typing import List, Optional, Dict, Union
from gliner import GLiNER

# ── Environment ──
MODEL_NAME = os.environ.get("RELEX_MODEL", "knowledgator/gliner-relex-large-v1.0")
HOST = os.environ.get("RELEX_HOST", "0.0.0.0")
PORT = int(os.environ.get("RELEX_PORT", "8004"))
DEFAULT_THRESHOLD = float(os.environ.get("RELEX_THRESHOLD", "0.3"))
DEFAULT_REL_THRESHOLD = float(os.environ.get("RELEX_REL_THRESHOLD", "0.5"))

model = None
default_entity_labels = None
default_relation_labels = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global model, default_entity_labels, default_relation_labels

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"[Relex] Loading model: {MODEL_NAME} (device={device})")

    model = GLiNER.from_pretrained(MODEL_NAME)

    try:
        model = model.half().to(device)
        print("[Relex] Model loaded in fp16")
    except Exception as exc:
        print(f"[Relex] fp16 load failed ({exc}), trying fp32")
        model = model.to(device)

    model.eval()

    if device == "cuda":
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        allocated = torch.cuda.memory_allocated() / 1024**2
        print(f"[Relex] GPU memory after load: {allocated:.1f} MB")

    # Default labels for enrichment use case
    default_entity_labels = [
        "person", "organization", "location", "event", "date", "time",
        "money", "percent", "product", "work_of_art", "law", "language",
        "facility", "norp", "gpe",
    ]
    default_relation_labels = [
        "works for", "employed by", "founded by", "founded", "founder of",
        "CEO of", "CEO", "president of", "director of",
        "headquartered in", "located in", "based in",
        "acquired by", "acquired", "subsidiary of", "merged with",
        "invested in", "funded by",
        "partnered with", "collaborates with",
        "manufactures", "produces", "develops", "owns",
        "regulated by", "fined by", "sued by",
        "announced", "launched", "released",
        "part of", "member of",
        "competitor of", "rival of",
    ]

    print(f"[Relex] {len(default_entity_labels)} entity types, {len(default_relation_labels)} relation types")
    print("[Relex] Ready")

    yield

    del model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


app = FastAPI(title="GLiNER-Relex Relation Scoring Server", lifespan=lifespan)


# ── Pydantic models ──

class EntitySpan(BaseModel):
    text: str
    label: str
    start: int
    end: int


class RelationResult(BaseModel):
    head: EntitySpan
    tail: EntitySpan
    relation: str
    score: float


class EntityResult(BaseModel):
    text: str
    label: str
    start: int
    end: int
    score: float


class ScoreRequest(BaseModel):
    text: str
    entity_labels: Optional[List[str]] = None
    relation_labels: Optional[List[str]] = None
    threshold: Optional[float] = None
    relation_threshold: Optional[float] = None


class ScoreResponse(BaseModel):
    entities: List[EntityResult]
    relations: List[RelationResult]


class BatchScoreRequest(BaseModel):
    texts: List[str]
    entity_labels: Optional[List[str]] = None
    relation_labels: Optional[List[str]] = None
    threshold: Optional[float] = None
    relation_threshold: Optional[float] = None
    batch_size: Optional[int] = None


class BatchScoreResponse(BaseModel):
    results: List[ScoreResponse]


# ── Endpoints ──

@app.get("/health")
async def health():
    return {"status": "healthy", "model": MODEL_NAME}


@app.get("/model/info")
async def model_info():
    dev = str(next(model.parameters()).device) if model else "not_loaded"
    return {
        "model": MODEL_NAME,
        "device": dev,
        "entity_labels": default_entity_labels or [],
        "relation_labels": default_relation_labels or [],
    }


@app.post("/score_relations", response_model=ScoreResponse)
async def score_relations(req: ScoreRequest):
    """Joint NER+RE: extracts entities and relations from text in one forward pass."""
    entity_labels = req.entity_labels or default_entity_labels
    relation_labels = req.relation_labels or default_relation_labels
    threshold = req.threshold if req.threshold is not None else DEFAULT_THRESHOLD
    rel_threshold = req.relation_threshold if req.relation_threshold is not None else DEFAULT_REL_THRESHOLD

    entities, relations = model.inference(
        texts=[req.text],
        labels=entity_labels,
        relations=relation_labels,
        threshold=threshold,
        relation_threshold=rel_threshold,
        return_relations=True,
        flat_ner=True,
    )

    return ScoreResponse(
        entities=[
            EntityResult(
                text=e["text"], label=e["label"].lower(),
                start=e["start"], end=e["end"], score=e["score"],
            )
            for e in entities[0]
        ],
        relations=[
            RelationResult(
                head=EntitySpan(
                    text=r["head"]["text"], label=r["head"]["type"].lower(),
                    start=r["head"]["start"], end=r["head"]["end"],
                ),
                tail=EntitySpan(
                    text=r["tail"]["text"], label=r["tail"]["type"].lower(),
                    start=r["tail"]["start"], end=r["tail"]["end"],
                ),
                relation=r["relation"],
                score=r["score"],
            )
            for r in relations[0]
        ] if relations else [],
    )


@app.post("/score_batch", response_model=BatchScoreResponse)
async def score_batch(req: BatchScoreRequest):
    """Batch joint NER+RE for multiple texts."""
    entity_labels = req.entity_labels or default_entity_labels
    relation_labels = req.relation_labels or default_relation_labels
    threshold = req.threshold if req.threshold is not None else DEFAULT_THRESHOLD
    rel_threshold = req.relation_threshold if req.relation_threshold is not None else DEFAULT_REL_THRESHOLD
    batch_size = req.batch_size or int(os.environ.get("RELEX_BATCH_SIZE", "8"))

    all_entities, all_relations = model.inference(
        texts=req.texts,
        labels=entity_labels,
        relations=relation_labels,
        threshold=threshold,
        relation_threshold=rel_threshold,
        return_relations=True,
        flat_ner=True,
        batch_size=batch_size,
    )

    results = []
    for text_entities, text_relations in zip(all_entities, all_relations if all_relations else [[]] * len(all_entities)):
        results.append(ScoreResponse(
            entities=[
                EntityResult(
                    text=e["text"], label=e["label"].lower(),
                    start=e["start"], end=e["end"], score=e["score"],
                )
                for e in text_entities
            ],
            relations=[
                RelationResult(
                    head=EntitySpan(
                        text=r["head"]["text"], label=r["head"]["type"].lower(),
                        start=r["head"]["start"], end=r["head"]["end"],
                    ),
                    tail=EntitySpan(
                        text=r["tail"]["text"], label=r["tail"]["type"].lower(),
                        start=r["tail"]["start"], end=r["tail"]["end"],
                    ),
                    relation=r["relation"],
                    score=r["score"],
                )
                for r in text_relations
            ] if text_relations else [],
        ))

    return BatchScoreResponse(results=results)


@app.post("/relations_only", response_model=dict)
async def relations_only(req: dict):
    """
    Extract only relations (uses pre-extracted entity labels).
    Input: {"text": "...", "entity_labels": [...], "relation_labels": [...],
            "threshold": 0.3, "relation_threshold": 0.5}
    """
    entity_labels = req.get("entity_labels", default_entity_labels)
    relation_labels = req.get("relation_labels", default_relation_labels)
    threshold = req.get("threshold", DEFAULT_THRESHOLD)
    rel_threshold = req.get("relation_threshold", DEFAULT_REL_THRESHOLD)

    _, relations = model.inference(
        texts=[req["text"]],
        labels=entity_labels,
        relations=relation_labels,
        threshold=threshold,
        relation_threshold=rel_threshold,
        return_relations=True,
        flat_ner=True,
    )

    return {"relations": [
        {
            "head": {"text": r["head"]["text"], "type": r["head"]["type"].lower(),
                     "start": r["head"]["start"], "end": r["head"]["end"]},
            "tail": {"text": r["tail"]["text"], "type": r["tail"]["type"].lower(),
                     "start": r["tail"]["start"], "end": r["tail"]["end"]},
            "relation": r["relation"],
            "score": r["score"],
        }
        for r in relations[0]
    ] if relations else []}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host=HOST, port=PORT)
