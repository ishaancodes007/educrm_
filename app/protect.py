"""Encryption, keyed hashes and masking for phone numbers and emails."""
import hashlib
import hmac
import re

from cryptography.fernet import Fernet


def normalize_phone(phone: str) -> str:
    """Last 10 digits, so '+91 98...' and '098...' match."""
    return re.sub(r"\D", "", phone)[-10:]


def normalize_email(email: str) -> str:
    return email.strip().lower()


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 6:
        return "******"
    return "*" * 8 + digits[-2:]


def mask_email(email: str) -> str:
    local, at, domain = email.partition("@")
    if not local or not at:
        return "***"
    return f"{local[0]}***@{domain}"


class Protector:
    def __init__(self, encryption_key: str, hash_key: str):
        self._fernet = Fernet(encryption_key)
        self._hash_key = hash_key.encode()

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode()).decode()

    def decrypt(self, value: str) -> str:
        return self._fernet.decrypt(value.encode()).decode()

    def _hash(self, kind: str, value: str) -> str:
        return hmac.new(self._hash_key, f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()

    def phone_hash(self, phone: str) -> str:
        return self._hash("phone", normalize_phone(phone))

    def email_hash(self, email: str) -> str:
        return self._hash("email", normalize_email(email))
