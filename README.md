# EduCRM

**A CRM for admission counsellors. They call, message and follow up with students
while every phone number and email address stays masked.**

A CRM is the shared record of every student who has enquired: who they are, what was
said, who looks after them and what happens next. EduCRM keeps that record inside the
office, and puts every conversation with a student on one page.

**Live demo:** https://educrm-zty2.onrender.com. It refuses you first, because your browser is
unregistered. Enter the evaluation code from the submission form to get in. The students' website is at
[/ask](https://educrm-zty2.onrender.com/ask/). After a quiet spell the first page takes a minute or two.

Built for the TAWG Creatology problem statement, NOVA '26 AI Hackathon, IIM Bangalore.

![A student's page: every channel on one timeline, contact details hidden, next action on the right](docs/images/student.png)

*Rohit typed a phone number in his email. The counsellor sees "[phone removed]".*

**Contents:** [Problem](#the-problem) · [Brief and result](#what-the-brief-asked-for) ·
[Security](#1-no-data-leaves-the-office) · [Channels](#2-one-crm-for-every-channel) ·
[Leads and pipeline](#3-lead-capture-allocation-and-pipeline) ·
[Attention and AI](#4-help-for-the-counsellor) · [Roles](#5-a-view-for-each-role) ·
[Consent](#6-consent-minors-and-promises) · [Architecture](#how-it-works) ·
[Real or simulated](#what-is-real-and-what-is-simulated) · [Cost](#cost) ·
[Run it](#run-it) · [Limits](#known-limits)

## The problem

- **Student lists walk out of the door.** Counsellors save numbers on personal phones,
  export lists and sign in from home.
- **Conversations are scattered.** Calls, WhatsApp, SMS and email sit in separate tools, so
  nobody sees the whole story and follow-ups are missed.
- **The law is changing.** The main duties of the Digital Personal Data Protection Act
  apply from 13 May 2027.

EduCRM lets a counsellor reach any student while the number stays on the office server.

## What the brief asked for

| The brief | In EduCRM |
|---|---|
| Only registered office devices on the office network | Device certificate and network address checked on every request, before sign-in |
| Contacts stay masked | Masked on the server, so the page itself holds only two digits |
| Bulk export is blocked | No export exists. 30 students and 8 list pages per person per hour |
| Every view is logged | A log that shows if any entry was changed later |
| Seven channels, one timeline, one gateway | Calls, WhatsApp, SMS, email, web chat, video and walk-ins. [Some are simulated](#what-is-real-and-what-is-simulated) |
| Lead capture and allocation | Website form, web chat, walk-ins and messages. New students go to the counsellor with the fewest open students |
| Counselling pipeline | New, Contacted, Counselled, Applied, Paid, Enrolled, or dropped |
| Role-based views | Counsellor, team lead and manager each have their own home page and permissions |

Beyond the brief: tracing a photo of the screen, a break-in test you can run, a list of who
needs attention and why, AI drafts that run inside the office, automatic messages, approval
for discounts, and a cost calculator.

## 1. No data leaves the office

**Only office computers get in.** Each has a certificate, a digital ID card for the
computer. Without it nobody reaches even the sign-in page. A lost laptop is
revoked by the manager and refused from the next click.

![A computer without a certificate is refused, and the attempt is logged](docs/images/refused.png)

**The full number stays on the server.** The page holds two digits. To call or write,
the counsellor picks the student, and the server looks up the number. Numbers
and emails typed into messages are removed too.

**Copying the list is stopped early.** There is no export. Each person can open 30 students
and 8 list pages an hour. The manager sees who opens many students and works on few.

**A photo can be traced.** No software stops a phone camera. So every student page and list
carries a faint code. The manager types it in and sees who had that screen open, on which
computer, and when.

![The manager types the code from a photo and gets the person, the computer and the time](docs/images/trace-photo.png)

**Also:** phone numbers and emails are encrypted in the database. Five wrong passwords lock
a username for 15 minutes. Every entry in the log is tied to the one before it, so
changing an old entry breaks the chain and shows.

### Try to break in

```powershell
.venv\Scripts\python -m app.break_in
```

It plays a dishonest insider: thirteen attacks on a temporary copy with 300 made-up students.
It needs only the `venv` and `pip install` commands from [Run it](#run-it). The end of its output:

```text
  6. Copy the whole list as the manager        stopped after 8 of 12 pages
  9. Steal the database file                   0 readable numbers or emails
 10. Photograph the screen                     not stopped, but the page code names Asha Menon
 12. Trick the AI into a 50% discount          draft thrown away by the checks
 13. Rewrite the log to blame someone else     event 5 has been altered

Full phone numbers and emails taken: 0 of 300
Names, courses and cities were seen, up to the hourly limits. All of it is in the log.
```

## 2. One CRM for every channel

Everything a student sends or receives goes through one gateway and lands on one timeline,
as in the first picture.

- **Matching.** A message joins a student only if exactly one student has that number or
  email. Unclear ones wait in a review queue for a team lead, which keeps histories separate.
- **WhatsApp rules.** Free replies are allowed for 24 hours after the student's last message.
  After that, only approved wording. The page shows the time left.
- **Real email, both ways.** With a mailbox connected, the counsellor writes from EduCRM and the
  student's reply appears on the timeline.
- **Stop means stop.** "STOP", "please stop messaging me" or "band karo" closes every channel. If
  the wording is unclear, a person is asked to decide.

## 3. Lead capture, allocation and pipeline

![The students' website: a short form, and courses with fees and last dates](docs/images/public-site.png)

The public website takes enquiries and chat messages. It runs apart from the CRM, and its
database connection can only add: it has no way to read student data.

A new student gets a counsellor, a stage and a date for the next action straight away. The team lead
sees late students and can move them to someone else.

![The pipeline, with days spent in each stage](docs/images/pipeline.png)

## 4. Help for the counsellor

![Today: who needs attention, with the reason, and the most urgent student already open](docs/images/today.png)

**Today** opens with the most urgent student ready. Press C to call, 1 to 5 to save the result
and Enter for the next student.

**Needs attention** names up to five students and says why, in words: waiting 33 hours for a
reply, asked about fees and got no answer, said they would apply and has not, may be asking us
to stop. These are fixed rules, and each reason is one a counsellor can check. A predictive
score would need real admission results, which a working office would have to supply.

**AI on the office computer** (optional). Two buttons on a student's page:

- **Sum up:** what they want, what was promised, what is open and the next step. Each line links
  to the message it came from.
- **Draft a reply** in the student's language: English, Hindi, Marathi or Hinglish.

The model runs on the same computer through [Ollama](https://ollama.com), so student messages
stay in the office. It sees one student's messages, without numbers or surname. It is told
to use only the course sheet that the manager keeps. Code throws away a draft with an amount,
percentage or date found neither on that sheet nor in the student's message, or with a discount
that is not on the sheet. **The AI can still be wrong, so sending is left to people.** A counsellor
reads, edits and sends.

**Automatic messages** thank a new student, follow up a missed call, and remind about a visit or a
payment. The manager switches each one on or off. They respect consent, STOP, office hours and a
limit of one a day.

![Automatic messages, with the exact wording and the limits that always apply](docs/images/automatic.png)

## 5. A view for each role

| Role | Sees | Can also |
|---|---|---|
| Counsellor | Own students | Call, write, save outcomes, record promises |
| Team lead | The team's students, late ones first | Reassign, sort unclear messages, approve discounts |
| Manager | All students, still masked | Manage staff and computers, trace photos, read the log, edit courses |

The server enforces these limits on every request.

![The manager's overview: where students stop, where they come from, what needs attention](docs/images/overview.png)

![The team lead's page: late students and how fast each counsellor answers](docs/images/team.png)

The figures are from the made-up demo data.

## 6. Consent, minors and promises

- **Consent** is stored with when and how it was given, and can be withdrawn.
- **Under-18s** can be contacted once a guardian's consent is recorded.
- **Promises** go on the student's record. A discount or fee waiver counts only after a team lead or the
  manager approves it, and a second person must do the approving.

## How it works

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
  channels -. "number goes only to the channel provider" .-> student
```

1. **Caddy**, a small web server at the door, checks the computer's certificate.
2. **The gate** checks that the computer is registered and the network address is allowed.
3. **The CRM** checks the person's role and limits, masks the contacts, writes the log and
   sends the page.
4. **The gateway** is the only part that uses a full number, and only to deliver a message.

| Part | Tool | Why |
|---|---|---|
| Application | Python, FastAPI | Small and easy to explain |
| Pages | Jinja2, HTMX | Pages are built on the server, so masking happens there |
| Database | SQLite, SQLAlchemy | One file for one office. PostgreSQL is the step up |
| Door | Caddy with our own certificates | Checks computers before the application |
| Passwords and contacts | Argon2, Fernet | Passwords are stored as one-way hashes. Contacts are encrypted |
| AI | A small model through Ollama | Runs inside the office, with no charge per use |

The main code: `app/gate.py` (door), `app/access.py` (who sees whom), `app/channels.py` (gateway),
`app/scrub.py` (removes numbers), `app/attention.py` (who needs attention), `app/ai_check.py`
(checks on the AI), `app/audit.py` (log), `app/trace.py` (photo codes).

## What is real and what is simulated

| Real | Simulated, and labelled on screen |
|---|---|
| Website form, web chat, walk-ins | Calls, WhatsApp, SMS and video |
| Email both ways, once a mailbox is connected | Email, until then |
| Device check, masking, limits, log, photo tracing | Checking that a guardian is really the guardian |
| AI drafts and summaries, once a model is installed | |
| Attention rules, automatic messages, approvals | |

A real provider for a channel replaces one method, `Adapter.deliver`. All people, numbers, fees
and conversations are made up. Phones start with 00000, which no Indian number does.

## Cost

**₹2,574 per counsellor per month with the AI server, ₹1,804 without it**, including 18% GST, for 10
counsellors. Calls are the largest part. These are commercial prices. Every price
has a source in [COSTS.csv](COSTS.csv), which also lists what was left out. The manager's
calculator works it out for other numbers.

![The cost calculator](docs/images/costs.png)

## Run it

Needs Windows, macOS or Linux with Python 3.10 or newer, and [Caddy](https://caddyserver.com/docs/install)
2.8 or newer. On Windows, in PowerShell. Open a new window after installing Caddy:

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

Then start it, and restart the browser once:

```powershell
.venv\Scripts\python -m app.start
```

- **https://localhost:8443** is the CRM. Choose the `EduCRM device laptop` certificate.
- **https://localhost:8444** is the students' website.

Demo logins: `counsellor1` to `counsellor6`, `lead1`, `lead2` and `manager`, all with the password that
`app.seed` prints. To play a student, open **Demo tool: simulator** in the menu.

[docs/SETUP.md](docs/SETUP.md) covers macOS and Linux, real email, the AI model, your own staff, lost
passwords and upgrading.

**Tests:** `python -m pytest` runs 659 automated checks. 8 are skipped where Caddy is not installed.

## Known limits

- Nothing stops a photograph or a good memory. We make copying slow and traceable.
- The person who runs the server holds the keys.
- The AI can write a wrong sentence, or take a wrong figure from the student's own message.
- One server and one office. No second factor at sign-in yet.
- No independent security test has been done.

[SECURITY.md](SECURITY.md) has the full list of threats, controls and gaps.

## Other files

[SECURITY.md](SECURITY.md): one-page security note · [COSTS.csv](COSTS.csv): cost sheet ·
[DEMO.md](DEMO.md): three-minute demo · [STATUS.md](STATUS.md): what was built and tested, stage by stage
