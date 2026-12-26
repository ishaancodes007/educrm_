"""Create .env with fresh random keys: python -m app.setup_env"""
import secrets

from cryptography.fernet import Fernet

from .config import ROOT


def main() -> None:
    target = ROOT / ".env"
    if target.exists():
        print(".env already exists; left unchanged.")
        return
    values = {
        "ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "HASH_KEY": secrets.token_urlsafe(32),
        "AUDIT_KEY": secrets.token_urlsafe(32),
        "DEMO_PASSWORD": secrets.token_urlsafe(12),
    }
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        name = line.partition("=")[0]
        if name in values:
            lines[index] = f"{name}={values[name]}"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Wrote .env with new keys. Keep it private.")


if __name__ == "__main__":
    main()
