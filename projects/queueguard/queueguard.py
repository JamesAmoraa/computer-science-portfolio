"""QueueGuard: local durable dispatch queue, Python 3.11+."""
import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import re
import secrets
import sqlite3
import time
from urllib.parse import urlsplit
from uuid import uuid4

IDENT = re.compile(r"[A-Za-z0-9._-]{1,80}")
MAX_ATTEMPTS = 3

class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message

class Queue:
    def __init__(self, db, clock=time.time):
        self.db, self.clock = db, clock
        with self.tx() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, idem TEXT UNIQUE NOT NULL, payload TEXT NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('queued','leased','done','dead')),
                attempts INTEGER NOT NULL DEFAULT 0, next_at REAL NOT NULL,
                until_at REAL, token TEXT, created REAL NOT NULL,
                CHECK ((state='leased') = (token IS NOT NULL AND until_at IS NOT NULL))
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS ready ON jobs(state,next_at,created)")
            conn.execute("CREATE INDEX IF NOT EXISTS expiry ON jobs(state,until_at)")

    @contextmanager
    def tx(self):
        conn = sqlite3.connect(self.db, timeout=5, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def view(row):
        return dict(id=row["id"], payload=json.loads(row["payload"]), state=row["state"],
                    attempts=row["attempts"], available_at=row["next_at"], lease_until=row["until_at"])

    def submit(self, key, body):
        if not key or not IDENT.fullmatch(key):
            raise Problem(400, "valid Idempotency-Key required")
        if set(body) != {"shipment_id", "depot"} or any(
                not isinstance(val, str) or not IDENT.fullmatch(val) for val in body.values()):
            raise Problem(400, "provide shipment_id and depot identifiers")
        packed = json.dumps(body, sort_keys=True)
        with self.tx() as conn:
            now = self.clock()
            existing = conn.execute("SELECT * FROM jobs WHERE idem=?", (key,)).fetchone()
            if existing:
                if existing["payload"] != packed:
                    raise Problem(409, "key already used for a different payload")
                return 200, self.view(existing)
            job = uuid4().hex
            conn.execute("INSERT INTO jobs(id,idem,payload,state,next_at,created) VALUES (?,?,?,'queued',?,?)",
                         (job, key, packed, now, now))
            return 201, self.view(conn.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone())

    @staticmethod
    def recover(conn, now):
        # Expiry counts as an attempt already made, so a crashing worker cannot loop forever.
        conn.execute("""UPDATE jobs SET state=CASE WHEN attempts>=? THEN 'dead' ELSE 'queued' END,
                      next_at=?, until_at=NULL, token=NULL WHERE state='leased' AND until_at<=?""",
                     (MAX_ATTEMPTS, now, now))

    def claim(self, lease):
        if type(lease) is not int or not 1 <= lease <= 300:
            raise Problem(400, "lease_seconds must be an integer between 1 and 300")
        with self.tx() as conn:
            now = self.clock()
            self.recover(conn, now)
            row = conn.execute("""SELECT id FROM jobs WHERE state='queued' AND next_at<=?
                                  ORDER BY next_at,created,id LIMIT 1""", (now,)).fetchone()
            if not row:
                return None
            token = secrets.token_urlsafe(24)
            conn.execute("""UPDATE jobs SET state='leased',attempts=attempts+1,until_at=?,token=?
                          WHERE id=?""", (now + lease, token, row["id"]))
            return self.view(conn.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone()) | {"token": token}

    def settle(self, job, token, success):
        if not isinstance(token, str) or not IDENT.fullmatch(token) or type(success) is not bool:
            raise Problem(400, "token and boolean success are required")
        with self.tx() as conn:
            now = self.clock()
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
            if not row:
                raise Problem(404, "job not found")
            if row["state"] != "leased" or row["until_at"] <= now or not secrets.compare_digest(row["token"], token):
                raise Problem(409, "lease no longer valid")
            state = "done" if success else "dead" if row["attempts"] >= MAX_ATTEMPTS else "queued"
            due = now + 2 ** row["attempts"] if state == "queued" else now
            conn.execute("UPDATE jobs SET state=?,next_at=?,until_at=NULL,token=NULL WHERE id=?", (state, due, job))
            return self.view(conn.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone())

    def get(self, job):
        with self.tx() as conn:
            self.recover(conn, self.clock())
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
        if not row:
            raise Problem(404, "job not found")
        return self.view(row)

    def ready(self):
        conn = sqlite3.connect(self.db, timeout=3)
        try:
            conn.execute("SELECT 1 FROM jobs LIMIT 1").fetchone()
        finally:
            conn.close()

    def metrics(self):
        with self.tx() as conn:
            now = self.clock()
            self.recover(conn, now)
            rows = conn.execute("SELECT state,count(*) n FROM jobs GROUP BY state").fetchall()
            oldest = conn.execute("SELECT min(created) FROM jobs WHERE state='queued' AND next_at<=?", (now,)).fetchone()[0]
        counts = dict.fromkeys(("queued", "leased", "done", "dead"), 0)
        counts.update({r["state"]: r["n"] for r in rows})
        return {"jobs": counts, "oldest_ready_seconds": None if oldest is None else round(max(0, now-oldest), 3)}

def server_for(address, queue):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def parse_body(self):
            if self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json":
                raise Problem(415, "send fixed-length application/json")
            length = self.headers.get("Content-Length", "")
            if len(self.headers.get_all("Content-Length", [])) != 1 or not length.isascii() or not length.isdecimal() or len(length) > 5:
                raise Problem(400, "invalid Content-Length")
            if not 1 <= int(length) <= 4096:
                raise Problem(413, "request body must be 1 to 4096 bytes")
            try:
                raw = self.rfile.read(int(length))
                if len(raw) != int(length):
                    raise Problem(400, "incomplete request body")
                body = json.loads(raw)
            except (ValueError, UnicodeError, RecursionError):
                raise Problem(400, "invalid JSON") from None
            if not isinstance(body, dict):
                raise Problem(400, "JSON object required")
            return body

        def do_GET(self):
            self.handle_route()

        def do_POST(self):
            self.handle_route()

        def handle_route(self):
            started = time.monotonic()
            request_id = uuid4().hex
            key = "unmatched"
            try:
                path = urlsplit(self.path).path
                match = re.fullmatch(r"/jobs/([a-f0-9]{32})(/settle)?", path)
                if self.command == "GET" and path == "/health":
                    key, status, result = "health", 200, {"status": "ok"}
                    queue.ready()
                elif self.command == "GET" and path == "/metrics":
                    key, status, result = "metrics", 200, queue.metrics()
                elif self.command == "GET" and match and not match[2]:
                    key, status, result = "get", 200, queue.get(match[1])
                elif self.command == "POST" and path == "/jobs":
                    key = "submit"
                    status, result = queue.submit(self.headers.get("Idempotency-Key"), self.parse_body())
                elif self.command == "POST" and path == "/claim":
                    key = "claim"
                    body = self.parse_body()
                    if set(body) - {"lease_seconds"}:
                        raise Problem(400, "unexpected claim field")
                    status, result = 200, {"job": queue.claim(body.get("lease_seconds", 30))}
                elif self.command == "POST" and match and match[2]:
                    key = "settle"
                    body = self.parse_body()
                    if set(body) != {"token", "success"}:
                        raise Problem(400, "exactly token and success are required")
                    status, result = 200, queue.settle(match[1], body["token"], body["success"])
                else:
                    raise Problem(404, "route not found")
            except Problem as exc:
                status, result = exc.status, {"error": exc.message}
            except TimeoutError:
                status, result = 408, {"error": "request timed out"}
            except sqlite3.Error:
                status, result = 503, {"error": "storage temporarily unavailable"}
            except ValueError:
                status, result = 400, {"error": "invalid request target"}
            data = json.dumps(result).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Request-ID", request_id)
            self.end_headers()
            try:
                self.wfile.write(data)
            except OSError:
                pass
            logging.info(json.dumps(dict(request_id=request_id, action=key, status=status,
                                         elapsed_ms=round((time.monotonic()-started)*1000, 1))))

        def setup(self):
            super().setup()
            self.connection.settimeout(5)

    return ThreadingHTTPServer(address, Handler)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="dispatch.sqlite3")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with server_for(("127.0.0.1", args.port), Queue(args.db)) as server:
        print(f"QueueGuard listening on http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
