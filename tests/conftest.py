"""Shared pytest fixtures: an in-memory DB and a TestClient.

Each test gets a fresh in-memory SQLite database so tests are isolated and
fast, with no on-disk state to clean up.
"""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from server.db.session import get_session
from server.main import create_app
from server.models.db_models import Base


@pytest.fixture
def session_factory() -> sessionmaker:
    """A sessionmaker bound to a shared in-memory SQLite engine."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,  # keep one connection so :memory: persists
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def db_session(session_factory: sessionmaker) -> Iterator[Session]:
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(session_factory: sessionmaker) -> Iterator[TestClient]:
    """A TestClient whose DB dependency is overridden to the in-memory DB."""
    app = create_app()

    def _override() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = _override
    with TestClient(app) as c:
        yield c


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_port(host: str, port: int, timeout: float = 10.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with socket.create_connection((host, port), 0.3):
                return True
        except OSError:
            time.sleep(0.1)
    return False


@pytest.fixture
def mqtt_broker() -> Iterator[tuple[str, int]]:
    """Run an in-process MQTT broker (amqtt) for the duration of a test.

    Skips the test if amqtt is not installed so the rest of the suite still
    runs in minimal environments.
    """
    amqtt_broker = pytest.importorskip("amqtt.broker")
    host, port = "127.0.0.1", _free_port()
    cfg = {
        "listeners": {"default": {"type": "tcp", "bind": f"{host}:{port}"}},
        "sys_interval": 0,
        "auth": {"allow-anonymous": True},
    }

    def _run() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        broker = amqtt_broker.Broker(cfg, loop=loop)
        loop.run_until_complete(broker.start())
        loop.run_forever()

    threading.Thread(target=_run, daemon=True).start()
    assert _wait_port(host, port), "MQTT broker did not start"
    yield host, port
