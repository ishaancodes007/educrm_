# Status

## Stage 1: done

Login, roles, masking, detail-view limit, hash-chained audit log.

## Stage 2: done (owner's tests on real devices still to do)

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

**Not tested:** Windows, the PowerShell certificate import, Brave's certificate
prompt, and a phone on the same Wi-Fi.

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
  421. The Caddyfile has a single site, so no rule can be bypassed this way.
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
