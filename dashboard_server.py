"""Serve the React dashboard on localhost only."""

import hmac
import json
import secrets
import threading
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import db


_server: "DashboardHTTPServer | None" = None
_server_lock = threading.Lock()
_dashboard_file = Path(__file__).with_name("dashboard") / "index.html"


class DashboardHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, state: dict):
        super().__init__(("127.0.0.1", 0), DashboardHandler)
        self.state = state


class DashboardHandler(BaseHTTPRequestHandler):
    server: DashboardHTTPServer

    def do_GET(self) -> None:
        request = urlparse(self.path)
        if request.path in ("/", "/index.html"):
            self.send_file()
        elif request.path == "/api/data":
            self.send_data(parse_qs(request.query))
        elif request.path == "/api/databases":
            self.send_databases(parse_qs(request.query).get("token", [""])[0])
        elif request.path == "/api/objects":
            self.send_objects(parse_qs(request.query))
        elif request.path == "/api/records":
            self.send_records(parse_qs(request.query))
        else:
            self.send_error(404, "Not found")

    def send_file(self) -> None:
        try:
            content = _dashboard_file.read_bytes()
        except OSError:
            self.send_error(500, "Dashboard file is unavailable")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def send_data(self, query: dict[str, list[str]]) -> None:
        if not self.authorized(query.get("token", [""])[0]):
            return
        try:
            state = self.server.state
            database = query.get("database", [state["database"]])[0]
            if database != state["database"]:
                available = db.list_databases(
                    state["host"], state["port"], state["db_user"], state["password"], state["db_type"]
                )
                if database not in available:
                    self.send_json({"error": "Database is not available"}, 400)
                    return
            users = db.list_users(
                state["host"], state["port"], state["db_user"], state["password"], database, state["db_type"]
            )
            safe_users = [
                {
                    "username": user["username"],
                    "email": user["email"],
                    "created_at": self.format_date(user.get("created_at")),
                }
                for user in users
            ]
            self.send_json(
                {
                    "host_name": state["host_name"],
                    "database_type": state["db_type"],
                    "database": database,
                    "total_users": len(safe_users),
                    "users": safe_users,
                }
            )
        except Exception as exc:
            self.send_json({"error": str(exc)}, 500)

    def authorized(self, token: str) -> bool:
        expected = self.server.state["token"]
        if token and hmac.compare_digest(token, expected):
            return True
        self.send_json({"error": "Unauthorized"}, 401)
        return False

    def request_state(self, query: dict[str, list[str]]) -> tuple[dict, str] | None:
        if not self.authorized(query.get("token", [""])[0]):
            return None
        database = query.get("database", [""])[0]
        if not database:
            self.send_json({"error": "Database is required"}, 400)
            return None
        return self.server.state, database

    def send_databases(self, token: str) -> None:
        if not self.authorized(token):
            return
        try:
            state = self.server.state
            databases = db.list_databases(
                state["host"], state["port"], state["db_user"], state["password"], state["db_type"]
            )
            self.send_json({"databases": databases})
        except Exception as exc:
            self.send_json({"error": str(exc)}, 500)

    def send_objects(self, query: dict[str, list[str]]) -> None:
        state_and_database = self.request_state(query)
        if state_and_database is None:
            return
        state, database = state_and_database
        try:
            objects = db.list_objects(
                state["host"], state["port"], state["db_user"], state["password"], database, state["db_type"]
            )
            self.send_json({"database": database, "objects": objects})
        except Exception as exc:
            self.send_json({"error": str(exc)}, 500)

    def send_records(self, query: dict[str, list[str]]) -> None:
        state_and_database = self.request_state(query)
        if state_and_database is None:
            return
        state, database = state_and_database
        object_name = query.get("object", [""])[0]
        if not object_name:
            self.send_json({"error": "Table or collection is required"}, 400)
            return
        try:
            objects = db.list_objects(
                state["host"], state["port"], state["db_user"], state["password"], database, state["db_type"]
            )
            if object_name not in objects:
                self.send_json({"error": "Table or collection is not available"}, 400)
                return
            result = db.list_records(
                state["host"], state["port"], state["db_user"], state["password"], database, object_name,
                query.get("search", [""])[0], query.get("page", ["1"])[0], query.get("page_size", ["50"])[0],
                state["db_type"]
            )
            self.send_json(result)
        except Exception as exc:
            self.send_json({"error": str(exc)}, 500)

    @staticmethod
    def format_date(value) -> str:
        if isinstance(value, datetime):
            return value.isoformat(sep=" ")
        if isinstance(value, date):
            return value.isoformat()
        return "" if value is None else str(value)

    def send_json(self, payload: dict, status: int = 200) -> None:
        content = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, _format: str, *_args) -> None:
        return


def start_server(host: dict, password: str, database: str) -> str:
    """Start the dashboard server once, update its current database, and return its URL."""
    global _server
    with _server_lock:
        if _server is None:
            state = {"token": secrets.token_urlsafe(32)}
            _server = DashboardHTTPServer(state)
            threading.Thread(target=_server.serve_forever, daemon=True).start()
        _server.state.update(
            {
                "host_name": host["name"],
                "host": host["host"],
                "port": host["port"],
                "db_user": host.get("db_user", ""),
                "db_type": host.get("type", "mysql"),
                "password": password,
                "database": database,
            }
        )
        return f"http://127.0.0.1:{_server.server_port}/?token={_server.state['token']}"
