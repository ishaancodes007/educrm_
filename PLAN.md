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

## Stage 5: fixes, polish and submission

Target: pushed by Sunday 17:00. Commit and push after part A, then after part B,
then after part C, so that a late failure loses little.

### A. Fixes found in review (do these first)

1. Opt-out misses ordinary wording. "Please stop", "stop messaging me",
   "unsubscribe me" and "band karo" are ignored today, and contact stays open.
   Honour clear requests in English and common Hinglish. Do not opt out
   "I will stop by tomorrow" or "when do applications stop?". When unsure, flag
   the lead for the counsellor on screen and do not opt out silently.
2. The scrubber destroys useful text. "My marks are 92, 88, 95, 90",
   "Fees 45,000 / 52,000" and "26/12/2026" all become "[phone removed]". Keep
   valid dates, amounts written with thousands commas, and separated digits
   totalling fewer than 10. Still remove unbroken runs of 8 or more, and
   anything with 10 or more digits that is not a date or an amount. Five or more
   two-digit marks look like a mobile number: keep removing them, and say so in
   `STATUS.md`.
3. Add every example above as a test. All existing masking tests must still
   pass; if one must change, explain why in `STATUS.md`.

### B. Screens (UI 15 marks, ease of use 15 marks)

It works, but looks like unstyled HTML. Keep Jinja2, HTMX and one local CSS
file: no framework, no CDN, no new dependency.

1. One design system in CSS variables: one accent colour, neutral greys, clear
   button levels (primary, secondary, danger), styled inputs, cards, stage
   badges, visible focus, readable contrast.
2. Lead page in two columns. Left: the timeline, the main thing on the page,
   with a message box and channel choice above it. Right: a compact card with
   stage, next action, masked contact, then age and consent. Call is the primary
   button. After a call, the outcome buttons appear at the top.
3. The timeline shows each channel with its own icon or colour, and student and
   staff items look different. Say "simulated" once per item, in a small badge.
4. Counsellor home: the due list with a Call button on each row and counts for
   overdue and today. Calling from there must use the same permission checks and
   limits as the lead page.
5. Manager home: summary tiles, then a simple funnel by stage drawn in HTML and
   CSS, then the team table.
6. Navigation marks the current page. Put the simulator apart from the real
   tools, labelled as a demo tool.
7. Tidy the public form and web chat in the same style.
8. Screenshot every page at 1280 and 1440 pixels wide, look at them, and fix
   overlaps, clipped text and misaligned controls.

### C. Submission documents

1. `README.md` with setup and a Mermaid architecture diagram.
2. `SECURITY.md`, one page: threats, controls and what we cannot stop (screen
   photographs, memory, slow copying within limits, numbers split across words
   or messages, a malicious admin with server access).
3. `COSTS.csv`: rupees per counsellor seat per month at commercial prices, not
   free tiers. State seats, usage and taxes assumed. Give a source link and
   date for every price. Do not invent a price; mark it unknown.
4. `DEMO.md`: a three-minute script: refused device, masked lead, blocked bulk
   access, three channels on one timeline, opt-out, audit verification.
5. Clean run from a fresh clone, with the synthetic seed.
