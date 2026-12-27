"""The page. PINKY_DESK=1 adds the owner's buttons; the public copy can only look.

    python3 -m pinky.web 8080
"""
import json
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime
from email.utils import parseaddr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import brain, config as settings
from .gateway import Gateway, GatewayError, NotConnected
from .ledger import Ledger
from .mail import CanSend, Mail

PAGE = Path(__file__).with_name("page.html")
DESK = os.environ.get("PINKY_DESK") == "1"


class Limit:
    """Visitors share the owner's free model quota, so spend it slowly."""
    def __init__(self, count, seconds):
        self.count, self.seconds, self.times, self.lock = count, seconds, deque(), threading.Lock()

    def take(self):
        with self.lock:
            now = time.time()
            while self.times and now - self.times[0] > self.seconds:
                self.times.popleft()
            if len(self.times) >= self.count:
                return False
            self.times.append(now)
            return True


checks, day_checks, proofs = Limit(4, 60), Limit(80, 86400), Limit(6, 60)


def name_of(address, people):
    name, plain_address = parseaddr(address)
    return name or people.get(plain_address) or plain_address.split("@")[0]


def state(config):
    ledger, now = Ledger(config.db), config.now()
    people = ledger.fact("people", {})
    answering = ledger.fact("answering", {})

    def heard(promise_id):
        message = answering.get(str(promise_id))
        return message and {"from": name_of(message["from"], people), "text": message["text"]}

    promises = [{
        "id": p["id"], "quote": p["quote"], "what": p["what"], "to": [name_of(a, people) for a in p["to"]],
        "subject": p["subject"], "made": p["made"].isoformat(), "due": p["due"] and p["due"].isoformat(),
        "state": brain.urgency(p, now, config), "proof": p["proof"], "draft": p["draft_body"],
        "file": p["draft_file"], "heard": heard(p["id"]), "drafted_at": p["drafted_at"]} for p in ledger.promises()]
    return {"now": now.isoformat(), "owner": config.owner_name, "desk": DESK, "promises": promises,
            "runs": ledger.runs(), "proof": ledger.fact("proof")}


def check(config, text):
    """Read one message a visitor typed, exactly as the sweep would read it. Nothing is stored."""
    now = config.now()
    thread = {"id": "visitor", "subject": "(typed on the page)", "messages": [
        {"id": "v", "from": config.owner_name, "to": ["someone"], "at": now, "owner": True, "text": text}]}
    raw, _ = brain.ask(Gateway(), config, brain.extraction_prompt(config.owner_name, thread), brain.EXTRACT_SCHEMA)
    promises, _ = brain.verify(raw, thread, (), config.tz)
    return [{"quote": p["quote"], "strength": p["strength"], "due": p["due"] and p["due"].isoformat()} for p in promises]


class Handler(BaseHTTPRequestHandler):
    config = None

    def reply(self, body, status=200, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/":
            self.reply(PAGE.read_bytes(), kind="text/html; charset=utf-8")
        elif path == "/api/state":
            self.reply(state(self.config))
        else:
            self.reply({"error": "not found"}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 4000:
            return self.reply({"error": "That is too long. Try one message."}, 413)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/api/try-to-send":
                if not proofs.take():
                    return self.reply({"error": "Give the lock a minute to rest, then try again."}, 429)
                return self.reply({"at": self.config.now().isoformat(),
                                   "routes": Mail(Gateway(), self.config).prove_it_cannot_send()})
            if self.path == "/api/check":
                text = str(body.get("text", "")).strip()
                if not 3 <= len(text) <= 1000:
                    return self.reply({"error": "Type a message of up to 1,000 characters."}, 400)
                if not checks.take() or not day_checks.take():
                    return self.reply({"error": "Pinky is reading a lot right now. Try again in a minute."}, 429)
                return self.reply({"promises": check(self.config, text)})
            if self.path == "/api/close" and DESK:
                Ledger(self.config.db).close(int(body["id"]))
                return self.reply({"ok": True})
            self.reply({"error": "not found"}, 404)
        except CanSend as error:
            self.reply({"error": f"The lock is open: {error}"}, 500)
        except (GatewayError, NotConnected) as error:
            print(f"{datetime.now().isoformat()} {error}", file=sys.stderr)
            self.reply({"error": "Pinky could not reach the connector. Try again shortly."}, 502)
        except (ValueError, KeyError, TypeError, AttributeError):
            self.reply({"error": "Pinky could not read that."}, 400)

    def log_message(self, *args):
        pass


def main():
    Handler.config = settings.load()
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
