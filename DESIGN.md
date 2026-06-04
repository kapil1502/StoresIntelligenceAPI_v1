# DESIGN.md -- Architecture Overview

Store Intelligence API -- Purplle Tech Challenge 2026

---

## System Architecture

The system has two independently deployable components: a **computer vision pipeline** (`pipeline/`) and a **REST API** (`app/`), connected by JSONL event files or direct HTTP ingestion.

```
CCTV Video Clips (8 cameras, 2 stores)
       |
       v
[Pass 1: YOLOv10m + ByteTrack + ResNet18 Re-ID]    (per camera clip)
       |
       v   tracklet JSONL files
[Pass 2: Cross-Camera Merge + Re-entry + Staff ID]  (per store)
       |
       v   event JSONL files
[Pass 3: POS Correlation + Abandon Reclassification] (per store)
       |
       v   HTTP POST /events/ingest  (or load from JSONL)
[FastAPI REST API]
       |
       +---> SQLite (WAL mode) ---> Analytics Endpoints
       +---> WebSocket ------------> Live Dashboard
```

---

## Detection Pipeline (3-Pass Architecture)

The pipeline processes CCTV footage through three sequential passes. The core principle: **detection is per-camera and stateless; identity and correlation are deferred to passes that can see across cameras and across time.**

### Pass 1: Detection & Tracking (per camera clip)

Each video clip is processed independently. YOLOv10m detects persons at low confidence (0.1) -- deliberately low to feed ByteTrack's dual-stage association, which recovers partially occluded people through its second matching stage. ByteTrack maintains tracklet continuity through temporary occlusions with a 2-second lost-track buffer.

For each tracklet's first high-confidence frame (>= 0.4), a ResNet18 embedding (512-dim, L2-normalized) is extracted for later identity matching. Zone containment checks use bottom-center anchor (feet position) via `sv.PolygonZone`. Entry/exit detection uses `sv.LineZone` with directional awareness; when line crossings are missed (e.g., glass doors), vertical trajectory inference fills the gap.

**Output:** Tracklet JSONL files with frames, embeddings, zone transitions, and entry crossings.

### Pass 2: Identity Resolution (per store)

All tracklets for a store are loaded together. A UnionFind structure merges cross-camera identities: if two tracklets from different cameras have overlapping timestamps AND cosine similarity >= 0.70, they represent the same person seen simultaneously. This is distinct from re-entry detection, which matches new entries against prior exits within a 2-60 minute window.

Staff classification uses a multi-signal scorer (HSV color + duration + billing position). Each merged identity generates ordered events: ENTRY, EXIT, ZONE_ENTER, ZONE_DWELL, ZONE_EXIT, BILLING_QUEUE_JOIN, and REENTRY. Visitor IDs (`VIS_xxxxxx`) are deterministically minted from person identity hashes.

### Pass 3: POS Correlation (per store)

Events are cross-referenced with POS transaction data. For each visitor who joined the billing queue, if no POS transaction exists within 5 minutes after their billing zone entry, a BILLING_QUEUE_ABANDON event is retroactively inserted. This is the only pass that modifies the event stream post-generation.

---

## API Layer

- **Framework:** FastAPI with Pydantic v2 for request/response validation
- **Database:** SQLAlchemy ORM with SQLite, WAL mode enabled (`PRAGMA journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=5000`)
- **Indexes:** Composite indexes on `(store_id, timestamp)`, `(store_id, visitor_id)`, `(store_id, event_type)` for query performance
- **Ingestion:** `POST /events/ingest` accepts batches of up to 500 events. Uses `INSERT OR REPLACE` on `event_id` for idempotent upserts with partial success (valid events proceed even when others fail)
- **Analytics:** All metrics computed live from the database -- no caching layer
  - `GET /stores/{id}/metrics` -- visitors, conversion rate, dwell times, queue depth, abandonment
  - `GET /stores/{id}/funnel` -- 4-stage conversion funnel with drop-off percentages
  - `GET /stores/{id}/heatmap` -- zone visit frequency, normalized 0-100
  - `GET /stores/{id}/anomalies` -- dead zones, queue spikes, conversion drops
  - `GET /health` -- uptime, per-store last event timestamp, stale feed alerts
- **Observability:** Structured JSON logging middleware with `trace_id`, `latency_ms`, `event_count`, `status_code` on every request
- **Fault Tolerance:** SQLAlchemy errors return HTTP 503 with clean JSON; no Python tracebacks leak. Zero-traffic stores return valid empty responses across all endpoints.
- **Real-time:** WebSocket at `/ws/live-analytics` broadcasts ENTRY, EXIT, BILLING_QUEUE_JOIN, and ZONE_DWELL events to the live dashboard

---

## AI-Assisted Decisions

Three places where an LLM (Claude) shaped the design of this system:

### 1. The 3-Pass Pipeline Architecture -- Agreed

The entire pipeline architecture was designed with AI assistance. The file `detection_pipeline_implementation_strategy.md` is a verbatim AI response that became the implementation blueprint. The AI's core insight:

> *"Don't try to solve identity in the detection loop. Run detection/tracking per-camera-clip independently, emit raw tracklets to an intermediate format, then resolve identity in a second pass that sees all cameras for a store at once."*

This separation is what made cross-camera deduplication and re-entry detection tractable. Pass 1 is stateless and embarrassingly parallel. Pass 2 sees all cameras and all time for a store, enabling merge decisions that frame-level code fundamentally cannot make. Pass 3 defers abandonment classification until the full POS dataset is available.

**I agreed and implemented exactly as designed.** The three passes map directly to `pipeline/pass1_detect.py`, `pipeline/pass2_resolve.py`, and `pipeline/pass3_correlate.py`.

### 2. Staff Detection -- Overrode AI Suggestion

The AI recommended a VLM (Vision Language Model) crop-classifier for staff detection:

> *"A VLM crop-classifier on the first confident crop of each track: one call per track, not per frame. Color histograms are too brittle across your three lighting conditions."*

**I overrode this** and built a multi-signal heuristic combining HSV color analysis (dark uniform detection, weight 0.4), duration ratio (staff present >40% of video, weight 0.4), and billing zone position (staff behind counter >80% of frames, weight 0.3). Decision threshold: composite score >= 0.5, requiring at least 2 signals.

Override reasons: the acceptance gate requires `docker compose up` to work without external API calls, VLM latency adds seconds per tracklet, and VLM response variance breaks end-to-end idempotency. For Purplle's consistently dark staff uniforms, the multi-signal approach was reliable enough. In a production system with diverse lighting, the AI's VLM suggestion would be more robust.

See `pipeline/staff_classifier.py` for the full implementation.

### 3. Bottom-Center Anchor for Zone Detection -- Agreed

The AI suggested using feet position rather than bounding box centroid for zone containment and entry line crossing checks:

> *"Use the bottom-center anchor, not centroid: feet separate even when torsos overlap in the doorway."*

**I agreed and implemented this** in `pipeline/zones.py:51-53` (`triggering_anchors=[sv.Position.BOTTOM_CENTER]`). This directly improved group entry counting accuracy: when three people enter together, their upper bodies overlap in the doorway frame, but their feet remain spatially distinct, producing three correct ENTRY events instead of a merged detection.

---

## Data Flow & Identity Model

Three identity layers, intentionally separated:

| Layer | Scope | Implementation | Purpose |
|-------|-------|---------------|---------|
| Tracklet ID | One camera clip | ByteTrack `tracker_id` | Frame-to-frame association within a single video |
| Session Visitor ID (`VIS_xxxxxx`) | One store visit | Deterministic MD5 hash of merged person identity | Schema token, funnel's unit of analysis, API-visible |
| Person Embedding | Persists across exits | 512-dim ResNet18 L2-normalized vector | Links REENTRY events, enables cross-camera merge |

Events carry the session `visitor_id`. The person embedding is never exposed through the API -- it exists only in the pipeline's intermediate tracklet files. This separation ensures the API schema remains stable regardless of changes to the underlying CV models.

---

## Deployment

- **Single command:** `docker compose up` launches the API on port 8000
- **Pipeline:** Runs as a separate container (`Dockerfile.pipeline`) with `--post-to-api` flag for direct event ingestion
- **Data volume:** SQLite database and event output files mounted at `./data`
- **Zero external dependencies:** No API keys, no cloud services, no manual setup beyond `git clone`
