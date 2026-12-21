"""Idempotent demo data seed.

    python -m scripts.seed          (inside the api container or with DATABASE_URL set)

Safe to run repeatedly: rows use fixed ids and ON CONFLICT DO NOTHING.
"""
import os
import sys
import uuid
from datetime import datetime, timedelta

import bcrypt
import psycopg

# Demo accounts. Ids are derived from the email so re-running the seed is idempotent.
_ID_NAMESPACE = uuid.UUID("6f1f0a6e-5c1e-4c5e-9d3a-0a1b2c3d4e5f")
DEMO_ADMIN_EMAIL = "admin@example.com"
DEMO_USER1_EMAIL = "user1@example.com"
DEMO_USER2_EMAIL = "user2@example.com"

# Local-development passwords, used ONLY when SEED_*_PASSWORD is not set and the
# environment is not production. They are public (they are in this file): never
# valid for a real deployment, where the seed refuses to run without real values.
DEV_ADMIN_PASSWORD = "Dev-Admin#2026"
DEV_USER_PASSWORD = "Dev-User#2026"

HALL_ROWS = "ABC"


def user_id(email: str) -> str:
    return str(uuid.uuid5(_ID_NAMESPACE, email))


def hash_password(password: str, rounds: int | None = None) -> str:
    rounds = rounds or int(os.environ.get("BCRYPT_ROUNDS", "12"))
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=rounds)).decode()


def resolve_passwords(environment: str) -> tuple[str, str]:
    """(admin_password, user_password). Production must supply both explicitly."""
    admin = os.environ.get("SEED_ADMIN_PASSWORD")
    user = os.environ.get("SEED_USER_PASSWORD")
    if environment.strip().lower() in {"production", "prod"}:
        if not admin or not user:
            sys.exit(
                "Refusing to seed in production without SEED_ADMIN_PASSWORD and "
                "SEED_USER_PASSWORD (no default passwords are used in production)."
            )
        if admin == DEV_ADMIN_PASSWORD or user == DEV_USER_PASSWORD:
            sys.exit("Refusing to seed in production with the public dev passwords.")
    return admin or DEV_ADMIN_PASSWORD, user or DEV_USER_PASSWORD

SEATS_PER_ROW = 8


def _dsn() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set")
    return url.replace("postgresql+psycopg://", "postgresql://")


def seed(
    conn: psycopg.Connection,
    admin_password: str = DEV_ADMIN_PASSWORD,
    user_password: str = DEV_USER_PASSWORD,
) -> dict:
    now = datetime.utcnow().replace(minute=0, second=0, microsecond=0)
    today = now.replace(hour=0)  # film dates are date-only
    cur = conn.cursor()

    def ins(sql, *rows):
        for r in rows:
            cur.execute(sql + " ON CONFLICT DO NOTHING", r)

    ins("INSERT INTO cities(id,name,country) VALUES (%s,%s,%s)",
        ("city-hn", "Hanoi", "VN"), ("city-hcm", "Ho Chi Minh City", "VN"))
    admin_hash = hash_password(admin_password)
    user_hash = hash_password(user_password)
    ins("INSERT INTO users(id,email,name,account_type,created_at,password_hash) "
        "VALUES (%s,%s,%s,%s,%s,%s)",
        (user_id(DEMO_ADMIN_EMAIL), DEMO_ADMIN_EMAIL, "Demo Admin", "ADMIN", now, admin_hash),
        (user_id(DEMO_USER1_EMAIL), DEMO_USER1_EMAIL, "Demo User 1", "CUSTOMER", now, user_hash),
        (user_id(DEMO_USER2_EMAIL), DEMO_USER2_EMAIL, "Demo User 2", "CUSTOMER", now, user_hash))
    ins("INSERT INTO genres(id,name) VALUES (%s,%s)",
        ("genre-action", "Action"), ("genre-drama", "Drama"), ("genre-comedy", "Comedy"))
    ins("INSERT INTO film_formats(id,name,description,surcharge) VALUES (%s,%s,%s,%s)",
        ("fmt-2d", "2D", "Standard 2D", 0), ("fmt-3d", "3D", "3D with glasses", 20000))
    ins("INSERT INTO seat_categories(id,name,base_price,attributes) VALUES (%s,%s,%s,%s)",
        ("cat-standard", "Standard", 80000, None), ("cat-vip", "VIP", 120000, None))
    ins("INSERT INTO payment_methods(id,name,active,surcharge) VALUES (%s,%s,%s,%s)",
        ("pm-vnpay", "VNPay", True, 0))

    films = [
        ("film-1", "Demo Film: Night Run", 118, "genre-action"),
        ("film-2", "Demo Film: Quiet Harbor", 104, "genre-drama"),
        ("film-3", "Demo Film: Double Take", 96, "genre-comedy"),
    ]
    for fid, title, mins, genre in films:
        ins("INSERT INTO films(id,title,votes,rating,description,duration_minutes,movie_begin_date,movie_end_date) "
            "VALUES (%s,%s,0,0,%s,%s,%s,%s)",
            (fid, title, "Demo data", mins, today - timedelta(days=7), today + timedelta(days=60)))
        ins("INSERT INTO film_genres(film_id,genre_id) VALUES (%s,%s)", (fid, genre))

    ins("INSERT INTO cinemas(id,city_id,name,address,lat,long,rating) VALUES (%s,%s,%s,%s,%s,%s,%s)",
        ("cinema-1", "city-hn", "MovieHub Hanoi", "1 Demo Street, Hanoi", 21.0285, 105.8542, 4.5))
    ins("INSERT INTO halls(id,cinema_id,name,capacity,description) VALUES (%s,%s,%s,%s,%s)",
        ("hall-1", "cinema-1", "Hall 1", len(HALL_ROWS) * SEATS_PER_ROW, "Demo hall"))
    for order, label in enumerate(HALL_ROWS, start=1):
        ins("INSERT INTO seat_rows(id,hall_id,row_label,row_order) VALUES (%s,%s,%s,%s)",
            (f"row-1-{label}", "hall-1", label, order))
        for n in range(1, SEATS_PER_ROW + 1):
            cat = "cat-vip" if label == "C" else "cat-standard"
            ins("INSERT INTO seats(id,row_id,category_id,seat_number,pos_x,pos_y,is_accessible,external_label) "
                "VALUES (%s,%s,%s,%s,%s,%s,false,%s)",
                (f"seat-1-{label}{n}", f"row-1-{label}", cat, n, n, order, f"{label}{n}"))

    k = 0
    for day in range(1, 4):
        for fid, *_ in films:
            k += 1
            start = (now + timedelta(days=day)).replace(hour=10 + 3 * (k % 4))
            ins("INSERT INTO showtimes(id,hall_id,film_id,film_format_id,start_time,end_time,available_seats) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (f"show-{k}", "hall-1", fid, "fmt-2d", start, start + timedelta(hours=2),
                 len(HALL_ROWS) * SEATS_PER_ROW))
    conn.commit()

    counts = {}
    for t in ("films", "showtimes", "seats", "users"):
        cur.execute(f"SELECT count(*) FROM {t}")
        counts[t] = cur.fetchone()[0]
    return counts


if __name__ == "__main__":
    admin_pw, user_pw = resolve_passwords(os.environ.get("ENVIRONMENT", "development"))
    with psycopg.connect(_dsn()) as connection:
        result = seed(connection, admin_pw, user_pw)
    print("Seed complete:", result)
    print(f"Demo logins (POST /auth/login): {DEMO_ADMIN_EMAIL} (admin), "
          f"{DEMO_USER1_EMAIL} and {DEMO_USER2_EMAIL} (customers)")
    if admin_pw == DEV_ADMIN_PASSWORD or user_pw == DEV_USER_PASSWORD:
        print("Using the public DEV passwords from scripts/seed.py (development only).")
