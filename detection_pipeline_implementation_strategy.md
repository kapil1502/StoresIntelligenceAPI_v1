Let me give you the architecture I'd actually build, edge case by edge case. This is opinionated — where the problem leaves a choice, I'll commit to one and tell you why.

## Core stack

YOLOv10m (class 0, `conf=0.1`) → ByteTrack per camera → OSNet Re-ID for identity → supervision for zones → post-process pass for POS correlation → JSONL emit. Python throughout. The non-obvious decisions are all in *how the layers talk to each other*, not the layers themselves.

## The architecture that makes edge cases tractable

The key insight: **don't try to solve identity in the detection loop.** Run detection/tracking per-camera-clip independently, emit raw tracklets to an intermediate format, then resolve identity in a second pass that sees all cameras for a store at once. This separation is what makes cross-camera dedup and re-entry solvable, because a frame-time loop fundamentally can't see the future or other cameras.

```
Pass 1 (per clip):  video → detect → track → raw tracklets + OSNet embeddings
Pass 2 (per store): all tracklets → resolve identity → emit ordered events
Pass 3 (per store): events + POS - sample transactions.csv → reclassify abandons
```

## Edge case → mechanism

**Group entry (3 enter together → 3 ENTRYs).**
`sv.LineZone` with each tracklet's anchor checked independently against the line. Because every person has a distinct ByteTrack ID, three anchors cross the tripwire = three crossing events = three ENTRYs. The failure mode is *detection* merging two people under tight NMS, not the counting logic — so the fix lives in Stage 1 (lower NMS IoU, ~0.45, so adjacent boxes survive). Use the **bottom-center** anchor, not centroid: feet separate even when torsos overlap in the doorway.

**Partial occlusion (degrade, don't fail).**
This is ByteTrack's whole job — its second association stage uses the low-confidence boxes YOLO emits at `conf=0.1`. The emitted event carries the *raw* confidence (e.g. 0.34) untouched. That's the "graceful degradation + confidence calibration" credit in one move. Critical: the suppression must be *absent at the detector*, not filtered later.

**Re-entry (same person returns → REENTRY, not second ENTRY).**
In Pass 2, when a new tracklet crosses the entry line inbound, query the person-embedding cache:
- gate by time (prior track had a confirmed EXIT, and re-entry is within a plausible window — minutes)
- cosine match above a validated threshold
- if matched → emit REENTRY, mint a *new* session `visitor_id`, link it to the persistent person embedding
- if not → emit ENTRY, new person + new session

**Cross-camera overlap (same person, two cams, same time → one session).**
Separate code path from re-entry. In Pass 2, build a time-indexed structure across cameras. If two tracklets match on embedding AND their timestamps *overlap* on *different* cameras → they're the same person seen twice concurrently → merge into one session. Re-entry is "match + temporal gap + same entry threshold"; overlap is "match + temporal overlap + different cameras." Folding these together is the #1 reviewer trap.

**Staff exclusion.**
A VLM crop-classifier on the first confident crop of each track: one call per *track*, not per frame (cheap, and good Part D material). Prompt it for uniform presence, cache the verdict on the person identity so it carries across zones and re-entries. Color histograms are too brittle across your three lighting conditions. `is_staff` errors poison every metric, so this is worth a real model.

**Billing queue buildup + abandonment.**
Define the billing polygon from `store_layout.json`. On a non-staff track entering it while occupancy > 0 → BILLING_QUEUE_JOIN with `queue_depth` = current non-staff count in polygon. ZONE_DWELL emits on a rolling 30/60/90s timer (per-track-zone timer with a last-emitted marker, reset on exit). Abandon is decided in **Pass 3**: a billing-zone exit with no POS row for that store in the next 5 minutes → reclassify as BILLING_QUEUE_ABANDON. Frame-time code never decides this.

**Empty-store periods.**
Falls out for free from per-track event generation: no tracks → no events. The discipline is just *never* emit a heartbeat/null-visitor event to "fill" silence. The API handles zero-traffic; the pipeline simply stays quiet.

## The identity model (write this down explicitly)

Three IDs, never conflated:

| Layer | Scope | Purpose |
|---|---|---|
| tracklet ID | one camera, short-lived | ByteTrack association |
| session `visitor_id` (`VIS_xxxx`) | one visit | the schema token; funnel's unit |
| person embedding | persists across exits | links REENTRY, cross-camera merge |

## Timestamp correctness (the silent killer)

Anchor each clip to a real wall-clock start (filename convention or `store_layout.json`), then derive event time from the frame's **presentation timestamp (PTS)**, not a frame counter — dropped frames make a counter drift over 20 minutes and quietly corrupt STALE_FEED and POS correlation.

## Emission

UUIDv4 `event_id`, but generate it deterministically from `hash(store, camera, track, event_type, frame)` so re-running `detect.py` is idempotent and won't double-ingest on replay. `session_seq` increments per session.

## What I would *not* do

Don't run Re-ID in the frame loop (kills throughput, sees no future). Don't use PolygonZone for entry (no direction). Don't trust the 0.85 cosine folklore — validate the threshold against `sample_events.jsonl` and tune toward whichever error (false-merge deflates counts, false-split inflates them) is cheaper for your North Star.

---

The whole design reduces to one principle: **detection is per-camera and stateless; identity and correlation are deferred to passes that can see across cameras and across time.** Every hard edge case is hard *only* if you try to solve it inside the frame loop.

Want me to write the actual code? I'd suggest starting with either the Pass-2 identity resolver (the highest-risk, highest-value component) or the full `detect.py` → tracklet skeleton. Which is more useful to you right now?