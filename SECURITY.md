# Security

**Goal:** a counsellor can do the job without being able to carry the student list away.

| Threat | Control |
|---|---|
| Reading contacts on screen, in page source or in links | The server masks phone and email before a page is made. Full values never reach the browser. |
| Logging in from home or a personal phone | The office address and a registered device certificate are checked on every request, before login. A lost computer is revoked at once. |
| Copying the list | No export. 30 different students and 8 different lists per person per hour; more is refused and logged. |
| Opening other people's students | Every query is limited by role on the server. A refusal does not say whether the record exists. |
| A student or colleague typing a number into a message | Numbers and emails are removed before a message is stored, sent or shown. |
| A stolen database file | Phone and email are encrypted; matching uses keyed hashes; passwords use Argon2. The key is in `.env`, not in the database. Names, courses and messages are **not** encrypted. |
| Shared or leaked staff passwords | Only the manager adds people and sets roles. One-time passwords must be changed at first use. Resetting or switching off an account signs it out at once. |
| Hiding what was done | The audit log records IDs only, refuses edits, and is hash-chained with a key. `python -m app.verify_audit` finds changes and gaps. |
| The public site being used to read data | It is a separate process whose database connection can only insert. It answers everyone the same way. |
| Contacting someone who said no, or a minor | STOP in plain English, Hinglish or Hindi blocks every channel. Under-18s wait for guardian consent. |
| Forms sent from other sites, injected scripts | Same-origin check on every change, strict content policy, no outside files. |

## What we cannot stop

- **Photographs and memory.** A watermark names the user, computer and time on each
  student record. It discourages, no more.
- **Slow copying within the limits.** Someone patient can note names, never full
  numbers. The log shows who viewed what.
- **Numbers split** across messages, hidden in words or in other languages may pass
  the filter. The filter also removes some harmless long numbers.
- **What a student says on a call.** A real call can always be used to ask for a number.
- **An administrator of the server.** They have the keys and the database, can issue
  certificates, and could rewrite the log. Noting the latest hash elsewhere
  (`--expect-head`) exposes a rewrite or a cut-off end.

## Gaps to close before real use

- No lockout after repeated wrong passwords (failures are logged), and no second factor.
- Any staff account works on any registered computer.
- An expired or foreign certificate is refused by Caddy, so it is not in our log.
- The device key can be copied by someone with full control of an office computer.
  Company-managed computers with hardware-held keys would prevent that.
- Keys are in a file, not a key vault, and there is no routine for changing them.
- No independent security test has been done.
