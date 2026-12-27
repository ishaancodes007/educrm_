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
  synthetic emails use `mail.example` (`.example` is reserved by RFC 2606).
- Free-text fields added later (notes, messages) must be scrubbed of phone
  numbers and emails before they are rendered or logged.

## EduCRM INTERFACE RULES

Product: a CRM for admission counsellors in one office.
Direction: an admissions register. One white sheet, ruled rows, a time margin on
the left of every row. Bottle green for actions; red only for overdue, blocked
or failed.

ALWAYS
- Use the CSS variables in `app/static/tokens.css`. Never add a new hex colour.
- Anek Latin and Anek Devanagari, tabular figures.
- Build lists from the register row.
- Corners 3px on buttons and fields, 0 elsewhere.
- One green button per area. Label = verb + object ("Call Rohit").
- Sentence case. On screen say "student", never lead, contact or prospect.
- Build the loading, empty, error and no-access states.
- Everything works from the keyboard, with visible focus.
- Channels have an icon and a word.
- Mask contacts on the server.
- Use the seed data: realistic names, courses and rupee amounts.

NEVER
- Gradients, glass or blur, glow, gradient text, purple or indigo.
- Cards in a grid, shadows on static content, pill badges.
- Greeting banners, statistic tiles, "AI insights".
- Emoji, small capitals above headings, arrows after button text.
- Hover lift, fade-in, shimmer, confetti.
- Buttons without a working action, "coming soon".
- Marketing words.

BEFORE WRITING A SCREEN, state three lines: who uses it and their question; the
most prominent thing and why; what was left out.
AFTER: screenshot at 1366x768 and compare, remove one element, run
`sh slop.sh app README.md`.
