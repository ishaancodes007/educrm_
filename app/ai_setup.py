"""Choose the AI model for this computer: python -m app.ai_setup

Looks at the memory, checks that Ollama and the model are here, and saves the
choice in .env. `python -m app.ai_setup off` hides the AI buttons.
"""
import ctypes
import os
import sys

import httpx

from .ai import check_settings
from .config import load_settings
from .mail_setup import save

# (memory in GB, model, download in GB), from Ollama's library in December 2026
CHOICES = [(15, "gemma4:e2b", 7.2), (7, "qwen3.5:4b", 3.4), (0, "qwen3.5:2b", 2.7)]


def memory_gb() -> float:
    if os.name != "nt":
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong) for name in ("total", "b", "c", "d", "e", "f", "g")]
    status = Status(length=ctypes.sizeof(Status))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.total / 2**30


def choose(gb: float) -> tuple[str, float]:
    return next((model, size) for least, model, size in CHOICES if gb >= least)


def main(argv=None) -> int:
    args, settings = argv if argv is not None else sys.argv[1:], load_settings()
    if args == ["off"]:
        save({"AI_MODEL": ""})
        print("The AI buttons are hidden. Restart EduCRM.")
        return 0
    gb = memory_gb()
    model, size = (args[0], None) if args else choose(gb)
    print(f"This computer has {gb:.0f} GB of memory. Model: {model}"
          + (f", a download of about {size} GB." if size else "."))
    from dataclasses import replace
    check_settings(replace(settings, ai_model=model))
    try:
        reply = httpx.get(f"{settings.ai_url}/api/tags", trust_env=False, timeout=5)
        installed = {m["name"] for m in reply.json()["models"]}
    except (httpx.HTTPError, ValueError, KeyError):
        print("Ollama is not running. Install it from ollama.com, start it, and run this again.")
        return 1
    if model not in installed and f"{model}:latest" not in installed:
        print(f"The model is not here yet. Run this, then run this command again:\n\n  ollama pull {model}")
        return 1
    save({"AI_MODEL": model})
    print("Saved in .env. Restart EduCRM: the student page now has Sum up and Draft a reply.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
