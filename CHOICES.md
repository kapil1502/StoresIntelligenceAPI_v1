# CHOICES.md -- AI Engineering Decision Log

Purplle Tech Challenge 2026 -- Round 2, Part D

---

## Decision 1: Detection Model -- YOLOv10m + ResNet18 Re-ID

### Options Considered

| Model | Pros | Cons |
|-------|------|------|
| **YOLOv10m** | NMS-free end-to-end architecture, 32MB weight, strong single-class person detection | Newer, smaller community vs YOLOv8 |
| YOLOv8l / YOLOv9 | Mature ecosystem, proven accuracy | Requires explicit NMS post-processing, slightly less efficient for single-class |
| Faster R-CNN (ResNet50-FPN) | Higher accuracy on small/occluded targets | Two-stage, ~3-5x slower per frame -- impractical at stride=2 across 8 clips |
| RT-DETR | Transformer-based, strong multi-class | Heavier compute footprint, designed for multi-class scenarios where extra capacity is justified |

For Re-ID:

| Model | Embedding Dim | Pros | Cons |
|-------|--------------|------|------|
| **ResNet18 (ImageNet)** | 512 | Available via torchvision, 11M params, fast CPU inference | Not trained on Re-ID datasets |
| OSNet (Market-1501) | 512 | Purpose-built for person Re-ID | Requires `torchreid` or specific pretrained weights; may fail in air-gapped Docker builds |
| BoT (ResNet50+tricks) | 2048 | State-of-the-art Re-ID accuracy | 4x heavier, overkill for 2-store retail scope |

### What AI Suggested

The AI (Claude) recommended the YOLOv10m + OSNet stack in `detection_pipeline_implementation_strategy.md`:

> *"YOLOv10m (class 0, conf=0.1) -> ByteTrack per camera -> OSNet Re-ID for identity"*

The AI's rationale: single-class detection means model capacity is not wasted, low confidence threshold (0.1) feeds ByteTrack's second association stage for partial occlusion recovery, and Re-ID should be lightweight enough for per-tracklet (not per-frame) extraction.

### What I Chose and Why

**Agreed on YOLOv10m**, but **substituted ResNet18 for OSNet**. ResNet18 is immediately available via `torchvision.models` with no extra download -- critical for air-gapped Docker builds where `docker compose up` must work without external dependencies. The 512-dim L2-normalized embedding proved sufficient at the 0.70 cosine threshold validated against actual store footage.

The low `conf=0.1` threshold was kept exactly as the AI suggested -- it enables ByteTrack to recover partially occluded people through its dual-stage association, and the raw confidence value flows through untouched into the event schema for downstream quality filtering.

**Code references:** `pipeline/reid.py:28-37` (ResNet18 loading), `pipeline/pass1_detect.py` (YOLOv10m + ByteTrack), `pipeline/config.py` (cosine_threshold=0.70)

---

## Decision 2: Event Schema Design -- Session-Centric, 8 Event Types

### Options Considered

- **Option A (Minimal):** Just ENTRY and EXIT events. Simple, but provides zero zone or billing analytics. Cannot build a conversion funnel.
- **Option B (Chosen):** 8 event types (ENTRY, EXIT, ZONE_ENTER, ZONE_EXIT, ZONE_DWELL, BILLING_QUEUE_JOIN, BILLING_QUEUE_ABANDON, REENTRY) with a flat schema including `zone_id`, `dwell_ms`, `is_staff`, `confidence`, and a `metadata` JSON bag for event-specific fields (`queue_depth`, `sku_zone`, `session_seq`).
- **Option C (Normalized):** Separate tables per event type, with bounding box coordinates, embedding vectors, and full frame references. Maximally rich but imposes complex JOINs on every analytics query and bloats storage.

### What AI Suggested

The AI designed the schema structure including several key architectural choices:

1. **Three-layer identity model** -- separating tracklet ID (ByteTrack scope), session `visitor_id` (API scope), and person embedding (persistence scope). From the strategy document:

   > *"Three IDs, never conflated: tracklet ID (one camera, short-lived), session visitor_id (one visit, the schema token), person embedding (persists across exits, links REENTRY)."*

2. **Raw confidence preservation** -- the `confidence` field carries the raw YOLO detection score through untouched:

   > *"The emitted event carries the raw confidence (e.g. 0.34) untouched. That's the 'graceful degradation + confidence calibration' credit in one move."*

3. **Deterministic UUID5 event_id** -- generated from `hash(store, camera, track, event_type, frame)` so re-running the pipeline is idempotent.

4. **Metadata bag pattern** -- to avoid schema bloat while supporting event-specific fields like `queue_depth` (only relevant for BILLING_QUEUE_JOIN).

### What I Chose and Why

**Agreed fully** with the AI's schema design. The session-centric approach (with `visitor_id` as the funnel unit) directly enabled:
- Conversion funnel with 4 stages and per-stage drop-off (`app/services/funnel.py`)
- Conversion rate via POS correlation within a 5-minute window (`app/services/metrics.py`)
- Abandonment reclassification in Pass 3 (`pipeline/pass3_correlate.py`)

**Design trade-off:** The schema intentionally does NOT store bounding box coordinates or embeddings. The API is an analytics surface, not a CV debug tool. Raw CV artifacts live in the JSONL tracklet files (`data/tracklets/`).

**Code references:** `pipeline/schemas.py` (RawEvent dataclass), `app/schemas.py` (EventIn Pydantic model), `app/services/funnel.py` (session-centric funnel)

---

## Decision 3: API Architecture -- Idempotent Ingestion with INSERT OR REPLACE

### Options Considered

| Strategy | Behavior | Trade-off |
|----------|----------|-----------|
| INSERT OR IGNORE | Skip duplicates silently | Stale data from a prior pipeline run can never be corrected |
| **INSERT OR REPLACE** | Overwrite on conflict | Re-runs with improved parameters update existing rows cleanly |
| Versioned inserts | Version column + conflict resolution | Maximally safe but adds query complexity -- overkill for 48-hour scope |
| PostgreSQL ON CONFLICT DO UPDATE | Powerful upsert with column-level control | Requires PostgreSQL; SQLite chosen for zero-dependency deployment |

### What AI Suggested

The AI recommended combining deterministic event IDs with upsert semantics:

> *"UUIDv4 event_id, but generate it deterministically from hash(store, camera, track, event_type, frame) so re-running detect.py is idempotent and won't double-ingest on replay."*

The AI also recommended SQLite with WAL mode for the 48-hour challenge scope, avoiding the operational overhead of PostgreSQL.

### What I Chose and Why

**Agreed and implemented.** The combination of deterministic `event_id` generation with `INSERT OR REPLACE` means:
- **Same video, same parameters** = same events = no duplicate data
- **Improved parameters on re-run** = same event_ids but updated field values replace old rows
- **Partial success on batch ingestion** = valid events succeed even when others in the batch are malformed

Supporting architecture choices:
- **SQLite WAL mode** (`PRAGMA journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=5000`) for concurrent reads during ingestion (`app/database.py`)
- **Structured logging middleware** with `trace_id`, `latency_ms`, `event_count`, `status_code` on every request (`app/middleware/logging_middleware.py`)
- **Graceful degradation**: SQLAlchemy errors caught and returned as HTTP 503 with clean JSON -- no Python tracebacks leak to clients (`app/middleware/error_handler.py`)

**Code references:** `app/services/ingestion.py:29-31` (INSERT OR REPLACE), `app/database.py` (WAL pragmas)

---

## VLM Evaluation: Staff Detection

### What AI Suggested

The AI recommended a Vision Language Model crop-classifier for staff detection:

> *"A VLM crop-classifier on the first confident crop of each track: one call per track, not per frame (cheap, and good Part D material). Prompt it for uniform presence, cache the verdict on the person identity so it carries across zones and re-entries. Color histograms are too brittle across your three lighting conditions."*

The prompt would have been something like:
```
"Is this person wearing a retail store employee uniform (dark polo/branded apron)?
Respond with 'staff' or 'customer' and your confidence level."
```

Applied once per tracklet's first high-confidence crop.

### Why I Overrode This

1. **No VLM API in containerized deployment.** The acceptance gate requires `docker compose up` to work offline -- no external API calls permitted.
2. **Latency.** Even one VLM call per tracklet adds 1-3 seconds of network round-trip, times ~100 tracklets per store.
3. **Determinism.** VLM responses can vary across runs, breaking the end-to-end idempotency guarantee.

### What I Built Instead

A multi-signal scoring heuristic (`pipeline/staff_classifier.py`):

| Signal | Threshold | Weight | Rationale |
|--------|-----------|--------|-----------|
| HSV color (dark uniform) | >60% of torso pixels in dark HSV range | 0.4 | Retail uniforms are typically dark |
| Duration ratio | >40% of total video duration | 0.4 | Staff work shifts; customers don't linger that long |
| Billing zone position | >80% of frames in BILLING zone | 0.3 | Staff behind counter; customers pass through briefly |

Decision: composite score >= 0.5 (requires at least 2 signals firing).

### Did It Work?

For the Purplle retail context -- staff in branded dark shirts, present throughout clips, stationed behind counters -- the multi-signal approach correctly classified staff across both store videos. The HSV signal alone is vulnerable to customers in dark clothing (false positives), but the duration and billing-position signals compensate effectively.

For a production system with varied lighting conditions and casual dress codes, the AI's VLM suggestion would likely be more robust. The heuristic approach was the right pragmatic choice for this containerized, offline, 48-hour scope.
