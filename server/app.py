#!/usr/bin/env python3
"""Schema Stoicum server.

Serves the single-page app and a small JSON API backed by SQLite.
Python standard library only: no third-party packages.

Environment:
  SCHEMA_DATA      directory for the SQLite database   (default /data)
  SCHEMA_WEB       directory containing index.html      (default ../web)
  SCHEMA_HOST      bind address                         (default 0.0.0.0)
  SCHEMA_PORT      port                                 (default 8080)
  SCHEMA_PASSWORD  if set, require HTTP Basic auth (any username, this password)
"""
import base64
import hmac
import json
import os
import re
import signal
import sqlite3
import sys
import threading
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = "1.0.0"
DATA_DIR = Path(os.environ.get("SCHEMA_DATA", "/data"))
WEB_DIR = Path(os.environ.get("SCHEMA_WEB", Path(__file__).resolve().parent.parent / "web"))
HOST = os.environ.get("SCHEMA_HOST", "0.0.0.0")
PORT = int(os.environ.get("SCHEMA_PORT", "8080"))
PASSWORD = os.environ.get("SCHEMA_PASSWORD", "")

MAX_BODY = 16 * 1024 * 1024        # whole-state import
MAX_RECORD = 256 * 1024            # one day / settings
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DAY_PATH = re.compile(r"^/api/days/(\d{4}-\d{2}-\d{2})$")
STATIC = {"/": "index.html", "/index.html": "index.html"}
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
  id      INTEGER PRIMARY KEY CHECK (id = 1),
  data    TEXT NOT NULL,
  updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS days (
  date    TEXT PRIMARY KEY,
  data    TEXT NOT NULL,
  updated TEXT NOT NULL
);
"""


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    """One SQLite connection guarded by a lock: plenty for a personal app."""

    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)

    def state(self):
        with self.lock:
            row = self.db.execute("SELECT data FROM settings WHERE id = 1").fetchone()
            days = {d: json.loads(j) for d, j in self.db.execute("SELECT date, data FROM days ORDER BY date")}
        return {"settings": json.loads(row[0]) if row else None, "days": days}

    def put_settings(self, settings):
        with self.lock:
            self.db.execute(
                "INSERT INTO settings (id, data, updated) VALUES (1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET data = excluded.data, updated = excluded.updated",
                (json.dumps(settings), now_iso()))

    def put_day(self, date, record):
        with self.lock:
            self.db.execute(
                "INSERT INTO days (date, data, updated) VALUES (?, ?, ?) "
                "ON CONFLICT(date) DO UPDATE SET data = excluded.data, updated = excluded.updated",
                (date, json.dumps(record), now_iso()))

    def delete_day(self, date):
        with self.lock:
            self.db.execute("DELETE FROM days WHERE date = ?", (date,))

    def replace(self, settings, days):
        stamp = now_iso()
        with self.lock:
            try:
                self.db.execute("BEGIN IMMEDIATE")
                self.db.execute("DELETE FROM days")
                self.db.execute("DELETE FROM settings")
                self.db.execute("INSERT INTO settings (id, data, updated) VALUES (1, ?, ?)", (json.dumps(settings), stamp))
                self.db.executemany("INSERT INTO days (date, data, updated) VALUES (?, ?, ?)",
                                    [(d, json.dumps(r), stamp) for d, r in days.items()])
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise


def valid_date(s):
    if not DATE_RE.match(s):
        return False
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except ValueError:
        return False


class BadRequest(Exception):
    pass


class Handler(BaseHTTPRequestHandler):
    server_version = "SchemaStoicum/" + VERSION
    sys_version = ""
    store = None  # set at startup

    # ---- plumbing -------------------------------------------------------
    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    def send(self, status, body=b"", ctype="application/json; charset=utf-8", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json(self, status, obj):
        self.send(status, json.dumps(obj).encode())

    def error(self, status, msg):
        self.json(status, {"error": msg})

    def authorized(self):
        if not PASSWORD:
            return True
        h = self.headers.get("Authorization", "")
        if h.startswith("Basic "):
            try:
                _, _, pw = base64.b64decode(h[6:]).decode("utf-8").partition(":")
                if hmac.compare_digest(pw.encode(), PASSWORD.encode()):
                    return True
            except Exception:
                pass
        self.send(HTTPStatus.UNAUTHORIZED, b'{"error":"authentication required"}',
                  extra={"WWW-Authenticate": 'Basic realm="Schema Stoicum", charset="UTF-8"'})
        return False

    def body(self, limit):
        n = self.headers.get("Content-Length")
        if n is None:
            raise BadRequest("Content-Length required")
        n = int(n)
        if n > limit:
            raise BadRequest("request too large")
        try:
            return json.loads(self.rfile.read(n) or b"null")
        except json.JSONDecodeError:
            raise BadRequest("invalid JSON")

    def path_only(self):
        return self.path.split("?", 1)[0]

    # ---- routes ---------------------------------------------------------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        p = self.path_only()
        if p == "/api/health":
            return self.json(200, {"ok": True, "version": VERSION, "auth": bool(PASSWORD)})
        if not self.authorized():
            return
        if p == "/api/state":
            return self.json(200, self.store.state())
        if p in STATIC:
            f = WEB_DIR / STATIC[p]
            try:
                data = f.read_bytes()
            except OSError:
                return self.error(500, "index.html missing")
            return self.send(200, data, "text/html; charset=utf-8", {"Content-Security-Policy": CSP})
        self.error(404, "not found")

    def do_PUT(self):
        if not self.authorized():
            return
        p = self.path_only()
        try:
            if p == "/api/settings":
                s = self.body(MAX_RECORD)
                if not isinstance(s, dict):
                    raise BadRequest("settings must be an object")
                self.store.put_settings(s)
                return self.json(200, {"ok": True})
            m = DAY_PATH.match(p)
            if m:
                date = m.group(1)
                if not valid_date(date):
                    raise BadRequest("invalid date")
                r = self.body(MAX_RECORD)
                if not isinstance(r, dict):
                    raise BadRequest("day record must be an object")
                self.store.put_day(date, r)
                return self.json(200, {"ok": True})
            if p == "/api/state":
                s = self.body(MAX_BODY)
                if not isinstance(s, dict) or not isinstance(s.get("settings"), dict) or not isinstance(s.get("days"), dict):
                    raise BadRequest("expected {settings:{...}, days:{...}}")
                days = s["days"]
                if any(not valid_date(d) or not isinstance(r, dict) for d, r in days.items()):
                    raise BadRequest("days must map YYYY-MM-DD to objects")
                self.store.replace(s["settings"], days)
                return self.json(200, {"ok": True, "days": len(days)})
        except BadRequest as e:
            return self.error(400, str(e))
        except ValueError:
            return self.error(400, "bad request")
        self.error(404, "not found")

    def do_DELETE(self):
        if not self.authorized():
            return
        m = DAY_PATH.match(self.path_only())
        if not m or not valid_date(m.group(1)):
            return self.error(404, "not found")
        self.store.delete_day(m.group(1))
        self.json(200, {"ok": True})

    def do_POST(self):
        self.error(405, "method not allowed")


def _stop(*_):
    raise KeyboardInterrupt


def main():
    signal.signal(signal.SIGTERM, _stop)   # PID 1 in a container ignores SIGTERM otherwise
    Handler.store = Store(DATA_DIR / "schema-stoicum.db")
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    srv.daemon_threads = True
    print(f"Schema Stoicum {VERSION} on http://{HOST}:{PORT}  data={DATA_DIR}  auth={'on' if PASSWORD else 'off'}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
