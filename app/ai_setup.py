"""Choose the AI model for this computer: python -m app.ai_setup

Looks at the memory, checks that Ollama and the model are here, and saves the
choice in .env. `python -m app.ai_setup off` hides the AI buttons.
"""
import ctypes
import os
import sys
from dataclasses import replace

import httpx

from .ai import check_settings
from .config import load_settings
from .mail_setup import save

# Tried against qwen3.5:4b in December 2026: this one was faster, and it did not
# invent facts about the student. STATUS.md has the results.
MODEL, SIZE, LEAST = "gemma4:e2b-it-q4_K_M", 4.6, 7  # download and memory in GB


def memory_gb() -> float:
    if os.name != "nt":
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong) for name in ("total", "b", "c", "d", "e", "f", "g")]
    status = Status(length=ctypes.sizeof(Status))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.total / 2**30


def choose(gb: float) -> str:
    return MODEL if gb >= LEAST else ""


def main(argv=None) -> int:
    args, settings = argv if argv is not None else sys.argv[1:], load_settings()
    if args == ["off"]:
        save({"AI_MODEL": ""})
        print("The AI buttons are hidden. Restart EduCRM.")
        return 0
    gb = memory_gb()
    model = args[0] if args else choose(gb)
    if not model:
        print(f"This computer has {gb:.0f} GB of memory. The AI model needs {LEAST} or more. "
              "EduCRM works without it.")
        return 1
    print(f"This computer has {gb:.0f} GB of memory. Model: {model}"
          + (f", a download of about {SIZE} GB." if model == MODEL else "."))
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
