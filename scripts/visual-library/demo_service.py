"""Fictional back office used by the visual library's demo environment.

A real HTTP service with invented data, so that the agents' tool calls in the
screenshots and recordings are real calls. It listens on 127.0.0.1 only and
keeps announcements in memory. Standard library only.
"""

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STORES = [
    {"id": "lisbon", "city": "Lisbon", "status": "open", "opened_on": "2025-04-07"},
    {"id": "braga", "city": "Braga", "status": "open", "opened_on": "2026-02-16"},
    {"id": "porto", "city": "Porto", "status": "opening", "opens_on": "2027-03-12"},
]
INVENTORY = {
    "lisbon": {"espresso_beans_kg": 84, "filter_beans_kg": 31, "oat_milk_l": 120, "cups": 5200},
    "braga": {"espresso_beans_kg": 46, "filter_beans_kg": 12, "oat_milk_l": 64, "cups": 2100},
    "porto": {"espresso_beans_kg": 18, "filter_beans_kg": 0, "oat_milk_l": 0, "cups": 800},
}
ANNOUNCEMENTS: list[dict] = []


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: object) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/stores":
            return self._send(200, {"stores": STORES})
        if self.path == "/announcements":
            return self._send(200, {"announcements": ANNOUNCEMENTS})
        match = re.fullmatch(r"/stores/([a-z]+)/inventory", self.path)
        if match and match.group(1) in INVENTORY:
            return self._send(200, {"store": match.group(1), "stock": INVENTORY[match.group(1)]})
        return self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/announcements":
            return self._send(404, {"error": "not found"})
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        item = {"id": f"ann-{len(ANNOUNCEMENTS) + 1}", "status": "published", **body}
        ANNOUNCEMENTS.append(item)
        return self._send(201, item)

    def log_message(self, fmt: str, *args: object) -> None:
        print(fmt % args, flush=True)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8099), Handler).serve_forever()
