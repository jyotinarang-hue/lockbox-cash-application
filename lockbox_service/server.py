"""A small local web server for the control room (Python standard library only)."""
from __future__ import annotations

import base64
import json
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agent.sources import ROOT

from .engine import Engine

STATIC = Path(__file__).parent / "static"
engine = Engine()
player = {"on": False, "seconds": 2.5}


def watcher():
    """Picks up files dropped into an interface folder by hand (for example in Explorer)."""
    while True:
        time.sleep(1.5)
        try:
            engine.scan()
        except Exception:
            pass


def autoplay():
    while True:
        time.sleep(0.25)
        if player["on"]:
            time.sleep(player["seconds"])
            if player["on"] and not engine.next_delivery():
                player["on"] = False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._send(200, (STATIC / "control.html").read_bytes(), "text/html; charset=utf-8")
        if self.path == "/api/state":
            return self._send(200, engine.state() | {"playing": player["on"]})
        if self.path.startswith("/api/file?path="):
            from urllib.parse import unquote
            p = (ROOT / unquote(self.path.split("=", 1)[1])).resolve()
            allowed = [(ROOT / "runtime").resolve(), (ROOT / "data").resolve()]
            if not any(str(p).startswith(str(a)) for a in allowed) or not p.is_file():
                return self._send(404, {"error": "not found"})
            return self._send(200, {"name": p.name, "text": p.read_text(encoding="utf-8", errors="replace")[:60000]})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        try:
            route = self.path
            if route == "/api/push":
                engine.push(body["id"])
            elif route == "/api/next":
                engine.next_delivery()
            elif route == "/api/advance":
                engine.advance(datetime.fromisoformat(body["to"]))
            elif route == "/api/play":
                player["on"] = bool(body.get("on"))
                player["seconds"] = float(body.get("seconds", player["seconds"]))
            elif route == "/api/upload":
                engine.upload(body["interface"], body["filename"], base64.b64decode(body["content"]))
            elif route == "/api/act":
                engine.act(body["kind"], body["target"], body.get("note", ""))
            elif route == "/api/reset":
                player["on"] = False
                engine.reset()
            else:
                return self._send(404, {"error": "not found"})
            self._send(200, {"ok": True})
        except Exception as e:
            self._send(400, {"error": str(e)})


def serve(port: int):
    threading.Thread(target=watcher, daemon=True).start()
    threading.Thread(target=autoplay, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
