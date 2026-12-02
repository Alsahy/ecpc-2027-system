
import os
import json
import hmac
import hashlib
import logging

import requests

COOKIE_NAME = "__Host-ecpc_session"
NOTION_VERSION = "2022-06-28"

logger = logging.getLogger("ecpc.auth")


def session_key(session_id):
    secret = os.environ["SESSION_SECRET"].encode("utf-8")

    if len(secret) < 32:
        raise ValueError("SESSION_SECRET is too short")

    digest = hmac.new(
        secret, session_id.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    return f"session:{digest}"


def redis_command(command):
    url = os.environ["UPSTASH_REDIS_REST_URL"]
    token = os.environ["UPSTASH_REDIS_REST_TOKEN"]

    if not url.startswith("https://"):
        raise ValueError("Invalid Redis URL")

    response = requests.post(
        url,
        headers={"Authorization": f"Bearer {token}"},
        json=command,
        timeout=10
    )
    response.raise_for_status()

    result = response.json()

    if "error" in result:
        raise RuntimeError("Redis operation failed")

    return result.get("result")


def find_member_by_email(email):
    response = requests.post(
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
    response.raise_for_status()

    results = response.json().get("results", [])

    if len(results) != 1:
        return None

    page = results[0]
    props = page.get("properties", {})

    stored_email = props.get("Email", {}).get("email")
    if not stored_email or stored_email.strip().lower() != email:
        return None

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
        "member_id": page["id"],
        "team_id": teams[0]["id"],
        "name": name,
        "handle": handle,
        "email": email
    }


def get_current_user(handler):
    raw_cookie_header = handler.headers.get("Cookie", "")

    session_id = None

    for item in raw_cookie_header.split(";"):
        name, separator, value = item.strip().partition("=")

        if separator and name == COOKIE_NAME:
            session_id = value.strip()
            break

    logger.info(
        "SESSION_DIAG cookie_header_present=%s cookie_found=%s",
        bool(raw_cookie_header),
        bool(session_id)
    )

    if not session_id:
        return None

    key = session_key(session_id)
    raw_session = redis_command(["GET", key])

    if raw_session is None:
        logger.warning("SESSION_DIAG redis_session_found=false")
        return None

    if not isinstance(raw_session, str):
        logger.warning("SESSION_DIAG redis_value_is_string=false")
        return None

    try:
        session = json.loads(raw_session)
    except (TypeError, json.JSONDecodeError):
        logger.warning("SESSION_DIAG session_json_valid=false")
        return None

    if not isinstance(session, dict):
        logger.warning("SESSION_DIAG session_is_object=false")
        return None

    logger.info("SESSION_DIAG redis_session_found=true")

    email = session.get("email", "").strip().lower()

    if not email:
        logger.warning("SESSION_DIAG session_email_present=false")
        return None

    coach_email = os.environ["COACH_EMAIL"].strip().lower()

    if email == coach_email:
        if session.get("role") != "coach":
            logger.warning("SESSION_DIAG coach_role_valid=false")
            return None

        logger.info("SESSION_DIAG coach_session_valid=true")

        return {
            "role": "coach",
            "email": email
        }

    if session.get("role") != "trainee":
        logger.warning("SESSION_DIAG trainee_role_valid=false")
        return None

    member = find_member_by_email(email)

    if not member:
        logger.warning("SESSION_DIAG trainee_member_found=false")
        return None

    if member["member_id"] != session.get("member_id"):
        logger.warning("SESSION_DIAG trainee_member_match=false")
        return None

    return {
        "role": "trainee",
        **member
    }
