# EduCRM

A CRM for admission counsellors that keeps students' contact details inside the
office. Counsellors call, message and follow up by student, and never see a full
phone number or email. **Watch me try to take a student's number out of this office.**

- **Protected:** only registered office computers can open it. Numbers are masked
  on the server, bulk viewing is refused, and every view is in a tamper-evident log.
- **One timeline:** calls, WhatsApp, SMS, email, video, web chat, enquiries and
  walk-ins for each student, in one place.
- **Next student first:** the most urgent student is already open. C calls, 1 to 5
  save the outcome, Enter opens the next one.

- **Leaks lead back to someone:** every student page and list carries a code. Type it in
  from a photo to see who had that screen open, where and when.
- **It says who needs attention, and why:** waiting for a reply, about to say STOP, applied
  and gone quiet. Plain rules, no scores.
- **AI that stays in the office:** it sums up a conversation and drafts a reply in the
  student's language, on this computer. A draft with a fee or discount that is not on the
  course sheet is thrown away. A person sends every message.
- **Promises are on record:** a discount counts only after a team lead approves it.

## Try to break in

```powershell
.venv\Scripts\python -m app.break_in
```

This plays a dishonest insider: thirteen attacks, run against the real application code on a
temporary copy with 300 synthetic students. It then searches everything the application
sent for a full number or email. It needs only the `pip install` step below: no
certificate, no Caddy, no setup.

All people, numbers, fees and conversations in it are **synthetic**. Phones start with
00000, which no Indian number does, and emails end in the reserved `.example`.

Also here: [SECURITY.md](SECURITY.md), [COSTS.csv](COSTS.csv), [DEMO.md](DEMO.md) and
[STATUS.md](STATUS.md).

## How it fits together

```mermaid
flowchart LR
  student["Student's browser"]
  subgraph office["Inside the office line"]
    pc["Office computer<br/>with device certificate"]
    caddy["Caddy<br/>HTTPS and certificate check"]
    gate["Gate<br/>address and device allowed?"]
    crm["CRM<br/>roles, limits, masking"]
    public["Public site<br/>can only insert"]
    db[("SQLite<br/>encrypted contacts,<br/>chained audit log")]
    ai["AI model on this computer<br/>optional, no tools"]
    channels["Channel gateway<br/>real email, others simulated"]
  end
  student -- "enquiry or chat, in only" --> caddy
  caddy --> public
  public -- "encrypted drop box" --> db
  pc -- "certificate and login" --> caddy
  caddy --> gate --> crm
  crm -- "masked pages only" --> pc
  crm <--> db
  crm -- "one student's cleaned text" --> ai
  ai -- "draft, checked in code" --> crm
  crm -- "course sheet file" --> public
  crm -- "student ID" --> channels
  channels -. "number would go to the provider, never to the browser" .-> student
```

## What is simulated

Calls, WhatsApp, SMS and video: nothing leaves the computer, and each item says
"simulated". Email is simulated too until you set up a mailbox (see Real email). So is checking that a guardian is really the guardian. The web form, web
chat and walk-ins are real. A real provider replaces one method, `Adapter.deliver`.

## Known limits

Nothing stops a person photographing the screen or remembering what they read. One
server, SQLite, one office. See [SECURITY.md](SECURITY.md) for the rest.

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
