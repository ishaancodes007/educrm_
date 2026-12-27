# EduCRM

CRM for admission counsellors. Synthetic data only. Needs Python 3.10+ and
[Caddy](https://caddyserver.com/docs/install) 2.8+.

```
office browser + certificate --> Caddy :8443 --> CRM 127.0.0.1:8000 ----------> SQLite
student, no certificate -------> Caddy :8444 --> public site 127.0.0.1:8001 --> drop box (insert only)
```

## Set up (Windows PowerShell)

Install Caddy once, then open a **new** PowerShell window:

```powershell
winget install CaddyServer.Caddy
```

In the project folder:

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m app.setup_env
.venv\Scripts\python -m app.seed
.venv\Scripts\python -m app.certs init
.venv\Scripts\python -m app.certs device --name laptop --owner manager
```

The last command prints an import password. Trust our certificate authority
(click **Yes** on the warning) and install the device certificate:

```powershell
Import-Certificate -FilePath certs\ca.crt -CertStoreLocation Cert:\CurrentUser\Root
$pw = Read-Host "Import password" -AsSecureString
Import-PfxCertificate -FilePath certs\devices\laptop.p12 -CertStoreLocation Cert:\CurrentUser\My -Password $pw
Remove-Item certs\devices\laptop.p12
```

## Run

```powershell
.venv\Scripts\python -m app.start
```

This starts the CRM, the public site and Caddy. Ctrl+C stops all three.
Restart the browser after installing the certificate, then open:

- https://localhost:8443: the CRM. Choose the `EduCRM device laptop` certificate.
- https://localhost:8444: the public enquiry form and web chat. If asked for a
  certificate there, something is wrong: it needs none.

To run them in separate windows: `app.run`, `app.public_run` and `app.gateway`.

## Channels

- **Simulator** (in the CRM) plays the student: pick a channel and a lead ID.
- Seeded lead N has the phone `00000` followed by N in five digits: lead 7 is
  `00000 00007`. Use it in the public web chat to reach that lead's timeline.
- New people become leads, given to the counsellor with the fewest open leads.
- Team leads and the manager sort unclear messages in the **Review queue**.
- Set `SIMULATOR=false` in `.env` to remove the simulator.

## Upgrading from an earlier stage

Copy `.env`, `educrm.db` and the `certs` folder into the new code folder, then
run the `pip install` and `app.setup_env` steps. The installed certificate and
the login password keep working, and old leads are upgraded at the first start.

For the demo, load fresh data instead, which includes overdue leads and
under-18s. This wipes the database, audit log included, so the laptop is
registered again:

```powershell
.venv\Scripts\python -m app.seed --reset
.venv\Scripts\python -m app.devices register certs\devices\laptop.crt --name laptop --owner manager
```

## macOS / Linux

The same commands with `python3 -m venv .venv` and `.venv/bin/python`. Install
Caddy from its site, and import `certs/ca.crt` and the `.p12` with your
system's or browser's certificate manager.

## Devices and network

- Manager, in the app: **Devices** lists and revokes.
- Command line: `python -m app.devices list`, `revoke ID`, `restore ID`.
- After `seed --reset`, register an existing certificate again:
  `python -m app.devices register certs/devices/laptop.crt --name laptop --owner manager`
- `ALLOWED_IPS` in `.env` lists who may connect. Restart after a change.
- New Wi-Fi address: run `python -m app.certs init` again and restart.

## Checks

- Tests: `python -m pytest` (the end-to-end ones are skipped without Caddy)
- Audit chain: `python -m app.verify_audit`
