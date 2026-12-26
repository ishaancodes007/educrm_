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

from . import audit, clock
from .models import Device

SECRET_HEADER = "x-educrm-proxy-secret"
IP_HEADER = "x-educrm-client-ip"
FINGERPRINT_HEADER = "x-educrm-client-fingerprint"

# With no client certificate, Caddy reports the SHA-256 of nothing.
NO_CERTIFICATE = hashlib.sha256(b"").hexdigest()

REASONS = {
    "no_gateway": "This address cannot be used directly. Open EduCRM through the office HTTPS address.",
    "ip_not_allowed": "This network address is not on the office allowlist.",
    "no_certificate": "This browser did not present an office device certificate.",
    "unknown_device": "This device is not registered.",
    "revoked_device": "Access for this device has been revoked.",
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


def refusal_page(reason: str) -> str:
    # Fixed text only: nothing from the request, no student data, no links.
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><title>EduCRM: access refused</title>'
            f"<h1>Access refused</h1><p>{REASONS[reason]}</p>"
            "<p>Ask your manager to register or restore this device.</p></html>")


class Gate:
    def __init__(self, settings, sessions):
        self.settings = settings
        self.sessions = sessions
        self.networks = parse_allowlist(settings.allowed_ips)
        self._logged = {}  # (reason, ip, fingerprint) -> last time written to the audit log
        self._lock = threading.Lock()

    def check(self, headers) -> tuple[str | None, int | None]:
        """Return (refusal reason or None, device ID or None)."""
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
            device_id = device.id if device else None
            if reason and self._should_log((reason, ip, fingerprint)):
                # The record ID only: no IP address or anything the client typed.
                audit.append(db, self.settings.audit_key, "gate.refused",
                             detail=f"{reason} device={device_id}" if device_id else reason)
            db.commit()
        return reason, device_id

    def _should_log(self, key) -> bool:
        """Once a minute per source and reason, so a refused machine cannot flood the log."""
        now = clock.now()
        with self._lock:
            last = self._logged.get(key)
            if last and now - last < timedelta(minutes=1):
                return False
            if len(self._logged) > 1000:
                self._logged.clear()
            self._logged[key] = now
        return True
