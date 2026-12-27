"""End to end through real Caddy with real certificates. Skipped without Caddy."""
import socket
import ssl
import subprocess
import threading
import time
from dataclasses import replace

import httpx
import pytest
import uvicorn
from cryptography.hazmat.primitives import serialization

from app import certs, devices, gate, gateway, seed
from app.public import create_public_app
from app.web import create_app

from .conftest import PASSWORD

pytestmark = pytest.mark.skipif(not gateway.find_caddy(), reason="Caddy is not installed")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def stack(settings, tmp_path):
    folder = tmp_path / "certs dir"  # a space, as in many Windows paths
    certs.create_ca(folder, ["localhost", "127.0.0.1"])
    certs.create_server(folder, ["localhost", "127.0.0.1"])
    app_port, https_port, public_app_port, public_port = (free_port() for _ in range(4))
    settings = replace(settings, https_port=https_port, public_port=public_port)
    seed.seed(settings, lead_count=5)

    certificate, key, _password = certs.create_device(folder, "laptop")
    with devices.open_database(settings)() as db:
        devices.register(db, settings.audit_key, devices.fingerprint_of(certificate),
                         "laptop", "manager")
        db.commit()
    (folder / "laptop.key").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))

    servers = [uvicorn.Server(uvicorn.Config(a, port=p, proxy_headers=False, log_level="warning"))
               for a, p in ((create_app(settings), app_port),
                            (create_public_app(settings), public_app_port))]
    threads = [threading.Thread(target=s.run, daemon=True) for s in servers]
    for thread in threads:
        thread.start()
    caddy = subprocess.Popen(gateway.command(gateway.find_caddy()),
                             env=gateway.environment(settings, folder, app_port, public_app_port),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def client(with_certificate=True, host="localhost", folder=folder):
        context = ssl.create_default_context(cafile=str(tmp_path / "certs dir" / "ca.crt"))
        if with_certificate:
            context.load_cert_chain(folder / "devices" / "laptop.crt", folder / "laptop.key")
        return httpx.Client(base_url=f"https://{host}:{https_port}", verify=context,
                            trust_env=False)

    try:
        for _ in range(100):
            try:
                client().get("/login")
                break
            except httpx.TransportError:
                time.sleep(0.1)
        yield client, settings, app_port, tmp_path
    finally:
        caddy.terminate()
        caddy.wait(timeout=10)
        for server, thread in zip(servers, threads):
            server.should_exit = True
            thread.join(timeout=10)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1"])
def test_registered_certificate_works(stack, host):
    client = stack[0](host=host)
    response = client.post("/login", data={"username": "manager", "password": PASSWORD},
                           headers={"Origin": str(client.base_url).rstrip("/")})
    assert response.status_code == 303
    assert "Secure" in response.headers["set-cookie"]
    assert client.get("/leads").status_code == 200


def test_no_certificate_is_refused_even_with_forged_headers(stack):
    client, settings = stack[0](with_certificate=False), stack[1]
    with devices.open_database(settings)() as db:
        real = db.get(devices.Device, 1).fingerprint
        db.commit()
    forged = {gate.FINGERPRINT_HEADER: real, gate.IP_HEADER: "127.0.0.1",
              gate.SECRET_HEADER: settings.proxy_secret}
    for headers in ({}, forged):
        response = client.get("/login", headers=headers)
        assert response.status_code == 403
        assert gate.REASONS["no_certificate"] in response.text


def test_revoked_certificate_is_refused_on_the_next_request(stack):
    client, settings = stack[0](), stack[1]
    assert client.get("/login").status_code == 200
    devices.main(["revoke", "1"], settings)
    assert gate.REASONS["revoked_device"] in client.get("/login").text


def test_certificate_from_another_authority_fails_the_handshake(stack):
    client, tmp_path = stack[0], stack[3]
    other = tmp_path / "other"
    certs.create_ca(other, ["localhost"])
    _certificate, key, _password = certs.create_device(other, "laptop")
    (other / "laptop.key").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    with pytest.raises(httpx.TransportError):
        client(folder=other).get("/login")


def test_going_around_caddy_is_refused(stack):
    app_port = stack[2]
    response = httpx.get(f"http://127.0.0.1:{app_port}/login", trust_env=False,
                         headers={gate.IP_HEADER: "127.0.0.1"})
    assert gate.REASONS["no_gateway"] in response.text


def test_app_listens_only_on_this_computer():
    from app import run
    import inspect
    assert 'host="127.0.0.1"' in inspect.getsource(run)


def test_public_site_works_without_a_certificate_but_leads_nowhere(stack):
    client, settings = stack[0](with_certificate=False), stack[1]
    public = f"https://localhost:{settings.public_port}"
    assert client.get(f"{public}/").status_code == 200
    sent = client.post(f"{public}/chat", data={"contact": "+91 00000 00001", "text": "hi",
                                                 "consent": "yes"})
    assert sent.status_code == 200
    # Naming the office site while connected to the public port changes nothing.
    office = {"Host": f"localhost:{settings.https_port}"}
    for path in ("/login", "/leads", "/leads/1", "/review", "/audit"):
        for headers in ({}, office):
            assert client.get(f"{public}{path}", headers=headers).status_code == 404
