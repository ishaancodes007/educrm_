# Setting up and running EduCRM

The short version is in [README.md](../README.md). Run every command in the project folder.

Needs Python 3.10+ and [Caddy](https://caddyserver.com/docs/install) 2.8+.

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

## Demo logins

`counsellor1` to `counsellor6`, `lead1`, `lead2` and `manager`. All share the password
that `app.seed` prints; it is also `DEMO_PASSWORD` in `.env`.

## Use your own staff instead of the demo ones

Stop the app, then:

```powershell
.venv\Scripts\python -m app.new_office
```

It copies the old database to a backup file, starts an empty CRM and asks for the
manager's name, username and password. Registered computers stay registered. The
manager then adds everyone else under **Staff**, choosing each person's role and team.
Each person gets a one-time password and must choose their own at the first sign-in.

Add students under **Walk-in**, or let them write through the public site. In `.env`,
`OFFICE_NAME` sets the name shown to staff and students, and `COURSES` your courses,
separated by semicolons. Restart after a change. To go back to the demo:
`python -m app.seed --reset`, which wipes the current data.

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

- **Simulator** (in the CRM) plays the student: pick a channel and a student ID.
- Seeded student N has the phone `00000` followed by N in five digits: student 7 is
  `00000 00007`. Use it in the public web chat to reach that student's timeline.
- New people go to the counsellor with the fewest open students.
- Team leads and the manager sort unclear messages in the **Review queue**.
- Set `SIMULATOR=false` in `.env` to remove the simulator.

## Upgrading from an earlier stage

Copy `.env`, `educrm.db` and the `certs` folder into the new code folder, then
run the `pip install` and `app.setup_env` steps. The installed certificate and
the login password keep working, and old leads are upgraded at the first start.

**For the demo,** load fresh data instead, which includes overdue students and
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

- Manager, in the app: **Security** lists devices, revokes them and shows refused attempts.
- Command line: `python -m app.devices list`, `revoke ID`, `restore ID`.
- After `seed --reset`, register an existing certificate again:
  `python -m app.devices register certs/devices/laptop.crt --name laptop --owner manager`
- `ALLOWED_IPS` in `.env` lists who may connect. Restart after a change.
- New Wi-Fi address: run `python -m app.certs init` again and restart.

## Real email

Without this, email is simulated and says so. You need two mailboxes: a **new** one made
only for EduCRM, and one of your own to play the student. For the new Gmail account, turn
on 2-step verification and make an app password at myaccount.google.com/apppasswords.
Stop the app, then:

```powershell
.venv\Scripts\python -m app.mail_setup
.venv\Scripts\python -m app.mail_setup student 1
```

The first asks for the new address and its app password, and tries them. The second gives
student 1 (Rohit) your own address. Real email goes **only** to addresses on that list
(`EMAIL_ALLOWLIST` in `.env`), never to the made-up students. Start the app again. New
mail is read every 20 seconds. `python -m app.mail_setup off` goes back to simulated.

## AI drafts

Without this, the two AI buttons are not shown and everything else works. Install
[Ollama](https://ollama.com/download), stop the app, then:

```powershell
.venv\Scripts\python -m app.ai_setup
```

It checks for 7 GB of memory or more, names the model and tells you the one command that
downloads it (about 5 GB). Run it again after the download to save the choice, then
start the app. The student page now has **Sum up** and **Draft a reply**. The facts come
from the **Course sheet**, which the manager edits. `python -m app.ai_setup off` hides
the buttons again.

## Automatic messages, attention and promises

- A thank-you to new students and a follow-up after silence go out by themselves. The
  manager switches each rule on or off under **Automatic messages**. Nothing goes to
  somebody who said STOP or an under-18 without consent. Follow-ups go in office hours only.
- The attention list uses the rules in `app/attention.py`, and shows the reason each time.
- **Promises** on the student page: a discount or fee waiver waits for a team lead.
- **Cost of a seat** on the manager's page works out the cost for your own numbers.

## Locked out

After 5 wrong passwords a username is refused for 15 minutes; after 15, the computer is.
The manager lifts a lock under **Staff** or **Security**. If the manager is locked out:

```powershell
.venv\Scripts\python -m app.lockout manager
```

Add `--new-password` if the password is forgotten too.

## Checks

- Tests: `python -m pytest` (the end-to-end ones are skipped without Caddy)
- Audit chain: `python -m app.verify_audit`
- Break-in test: `python -m app.break_in`
