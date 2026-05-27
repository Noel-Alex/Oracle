#!/usr/bin/env python3
"""
GLiNER2 GPU Inference Server — memory-optimised (fp16)
Serves REST API on port 8001 for entity extraction.
Rewritten for minimal GPU footprint (~2 GB).
"""

import os
import time
import gc
import torch
from contextlib import asynccontextmanager
from fastapi import FastAPI
from pydantic import BaseModel
from typing import List, Optional
from gliner import GLiNER

# ── Environment ──
MODEL_NAME = os.environ.get("GLINER_MODEL", "urchade/gliner_multi-v2.1")
HOST = os.environ.get("GLINER_HOST", "0.0.0.0")
PORT = int(os.environ.get("GLINER_PORT", "8001"))

model = None
model_labels = None


# ── FastAPI app ──

@asynccontextmanager
async def lifespan(app: FastAPI):
    global model, model_labels

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"[GLiNER] Loading model: {MODEL_NAME} (device={device})")

    try:
        # Attempt fp16 loading via transformers AutoModel kwarg
        model = GLiNER.from_pretrained(MODEL_NAME, torch_dtype=torch.float16)
        print("[GLiNER] Model loaded in fp16")
    except Exception as exc:
        print(f"[GLiNER] fp16 load failed ({exc}), falling back to fp32 + .half()")
        model = GLiNER.from_pretrained(MODEL_NAME)
        model = model.half()  # convert in-place

    model = model.to(device)
    model.eval()

    if device == "cuda":
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        allocated = torch.cuda.memory_allocated() / 1024**2
        print(f"[GLiNER] GPU memory after load: {allocated:.1f} MB")

    # default label set
    model_labels = [
        "person", "organization", "location", "event", "date", "time",
        "money", "percent", "product", "work_of_art", "law", "language",
        "facility", "norp", "gpe",
    ]

    yield

    # shutdown
    del model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


app = FastAPI(title="GLiNER Entity Extraction Server", lifespan=lifespan)


# ── Pydantic models ──

class EntityRequest(BaseModel):
    text: str
    labels: Optional[List[str]] = None
    threshold: float = 0.5


class EntityResponse(BaseModel):
    text: str
    label: str
    start: int
    end: int
    score: float


class BatchEntityRequest(BaseModel):
    texts: List[str]
    labels: Optional[List[str]] = None
    threshold: float = 0.5


class BatchResult(BaseModel):
    entities: List[dict]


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
        "labels": model_labels or [],
    }


@app.post("/predict", response_model=List[EntityResponse])
async def predict(req: EntityRequest):
    results = model.predict_entities(req.text, req.labels or model_labels, threshold=req.threshold)
    return [
        EntityResponse(
            text=e["text"],
            label=e["label"].lower(),
            start=e["start"],
            end=e["end"],
            score=e["score"],
        )
        for e in results
    ]


@app.post("/predict_batch", response_model=dict)
async def predict_batch(req: BatchEntityRequest):
    labels = req.labels or model_labels
    
    # Use model.inference for high-throughput batching on GPU
    inference_results = model.inference(req.texts, labels, threshold=req.threshold, batch_size=256)
    
    batch_results = []
    for results in inference_results:
        batch_results.append(
            {
                "entities": [
                    {
                        "text": e["text"],
                        "label": e["label"].lower(),
                        "start": e["start"],
                        "end": e["end"],
                        "score": e["score"],
                    }
                    for e in results
                ]
            }
        )

    # Clean GPU cache after batch processing
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.empty_cache()

    return {"results": batch_results}


@app.post("/extract", response_model=dict)
async def extract(req: dict):
    """
    Handles both single-text and batch-text requests.
    Returns {"results": [{"entities": [...]}]} for compatibility
    with the benchmark and E2E test suites.
    """
    device = "cuda" if torch.cuda.is_available() else "cpu"
    labels = req.get("labels", model_labels)
    threshold = req.get("threshold", 0.5)

    if "texts" in req:
        # Batch mode using model.inference for parallel GPU execution
        texts = req["texts"]
        inference_results = model.inference(texts, labels, threshold=threshold, batch_size=256)
        
        batch_results = []
        for results in inference_results:
            batch_results.append({
                "entities": [
                    {"text": e["text"], "label": e["label"].lower(),
                     "start": e["start"], "end": e["end"],
                     "score": e["score"]}
                    for e in results
                ]
            })

        if device == "cuda":
            torch.cuda.synchronize()
            torch.cuda.empty_cache()

        return {"results": batch_results}
    else:
        # Single-text mode (E2E manual test)
        text = req.get("text", "")
        results = model.predict_entities(text, labels, threshold=threshold)
        return {
            "results": [{
                "entities": [
                    {"text": e["text"], "label": e["label"].lower(),
                     "start": e["start"], "end": e["end"],
                     "score": e["score"]}
                    for e in results
                ]
            }]
        }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host=HOST, port=PORT)
