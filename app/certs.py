"""Our own certificate authority, the server certificate and device certificates.

    python -m app.certs init [--host NAME_OR_IP ...]   (again if your Wi-Fi address changes)
    python -m app.certs device --name laptop --owner manager

Everything is written to certs/, which is gitignored. Keep ca.key private:
whoever has it can make certificates your computers will trust.
"""
import argparse
import ipaddress
import os
import re
import secrets
import socket
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from . import devices
from .config import ROOT, load_settings

CERT_DIR = ROOT / "certs"
# The CA is only allowed to vouch for this computer and private office networks,
# so a stolen CA key cannot be used to impersonate public websites.
PRIVATE_NETWORKS = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12",
                    "192.168.0.0/16", "169.254.0.0/16", "::1/128"]


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _builder(subject, issuer, public_key, days):
    now = datetime.now(timezone.utc)
    return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
            .public_key(public_key).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(days=days))
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False))


def _usage(ca: bool) -> x509.KeyUsage:
    return x509.KeyUsage(digital_signature=True, key_cert_sign=ca, crl_sign=ca,
                         content_commitment=False, key_encipherment=False, data_encipherment=False,
                         key_agreement=False, encipher_only=False, decipher_only=False)


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if os.name == "posix":
        path.chmod(0o600)


def _pem(certificate) -> bytes:
    return certificate.public_bytes(serialization.Encoding.PEM)


def _key_pem(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def lan_address() -> str | None:
    """This computer's address on the local network (no packet is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("10.255.255.255", 1))
            return probe.getsockname()[0]
        except OSError:
            return None


def default_hosts() -> list[str]:
    name = socket.gethostname().lower()
    hosts = ["localhost", "127.0.0.1", "::1"]
    if re.fullmatch(r"[a-z0-9.-]+", name):
        hosts.append(name)
    if lan_address():
        hosts.append(lan_address())
    return list(dict.fromkeys(hosts))


def _alt_name(host: str):
    try:
        return x509.IPAddress(ipaddress.ip_address(host))
    except ValueError:
        return x509.DNSName(host)


def create_ca(folder: Path, hosts: list[str]) -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    name = _name(f"EduCRM office CA {secrets.token_hex(3)}")
    permitted = [x509.IPAddress(ipaddress.ip_network(n)) for n in PRIVATE_NETWORKS]
    for host in hosts:
        entry = _alt_name(host)
        if isinstance(entry, x509.DNSName):
            permitted.append(entry)
        elif not any(isinstance(p, x509.IPAddress) and entry.value in p.value for p in permitted):
            permitted.append(x509.IPAddress(ipaddress.ip_network(entry.value)))
    certificate = (_builder(name, name, key.public_key(), 365)
                   .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                   .add_extension(_usage(ca=True), critical=True)
                   .add_extension(x509.NameConstraints(permitted, None), critical=True)
                   .sign(key, hashes.SHA256()))
    _write(folder / "ca.key", _key_pem(key))
    _write(folder / "ca.crt", _pem(certificate))


def _load_ca(folder: Path):
    if not (folder / "ca.key").exists():
        raise SystemExit("No certificate authority yet. Run: python -m app.certs init")
    return (x509.load_pem_x509_certificate((folder / "ca.crt").read_bytes()),
            serialization.load_pem_private_key((folder / "ca.key").read_bytes(), None))


def _issue(folder: Path, common_name: str, usage, extensions=()):
    ca, ca_key = _load_ca(folder)
    key = ec.generate_private_key(ec.SECP256R1())
    builder = (_builder(_name(common_name), ca.subject, key.public_key(), 365)
               .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
               .add_extension(_usage(ca=False), critical=True)
               .add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                              critical=False))
    for extension in extensions:
        builder = builder.add_extension(extension, critical=False)
    return builder.sign(ca_key, hashes.SHA256()), key, ca


def create_server(folder: Path, hosts: list[str]) -> None:
    names = x509.SubjectAlternativeName([_alt_name(h) for h in hosts])
    certificate, key, _ca = _issue(folder, "EduCRM server", ExtendedKeyUsageOID.SERVER_AUTH, [names])
    _write(folder / "server.crt", _pem(certificate))
    _write(folder / "server.key", _key_pem(key))


def create_device(folder: Path, name: str):
    """Return (certificate, key) and write NAME.p12 (to import) and NAME.crt."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", name):
        raise SystemExit("Use only letters, digits, - and _ in the device name.")
    if (folder / "devices" / f"{name}.p12").exists():
        raise SystemExit("A certificate with that name exists. Choose another name.")
    certificate, key, ca = _issue(folder, f"EduCRM device {name}", ExtendedKeyUsageOID.CLIENT_AUTH)
    password = secrets.token_urlsafe(9)
    bundle = pkcs12.serialize_key_and_certificates(
        name.encode(), key, certificate, [ca],
        serialization.BestAvailableEncryption(password.encode()))
    _write(folder / "devices" / f"{name}.p12", bundle)
    _write(folder / "devices" / f"{name}.crt", _pem(certificate))
    return certificate, key, password


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Create office certificates.")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="create the CA (once) and the server certificate")
    init.add_argument("--host", action="append", default=[], help="extra name or IP for the server")
    init.add_argument("--new-ca", action="store_true", help="replace the CA (all devices must re-enrol)")
    device = commands.add_parser("device", help="create and register a device certificate")
    device.add_argument("--name", required=True)
    device.add_argument("--owner", required=True, help="username, e.g. manager")
    args = parser.parse_args(argv)

    if args.command == "init":
        hosts = list(dict.fromkeys(default_hosts() + [h.lower() for h in args.host]))
        if args.new_ca or not (CERT_DIR / "ca.key").exists():
            create_ca(CERT_DIR, hosts)
            print("Created a new certificate authority: certs/ca.crt")
        create_server(CERT_DIR, hosts)
        print("Server certificate is valid for: " + ", ".join(hosts))
        return 0

    settings = load_settings()
    certificate, _key, password = create_device(CERT_DIR, args.name)
    with devices.open_database(settings)() as db:
        try:
            row = devices.register(db, settings.audit_key, devices.fingerprint_of(certificate),
                                   args.name, args.owner)
        except SystemExit:
            for suffix in (".p12", ".crt"):
                (CERT_DIR / "devices" / f"{args.name}{suffix}").unlink()
            raise
        db.commit()
        print(f"Registered device {row.id}: certs/devices/{args.name}.p12")
    print(f"Import password (shown once): {password}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
