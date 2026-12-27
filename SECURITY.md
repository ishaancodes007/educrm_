# Security

**Goal:** a counsellor can do the job without being able to carry the student list away.
**Test it:** `python -m app.break_in` tries thirteen attacks on a temporary synthetic copy.

| Threat | Control |
|---|---|
| Reading contacts on screen, in page source or links | Masked on the server. Full phone numbers and emails never reach the browser. |
| Logging in from home or a personal phone | Office address and registered device certificate checked on every request, before login. A lost computer is revoked at once. |
| Copying the list | No export. 30 students and 8 lists per person per hour. The manager sees who opens many but works on few. |
| Photographing the screen | Student pages and lists carry the viewer's name and a code that tells the manager who, on which computer, when. |
| Opening other people's students | Every query is limited by role on the server. Refusals do not say if the record exists. |
| Typing a number into a message | Numbers and emails are removed before a message is stored, sent or shown. |
| A stolen database file | Phone and email encrypted, matching by keyed hash, passwords in Argon2, key kept outside. Names, courses and messages are **not** encrypted. |
| Guessed, shared or leaked staff passwords | 5 wrong tries refuse the username for 15 minutes, 15 refuse the computer. Switching off an account signs it out. |
| Hiding what was done | The audit log holds IDs only, refuses edits and is hash-chained with a key. `python -m app.verify_audit` finds changes. |
| Reading data through the public site | A separate process whose database connection can only insert. |
| Real email (optional) | The mail provider sees the student's address, name and messages. It goes only to listed addresses. |
| AI that leaks or is tricked | The model runs on this computer, sees one student's cleaned text without surname, and has no tools. A fee or discount not on the course sheet stops the draft. A person sends. |
| Contacting someone who said no, or a minor | STOP in English, Hinglish or Hindi blocks every channel. Under-18s wait for guardian consent. |
| Forged forms, injected scripts | Same-origin check on every change, strict content policy, no outside files. |

**The judges' evaluation copy** (`docs/LIVE.md`) holds made-up data only, and a code and a signed cookie stand in for the certificate and network check.

## What we cannot stop

- **Photographs and memory.** The code shows who took a photo, not that one was taken, and it can be cropped out.
- **Patience.** Someone who stays under the limits and warnings can note names, never full numbers.
- **Numbers split** across messages, hidden in words or in other languages may pass the filter.
- **A wrong AI sentence** without a figure can pass the checks. The counsellor must read it.
- **Calls.** A counsellor can always ask a student for the number.
- **The server's administrator** has the keys and could rewrite the log. Noting the latest hash elsewhere (`--expect-head`) exposes that.

## Gaps to close before real use

- No second factor at sign-in.
- Any staff account works on any registered computer, and its key can be copied by someone with full control of it.
- Expired or foreign certificates are refused by Caddy, so they are not in our log.
- Keys and the mail password are in a file, not a key vault. No independent security test has been done.
