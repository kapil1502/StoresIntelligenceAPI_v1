from pathlib import Path

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

from app.websocket_manager import manager

router = APIRouter()

DASHBOARD_HTML = Path(__file__).parent.parent / "static" / "dashboard.html"


@router.get("/dashboard", response_model=None)
async def serve_dashboard():
    html_content = DASHBOARD_HTML.read_text()
    return HTMLResponse(content=html_content)


@router.websocket("/ws/live-analytics")
async def websocket_endpoint(
    websocket: WebSocket,
    store_id: str = Query(default="__all__"),
):
    await manager.connect(websocket, store_id)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket, store_id)
