"""Static files, a deterministic outdoor source, and a narrow same-origin SCO proxy."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

import sco
from weather import FRONT, reading

WEB = Path(__file__).resolve().parents[1] / "web"
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}


class Desk(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, body, content_type="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; "
                         "object-src 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.route(False)

    def do_POST(self):
        self.route(True)

    def route(self, post):
        url = urlsplit(self.path)
        host = self.headers.get("Host", "")
        if host not in ("127.0.0.1:8765", "localhost:8765", "desk:8080"):
            return self.send(403, {"error": "invalid_host"})
        try:
            if post:
                if self.headers.get("X-Rush-Desk") != "advance":
                    return self.send(403, {"error": "invalid_request"})
                match = re.fullmatch("/api/weather/([0-9]{1,2})", url.path)
                if match:
                    return self.send(200, sco.weather(int(match[1])))
            elif url.path in STATIC:
                name, mime = STATIC[url.path]
                return self.send(200, (WEB / name).read_bytes(), mime)
            elif url.path == "/api/brief":
                return self.send(200, sco.checked_brief())
            elif url.path == "/api/lots":
                items = parse_qs(url.query, keep_blank_values=True).get("item", [])
                return self.send(*sco.lookup(items[0] if len(items) == 1 else ""))
            elif url.path == "/api/weather":
                return self.send(200, sco.weather())
            elif match := re.fullmatch("/feed/([0-9]{1,2})", url.path):
                step = int(match[1])
                if step < len(FRONT):
                    return self.send(200, reading(step))
            return self.send(404, {"error": "not_found"})
        except (OSError, sco.ServiceError, KeyError, TypeError, json.JSONDecodeError):
            return self.send(503, {"error": "sco_unavailable"})
        except ValueError:
            return self.send(409, {"error": "refresh_required"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Desk).serve_forever()
