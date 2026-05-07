"""
GLiNER2 GPU Service
FastAPI server exposing GLiNER2 entity extraction as a REST API.
Uses GPU for fast inference — wraps the GLiNER model behind HTTP.
"""

import os
import time
import logging
from contextlib import asynccontextmanager
from typing import List, Optional

import torch
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("gliner-service")

# ---------------------------------------------------------------------------
# Lifespan: load model at startup, clean up at shutdown
# ---------------------------------------------------------------------------
model = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global model
    log.info("Loading GLiNER model...")
    t0 = time.time()
    from gliner import GLiNER

    model = GLiNER.from_pretrained(
        os.environ.get("GLINER_MODEL", "urchade/gliner_multi-v2.1")
    )
    if torch.cuda.is_available():
        model = model.to("cuda")
        log.info("Model moved to GPU: %s", torch.cuda.get_device_name(0))
    else:
        log.warning("CUDA NOT AVAILABLE — running on CPU!")

    log.info("Model loaded in %.2fs", time.time() - t0)
    yield
    log.info("Shutting down GLiNER service")


app = FastAPI(title="GLiNER2 Entity Extraction Service", lifespan=lifespan)

# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------
class EntityExtractionRequest(BaseModel):
    texts: List[str] = Field(..., description="List of texts to extract entities from")
    labels: List[str] = Field(
        default=[
            "person", "organization", "location", "event", "date",
            "time", "money", "percent", "product", "work_of_art",
            "law", "language", "facility", "norp", "gpe",
        ],
        description="Entity types to extract",
    )
    threshold: float = Field(default=0.5, ge=0.0, le=1.0, description="Confidence threshold")
    flat_ner: bool = Field(default=True, description="Use flat NER mode")


class Entity(BaseModel):
    text: str
    label: str
    score: float
    start: int
    end: int


class ExtractionResult(BaseModel):
    text_index: int
    entities: List[Entity]


class EntityExtractionResponse(BaseModel):
    results: List[ExtractionResult]
    model: str
    device: str
    total_time_ms: float


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/health")
async def health():
    return {
        "status": "ok",
        "model_loaded": model is not None,
        "device": "cuda" if (torch.cuda.is_available()) else "cpu",
    }


@app.post("/extract", response_model=EntityExtractionResponse)
async def extract_entities(req: EntityExtractionRequest):
    if model is None:
        raise HTTPException(status_code=503, detail="Model not loaded")

    t0 = time.time()

    # Use batched inference instead of sequential processing
    # This is the key optimization - process all texts in one GPU call
    try:
        entities_batch = model.inference(
            texts=req.texts,
            labels=req.labels,
            flat_ner=req.flat_ner,
            threshold=req.threshold,
            batch_size=len(req.texts),
        )
    except Exception as exc:
        log.error("Batch inference failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"Batch inference failed: {exc}")

    results: List[ExtractionResult] = []
    for idx, entities_data in enumerate(entities_batch):
        entities = []
        for e in entities_data:
            entities.append(
                Entity(
                    text=e["text"],
                    label=e["label"],
                    score=e["score"],
                    start=e["start"],
                    end=e["end"],
                )
            )
        results.append(ExtractionResult(text_index=idx, entities=entities))

    total_ms = (time.time() - t0) * 1000
    return EntityExtractionResponse(
        results=results,
        model=os.environ.get("GLINER_MODEL", "urchade/gliner_multi-v2.1"),
        device="cuda" if torch.cuda.is_available() else "cpu",
        total_time_ms=total_ms,
    )


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("GLINER_HOST", "0.0.0.0")
    port = int(os.environ.get("GLINER_PORT", "8000"))
    uvicorn.run("gliner_service:app", host=host, port=port, log_level="info")