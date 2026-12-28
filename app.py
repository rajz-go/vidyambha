"""Flask backend server connecting all Vidyambha pages and SQLite data."""

from __future__ import annotations

import os
import re
import time
import secrets
from functools import wraps
from typing import Any

from flask import Flask, Response, jsonify, render_template, request, session
from werkzeug.security import generate_password_hash, check_password_hash
import click

from db import DB_PATH, get_db, init_db

app = Flask(__name__)
app.config.update(
    JSON_SORT_KEYS=False,
    SECRET_KEY=os.environ.get("VIDYAMBHA_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("VIDYAMBHA_COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
)



def current_user() -> dict[str, Any] | None:
    uid = session.get("user_id")
    if not uid:
        return None
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, username, role, student_slug, active FROM users WHERE id = ?", (uid,)
        ).fetchone()
    if not row or not row["active"]:
        session.clear()
        return None
    return dict(row)


def login_required(*roles: str):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            user = current_user()
            if not user:
                return jsonify({"error": "Login required."}), 401
            if roles and user["role"] not in roles:
                return jsonify({"error": "You do not have permission for this action."}), 403
            if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
                token = request.headers.get("X-CSRF-Token", "")
                if not token or not secrets.compare_digest(token, session.get("csrf_token", "")):
                    return jsonify({"error": "Security token missing or expired. Refresh and try again."}), 403
            return fn(*args, **kwargs)
        return wrapped
    return decorate


@app.route("/api/auth/me", methods=["GET"])
def auth_me():
    user = current_user()
    if user and not session.get("csrf_token"):
        session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify({"user": user, "csrfToken": session.get("csrf_token") if user else None})


@app.route("/api/auth/login", methods=["POST"])
def auth_login():
    data = _json_body()
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    if not username or not password:
        return jsonify({"error": "Username and password are required."}), 400
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ? AND active = 1", (username,)).fetchone()
    if not row or not check_password_hash(row["password_hash"], password):
        return jsonify({"error": "Invalid username or password."}), 401
    session.clear()
    session.permanent = True
    session["user_id"] = row["id"]
    session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify({"user": {"id": row["id"], "username": row["username"], "role": row["role"], "student_slug": row["student_slug"]}, "csrfToken": session["csrf_token"]})


@app.route("/api/auth/logout", methods=["POST"])
@login_required()
def auth_logout():
    session.clear()
    return jsonify({"ok": True})


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.password_option()
def create_admin(username: str, password: str):
    """Create the first administrator account from the server terminal."""
    username = username.strip()
    if len(username) < 3 or len(password) < 12:
        raise click.ClickException("Username must be 3+ characters and password at least 12 characters.")
    with get_db() as conn:
        if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            raise click.ClickException("That username already exists.")
        conn.execute("INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')", (username, generate_password_hash(password)))
    click.echo("Admin account created.")


ALLOWED_TOD = {"Morning", "Afternoon", "Evening", "Night"}
ALLOWED_SUBJECTS = {"Maths", "Science", "English", "Coding", "Social Science", "Hindi"}
ALLOWED_MODES = {"Offline-First", "Hybrid", "Short Online Doubt"}
ALLOWED_BOARDS = {"CBSE", "ICSE"}
PHONE_RE = re.compile(r"^[6-9]\d{9}$")


def _new_id(prefix: str) -> str:
    return f"{prefix}{int(time.time() * 1000)}"


def _json_body() -> dict[str, Any]:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _fetch_pods(
    conn,
    *,
    city: str | None = None,
    tod: str | None = None,
    subject: str | None = None,
    mode: str | None = None,
    student_slug: str | None = None,
) -> list[dict[str, Any]]:
    sql = """
        SELECT p.*, CASE WHEN b.pod_id IS NOT NULL THEN 1 ELSE 0 END AS booked
        FROM pods p
        LEFT JOIN bookings b ON b.pod_id = p.id AND b.student_slug = ?
        WHERE 1=1
    """
    params: list[Any] = [student_slug or ""]
    if city and city.lower() not in {"all", "all india", "all districts"}:
        sql += " AND LOWER(p.city) LIKE ?"
        params.append(f"%{city.lower()}%")
    if tod and tod != "All":
        sql += " AND p.tod = ?"
        params.append(tod)
    if subject and subject != "All":
        sql += " AND p.subject = ?"
        params.append(subject)
    if mode and mode != "All":
        sql += " AND p.mode = ?"
        params.append(mode)
    sql += " ORDER BY p.created_at DESC, p.id ASC"

    rows = conn.execute(sql, params).fetchall()
    return [
        {
            "id": r["id"],
            "state": r["state"],
            "city": r["city"],
            "area": r["area"],
            "hub": r["hub"],
            "title": r["title"],
            "subject": r["subject"],
            "level": r["level"],
            "tod": r["tod"],
            "time": r["time_label"],
            "tutor": r["tutor"],
            "college": r["college"],
            "mode": r["mode"],
            "fee": r["fee"],
            "cap": r["cap"],
            "enrolled": r["enrolled"],
            "booked": bool(r["booked"]),
        }
        for r in rows
    ]


def _fetch_doubts(conn) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, city, subject, tod, topic, text, status, created_at FROM doubts ORDER BY created_at DESC, id DESC"
    ).fetchall()
    return [dict(r) for r in rows]


def _fetch_mentors(conn) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, city, name, college, focus, tod FROM mentors ORDER BY id ASC"
    ).fetchall()
    return [dict(r) for r in rows]


def _fetch_applicants(conn, status: str | None = None) -> list[dict[str, Any]]:
    if status and status != "All":
        rows = conn.execute(
            "SELECT * FROM applicants WHERE status = ? ORDER BY created_at DESC, id DESC",
            (status,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM applicants ORDER BY created_at DESC, id DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def _fetch_training_modules(conn) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, title, done FROM training_modules ORDER BY sort_order ASC, id ASC"
    ).fetchall()
    return [{"id": r["id"], "title": r["title"], "done": bool(r["done"])} for r in rows]


def _fetch_parent_data(conn) -> dict[str, dict[str, Any]]:
    students = conn.execute("SELECT * FROM students ORDER BY id ASC").fetchall()
    result: dict[str, dict[str, Any]] = {}
    for s in students:
        sid = s["id"]
        logs = conn.execute(
            "SELECT day_label, offline_min, online_min FROM student_time_logs WHERE student_id = ? ORDER BY day_index ASC",
            (sid,),
        ).fetchall()
        outcomes = conn.execute(
            "SELECT subject, baseline_pct, current_pct FROM student_outcomes WHERE student_id = ? ORDER BY id ASC",
            (sid,),
        ).fetchall()
        hw = conn.execute(
            "SELECT id, title, meta, done FROM student_homework WHERE student_id = ? ORDER BY id ASC",
            (sid,),
        ).fetchall()
        sessions = conn.execute(
            "SELECT dt_label, title, note FROM student_sessions WHERE student_id = ? ORDER BY id ASC",
            (sid,),
        ).fetchall()
        result[s["slug"]] = {
            "name": s["name"],
            "grade": s["grade"],
            "mentor": s["mentor"],
            "score": s["score"],
            "gain": s["gain"],
            "att": s["att"],
            "attSub": s["att_sub"],
            "screenCap": s["screen_cap"],
            "whatsappSummary": bool(s["whatsapp_summary"]),
            "checkinAlerts": bool(s["checkin_alerts"]),
            "days": [r["day_label"] for r in logs],
            "off": [r["offline_min"] for r in logs],
            "on": [r["online_min"] for r in logs],
            "outcomes": [
                {"s": r["subject"], "base": r["baseline_pct"], "curr": r["current_pct"]}
                for r in outcomes
            ],
            "hw": [
                {"id": r["id"], "t": r["title"], "m": r["meta"], "done": bool(r["done"])}
                for r in hw
            ],
            "sessions": [
                {"dt": r["dt_label"], "title": r["title"], "note": r["note"]}
                for r in sessions
            ],
        }
    return result


# -------------------- HTML Pages --------------------

@app.route("/")
def home():
    return render_template("index.html")


@app.route("/contact")
def contact():
    return render_template("contact.html")


@app.route("/admin")
@login_required("admin")
def admin():
    return render_template("index.html")


# -------------------- Health & Bootstrap --------------------

@app.route("/api/health")
def api_health():
    return jsonify({"status": "ok", "db": os.path.basename(DB_PATH)})


@app.route("/api/bootstrap")
def api_bootstrap():
    with get_db() as conn:
        return jsonify(
            {
                "slots": _fetch_pods(conn, student_slug=(current_user() or {}).get("student_slug")),
                "doubts": _fetch_doubts(conn) if (current_user() or {}).get("role") in {"admin", "teacher"} else [],
                "mentors": _fetch_mentors(conn),
                "applicants": _fetch_applicants(conn) if (current_user() or {}).get("role") in {"admin", "teacher"} else [],
                "trainingModules": _fetch_training_modules(conn) if (current_user() or {}).get("role") in {"admin", "teacher"} else [],
                "parentData": _fetch_parent_data(conn) if (current_user() or {}).get("role") == "admin" else {},
            }
        )


@app.route("/api/stats")
@login_required("admin")
def api_stats():
    city = request.args.get("city", "").strip()
    with get_db() as conn:
        pods = _fetch_pods(conn, city=city or None)
        rev = sum(p["fee"] * p["enrolled"] for p in pods)
        sal = len(pods) * 2500
        counts = {
            "pods": conn.execute("SELECT COUNT(*) FROM pods").fetchone()[0],
            "bookings": conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0],
            "doubts": conn.execute("SELECT COUNT(*) FROM doubts").fetchone()[0],
            "applicants": conn.execute("SELECT COUNT(*) FROM applicants").fetchone()[0],
            "verifiedTutors": conn.execute(
                "SELECT COUNT(*) FROM applicants WHERE status = 'Verified'"
            ).fetchone()[0],
            "demos": conn.execute("SELECT COUNT(*) FROM demo_requests").fetchone()[0],
            "trials": conn.execute("SELECT COUNT(*) FROM trial_requests").fetchone()[0],
            "parentMessages": conn.execute("SELECT COUNT(*) FROM parent_messages").fetchone()[0],
        }
        return jsonify(
            {
                "filteredPods": len(pods),
                "monthlyRevenue": rev,
                "trainerSalary": sal,
                "opsBalance": rev - sal,
                "counts": counts,
            }
        )


# -------------------- Pods & Bookings --------------------

@app.route("/api/pods", methods=["GET"])
def list_pods():
    with get_db() as conn:
        pods = _fetch_pods(
            conn,
            city=request.args.get("city"),
            tod=request.args.get("tod"),
            subject=request.args.get("subject"),
            mode=request.args.get("mode"),
            student_slug=(current_user() or {}).get("student_slug"),
        )
    return jsonify(pods)


@app.route("/api/pods", methods=["POST"])
@login_required("admin", "teacher")
def create_pod():
    data = _json_body()
    title = str(data.get("title", "")).strip()
    state_name = str(data.get("state", "India")).strip() or "India"
    city = str(data.get("city", "")).strip()
    area = str(data.get("area", "")).strip()
    hub = str(data.get("hub", "")).strip()
    subject = str(data.get("subject", "Maths")).strip()
    mode = str(data.get("mode", "Offline-First")).strip()
    tod = str(data.get("tod", "Evening")).strip()
    time_label = str(data.get("time", "")).strip()

    if not all([title, city, area, hub, time_label]):
        return jsonify({"error": "Title, city, area, hub, and time are required."}), 400
    if tod not in ALLOWED_TOD:
        tod = "Evening"
    if mode not in ALLOWED_MODES:
        mode = "Offline-First"
    if subject not in ALLOWED_SUBJECTS:
        subject = "Maths"

    try:
        fee = max(100, min(5000, int(data.get("fee", 600))))
    except (TypeError, ValueError):
        fee = 600
    try:
        cap = max(1, min(30, int(data.get("cap", 6))))
    except (TypeError, ValueError):
        cap = 6

    pod_id = _new_id("p")
    tutor = str(data.get("tutor", "You (Verified)")).strip() or "You (Verified)"
    college = str(data.get("college", "Trained Mentor")).strip() or "Trained Mentor"
    level = str(data.get("level", "Level 2")).strip() or "Level 2"

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO pods
                (id, state, city, area, hub, title, subject, level, tod, time_label, tutor, college, mode, fee, cap, enrolled)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (pod_id, state_name, city, area, hub, title, subject, level, tod, time_label, tutor, college, mode, fee, cap, 1),
        )
        pod = _fetch_pods(conn)
        created = next((p for p in pod if p["id"] == pod_id), None)

    return jsonify(created), 201


@app.route("/api/pods/<pod_id>/toggle-booking", methods=["POST"])
@login_required("parent")
def toggle_pod_booking(pod_id: str):
    user = current_user()
    with get_db() as conn:
        student = conn.execute("SELECT name FROM students WHERE slug = ?", (user["student_slug"],)).fetchone()
        if not student:
            return jsonify({"error": "Parent account is not linked to a student."}), 403
        student_name = student["name"]
        pod = conn.execute("SELECT id, title, cap, enrolled FROM pods WHERE id = ?", (pod_id,)).fetchone()
        if not pod:
            return jsonify({"error": "Pod not found."}), 404

        existing = conn.execute("SELECT id FROM bookings WHERE pod_id = ? AND student_slug = ?", (pod_id, user["student_slug"])).fetchone()
        if existing:
            conn.execute("DELETE FROM bookings WHERE id = ?", (existing["id"],))
            new_enrolled = max(0, pod["enrolled"] - 1)
            booked = False
        else:
            if pod["enrolled"] >= pod["cap"]:
                return jsonify({"error": "This pod is already full."}), 409
            conn.execute(
                "INSERT INTO bookings (pod_id, student_name, student_slug) VALUES (?, ?, ?)",
                (pod_id, student_name, user["student_slug"]),
            )
            new_enrolled = min(pod["cap"], pod["enrolled"] + 1)
            booked = True

        conn.execute("UPDATE pods SET enrolled = ? WHERE id = ?", (new_enrolled, pod_id))
        updated_pods = _fetch_pods(conn, student_slug=user["student_slug"])
        updated = next((p for p in updated_pods if p["id"] == pod_id), None)

    return jsonify({"pod": updated, "booked": booked})


# -------------------- Doubts & Mentors --------------------

@app.route("/api/doubts", methods=["GET"])
@login_required("admin", "teacher")
def list_doubts():
    with get_db() as conn:
        return jsonify(_fetch_doubts(conn))


@app.route("/api/doubts", methods=["POST"])
def create_doubt():
    data = _json_body()
    topic = str(data.get("topic", "")).strip()
    text = str(data.get("text", "")).strip()
    city = str(data.get("city", "India")).strip() or "India"
    subject = str(data.get("subject", "Maths")).strip()
    tod = str(data.get("tod", "Evening")).strip()

    if not topic or not text:
        return jsonify({"error": "Topic and doubt description are required."}), 400
    if tod not in ALLOWED_TOD:
        tod = "Evening"

    doubt_id = _new_id("d")
    with get_db() as conn:
        # Auto-match a mentor in the same city if one exists
        mentor = conn.execute(
            "SELECT name FROM mentors WHERE LOWER(city) = LOWER(?) LIMIT 1",
            (city,),
        ).fetchone()
        status = f"Matched: {mentor['name']}" if mentor else "Waiting for mentor"

        conn.execute(
            """
            INSERT INTO doubts (id, city, subject, tod, topic, text, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (doubt_id, city, subject, tod, topic, text, status),
        )
        row = conn.execute("SELECT * FROM doubts WHERE id = ?", (doubt_id,)).fetchone()

    return jsonify(dict(row)), 201


@app.route("/api/mentors", methods=["GET"])
def list_mentors():
    with get_db() as conn:
        return jsonify(_fetch_mentors(conn))


# -------------------- Applicants & Training --------------------

@app.route("/api/applicants", methods=["GET"])
@login_required("admin", "teacher")
def list_applicants():
    with get_db() as conn:
        return jsonify(_fetch_applicants(conn, status=request.args.get("status")))


@app.route("/api/applicants", methods=["POST"])
def create_applicant():
    data = _json_body()
    name = str(data.get("name", "")).strip()
    college = str(data.get("college", "")).strip()
    state_name = str(data.get("state", "India")).strip() or "India"
    city = str(data.get("city", "")).strip()
    area = str(data.get("area", "")).strip()
    interest = str(data.get("interest", "Maths")).strip()
    exp = str(data.get("exp", "Intermediate")).strip()
    bio = str(data.get("bio", "")).strip()

    if not all([name, college, city]):
        return jsonify({"error": "Name, college, and city are required."}), 400

    score = 93 if exp == "Experienced" else 84 if exp == "Intermediate" else 74
    app_id = _new_id("ap")

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO applicants (id, name, college, state, city, area, interest, exp, bio, status, score)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Applied', ?)
            """,
            (app_id, name, college, state_name, city, area, interest, exp, bio, score),
        )
        row = conn.execute("SELECT * FROM applicants WHERE id = ?", (app_id,)).fetchone()

    return jsonify(dict(row)), 201


@app.route("/api/applicants/<app_id>/advance", methods=["PATCH"])
@login_required("admin")
def advance_applicant(app_id: str):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM applicants WHERE id = ?", (app_id,)).fetchone()
        if not row:
            return jsonify({"error": "Applicant not found."}), 404

        if row["status"] == "Applied":
            next_status = "In Training"
        elif row["status"] == "In Training":
            next_status = "Verified"
        else:
            next_status = "Verified"

        conn.execute("UPDATE applicants SET status = ? WHERE id = ?", (next_status, app_id))

        # Automatically add newly verified tutors to the mentor list if not already present
        if row["status"] != "Verified" and next_status == "Verified":
            exists = conn.execute(
                "SELECT 1 FROM mentors WHERE LOWER(name) = LOWER(?) AND LOWER(city) = LOWER(?)",
                (row["name"], row["city"]),
            ).fetchone()
            if not exists:
                conn.execute(
                    "INSERT INTO mentors (city, name, college, focus, tod) VALUES (?, ?, ?, ?, ?)",
                    (row["city"], row["name"], row["college"], f"{row['interest']} & TaRL basics", "Flexible · Local"),
                )

        updated = conn.execute("SELECT * FROM applicants WHERE id = ?", (app_id,)).fetchone()

    return jsonify(dict(updated))


@app.route("/api/training-modules", methods=["GET"])
@login_required("admin", "teacher")
def list_training_modules():
    with get_db() as conn:
        return jsonify(_fetch_training_modules(conn))


@app.route("/api/training-modules/<module_id>", methods=["PATCH"])
@login_required("admin", "teacher")
def update_training_module(module_id: str):
    data = _json_body()
    done = 1 if data.get("done") else 0
    with get_db() as conn:
        cur = conn.execute("UPDATE training_modules SET done = ? WHERE id = ?", (done, module_id))
        if cur.rowcount == 0:
            return jsonify({"error": "Training module not found."}), 404
        modules = _fetch_training_modules(conn)
    return jsonify(modules)


# -------------------- Parent Portal --------------------

@app.route("/api/parents/children", methods=["GET"])
@login_required("admin", "parent")
def list_children():
    user = current_user()
    with get_db() as conn:
        data = _fetch_parent_data(conn)
    if user["role"] == "parent":
        return jsonify({user["student_slug"]: data[user["student_slug"]]} if user["student_slug"] in data else {})
    return jsonify(data)


@app.route("/api/parents/homework/<hw_id>", methods=["PATCH"])
@login_required("admin", "parent")
def update_homework(hw_id: str):
    data = _json_body()
    done = 1 if data.get("done") else 0
    user = current_user()
    with get_db() as conn:
        if user["role"] == "parent":
            owned = conn.execute("SELECT 1 FROM student_homework h JOIN students s ON s.id=h.student_id WHERE h.id=? AND s.slug=?", (hw_id, user["student_slug"])).fetchone()
            if not owned:
                return jsonify({"error": "Homework item not found."}), 404
        cur = conn.execute("UPDATE student_homework SET done = ? WHERE id = ?", (done, hw_id))
        if cur.rowcount == 0:
            return jsonify({"error": "Homework item not found."}), 404
        parent_data = _fetch_parent_data(conn)
    if user["role"] == "parent":
        parent_data = {user["student_slug"]: parent_data[user["student_slug"]]} if user["student_slug"] in parent_data else {}
    return jsonify(parent_data)


@app.route("/api/parents/children/<slug>/preferences", methods=["PATCH"])
@login_required("admin", "parent")
def update_parent_preferences(slug: str):
    data = _json_body()
    user = current_user()
    if user["role"] == "parent" and user["student_slug"] != slug:
        return jsonify({"error": "You can only access your linked child."}), 403
    with get_db() as conn:
        row = conn.execute("SELECT * FROM students WHERE slug = ?", (slug,)).fetchone()
        if not row:
            return jsonify({"error": "Student not found."}), 404

        screen_cap = row["screen_cap"]
        if "screenCap" in data:
            try:
                screen_cap = max(15, min(60, int(data["screenCap"])))
            except (TypeError, ValueError):
                return jsonify({"error": "Invalid screenCap value."}), 400

        wa_summary = int(bool(data["whatsappSummary"])) if "whatsappSummary" in data else row["whatsapp_summary"]
        alerts = int(bool(data["checkinAlerts"])) if "checkinAlerts" in data else row["checkin_alerts"]

        conn.execute(
            "UPDATE students SET screen_cap = ?, whatsapp_summary = ?, checkin_alerts = ? WHERE slug = ?",
            (screen_cap, wa_summary, alerts, slug),
        )
        parent_data = _fetch_parent_data(conn)

    return jsonify(parent_data[slug])


@app.route("/api/parents/children/<slug>/message", methods=["POST"])
@login_required("admin", "parent")
def send_parent_message(slug: str):
    data = _json_body()
    message = str(data.get("message", "")).strip()
    user = current_user()
    if user["role"] == "parent" and user["student_slug"] != slug:
        return jsonify({"error": "You can only message your linked child's mentor."}), 403
    if len(message) > 2000:
        return jsonify({"error": "Message is too long (maximum 2000 characters)."}), 400
    if not message:
        return jsonify({"error": "Message cannot be empty."}), 400

    with get_db() as conn:
        student = conn.execute("SELECT slug, name, mentor FROM students WHERE slug = ?", (slug,)).fetchone()
        if not student:
            return jsonify({"error": "Student not found."}), 404
        cur = conn.execute(
            "INSERT INTO parent_messages (student_slug, mentor_name, message) VALUES (?, ?, ?)",
            (slug, student["mentor"], message),
        )
        msg_id = cur.lastrowid

    return jsonify({"id": msg_id, "mentor": student["mentor"], "student": student["name"], "message": message}), 201


@app.route("/api/parents/children/<slug>/report", methods=["GET"])
@login_required("admin", "parent")
def download_parent_report(slug: str):
    user = current_user()
    if user["role"] == "parent" and user["student_slug"] != slug:
        return jsonify({"error": "You can only access your linked child."}), 403
    with get_db() as conn:
        all_data = _fetch_parent_data(conn)
    c = all_data.get(slug)
    if not c:
        return jsonify({"error": "Student not found."}), 404

    hw_done = sum(1 for h in c["hw"] if h["done"])
    off_total = sum(c["off"])
    on_total = sum(c["on"])
    lines = [
        "Vidyambha Progress Report",
        f"Student: {c['name']} ({c['grade']})",
        f"Mentor: {c['mentor']}",
        f"Outcome Score: {c['score']} ({c['gain']})",
        f"Weekly Learning Time: {off_total + on_total} min ({off_total}m offline, {on_total}m online)",
        f"Attendance: {c['att']} ({c['attSub']})",
        f"Homework: {hw_done}/{len(c['hw'])}",
        "",
        "Learning Outcomes (TaRL):",
        *[f"- {o['s']}: {o['base']}% -> {o['curr']}%" for o in c["outcomes"]],
        "",
        "Recent Sessions:",
        *[f"- {s['dt']} | {s['title']}: {s['note']}" for s in c["sessions"]],
    ]
    body = "\n".join(lines)
    return Response(
        body,
        mimetype="text/plain",
        headers={
            "Content-Disposition": f'attachment; filename="vidyambha-{slug}-report.txt"'
        },
    )


# -------------------- Demo, Partner & Contact Trial Leads --------------------

@app.route("/api/demos", methods=["GET"])
@login_required("admin")
def list_demos():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM demo_requests ORDER BY created_at DESC, id DESC").fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/demos", methods=["POST"])
def create_demo():
    data = _json_body()
    request_type = str(data.get("requestType", "Free Sunday Demo")).strip() or "Free Sunday Demo"
    name = str(data.get("name", "")).strip()
    phone = str(data.get("phone", "")).strip()
    location = str(data.get("location", "")).strip()

    if not all([name, phone, location]):
        return jsonify({"error": "Name, phone number, and location are required."}), 400

    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO demo_requests (request_type, name, phone, location) VALUES (?, ?, ?, ?)",
            (request_type, name, phone, location),
        )
        row = conn.execute("SELECT * FROM demo_requests WHERE id = ?", (cur.lastrowid,)).fetchone()

    return jsonify(dict(row)), 201


@app.route("/api/trials", methods=["GET"])
@login_required("admin")
def list_trials():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM trial_requests ORDER BY created_at DESC, id DESC").fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/trials", methods=["POST"])
def create_trial():
    data = _json_body()
    board = str(data.get("board", "CBSE")).strip().upper()
    student_class = str(data.get("studentClass", "")).strip()
    preferred_time = str(data.get("preferredTime", "Evening (4 – 8 pm)")).strip()
    raw_subjects = data.get("subjects", [])
    if isinstance(raw_subjects, list):
        subjects = ", ".join(str(s).strip() for s in raw_subjects if str(s).strip()) or "Not specified"
    else:
        subjects = str(raw_subjects).strip() or "Not specified"
    parent_name = str(data.get("parentName", "")).strip()
    phone_clean = re.sub(r"[\s\-()]", "", str(data.get("phone", "")).strip())
    message = str(data.get("message", "")).strip()

    if board not in ALLOWED_BOARDS:
        return jsonify({"error": "Board must be CBSE or ICSE."}), 400
    if not student_class:
        return jsonify({"error": "Student class is required."}), 400
    if not parent_name:
        return jsonify({"error": "Parent name is required."}), 400
    if not PHONE_RE.match(phone_clean):
        return jsonify({"error": "Enter a valid 10-digit Indian mobile number."}), 400

    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO trial_requests
                (board, student_class, preferred_time, subjects, parent_name, phone, message)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (board, student_class, preferred_time, subjects, parent_name, phone_clean, message),
        )
        row = conn.execute("SELECT * FROM trial_requests WHERE id = ?", (cur.lastrowid,)).fetchone()

    return jsonify(dict(row)), 201



@app.route("/api/admin/students", methods=["GET"])
@login_required("admin")
def admin_students():
    with get_db() as conn:
        rows = conn.execute("SELECT slug, name, grade FROM students ORDER BY name").fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/admin/parents", methods=["POST"])
@login_required("admin")
def create_parent_account():
    data = _json_body()
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    slug = str(data.get("student_slug", "")).strip()
    if len(username) < 3 or len(password) < 12 or not slug:
        return jsonify({"error": "Provide username (3+ chars), password (12+ chars), and a valid student slug."}), 400
    with get_db() as conn:
        if not conn.execute("SELECT 1 FROM students WHERE slug = ?", (slug,)).fetchone():
            return jsonify({"error": "Student not found."}), 404
        try:
            conn.execute("INSERT INTO users (username, password_hash, role, student_slug) VALUES (?, ?, 'parent', ?)", (username, generate_password_hash(password), slug))
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                return jsonify({"error": "Username or student already has an account."}), 409
            raise
    return jsonify({"username": username, "role": "parent", "student_slug": slug}), 201


# -------------------- Admin Snapshot --------------------

@app.route("/api/admin/overview", methods=["GET"])
@login_required("admin")
def api_admin_overview():
    with get_db() as conn:
        return jsonify(
            {
                "pods": _fetch_pods(conn),
                "doubts": _fetch_doubts(conn),
                "applicants": _fetch_applicants(conn),
                "demos": [
                    dict(r)
                    for r in conn.execute("SELECT * FROM demo_requests ORDER BY created_at DESC, id DESC").fetchall()
                ],
                "trials": [
                    dict(r)
                    for r in conn.execute("SELECT * FROM trial_requests ORDER BY created_at DESC, id DESC").fetchall()
                ],
                "parentMessages": [
                    dict(r)
                    for r in conn.execute("SELECT * FROM parent_messages ORDER BY created_at DESC, id DESC").fetchall()
                ],
            }
        )


# Initialize SQLite schema & seed data on startup
init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), debug=False)
