#!/usr/bin/env python3
import cgi
import json
import os
import shutil
import sys
import uuid
from datetime import datetime
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
CONSULTANTS_FILE = DATA_DIR / "consultants.json"
MAX_FILE_SIZE = 10 * 1024 * 1024

DEFAULT_CONSULTANTS = [
    {
        "id": 1,
        "name": "Anna Andersson",
        "role": "Senior Webbutvecklare",
        "password": "anna123",
        "slots": ["09:00", "10:30", "13:00", "15:00"],
        "bookings": [
            {
                "customerName": "Sofia Nilsson",
                "customerEmail": "sofia@exempel.se",
                "time": "09:00",
                "issueText": "Behöver hjälp med en kontaktformulärsbugg.",
                "attachments": [
                    {
                        "name": "skarmbild.png",
                        "size": 245120,
                        "type": "image/png",
                        "url": None,
                    }
                ],
            }
        ],
    },
    {
        "id": 2,
        "name": "Erik Bergqvist",
        "role": "UX/UI Designer",
        "password": "erik123",
        "slots": ["08:30", "11:00", "14:00"],
        "bookings": [
            {
                "customerName": "Jonas Holm",
                "customerEmail": "jonas@exempel.se",
                "time": "11:00",
                "issueText": "Vill ha feedback pa startsidans struktur.",
                "attachments": [],
            }
        ],
    },
    {
        "id": 3,
        "name": "Linda Lundin",
        "role": "Affärscoach",
        "password": "linda123",
        "slots": ["10:00", "11:00", "13:00", "14:00", "16:00"],
        "bookings": [],
    },
]


def ensure_data_files():
    DATA_DIR.mkdir(exist_ok=True)
    UPLOAD_DIR.mkdir(exist_ok=True)
    if not CONSULTANTS_FILE.exists():
        CONSULTANTS_FILE.write_text(
            json.dumps(DEFAULT_CONSULTANTS, ensure_ascii=True, indent=2),
            encoding="utf-8",
        )


def load_consultants():
    ensure_data_files()
    with CONSULTANTS_FILE.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def save_consultants(consultants):
    ensure_data_files()
    with CONSULTANTS_FILE.open("w", encoding="utf-8") as fh:
        json.dump(consultants, fh, ensure_ascii=True, indent=2)


def sanitize_consultant(consultant, include_password=False):
    data = {
        "id": consultant["id"],
        "name": consultant["name"],
        "role": consultant["role"],
        "slots": consultant.get("slots", []),
        "bookings": consultant.get("bookings", []),
    }
    if include_password:
        data["password"] = consultant["password"]
    return data


def public_consultants(consultants):
    return [
        {
            "id": consultant["id"],
            "name": consultant["name"],
            "role": consultant["role"],
            "slots": consultant.get("slots", []),
        }
        for consultant in consultants
    ]


class AppHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/consultants":
            consultants = load_consultants()
            return self.send_json(public_consultants(consultants))
        return super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)

        if parsed.path == "/api/bookings":
            return self.handle_booking()
        if parsed.path == "/api/consultant-login":
            return self.handle_consultant_login()
        if parsed.path == "/api/consultant-register":
            return self.handle_consultant_register()
        if parsed.path == "/api/consultant-slot":
            return self.handle_consultant_slot()

        self.send_error(HTTPStatus.NOT_FOUND, "Endpoint saknas")

    def handle_booking(self):
        form = cgi.FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            },
        )

        consultant_id = form.getfirst("consultantId", "").strip()
        customer_name = form.getfirst("customerName", "").strip()
        customer_email = form.getfirst("customerEmail", "").strip()
        time = form.getfirst("time", "").strip()
        issue_text = form.getfirst("issueText", "").strip()

        if not consultant_id or not customer_name or not customer_email or not time:
            return self.send_json({"error": "Saknade bokningsuppgifter."}, status=400)

        consultants = load_consultants()
        consultant = next((c for c in consultants if str(c["id"]) == consultant_id), None)
        if not consultant:
            return self.send_json({"error": "Konsulten hittades inte."}, status=404)
        if time not in consultant.get("slots", []):
            return self.send_json({"error": "Tiden ar inte langre ledig."}, status=409)

        attachments = []
        file_items = form["files"] if "files" in form else []
        if not isinstance(file_items, list):
            file_items = [file_items]

        for item in file_items:
            if not getattr(item, "filename", ""):
                continue
            file_bytes = item.file.read()
            if len(file_bytes) > MAX_FILE_SIZE:
                return self.send_json({"error": "Varje fil maste vara hogst 10 MB."}, status=400)

            safe_name = Path(item.filename).name
            unique_name = f"{uuid.uuid4().hex}_{safe_name}"
            target = UPLOAD_DIR / unique_name
            with target.open("wb") as fh:
                fh.write(file_bytes)

            attachments.append(
                {
                    "name": safe_name,
                    "size": len(file_bytes),
                    "type": item.type or "application/octet-stream",
                    "url": f"/data/uploads/{unique_name}",
                }
            )

        consultant["bookings"].append(
            {
                "customerName": customer_name,
                "customerEmail": customer_email,
                "time": time,
                "issueText": issue_text,
                "attachments": attachments,
                "createdAt": datetime.utcnow().isoformat() + "Z",
            }
        )
        consultant["slots"] = [slot for slot in consultant.get("slots", []) if slot != time]
        save_consultants(consultants)

        return self.send_json({"ok": True})

    def handle_consultant_login(self):
        payload = self.read_json_body()
        if payload is None:
            return

        name = payload.get("name", "").strip()
        password = payload.get("password", "")
        consultants = load_consultants()
        consultant = next((c for c in consultants if c["name"] == name and c["password"] == password), None)
        if not consultant:
            return self.send_json({"error": "Fel namn eller losenord."}, status=401)

        return self.send_json({"consultant": sanitize_consultant(consultant, include_password=True)})

    def handle_consultant_register(self):
        payload = self.read_json_body()
        if payload is None:
            return

        name = payload.get("name", "").strip()
        role = payload.get("role", "").strip()
        password = payload.get("password", "")
        slots = payload.get("slots", [])

        if not name or not role or not password:
            return self.send_json({"error": "Fyll i namn, specialistomrade och losenord."}, status=400)

        consultants = load_consultants()
        if any(c["name"].lower() == name.lower() for c in consultants):
            return self.send_json({"error": "Det finns redan en konsult med det namnet."}, status=409)

        consultant = {
            "id": int(datetime.utcnow().timestamp() * 1000),
            "name": name,
            "role": role,
            "password": password,
            "slots": sorted(set(slot for slot in slots if slot)),
            "bookings": [],
        }
        consultants.append(consultant)
        save_consultants(consultants)
        return self.send_json({"consultant": sanitize_consultant(consultant, include_password=True)}, status=201)

    def handle_consultant_slot(self):
        payload = self.read_json_body()
        if payload is None:
            return

        consultant_id = str(payload.get("consultantId", "")).strip()
        password = payload.get("password", "")
        action = payload.get("action", "")
        slot = payload.get("slot", "").strip()

        consultants = load_consultants()
        consultant = next(
            (c for c in consultants if str(c["id"]) == consultant_id and c["password"] == password),
            None,
        )
        if not consultant:
            return self.send_json({"error": "Obehorig konsult."}, status=401)
        if not slot:
            return self.send_json({"error": "Ingen tid angavs."}, status=400)

        slots = consultant.get("slots", [])
        if action == "add":
            if slot not in slots:
                slots.append(slot)
        elif action == "remove":
            consultant["slots"] = [item for item in slots if item != slot]
        else:
            return self.send_json({"error": "Ogiltig slot-action."}, status=400)

        consultant["slots"] = sorted(set(consultant.get("slots", [])))
        save_consultants(consultants)
        return self.send_json({"consultant": sanitize_consultant(consultant, include_password=True)})

    def read_json_body(self):
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.send_json({"error": "Ogiltig Content-Length."}, status=400)

        raw = self.rfile.read(content_length)
        try:
            return json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self.send_json({"error": "Ogiltig JSON."}, status=400)
            return None

    def send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    ensure_data_files()
    port = 8000
    if len(sys.argv) > 1:
        port = int(sys.argv[1])

    os.chdir(BASE_DIR)
    server = ThreadingHTTPServer(("0.0.0.0", port), AppHandler)
    print(f"Server running on http://localhost:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
