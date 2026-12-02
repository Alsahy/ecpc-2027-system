
import os
import hmac
import hashlib
from http.server import BaseHTTPRequestHandler
from http.cookies import SimpleCookie

import requests


APP_ORIGIN = "https://ecpc-2027-system.vercel.app"
COOKIE_NAME = "__Host-ecpc_session"


def redis_delete(session_id):
    secret = os.environ["SESSION_SECRET"].encode("utf-8")

    digest = hmac.new(
        secret,
        session_id.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()

    key = f"session:{digest}"

    response = requests.post(
        os.environ["UPSTASH_REDIS_REST_URL"],
        headers={
            "Authorization": (
                f"Bearer {os.environ['UPSTASH_REDIS_REST_TOKEN']}"
            )
        },
        json=["DEL", key],
        timeout=10
    )

    response.raise_for_status()

    if "error" in response.json():
        raise RuntimeError("Redis operation failed")


def json_response(handler, status, data):
    import json

    body = json.dumps(data).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header(
        "Set-Cookie",
        f"{COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax"
    )
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class handler(BaseHTTPRequestHandler):

    def do_POST(self):
        if self.headers.get("Origin") != APP_ORIGIN:
            return json_response(self, 403, {"error": "Forbidden"})

        try:
            cookie = SimpleCookie()
            cookie.load(self.headers.get("Cookie", ""))

            morsel = cookie.get(COOKIE_NAME)

            if morsel and morsel.value:
                redis_delete(morsel.value)

            return json_response(self, 200, {"ok": True})

        except Exception:
            return json_response(
                self, 500, {"error": "Logout service unavailable"}
            )
