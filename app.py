"""
CloudBusPass -- Premium Bus Booking Platform
=============================================
Flask + SQLite application implementing a full booking journey:

    Search -> Trips -> Seat Selection -> Passenger Details -> Payment -> QR Ticket

Notes on simulated/mocked pieces (clearly marked in code):
  - OTP is shown on-screen instead of sent via a real SMS gateway (no
    Twilio/MSG91 credentials configured in this project).
  - Payment is simulated (no real payment gateway key configured);
    UPI/Card/NetBanking/QR are instantly "successful", Wallet actually
    debits the demo wallet_balance stored on the user record.
  - Live bus tracking uses deterministic mock data (no real GPS device
    reporting location) -- see track_bus() for the hook to replace with
    a real telematics/GPS API.

Run: python app.py   (see README.md for full instructions)
"""

import os
import re
import sqlite3
import uuid
import io
import base64
import random
import hmac
import hashlib
from datetime import datetime, timedelta, date
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
import qrcode

from cities import INDIA_CITIES

# Optional: load a local .env file (for DATABASE_URL, SECRET_KEY, etc.) if
# python-dotenv is installed. Safe to skip if it's not -- env vars set any
# other way (shell export, hosting platform dashboard) still work fine.
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ----------------------------------------------------------------------
# Database backend selection
# ----------------------------------------------------------------------
# By default this app uses a local SQLite file (bus_pass.db) -- fine for
# trying things out, but every user/booking lives only on your machine.
#
# Set a DATABASE_URL environment variable pointing at a free cloud Postgres
# database (Neon, Supabase, Railway, ElephantSQL, etc.) to make logins and
# booking history persist centrally for every user, from any device, even
# across redeploys. See README.md for step-by-step setup instructions.
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

try:
    import psycopg2
    import psycopg2.extras
    HAS_PSYCOPG2 = True
except ImportError:
    HAS_PSYCOPG2 = False

USE_POSTGRES = bool(DATABASE_URL) and HAS_PSYCOPG2
if DATABASE_URL and not HAS_PSYCOPG2:
    print("[WARNING] DATABASE_URL is set but psycopg2 is not installed "
          "(pip install psycopg2-binary). Falling back to local SQLite.")

# A single tuple of "this row already exists" exception classes, regardless
# of which backend is active, so the rest of the app can just write
# `except DB_INTEGRITY_ERRORS:` once and have it work either way.
DB_INTEGRITY_ERRORS = (sqlite3.IntegrityError, psycopg2.IntegrityError) if HAS_PSYCOPG2 else (sqlite3.IntegrityError,)


class _PGCursor:
    """Wraps a psycopg2 (dict-row) cursor so `.fetchone()`/`.fetchall()`
    return plain dicts -- usable as row["col"] or row.col in Jinja, just
    like sqlite3.Row -- keeping every existing query in this file unchanged."""
    def __init__(self, cursor):
        self._cursor = cursor

    def fetchone(self):
        row = self._cursor.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self):
        return [dict(r) for r in self._cursor.fetchall()]

    @property
    def rowcount(self):
        return self._cursor.rowcount


class _PGConn:
    """Wraps a psycopg2 connection so `conn.execute(sql, params)` (sqlite3
    style) works unchanged against Postgres. SQL written with '?'
    placeholders (the sqlite3 style used throughout this file) is
    auto-converted to Postgres's '%s' style."""
    def __init__(self, raw_conn):
        self._conn = raw_conn

    def execute(self, sql, params=()):
        cur = self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(sql.replace("?", "%s"), params)
        return _PGCursor(cur)

    def executemany(self, sql, seq_of_params):
        cur = self._conn.cursor()
        cur.executemany(sql.replace("?", "%s"), seq_of_params)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "").strip()
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "").strip()
try:
    import razorpay
    HAS_RAZORPAY_SDK = True
except ImportError:
    HAS_RAZORPAY_SDK = False

RAZORPAY_ENABLED = bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET and HAS_RAZORPAY_SDK)
if RAZORPAY_ENABLED:
    razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))
else:
    razorpay_client = None
    if (RAZORPAY_KEY_ID or RAZORPAY_KEY_SECRET) and not HAS_RAZORPAY_SDK:
        print("[WARNING] RAZORPAY_KEY_ID/SECRET set but 'razorpay' package is not "
              "installed (pip install razorpay). Falling back to simulated payments.")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "bus_pass.db")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")
if app.secret_key == "change-this-secret-key-in-production":
    print("[WARNING] Using the default SECRET_KEY. Set a real SECRET_KEY "
          "in your .env (or host's environment variables) before deploying "
          "publicly -- see README.md.")

AMENITY_ICONS = {
    "wifi": ("📶", "WiFi"),
    "charging": ("🔌", "Charging Point"),
    "blanket": ("🧣", "Blanket"),
    "water": ("💧", "Water Bottle"),
    "gps": ("📍", "GPS Tracking"),
    "emergency": ("🆘", "Emergency Contact"),
}
EMAIL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._%+\-]*[A-Za-z0-9])?@[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?)+$")

# Placeholder / disposable / obviously-fake domains that should never be
# accepted as a real registration email (blocks "default"/dummy emails like
# test@test.com, admin@admin.com, a@a.com, etc.)
BLOCKED_EMAIL_DOMAINS = {
    "test.com", "example.com", "example.org", "example.net", "abc.com",
    "mail.com", "fake.com", "dummy.com", "sample.com", "demo.com",
    "yopmail.com", "tempmail.com", "mailinator.com", "guerrillamail.com",
    "trashmail.com", "10minutemail.com", "throwaway.email", "temp-mail.org",
    "email.com", "xyz.com", "test.in", "test123.com", "asdf.com",
    "noemail.com", "none.com", "null.com", "notreal.com",
}


def validate_email(email):
    """Rejects empty/null, malformed, and known placeholder/disposable
    emails. Returns (is_valid, error_message)."""
    if not email or not email.strip():
        return False, "Email is required."
    email = email.strip().lower()

    if not EMAIL_RE.match(email):
        return False, "Enter a valid email address."

    domain = email.rsplit("@", 1)[-1]
    if domain in BLOCKED_EMAIL_DOMAINS:
        return False, "Please use your real email address, not a placeholder/test email."

    # Reject obvious repeated-character or too-short local parts
    # (e.g. "aaaa@...", "1111@...", "a@a.com")
    local_part = email.split("@", 1)[0]
    if len(local_part) < 2:
        return False, "Please enter a genuine email address."
    if len(set(local_part)) == 1:
        return False, "Please enter a genuine email address."

    return True, ""


MAX_SEATS_PER_BOOKING = 6

# ----------------------------------------------------------------------
# Real payment gateway (Razorpay) -- optional
# ----------------------------------------------------------------------
# Set RAZORPAY_KEY_ID + RAZORPAY_KEY_SECRET in .env (Test Mode keys work
# immediately with no KYC; money only lands in your bank account once you
# complete Razorpay's KYC and switch to Live Mode keys -- see README).
# If these aren't set, the app quietly falls back to the old simulated
# instant-success payment flow, so it still works with zero setup.
try:
    import razorpay
    HAS_RAZORPAY_SDK = True
except ImportError:
    HAS_RAZORPAY_SDK = False

RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "").strip()
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "").strip()
USE_RAZORPAY = bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET and HAS_RAZORPAY_SDK)
if RAZORPAY_KEY_ID and not HAS_RAZORPAY_SDK:
    print("[WARNING] RAZORPAY_KEY_ID is set but the 'razorpay' package is not "
          "installed (pip install razorpay). Falling back to simulated payments.")

razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET)) if USE_RAZORPAY else None
PLATFORM_FEE = 20.0
GST_RATE = 0.05
COUPONS = {"SAVE10": 0.10, "FIRST50": 0.15}


# ----------------------------------------------------------------------
# Database helpers
# ----------------------------------------------------------------------
SAMPLE_ROUTES = [
    # source, destination, bus_name, bus_type, seat_type, departure, arrival, duration, rating, amenities, discount, seats, price
    ("Madurai", "Chennai", "Parveen Travels", "AC", "Sleeper", "06:00 AM", "12:30 PM", "6h 30m", 4.5, "wifi,charging,blanket,water,gps", 10, 32, 850.0),
    ("Madurai", "Coimbatore", "KPN Travels", "AC", "Seater", "07:30 AM", "11:00 AM", "3h 30m", 4.2, "charging,water,gps", 0, 40, 420.0),
    ("Madurai", "Trichy", "SETC City Fast", "Non-AC", "Seater", "09:00 AM", "11:30 AM", "2h 30m", 3.9, "charging", 0, 45, 180.0),
    ("Chennai", "Bangalore", "Orange Travels", "AC", "Sleeper", "10:00 PM", "05:30 AM", "7h 30m", 4.6, "wifi,charging,blanket,water,gps,emergency", 15, 30, 950.0),
    ("Chennai", "Hyderabad", "VRL Travels", "AC", "Sleeper", "08:30 PM", "07:00 AM", "10h 30m", 4.3, "wifi,charging,blanket,water", 5, 34, 1150.0),
    ("Bangalore", "Mysore", "SRS Travels", "Non-AC", "Seater", "06:30 AM", "09:30 AM", "3h", 4.0, "charging,water", 0, 48, 260.0),
    ("Bangalore", "Hyderabad", "Kaveri Travels", "AC", "Sleeper", "09:00 PM", "06:00 AM", "9h", 4.4, "wifi,charging,blanket,water,gps", 12, 32, 1080.0),
    ("Coimbatore", "Kochi", "National Travels", "AC", "Seater", "07:00 AM", "12:00 PM", "5h", 4.1, "charging,water,gps", 0, 40, 480.0),
    ("Mumbai", "Pune", "Neeta Travels", "AC", "Seater", "06:00 AM", "09:30 AM", "3h 30m", 4.3, "wifi,charging,water", 0, 42, 380.0),
    ("Mumbai", "Goa", "Paulo Travels", "AC", "Sleeper", "09:30 PM", "07:00 AM", "9h 30m", 4.5, "wifi,charging,blanket,water,gps", 20, 30, 1250.0),
    ("Delhi", "Jaipur", "Rajasthan Roadways", "AC", "Seater", "07:00 AM", "12:30 PM", "5h 30m", 4.0, "charging,water", 0, 45, 550.0),
    ("Delhi", "Manali", "HRTC Volvo", "AC", "Sleeper", "06:30 PM", "08:00 AM", "13h 30m", 4.4, "wifi,charging,blanket,water,gps,emergency", 10, 30, 1450.0),
    ("Kolkata", "Digha", "Bengal Travels", "Non-AC", "Seater", "07:00 AM", "11:30 AM", "4h 30m", 3.8, "water", 0, 46, 320.0),
    ("Hyderabad", "Vijayawada", "Orange Tours", "AC", "Seater", "08:00 AM", "12:00 PM", "4h", 4.2, "wifi,charging,water,gps", 5, 40, 460.0),
]


def get_db():
    """Returns a connection to whichever backend is configured:
       - Postgres (wrapped so it behaves like sqlite3.Connection) if
         DATABASE_URL is set and psycopg2 is installed.
       - Local SQLite file otherwise."""
    if USE_POSTGRES:
        raw = psycopg2.connect(DATABASE_URL, sslmode="require")
        return _PGConn(raw)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _ensure_column_sqlite(cur, table, col, coltype_and_default):
    existing = {row["name"] for row in cur.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in existing:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {coltype_and_default}")


def _ensure_column_postgres(cur, table, col, coltype_and_default):
    cur.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name=%s", (table,)
    )
    existing = {row[0] for row in cur.fetchall()}
    if col not in existing:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {coltype_and_default}")


def init_db():
    if USE_POSTGRES:
        _init_db_postgres()
    else:
        _init_db_sqlite()


def _init_db_sqlite():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            phone TEXT UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            wallet_balance REAL NOT NULL DEFAULT 500.0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS routes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            destination TEXT NOT NULL,
            bus_name TEXT NOT NULL,
            bus_type TEXT NOT NULL DEFAULT 'AC',
            seat_type TEXT NOT NULL DEFAULT 'Seater',
            departure_time TEXT NOT NULL,
            arrival_time TEXT NOT NULL DEFAULT '',
            duration TEXT NOT NULL DEFAULT '',
            rating REAL NOT NULL DEFAULT 4.2,
            amenities TEXT NOT NULL DEFAULT 'wifi,charging',
            discount_percent INTEGER NOT NULL DEFAULT 0,
            total_seats INTEGER NOT NULL,
            price REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pnr TEXT NOT NULL,
            ticket_code TEXT UNIQUE NOT NULL,
            user_id INTEGER NOT NULL,
            route_id INTEGER NOT NULL,
            seat_no INTEGER NOT NULL,
            journey_date TEXT NOT NULL DEFAULT '',
            passenger_name TEXT NOT NULL DEFAULT '',
            passenger_age INTEGER NOT NULL DEFAULT 0,
            passenger_gender TEXT NOT NULL DEFAULT '',
            amount_paid REAL NOT NULL,
            payment_method TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'CONFIRMED',
            booked_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(route_id) REFERENCES routes(id),
            UNIQUE(route_id, seat_no, journey_date)
        );
        """
    )

    # Backward-compatible migrations for any pre-existing bus_pass.db
    _ensure_column_sqlite(cur, "users", "wallet_balance", "REAL NOT NULL DEFAULT 500.0")
    _ensure_column_sqlite(cur, "routes", "bus_type", "TEXT NOT NULL DEFAULT 'AC'")
    _ensure_column_sqlite(cur, "routes", "seat_type", "TEXT NOT NULL DEFAULT 'Seater'")
    _ensure_column_sqlite(cur, "routes", "arrival_time", "TEXT NOT NULL DEFAULT ''")
    _ensure_column_sqlite(cur, "routes", "duration", "TEXT NOT NULL DEFAULT ''")
    _ensure_column_sqlite(cur, "routes", "rating", "REAL NOT NULL DEFAULT 4.2")
    _ensure_column_sqlite(cur, "routes", "amenities", "TEXT NOT NULL DEFAULT 'wifi,charging'")
    _ensure_column_sqlite(cur, "routes", "discount_percent", "INTEGER NOT NULL DEFAULT 0")
    _ensure_column_sqlite(cur, "bookings", "journey_date", "TEXT NOT NULL DEFAULT ''")
    _ensure_column_sqlite(cur, "bookings", "pnr", "TEXT NOT NULL DEFAULT ''")
    _ensure_column_sqlite(cur, "bookings", "passenger_name", "TEXT NOT NULL DEFAULT ''")
    _ensure_column_sqlite(cur, "bookings", "passenger_age", "INTEGER NOT NULL DEFAULT 0")
    _ensure_column_sqlite(cur, "bookings", "passenger_gender", "TEXT NOT NULL DEFAULT ''")
    _ensure_column_sqlite(cur, "bookings", "payment_method", "TEXT NOT NULL DEFAULT ''")

    # Backfill pnr for any legacy rows that predate the pnr column
    cur.execute("UPDATE bookings SET pnr = ticket_code WHERE pnr = '' OR pnr IS NULL")

    cur.execute("SELECT COUNT(*) AS c FROM users")
    if cur.fetchone()["c"] == 0:
        cur.execute(
            "INSERT INTO users (name, email, phone, password_hash, role, wallet_balance, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            ("Admin", "admin@buspass.com", "9999999999", generate_password_hash("admin123"),
             "admin", 2500.0, datetime.utcnow().isoformat()),
        )

    cur.execute("SELECT COUNT(*) AS c FROM routes")
    if cur.fetchone()["c"] == 0:
        cur.executemany(
            """INSERT INTO routes
               (source, destination, bus_name, bus_type, seat_type, departure_time, arrival_time,
                duration, rating, amenities, discount_percent, total_seats, price)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            SAMPLE_ROUTES,
        )

    conn.commit()
    conn.close()


def _init_db_postgres():
    """Same schema as SQLite, written in Postgres syntax (SERIAL instead of
    AUTOINCREMENT, real FOREIGN KEY REFERENCES). Runs against whatever
    free cloud Postgres DATABASE_URL points at (Neon, Supabase, etc.)."""
    conn = psycopg2.connect(DATABASE_URL, sslmode="require")
    cur = conn.cursor()

    cur.execute(
        """CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            phone TEXT UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            wallet_balance REAL NOT NULL DEFAULT 500.0,
            created_at TEXT NOT NULL
        )"""
    )
    cur.execute(
        """CREATE TABLE IF NOT EXISTS routes (
            id SERIAL PRIMARY KEY,
            source TEXT NOT NULL,
            destination TEXT NOT NULL,
            bus_name TEXT NOT NULL,
            bus_type TEXT NOT NULL DEFAULT 'AC',
            seat_type TEXT NOT NULL DEFAULT 'Seater',
            departure_time TEXT NOT NULL,
            arrival_time TEXT NOT NULL DEFAULT '',
            duration TEXT NOT NULL DEFAULT '',
            rating REAL NOT NULL DEFAULT 4.2,
            amenities TEXT NOT NULL DEFAULT 'wifi,charging',
            discount_percent INTEGER NOT NULL DEFAULT 0,
            total_seats INTEGER NOT NULL,
            price REAL NOT NULL
        )"""
    )
    cur.execute(
        """CREATE TABLE IF NOT EXISTS bookings (
            id SERIAL PRIMARY KEY,
            pnr TEXT NOT NULL,
            ticket_code TEXT UNIQUE NOT NULL,
            user_id INTEGER NOT NULL REFERENCES users(id),
            route_id INTEGER NOT NULL REFERENCES routes(id),
            seat_no INTEGER NOT NULL,
            journey_date TEXT NOT NULL DEFAULT '',
            passenger_name TEXT NOT NULL DEFAULT '',
            passenger_age INTEGER NOT NULL DEFAULT 0,
            passenger_gender TEXT NOT NULL DEFAULT '',
            amount_paid REAL NOT NULL,
            payment_method TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'CONFIRMED',
            booked_at TEXT NOT NULL,
            UNIQUE(route_id, seat_no, journey_date)
        )"""
    )
    conn.commit()

    # Backward-compatible migrations for a Postgres DB created by an older
    # version of this app.
    for table, col, coltype in [
        ("users", "wallet_balance", "REAL NOT NULL DEFAULT 500.0"),
        ("routes", "bus_type", "TEXT NOT NULL DEFAULT 'AC'"),
        ("routes", "seat_type", "TEXT NOT NULL DEFAULT 'Seater'"),
        ("routes", "arrival_time", "TEXT NOT NULL DEFAULT ''"),
        ("routes", "duration", "TEXT NOT NULL DEFAULT ''"),
        ("routes", "rating", "REAL NOT NULL DEFAULT 4.2"),
        ("routes", "amenities", "TEXT NOT NULL DEFAULT 'wifi,charging'"),
        ("routes", "discount_percent", "INTEGER NOT NULL DEFAULT 0"),
        ("bookings", "journey_date", "TEXT NOT NULL DEFAULT ''"),
        ("bookings", "pnr", "TEXT NOT NULL DEFAULT ''"),
        ("bookings", "passenger_name", "TEXT NOT NULL DEFAULT ''"),
        ("bookings", "passenger_age", "INTEGER NOT NULL DEFAULT 0"),
        ("bookings", "passenger_gender", "TEXT NOT NULL DEFAULT ''"),
        ("bookings", "payment_method", "TEXT NOT NULL DEFAULT ''"),
    ]:
        _ensure_column_postgres(cur, table, col, coltype)
    conn.commit()

    cur.execute("UPDATE bookings SET pnr = ticket_code WHERE pnr = '' OR pnr IS NULL")

    cur.execute("SELECT COUNT(*) AS c FROM users")
    if cur.fetchone()[0] == 0:
        cur.execute(
            "INSERT INTO users (name, email, phone, password_hash, role, wallet_balance, created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
            ("Admin", "admin@buspass.com", "9999999999", generate_password_hash("admin123"),
             "admin", 2500.0, datetime.utcnow().isoformat()),
        )

    cur.execute("SELECT COUNT(*) AS c FROM routes")
    if cur.fetchone()[0] == 0:
        cur.executemany(
            """INSERT INTO routes
               (source, destination, bus_name, bus_type, seat_type, departure_time, arrival_time,
                duration, rating, amenities, discount_percent, total_seats, price)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            SAMPLE_ROUTES,
        )

    conn.commit()
    conn.close()


# ----------------------------------------------------------------------
# Auth helpers
# ----------------------------------------------------------------------
def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get("role") != "admin":
            flash("Admin access only.", "danger")
            return redirect(url_for("dashboard"))
        return f(*args, **kwargs)
    return wrapper


def current_user():
    conn = get_db()
    u = conn.execute("SELECT * FROM users WHERE id = ?", (session.get("user_id"),)).fetchone()
    conn.close()
    return u


def amenity_badges(amenity_csv):
    keys = [a.strip() for a in (amenity_csv or "").split(",") if a.strip()]
    return [{"icon": AMENITY_ICONS.get(k, ("✔️", k))[0], "label": AMENITY_ICONS.get(k, ("✔️", k))[1]} for k in keys]


def build_seat_grid(total_seats, seat_type, route_id):
    """Builds a realistic seat layout:
       - Sleeper -> 1+1 berths across a Lower Deck and Upper Deck.
       - Seater  -> classic 2+2 layout with a center aisle.
    A few seats are deterministically marked 'ladies' (back-row reservation
    style, common on Indian buses) purely for the visual legend demo."""
    ladies_rng = random.Random(route_id * 97)
    ladies_seats = set(ladies_rng.sample(range(1, total_seats + 1), k=max(2, total_seats // 12)))

    if seat_type == "Sleeper":
        per_deck = (total_seats + 1) // 2
        decks = []
        seat_no = 1
        for deck_name, count in [("Lower Deck", per_deck), ("Upper Deck", total_seats - per_deck)]:
            rows, i = [], 0
            while i < count:
                row = []
                for _ in range(2):
                    if i < count:
                        row.append(seat_no)
                        seat_no += 1
                        i += 1
                    else:
                        row.append(None)
                rows.append(row)
            decks.append({"name": deck_name, "rows": rows})
        return {"type": "sleeper", "decks": decks, "ladies_seats": ladies_seats}

    rows, seat_no = [], 1
    while seat_no <= total_seats:
        row = []
        for _ in range(4):
            if seat_no <= total_seats:
                row.append(seat_no)
                seat_no += 1
            else:
                row.append(None)
        rows.append(row)
    return {"type": "seater", "rows": rows, "ladies_seats": ladies_seats}


app.jinja_env.filters["amenities"] = amenity_badges


@app.context_processor
def inject_globals():
    """Makes wallet balance + a short notification list available to base.html
    (navbar dropdown, sidebar wallet chip) on every page without every route
    having to pass them explicitly."""
    if "user_id" not in session:
        return dict(g_wallet_balance=0, g_notifications=[])

    conn = get_db()
    user = conn.execute("SELECT wallet_balance FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    latest = conn.execute(
        """SELECT b.pnr, b.status, r.source, r.destination FROM bookings b
           JOIN routes r ON b.route_id = r.id
           WHERE b.user_id = ? ORDER BY b.booked_at DESC LIMIT 1""",
        (session["user_id"],),
    ).fetchone()
    conn.close()

    notifications = [
        {"icon": "🎟️", "text": "SAVE10 coupon active — 10% off on all bookings this week"},
        {"icon": "🚌", "text": "New AC Sleeper routes added between Chennai and Hyderabad"},
    ]
    if latest:
        notifications.insert(0, {
            "icon": "✅",
            "text": f"Booking {latest['pnr']} for {latest['source']} → {latest['destination']} is {latest['status'].lower()}",
        })

    return dict(g_wallet_balance=user["wallet_balance"] if user else 0, g_notifications=notifications)


# ----------------------------------------------------------------------
# Cloud readiness endpoint (used by load balancers / auto-scaling groups)
# ----------------------------------------------------------------------
@app.route("/health")
def health():
    return jsonify(status="ok", time=datetime.utcnow().isoformat()), 200


# ----------------------------------------------------------------------
# Auth routes
# ----------------------------------------------------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    """Fallback (non-JS) path: step 1 collects details then sends an OTP."""
    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip().lower()
        phone = request.form["phone"].strip()
        password = request.form["password"]

        if not name or not email or not phone or not password:
            flash("All fields are required.", "danger")
            return redirect(url_for("register"))
        email_ok, email_err = validate_email(email)
        if not email_ok:
            flash(email_err, "danger")
            return redirect(url_for("register"))
        if not phone.isdigit() or len(phone) != 10:
            flash("Enter a valid 10-digit phone number.", "danger")
            return redirect(url_for("register"))

        conn = get_db()
        existing = conn.execute("SELECT 1 FROM users WHERE email = ? OR phone = ?", (email, phone)).fetchone()
        conn.close()
        if existing:
            flash("An account with this email or phone number already exists.", "danger")
            return redirect(url_for("register"))

        otp = f"{random.randint(0, 999999):06d}"
        session["pending_signup"] = {
            "name": name, "email": email, "phone": phone,
            "password_hash": generate_password_hash(password),
        }
        session["otp_code"] = otp
        session["otp_expires"] = (datetime.utcnow() + timedelta(minutes=5)).isoformat()
        print(f"[DEMO SMS] OTP for {phone}: {otp}")
        flash(f"Demo mode: no SMS gateway connected, so here is your OTP -> {otp}", "warning")
        return redirect(url_for("verify_otp"))

    return render_template("register.html")


@app.route("/verify-otp", methods=["GET", "POST"])
def verify_otp():
    pending = session.get("pending_signup")
    if not pending:
        flash("Please start registration again.", "warning")
        return redirect(url_for("register"))

    if request.method == "POST":
        entered = request.form.get("otp", "").strip()
        expires = session.get("otp_expires")
        if not expires or datetime.utcnow() > datetime.fromisoformat(expires):
            flash("OTP expired. Please request a new one.", "danger")
            return redirect(url_for("register"))
        if entered != session.get("otp_code"):
            flash("Incorrect OTP. Please try again.", "danger")
            return redirect(url_for("verify_otp"))

        conn = get_db()
        try:
            conn.execute(
                "INSERT INTO users (name, email, phone, password_hash, role, wallet_balance, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (pending["name"], pending["email"], pending["phone"], pending["password_hash"],
                 "user", 500.0, datetime.utcnow().isoformat()),
            )
            conn.commit()
            flash("Phone number verified! Registration successful. Please log in.", "success")
        except DB_INTEGRITY_ERRORS:
            flash("An account with this email or phone already exists.", "danger")
        finally:
            conn.close()

        session.pop("pending_signup", None)
        session.pop("otp_code", None)
        session.pop("otp_expires", None)
        return redirect(url_for("login"))

    return render_template("verify_otp.html", phone=pending["phone"])


@app.route("/resend-otp")
def resend_otp():
    pending = session.get("pending_signup")
    if not pending:
        flash("Please start registration again.", "warning")
        return redirect(url_for("register"))
    otp = f"{random.randint(0, 999999):06d}"
    session["otp_code"] = otp
    session["otp_expires"] = (datetime.utcnow() + timedelta(minutes=5)).isoformat()
    print(f"[DEMO SMS] Resent OTP for {pending['phone']}: {otp}")
    flash(f"Demo mode: new OTP -> {otp}", "warning")
    return redirect(url_for("verify_otp"))


# ----------------------------------------------------------------------
# JSON API (AJAX) versions -- power the inline OTP UI on /register
# ----------------------------------------------------------------------
@app.route("/api/send-otp", methods=["POST"])
def api_send_otp():
    data = request.get_json(silent=True) or request.form
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    phone = (data.get("phone") or "").strip()
    password = data.get("password") or ""

    if not name or not email or not phone or not password:
        return jsonify(success=False, message="All fields are required."), 400
    email_ok, email_err = validate_email(email)
    if not email_ok:
        return jsonify(success=False, message=email_err), 400
    if not phone.isdigit() or len(phone) != 10:
        return jsonify(success=False, message="Enter a valid 10-digit phone number."), 400
    if len(password) < 4:
        return jsonify(success=False, message="Password is too short."), 400

    conn = get_db()
    existing = conn.execute("SELECT 1 FROM users WHERE email = ? OR phone = ?", (email, phone)).fetchone()
    conn.close()
    if existing:
        return jsonify(success=False, message="An account with this email or phone already exists."), 400

    otp = f"{random.randint(0, 999999):06d}"
    session["pending_signup"] = {
        "name": name, "email": email, "phone": phone,
        "password_hash": generate_password_hash(password),
    }
    session["otp_code"] = otp
    session["otp_expires"] = (datetime.utcnow() + timedelta(minutes=5)).isoformat()
    print(f"[DEMO SMS] OTP for {phone}: {otp}")
    return jsonify(success=True, message="OTP sent successfully.", phone=phone, demo_otp=otp)


@app.route("/api/verify-otp", methods=["POST"])
def api_verify_otp():
    data = request.get_json(silent=True) or request.form
    entered = (data.get("otp") or "").strip()

    pending = session.get("pending_signup")
    if not pending:
        return jsonify(success=False, message="Session expired. Please fill the form again."), 400
    expires = session.get("otp_expires")
    if not expires or datetime.utcnow() > datetime.fromisoformat(expires):
        return jsonify(success=False, message="OTP expired. Please resend the OTP."), 400
    if entered != session.get("otp_code"):
        return jsonify(success=False, message="Incorrect OTP. Please try again."), 400

    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO users (name, email, phone, password_hash, role, wallet_balance, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (pending["name"], pending["email"], pending["phone"], pending["password_hash"],
             "user", 500.0, datetime.utcnow().isoformat()),
        )
        conn.commit()
    except DB_INTEGRITY_ERRORS:
        conn.close()
        return jsonify(success=False, message="An account with this email or phone already exists."), 400
    conn.close()

    session.pop("pending_signup", None)
    session.pop("otp_code", None)
    session.pop("otp_expires", None)
    return jsonify(success=True, message="Account created successfully.")


@app.route("/api/resend-otp", methods=["POST"])
def api_resend_otp():
    pending = session.get("pending_signup")
    if not pending:
        return jsonify(success=False, message="Session expired. Please fill the form again."), 400
    otp = f"{random.randint(0, 999999):06d}"
    session["otp_code"] = otp
    session["otp_expires"] = (datetime.utcnow() + timedelta(minutes=5)).isoformat()
    print(f"[DEMO SMS] Resent OTP for {pending['phone']}: {otp}")
    return jsonify(success=True, message="OTP resent.", demo_otp=otp)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        conn.close()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["role"] = user["role"]
            flash(f"Welcome back, {user['name']}!", "success")
            return redirect(url_for("dashboard"))
        flash("Invalid email or password.", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully.", "success")
    return redirect(url_for("login"))


@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


# ----------------------------------------------------------------------
# City autocomplete API
# ----------------------------------------------------------------------
@app.route("/api/cities")
def api_cities():
    q = request.args.get("q", "").strip().lower()
    if not q:
        results = INDIA_CITIES[:12]
    else:
        results = [c for c in INDIA_CITIES if c.lower().startswith(q)][:12]
        if len(results) < 12:
            more = [c for c in INDIA_CITIES if q in c.lower() and c not in results][:12 - len(results)]
            results += more
    return jsonify(cities=results)


# ----------------------------------------------------------------------
# Dashboard
# ----------------------------------------------------------------------
@app.route("/dashboard")
@login_required
def dashboard():
    conn = get_db()
    user = current_user()
    today = date.today().isoformat()

    total_trips = conn.execute("SELECT COUNT(*) c FROM routes").fetchone()["c"]
    total_bookings = conn.execute(
        "SELECT COUNT(*) c FROM bookings WHERE user_id=? AND status='CONFIRMED'", (session["user_id"],)
    ).fetchone()["c"]
    available_buses = conn.execute("SELECT COUNT(*) c FROM routes").fetchone()["c"]

    upcoming = conn.execute(
        """SELECT * FROM (
             SELECT b.*, r.source, r.destination, r.bus_name, r.departure_time,
                    ROW_NUMBER() OVER (PARTITION BY b.pnr ORDER BY b.id) AS rn
             FROM bookings b JOIN routes r ON b.route_id = r.id
             WHERE b.user_id=? AND b.status='CONFIRMED' AND b.journey_date >= ?
           ) grouped WHERE rn = 1
           ORDER BY journey_date ASC LIMIT 3""",
        (session["user_id"], today),
    ).fetchall()

    todays_trips = conn.execute("SELECT * FROM routes ORDER BY departure_time LIMIT 4").fetchall()
    popular_routes = conn.execute(
        """SELECT r.*, COUNT(b.id) AS booking_count
           FROM routes r LEFT JOIN bookings b ON b.route_id = r.id
           GROUP BY r.id ORDER BY booking_count DESC, r.rating DESC LIMIT 4"""
    ).fetchall()

    recent_activity = conn.execute(
        """SELECT * FROM (
             SELECT b.*, r.source, r.destination,
                    ROW_NUMBER() OVER (PARTITION BY b.pnr ORDER BY b.id) AS rn
             FROM bookings b JOIN routes r ON b.route_id = r.id
             WHERE b.user_id=?
           ) grouped WHERE rn = 1
           ORDER BY booked_at DESC LIMIT 5""",
        (session["user_id"],),
    ).fetchall()

    sources = [r["source"] for r in conn.execute("SELECT DISTINCT source FROM routes ORDER BY source").fetchall()]
    destinations = [r["destination"] for r in conn.execute(
        "SELECT DISTINCT destination FROM routes ORDER BY destination").fetchall()]
    conn.close()

    notifications = [
        {"icon": "🎉", "text": "Get 15% OFF on your first booking with code FIRST50"},
        {"icon": "🚌", "text": "New AC Sleeper routes added between Chennai and Hyderabad"},
        {"icon": "🎟️", "text": "SAVE10 coupon active — 10% off on all bookings this week"},
    ]
    if recent_activity:
        b0 = recent_activity[0]
        notifications.insert(0, {
            "icon": "✅",
            "text": f"Your booking {b0['pnr']} for {b0['source']} → {b0['destination']} is {b0['status'].lower()}",
        })

    return render_template(
        "dashboard.html", user=user, total_trips=total_trips, total_bookings=total_bookings,
        available_buses=available_buses, wallet_balance=user["wallet_balance"] if user else 0,
        upcoming=upcoming, todays_trips=todays_trips, popular_routes=popular_routes,
        recent_activity=recent_activity, notifications=notifications,
        sources=sources, destinations=destinations, today=today,
    )


# ----------------------------------------------------------------------
# Trips listing (search results)
# ----------------------------------------------------------------------
@app.route("/trips")
@login_required
def trips():
    conn = get_db()
    source = request.args.get("source", "").strip()
    destination = request.args.get("destination", "").strip()
    travel_date = request.args.get("date", "").strip()
    bus_type = request.args.get("bus_type", "").strip()
    seat_type = request.args.get("seat_type", "").strip()
    sort = request.args.get("sort", "").strip()

    query = "SELECT * FROM routes WHERE 1=1"
    params = []
    if source:
        query += " AND source = ?"
        params.append(source)
    if destination:
        query += " AND destination = ?"
        params.append(destination)
    if bus_type:
        query += " AND bus_type = ?"
        params.append(bus_type)
    if seat_type:
        query += " AND seat_type = ?"
        params.append(seat_type)

    if sort == "price_low":
        query += " ORDER BY price ASC"
    elif sort == "price_high":
        query += " ORDER BY price DESC"
    elif sort == "rating":
        query += " ORDER BY rating DESC"
    else:
        query += " ORDER BY source, destination"

    routes = conn.execute(query, params).fetchall()

    # Live seats remaining for the chosen date (or overall if no date chosen)
    routes_data = []
    for r in routes:
        if travel_date:
            booked = conn.execute(
                "SELECT COUNT(*) c FROM bookings WHERE route_id=? AND journey_date=? AND status='CONFIRMED'",
                (r["id"], travel_date),
            ).fetchone()["c"]
        else:
            booked = conn.execute(
                "SELECT COUNT(*) c FROM bookings WHERE route_id=? AND status='CONFIRMED'", (r["id"],)
            ).fetchone()["c"]
        seats_left = max(r["total_seats"] - booked, 0)
        routes_data.append({"route": r, "seats_left": seats_left})

    conn.close()
    return render_template(
        "trips.html", routes_data=routes_data, source=source, destination=destination,
        travel_date=travel_date, bus_type=bus_type, seat_type=seat_type, sort=sort,
    )


# ----------------------------------------------------------------------
# Seat selection
# ----------------------------------------------------------------------
@app.route("/seats/<int:route_id>", methods=["GET", "POST"])
@login_required
def seats(route_id):
    conn = get_db()
    route = conn.execute("SELECT * FROM routes WHERE id = ?", (route_id,)).fetchone()
    if not route:
        conn.close()
        flash("Bus not found.", "danger")
        return redirect(url_for("trips"))

    travel_date = request.args.get("date", "") or request.form.get("journey_date", "")
    if not travel_date:
        travel_date = date.today().isoformat()

    booked_rows = conn.execute(
        "SELECT seat_no, passenger_gender FROM bookings WHERE route_id=? AND journey_date=? AND status='CONFIRMED'",
        (route_id, travel_date),
    ).fetchall()
    conn.close()
    booked_map = {r["seat_no"]: (r["passenger_gender"] or "") for r in booked_rows}

    if request.method == "POST":
        selected = request.form.getlist("seat_no")
        try:
            selected = sorted({int(s) for s in selected})
        except ValueError:
            selected = []

        if not selected:
            flash("Please select at least one seat.", "danger")
            return redirect(url_for("seats", route_id=route_id, date=travel_date))
        if len(selected) > MAX_SEATS_PER_BOOKING:
            flash(f"You can book a maximum of {MAX_SEATS_PER_BOOKING} seats at a time.", "danger")
            return redirect(url_for("seats", route_id=route_id, date=travel_date))
        if any(s in booked_map for s in selected):
            flash("One or more selected seats were just taken. Please choose again.", "danger")
            return redirect(url_for("seats", route_id=route_id, date=travel_date))
        if any(s < 1 or s > route["total_seats"] for s in selected):
            flash("Invalid seat selection.", "danger")
            return redirect(url_for("seats", route_id=route_id, date=travel_date))

        session["booking_draft"] = {
            "route_id": route_id, "journey_date": travel_date, "seats": selected, "passengers": {},
            "coupon": "",
        }
        return redirect(url_for("passenger_details"))

    seat_grid = build_seat_grid(route["total_seats"], route["seat_type"], route_id)
    return render_template(
        "seats.html", route=route, travel_date=travel_date, booked_map=booked_map,
        max_seats=MAX_SEATS_PER_BOOKING, seat_grid=seat_grid,
    )


# ----------------------------------------------------------------------
# Passenger details
# ----------------------------------------------------------------------
@app.route("/passenger-details", methods=["GET", "POST"])
@login_required
def passenger_details():
    draft = session.get("booking_draft")
    if not draft:
        flash("Please select a bus and seats first.", "warning")
        return redirect(url_for("trips"))

    conn = get_db()
    route = conn.execute("SELECT * FROM routes WHERE id = ?", (draft["route_id"],)).fetchone()
    conn.close()
    if not route:
        session.pop("booking_draft", None)
        flash("Bus not found.", "danger")
        return redirect(url_for("trips"))

    if request.method == "POST":
        passengers = {}
        for seat_no in draft["seats"]:
            name = request.form.get(f"name_{seat_no}", "").strip()
            age = request.form.get(f"age_{seat_no}", "").strip()
            gender = request.form.get(f"gender_{seat_no}", "").strip()
            if not name or not age or not gender:
                flash("Please fill in all passenger details.", "danger")
                return redirect(url_for("passenger_details"))
            try:
                age_val = int(age)
            except ValueError:
                flash("Please enter a valid age.", "danger")
                return redirect(url_for("passenger_details"))
            passengers[str(seat_no)] = {"name": name, "age": age_val, "gender": gender}

        draft["passengers"] = passengers
        session["booking_draft"] = draft
        return redirect(url_for("payment"))

    return render_template("passenger_details.html", route=route, draft=draft)


# ----------------------------------------------------------------------
# Payment
# ----------------------------------------------------------------------
def _compute_totals(route, num_seats, coupon_code):
    subtotal = route["price"] * num_seats
    discount_route = subtotal * (route["discount_percent"] / 100.0)
    after_route_discount = subtotal - discount_route

    coupon_pct = COUPONS.get((coupon_code or "").upper(), 0)
    coupon_discount = after_route_discount * coupon_pct

    taxable = after_route_discount - coupon_discount
    gst = taxable * GST_RATE
    total = taxable + gst + PLATFORM_FEE
    return {
        "subtotal": subtotal, "route_discount": discount_route, "coupon_discount": coupon_discount,
        "coupon_valid": coupon_pct > 0, "gst": gst, "platform_fee": PLATFORM_FEE, "total": round(total, 2),
    }


def _create_booking_records(conn, draft, payment_method, totals, user_id):
    """Inserts one bookings row per seat under a shared PNR, deducts wallet
    balance if that was the chosen method, and commits. Shared by both the
    simulated-payment path and the real Razorpay-verified path so a booking
    is only ever written after payment is actually confirmed."""
    pnr = "PNR" + uuid.uuid4().hex.upper()[:8]
    per_seat_amount = round(totals["total"] / len(draft["seats"]), 2)

    for seat_no in draft["seats"]:
        p = draft["passengers"][str(seat_no)]
        ticket_code = uuid.uuid4().hex.upper()[:16]
        conn.execute(
            """INSERT INTO bookings
               (pnr, ticket_code, user_id, route_id, seat_no, journey_date,
                passenger_name, passenger_age, passenger_gender,
                amount_paid, payment_method, status, booked_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (pnr, ticket_code, user_id, draft["route_id"], seat_no, draft["journey_date"],
             p["name"], p["age"], p["gender"], per_seat_amount, payment_method,
             "CONFIRMED", datetime.utcnow().isoformat()),
        )
    if payment_method == "wallet":
        conn.execute(
            "UPDATE users SET wallet_balance = wallet_balance - ? WHERE id = ?",
            (totals["total"], user_id),
        )
    conn.commit()
    return pnr


@app.route("/payment", methods=["GET", "POST"])
@login_required
def payment():
    draft = session.get("booking_draft")
    if not draft or not draft.get("passengers"):
        flash("Please complete passenger details first.", "warning")
        return redirect(url_for("trips"))

    conn = get_db()
    route = conn.execute("SELECT * FROM routes WHERE id = ?", (draft["route_id"],)).fetchone()
    user = current_user()

    if not route:
        conn.close()
        session.pop("booking_draft", None)
        flash("Bus not found.", "danger")
        return redirect(url_for("trips"))

    if request.method == "POST":
        action = request.form.get("action", "pay")

        if action == "apply_coupon":
            draft["coupon"] = request.form.get("coupon_code", "").strip().upper()
            session["booking_draft"] = draft
            conn.close()
            return redirect(url_for("payment"))

        payment_method = request.form.get("payment_method", "upi")
        totals = _compute_totals(route, len(draft["seats"]), draft.get("coupon", ""))

        if payment_method == "wallet" and user["wallet_balance"] < totals["total"]:
            conn.close()
            flash("Insufficient wallet balance. Please choose another payment method.", "danger")
            return redirect(url_for("payment"))

        # Double-check seats are still free (protects against race conditions
        # between seat selection and final payment confirmation).
        still_booked = conn.execute(
            f"""SELECT seat_no FROM bookings WHERE route_id=? AND journey_date=? AND status='CONFIRMED'
                AND seat_no IN ({','.join('?' * len(draft['seats']))})""",
            (draft["route_id"], draft["journey_date"], *draft["seats"]),
        ).fetchall()
        if still_booked:
            conn.close()
            flash("Sorry, one of your seats was just booked by someone else. Please pick again.", "danger")
            session.pop("booking_draft", None)
            return redirect(url_for("seats", route_id=draft["route_id"], date=draft["journey_date"]))

        # --- Real payment gateway path (Razorpay TEST MODE) ---
        # Only used for UPI/Card/NetBanking/QR when RAZORPAY_KEY_ID/SECRET
        # are configured. No money moves in test mode; Razorpay simply
        # simulates a real checkout using its test card/UPI numbers.
        if payment_method in ("upi", "card", "netbanking", "qr") and RAZORPAY_ENABLED:
            try:
                order = razorpay_client.order.create({
                    "amount": int(round(totals["total"] * 100)),  # paise
                    "currency": "INR",
                    "receipt": f"draft-{session['user_id']}-{int(datetime.utcnow().timestamp())}",
                    "notes": {"route_id": str(draft["route_id"]), "user_id": str(session["user_id"])},
                })
            except Exception as e:
                conn.close()
                flash(f"Could not start payment: {e}", "danger")
                return redirect(url_for("payment"))

            session["razorpay_order"] = {
                "order_id": order["id"], "amount": order["amount"], "payment_method": payment_method,
            }
            conn.close()
            return render_template(
                "razorpay_checkout.html", key_id=RAZORPAY_KEY_ID, order=order, user=user,
                route=route, totals=totals,
            )

        # --- Wallet (always real, deducts the demo wallet_balance) ---
        # --- Simulated fallback (used automatically when Razorpay isn't configured) ---
        try:
            pnr = _create_booking_records(conn, draft, payment_method, totals, session["user_id"])
        except DB_INTEGRITY_ERRORS:
            conn.rollback()
            conn.close()
            flash("Sorry, one of your seats was just booked by someone else. Please pick again.", "danger")
            session.pop("booking_draft", None)
            return redirect(url_for("seats", route_id=draft["route_id"], date=draft["journey_date"]))

        conn.close()
        session.pop("booking_draft", None)
        return redirect(url_for("booking_success", pnr=pnr))

    totals = _compute_totals(route, len(draft["seats"]), draft.get("coupon", ""))
    conn.close()
    return render_template(
        "payment.html", route=route, draft=draft, totals=totals, user=user,
        razorpay_enabled=RAZORPAY_ENABLED,
    )


@app.route("/payment/verify", methods=["POST"])
@login_required
def payment_verify():
    """Razorpay posts here (via callback_url) after the checkout modal
    completes. We verify the cryptographic signature server-side (never
    trust the browser) before writing anything to the database."""
    draft = session.get("booking_draft")
    pending_order = session.get("razorpay_order")
    if not draft or not pending_order:
        flash("Your payment session expired. Please try again.", "danger")
        return redirect(url_for("trips"))

    razorpay_order_id = request.form.get("razorpay_order_id", "")
    razorpay_payment_id = request.form.get("razorpay_payment_id", "")
    razorpay_signature = request.form.get("razorpay_signature", "")

    if razorpay_order_id != pending_order["order_id"]:
        flash("Payment order mismatch. Please try again.", "danger")
        return redirect(url_for("payment"))

    expected_signature = hmac.new(
        RAZORPAY_KEY_SECRET.encode(), f"{razorpay_order_id}|{razorpay_payment_id}".encode(), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(expected_signature, razorpay_signature):
        flash("Payment verification failed. If any amount was deducted, it will be auto-refunded by Razorpay.", "danger")
        return redirect(url_for("payment"))

    conn = get_db()
    route = conn.execute("SELECT * FROM routes WHERE id = ?", (draft["route_id"],)).fetchone()
    if not route:
        conn.close()
        session.pop("booking_draft", None)
        session.pop("razorpay_order", None)
        flash("Bus not found.", "danger")
        return redirect(url_for("trips"))

    totals = _compute_totals(route, len(draft["seats"]), draft.get("coupon", ""))
    try:
        pnr = _create_booking_records(conn, draft, pending_order["payment_method"], totals, session["user_id"])
    except DB_INTEGRITY_ERRORS:
        conn.rollback()
        conn.close()
        flash("Payment succeeded but one of your seats was just booked by someone else. "
              "Please contact support with payment ID: " + razorpay_payment_id, "danger")
        session.pop("booking_draft", None)
        session.pop("razorpay_order", None)
        return redirect(url_for("bookings"))

    conn.close()
    session.pop("booking_draft", None)
    session.pop("razorpay_order", None)
    return redirect(url_for("booking_success", pnr=pnr))


@app.route("/booking-success/<pnr>")
@login_required
def booking_success(pnr):
    conn = get_db()
    rows = conn.execute(
        """SELECT b.*, r.source, r.destination, r.bus_name FROM bookings b
           JOIN routes r ON b.route_id = r.id WHERE b.pnr = ? AND b.user_id = ?""",
        (pnr, session["user_id"]),
    ).fetchall()
    conn.close()
    if not rows:
        flash("Booking not found.", "danger")
        return redirect(url_for("dashboard"))
    return render_template("booking_success.html", rows=rows, pnr=pnr)


# ----------------------------------------------------------------------
# My Bookings / Ticket / Cancel
# ----------------------------------------------------------------------
@app.route("/bookings")
@login_required
def bookings():
    conn = get_db()
    rows = conn.execute(
        """SELECT b.*, r.source, r.destination, r.bus_name, r.departure_time, r.arrival_time
           FROM bookings b JOIN routes r ON b.route_id = r.id
           WHERE b.user_id = ? ORDER BY b.booked_at DESC""",
        (session["user_id"],),
    ).fetchall()
    conn.close()

    grouped = {}
    for r in rows:
        grouped.setdefault(r["pnr"], []).append(r)
    booking_groups = list(grouped.values())
    return render_template("bookings.html", booking_groups=booking_groups)


@app.route("/ticket/<pnr>")
@login_required
def ticket(pnr):
    conn = get_db()
    rows = conn.execute(
        """SELECT b.*, r.source, r.destination, r.bus_name, r.departure_time, r.arrival_time, r.id AS rid
           FROM bookings b JOIN routes r ON b.route_id = r.id
           WHERE b.pnr = ?""",
        (pnr,),
    ).fetchall()
    conn.close()

    if not rows:
        flash("Ticket not found.", "danger")
        return redirect(url_for("dashboard"))
    if rows[0]["user_id"] != session["user_id"] and session.get("role") != "admin":
        flash("You do not have permission to view this ticket.", "danger")
        return redirect(url_for("dashboard"))

    qr = qrcode.make(pnr)
    buf = io.BytesIO()
    qr.save(buf, format="PNG")
    qr_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    total_amount = sum(r["amount_paid"] for r in rows)
    return render_template("ticket.html", rows=rows, pnr=pnr, qr_b64=qr_b64, total_amount=total_amount)


@app.route("/cancel/<pnr>", methods=["POST"])
@login_required
def cancel(pnr):
    conn = get_db()
    rows = conn.execute("SELECT * FROM bookings WHERE pnr = ?", (pnr,)).fetchall()
    if rows and (rows[0]["user_id"] == session["user_id"] or session.get("role") == "admin"):
        conn.execute("UPDATE bookings SET status='CANCELLED' WHERE pnr = ?", (pnr,))
        conn.commit()
        flash("Ticket cancelled successfully.", "success")
    else:
        flash("Ticket not found or not permitted.", "danger")
    conn.close()
    return redirect(url_for("bookings"))


# ----------------------------------------------------------------------
# Verification endpoint - simulates a conductor scanning the QR code
# ----------------------------------------------------------------------
@app.route("/verify/<pnr>")
def verify(pnr):
    conn = get_db()
    rows = conn.execute(
        """SELECT b.status, b.seat_no, b.passenger_name, r.source, r.destination, r.bus_name
           FROM bookings b JOIN routes r ON b.route_id = r.id WHERE b.pnr = ?""",
        (pnr,),
    ).fetchall()
    conn.close()
    if not rows:
        return jsonify(valid=False, message="Ticket not found / possibly forged"), 404
    if rows[0]["status"] != "CONFIRMED":
        return jsonify(valid=False, message=f"Ticket is {rows[0]['status']}"), 400
    return jsonify(
        valid=True, pnr=pnr, source=rows[0]["source"], destination=rows[0]["destination"],
        bus=rows[0]["bus_name"],
        passengers=[{"name": r["passenger_name"], "seat": r["seat_no"]} for r in rows],
    )


# ----------------------------------------------------------------------
# Live bus tracking (mocked -- no real GPS/telematics device connected)
# ----------------------------------------------------------------------
@app.route("/track/<int:route_id>")
@login_required
def track_bus(route_id):
    conn = get_db()
    route = conn.execute("SELECT * FROM routes WHERE id = ?", (route_id,)).fetchone()
    conn.close()
    if not route:
        flash("Bus not found.", "danger")
        return redirect(url_for("bookings"))

    # --- MOCK GPS HOOK ---
    # In production, replace this block with a real call to your fleet's
    # telematics/GPS provider API using the bus's device ID, e.g.:
    #   location = telematics_client.get_location(bus_device_id)
    rnd = random.Random(route_id + int(datetime.utcnow().strftime("%H")))
    progress = rnd.randint(20, 85)
    speed = rnd.randint(55, 82)
    stops = [route["source"], "Midway Junction", "Highway Toll Plaza", route["destination"]]
    next_stop = stops[min(len(stops) - 1, progress // 30)]
    eta_minutes = rnd.randint(25, 180)

    mock_track = {
        "progress": progress, "speed": speed, "next_stop": next_stop, "stops": stops,
        "eta_minutes": eta_minutes,
        "bus_number": f"TN-{10 + (route_id % 80):02d}-{1000 + route_id * 7}",
        "driver_name": rnd.choice(["R. Kumar", "S. Ganesan", "M. Vignesh", "A. Suresh"]),
        "driver_phone": f"9{rnd.randint(100000000, 999999999)}",
    }
    return render_template("track.html", route=route, t=mock_track)


# ----------------------------------------------------------------------
# Profile
# ----------------------------------------------------------------------
@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    conn = get_db()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        if name and phone and phone.isdigit() and len(phone) == 10:
            conn.execute("UPDATE users SET name=?, phone=? WHERE id=?", (name, phone, session["user_id"]))
            conn.commit()
            session["name"] = name
            flash("Profile updated successfully.", "success")
        else:
            flash("Please enter a valid name and 10-digit phone number.", "danger")

    user = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    booking_count = conn.execute(
        "SELECT COUNT(DISTINCT pnr) c FROM bookings WHERE user_id=?", (session["user_id"],)
    ).fetchone()["c"]
    saved_passengers = conn.execute(
        """SELECT DISTINCT passenger_name, passenger_age, passenger_gender
           FROM bookings WHERE user_id=? AND passenger_name != '' LIMIT 6""",
        (session["user_id"],),
    ).fetchall()
    conn.close()
    return render_template("profile.html", user=user, booking_count=booking_count, saved_passengers=saved_passengers)


# ----------------------------------------------------------------------
# Admin routes
# ----------------------------------------------------------------------
@app.route("/admin")
@login_required
@admin_required
def admin_dashboard():
    conn = get_db()
    routes = conn.execute("SELECT * FROM routes ORDER BY id").fetchall()
    bookings_rows = conn.execute(
        """SELECT b.*, r.source, r.destination, u.name AS passenger_account, u.email
           FROM bookings b JOIN routes r ON b.route_id = r.id JOIN users u ON b.user_id = u.id
           ORDER BY b.booked_at DESC"""
    ).fetchall()
    conn.close()
    return render_template("admin.html", routes=routes, bookings=bookings_rows)


@app.route("/admin/route/add", methods=["POST"])
@login_required
@admin_required
def admin_add_route():
    conn = get_db()
    amenities = ",".join(request.form.getlist("amenities"))
    conn.execute(
        """INSERT INTO routes
           (source, destination, bus_name, bus_type, seat_type, departure_time, arrival_time,
            duration, rating, amenities, discount_percent, total_seats, price)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            request.form["source"], request.form["destination"], request.form["bus_name"],
            request.form.get("bus_type", "AC"), request.form.get("seat_type", "Seater"),
            request.form["departure_time"], request.form.get("arrival_time", ""),
            request.form.get("duration", ""), float(request.form.get("rating", 4.0) or 4.0),
            amenities or "charging", int(request.form.get("discount_percent", 0) or 0),
            int(request.form["total_seats"]), float(request.form["price"]),
        ),
    )
    conn.commit()
    conn.close()
    flash("Route added.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/route/delete/<int:route_id>", methods=["POST"])
@login_required
@admin_required
def admin_delete_route(route_id):
    conn = get_db()
    conn.execute("DELETE FROM routes WHERE id = ?", (route_id,))
    conn.commit()
    conn.close()
    flash("Route removed.", "success")
    return redirect(url_for("admin_dashboard"))


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", 5001))
    app.run(host="0.0.0.0", port=port, debug=True)
else:
    init_db()
