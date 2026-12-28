"""SQLite database setup, helpers, and initial seed data for Vidyambha."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from typing import Iterator

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("VIDYAMBHA_DB_PATH", os.path.join(BASE_DIR, "vidyambha.db"))


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with row dicts and foreign keys enabled."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin','parent','teacher')),
    student_slug TEXT UNIQUE,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (student_slug) REFERENCES students(slug) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pods (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    city TEXT NOT NULL,
    area TEXT NOT NULL,
    hub TEXT NOT NULL,
    title TEXT NOT NULL,
    subject TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'Level 2',
    tod TEXT NOT NULL,
    time_label TEXT NOT NULL,
    tutor TEXT NOT NULL,
    college TEXT NOT NULL,
    mode TEXT NOT NULL,
    fee INTEGER NOT NULL DEFAULT 600,
    cap INTEGER NOT NULL DEFAULT 6,
    enrolled INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pod_id TEXT NOT NULL,
    student_name TEXT NOT NULL,
    student_slug TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (pod_id, student_slug),
    FOREIGN KEY (pod_id) REFERENCES pods(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS doubts (
    id TEXT PRIMARY KEY,
    city TEXT NOT NULL,
    subject TEXT NOT NULL,
    tod TEXT NOT NULL,
    topic TEXT NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Waiting for mentor',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS mentors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    city TEXT NOT NULL,
    name TEXT NOT NULL,
    college TEXT NOT NULL,
    focus TEXT NOT NULL,
    tod TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS applicants (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    college TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'India',
    city TEXT NOT NULL,
    area TEXT NOT NULL DEFAULT '',
    interest TEXT NOT NULL,
    exp TEXT NOT NULL,
    bio TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Applied',
    score INTEGER NOT NULL DEFAULT 75,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS training_modules (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    grade TEXT NOT NULL,
    mentor TEXT NOT NULL,
    score TEXT NOT NULL,
    gain TEXT NOT NULL,
    att TEXT NOT NULL,
    att_sub TEXT NOT NULL,
    screen_cap INTEGER NOT NULL DEFAULT 20,
    whatsapp_summary INTEGER NOT NULL DEFAULT 1,
    checkin_alerts INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS student_time_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    day_index INTEGER NOT NULL,
    day_label TEXT NOT NULL,
    offline_min INTEGER NOT NULL DEFAULT 0,
    online_min INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS student_outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    subject TEXT NOT NULL,
    baseline_pct INTEGER NOT NULL,
    current_pct INTEGER NOT NULL,
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS student_homework (
    id TEXT PRIMARY KEY,
    student_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    meta TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS student_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    dt_label TEXT NOT NULL,
    title TEXT NOT NULL,
    note TEXT NOT NULL,
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS parent_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_slug TEXT NOT NULL,
    mentor_name TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS demo_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_type TEXT NOT NULL DEFAULT 'Free Sunday Demo',
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    location TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS trial_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    board TEXT NOT NULL,
    student_class TEXT NOT NULL,
    preferred_time TEXT NOT NULL,
    subjects TEXT NOT NULL,
    parent_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def init_db() -> None:
    """Create tables if needed and seed initial data on an empty database."""
    with get_db() as conn:
        conn.executescript(SCHEMA_SQL)

        # Migrate legacy one-booking-per-pod schema to per-student bookings.
        booking_columns = {r["name"] for r in conn.execute("PRAGMA table_info(bookings)").fetchall()}
        unique_single_pod = False
        for idx in conn.execute("PRAGMA index_list(bookings)").fetchall():
            if idx["unique"]:
                cols = [r["name"] for r in conn.execute(f"PRAGMA index_info({idx['name']})").fetchall()]
                if cols == ["pod_id"]:
                    unique_single_pod = True
        if "student_slug" not in booking_columns or unique_single_pod:
            conn.execute("ALTER TABLE bookings RENAME TO bookings_legacy")
            conn.execute("""CREATE TABLE bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pod_id TEXT NOT NULL,
                student_name TEXT NOT NULL,
                student_slug TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                UNIQUE (pod_id, student_slug),
                FOREIGN KEY (pod_id) REFERENCES pods(id) ON DELETE CASCADE
            )""")
            legacy_cols = {r["name"] for r in conn.execute("PRAGMA table_info(bookings_legacy)").fetchall()}
            slug_expr = "student_slug" if "student_slug" in legacy_cols else "NULL"
            conn.execute(f"INSERT INTO bookings (id, pod_id, student_name, student_slug, created_at) SELECT id, pod_id, student_name, {slug_expr}, created_at FROM bookings_legacy")
            conn.execute("DROP TABLE bookings_legacy")

        if conn.execute("SELECT COUNT(*) FROM pods").fetchone()[0] == 0:
            conn.executemany(
                """
                INSERT INTO pods
                    (id, state, city, area, hub, title, subject, level, tod, time_label, tutor, college, mode, fee, cap, enrolled)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ("v1", "Gujarat", "Vadodara", "Alkapuri", "Alkapuri Public Library", "Visual Fractions & Puzzle Pod", "Maths", "Level 2", "Morning", "Sun 8:30 AM", "Aarav Patel", "MSU Baroda", "Offline-First", 600, 6, 4),
                    ("v2", "Gujarat", "Vadodara", "Gotri", "Gotri Park Clubhouse", "Everyday Science Lab (No-Screen)", "Science", "Level 1", "Afternoon", "Sat 2:30 PM", "Riya Shah", "Parul Univ.", "Offline-First", 550, 6, 5),
                    ("a1", "Gujarat", "Ahmedabad", "Maninagar", "Maninagar Reading Hall", "No-Fear Maths Circle", "Maths", "Level 1", "Morning", "Sun 9:00 AM", "Dhruv Modi", "LD Engg", "Offline-First", 600, 6, 4),
                    ("p1", "Maharashtra", "Pune", "Kothrud", "Kothrud Community Hall", "Geometry & Logic Pod", "Maths", "Level 2", "Evening", "Sat 5:00 PM", "Tanvi Kulkarni", "COEP Pune", "Offline-First", 650, 6, 4),
                    ("b1", "Karnataka", "Bengaluru", "Indiranagar", "Neighborhood Library", "Logic & Beginner Coding", "Coding", "Level 3", "Evening", "Fri 6:00 PM", "Ananya Rao", "RVCE", "Hybrid", 700, 6, 4),
                    ("j1", "Rajasthan", "Jaipur", "Malviya Nagar", "Short Live Board", "Calm Night Doubt Room", "Science", "Level 2", "Night", "8:30 PM", "Vikram Singh", "MNIT Jaipur", "Short Online Doubt", 500, 5, 3),
                ],
            )
            conn.execute(
                "INSERT INTO bookings (pod_id, student_name) VALUES (?, ?)",
                ("v1", "Aarav"),
            )

        if conn.execute("SELECT COUNT(*) FROM doubts").fetchone()[0] == 0:
            conn.executemany(
                """
                INSERT INTO doubts (id, city, subject, tod, topic, text, status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ("d1", "Vadodara", "Maths", "Evening", "Negative numbers on number line", "Can we draw subtracting a negative number together?", "Matched: Aarav Patel"),
                    ("d2", "Pune", "Science", "Night", "Series circuits brightness", "Why does a bulb get dimmer when a second bulb is added?", "Waiting for mentor"),
                ],
            )

        if conn.execute("SELECT COUNT(*) FROM mentors").fetchone()[0] == 0:
            conn.executemany(
                """
                INSERT INTO mentors (city, name, college, focus, tod)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    ("Vadodara", "Aarav Patel", "MSU Baroda", "Visual Maths & TaRL basics", "Sun 8:30 AM · Offline"),
                    ("Vadodara", "Riya Shah", "Parul Univ.", "Hands-on Science demos", "Sat 2:30 PM · Offline"),
                    ("Pune", "Tanvi Kulkarni", "COEP Pune", "Geometry & exam calm", "Sat 5:00 PM · Offline"),
                    ("Bengaluru", "Ananya Rao", "RVCE", "Logic & coding puzzles", "Fri 6:00 PM · Hybrid"),
                ],
            )

        if conn.execute("SELECT COUNT(*) FROM applicants").fetchone()[0] == 0:
            conn.executemany(
                """
                INSERT INTO applicants (id, name, college, state, city, area, interest, exp, bio, status, score)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ("ap1", "Ishita Sen", "MSU Baroda", "Gujarat", "Vadodara", "Alkapuri", "Maths", "Experienced", "Love making fractions visual with kids.", "In Training", 94),
                    ("ap2", "Dev Patel", "NIT Surat", "Gujarat", "Surat", "Adajan", "Coding", "Intermediate", "Peer coding mentor in college club.", "Applied", 85),
                    ("ap3", "Kavya Menon", "St. Xavier's", "Maharashtra", "Mumbai", "Dadar", "English", "Experienced", "Storytelling & spoken English volunteer.", "Verified", 96),
                ],
            )

        if conn.execute("SELECT COUNT(*) FROM training_modules").fetchone()[0] == 0:
            conn.executemany(
                """
                INSERT INTO training_modules (id, title, done, sort_order)
                VALUES (?, ?, ?, ?)
                """,
                [
                    ("t1", "TaRL Level-Based Pedagogy", 1, 1),
                    ("t2", "Whiteboard & Zero-Screen Games", 1, 2),
                    ("t3", "Offline Safety & Parent Trust", 0, 3),
                    ("t4", "5-Min Demo Lesson Review", 0, 4),
                ],
            )

        if conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] == 0:
            cur = conn.execute(
                """
                INSERT INTO students
                    (slug, name, grade, mentor, score, gain, att, att_sub, screen_cap, whatsapp_summary, checkin_alerts)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("aarav", "Aarav", "Grade 7", "Aarav Patel (MSU Baroda)", "82%", "+18% vs baseline", "92%", "11 / 12 verified", 20, 1, 1),
            )
            aarav_id = cur.lastrowid

            cur = conn.execute(
                """
                INSERT INTO students
                    (slug, name, grade, mentor, score, gain, att, att_sub, screen_cap, whatsapp_summary, checkin_alerts)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("riya", "Riya", "Grade 5", "Riya Shah (Parul Univ.)", "86%", "+21% vs baseline", "100%", "10 / 10 verified", 20, 1, 1),
            )
            riya_id = cur.lastrowid

            days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
            aarav_off = [0, 0, 0, 0, 0, 30, 60]
            aarav_on = [12, 0, 15, 0, 15, 0, 0]
            riya_off = [0, 0, 0, 0, 0, 75, 0]
            riya_on = [10, 0, 10, 0, 10, 0, 0]

            conn.executemany(
                "INSERT INTO student_time_logs (student_id, day_index, day_label, offline_min, online_min) VALUES (?, ?, ?, ?, ?)",
                [(aarav_id, i, d, aarav_off[i], aarav_on[i]) for i, d in enumerate(days)]
                + [(riya_id, i, d, riya_off[i], riya_on[i]) for i, d in enumerate(days)],
            )

            conn.executemany(
                "INSERT INTO student_outcomes (student_id, subject, baseline_pct, current_pct) VALUES (?, ?, ?, ?)",
                [
                    (aarav_id, "Maths (Fractions & Integers)", 48, 84),
                    (aarav_id, "Science (Electricity)", 55, 79),
                    (aarav_id, "English (Reading)", 62, 83),
                    (riya_id, "Maths (Multiplication)", 52, 88),
                    (riya_id, "Science (Plants & Water)", 60, 85),
                    (riya_id, "English (Storytelling)", 58, 84),
                ],
            )

            conn.executemany(
                "INSERT INTO student_homework (id, student_id, title, meta, done) VALUES (?, ?, ?, ?, ?)",
                [
                    ("h1", aarav_id, "Fold paper into 3/8 & 1/2", "Maths · No-Screen", 1),
                    ("h2", aarav_id, "5 negative-number line hops", "Maths · Notebook", 1),
                    ("h3", aarav_id, "Spot 3 simple machines at home", "Science · No-Screen", 1),
                    ("h4", aarav_id, "2-min Fraction Pizza quiz", "Maths · Due Fri", 0),
                    ("r1", riya_id, "Draw a leaf & label 3 parts", "Science · Notebook", 1),
                    ("r2", riya_id, "3x dice multiplication game", "Maths · No-Screen", 1),
                    ("r3", riya_id, "Read 1 short story aloud", "English · Due Sat", 0),
                ],
            )

            conn.executemany(
                "INSERT INTO student_sessions (student_id, dt_label, title, note) VALUES (?, ?, ?, ?)",
                [
                    (aarav_id, "Sun · 8:30 AM", "Visual Fractions Pod (Offline)", "Explained equivalent fractions clearly to peers!"),
                    (aarav_id, "Wed · 5:30 PM", "Number Line Doubt Check (15m)", "Cleared subtracting negative numbers."),
                    (riya_id, "Sat · 2:30 PM", "Everyday Science Lab (Offline)", "Loved building the simple water filter demo."),
                    (riya_id, "Thu · 6:00 PM", "Tables Confidence Chat (10m)", "Mastered 7x and 8x tables calmly."),
                ],
            )
