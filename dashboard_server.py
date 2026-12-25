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
            self.send_data(parse_qs(request.query).get("token", [""])[0])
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

    def send_data(self, token: str) -> None:
        expected = self.server.state["token"]
        if not token or not hmac.compare_digest(token, expected):
            self.send_json({"error": "Unauthorized"}, 401)
            return
        try:
            state = self.server.state
            users = db.list_users(
                state["host"], state["port"], state["db_user"], state["password"], state["database"], state["db_type"]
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
                    "database": state["database"],
                    "total_users": len(safe_users),
                    "users": safe_users,
                }
            )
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
