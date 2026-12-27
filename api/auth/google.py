
import os
import json
import secrets
import time
from http.server import BaseHTTPRequestHandler

from google.oauth2 import id_token
from google.auth.transport.requests import Request

from api._lib.auth import (
    redis_command,
    session_key,
    find_member_by_email,
    COOKIE_NAME
)

APP_ORIGIN = "https://ecpc-2027-system.vercel.app"
SESSION_TTL = 604800


def respond(handler, status, data, cookie=None):
    body = json.dumps(data).encode("utf-8")

    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(body)))

    if cookie:
        handler.send_header("Set-Cookie", cookie)

    handler.end_headers()
    handler.wfile.write(body)


class handler(BaseHTTPRequestHandler):

    def do_POST(self):
        if self.headers.get("Origin") != APP_ORIGIN:
            return respond(self, 403, {"error": "Forbidden"})

        try:
            length = int(self.headers.get("Content-Length", "0"))

            if length <= 0 or length > 12000:
                return respond(self, 400, {"error": "Invalid request"})

            body = json.loads(self.rfile.read(length))
            credential = body.get("credential")

            if not isinstance(credential, str) or not credential:
                return respond(self, 400, {"error": "Missing credential"})

            google_user = id_token.verify_oauth2_token(
                credential,
                Request(),
                os.environ["GOOGLE_CLIENT_ID"]
            )

            email = google_user.get("email", "").strip().lower()

            if not email or google_user.get("email_verified") is not True:
                return respond(self, 401, {"error": "Invalid identity"})

            coach_email = os.environ["COACH_EMAIL"].strip().lower()

            if email == coach_email:
                user = {"role": "coach", "email": email}
            else:
                member = find_member_by_email(email)

                if not member:
                    return respond(
                        self, 403, {"error": "Access not authorized"}
                    )

                user = {"role": "trainee", **member}

            session_id = secrets.token_urlsafe(32)

            redis_command([
                "SET",
                session_key(session_id),
                json.dumps({
                    **user,
                    "created_at": int(time.time())
                }),
                "EX",
                SESSION_TTL
            ])

            cookie = (
                f"{COOKIE_NAME}={session_id}; "
                f"Path=/; Max-Age={SESSION_TTL}; "
                "HttpOnly; Secure; SameSite=Lax"
            )

            return respond(
                self, 200,
                {"ok": True, "user": user},
                cookie
            )

        except Exception:
            return respond(
                self, 500,
                {"error": "Authentication service unavailable"}
            )
