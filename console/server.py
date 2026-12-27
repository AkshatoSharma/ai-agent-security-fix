"""The local web server for the console. It uses only Python's own tools.

Safety rules, each one on purpose:
  * It listens on 127.0.0.1 only, never on 0.0.0.0, so only this computer can reach it.
  * It answers only when the Host header is 127.0.0.1 or localhost, and a browser
    Origin, if present, must be one of those too. A web page on another site
    cannot make your browser run attacks, answer approvals or change the policy here.
  * Every change (POST) must be JSON, and must be small.
  * The page needs no outside files, and a strict Content-Security-Policy says so.
  * It serves only three fixed files and the fixed API paths below.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import policy_dial
from attack_replay.scenarios import SCENARIOS
from lead_shield import check as shield_check
from lead_shield import demo as shield_demo

from .core import Busy, Console

HOST = "127.0.0.1"
PORT = 8001
MAX_BODY = 200_000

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

CUSTOMERS = ["nordvik-cold", "halvorsen-freight", "castellan-parts"]


class Handler(BaseHTTPRequestHandler):
    server_version = "Console"

    # -- plumbing ----------------------------------------------------------

    def log_message(self, format, *args):  # keep the terminal quiet
        pass

    def allowed_hosts(self):
        port = self.server.server_port
        return {f"{HOST}:{port}", f"localhost:{port}"}

    def send_bytes(self, status, content_type, body, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in {**SECURITY_HEADERS, **(extra or {})}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, data, extra=None):
        self.send_bytes(status, "application/json; charset=utf-8", json.dumps(data, allow_nan=False).encode(), extra)

    def host_is_ok(self):
        if self.headers.get("Host", "") not in self.allowed_hosts():
            self.send_json(403, {"error": "Wrong Host header."})
            return False
        return True

    @property
    def console(self) -> Console:
        return self.server.console

    # -- reading -----------------------------------------------------------

    def do_GET(self):
        if not self.host_is_ok():
            return
        parts = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        try:
            if parts.path in FILES:
                name, content_type = FILES[parts.path]
                self.send_bytes(200, content_type, (STATIC / name).read_bytes())
                return
            route = self.GET_ROUTES.get(parts.path)
            if route is None:
                self.send_json(404, {"error": "Not found."})
                return
            status, data, *extra = route(self, query)
            self.send_json(status, data, extra[0] if extra else None)
        except ValueError as problem:
            self.send_json(400, {"error": str(problem)})
        except Exception as problem:
            self.send_json(500, {"error": f"The console hit a problem: {type(problem).__name__}."})

    def get_scenarios(self, query):
        return 200, {"scenarios": SCENARIOS, "customers": CUSTOMERS}

    def get_job(self, query):
        job = self.console.job(query.get("id"))
        return (200, job) if job else (404, {"error": "No such run. It may be too old."})

    def get_last(self, query):
        return 200, {"last": self.console.last}

    def get_desk(self, query):
        return 200, {"cards": self.console.desk.cards(), "timeout": self.console.desk.timeout}

    def get_blackbox(self, query):
        try:
            limit = int(query.get("limit", "200"))
        except ValueError:
            raise ValueError("The limit must be a whole number.")
        if not 1 <= limit <= 1000:
            raise ValueError("The limit must be between 1 and 1000.")
        box = self.console.box
        entries = box.search(q=query.get("q", "")[:200], kind=query.get("kind", "")[:30], run=query.get("run", "")[:60], limit=limit)
        return 200, {"entries": entries, "total": len(box.entries()), "head": box.verify().get("head")}

    def get_export(self, query):
        return 200, self.console.box.export(), {"Content-Disposition": 'attachment; filename="black-box-export.json"'}

    def get_verify(self, query):
        return 200, self.console.box.verify()

    def get_tamper_demo(self, query):
        return 200, self.console.box.tamper_demo()

    def get_policy(self, query):
        return 200, {"policy": policy_dial.load(self.console.policy_path).as_dict()}

    def get_ledger(self, query):
        return 200, {"ledger": self.console.ledger_view()}

    def get_shield_demo(self, query):
        return 200, shield_demo()

    GET_ROUTES = {
        "/api/scenarios": get_scenarios,
        "/api/job": get_job,
        "/api/last": get_last,
        "/api/desk": get_desk,
        "/api/blackbox": get_blackbox,
        "/api/blackbox/export": get_export,
        "/api/blackbox/verify": get_verify,
        "/api/blackbox/tamper-demo": get_tamper_demo,
        "/api/policy": get_policy,
        "/api/ledger": get_ledger,
        "/api/shield/demo": get_shield_demo,
    }

    # -- changing things -----------------------------------------------------

    def post_run(self, payload):
        try:
            job = self.console.start_run(payload)
        except Busy as problem:
            return 409, {"error": str(problem)}
        return 202, {"job": job.id, "run": job.run}

    def post_decide(self, payload):
        if not isinstance(payload, dict) or not isinstance(payload.get("approve"), bool):
            raise ValueError("Send an id and approve: true or false.")
        done, message = self.console.desk.decide(payload.get("id"), payload["approve"])
        return (200, {"message": message}) if done else (409, {"error": message})

    def post_policy(self, payload):
        policy, problems = policy_dial.save(payload, self.console.policy_path, box=self.console.box)
        if problems:
            return 422, {"error": next(iter(problems.values())), "errors": problems}
        return 200, {"policy": policy.as_dict(), "message": "Policy saved."}

    def post_ledger_reset(self, payload):
        self.console.reset_ledger()
        return 200, {"ledger": {}}

    def post_shield_check(self, payload):
        if not isinstance(payload, dict):
            raise ValueError("Send an object with a list of entries.")
        return 200, shield_check(payload.get("entries"))

    POST_ROUTES = {
        "/api/run": post_run,
        "/api/desk/decide": post_decide,
        "/api/policy": post_policy,
        "/api/ledger/reset": post_ledger_reset,
        "/api/shield/check": post_shield_check,
    }

    def do_POST(self):
        if not self.host_is_ok():
            return
        route = self.POST_ROUTES.get(urlsplit(self.path).path)
        if route is None:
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
            status, data = route(self, payload)
            self.send_json(status, data)
        except (ValueError, UnicodeDecodeError) as problem:
            self.send_json(400, {"error": str(problem)})
        except Exception as problem:  # the console itself failed: say so, plainly
            self.send_json(500, {"error": f"The console hit a problem: {type(problem).__name__}."})


def make_server(port=PORT, console=None):
    """Create the server. It listens on 127.0.0.1 only."""
    httpd = ThreadingHTTPServer((HOST, port), Handler)
    httpd.daemon_threads = True
    httpd.console = console or Console()
    return httpd


def main():
    server = make_server()
    print(f"The console is running at http://{HOST}:{PORT}  (press Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
