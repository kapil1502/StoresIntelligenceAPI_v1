import uuid

from app.database import SessionLocal


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_trace_id() -> str:
    return str(uuid.uuid4())
