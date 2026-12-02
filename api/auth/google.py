
import os
import json
import hmac
import hashlib
import secrets
from http.server import BaseHTTPRequestHandler
from http.cookies import SimpleCookie

import requests
from google.oauth2 import id_token
from google.auth.transport.requests import Request


APP_ORIGIN = "https://ecpc-2027-system.vercel.app"
NOTION_VERSION = "2022-06-28"
SESSION_TTL = 60 * 60 * 24 * 7
COOKIE_NAME = "__Host-ecpc_session"


def json_response(handler, status, data, headers=None):
    body = json.dumps(data).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(body)))

    if headers:
        for key, value in headers.items():
            handler.send_header(key, value)

    handler.end_headers()
    handler.wfile.write(body)


def notion_headers():
    return {
        "Authorization": f"Bearer {os.environ['NOTION_TOKEN']}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json"
    }


def get_member_by_email(email):
    database_id = os.environ["MEMBERS_DB_ID"]

    response = requests.post(
        f"https://api.notion.com/v1/databases/{database_id}/query",
        headers=notion_headers(),
        json={
            "filter": {
                "property": "Email",
                "email": {"equals": email}
            },
            "page_size": 2
        },
        timeout=15
    )

    response.raise_for_status()
    results = response.json().get("results", [])

    if len(results) != 1:
        return None

    page = results[0]
    props = page.get("properties", {})

    name_items = props.get("Name", {}).get("title", [])
    name = "".join(item.get("plain_text", "") for item in name_items)

    handle_items = props.get("Handle", {}).get("rich_text", [])
    handle = "".join(item.get("plain_text", "") for item in handle_items)

    teams = props.get("Team", {}).get("relation", [])

    if len(teams) != 1:
        return None

    return {
        "member_id": page["id"],
        "team_id": teams[0]["id"],
        "name": name,
        "handle": handle,
        "email": email
    }


def redis_command(command):
    response = requests.post(
        os.environ["UPSTASH_REDIS_REST_URL"],
        headers={
            "Authorization": (
                f"Bearer {os.environ['UPSTASH_REDIS_REST_TOKEN']}"
            )
        },
        json=command,
        timeout=10
    )

    response.raise_for_status()
    result = response.json()

    if "error" in result:
        raise RuntimeError("Redis operation failed")

    return result.get("result")


def session_key(session_id):
    secret = os.environ["SESSION_SECRET"].encode("utf-8")

    digest = hmac.new(
        secret,
        session_id.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()

    return f"session:{digest}"


class handler(BaseHTTPRequestHandler):

    def do_POST(self):
        if self.headers.get("Origin") != APP_ORIGIN:
            return json_response(self, 403, {"error": "Forbidden"})

        try:
            length = int(self.headers.get("Content-Length", "0"))

            if length <= 0 or length > 12000:
                return json_response(self, 400, {"error": "Invalid request"})

            body = json.loads(self.rfile.read(length))
            credential = body.get("credential")

            if not isinstance(credential, str) or not credential:
                return json_response(self, 400, {"error": "Missing credential"})

            client_id = os.environ["GOOGLE_CLIENT_ID"]

            google_user = id_token.verify_oauth2_token(
                credential,
                Request(),
                client_id
            )

            email = google_user.get("email", "").strip().lower()

            if not email or google_user.get("email_verified") is not True:
                return json_response(self, 401, {"error": "Invalid identity"})

            coach_email = os.environ["COACH_EMAIL"].strip().lower()

            if email == coach_email:
                user = {
                    "role": "coach",
                    "email": email
                }
            else:
                member = get_member_by_email(email)

                if not member:
                    return json_response(
                        self, 403, {"error": "Access not authorized"}
                    )

                user = {
                    "role": "trainee",
                    **member
                }

            session_id = secrets.token_urlsafe(32)

            session_data = {
                **user,
                "created_at": int(__import__("time").time())
            }

            redis_command([
                "SET",
                session_key(session_id),
                json.dumps(session_data),
                "EX",
                SESSION_TTL
            ])

            cookie = (
                f"{COOKIE_NAME}={session_id}; "
                f"Path=/; Max-Age={SESSION_TTL}; "
                "HttpOnly; Secure; SameSite=Lax"
            )

            return json_response(
                self,
                200,
                {"ok": True, "user": user},
                {"Set-Cookie": cookie}
            )

        except Exception:
            return json_response(
                self, 500, {"error": "Authentication service unavailable"}
            )
