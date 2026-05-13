"""
GLiNER2 GPU Inference Server for ORACLE pipeline.
Serves REST API on port 8001 for entity extraction.
"""

import time
import torch
from contextlib import asynccontextmanager
from fastapi import FastAPI
from pydantic import BaseModel
from typing import List, Optional
from gliner import GLiNER

import os

MODEL_NAME = os.environ.get("GLINER_MODEL", "urchade/gliner_multi-v2.1")
HOST = os.environ.get("GLINER_HOST", "0.0.0.0")
PORT = int(os.environ.get("GLINER_PORT", "8001"))

model = None
model_labels = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global model
    print(f"Loading GLiNER model: {MODEL_NAME}")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Using device: {device}")
    model = GLiNER.from_pretrained(MODEL_NAME)
    model = model.to(device)
    model.eval()
    print(f"Model loaded on {device}, ready")
    yield


app = FastAPI(title="GLiNER Entity Extraction Server", lifespan=lifespan)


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


class BatchEntityResponse(BaseModel):
    results: List[List[EntityResponse]]


@app.get("/health")
async def health():
    return {"status": "healthy", "model": MODEL_NAME}


@app.get("/model/info")
async def model_info():
    return {
        "model": MODEL_NAME,
        "device": str(next(model.parameters()).device) if model else "not_loaded",
        "labels": model_labels or [],
    }


@app.post("/predict", response_model=List[EntityResponse])
async def predict(req: EntityRequest):
    labels = req.labels or [
        "person", "organization", "location", "event", "date",
        "time", "money", "percent", "product", "work_of_art",
        "law", "language", "cardinal", "ordinal", "quantity",
        "facility", "norp", "gpe",
    ]
    results = model.predict_entities(req.text, labels, threshold=req.threshold)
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


@app.post("/predict_batch", response_model=BatchEntityResponse)
async def predict_batch(req: BatchEntityRequest):
    labels = req.labels or [
        "person", "organization", "location", "event", "date",
        "time", "money", "percent", "product", "work_of_art",
        "law", "language", "cardinal", "ordinal", "quantity",
        "facility", "norp", "gpe",
    ]
    batch_results = []
    for text in req.texts:
        results = model.predict_entities(text, labels, threshold=req.threshold)
        batch_results.append(
            [
                EntityResponse(
                    text=e["text"],
                    label=e["label"].lower(),
                    start=e["start"],
                    end=e["end"],
                    score=e["score"],
                )
                for e in results
            ]
        )
    return BatchEntityResponse(results=batch_results)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host=HOST, port=PORT)
