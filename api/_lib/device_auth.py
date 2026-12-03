import hashlib
import hmac
import json
import os
import secrets
import time

from google.auth.transport.requests import Request
from google.oauth2 import id_token

from api._lib.auth import find_member_by_email, redis_command
from api._lib.coach_access import get_coach_team_ids

DEVICE_TOKEN_TTL = 30 * 24 * 60 * 60


class InvalidGoogleCredential(Exception):
    """The supplied Google ID token is invalid or expired."""


def _device_token_key(token):
    secret = os.environ["SESSION_SECRET"].encode("utf-8")
    if len(secret) < 32:
        raise RuntimeError("SESSION_SECRET is too short")

    digest = hmac.new(
        secret,
        token.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()
    return f"device:{digest}"


def issue_device_token(credential):
    try:
        google_user = id_token.verify_oauth2_token(
            credential,
            Request(),
            os.environ["GOOGLE_CLIENT_ID"]
        )
    except ValueError as exc:
        raise InvalidGoogleCredential() from exc

    email_value = google_user.get("email")
    if not isinstance(email_value, str):
        raise InvalidGoogleCredential()

    email = email_value.strip().lower()
    if not email or google_user.get("email_verified") is not True:
        raise InvalidGoogleCredential()

    # Coach devices are authorized only by explicit team assignments.
    coach_team_assignments = get_coach_team_ids(email)
    if coach_team_assignments:
        user = {
            "role": "coach",
            "email": email,
            "name": (google_user.get("name") or "").strip(),
            "team_assignments": coach_team_assignments
        }
    else:
        member = find_member_by_email(email)
        if not member:
            raise PermissionError("Account is not authorized")

        user = {
            "role": "trainee",
            "email": email,
            "member_id": member["member_id"],
            "team_id": member["team_id"],
            "name": member.get("name") or "متدرب",
            "handle": member.get("handle") or ""
        }

    token = "ecpcd_" + secrets.token_urlsafe(32)
    record = {
        **user,
        "created_at": int(time.time())
    }

    redis_command([
        "SET",
        _device_token_key(token),
        json.dumps(record),
        "EX",
        DEVICE_TOKEN_TTL
    ])
    return token, user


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

    if not isinstance(record, dict):
        return None

    email_value = record.get("email")
    if not isinstance(email_value, str) or not email_value.strip():
        return None
    email = email_value.strip().lower()

    if record.get("role") == "coach":
        current_team_assignments = get_coach_team_ids(email)
        token_team_assignments = record.get("team_assignments")
        if (
            not current_team_assignments
            or not isinstance(token_team_assignments, list)
            or set(token_team_assignments) != set(current_team_assignments)
        ):
            return None

        return {
            "role": "coach",
            "email": email,
            "name": record.get("name") or "Coach",
            "team_assignments": current_team_assignments
        }

    if record.get("role") != "trainee":
        return None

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
