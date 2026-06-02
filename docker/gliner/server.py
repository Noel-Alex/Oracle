#!/usr/bin/env python3
"""
GLiNER GPU Inference Server — joint-encoder (fp16)
Serves REST API on port 8001 for entity extraction.

Uses the unified model.inference() API compatible with both joint-encoder
(urchade/gliner_multi-v2.1) and bi-encoder models.
"""

import os
import gc
import torch
from contextlib import asynccontextmanager
from fastapi import FastAPI
from typing import List, Optional

# ── Environment ──
MODEL_NAME = os.environ.get("GLINER_MODEL", "urchade/gliner_multi-v2.1")
HOST = os.environ.get("GLINER_HOST", "0.0.0.0")
PORT = int(os.environ.get("GLINER_PORT", "8001"))
MAX_LEN = int(os.environ.get("GLINER_MAX_LEN", "384"))
INTERNAL_BATCH = int(os.environ.get("GLINER_INTERNAL_BATCH", "64"))
THRESHOLD = float(os.environ.get("GLINER_THRESHOLD", "0.5"))

model = None
model_labels = None


def _is_noise_span(text: str) -> bool:
    """Filter single punctuation chars, whitespace, and single-letter spans."""
    stripped = text.strip()
    if not stripped:
        return True
    if len(stripped) <= 1 and not stripped.isalnum():
        return True
    if len(stripped) == 1 and stripped.isalpha():
        return True
    if all(not c.isalnum() for c in stripped):
        return True
    return False


# ── FastAPI app ──

@asynccontextmanager
async def lifespan(app: FastAPI):
    global model, model_labels

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"[GLiNER] Loading model: {MODEL_NAME} (device={device})")

    # Try Flash Attention 2 for faster long-context processing
    try:
        from gliner import GLiNER
        model = GLiNER.from_pretrained(
            MODEL_NAME,
            _attn_implementation="flash_attention_2",
        )
        print("[GLiNER] Model loaded with Flash Attention 2")
    except Exception:
        from gliner import GLiNER
        model = GLiNER.from_pretrained(MODEL_NAME)

    try:
        model = model.half().to(device)
        print("[GLiNER] Model loaded in fp16")
    except Exception as exc:
        print(f"[GLiNER] fp16 load failed ({exc}), trying fp32")
        model = model.to(device)

    model.eval()

    if device == "cuda":
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        allocated = torch.cuda.memory_allocated() / 1024**2
        print(f"[GLiNER] GPU memory after load: {allocated:.1f} MB")

    # Default label set
    model_labels = [
        "person", "organization", "location", "event", "date", "time",
        "money", "percent", "product", "work_of_art", "law", "language",
        "facility", "norp", "gpe",
    ]

    yield

    # Shutdown
    del model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


app = FastAPI(title="GLiNER Entity Extraction Server", lifespan=lifespan)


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


@app.post("/predict")
async def predict(req: dict):
    """
    Single-text entity extraction using unified inference() API.
    Returns list of entities.
    """
    labels = req.get("labels", model_labels)
    threshold = req.get("threshold", THRESHOLD)
    text = req.get("text", "")

    if not text:
        return []

    results = model.inference(
        text, labels, flat_ner=True, threshold=threshold,
    )

    return [
        {"text": e["text"], "label": e["label"].lower(),
         "start": e["start"], "end": e["end"],
         "score": e["score"]}
        for e in (results[0] if isinstance(results, list) and results else [])
        if not _is_noise_span(e["text"])
    ]


@app.post("/predict_batch")
async def predict_batch(req: dict):
    """
    Batch entity extraction using unified inference() API.
    Returns {"results": [{"entities": [...]}]}.
    """
    device = "cuda" if torch.cuda.is_available() else "cpu"
    labels = req.get("labels", model_labels)
    threshold = req.get("threshold", THRESHOLD)
    texts = req.get("texts", [])

    if not texts:
        return {"results": []}

    all_results = []

    # Process in memory-safe sub-batches
    for sub_start in range(0, len(texts), INTERNAL_BATCH):
        sub_texts = texts[sub_start:sub_start + INTERNAL_BATCH]
        batch_results = model.inference(
            sub_texts, labels, flat_ner=True,
            threshold=threshold, batch_size=len(sub_texts),
        )

        for results in batch_results:
            all_results.append({
                "entities": [
                    {"text": e["text"], "label": e["label"].lower(),
                     "start": e["start"], "end": e["end"],
                     "score": e["score"]}
                    for e in results
                    if not _is_noise_span(e["text"])
                ]
            })

        if device == "cuda":
            torch.cuda.synchronize()
            torch.cuda.empty_cache()

    return {"results": all_results}


@app.post("/extract")
async def extract(req: dict):
    """
    Unified batch extraction endpoint — compat with benchmark/E2E tests.

    Accepts: {"texts": [...], "labels": [...], "threshold": N}
    Returns: {"results": [{"entities": [{text, label, start, end, score}]}]}
    """
    device = "cuda" if torch.cuda.is_available() else "cpu"
    labels = req.get("labels", model_labels)
    threshold = req.get("threshold", THRESHOLD)

    if "texts" in req:
        texts = req["texts"]
        all_results = []

        for sub_start in range(0, len(texts), INTERNAL_BATCH):
            sub_texts = texts[sub_start:sub_start + INTERNAL_BATCH]
            batch_results = model.inference(
                sub_texts, labels, flat_ner=True,
                threshold=threshold, batch_size=len(sub_texts),
            )

            for results in batch_results:
                all_results.append({
                    "entities": [
                        {"text": e["text"], "label": e["label"].lower(),
                         "start": e["start"], "end": e["end"],
                         "score": e["score"]}
                        for e in results
                        if not _is_noise_span(e["text"])
                    ]
                })

            if device == "cuda":
                torch.cuda.synchronize()
                torch.cuda.empty_cache()

        return {"results": all_results}
    else:
        text = req.get("text", "")
        results = model.inference(
            text, labels, flat_ner=True, threshold=threshold,
        )
        entities = [
            {"text": e["text"], "label": e["label"].lower(),
             "start": e["start"], "end": e["end"],
             "score": e["score"]}
            for e in (results[0] if isinstance(results, list) and results else [])
            if not _is_noise_span(e["text"])
        ]
        return {"results": [{"entities": entities}]}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host=HOST, port=PORT)
