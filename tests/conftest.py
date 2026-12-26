import re

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import clock, seed
from app.config import Settings
from app.models import AuditEvent, Lead, User
from app.web import create_app

PASSWORD = "test-password-only-123"


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        encryption_key=Fernet.generate_key().decode(),
        hash_key="test-hash-key", audit_key="test-audit-key", demo_password=PASSWORD,
    )


@pytest.fixture
def app(settings):
    seed.seed(settings)
    return create_app(settings)


@pytest.fixture
def login(app):
    """login('counsellor1') -> a client with its own session."""
    def _login(username):
        client = TestClient(app, follow_redirects=False)
        response = client.post("/login", data={"username": username, "password": PASSWORD})
        assert response.status_code == 303
        return client
    return _login


@pytest.fixture
def db(app):
    """Query helpers that never leave a transaction (and its lock) open."""
    class Helper:
        def leads(self):
            with app.state.sessions() as s:
                return s.scalars(select(Lead).order_by(Lead.id)).all()

        def user(self, username):
            with app.state.sessions() as s:
                return s.scalar(select(User).where(User.username == username))

        def events(self, action=None):
            with app.state.sessions() as s:
                query = select(AuditEvent).order_by(AuditEvent.id)
                if action:
                    query = query.where(AuditEvent.action == action)
                return s.scalars(query).all()
    return Helper()


@pytest.fixture
def later(monkeypatch):
    """later(minutes=61) moves the app's clock forward."""
    from datetime import timedelta
    real = clock.now

    def _later(**delta):
        monkeypatch.setattr(clock, "now", lambda: real() + timedelta(**delta))
    return _later


def listed_ids(html):
    return [int(i) for i in re.findall(r'href="/leads/(\d+)"', html)]
