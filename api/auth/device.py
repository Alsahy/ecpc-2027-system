import json
from http.server import BaseHTTPRequestHandler

from api._lib.device_auth import (
    DEVICE_TOKEN_TTL,
    InvalidGoogleCredential,
    issue_device_token,
)


def respond(handler, status, data):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Pragma", "no-cache")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class handler(BaseHTTPRequestHandler):

    def do_POST(self):
        try:
            raw_length = self.headers.get("Content-Length", "0")
            try:
                length = int(raw_length)
            except (TypeError, ValueError):
                return respond(self, 400, {"ok": False, "error": "Invalid request"})

            if length <= 0 or length > 12000:
                return respond(self, 400, {"ok": False, "error": "Invalid request"})

            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                return respond(self, 400, {"ok": False, "error": "Invalid request"})

            credential = body.get("credential")
            if not isinstance(credential, str) or not credential.strip():
                return respond(self, 400, {"ok": False, "error": "Missing Google credential"})

            token, member = issue_device_token(credential.strip())
            return respond(self, 200, {
                "ok": True,
                "access_token": token,
                "token_type": "Bearer",
                "expires_in": DEVICE_TOKEN_TTL,
                "user": {
                    "name": member.get("name") or "متدرب",
                    "handle": member.get("handle") or ""
                }
            })

        except InvalidGoogleCredential:
            return respond(self, 401, {"ok": False, "error": "Invalid Google identity"})
        except PermissionError:
            return respond(self, 403, {"ok": False, "error": "Account is not authorized for device access"})
        except Exception:
            return respond(self, 500, {"ok": False, "error": "Device authentication unavailable"})
