# Store Intelligence API

A production-grade REST API that ingests structured behavioral events from a computer vision detection pipeline, computes real-time store analytics, correlates POS transactions, detects operational anomalies, and powers a live dashboard -- all deployable with a single `docker compose up`.

**Core metric:** Offline Store Conversion Rate = Visitors who purchased / Total unique visitors

---

## Quick Start

```bash
git clone <repo-url> && cd StoresIntelligenceAPI_v1

# Launch the API (single command, no manual setup)
docker compose up
```

The API is live at **http://localhost:8000**. The dashboard is at **http://localhost:8000/dashboard**.

---

## Architecture

```
CCTV Video Clips (8 cameras, 2 stores)
       |
[Pass 1]  YOLOv10m + ByteTrack + ResNet18 Re-ID   (per camera)
       |
[Pass 2]  Cross-Camera Merge + Re-entry + Staff ID  (per store)
       |
[Pass 3]  POS Correlation + Abandon Reclassification (per store)
       |
[FastAPI REST API]
       |
       +---> SQLite (WAL) ---> Analytics Endpoints
       +---> WebSocket ------> Live Dashboard
```

Two independent components:
- **Detection Pipeline** (`pipeline/`) -- processes CCTV footage into structured events
- **REST API** (`app/`) -- ingests events, stores them, and serves analytics

See [DESIGN.md](DESIGN.md) for the full architecture overview and [CHOICES.md](CHOICES.md) for key design decisions.

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/events/ingest` | Batch ingest up to 500 events (idempotent) |
| `GET` | `/stores/{id}/metrics` | Visitors, conversion rate, dwell times, queue depth, abandonment |
| `GET` | `/stores/{id}/funnel` | 4-stage conversion funnel with drop-off % |
| `GET` | `/stores/{id}/heatmap` | Zone visit frequency, normalized 0-100 |
| `GET` | `/stores/{id}/anomalies` | Dead zones, queue spikes, conversion drops |
| `GET` | `/health` | Uptime, per-store last event timestamp, stale feed alerts |
| `GET` | `/dashboard` | Live analytics dashboard (HTML) |
| `WS` | `/ws/live-analytics?store_id=X` | Real-time event stream |
| `POST` | `/admin/reload-pos` | Reload POS transaction data |
| `DELETE` | `/events/store/{id}` | Clear all events for a store |

**Store IDs:** `STORE_BLR_002` (Bangalore), `STORE_MUM_001` (Mumbai)

---

## Detection Pipeline Commands

The pipeline is a Typer CLI application. Install pipeline dependencies first:

```bash
pip install ".[pipeline]"
```

### Run the Full Pipeline (3 passes)

```bash
python -m pipeline run \
  --config data/camera_config.json \
  --stride 2 \
  --device auto \
  --cosine_threshold 0.70 \
  --pos_csv "data/POS - sample transactions.csv"
```

This runs Pass 1 (detect + track) -> Pass 2 (identity resolve) -> Pass 3 (POS correlate) and writes events to `data/events_output/`.

### Run Individual Passes

```bash
# Pass 1: Detection & Tracking (per camera clip)
python -m pipeline pass1 --config data/camera_config.json --stride 2 --device auto

# Pass 2: Identity Resolution (per store)
python -m pipeline pass2 --config data/camera_config.json --cosine_threshold 0.70

# Pass 3: POS Correlation (per store)
python -m pipeline pass3 --config data/camera_config.json --pos "data/POS - sample transactions.csv"
```

### Ingest Events into the API

After the pipeline generates events, send them to the running API:

```bash
# Option A: Run pipeline and auto-ingest in one step
python -m pipeline run --post-to-api --api-url http://localhost:8000

# Option B: Ingest pre-generated JSONL events separately
python -m pipeline ingest --events-dir data/events_output --api-url http://localhost:8000
```

### Extract Reference Frames

```bash
python -m pipeline extract-frames --config data/camera_config.json --output data/reference_frames
```

### Pipeline CLI Flags

| Flag | Default | Description |
|------|---------|-------------|
| `--config` | `data/camera_config.json` | Camera configuration file |
| `--stride` | `2` | Process every Nth frame |
| `--device` | `auto` | Compute device: `auto`, `cpu`, `mps`, `cuda` |
| `--cosine_threshold` | `0.70` | Re-ID cosine similarity threshold |
| `--pos_csv` / `--pos` | `data/POS - sample transactions.csv` | POS transactions CSV |
| `--post-to-api` | `false` | POST events to API after pipeline completes |
| `--api-url` | `http://localhost:8000` | API base URL |
| `-v` / `--verbose` | `false` | Enable DEBUG logging |

---

## End-to-End Workflow: Pipeline to Dashboard

**Step 1** -- Start the API:
```bash
docker compose up
```

**Step 2** -- Run the detection pipeline (locally or in Docker):
```bash
# Locally (requires pipeline dependencies)
python -m pipeline run \
  --config data/camera_config.json \
  --stride 2 \
  --device auto \
  --post-to-api \
  --api-url http://localhost:8000

# OR via Docker (runs pipeline container alongside API)
docker compose --profile pipeline up
```

**Step 3** -- Open the dashboard at **http://localhost:8000/dashboard**:
- Select a store from the dropdown (`STORE_BLR_002` or `STORE_MUM_001`)
- KPI cards show: Active Visitors, Queue Depth, Conversion Rate, Abandonment Rate, Data Confidence
- Dashboard polls the API every 5 minutes for stale data and receives real-time WebSocket updates for ENTRY, EXIT, BILLING_QUEUE_JOIN, and ZONE_DWELL events

**Step 4** -- Query analytics endpoints directly:
```bash
# Store metrics
curl http://localhost:8000/stores/STORE_BLR_002/metrics

# Conversion funnel
curl http://localhost:8000/stores/STORE_BLR_002/funnel

# Zone heatmap
curl http://localhost:8000/stores/STORE_BLR_002/heatmap

# Anomalies
curl http://localhost:8000/stores/STORE_BLR_002/anomalies

# System health
curl http://localhost:8000/health
```

---

## Docker

```bash
# API only
docker compose up

# API + Pipeline (runs pipeline then ingests into API)
docker compose --profile pipeline up

# Rebuild images
docker compose build
```

The `pipeline` service is behind a Docker Compose profile -- it only runs when explicitly requested with `--profile pipeline`.

---

## Local Development

```bash
# Create virtual environment
python -m venv .venv && source .venv/bin/activate

# Install API + dev dependencies
pip install -e ".[dev]"

# Install pipeline dependencies (optional, for CV pipeline)
pip install -e ".[pipeline]"

# Run the API locally
uvicorn app.main:app --reload --port 8000
```

---

## Testing

```bash
# Run all tests
pytest

# Run with coverage report
pytest --cov=app --cov-report=term-missing

# Run a specific test file
pytest tests/test_ingestion.py -v

# Run edge case tests
pytest tests/test_edge_cases.py -v
```

**Coverage target:** 70%+ statement coverage. Tests validate: empty stores, staff-only sequences, zero purchases, re-entry deduplication, stale feed detection, batch partial failure, and idempotent ingestion.

---

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | `sqlite:///./data/store_intelligence.db` | Database connection string |
| `LOG_LEVEL` | `INFO` | Logging level (DEBUG, INFO, WARNING, ERROR) |
| `POS_CSV_PATH` | `data/pos_transactions.csv` | Primary POS transactions CSV path |
| `POS_CSV_FALLBACK` | `data/POS - sample transactions.csv` | Fallback POS CSV path |
| `STORE_LAYOUT_PATH` | `data/store_layout.json` | Store zone layout configuration |

Configure via `.env` file or environment variables.

---

## Project Structure

```
StoresIntelligenceAPI_v1/
├── app/
│   ├── main.py                    # FastAPI app + lifespan
│   ├── config.py                  # Pydantic settings
│   ├── database.py                # SQLAlchemy + SQLite WAL
│   ├── models.py                  # ORM models (Event, PosTransaction)
│   ├── schemas.py                 # Pydantic request/response models
│   ├── routers/
│   │   ├── events.py              # POST /events/ingest
│   │   ├── stores.py              # GET metrics, funnel, heatmap, anomalies
│   │   ├── health.py              # GET /health
│   │   └── dashboard.py           # GET /dashboard, WebSocket
│   ├── services/
│   │   ├── ingestion.py           # Batch processing, idempotent upsert
│   │   ├── metrics.py             # Real-time store metrics
│   │   ├── funnel.py              # 4-stage conversion funnel
│   │   ├── heatmap.py             # Zone visit heatmap
│   │   ├── anomalies.py           # Dead zone, queue spike, conversion drop
│   │   ├── health.py              # Service health + stale feed detection
│   │   └── pos_loader.py          # POS CSV loading + format detection
│   └── middleware/
│       ├── logging_middleware.py   # Structured JSON logging
│       └── error_handler.py       # Graceful degradation (503)
├── pipeline/
│   ├── cli.py                     # Typer CLI (run, pass1, pass2, pass3, ingest)
│   ├── pass1_detect.py            # YOLOv10m + ByteTrack detection
│   ├── pass2_resolve.py           # Cross-camera merge + Re-ID + staff ID
│   ├── pass3_correlate.py         # POS correlation + abandonment
│   ├── reid.py                    # ResNet18 feature extraction
│   ├── staff_classifier.py        # Multi-signal staff classification
│   ├── zones.py                   # Zone polygon loading
│   ├── emitter.py                 # JSONL writer + API ingestion
│   ├── schemas.py                 # Tracklet, RawEvent dataclasses
│   └── config.py                  # Pipeline configuration
├── tests/                         # pytest suite (70%+ coverage)
├── data/
│   ├── camera_config.json         # Camera clip definitions
│   ├── store_layout.json          # Store zone layouts
│   ├── zone_polygons/             # Per-camera zone polygon JSONs
│   ├── events_output/             # Generated event JSONL files
│   └── POS - sample transactions.csv
├── docker-compose.yml             # Single-command deployment
├── Dockerfile                     # API container
├── Dockerfile.pipeline            # Pipeline container
├── DESIGN.md                      # Architecture overview
├── CHOICES.md                     # AI engineering decision log
└── pyproject.toml                 # Dependencies + config
```

---

## Tech Stack

| Component | Technology |
|-----------|-----------|
| API Framework | FastAPI + Uvicorn |
| Validation | Pydantic v2 |
| Database | SQLite + WAL mode (SQLAlchemy 2.0) |
| Detection | YOLOv10m (ultralytics) |
| Tracking | ByteTrack (supervision) |
| Re-ID | ResNet18 (torchvision) |
| Staff Classification | HSV + behavioral heuristics |
| Real-time | WebSocket (ConnectionManager) |
| Containerization | Docker Compose |
| Testing | pytest + pytest-cov |
