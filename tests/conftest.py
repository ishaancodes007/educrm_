import re
import shutil

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import clock, gate, seed
from app.config import Settings
from app.models import AuditEvent, Device, Lead, User
from app.web import create_app

PASSWORD = "test-password-only-123"
SECRET = "test-proxy-secret"
FINGERPRINT = "a" * 64
ENCRYPTION_KEY = Fernet.generate_key().decode()  # one per run, so the seed can be shared


def gateway_headers(fingerprint=FINGERPRINT, ip="127.0.0.1", secret=SECRET):
    """What Caddy adds to a request."""
    return {gate.SECRET_HEADER: secret, gate.IP_HEADER: ip,
            gate.FINGERPRINT_HEADER: fingerprint}


def office_client(app, headers=None, **options):
    """A client that comes through the gateway from a registered device."""
    return TestClient(app, base_url="https://testserver",
                      headers=gateway_headers() if headers is None else headers, **options)


def add_device(app, fingerprint=FINGERPRINT, name="test-laptop"):
    with app.state.sessions() as s:
        owner = s.scalar(select(User).where(User.username == "manager"))
        device = Device(fingerprint=fingerprint, name=name, owner_id=owner.id,
                        status="active", created_at=clock.now())
        s.add(device)
        s.commit()
        return device.id


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        encryption_key=ENCRYPTION_KEY,
        hash_key="test-hash-key", audit_key="test-audit-key", demo_password=PASSWORD,
        proxy_secret=SECRET, list_pages_per_hour=100,  # the cap has its own tests
    )


@pytest.fixture(scope="session")
def seeded_file(tmp_path_factory):
    """Seeding is slow, so it happens once; every test gets its own copy."""
    path = tmp_path_factory.mktemp("seed") / "seeded.db"
    seed.seed(Settings(database_url=f"sqlite:///{path.as_posix()}", encryption_key=ENCRYPTION_KEY,
                       hash_key="test-hash-key", audit_key="test-audit-key",
                       demo_password=PASSWORD), talk=False)
    return path


@pytest.fixture
def app(settings, seeded_file):
    shutil.copy(seeded_file, settings.database_url.removeprefix("sqlite:///"))
    app = create_app(settings)
    add_device(app)  # inserted directly, so it adds no audit event
    return app


@pytest.fixture
def login(app):
    """login('counsellor1') -> a client with its own session."""
    def _login(username):
        client = office_client(app, follow_redirects=False)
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
