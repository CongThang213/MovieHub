"""Idempotent demo data seed.

    python -m scripts.seed          (inside the api container or with DATABASE_URL set)

Safe to run repeatedly: rows use fixed ids and ON CONFLICT DO NOTHING.
"""
import os
import sys
from datetime import datetime, timedelta

import psycopg

HALL_ROWS = "ABC"
SEATS_PER_ROW = 8


def _dsn() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set")
    return url.replace("postgresql+psycopg://", "postgresql://")


def seed(conn: psycopg.Connection) -> dict:
    now = datetime.utcnow().replace(minute=0, second=0, microsecond=0)
    today = now.replace(hour=0)  # film dates are date-only
    cur = conn.cursor()

    def ins(sql, *rows):
        for r in rows:
            cur.execute(sql + " ON CONFLICT DO NOTHING", r)

    ins("INSERT INTO cities(id,name,country) VALUES (%s,%s,%s)",
        ("city-hn", "Hanoi", "VN"), ("city-hcm", "Ho Chi Minh City", "VN"))
    ins("INSERT INTO users(id,email,name,account_type,created_at,password_hash) VALUES (%s,%s,%s,%s,%s,'!')",
        ("demo-admin", "admin@example.com", "Demo Admin", "ADMIN", now),
        ("demo-user-1", "user1@example.com", "Demo User 1", "CUSTOMER", now),
        ("demo-user-2", "user2@example.com", "Demo User 2", "CUSTOMER", now))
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
    with psycopg.connect(_dsn()) as connection:
        result = seed(connection)
    print("Seed complete:", result)
    print("Demo tokens (only work when FAKE_AUTH_ENABLED=true):")
    print("  admin:    Authorization: Bearer fake:demo-admin:admin@example.com:admin")
    print("  customer: Authorization: Bearer fake:demo-user-1:user1@example.com:customer")
