"""The office gate: every request must come through Caddy, from an allowed
address, with a registered and active device certificate.

Caddy does the TLS and tells the app who connected, in three headers it always
overwrites. The app believes them only when the request also carries
PROXY_SECRET, which only Caddy and the app know.
"""
import hashlib
import hmac
import ipaddress
import re
import threading
from datetime import timedelta

from sqlalchemy import select

from . import audit, clock, gate_page
from .models import Device

SECRET_HEADER = "x-educrm-proxy-secret"
IP_HEADER = "x-educrm-client-ip"
FINGERPRINT_HEADER = "x-educrm-client-fingerprint"

# With no client certificate, Caddy reports the SHA-256 of nothing.
NO_CERTIFICATE = hashlib.sha256(b"").hexdigest()

REASONS = {
    "no_gateway": "This address cannot be used directly.",
    "ip_not_allowed": "You are outside the office network.",
    "no_certificate": "This browser has no office device certificate.",
    "unknown_device": "This device is not registered.",
    "revoked_device": "This device has been revoked.",
}
HELP = {
    "no_gateway": "Open EduCRM through the office HTTPS address.",
    "ip_not_allowed": "Student records open only in the office. If you are in the office, "
                      "ask your manager to check the network allowlist.",
    "no_certificate": "Student records open only on registered office computers. "
                      "Ask your manager to set this one up.",
    "unknown_device": "Ask your manager to add it.",
    "revoked_device": "Ask your manager to restore it.",
}


def parse_allowlist(text: str) -> list:
    try:
        return [ipaddress.ip_network(item.strip(), strict=False)
                for item in text.split(",") if item.strip()]
    except ValueError:
        raise SystemExit("ALLOWED_IPS in .env has an entry that is not an IP address or range.")


def ip_allowed(address: str, networks: list) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return any(ip in network for network in networks)


def refusal_page(reason: str, reference: int | None) -> str:
    return gate_page.render(REASONS[reason], HELP[reason], reference)


class Gate:
    def __init__(self, settings, sessions):
        self.settings = settings
        self.sessions = sessions
        self.networks = parse_allowlist(settings.allowed_ips)
        self._logged = {}  # (reason, ip, fingerprint) -> (last time logged, audit event ID)
        self._lock = threading.Lock()

    def check(self, headers) -> tuple[str | None, int | None, str, int | None]:
        """Return (refusal reason or None, device ID, device name, audit event ID)."""
        ip = fingerprint = ""
        device = None
        secret = self.settings.proxy_secret
        with self.sessions() as db:
            if not secret or not hmac.compare_digest(
                    headers.get(SECRET_HEADER, "").encode(), secret.encode()):
                reason = "no_gateway"
            else:
                ip = headers.get(IP_HEADER, "")
                fingerprint = headers.get(FINGERPRINT_HEADER, "").lower()
                if not re.fullmatch(r"[0-9a-f]{64}", fingerprint) or fingerprint == NO_CERTIFICATE:
                    fingerprint = ""
                if fingerprint:
                    device = db.scalar(select(Device).where(Device.fingerprint == fingerprint))
                if not ip_allowed(ip, self.networks):
                    reason = "ip_not_allowed"
                elif not fingerprint:
                    reason = "no_certificate"
                elif device is None:
                    reason = "unknown_device"
                elif device.status != "active":
                    reason = "revoked_device"
                else:
                    reason = None
            device_id, name = (device.id, device.name) if device else (None, "")
            reference = None
            if reason:
                reference = self._last_logged((reason, ip, fingerprint))
                if reference is None:
                    # The record ID only: no IP address or anything the client typed.
                    reference = audit.append(
                        db, self.settings.audit_key, "gate.refused",
                        detail=f"{reason} device={device_id}" if device_id else reason).id
                    self._remember((reason, ip, fingerprint), reference)
            db.commit()
        return reason, device_id, name, reference

    def _last_logged(self, key) -> int | None:
        """The event for this source and reason in the past minute, so that a
        refused machine cannot flood the log."""
        with self._lock:
            last = self._logged.get(key)
        return last[1] if last and clock.now() - last[0] < timedelta(minutes=1) else None

    def _remember(self, key, event_id: int) -> None:
        with self._lock:
            if len(self._logged) > 1000:
                self._logged.clear()
            self._logged[key] = (clock.now(), event_id)
