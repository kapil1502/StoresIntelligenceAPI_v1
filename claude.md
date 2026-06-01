Help me in Implementing the Intelligence API for Stores (Using FastAPI)

# Functional & Technical Requirements: Store Intelligence API
[cite_start]**Project:** Purplle Tech Challenge 2026 — Round 2 [cite: 1]  
[cite_start]**Target Artifact:** Production-Aware, Containerized Store Intelligence REST API [cite: 3, 23]

---

### Database Choice
Use PostgreSQL or SQLite (with Write-Ahead Logging enabled). SQLite is perfectly suited for this 48-hour scope, but ensure your database schemas utilize proper indexes on store_id, visitor_id, event_type, and timestamp to enable efficient real-time aggregations.


## 1. System Overview & Core Objective
[cite_start]The objective is to build a production-grade REST API that ingests a stream of structured behavioral events emitted by a computer vision detection pipeline, computes real-time store analytics, handles transactional correlation, detects operational anomalies, and exposes an engineering-focused intelligence surface[cite: 16, 93]. 

[cite_start]The primary business driver for every component in this system is the **Offline Store Conversion Rate**[cite: 193]:
[cite_start]$$\text{Conversion Rate} = \frac{\text{Visitors who completed a purchase}}{\text{Total unique visitors in a session window}}$$ [cite: 194]

---

## 2. Core Endpoint Specifications

### 2.1 Event Ingestion
* [cite_start]**Endpoint:** `POST /events/ingest` [cite: 94]
* [cite_start]**Payload Constraints:** Must accept event batches of up to 500 events[cite: 94].
* **Functional Requirements:**
  * [cite_start]**Validation & Deduplication:** Validate incoming event schemas and remove duplicates[cite: 94].
  * **Idempotency:** The endpoint must be strictly idempotent by `event_id`. [cite_start]Calling the endpoint multiple times with the same payload must be safe and produce no side effects[cite: 94, 99].
  * [cite_start]**Partial Success:** Process valid events even if some items in the batch are malformed[cite: 94].
  * [cite_start]**Error Handling:** Return a structured error response detailed by failed item indexes[cite: 94].

### 2.2 Store Performance Metrics
* [cite_start]**Endpoint:** `GET /stores/{id}/metrics` [cite: 94]
* **Functional Requirements:**
  * [cite_start]**Real-Time Aggregation:** Metrics must be calculated live from incoming data streams, not cached from historical days[cite: 94].
  * [cite_start]**Staff Exclusion:** Filter out all events where `is_staff = true` from customer analytics[cite: 23, 94].
  * [cite_start]**Zero-Traffic Resiliency:** Gracefully handle stores with zero purchases or zero traffic without crashing or returning null responses[cite: 38, 94].
  * [cite_start]**Data Confidence Flag:** Include a `data_confidence` indicator string set to low if there are fewer than 20 sessions within the active query window[cite: 94].
* [cite_start]**Required Return Fields:** [cite: 94]
  * **Unique Visitors:** Distinct customer count inside the active window.
  * **Conversion Rate:** Calculated by correlating event sessions with POS data. [cite_start]A visitor in the billing zone within a 5-minute window before a transaction timestamp counts as a converted visitor[cite: 46].
  * **Average Dwell Per Zone:** Mean customer dwell times computed across named layout zones.
  * **Queue Depth:** Current live count of people waiting in the billing area.
  * **Abandonment Rate:** Rate of customers leaving the billing zone without a corresponding purchase.

### 2.3 Conversion Funnel Analytics
* [cite_start]**Endpoint:** `GET /stores/{id}/funnel` [cite: 94]
* **Functional Requirements:**
  * [cite_start]**Session-Centric Analysis:** The evaluation unit must be a visitor session, not raw event counts[cite: 94].
  * [cite_start]**Visitor Deduplication:** Re-entries must not double-count a single physical visitor across the funnel stages[cite: 94].
* [cite_start]**Required Funnel Stages (with Counts and Drop-off %):** [cite: 94]
  1. **Entry:** Customer crosses threshold boundary (`ENTRY` event type).
  2. **Zone Visit:** Customer transitions into a named floor zone (`ZONE_ENTER` event type).
  3. **Billing Queue:** Customer joins the checkout line (`BILLING_QUEUE_JOIN` event type).
  4. **Purchase:** Correlated POS transaction confirmation.

### 2.4 Spatial Heatmap Engine
* [cite_start]**Endpoint:** `GET /stores/{id}/heatmap` [cite: 94]
* **Functional Requirements:**
  * [cite_start]Compute zone visit frequency and average dwell times[cite: 94].
  * [cite_start]Normalize output values on a scale from 0 to 100, structured for frontend grid rendering[cite: 94].

### 2.5 Real-Time Operational Anomalies
* [cite_start]**Endpoint:** `GET /stores/{id}/anomalies` [cite: 94]
* **Functional Requirements:**
  * [cite_start]**Severity Levels:** Classify anomalies using strict `INFO`, `WARN`, or `CRITICAL` levels[cite: 94].
  * [cite_start]**Actionable Guidance:** Every active anomaly object must include a `suggested_action` text string[cite: 94].
* [cite_start]**Target Anomalies to Track:** [cite: 94]
  * **Queue Spike:** Triggered when checkout line sizing hits unexpected limits.
  * **Conversion Drop:** Live conversion performance dips significantly compared against the store's rolling 7-day average.
  * **Dead Zone:** Isolate specific layout zones reporting zero customer interactions for more than 30 minutes.

### 2.6 System Health & Monitoring
* [cite_start]**Endpoint:** `GET /health` [cite: 94]
* **Functional Requirements:**
  * [cite_start]Must serve as a highly accurate checkpoint for on-call engineers[cite: 94].
* [cite_start]**Required Return Fields:** [cite: 94]
  * Core service uptime status.
  * The exact `last_event_timestamp` recorded per store feed.
  * **Stale Feed Alert:** Inject a explicit `STALE_FEED` warning flag if any store feed demonstrates an event ingestion lag exceeding 10 minutes.

---

## 3. Non-Functional & Production Readiness Constraints

### 3.1 Containerization & Deployment
* [cite_start]The entire API stack, database layers, and dependencies must initialize cleanly via a single `docker compose up` execution[cite: 23, 97].
* [cite_start]No manual setup operations or host dependencies are permitted outside of standard `git clone` commands[cite: 97].

### 3.2 Observability & Structured Logging
* Standard log outputs are prohibited. [cite_start]Every API transaction must log a clean, structured line containing the following metadata context fields: [cite: 98]
  * `trace_id` (Globally unique request correlation identifier)
  * `store_id` (Target store context)
  * `endpoint` (Target URI path)
  * `latency_ms` (Inbound to outbound processing latency duration)
  * `event_count` (Populated specifically for batch ingestion requests)
  * `status_code` (Returned HTTP status code)

### 3.3 Fault Tolerance & Graceful Degradation
* [cite_start]In the event of an underlying database crash or connection timeout, the application must catch the error gracefully[cite: 100].
* [cite_start]The API must return an `HTTP 503 Service Unavailable` error accompanied by a clean, structured JSON response body[cite: 102].
* [cite_start]**Security & Cleanliness Guardrail:** Internal raw Python database stack traces must never leak inside HTTP client responses[cite: 101, 102].

### 3.4 Strategy Implementation - Resiliency & Observability:
* **Graceful Degradation:** Wrap your database calls in try-except blocks. If a connection drop occurs, catch the exception, log it, and raise an HTTPException(status_code=503, detail="Database overloaded or unavailable") with a structured JSON body instead of leaking raw Python tracebacks.  
* **Structured Logging:** Avoid standard print statements. Use Python's built-in logging module configured to output JSON lines format, capturing all required tracking variables contextually:

### 3.4 Automated Testing Matrix
* [cite_start]The final application test suite must meet or exceed a **70% statement coverage** threshold[cite: 103].
* [cite_start]Tests must explicitly validate edge-case code paths, including: [cite: 103]
  * Completely empty stores (handling zero traffic values).
  * Staff-only video sequences (verifying zero customer conversion inflation).
  * Zero purchase store environments.
  * Re-entry session handling inside funnel paths.

---

## 4. Acceptance Gate Verification Criteria
[cite_start]Your solution must pass these automated compliance gates before formal grading begins: [cite: 116]
1. [cite_start]`docker compose up` launches the API cleanly without manual steps[cite: 117].
2. [cite_start]`POST /events/ingest` handles structural payloads without throwing unhandled `5xx` internal errors[cite: 120].
3. [cite_start]`GET /stores/STORE_BLR_002/metrics` returns a properly formed JSON structure[cite: 121].

## 5. Core Endpoints Implementation
1. POST /events/ingest: Accept a list of Pydantic models. To ensure idempotency, use an upsert strategy (ON CONFLICT (event_id) DO NOTHING).
2. GET /stores/{id}/metrics:
  * Unique Visitors: COUNT(DISTINCT visitor_id) WHERE is_staff = false.  
  * Conversion Rate: Correlate POS data. To do this efficiently, query the database for all unique visitor_ids that have a ZONE_DWELL or ZONE_ENTER in the BILLING zone. Match them against pos_transactions.csv where the transaction timestamp falls within a 5-minute window after their billing zone presence.

3. GET /stores/{id}/funnel:
  * Calculate step-based retention using a single session as the base unit:  
  * Stage 1 (Entry): Total unique visitor_ids with an ENTRY event.  
  * Stage 2 (Zone Visit): Unique visitor_ids that transitioned to a ZONE_ENTER event.  
  * Stage 3 (Billing Queue): Unique visitor_ids with a BILLING_QUEUE_JOIN event.  
  * Stage 4 (Purchase): Unique converted visitor_ids based on your POS correlation logic.

4. GET /stores/{id}/anomalies:
  * Dead Zone: Run a query checking if MAX(timestamp) for any specific zone is >30 minutes behind the current execution time.  
  * Queue Spike: Trigger a CRITICAL anomaly if queue_depth in recent events exceeds a moving average threshold (e.g., >8 people).
  * Conversion drop vs 7-day avg
  * Severity: INFO / WARN / CRITICAL. Include suggested action string per anomaly.

5. GET /health
  * Service status, last event timestamp per store, STALE FEED warning if >10 min lag.
  * Must be accurate — this is what an
  * on-call engineer checks first.

## Event Schema
```json
{
  "event_id": "uuid-v4",                     // Generated by the system; must be globally unique

  "store_id": "STORE_BLR_002",              // From store_layout.json

  "camera_id": "CAM_ENTRY_01",              // Camera that produced this event

  "visitor_id": "VIS_c8a2f1",               // Re-ID token; unique per visitor session

  "event_type": "ZONE_DWELL",               // Event type (see event catalogue)

  "timestamp": "2026-03-03T14:22:10Z",      // ISO-8601 UTC timestamp derived from clip + frame offset

  "zone_id": "SKINCARE",                    // Null for ENTRY / EXIT events

  "dwell_ms": 8400,                         // Duration in milliseconds; 0 for instantaneous events

  "is_staff": false,                        // Staff classification result

  "confidence": 0.91,                       // Detection confidence; do not suppress low-confidence events

  "metadata": {
    "queue_depth": null,                    // Integer; populated for BILLING_QUEUE_JOIN events

    "sku_zone": "MOISTURISER",              // Zone label from store_layout.json

    "session_seq": 5                        // Ordinal position of this event in visitor session
  }
}
```

## Supported Events

- `ENTRY`
  - Visitor crosses the entry threshold in the inbound direction.
  - Starts a new visitor session.

- `EXIT`
  - Visitor crosses the entry threshold in the outbound direction.
  - Ends the current visitor session.

- `ZONE_ENTER`
  - Visitor enters a defined store zone.

- `ZONE_EXIT`
  - Visitor leaves a defined store zone.

- `ZONE_DWELL`
  - Visitor remains within a zone for a continuous period.
  - Includes dwell duration in `dwell_ms`.

- `BILLING_QUEUE_JOIN`
  - Visitor joins the billing queue.
  - Includes queue information in `metadata.queue_depth`.

- `BILLING_QUEUE_ABANDON`
  - Visitor leaves the billing queue before completing checkout.

- `REENTRY`
  - A previously observed visitor returns after an earlier exit.