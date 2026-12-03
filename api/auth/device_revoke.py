import json
from http.server import BaseHTTPRequestHandler

from api._lib.device_auth import revoke_device_token


def respond(handler, status, data):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class handler(BaseHTTPRequestHandler):

    def do_POST(self):
        try:
            if not revoke_device_token(self):
                return respond(self, 401, {"ok": False, "error": "Authentication required"})
            return respond(self, 200, {"ok": True})
        except Exception:
            return respond(self, 500, {"ok": False, "error": "Device revocation unavailable"})
