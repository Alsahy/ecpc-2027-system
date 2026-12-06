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
DEVICE_PAIRING_TTL = 180


class InvalidGoogleCredential(Exception):
    """The supplied Google ID token is invalid or expired."""


class InvalidDevicePairing(Exception):
    """The one-time desktop pairing code is invalid or expired."""


def _secret():
    secret = os.environ["SESSION_SECRET"].encode("utf-8")
    if len(secret) < 32:
        raise RuntimeError("SESSION_SECRET is too short")
    return secret


def _device_token_key(token):
    digest = hmac.new(
        _secret(), token.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return f"device:{digest}"


def _pairing_key(code):
    digest = hmac.new(
        _secret(), code.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return f"device-pair:{digest}"


def _is_primary_coach(email):
    coach_email = os.environ.get("COACH_EMAIL", "").strip().lower()
    return bool(coach_email and email == coach_email)


def _authorized_user(user):
    if not isinstance(user, dict):
        raise PermissionError("Account is not authorized")

    email_value = user.get("email")
    if not isinstance(email_value, str):
        raise PermissionError("Account is not authorized")

    email = email_value.strip().lower()
    if not email:
        raise PermissionError("Account is not authorized")

    if _is_primary_coach(email):
        if user.get("role") not in (None, "coach"):
            raise PermissionError("Account role changed")
        return {
            "role": "coach",
            "email": email,
            "name": (user.get("name") or "").strip() or "Coach"
        }

    if user.get("role") not in (None, "trainee"):
        raise PermissionError("Account role changed")

    member = find_member_by_email(email)
    if not member:
        raise PermissionError("Account is not authorized")

    if user.get("member_id") and user["member_id"] != member["member_id"]:
        raise PermissionError("Trainee profile changed")

    return {
        "role": "trainee",
        **member
    }


def _issue_token_for_user(user):
    authorized = _authorized_user(user)
    token = "ecpcd_" + secrets.token_urlsafe(32)
    record = {
        **authorized,
        "created_at": int(time.time())
    }

    redis_command([
        "SET",
        _device_token_key(token),
        json.dumps(record),
        "EX",
        DEVICE_TOKEN_TTL
    ])
    return token, authorized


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

    return _issue_token_for_user({
        "role": "coach" if _is_primary_coach(email) else "trainee",
        "email": email,
        "name": google_user.get("name") or ""
    })


def create_device_pairing(user):
    authorized = _authorized_user(user)
    code = "ecpcp_" + secrets.token_urlsafe(32)
    result = redis_command([
        "SET",
        _pairing_key(code),
        json.dumps(authorized),
        "EX",
        DEVICE_PAIRING_TTL,
        "NX"
    ])
    if result != "OK":
        raise RuntimeError("Unable to create desktop pairing")
    return code


def exchange_device_pairing(code):
    if (
        not isinstance(code, str)
        or not code.startswith("ecpcp_")
        or len(code) < 40
        or len(code) > 160
    ):
        raise InvalidDevicePairing()

    raw = redis_command(["GETDEL", _pairing_key(code)])
    if not isinstance(raw, str):
        raise InvalidDevicePairing()

    try:
        user = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise InvalidDevicePairing() from exc

    try:
        return _issue_token_for_user(user)
    except PermissionError as exc:
        raise InvalidDevicePairing() from exc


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

    role = record.get("role")
    if role == "coach":
        if not _is_primary_coach(email):
            return None
        return {
            "role": "coach",
            "email": email,
            "name": record.get("name") or "Coach"
        }

    if role != "trainee" or _is_primary_coach(email):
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
