# Newsemail

A simple, self-hosted newsletter application. Visitors create an account,
subscribe to receive news emails, and can unsubscribe at any time. The
admin can send a newsletter to all active subscribers from a dashboard.

Built with Python, Flask, and SQLite (for local development).

> ⚠️ **Never commit your `.env` file, database, Gmail App Password, or
> production secret keys.** See [Files that must never be committed](#files-that-must-never-be-committed) below.

---

## Features

- Account creation, login, logout
- View account, unsubscribe, delete account (fully removes user data)
- Admin dashboard restricted server-side to a single configured email address
- "Send News" page: emails every subscriber individually via Gmail SMTP,
  with an unsubscribe link in every email, and reports `Sent: X, Failed: Y`
- CSRF protection, hashed passwords, parameterized SQL, security headers,
  and basic rate limiting on login/signup

---

## 1. Clone the repository

```bash
git clone https://github.com/<your-username>/newsemail.git
cd newsemail
```

## 2. Create a Python virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate      # on Windows: .venv\Scripts\activate
```

## 3. Install dependencies

```bash
pip install -r requirements.txt
```

## 4. Create your `.env` file

Copy the example file and fill in real values:

```bash
cp .env.example .env
```

Then edit `.env`:

```env
FLASK_SECRET_KEY=your-long-random-secret
GMAIL_ADDRESS=youraddress@gmail.com
GMAIL_APP_PASSWORD=your-16-character-app-password
ADMIN_EMAIL=whywht030@gmail.com
FLASK_HOST=127.0.0.1
FLASK_PORT=5000
FLASK_ENV=development
DATABASE_PATH=database/newsemail.db
```

Generate a secret key with:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

## 5. Configure a Gmail App Password

Gmail will not accept your normal account password for SMTP. You need an
**App Password**:

1. Enable 2-Step Verification on the Gmail account you'll send from:
   <https://myaccount.google.com/security>
2. Create an App Password: <https://myaccount.google.com/apppasswords>
3. Copy the 16-character password into `GMAIL_APP_PASSWORD` in your `.env`
   file. Do not put it anywhere else — not in code, not in the database,
   not in JavaScript.

## 6. Run the application

```bash
python app.py
```

The database file is created automatically on first run (in the `database/`
folder, or wherever `DATABASE_PATH` points). Visit
`http://127.0.0.1:5000` in your browser.

For production, use a WSGI server such as gunicorn:

```bash
gunicorn wsgi:app --bind 0.0.0.0:8000
```

If you outgrow SQLite (e.g. multiple app instances, higher write
concurrency), migrate to PostgreSQL for production. SQLite is intended for
local development and small single-instance deployments.

---

## How to create an account

1. Go to `/signup`.
2. Enter an email and password (minimum 8 characters).
3. You're automatically logged in and subscribed to the newsletter.

## How to access the admin panel

The admin panel is **not** protected by hiding its URL. Every admin route
checks, server-side, that the logged-in user's email exactly matches the
`ADMIN_EMAIL` environment variable.

1. Create a regular account (or log in) using the exact email address set
   in `ADMIN_EMAIL`.
2. Visit `/admin`.
3. Users cannot grant themselves admin access by changing their email —
   admin identity is derived only from `ADMIN_EMAIL` at request time, never
   stored as a role on the user record.

## How to send news

1. Log in as the admin and go to `/admin`.
2. Click **Send News**.
3. Enter a subject and message, then click **Send to All Subscribers**.
4. The app emails every subscribed user individually (never CC/BCC), skips
   the admin address, includes an unsubscribe link in each email, and
   shows a summary like `Sent: 42. Failed: 2.`

## How unsubscribe works

- Every newsletter email includes a unique unsubscribe link
  (`/unsubscribe/<token>`).
- Clicking it immediately sets that user's subscription status to
  unsubscribed — no login required, since the token itself identifies the
  user.
- Logged-in users can also unsubscribe or re-subscribe from `/account`.

---

## Files that must never be committed

The `.gitignore` in this repository already excludes these, but double
check before every push:

- `.env` (real secrets)
- `*.db` / the `database/*.db` file (contains real user emails and
  password hashes)
- `__pycache__/`, `*.pyc`
- `.venv/`, `venv/`
- `instance/`, `secrets/`

Before your **first** push, verify nothing sensitive is staged:

```bash
git status
git check-ignore -v .env database/newsemail.db
```

Both files should print a match against a `.gitignore` rule. If
`git check-ignore` prints nothing for a file, it is **not** ignored — stop
and fix `.gitignore` before committing.

---

## Publishing to GitHub

```bash
git init
git add .
git status                      # confirm .env and *.db are NOT listed
git commit -m "Initial commit"
git branch -M main
git remote add origin https://github.com/<your-username>/newsemail.git
git push -u origin main
```

If you ever accidentally commit a secret, treat it as compromised:
rotate the Gmail App Password and Flask secret key immediately, then
remove the file from git history (e.g. with `git filter-repo` or the
BFG Repo-Cleaner) before pushing again.

---

## Security notes

- Passwords are hashed with Werkzeug's `generate_password_hash`
  (PBKDF2-based); plain text passwords are never stored.
- All SQL uses parameterized queries.
- CSRF tokens are required on every state-changing form.
- Admin routes re-check the logged-in user's email server-side on every
  request — the admin URL is not a secret.
- Deleting an account permanently removes that user's row (email,
  password hash, everything) from the database.
- Basic rate limiting is applied to `/login` and `/signup`.

## License

MIT — see [LICENSE](LICENSE).
