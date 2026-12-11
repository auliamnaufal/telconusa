import os
import sys
from pathlib import Path

# Secret dan basis data uji diatur sebelum `shared.config` dan `app.database` diimpor.
os.environ["JWT_SECRET"] = "test-jwt-secret-for-hrm-tests-0123456789"
os.environ["HMAC_WEBHOOK_SECRET"] = "test-hmac-secret-for-hrm-tests-0123456789"
os.environ["DATABASE_URL"] = "sqlite://"

API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_DIR.parent))
sys.path.insert(0, str(API_DIR))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from shared.auth import create_access_token  # noqa: E402
from shared.events import build_envelope, sign_payload  # noqa: E402
from shared.service_auth import create_service_token  # noqa: E402

from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed_all  # noqa: E402


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    db = factory()
    seed_all(db)
    db.commit()
    db.close()
    yield factory
    engine.dispose()


@pytest.fixture
def db(session_factory):
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(session_factory):
    def _get_db():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _get_db
    # Tanpa `with`: lifespan (relay outbox) tidak dijalankan.
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def user_headers():
    def _make(role: str, sub: str) -> dict:
        return {"Authorization": "Bearer " + create_access_token({"sub": sub, "role": role, "name": "Tester"})}
    return _make


@pytest.fixture
def service_headers():
    def _make(service: str = "crm", scopes=("employees:read",)) -> dict:
        return {"Authorization": "Bearer " + create_service_token(service, list(scopes))}
    return _make


@pytest.fixture
def send_event(client):
    def _send(event_type: str, data: dict, correlation_id: str = "TKT-000001", signed: bool = True):
        envelope = build_envelope(event_type, "crm", correlation_id, data)
        body = envelope.model_dump_json().encode()
        headers = {"Content-Type": "application/json"}
        if signed:
            headers["X-TelcoNusa-Signature"] = sign_payload(body)
        return client.post("/internal/events", content=body, headers=headers), envelope.event_id
    return _send
