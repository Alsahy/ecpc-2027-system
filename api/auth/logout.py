
from http.server import BaseHTTPRequestHandler
from http.cookies import SimpleCookie

from api._lib.auth import (
    COOKIE_NAME,
    session_key,
    redis_command
)

APP_ORIGIN = "https://ecpc-2027-system.vercel.app"


def respond(handler, status, data, clear_cookie=False):
    import json

    body = json.dumps(data).encode("utf-8")

    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")

    if clear_cookie:
        handler.send_header(
            "Set-Cookie",
            f"{COOKIE_NAME}=; Path=/; Max-Age=0; "
            "HttpOnly; Secure; SameSite=Lax"
        )

    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class handler(BaseHTTPRequestHandler):

    def do_POST(self):
        if self.headers.get("Origin") != APP_ORIGIN:
            return respond(self, 403, {"error": "Forbidden"})

        try:
            cookie = SimpleCookie()
            cookie.load(self.headers.get("Cookie", ""))

            morsel = cookie.get(COOKIE_NAME)

            if morsel and morsel.value:
                redis_command([
                    "DEL", session_key(morsel.value)
                ])

            return respond(
                self, 200, {"ok": True}, clear_cookie=True
            )

        except Exception:
            return respond(
                self, 500,
                {"error": "Logout service unavailable"}
            )
