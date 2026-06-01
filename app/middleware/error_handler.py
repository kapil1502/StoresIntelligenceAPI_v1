import json
import logging

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger("store_intelligence")


async def db_exception_handler(request: Request, exc: SQLAlchemyError):
    trace_id = getattr(request.state, "trace_id", "unknown")
    logger.error(
        json.dumps(
            {
                "trace_id": trace_id,
                "error": "database_failure",
                "detail": str(exc),
            }
        )
    )
    return JSONResponse(
        status_code=503,
        content={
            "error": "Service Unavailable",
            "detail": "Database overloaded or unavailable",
            "trace_id": trace_id,
        },
    )


async def generic_exception_handler(request: Request, exc: Exception):
    trace_id = getattr(request.state, "trace_id", "unknown")
    logger.error(
        json.dumps(
            {
                "trace_id": trace_id,
                "error": "internal_error",
                "detail": str(exc),
            }
        )
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal Server Error",
            "detail": "An unexpected error occurred",
            "trace_id": trace_id,
        },
    )
