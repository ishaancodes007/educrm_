"""Create .env with fresh random keys, or add new settings to an old one:
python -m app.setup_env"""
import secrets

from cryptography.fernet import Fernet

from .config import ROOT


def add_missing(target, values) -> None:
    """Keep existing keys (they decrypt the database); append what a new stage needs."""
    text = target.read_text(encoding="utf-8")
    have = {line.partition("=")[0] for line in text.splitlines()}
    new = {"PROXY_SECRET": values["PROXY_SECRET"], "ALLOWED_IPS": "127.0.0.1,::1",
           "LIST_PAGES_PER_HOUR": "8", "HTTPS_PORT": "8443",
           "PUBLIC_PORT": "8444", "PUBLIC_POSTS_PER_HOUR": "10",
           "PUBLIC_POSTS_PER_HOUR_TOTAL": "300", "SIMULATOR": "true",
           "OFFICE_NAME": "Admissions office", "COURSES": "",
           "LOGIN_TRIES": "5", "LOGIN_TRIES_DEVICE": "15", "LOGIN_LOCK_MINUTES": "15",
           "EMAIL_ADDRESS": "", "EMAIL_PASSWORD": "", "SMTP_HOST": "smtp.gmail.com",
           "SMTP_PORT": "465", "IMAP_HOST": "imap.gmail.com", "IMAP_PORT": "993",
           "EMAIL_ALLOWLIST": "", "EMAIL_TEST_STUDENT": "",
           "AI_MODEL": "", "AI_URL": "http://127.0.0.1:11434", "AI_SECONDS": "120"}
    added = [f"{name}={value}" for name, value in new.items() if name not in have]
    if added:
        target.write_text(text.rstrip("\n") + "\n" + "\n".join(added) + "\n", encoding="utf-8")
        print(f"Added to .env: {', '.join(line.partition('=')[0] for line in added)}")
    else:
        print(".env already exists; left unchanged.")


def main() -> None:
    target = ROOT / ".env"
    values = {
        "ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "HASH_KEY": secrets.token_urlsafe(32),
        "AUDIT_KEY": secrets.token_urlsafe(32),
        "DEMO_PASSWORD": secrets.token_urlsafe(12),
        "PROXY_SECRET": secrets.token_urlsafe(32),
    }
    if target.exists():
        add_missing(target, values)
        return
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        name = line.partition("=")[0]
        if name in values:
            lines[index] = f"{name}={values[name]}"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Wrote .env with new keys. Keep it private.")


if __name__ == "__main__":
    main()
