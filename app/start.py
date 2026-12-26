"""Start everything in one window: python -m app.start  (Ctrl+C stops it all)

The CRM, the public site and Caddy still run as three separate processes.
"""
import subprocess
import sys
import time

from . import gateway
from .config import ROOT, load_settings


def main() -> int:
    settings = load_settings()
    caddy = gateway.ready()
    running = []
    try:
        for module in ("app.run", "app.public_run"):
            running.append(subprocess.Popen([sys.executable, "-m", module], cwd=ROOT))
        running.append(subprocess.Popen(gateway.command(caddy), stderr=subprocess.DEVNULL,
                                        env=gateway.environment(settings)))
        time.sleep(3)
        if all(p.poll() is None for p in running):
            print(f"\nCRM (office devices only): https://localhost:{settings.https_port}\n"
                  f"Public enquiry site:       https://localhost:{settings.public_port}\n"
                  "Press Ctrl+C to stop.\n", flush=True)
        while all(p.poll() is None for p in running):
            time.sleep(0.5)
        print("Stopping. If you did not press Ctrl+C, another copy may already be running.")
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for process in running:
            if process.poll() is None:
                process.terminate()
        for process in running:
            process.wait()


if __name__ == "__main__":
    sys.exit(main())
