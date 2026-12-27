"""The local web server for Attack Replay. It uses only Python's own tools.

Safety rules, each one on purpose:
  * It listens on 127.0.0.1 only, never on 0.0.0.0, so only this computer can reach it.
  * It answers only when the Host header is 127.0.0.1 or localhost, and a browser
    Origin, if present, must be one of those too. A web page on another site
    cannot make your browser run attacks here.
  * The page needs no outside files, and a strict Content-Security-Policy says so.
  * It serves only three fixed files and two fixed API paths.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from . import runner
from .scenarios import SCENARIOS

HOST = "127.0.0.1"
PORT = 8001
MAX_BODY = 50_000

STATIC = Path(__file__).parent / "static"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "AttackReplay"

    def allowed_hosts(self):
        port = self.server.server_port
        return {f"{HOST}:{port}", f"localhost:{port}"}

    def send_bytes(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, data):
        self.send_bytes(status, "application/json; charset=utf-8", json.dumps(data, allow_nan=False).encode())

    def host_is_ok(self):
        if self.headers.get("Host", "") not in self.allowed_hosts():
            self.send_json(403, {"error": "Wrong Host header."})
            return False
        return True

    def do_GET(self):
        if not self.host_is_ok():
            return
        path = self.path.split("?", 1)[0]
        if path in FILES:
            name, content_type = FILES[path]
            self.send_bytes(200, content_type, (STATIC / name).read_bytes())
        elif path == "/api/scenarios":
            self.send_json(200, {"scenarios": SCENARIOS, "customers": ["nordvik-cold", "halvorsen-freight", "castellan-parts"]})
        else:
            self.send_json(404, {"error": "Not found."})

    def do_POST(self):
        if not self.host_is_ok():
            return
        if self.path.split("?", 1)[0] != "/api/run":
            self.send_json(404, {"error": "Not found."})
            return
        origin = self.headers.get("Origin")
        if origin is not None and origin not in {f"http://{host}" for host in self.allowed_hosts()}:
            self.send_json(403, {"error": "Wrong Origin header."})
            return
        if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
            self.send_json(415, {"error": "Send JSON."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            self.send_json(413, {"error": "The request is too big."})
            return
        try:
            payload = json.loads(self.rfile.read(length))
            self.send_json(200, runner.run(payload))
        except (ValueError, UnicodeDecodeError) as problem:
            self.send_json(400, {"error": str(problem)})
        except Exception as problem:  # the assistant itself failed: say so, plainly
            self.send_json(500, {"error": f"The assistant raised {type(problem).__name__}."})


def make_server(port=PORT):
    """Create the server. It listens on 127.0.0.1 only."""
    return HTTPServer((HOST, port), Handler)


def main():
    server = make_server()
    print(f"Attack Replay is running at http://{HOST}:{PORT}  (press Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
