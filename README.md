# EduCRM

CRM for admission counsellors. Synthetic data only. Needs Python 3.10 or newer.

## Start (macOS / Linux)

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m app.setup_env
.venv/bin/python -m app.seed
.venv/bin/python -m app.run
```

## Start (Windows PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m app.setup_env
.venv\Scripts\python -m app.seed
.venv\Scripts\python -m app.run
```

Open http://127.0.0.1:8000. The seed command prints the demo logins.

## Other commands

Use the same Python as above (`.venv/bin/python` or `.venv\Scripts\python`).

- Tests: `python -m pytest`
- Check the audit chain: `python -m app.verify_audit`
- Wipe and reseed: `python -m app.seed --reset`
