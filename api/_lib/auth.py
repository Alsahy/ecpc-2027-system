
import os
import json
import hmac
import hashlib
from http.cookies import SimpleCookie

import requests


COOKIE_NAME = "__Host-ecpc_session"
NOTION_VERSION = "2022-06-28"


def get_current_user(handler):
    """Return the currently authenticated user, or None."""

    cookie = SimpleCookie()
    cookie.load(handler.headers.get("Cookie", ""))

    morsel = cookie.get(COOKIE_NAME)
    if not morsel or not morsel.value:
        return None

    session_id = morsel.value

    secret = os.environ["SESSION_SECRET"].encode("utf-8")
    digest = hmac.new(
        secret, session_id.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    redis_response = requests.post(
        os.environ["UPSTASH_REDIS_REST_URL"],
        headers={
            "Authorization": (
                f"Bearer {os.environ['UPSTASH_REDIS_REST_TOKEN']}"
            )
        },
        json=["GET", f"session:{digest}"],
        timeout=10
    )
    redis_response.raise_for_status()

    session_data = redis_response.json().get("result")
    if not isinstance(session_data, str):
        return None

    session = json.loads(session_data)
    email = session.get("email", "").strip().lower()

    if not email:
        return None

    coach_email = os.environ["COACH_EMAIL"].strip().lower()

    if email == coach_email:
        return {
            "role": "coach",
            "email": email
        }

    if session.get("role") != "trainee":
        return None

    notion_response = requests.post(
        f"https://api.notion.com/v1/databases/"
        f"{os.environ['MEMBERS_DB_ID']}/query",
        headers={
            "Authorization": f"Bearer {os.environ['NOTION_TOKEN']}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json"
        },
        json={
            "filter": {
                "property": "Email",
                "email": {"equals": email}
            },
            "page_size": 2
        },
        timeout=15
    )
    notion_response.raise_for_status()

    results = notion_response.json().get("results", [])

    if len(results) != 1:
        return None

    member = results[0]

    # Ensure this is the same member who originally logged in.
    if member.get("id") != session.get("member_id"):
        return None

    props = member.get("properties", {})

    teams = props.get("Team", {}).get("relation", [])
    if len(teams) != 1:
        return None

    name_items = props.get("Name", {}).get("title", [])
    name = "".join(
        item.get("plain_text", "") for item in name_items
    )

    handle_items = props.get("Handle", {}).get("rich_text", [])
    handle = "".join(
        item.get("plain_text", "") for item in handle_items
    )

    return {
        "role": "trainee",
        "email": email,
        "member_id": member["id"],
        "team_id": teams[0]["id"],
        "name": name,
        "handle": handle
    }
