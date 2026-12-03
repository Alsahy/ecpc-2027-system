import hashlib
import hmac
import json
import os
import secrets
import time

from google.auth.transport.requests import Request
from google.oauth2 import id_token

from api._lib.auth import find_member_by_email, redis_command

DEVICE_TOKEN_TTL = 30 * 24 * 60 * 60


def _device_token_key(token):
    secret = os.environ["SESSION_SECRET"].encode("utf-8")
    if len(secret) < 32:
        raise ValueError("SESSION_SECRET is too short")

    digest = hmac.new(
        secret,
        token.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()
    return f"device:{digest}"


def issue_device_token(credential):
    google_user = id_token.verify_oauth2_token(
        credential,
        Request(),
        os.environ["GOOGLE_CLIENT_ID"]
    )

    email = google_user.get("email", "").strip().lower()
    if not email or google_user.get("email_verified") is not True:
        raise ValueError("Invalid Google identity")

    # Device widgets are trainee-only. Coach access remains web-only.
    if email == os.environ["COACH_EMAIL"].strip().lower():
        raise PermissionError("Device access is for trainees only")

    member = find_member_by_email(email)
    if not member:
        raise PermissionError("Account is not authorized")

    token = "ecpcd_" + secrets.token_urlsafe(32)
    record = {
        "role": "trainee",
        "email": email,
        "member_id": member["member_id"],
        "team_id": member["team_id"],
        "created_at": int(time.time())
    }

    redis_command([
        "SET",
        _device_token_key(token),
        json.dumps(record),
        "EX",
        DEVICE_TOKEN_TTL
    ])
    return token, member


def get_device_user(handler):
    header = handler.headers.get("Authorization", "")
    scheme, separator, token = header.partition(" ")

    if not separator or scheme.lower() != "bearer":
        return None

    token = token.strip()
    if not token.startswith("ecpcd_") or len(token) < 40:
        return None

    raw = redis_command(["GET", _device_token_key(token)])
    if not isinstance(raw, str):
        return None

    try:
        record = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None

    if not isinstance(record, dict) or record.get("role") != "trainee":
        return None

    email = record.get("email", "").strip().lower()
    if not email:
        return None

    # Re-check current Notion membership and team on every use. This makes
    # removal or reassignment in Members revoke access even before token expiry.
    member = find_member_by_email(email)
    if not member:
        return None
    if (
        member["member_id"] != record.get("member_id")
        or member["team_id"] != record.get("team_id")
    ):
        return None

    return {"role": "trainee", **member}


def revoke_device_token(handler):
    header = handler.headers.get("Authorization", "")
    scheme, separator, token = header.partition(" ")
    if not separator or scheme.lower() != "bearer":
        return False

    token = token.strip()
    if not token.startswith("ecpcd_") or len(token) < 40:
        return False

    redis_command(["DEL", _device_token_key(token)])
    return True
