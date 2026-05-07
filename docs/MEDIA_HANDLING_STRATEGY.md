# ORACLE Multi-Modal Media Handling Strategy

**Date:** 2026-05-05
**Status:** Planning Document
**Purpose:** Define optimal strategy for processing different media types in ORACLE

---

## Executive Summary

ORACLE needs to ingest and process multiple media types (text, PDFs, images, audio, video) efficiently without overwhelming GPU resources. This document outlines a phased processing strategy that groups media types by their model requirements, allowing optimal resource utilization and avoiding VRAM contention.

---

## Hardware Constraints

**Available Resources:**
- GPU: RTX 4080 Laptop (12GB VRAM)
- CPU: i9-13900HX (24 cores)
- RAM: 32GB DDR5
- Storage: 500GB+ free

**VRAM Budget:**
- TEI (Qwen3-Embedding-0.6B): ~1.2GB
- GLiNER2 (entity extraction): ~5GB
- Docling (document parsing): CPU-based, minimal VRAM
- Whisper (audio transcription): ~1-2GB
- LLaVA (vision): ~8GB
- Total for all models: ~17GB (exceeds 12GB VRAM)

**Conclusion:** Cannot load all models simultaneously. Must use phased processing.

---

## Media Type Classification

### Category 1: Text-Heavy (No Specialized Models)
**Media Types:**
- Plain text files (.txt, .md, .rst)
- Markdown documents
- Code files
- Configuration files

**Processing Requirements:**
- Text extraction: Native Python
- Chunking: Semantic chunker
- Embedding: TEI (Qwen3-Embedding-0.6B)
- Entity extraction: GLiNER2

**VRAM Impact:** ~6.2GB (TEI + GLiNER2)

---

### Category 2: Document-Based (Docling Required)
**Media Types:**
- PDF files (.pdf)
- Word documents (.docx, .doc)
- PowerPoint presentations (.pptx, .ppt)
- Excel spreadsheets (.xlsx, .xls)
- HTML files (.html, .htm)

**Processing Requirements:**
- Text extraction: Docling (CPU-based)
- OCR for scanned documents: Docling (CPU-based)
- Table extraction: Docling (CPU-based)
- Chunking: Semantic chunker
- Embedding: TEI (Qwen3-Embedding-0.6B)
- Entity extraction: GLiNER2

**VRAM Impact:** ~6.2GB (TEI + GLiNER2)

**Note:** Docling runs on CPU, so VRAM impact is same as Category 1.

---

### Category 3: Image-Based (Vision Model Required)
**Media Types:**
- Image files (.png, .jpg, .jpeg, .gif, .bmp, .tiff)
- Screenshots
- Diagrams
- Charts

**Processing Requirements:**
- Text extraction: OCR (Docling or Tesseract)
- Image understanding: LLaVA or similar vision model
- Caption generation: Vision model
- Embedding: TEI (for extracted text)
- Entity extraction: GLiNER2

**VRAM Impact:** ~14.2GB (TEI + GLiNER2 + LLaVA)

**Alternative:** Use CLIP embeddings for images directly (no LLaVA needed if only doing similarity search).

---

### Category 4: Audio-Based (Whisper Required)
**Media Types:**
- Audio files (.mp3, .wav, .m4a, .flac, .ogg)
- Podcasts
- Voice recordings

**Processing Requirements:**
- Transcription: Whisper (GPU-accelerated)
- Text processing: Same as Category 1
- Embedding: TEI (for transcribed text)
- Entity extraction: GLiNER2

**VRAM Impact:** ~7.2GB (TEI + GLiNER2 + Whisper)

---

### Category 5: Video-Based (Whisper + Vision Required)
**Media Types:**
- Video files (.mp4, .avi, .mov, .mkv, .webm)
- Screen recordings
- Presentations with video

**Processing Requirements:**
- Audio extraction: FFmpeg
- Transcription: Whisper (GPU-accelerated)
- Frame extraction: FFmpeg
- Image understanding: LLaVA or CLIP
- Text processing: Same as Category 1
- Embedding: TEI (for transcribed text)
- Entity extraction: GLiNER2

**VRAM Impact:** ~15.2GB (TEI + GLiNER2 + Whisper + LLaVA)

**Alternative:** Use CLIP for frame embeddings (no LLaVA needed).

---

## Phased Processing Strategy

### Phase 1: Text & Documents (Low VRAM)
**Models Loaded:**
- TEI (Qwen3-Embedding-0.6B): ~1.2GB
- GLiNER2: ~5GB
- **Total VRAM:** ~6.2GB

**Media Types Processed:**
- Category 1: Text files
- Category 2: Documents (PDF, DOCX, etc.)

**Processing Pipeline:**
```
File Discovery → Docling (CPU) → Chunking → TEI Embedding → GLiNER2 Extraction → Qdrant + Neo4j
```

**Advantages:**
- Fits comfortably in 12GB VRAM
- Can process large batches
- Fast throughput
- No model switching overhead

**Estimated Throughput:**
- Text files: ~1000 files/sec
- Documents: ~100-500 docs/sec (depends on complexity)

---

### Phase 2: Audio (Medium VRAM)
**Models Loaded:**
- TEI (Qwen3-Embedding-0.6B): ~1.2GB
- GLiNER2: ~5GB
- Whisper: ~1-2GB
- **Total VRAM:** ~7.2-8.2GB

**Media Types Processed:**
- Category 4: Audio files

**Processing Pipeline:**
```
File Discovery → Whisper Transcription → Chunking → TEI Embedding → GLiNER2 Extraction → Qdrant + Neo4j
```

**Advantages:**
- Still fits in 12GB VRAM
- Whisper is fast with GPU acceleration
- Can batch process multiple audio files

**Estimated Throughput:**
- Audio files: ~10-50 files/sec (depends on duration)

**Note:** Whisper can be CPU-offloaded if needed, but GPU is much faster.

---

### Phase 3: Images (High VRAM - Optional)
**Models Loaded:**
- TEI (Qwen3-Embedding-0.6B): ~1.2GB
- GLiNER2: ~5GB
- LLaVA: ~8GB
- **Total VRAM:** ~14.2GB

**Media Types Processed:**
- Category 3: Image files

**Processing Pipeline:**
```
File Discovery → OCR (Docling) → LLaVA Understanding → Chunking → TEI Embedding → GLiNER2 Extraction → Qdrant + Neo4j
```

**Alternative Pipeline (CLIP-based):**
```
File Discovery → CLIP Embedding → Qdrant (no text processing needed)
```

**Advantages:**
- LLaVA provides rich image understanding
- CLIP is faster for similarity search only

**Estimated Throughput:**
- Images (LLaVA): ~1-5 images/sec
- Images (CLIP): ~50-100 images/sec

**Note:** This phase may need to be run separately or with model unloading if VRAM is tight.

---

### Phase 4: Video (Highest VRAM - Optional)
**Models Loaded:**
- TEI (Qwen3-Embedding-0.6B): ~1.2GB
- GLiNER2: ~5GB
- Whisper: ~1-2GB
- LLaVA: ~8GB
- **Total VRAM:** ~15.2-16.2GB

**Media Types Processed:**
- Category 5: Video files

**Processing Pipeline:**
```
File Discovery → FFmpeg (Audio Extraction) → Whisper Transcription → FFmpeg (Frame Extraction) → LLaVA Understanding → Chunking → TEI Embedding → GLiNER2 Extraction → Qdrant + Neo4j
```

**Alternative Pipeline (CLIP-based):**
```
File Discovery → FFmpeg (Frame Extraction) → CLIP Embedding → Qdrant
```

**Advantages:**
- Comprehensive video understanding
- CLIP is faster for similarity search only

**Estimated Throughput:**
- Videos (LLaVA): ~0.1-1 video/sec (depends on duration)
- Videos (CLIP): ~1-5 videos/sec

**Note:** This phase should be run separately due to high VRAM requirements.

---

## Model Management Strategy

### Model Loading/Unloading

**Approach:** Load models on-demand, unload when switching phases.

**Implementation:**
```python
class ModelManager:
    def __init__(self):
        self.loaded_models = set()
        self.vram_budget = 16  # GB

    def load_model(self, model_name):
        # Check VRAM availability
        if self.get_vram_usage() + self.get_model_vram(model_name) > self.vram_budget:
            self.unload_least_recently_used()

        # Load model
        self.loaded_models.add(model_name)

    def unload_model(self, model_name):
        # Unload model
        self.loaded_models.remove(model_name)
```

**Priority Order for Unloading:**
1. LLaVA (8GB) - unload first if needed
2. Whisper (1-2GB) - unload second
3. GLiNER2 (5GB) - unload third
4. TEI (1.2GB) - keep loaded as long as possible

---

## Processing Order Recommendation

### Recommended Order (Low to High VRAM):

1. **Phase 1: Text & Documents** (6.2GB VRAM)
   - Process all text files
   - Process all documents
   - This is the bulk of most research corpora

2. **Phase 2: Audio** (7.2-8.2GB VRAM)
   - Process all audio files
   - Transcribe and process

3. **Phase 3: Images** (14.2GB VRAM) - Optional
   - Process images if needed
   - Use CLIP for faster processing if only similarity search needed

4. **Phase 4: Video** (15.2-16.2GB VRAM) - Optional
   - Process videos if needed
   - Use CLIP for faster processing if only similarity search needed

### Alternative: Parallel Processing with Model Unloading

If processing speed is critical and you want to process all media types in parallel:

1. **Batch by media type**
2. **Load required models for each batch**
3. **Process batch**
4. **Unload models**
5. **Move to next batch**

**Example:**
```
Batch 1: 100 text files → Load TEI + GLiNER2 → Process → Unload
Batch 2: 10 audio files → Load TEI + GLiNER2 + Whisper → Process → Unload
Batch 3: 5 images → Load TEI + GLiNER2 + LLaVA → Process → Unload
```

---

## Configuration Management

### Environment Variables

```bash
# Model selection
ORACLE_EMBEDDING_MODEL=jinaai/jina-embeddings-v5-text-small-retrieval
ORACLE_ENTITY_MODEL=fastino/gliner2-base-v1
ORACLE_VISION_MODEL=llava:13b
ORACLE_AUDIO_MODEL=whisper-large-v3

# Processing phases
ORACLE_PHASE_1_ENABLED=true  # Text & Documents
ORACLE_PHASE_2_ENABLED=true  # Audio
ORACLE_PHASE_3_ENABLED=false # Images (optional)
ORACLE_PHASE_4_ENABLED=false # Video (optional)

# VRAM management
ORACLE_MAX_VRAM_GB=16
ORACLE_AUTO_UNLOAD_MODELS=true
```

### Configuration File (config.yaml)

```yaml
processing:
  phases:
    - name: text_documents
      enabled: true
      media_types:
        - text
        - pdf
        - docx
        - html
      models:
        - tei
        - gliner2
      vram_gb: 6.2

    - name: audio
      enabled: true
      media_types:
        - mp3
        - wav
        - m4a
      models:
        - tei
        - gliner2
        - whisper
      vram_gb: 7.2

    - name: images
      enabled: false
      media_types:
        - png
        - jpg
        - jpeg
      models:
        - tei
        - gliner2
        - llava
      vram_gb: 14.2

    - name: video
      enabled: false
      media_types:
        - mp4
        - avi
        - mov
      models:
        - tei
        - gliner2
        - whisper
        - llava
      vram_gb: 15.2

models:
  tei:
    model_id: jinaai/jina-embeddings-v5-text-small-retrieval
    vram_gb: 1.2
    api_endpoint: http://localhost:7997/embeddings

  gliner2:
    model_id: fastino/gliner2-base-v1
    vram_gb: 5.0
    provider: ollama

  whisper:
    model_id: whisper-large-v3
    vram_gb: 2.0
    provider: local

  llava:
    model_id: llava:13b
    vram_gb: 8.0
    provider: ollama
```

---

## Implementation Plan

### Step 1: Update Ingestion Pipeline

**Changes Needed:**
1. Add media type detection
2. Implement phase-based processing
3. Add model loading/unloading logic
4. Update configuration to support phases

**Files to Modify:**
- `oracle/ingestion/file_discovery_v2.py` - Add media type detection
- `oracle/ingestion/coordinator.py` - Add phase-based orchestration
- `oracle/config.py` - Add phase configuration
- `oracle/ingestion/embedding.py` - Already uses TEI API, no changes needed

### Step 2: Implement Model Manager

**New File:** `oracle/models/model_manager.py`

**Responsibilities:**
- Track loaded models
- Manage VRAM budget
- Load/unload models on-demand
- Provide model instances to workers

### Step 3: Add Audio Processing

**New File:** `oracle/ingestion/audio_processor.py`

**Responsibilities:**
- Transcribe audio using Whisper
- Extract text from audio
- Pass to chunking pipeline

### Step 4: Add Image Processing (Optional)

**New File:** `oracle/ingestion/image_processor.py`

**Responsibilities:**
- Extract text from images (OCR)
- Generate image embeddings (CLIP)
- Generate image captions (LLaVA)

### Step 5: Add Video Processing (Optional)

**New File:** `oracle/ingestion/video_processor.py`

**Responsibilities:**
- Extract audio from video
- Transcribe audio using Whisper
- Extract frames from video
- Generate frame embeddings (CLIP)
- Generate frame captions (LLaVA)

---

## Testing Strategy

### Unit Tests

**Test Cases:**
1. Media type detection
2. Phase selection logic
3. Model loading/unloading
4. VRAM budget management
5. Audio transcription
6. Image OCR
7. Video frame extraction

### Integration Tests

**Test Scenarios:**
1. Process text-only corpus
2. Process mixed media corpus (text + documents)
3. Process audio files
4. Process images
5. Process videos
6. Process all media types with phase switching

### Performance Benchmarks

**Metrics to Track:**
- Processing speed per media type
- VRAM usage per phase
- Model loading/unloading time
- Total corpus processing time
- GPU utilization

---

## Decision Log

### Decision D019: Phased Media Processing

**Date:** 2026-05-05
**Status:** Approved

**Decision:** Implement phased media processing strategy to avoid VRAM contention.

**Rationale:**
- Total VRAM required for all models (~17GB) exceeds available VRAM (16GB)
- Phased processing allows optimal resource utilization
- Grouping media types by model requirements minimizes model switching overhead
- Text and documents are the bulk of most research corpora, so Phase 1 should be prioritized

**Alternatives Considered:**
1. Load all models simultaneously - REJECTED (exceeds VRAM)
2. CPU-offload all models - REJECTED (too slow)
3. Use smaller models - REJECTED (quality degradation)
4. Phased processing - APPROVED (optimal balance)

**Implementation Notes:**
- Phase 1 (Text & Documents) should be enabled by default
- Phases 3 (Images) and 4 (Video) should be optional and disabled by default
- Model loading/unloading should be automatic based on VRAM budget
- Configuration should allow users to enable/disable phases

---

## Next Steps

1. ✅ Set up TEI Docker container
2. ✅ Install docling and GLiNER2
3. [ ] Update embedding worker to use TEI API
4. [ ] Implement media type detection
5. [ ] Implement phase-based processing
6. [ ] Implement model manager
7. [ ] Add audio processing (optional)
8. [ ] Add image processing (optional)
9. [ ] Add video processing (optional)
10. [ ] Run E2E tests with all phases
11. [ ] Benchmark performance
12. [ ] Update documentation

---

**Last Updated:** 2026-05-05
**Next Review:** 2026-05-12
**Status:** Planning Complete, Ready for Implementation
