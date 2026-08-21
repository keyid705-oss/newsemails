"""
Newsemail - a simple, self-hosted newsletter application.

Run locally:
    python app.py

Run in production (example):
    gunicorn wsgi:app
"""

import os
import re
import sqlite3
import secrets
import smtplib
import time
import logging
from contextlib import closing
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from functools import wraps

from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, g, abort
)
from flask_wtf import CSRFProtect
from flask_wtf.csrf import CSRFError
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.security import generate_password_hash, check_password_hash
from email_validator import validate_email, EmailNotValidError
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

FLASK_SECRET_KEY = os.environ.get("FLASK_SECRET_KEY")
if not FLASK_SECRET_KEY:
    # Falls back to a random per-process key so local dev never crashes,
    # but sessions will not persist across restarts. Production deployments
    # MUST set FLASK_SECRET_KEY in the environment.
    FLASK_SECRET_KEY = secrets.token_hex(32)
    logging.warning(
        "FLASK_SECRET_KEY not set in environment. Using a temporary random "
        "key for this process. Set FLASK_SECRET_KEY in your .env file for "
        "persistent sessions."
    )

GMAIL_ADDRESS = os.environ.get("GMAIL_ADDRESS", "")
GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "").strip().lower()

DATABASE_PATH = os.environ.get(
    "DATABASE_PATH", os.path.join(BASE_DIR, "database", "newsemail.db")
)

FLASK_HOST = os.environ.get("FLASK_HOST", "127.0.0.1")
FLASK_PORT = int(os.environ.get("FLASK_PORT", "5000"))
FLASK_ENV = os.environ.get("FLASK_ENV", "production")

EMAIL_SEND_DELAY_SECONDS = float(os.environ.get("EMAIL_SEND_DELAY_SECONDS", "1.0"))

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

app = Flask(__name__)
app.config["SECRET_KEY"] = FLASK_SECRET_KEY
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Only force secure cookies in production so local http:// dev still works.
app.config["SESSION_COOKIE_SECURE"] = FLASK_ENV == "production"

csrf = CSRFProtect(app)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("newsemail")


@app.context_processor
def inject_globals():
    return {
        "admin_email": ADMIN_EMAIL,
        "current_year": datetime.utcnow().year,
    }


@app.after_request
def set_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    return response


@app.errorhandler(CSRFError)
def handle_csrf_error(e):
    flash("Your session expired or the form was invalid. Please try again.", "error")
    return redirect(request.referrer or url_for("index")), 400


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db():
    if "db" not in g:
        os.makedirs(os.path.dirname(DATABASE_PATH), exist_ok=True)
        g.db = sqlite3.connect(DATABASE_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    os.makedirs(os.path.dirname(DATABASE_PATH), exist_ok=True)
    with closing(sqlite3.connect(DATABASE_PATH)) as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                subscribed INTEGER NOT NULL DEFAULT 1,
                unsubscribe_token TEXT UNIQUE NOT NULL
            )
            """
        )
        db.commit()


# Run once at import/startup time so `flask run` and `python app.py` both work.
init_db()


# ---------------------------------------------------------------------------
# Utility functions
# ---------------------------------------------------------------------------

def is_valid_email(email):
    try:
        validate_email(email, check_deliverability=False)
        return True
    except EmailNotValidError:
        return False


def is_valid_password(password):
    # Reasonable minimum requirements; adjust to taste.
    return isinstance(password, str) and len(password) >= 8


def normalize_email(email):
    return (email or "").strip().lower()


def current_user():
    """Return the logged-in user's row, or None."""
    user_id = session.get("user_id")
    if user_id is None:
        return None
    db = get_db()
    return db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    """
    Server-side admin check. The ONLY email allowed to access admin routes
    is ADMIN_EMAIL, checked on every request. This does not rely on the
    admin URL being secret.
    """
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        if not ADMIN_EMAIL or normalize_email(user["email"]) != ADMIN_EMAIL:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


# ---------------------------------------------------------------------------
# Public routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html", user=current_user())


@app.route("/signup", methods=["GET", "POST"])
@limiter.limit("5 per minute")
def signup():
    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not is_valid_email(email):
            flash("Please enter a valid email address.", "error")
            return render_template("signup.html")

        if not is_valid_password(password):
            flash("Password must be at least 8 characters long.", "error")
            return render_template("signup.html")

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("signup.html")

        db = get_db()
        existing = db.execute(
            "SELECT id FROM users WHERE email = ?", (email,)
        ).fetchone()
        if existing is not None:
            flash("An account with that email already exists.", "error")
            return render_template("signup.html")

        password_hash = generate_password_hash(password)
        unsubscribe_token = secrets.token_urlsafe(32)
        created_at = datetime.utcnow().isoformat()

        # Admin can never gain elevated status this way; admin identity is
        # determined purely by comparing the logged-in email to ADMIN_EMAIL
        # at request time (see admin_required). No "role" is ever stored.
        db.execute(
            """
            INSERT INTO users (email, password_hash, created_at, subscribed, unsubscribe_token)
            VALUES (?, ?, ?, 1, ?)
            """,
            (email, password_hash, created_at, unsubscribe_token),
        )
        db.commit()

        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        session.clear()
        session["user_id"] = user["id"]

        flash("Account created successfully. You are now subscribed.", "success")
        return redirect(url_for("account"))

    return render_template("signup.html")


@app.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def login():
    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid email or password.", "error")
            return render_template("login.html")

        session.clear()
        session["user_id"] = user["id"]
        flash("Logged in successfully.", "success")

        if normalize_email(user["email"]) == ADMIN_EMAIL and ADMIN_EMAIL:
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("account"))

    return render_template("login.html")


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/account", methods=["GET"])
@login_required
def account():
    user = current_user()
    return render_template("account.html", user=user)


@app.route("/account/toggle-subscription", methods=["POST"])
@login_required
def toggle_subscription():
    user = current_user()
    db = get_db()
    new_status = 0 if user["subscribed"] else 1
    db.execute("UPDATE users SET subscribed = ? WHERE id = ?", (new_status, user["id"]))
    db.commit()
    flash(
        "You have unsubscribed." if new_status == 0 else "You are now subscribed.",
        "success",
    )
    return redirect(url_for("account"))


@app.route("/account/delete", methods=["POST"])
@login_required
def delete_account():
    user = current_user()
    db = get_db()
    db.execute("DELETE FROM users WHERE id = ?", (user["id"],))
    db.commit()
    session.clear()
    flash("Your account and all associated data have been deleted.", "success")
    return redirect(url_for("index"))


@app.route("/unsubscribe/<token>")
def unsubscribe(token):
    db = get_db()
    user = db.execute(
        "SELECT * FROM users WHERE unsubscribe_token = ?", (token,)
    ).fetchone()
    if user is None:
        abort(404)
    db.execute("UPDATE users SET subscribed = 0 WHERE id = ?", (user["id"],))
    db.commit()
    return render_template("unsubscribe.html")


# ---------------------------------------------------------------------------
# Admin routes
# ---------------------------------------------------------------------------

@app.route("/admin")
@admin_required
def admin_dashboard():
    db = get_db()
    subscribers = db.execute(
        "SELECT * FROM users WHERE subscribed = 1 AND email != ? ORDER BY created_at DESC",
        (ADMIN_EMAIL,),
    ).fetchall()
    all_users = db.execute("SELECT * FROM users ORDER BY created_at DESC").fetchall()
    return render_template(
        "admin.html",
        subscriber_count=len(subscribers),
        users=all_users,
    )


@app.route("/admin/delete-subscriber/<int:user_id>", methods=["POST"])
@admin_required
def admin_delete_subscriber(user_id):
    db = get_db()
    target = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if target is not None and normalize_email(target["email"]) != ADMIN_EMAIL:
        db.execute("DELETE FROM users WHERE id = ?", (user_id,))
        db.commit()
        flash("Subscriber deleted.", "success")
    else:
        flash("That user could not be deleted.", "error")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/send-news", methods=["GET", "POST"])
@admin_required
def send_news():
    if request.method == "POST":
        subject = (request.form.get("subject") or "").strip()
        message = (request.form.get("message") or "").strip()

        if not subject or not message:
            flash("Subject and message are both required.", "error")
            return render_template("send_news.html")

        if not GMAIL_ADDRESS or not GMAIL_APP_PASSWORD:
            flash(
                "Email sending is not configured. Set GMAIL_ADDRESS and "
                "GMAIL_APP_PASSWORD in your environment.",
                "error",
            )
            return render_template("send_news.html")

        db = get_db()
        recipients = db.execute(
            "SELECT * FROM users WHERE subscribed = 1 AND email != ?",
            (ADMIN_EMAIL,),
        ).fetchall()

        sent_count = 0
        failed_count = 0

        try:
            with smtplib.SMTP("smtp.gmail.com", 587) as smtp:
                smtp.starttls()
                smtp.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)

                for recipient in recipients:
                    # Belt-and-suspenders: never send to the admin address
                    # even if it somehow ended up subscribed.
                    if normalize_email(recipient["email"]) == ADMIN_EMAIL:
                        continue

                    unsubscribe_url = url_for(
                        "unsubscribe",
                        token=recipient["unsubscribe_token"],
                        _external=True,
                    )

                    try:
                        _send_single_email(
                            smtp, recipient["email"], subject, message, unsubscribe_url
                        )
                        sent_count += 1
                    except Exception:
                        logger.exception(
                            "Failed to send newsletter email to a subscriber"
                        )
                        failed_count += 1

                    time.sleep(EMAIL_SEND_DELAY_SECONDS)

        except smtplib.SMTPAuthenticationError:
            flash(
                "Gmail rejected the login. Check GMAIL_ADDRESS and "
                "GMAIL_APP_PASSWORD.",
                "error",
            )
            return render_template("send_news.html")
        except Exception:
            logger.exception("Unexpected error while sending newsletter")
            flash("An unexpected error occurred while sending emails.", "error")
            return render_template("send_news.html")

        flash(f"Sent: {sent_count}. Failed: {failed_count}.", "success")
        return redirect(url_for("send_news"))

    return render_template("send_news.html")


def _send_single_email(smtp, to_address, subject, message, unsubscribe_url):
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = GMAIL_ADDRESS
    msg["To"] = to_address

    text_body = f"{message}\n\n---\nUnsubscribe: {unsubscribe_url}"
    html_body = f"""
    <html>
      <body>
        <p>{message}</p>
        <hr>
        <p style="font-size: 12px; color: #888;">
          <a href="{unsubscribe_url}">Unsubscribe from this newsletter</a>
        </p>
      </body>
    </html>
    """

    msg.attach(MIMEText(text_body, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    smtp.sendmail(GMAIL_ADDRESS, [to_address], msg.as_string())


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    debug_mode = FLASK_ENV != "production"
    app.run(host=FLASK_HOST, port=FLASK_PORT, debug=debug_mode)
