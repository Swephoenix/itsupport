#!/usr/bin/env python3
import hashlib
import json
import secrets
import sqlite3
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data.db"
INDEX_PATH = BASE_DIR / "index.html"


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def hash_password(password):
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.executescript(
            """
            PRAGMA foreign_keys = ON;

            CREATE TABLE IF NOT EXISTS consultants (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                specialty TEXT NOT NULL DEFAULT 'Konsult',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                consultant_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (consultant_id) REFERENCES consultants(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                consultant_id INTEGER NOT NULL,
                customer_name TEXT NOT NULL,
                customer_email TEXT NOT NULL,
                issue TEXT NOT NULL DEFAULT '',
                booking_date TEXT NOT NULL,
                booking_time TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (consultant_id) REFERENCES consultants(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS availability_slots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                consultant_id INTEGER NOT NULL,
                slot_date TEXT NOT NULL,
                slot_time TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE (consultant_id, slot_date, slot_time),
                FOREIGN KEY (consultant_id) REFERENCES consultants(id) ON DELETE CASCADE
            );
            """
        )

        seed_consultant(
            conn,
            name="Admin",
            email="admin",
            password="admin",
            specialty="IT-support",
        )
        seed_consultant(
            conn,
            name="Marcus Wallenberg",
            email="marcus@example.com",
            password="marcus123",
            specialty="Nätverk & Säkerhet",
        )
        seed_consultant(
            conn,
            name="Linda Skog",
            email="linda@example.com",
            password="linda123",
            specialty="Mac & PC Support",
        )
        seed_consultant(
            conn,
            name="Alex Chen",
            email="alex@example.com",
            password="alex123",
            specialty="Cloud & Azure",
        )


def seed_consultant(conn, name, email, password, specialty):
    exists = conn.execute("SELECT id FROM consultants WHERE email = ?", (email,)).fetchone()
    if exists:
        return

    conn.execute(
        """
        INSERT INTO consultants (name, email, password_hash, specialty, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (name, email.lower(), hash_password(password), specialty, utc_now()),
    )


def consultant_to_dict(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "specialty": row["specialty"],
        "createdAt": row["created_at"],
    }


def booking_to_dict(row):
    return {
        "id": row["id"],
        "customerName": row["customer_name"],
        "customerEmail": row["customer_email"],
        "issue": row["issue"],
        "date": row["booking_date"],
        "time": row["booking_time"],
        "createdAt": row["created_at"],
    }


def availability_to_dict(rows):
    grouped = {}
    for row in rows:
        grouped.setdefault(row["slot_date"], []).append(row["slot_time"])

    return [
        {"date": slot_date, "times": sorted(times)}
        for slot_date, times in sorted(grouped.items(), key=lambda item: item[0])
    ]


class ApiHandler(BaseHTTPRequestHandler):
    server_version = "ITSupportHTTP/1.0"

    def do_OPTIONS(self):
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_default_headers("application/json; charset=utf-8")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)

        if parsed.path == "/":
            return self.serve_index()
        if parsed.path == "/health":
            return self.send_json(HTTPStatus.OK, {"status": "ok"})
        if parsed.path == "/api/consultants":
            return self.list_consultants()
        if parsed.path == "/api/consultants/me":
            return self.get_current_consultant()
        if parsed.path == "/api/consultants/me/bookings":
            return self.list_my_bookings()
        if parsed.path == "/api/consultants/me/availability":
            return self.list_my_availability()
        if parsed.path == "/api/availability":
            return self.list_public_availability(parsed)

        self.send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self):
        parsed = urlparse(self.path)

        if parsed.path == "/api/consultants/register":
            return self.register_consultant()
        if parsed.path == "/api/auth/login":
            return self.login()
        if parsed.path == "/api/bookings":
            return self.create_booking()
        if parsed.path == "/api/consultants/me/availability":
            return self.create_availability()

        self.send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def serve_index(self):
        if not INDEX_PATH.exists():
            return self.send_json(HTTPStatus.NOT_FOUND, {"error": "Missing index.html"})

        content = INDEX_PATH.read_text(encoding="utf-8")
        self.send_response(HTTPStatus.OK)
        self._send_default_headers("text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(content.encode("utf-8"))

    def parse_json_body(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw_body.decode("utf-8"))
        except json.JSONDecodeError:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON"})
            return None

    def get_bearer_token(self):
        header = self.headers.get("Authorization", "")
        prefix = "Bearer "
        if header.startswith(prefix):
            return header[len(prefix):].strip()
        return None

    def require_auth(self):
        token = self.get_bearer_token()
        if not token:
            self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Missing bearer token"})
            return None

        with get_db() as conn:
            row = conn.execute(
                """
                SELECT c.*
                FROM sessions s
                JOIN consultants c ON c.id = s.consultant_id
                WHERE s.token = ?
                """,
                (token,),
            ).fetchone()

        if not row:
            self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Invalid session"})
            return None

        return row

    def list_consultants(self):
        with get_db() as conn:
            consultants = conn.execute(
                """
                SELECT id, name, email, specialty, created_at
                FROM consultants
                ORDER BY name
                """
            ).fetchall()

        self.send_json(
            HTTPStatus.OK,
            {"consultants": [consultant_to_dict(row) for row in consultants]},
        )

    def register_consultant(self):
        payload = self.parse_json_body()
        if payload is None:
            return

        name = str(payload.get("name", "")).strip()
        email = str(payload.get("email", "")).strip().lower()
        password = str(payload.get("password", "")).strip()
        specialty = str(payload.get("specialty", "")).strip() or "Konsult"

        if not name or not email or not password:
            return self.send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "name, email and password are required"},
            )

        try:
            with get_db() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO consultants (name, email, password_hash, specialty, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (name, email, hash_password(password), specialty, utc_now()),
                )
                consultant_id = cursor.lastrowid
                consultant = conn.execute(
                    """
                    SELECT id, name, email, specialty, created_at
                    FROM consultants
                    WHERE id = ?
                    """,
                    (consultant_id,),
                ).fetchone()
        except sqlite3.IntegrityError:
            return self.send_json(HTTPStatus.CONFLICT, {"error": "Consultant already exists"})

        self.send_json(
            HTTPStatus.CREATED,
            {"consultant": consultant_to_dict(consultant)},
        )

    def login(self):
        payload = self.parse_json_body()
        if payload is None:
            return

        email = str(payload.get("email", "")).strip().lower()
        password = str(payload.get("password", "")).strip()
        if not email or not password:
            return self.send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "email and password are required"},
            )

        with get_db() as conn:
            consultant = conn.execute(
                "SELECT * FROM consultants WHERE email = ?",
                (email,),
            ).fetchone()

            if not consultant or consultant["password_hash"] != hash_password(password):
                return self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Invalid credentials"})

            token = secrets.token_hex(24)
            conn.execute(
                "INSERT INTO sessions (token, consultant_id, created_at) VALUES (?, ?, ?)",
                (token, consultant["id"], utc_now()),
            )

        self.send_json(
            HTTPStatus.OK,
            {
                "token": token,
                "consultant": consultant_to_dict(consultant),
            },
        )

    def get_current_consultant(self):
        consultant = self.require_auth()
        if consultant is None:
            return
        self.send_json(HTTPStatus.OK, {"consultant": consultant_to_dict(consultant)})

    def create_booking(self):
        payload = self.parse_json_body()
        if payload is None:
            return

        consultant_id = payload.get("consultantId")
        consultant_name = str(payload.get("consultantName", "")).strip()
        customer_name = str(payload.get("customerName", "")).strip()
        customer_email = str(payload.get("customerEmail", "")).strip()
        issue = str(payload.get("issue", "")).strip()
        booking_date = str(payload.get("date", "")).strip()
        booking_time = str(payload.get("time", "")).strip()

        if not customer_name or not customer_email or not booking_date or not booking_time:
            return self.send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "customerName, customerEmail, date and time are required"},
            )

        with get_db() as conn:
            consultant = None
            if consultant_id is not None:
                consultant = conn.execute(
                    "SELECT * FROM consultants WHERE id = ?",
                    (consultant_id,),
                ).fetchone()
            elif consultant_name:
                consultant = conn.execute(
                    "SELECT * FROM consultants WHERE name = ?",
                    (consultant_name,),
                ).fetchone()

            if not consultant:
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "Consultant not found"})

            existing = conn.execute(
                """
                SELECT id FROM bookings
                WHERE consultant_id = ? AND booking_date = ? AND booking_time = ?
                """,
                (consultant["id"], booking_date, booking_time),
            ).fetchone()
            if existing:
                return self.send_json(HTTPStatus.CONFLICT, {"error": "Time slot already booked"})

            conn.execute(
                """
                INSERT INTO bookings (
                    consultant_id, customer_name, customer_email, issue,
                    booking_date, booking_time, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    consultant["id"],
                    customer_name,
                    customer_email,
                    issue,
                    booking_date,
                    booking_time,
                    utc_now(),
                ),
            )

            conn.execute(
                """
                DELETE FROM availability_slots
                WHERE consultant_id = ? AND slot_date = ? AND slot_time = ?
                """,
                (consultant["id"], booking_date, booking_time),
            )

        self.send_json(
            HTTPStatus.CREATED,
            {"message": "Booking created", "consultant": consultant_to_dict(consultant)},
        )

    def list_my_bookings(self):
        consultant = self.require_auth()
        if consultant is None:
            return

        with get_db() as conn:
            bookings = conn.execute(
                """
                SELECT id, customer_name, customer_email, issue, booking_date, booking_time, created_at
                FROM bookings
                WHERE consultant_id = ?
                ORDER BY booking_date, booking_time
                """,
                (consultant["id"],),
            ).fetchall()

        self.send_json(
            HTTPStatus.OK,
            {"bookings": [booking_to_dict(row) for row in bookings]},
        )

    def create_availability(self):
        consultant = self.require_auth()
        if consultant is None:
            return

        payload = self.parse_json_body()
        if payload is None:
            return

        slot_date = str(payload.get("date", "")).strip()
        times = payload.get("times", [])

        if not slot_date or not isinstance(times, list) or not times:
            return self.send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "date and a non-empty times array are required"},
            )

        clean_times = sorted({str(time).strip() for time in times if str(time).strip()})
        if not clean_times:
            return self.send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "No valid times were provided"},
            )

        with get_db() as conn:
            for slot_time in clean_times:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO availability_slots (
                        consultant_id, slot_date, slot_time, created_at
                    )
                    VALUES (?, ?, ?, ?)
                    """,
                    (consultant["id"], slot_date, slot_time, utc_now()),
                )

            rows = conn.execute(
                """
                SELECT slot_date, slot_time
                FROM availability_slots
                WHERE consultant_id = ?
                ORDER BY slot_date, slot_time
                """,
                (consultant["id"],),
            ).fetchall()

        self.send_json(
            HTTPStatus.CREATED,
            {"availability": availability_to_dict(rows)},
        )

    def list_my_availability(self):
        consultant = self.require_auth()
        if consultant is None:
            return

        with get_db() as conn:
            rows = conn.execute(
                """
                SELECT slot_date, slot_time
                FROM availability_slots
                WHERE consultant_id = ?
                ORDER BY slot_date, slot_time
                """,
                (consultant["id"],),
            ).fetchall()

        self.send_json(HTTPStatus.OK, {"availability": availability_to_dict(rows)})

    def list_public_availability(self, parsed):
        params = parse_qs(parsed.query)
        consultant_id = params.get("consultantId", [None])[0]
        consultant_name = params.get("consultantName", [None])[0]

        query = """
            SELECT a.slot_date, a.slot_time
            FROM availability_slots a
            JOIN consultants c ON c.id = a.consultant_id
        """
        values = []
        filters = []

        if consultant_id:
            filters.append("c.id = ?")
            values.append(consultant_id)
        if consultant_name:
            filters.append("c.name = ?")
            values.append(consultant_name)

        if filters:
            query += " WHERE " + " AND ".join(filters)
        query += " ORDER BY a.slot_date, a.slot_time"

        with get_db() as conn:
            rows = conn.execute(query, values).fetchall()

        self.send_json(HTTPStatus.OK, {"availability": availability_to_dict(rows)})

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._send_default_headers("application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def _send_default_headers(self, content_type):
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def log_message(self, fmt, *args):
        return


def run():
    init_db()
    server = ThreadingHTTPServer(("127.0.0.1", 8000), ApiHandler)
    print("Server listening on http://127.0.0.1:8000")
    server.serve_forever()


if __name__ == "__main__":
    run()
