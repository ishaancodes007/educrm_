# Status

## Stage 1: done

Login, roles, masking, detail-view limit, hash-chained audit log.

## Stage 2: done

### Built

- List cap: 8 different list pages per user per hour (`LIST_PAGES_PER_HOUR`),
  refusals audited.
- Caddy serves HTTPS on 8443 and asks for a client certificate
  (`verify_if_given`); the app listens on 127.0.0.1 only.
- Our own CA, server certificate and device certificates (`app/certs.py`).
- App gate (`app/gate.py`) on every request, static files included: proxy
  secret, then IP allowlist, then registered and active certificate. Refusals
  give a plain reason, no student data, and are audited.
- Forged headers: Caddy overwrites them, and the app ignores all of them
  without `PROXY_SECRET`.
- Device table, manager page to list and revoke, command line to restore.

### Tested

139 tests pass, including an end-to-end run through real Caddy
2.11.9 with real certificates, and a Chromium run of login, cap, revoke and
no-certificate. All on Linux.

On the owner's Windows laptop with Brave, the owner reported these working:
certificate login, refusal without it, revoke and restore, and refusal when the
IP is removed. The phone test was run; what the phone showed was not recorded.

### Simulated

Nothing. In the demo one laptop is both server and office device.

### Departures from the plan, and limits

- A certificate from another authority, or an expired one, is rejected by Caddy
  during the TLS handshake. The browser shows its own error: **no plain reason
  and no audit entry** (plan item 7). Missing, unregistered and revoked
  certificates and disallowed IPs do get both.
- Gate refusals are audited at most once a minute per address, certificate and
  reason, so a refused machine cannot flood the log. IP addresses are not stored.
- The list cap counts different page numbers; reopening one is free. A manager
  can still see 200 of 300 names in an hour.
- Caddy's `strict_sni_host` is off, otherwise browsers opening an IP address get
  421. Each site has its own port, so no rule can be bypassed this way (tested).
- A device's owner is a label: any user can log in on any registered device.
- The allowlist is read at startup.
- `ca.key` and `.env` sit on the server. An administrator of that machine can
  issue certificates or forge the headers. The CA is restricted to this
  computer and private network addresses.
- Restoring a revoked device is command line only.

### Run it

See `README.md`. Tests: `python -m pytest`.

### Owner's tests

1. **Laptop with certificate:** https://localhost:8443, choose the certificate,
   log in.
2. **Browser without it:** open a private window, press **Cancel** at the
   certificate prompt. Expect "did not present an office device certificate".
3. **Phone on the same Wi-Fi:** open `https://LAPTOP-IP:8443` (the address is
   printed by `app.certs init`), accept the warning. Expect "not on the office
   allowlist". Add the phone's IP to `ALLOWED_IPS` and restart to see the
   certificate refusal instead. If the phone cannot connect at all, allow the
   port (PowerShell as administrator):
   `New-NetFirewallRule -DisplayName "EduCRM" -Direction Inbound -Protocol TCP -LocalPort 8443 -RemoteAddress LocalSubnet -Action Allow`
4. **Revoked:** as manager, **Devices**, revoke the laptop, reload. Restore with
   `.venv\Scripts\python -m app.devices restore 1`.
5. **IP removed:** set `ALLOWED_IPS=192.0.2.1`, restart `app.run`, reload. Put
   `127.0.0.1,::1` back afterwards.

## Stage 3: done, except the stretch item

### Built

- Channel gateway (`app/channels.py`): one adapter interface for call, WhatsApp,
  SMS, email, video, web chat, web enquiry and walk-in. Everything in or out is
  an interaction on the lead's timeline.
- Contact is by lead ID. The server looks up the number and gives it to the
  adapter only. Sending needs the same permission as viewing and counts towards
  the 30 leads an hour.
- Scrubber (`app/scrub.py`): removes phone numbers and emails before anything is
  stored, sent or shown. Handles spaces, punctuation, other scripts' digits,
  digits in English words, and "name at site dot com".
- Public site on port 8444, a separate process with its own secret. It writes
  encrypted submissions to a drop box; SQLite refuses it every read and every
  other table. It answers "thank you" to everyone. Limits: 10 posts per address
  and 300 in total per hour.
- Identity: one clear match goes on the timeline; several matches, a conflict or
  an unknown sender go to the review queue. Leads with the same phone and email
  merge by themselves; any other merge needs a team lead (or the manager).
- WhatsApp 24-hour rule with three templates. STOP on any channel blocks all
  channels at once; START lifts it.
- `python -m app.start` runs all three processes in one window.

### Tested

233 tests pass on Linux (94 new), including real Caddy with both sites. Chromium
run of the owner's Stage 3 tests, and a Stage 2 database opened in Stage 3.

**Not tested:** Windows for this stage, including `app.start` and Ctrl+C there.

### Simulated

Call, WhatsApp, SMS, email and video, in and out: nothing leaves the computer,
and each item is labelled on screen. Web enquiry, web chat and walk-in are real.

### Not built

- Stretch item 8 (real email and Meta's WhatsApp test number). It needs the
  owner's accounts, and real recipients in a project with synthetic data only.
  A real provider would replace one method, `Adapter.deliver`.

### Departures from the plan, and limits

- Unknown senders go to the review queue, where a team lead picks the
  counsellor. Automatic allocation is Stage 4.
- A known phone with an email that differs from the one on file counts as a
  conflict, because siblings often share a parent's phone.
- Anyone can type anyone's number on the website. Such items are tagged "sender
  not verified", never open the WhatsApp window and cannot undo an opt-out, but
  a STOP typed there is obeyed.
- Web chat is one way: the site shows no replies, or it would be returning data.
- The scrubber removes any 8 or more digits in a row, so a date like 26/12/2026
  goes too. It cannot catch numbers split over several messages, spelled in
  other languages, or in a name's spelling.
- Website items are collected when a staff member next uses the CRM.
- Public limits are kept in memory and reset on restart. Refusals there go to
  the console, not the audit log, which that process cannot reach.
- The public process reads the same `.env`, so taking over that computer account
  would still expose the keys. The database lock stops bugs in the site, not that.
- Staff see the last 100 timeline items.

### Run it

```powershell
.venv\Scripts\python -m app.start
```

Tests: `.venv\Scripts\python -m pytest`

### Owner's tests

1. **One timeline:** log in as `counsellor1`. In **Simulator** send a WhatsApp
   and then a call from lead ID `1`. At https://localhost:8444 send a chat from
   `00000 00001`. Open lead 1: all three are on one timeline.
2. **Blanking:** in **Simulator**, send `call me on 98765 43210` from lead 1.
   The timeline shows `[phone removed]`.
3. **24-hour rule:** open lead 7. The WhatsApp button is off; a template works.
4. **Opt-out:** send `STOP` from lead 7, then open it: contact is blocked.
5. **Review queue:** send an enquiry from `00000 99999` on the public site, log
   in as `lead1`, and create the lead in **Review queue**.
