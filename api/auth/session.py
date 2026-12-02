
import os
import json
import hmac
import hashlib
from http.server import BaseHTTPRequestHandler
from http.cookies import SimpleCookie

import requests


COOKIE_NAME = "__Host-ecpc_session"


def json_response(handler, status, data):
    body = json.dumps(data).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def get_session(session_id):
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
        json=["GET", key],
        timeout=10
    )

    response.raise_for_status()
    result = response.json().get("result")

    if not isinstance(result, str):
        return None

    return json.loads(result)


class handler(BaseHTTPRequestHandler):

    def do_GET(self):
        try:
            cookie = SimpleCookie()
            cookie.load(self.headers.get("Cookie", ""))

            morsel = cookie.get(COOKIE_NAME)

            if not morsel or not morsel.value:
                return json_response(
                    self, 401, {"authenticated": False}
                )

            session = get_session(morsel.value)

            if not session:
                return json_response(
                    self, 401, {"authenticated": False}
                )

            public_user = {
                "role": session.get("role"),
                "email": session.get("email"),
                "name": session.get("name")
            }

            return json_response(
                self,
                200,
                {
                    "authenticated": True,
                    "user": public_user
                }
            )

        except Exception:
            return json_response(
                self, 500, {"error": "Session service unavailable"}
            )
