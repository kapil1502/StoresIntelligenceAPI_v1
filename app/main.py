import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.database import engine
from app.middleware.error_handler import db_exception_handler, generic_exception_handler
from app.middleware.logging_middleware import StructuredLoggingMiddleware
from app.models import Base
from app.routers import dashboard, events, health, stores
from app.services.pos_loader import load_pos_data
from app.websocket_manager import manager

logging.basicConfig(
    stream=sys.stdout,
    level=getattr(logging, settings.log_level),
    format="%(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    load_pos_data(
        engine,
        settings.pos_csv_path,
        fallback_path=settings.pos_csv_fallback,
        store_map=settings.pos_store_map,
    )
    app.state.start_time = datetime.now(timezone.utc)
    manager.set_loop(asyncio.get_running_loop())
    yield


app = FastAPI(title="Store Intelligence API", lifespan=lifespan)

# Middleware
app.add_middleware(StructuredLoggingMiddleware)

# Exception handlers
app.add_exception_handler(SQLAlchemyError, db_exception_handler)
app.add_exception_handler(Exception, generic_exception_handler)

# Routers
app.include_router(events.router, prefix="/events", tags=["events"])
app.include_router(stores.router, prefix="/stores", tags=["stores"])
app.include_router(health.router, tags=["health"])
app.include_router(dashboard.router, tags=["dashboard"])
