"""A pretend payment provider that can fail in the ways real ones do.

    POST /refunds                       {"order": ..., "amount": ...} and an Idempotency-Key
    GET  /refunds?idempotency_key=...   the refunds that happened
    POST /fail-next                     {"mode": ...} how the next refund goes wrong
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

FAILURES = {
    "decline": "refuses the refund",
    "timeout": "never answers and does nothing",
    "commit-then-timeout": "pays the refund, but never answers",
}


class Provider(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], *, silence_seconds: float = 10) -> None:
        super().__init__(address, Handler)
        self.silence_seconds = silence_seconds
        self.refunds: dict[str, dict] = {}  # by idempotency key
        self.fail_next: str | None = None
        self.lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    server: Provider

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/fail-next":
            if body.get("mode") not in FAILURES:
                return self.answer(422, {"error": f"mode must be one of {list(FAILURES)}"})
            self.server.fail_next = body["mode"]
            return self.answer(200, {})

        key = self.headers["Idempotency-Key"]
        with self.server.lock:
            failure, self.server.fail_next = self.server.fail_next, None
            if failure in (None, "commit-then-timeout") and key not in self.server.refunds:
                number = len(self.server.refunds) + 1
                self.server.refunds[key] = {"id": f"re_{number}", "idempotency_key": key} | body
                self.log_message("Paid refund %s: %s", number, body)
        if failure == "decline":
            return self.answer(402, {"error": "The card issuer declined the refund"})
        if failure:
            self.log_message("Going silent: %s", failure)
            time.sleep(self.server.silence_seconds)
            self.close_connection = True
            return None
        return self.answer(200, self.server.refunds[key])

    def do_GET(self) -> None:
        wanted = parse_qs(urlsplit(self.path).query).get("idempotency_key")
        refunds = [
            refund
            for key, refund in list(self.server.refunds.items())
            if wanted is None or key in wanted
        ]
        self.answer(200, {"refunds": refunds})

    def answer(self, status: int, body: dict) -> None:
        content = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_request(self, *_: object) -> None:
        pass  # only what happened to money is worth a line
