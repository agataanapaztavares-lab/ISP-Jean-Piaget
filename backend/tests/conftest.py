"""Fixtures de teste com base SQLite isolada (sem tocar na base de demonstração)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def db_engine(tmp_path):
    db_file = tmp_path / "test_isp_rh.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(bind=engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def db_session(db_engine):
    Session = sessionmaker(bind=db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with Session() as session:
        yield session


@pytest.fixture()
def client(db_engine, db_session, monkeypatch, tmp_path):
    from app.routers import auth as auth_router, documents as documents_router, personnel as personnel_router

    # Anexos de teste nunca são gravados no armazenamento de demonstração
    test_storage = tmp_path / "storage"
    test_storage.mkdir(exist_ok=True)
    monkeypatch.setattr(documents_router, "STORAGE_DIR", test_storage)
    monkeypatch.setattr(personnel_router, "STORAGE_DIR", test_storage)

    # Token de bootstrap determinístico apenas no ambiente de teste
    monkeypatch.setattr(auth_router, "get_or_create_bootstrap_token", lambda: "test-bootstrap-token-123456")
    monkeypatch.setattr(auth_router, "rotate_bootstrap_token", lambda: "test-bootstrap-token-rotated")

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture()
def admin_token(client):
    resp = client.post("/api/auth/bootstrap", json={
        "bootstrap_token": "test-bootstrap-token-123456",
        "username": "admin_teste",
        "full_name": "Administrador de Teste",
        "email": "admin.teste@isp-demo.org",
        "password": "SenhaFicticiaLonga2026!",
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["access_token"]


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}
