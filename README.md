# EduCRM

CRM for admission counsellors. Synthetic data only. Needs Python 3.10+ and
[Caddy](https://caddyserver.com/docs/install) 2.8+.

```
browser (with device certificate) --HTTPS--> Caddy :8443 --> app 127.0.0.1:8000 --> SQLite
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

Two PowerShell windows, both in the project folder:

```powershell
.venv\Scripts\python -m app.run
```

```powershell
.venv\Scripts\python -m app.gateway
```

Restart the browser, open https://localhost:8443 and choose the
`EduCRM device laptop` certificate when asked.

## macOS / Linux

The same commands with `python3 -m venv .venv` and `.venv/bin/python`. Install
Caddy from its site, and import `certs/ca.crt` and the `.p12` with your
system's or browser's certificate manager.

## Devices and network

- Manager, in the app: **Devices** lists and revokes.
- Command line: `python -m app.devices list`, `revoke ID`, `restore ID`.
- After `seed --reset`, register an existing certificate again:
  `python -m app.devices register certs/devices/laptop.crt --name laptop --owner manager`
- `ALLOWED_IPS` in `.env` lists who may connect. Restart `app.run` after a change.
- New Wi-Fi address: run `python -m app.certs init` again, restart `app.gateway`.

## Checks

- Tests: `python -m pytest` (the end-to-end ones are skipped without Caddy)
- Audit chain: `python -m app.verify_audit`
