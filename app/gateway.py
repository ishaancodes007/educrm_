"""Start Caddy with this project's Caddyfile: python -m app.gateway"""
import os
import shutil
import subprocess
import sys

from .certs import CERT_DIR
from .config import ROOT, load_settings
from .public import public_secret


def find_caddy() -> str | None:
    local = ROOT / ("caddy.exe" if os.name == "nt" else "caddy")
    return os.getenv("CADDY_BIN") or (str(local) if local.is_file() else shutil.which("caddy"))


def environment(settings, cert_dir=CERT_DIR, app_port: int = 8000,
                public_app_port: int = 8001) -> dict:
    """What the Caddyfile reads."""
    return {**os.environ, "PROXY_SECRET": settings.proxy_secret,
            "EDUCRM_CERTS": cert_dir.as_posix(), "HTTPS_PORT": str(settings.https_port),
            "APP_PORT": str(app_port), "PUBLIC_PORT": str(settings.public_port),
            "PUBLIC_APP_PORT": str(public_app_port),
            "PUBLIC_PROXY_SECRET": public_secret(settings)}


def command(caddy: str) -> list[str]:
    return [caddy, "run", "--config", str(ROOT / "Caddyfile"), "--adapter", "caddyfile"]


def ready() -> str:
    """The Caddy program, or a clear message about what is missing."""
    caddy = find_caddy()
    if not caddy:
        raise SystemExit("Caddy not found. Install it (see docs/SETUP.md) or set CADDY_BIN in .env.")
    if not (CERT_DIR / "server.crt").exists():
        raise SystemExit("No server certificate. Run: python -m app.certs init")
    return caddy


def main() -> int:
    settings = load_settings()
    caddy = ready()
    print(f"HTTPS gateway on https://localhost:{settings.https_port} (Ctrl+C to stop)", flush=True)
    try:
        return subprocess.call(command(caddy), env=environment(settings))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
