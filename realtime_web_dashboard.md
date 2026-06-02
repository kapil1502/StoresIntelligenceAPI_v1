Here is the complete implementation strategy for the **Live Dashboard (Part E)** formatted cleanly in Markdown, ready to be added to your repository documentation or used as a guide for your implementation.

---

# Real-Time Dashboard Implementation Strategy (Part E)

To secure the **+10 bonus points** for Part E, the system must demonstrate a genuine, real-time connection between the video detection layer and the API analytics surface. A pure batch-processing script that dumps data into a database after video execution does not meet the "live update" criteria.

This strategy maps out an **asynchronous, event-driven architecture** utilizing **FastAPI WebSockets** for a reactive Web UI dashboard.

---

## 1. Architectural Blueprint

Instead of introducing heavy message brokers (like Kafka or RabbitMQ) that overcomplicate a 48-hour challenge window, use an integrated **FastAPI WebSocket Broadcaster** architecture.

```
┌─────────────────────────┐
│ pipeline/detect.py      │ (Emits frames sequentially)
└────────────┬────────────┘
             │
             │ HTTP POST (Real-time frame loop)
             ▼
┌─────────────────────────┐
│ app/main.py             │
│ (POST /events/ingest)   │
└────────────┬────────────┘
             │
             ├─► [Database Storage / Upsert] (Idempotency check)
             │
             └─► [WebSocket Connection Manager]
                         │
                         │ Broadcast Event Stream (JSON)
                         ▼
             ┌─────────────────────────┐
             │ app/templates/index.html│
             │ (Live Web UI Dashboard) │
             └─────────────────────────┘

```

---

## 2. Backend Implementation: `app/main.py`

Extend your primary FastAPI application entry point to handle persistent WebSocket connections and broadcast incoming data points immediately as they hit the ingestion endpoint.

```python
import json
from typing import List
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from pydantic import BaseModel

app = FastAPI()

class ConnectionManager:
    """Manages active WebSocket connections for live broadcasting."""
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        self.active_connections.remove(websocket)

    async def broadcast(self, message: str):
        for connection in self.active_connections:
            try:
                await connection.send_text(message)
            except Exception:
                # Handle broken connections gracefully
                self.disconnect(connection)

manager = ConnectionManager()

@app.websocket("/ws/live-analytics")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            # Keep the connection alive; listen for incoming heartbeats if necessary
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)

@app.post("/events/ingest")
async def ingest_events(events: List[dict]):
    """
    Ingests event batches, handles database commits, and 
    [cite_start]broadcasts live telemetry to the dashboard client[cite: 94].
    """
    # [cite_start]1. TODO: Insert your core database insertion & deduplication logic here [cite: 94]
    
    # 2. Real-time broadcast loop
    for event in events:
        # [cite_start]Avoid broadcasting noise; focus on critical analytical markers [cite: 94]
        if event.get("event_type") in ["ENTRY", "EXIT", "BILLING_QUEUE_JOIN", "ZONE_DWELL"]:
            await manager.broadcast(json.dumps(event))
            
    return {"status": "success", "processed": len(events)}

```

---

## 3. Frontend Implementation: `app/templates/index.html`

A high-scoring, single-page dashboard built with modern Tailwind CSS and standard WebSockets. It dynamically tracks **Active Inside Visitors** and **Current Billing Queue Depth** without manual page updates.

```html
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Apex Retail - Store Intelligence Dashboard</title>
    <script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-gray-900 text-white p-8">
    <div class="max-w-7xl mx-auto">
        <header class="border-b border-gray-800 pb-4 mb-8">
            <h1 class="text-3xl font-bold text-indigo-400">⚡ Live Store Analytics</h1>
            <p class="text-sm text-gray-400 mt-1">Real-time edge event stream processing</p>
        </header>
        
        <div class="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
            <div class="bg-gray-800 p-6 rounded-lg border border-gray-700 shadow-lg">
                <h3 class="text-gray-400 font-semibold uppercase tracking-wider text-xs">Active Inside Visitors</h3>
                <p id="active-visitors" class="text-5xl font-black mt-2 text-green-400">0</p>
            </div>
            <div class="bg-gray-800 p-6 rounded-lg border border-gray-700 shadow-lg">
                <h3 class="text-gray-400 font-semibold uppercase tracking-wider text-xs">Current Billing Queue</h3>
                <p id="queue-depth" class="text-5xl font-black mt-2 text-amber-400">0</p>
            </div>
            <div class="bg-gray-800 p-6 rounded-lg border border-gray-700 shadow-lg">
                <h3 class="text-gray-400 font-semibold uppercase tracking-wider text-xs">Last Operational Feed</h3>
                <p id="last-event" class="text-md font-mono mt-4 text-indigo-300">Awaiting stream ingestion...</p>
            </div>
        </div>

        <div class="bg-gray-800 p-6 rounded-lg border border-gray-700 shadow-lg">
            <h3 class="text-gray-400 font-semibold mb-4 text-sm uppercase tracking-wider">Live Structured Event Logs</h3>
            <div id="log-container" class="h-80 overflow-y-auto font-mono text-xs bg-gray-950 p-4 rounded border border-gray-900 space-y-1.5">
                </div>
        </div>
    </div>

    <script>
        [cite_start]// Establish stateful WebSocket handshake [cite: 111]
        const ws = new WebSocket("ws://localhost:8000/ws/live-analytics");
        let activeCount = 0;

        ws.onmessage = (event) => {
            const data = JSON.parse(event.data);
            
            [cite_start]// 1. Dynamic Metric Counter Adjustments [cite: 23, 94]
            if (data.event_type === "ENTRY") activeCount++;
            if (data.event_type === "EXIT" && activeCount > 0) activeCount--;
            document.getElementById("active-visitors").innerText = activeCount;

            [cite_start]// 2. Queue Depth Tracking [cite: 23, 94]
            if (data.metadata && data.metadata.queue_depth !== null) {
                document.getElementById("queue-depth").innerText = data.metadata.queue_depth;
            }

            // 3. Last Action Telemetry Updates
            document.getElementById("last-event").innerText = `${data.event_type} [${data.visitor_id}]`;

            // 4. Real-Time Log Pipeline Rendering
            const logBox = document.getElementById("log-container");
            const newLog = document.createElement("div");
            newLog.className = "text-emerald-400 border-b border-gray-900 pb-1";
            newLog.innerText = `[${data.timestamp}] Event: ${data.event_type.padEnd(20)} | Visitor: ${data.visitor_id} | Zone: ${data.zone_id || 'MAIN_THRESHOLD'}`;
            
            logBox.appendChild(newLog);
            logBox.scrollTop = logBox.scrollHeight; // Auto-scroll to latest event
        };

        ws.onerror = (error) => {
            console.error("WebSocket Pipeline Error: ", error);
        };
    </script>
</body>
</html>

```

---

## 4. Pipeline Modification for Simulated Real-Time Ingestion

To prove the pipeline and API are genuinely connected, modify `pipeline/detect.py` to stream events frame-by-frame instead of batching them up.

Add a synchronous or asynchronous HTTP payload transfer directly inside your video frame loop:

```python
import time
import requests

# ... inside your video frame matching loop (cv2.VideoCapture) ...
while cap.isOpened():
    ret, frame = cap.read()
    if not ret:
        break
        
    # [Your YOLO + ByteTrack Processing Logic Runs Here]
    
    # Whenever an analytical event condition is satisfied, transmit immediately:
    if event_triggered:
        event_payload = {
            "event_id": str(uuid.uuid4()),
            "store_id": self.store_id,
            "camera_id": self.camera_id,
            "visitor_id": visitor_token,
            "event_type": "ENTRY",
            "timestamp": current_derived_timestamp,
            "zone_id": None,
            "dwell_ms": 0,
            "is_staff": False,
            "confidence": 0.95,
            "metadata": {"session_seq": 1}
        }
        
        # [cite_start]Fire request over to API ingestion instantly [cite: 23, 111]
        try:
            requests.post("http://localhost:8000/events/ingest", json=[event_payload], timeout=0.1)
        except requests.exceptions.RequestException:
            pass # Prevent tracking failures if the network drops slightly
            
    # [cite_start]CRITICAL: Sleep step to simulate live retail CCTV 15fps timing constraints [cite: 33, 111]
    time.sleep(1 / 15) 

```

---

## 5. Documentation Checklist for `README.md`

The acceptance gate requires clear documentation on how to operate the components. Ensure your `README.md` includes these execution lines:

```markdown
### How to Run the Live Dashboard Engine

1. [cite_start]Spin up the backend API service layer[cite: 97]:
   ```bash
   docker compose up --build

```

2. Open `app/templates/index.html` directly inside your web browser (or configure FastAPI to serve it statically at `http://localhost:8000/dashboard`).


3. Execute the computer vision pipeline to stream events from your local video files:


```bash
python pipeline/detect.py --video data/clips/store_blr_entry.mp4 --camera CAM_ENTRY_01

```



```

```