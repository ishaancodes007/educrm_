# EduCRM build plan

The repo is the shared record. `CLAUDE.md` holds the project rules.

## How we work

- Do only the stage asked for. Then update `STATUS.md`, commit, push and stop.
- `STATUS.md`, per stage: what was built, what was not, what is simulated,
  departures from this plan and why, and exact commands to run and test it.
- Do not edit `PLAN.md`. If something here is wrong, say so in `STATUS.md`.
- All tests must pass before pushing. Never commit `.env`, keys, certificates,
  databases or real phone numbers or emails.

## Deadline

Submission closes about 01:20 IST, Monday 28 December 2026.

| Stage | Target (IST) |
|---|---|
| 2 | Sunday 00:30 |
| 3 | Sunday 13:00 |
| 4 | Sunday 17:00 |
| 5 | Sunday 21:00 |
| Video, checks, submission | Sunday 21:00 to Monday 01:00 |

If late, cut in this order: real email and WhatsApp sending, the video
channel, device management page (keep a command-line revoke).

## Judging (out of 100)

Data security 30, one CRM for every channel 25, UI 15, ease of use 15,
cost per user 15 (15 x lowest cost / ours).

## Stage 1 (built)

Login, roles, masking, detail-view limit, hash-chained audit log, 48 tests.

## Stage 2: office devices and network

Check current Caddy documentation before configuring.

1. Close a gap from Stage 1: the lead list shows names, courses and cities
   with no cap. Limit list pages per user per hour (configurable), and log and
   refuse beyond it.
2. Caddy in front of the app over HTTPS. The app listens only on 127.0.0.1.
3. Scripts create our own certificate authority, a server certificate and
   per-device client certificates.
4. Caddy verifies a client certificate if one is given and passes the result
   to the app, overwriting any such headers sent by the client. The app must
   not trust these headers from any other source.
5. A device table (fingerprint, owner, status). Refuse any request without a
   registered, active certificate.
6. Refuse any client IP outside an allowlist in `.env`.
7. Refusals show a plain reason, no student data, and are audited.
8. Manager page to list and revoke devices, effective on the next request.
   Also a command-line way to restore access.
9. Tests: missing, unknown and revoked certificate, disallowed IP, forged
   headers, list cap.

Owner's tests: laptop with certificate works; browser without it is refused;
phone on the same Wi-Fi is refused; a revoked device is refused; an IP removed
from the allowlist is refused.

## Stage 3: gateway and one timeline

1. One gateway with a common adapter interface for call, WhatsApp, SMS, email,
   web chat, video and walk-in. Every inbound and outbound item becomes an
   interaction on the lead's timeline.
2. Call, WhatsApp, SMS, email and video start as simulators, labelled as
   simulated on screen. A simulator page produces inbound messages and calls.
3. The counsellor sends and calls by lead ID. The gateway looks up the number;
   it never reaches the browser.
4. Scrub phone numbers and emails from all free text before display or logging,
   including spaced or punctuated numbers.
5. The student-facing enquiry form and web chat run as a separate public
   surface that can only write. It serves no CRM page and returns no lead data,
   so the office-device rule stays intact. Rate-limit it.
6. Identity: a message from a number or email matching exactly one lead goes on
   that timeline. If it matches several, or conflicts, it goes to a team-lead
   review queue. Merging two records needs both phone and email to match, or
   team-lead confirmation.
7. WhatsApp: free-form replies only within 24 hours of the student's last
   message, otherwise a template. Honour opt-out on every channel.
8. Stretch, after all the above: real email (SMTP) and Meta's WhatsApp test
   number, only to recipients allowlisted in `.env`.
9. Tests for masking in the timeline, matching, the 24-hour rule, opt-out and
   the public surface being unable to read.

Owner's tests: send a WhatsApp, a call and a web chat for one student and see
one timeline; type a phone number into a message and see it blanked.

## Stage 4: workflow and roles

1. Pipeline: new, contacted, counselled, applied, paid, enrolled, dropped.
2. One-click call outcome. Every open lead has an owner and next-action date.
3. New leads are allocated to the counsellor with the fewest open leads.
   Overdue leads are flagged and can be reassigned by the team lead.
4. Counsellor home: today's follow-ups. Team lead: team pipeline, overdue,
   review queue. Manager: totals, conversion, audit, devices.
5. Capture age. For under-18s, hold outreach until a guardian consent record
   exists. Label guardian verification as simulated.
6. Record consent (what, when, how) and withdrawal.
7. Tests for permissions, allocation and the consent block.

## Stage 5: polish and submission

1. Consistent, fast UI. Most tasks in two clicks. Usable at laptop width.
2. `README.md` with setup and a Mermaid architecture diagram.
3. `SECURITY.md`, one page: threats, controls and what we cannot stop (screen
   photographs, memory, slow copying within limits, a malicious admin with
   server access).
4. `COSTS.csv`: rupees per counsellor seat per month at commercial prices, not
   free tiers. State seats, usage and taxes assumed. Give a source link and
   date for every price. Do not invent a price; mark it unknown.
5. `DEMO.md`: a three-minute script: refused device, masked lead, blocked bulk
   access, three channels on one timeline, audit verification.
6. Clean run from a fresh clone, with the synthetic seed.
