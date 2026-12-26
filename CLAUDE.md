# EduCRM

A CRM for admission counsellors, built for a hackathon. We work in stages:
do only the stage asked for, then stop and report.

## Rules (apply to every stage)

- **Stack:** Python, FastAPI, SQLAlchemy, SQLite, Jinja2, HTMX (served locally,
  no CDN). Keep it simple enough to explain in a Q&A.
- **Full phone numbers and emails never reach the browser:** not in HTML, JSON,
  URLs, logs or error messages. Mask on the server.
- **Every permission check happens on the server.**
- **Synthetic data only,** with phone numbers that cannot belong to anyone.
- **Secrets live in `.env`,** which is gitignored. Keep `.env.example` up to date.

## Stages

1. Data model, seed, login, role-based access, lead list and detail, view rate
   limit, hash-chained audit log, tests.
2. Office device certificate + IP allowlist via Caddy.
3. Channel gateway and one student timeline.
4. Pipeline, allocation, role views.
5. UI polish and submission documents.

## Working notes

- Check the user's operating system before giving commands.
- Run tests: `python -m pytest`
- All lead queries go through `app/access.py`. Templates get masked strings,
  never decrypted values.
- Synthetic phones are `+91 00000 NNNNN` (no Indian number starts with 0);
  synthetic emails use `example.com` (reserved by RFC 2606).
- Free-text fields added later (notes, messages) must be scrubbed of phone
  numbers and emails before they are rendered or logged.
