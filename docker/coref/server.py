#!/usr/bin/env python3
"""
fastcoref GPU Coreference Resolution Server
Serves REST API on port 8003 for pronoun/entity resolution.
Uses F-COREF (~500MB VRAM) via torch.inference_mode().
"""

import os
import gc
import re
import torch
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import List, Tuple
from fastcoref import FCoref

# ── Environment ──
MODEL_NAME = os.environ.get("COREF_MODEL", "biu-nlp/f-coref")
HOST = os.environ.get("COREF_HOST", "0.0.0.0")
PORT = int(os.environ.get("COREF_PORT", "8003"))
BATCH_SIZE = int(os.environ.get("COREF_BATCH_SIZE", "32"))

model = None


def _resolve_clusters(text: str, cluster_strings: List[List[str]]) -> str:
    """Replace pronouns with antecedents using cluster info from get_clusters()."""
    if not cluster_strings:
        return text

    resolved = text
    # Process clusters in reverse order to preserve offsets
    for cluster in cluster_strings:
        if len(cluster) < 2:
            continue
        antecedent = cluster[0]
        for mention in cluster[1:]:
            # Replace mention with antecedent (word-boundary aware)
            # Use regex to match whole word/phrase
            pattern = re.escape(mention)
            resolved = re.sub(r'\b' + pattern + r'\b', antecedent, resolved)

    return resolved


@asynccontextmanager
async def lifespan(app: FastAPI):
    global model

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"[coref] Loading F-COREF: {MODEL_NAME} (device={device})")

    model = FCoref(device=device)
    model.model.eval()

    if device == "cuda":
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        allocated = torch.cuda.memory_allocated() / 1024**2
        print(f"[coref] GPU memory after load: {allocated:.1f} MB")

    print("[coref] Ready")

    yield

    del model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global model

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"[coref] Loading F-COREF: {MODEL_NAME} (device={device})")

    model = FCoref(device=device)
    model.model.eval()

    if device == "cuda":
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        allocated = torch.cuda.memory_allocated() / 1024**2
        print(f"[coref] GPU memory after load: {allocated:.1f} MB")

    print("[coref] Ready")

    yield

    del model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


app = FastAPI(title="FastCoref Resolution Server", lifespan=lifespan)


class ResolveRequest(BaseModel):
    text: str


class BatchResolveRequest(BaseModel):
    texts: List[str]


class ResolveResponse(BaseModel):
    original: str
    resolved: str


class BatchResolveResponse(BaseModel):
    results: List[ResolveResponse]


@app.get("/health")
async def health():
    return {"status": "healthy", "model": MODEL_NAME}


@app.get("/model/info")
async def model_info():
    dev = str(next(model.model.parameters()).device) if model else "not_loaded"
    return {"model": MODEL_NAME, "device": dev}


@app.post("/resolve", response_model=ResolveResponse)
async def resolve(req: ResolveRequest):
    if not model:
        raise HTTPException(status_code=503, detail="Model not loaded")

    with torch.inference_mode():
        docs = model.predict([req.text])

    doc = docs[0]
    clusters = doc.get_clusters()
    resolved = _resolve_clusters(req.text, clusters)

    return ResolveResponse(original=req.text, resolved=resolved)


@app.post("/resolve_batch", response_model=BatchResolveResponse)
async def resolve_batch(req: BatchResolveRequest):
    if not model:
        raise HTTPException(status_code=503, detail="Model not loaded")

    texts = req.texts
    all_results = []

    for i in range(0, len(texts), BATCH_SIZE):
        batch = texts[i:i + BATCH_SIZE]
        with torch.inference_mode():
            docs = model.predict(batch)
        for orig, doc in zip(batch, docs):
            clusters = doc.get_clusters()
            resolved = _resolve_clusters(orig, clusters)
            all_results.append(ResolveResponse(original=orig, resolved=resolved))

    return BatchResolveResponse(results=all_results)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host=HOST, port=PORT)
