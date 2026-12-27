
import logging
import hashlib
import hmac
import re
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo
import os
import json
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit

import requests

from api._lib.auth import get_current_user, redis_command
from automation import fetch_codeforces_activity, get_number, get_text, update_member_activity


NOTION_VERSION = "2022-06-28"
NOTION_API = "https://api.notion.com/v1"

logger = logging.getLogger(__name__)


def notion_headers():
    return {
        "Authorization": f"Bearer {os.environ['NOTION_TOKEN']}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json"
    }


def query_database(database_id, filters=None):
    """Read every page from a Notion database."""

    url = f"{NOTION_API}/databases/{database_id}/query"
    results = []
    cursor = None

    while True:
        payload = {"page_size": 100}

        if filters:
            payload["filter"] = filters

        if cursor:
            payload["start_cursor"] = cursor

        response = requests.post(
            url,
            headers=notion_headers(),
            json=payload,
            timeout=20
        )

        if not response.ok:
            logger.error(
                "NOTION_QUERY_FAILED status=%s",
                response.status_code
            )
            response.raise_for_status()

        data = response.json()
        results.extend(data.get("results", []))

        if not data.get("has_more"):
            break

        cursor = data.get("next_cursor")
        if not cursor:
            break

    return results


def text_property(properties, *names):
    for name in names:
        prop = properties.get(name, {})

        items = (
            prop.get("title")
            or prop.get("rich_text")
            or []
        )

        value = "".join(
            item.get("plain_text", "")
            for item in items
        )

        if value:
            return value

    return ""


def relation_ids(properties, name):
    return [
        item["id"]
        for item in properties.get(name, {}).get("relation", [])
        if item.get("id")
    ]


def rollup_values(properties, name):
    prop = properties.get(name, {})
    rollup = prop.get("rollup", {})

    rollup_type = rollup.get("type")

    if not rollup_type:
        return []

    if rollup_type != "array":
        value = rollup.get(rollup_type)

        if isinstance(value, dict):
            result = (
                value.get("url")
                or value.get("name")
                or value.get("plain_text")
            )
            return [result] if result else []

        if isinstance(value, str) and value:
            return [value]

        return []

    values = []

    for item in rollup.get("array", []):
        item_type = item.get("type")
        value = item.get(item_type)

        if isinstance(value, str):
            if value:
                values.append(value)

        elif isinstance(value, dict):
            result = (
                value.get("url")
                or value.get("name")
                or value.get("plain_text")
            )
            if result:
                values.append(result)

        elif isinstance(value, list):
            for entry in value:
                if not isinstance(entry, dict):
                    continue

                result = (
                    entry.get("plain_text")
                    or entry.get("name")
                    or entry.get("url")
                )
                if result:
                    values.append(result)

    return values


def select_property(properties, *names):
    for name in names:
        value = properties.get(name, {}).get("select")

        if value and value.get("name"):
            return value["name"]

    return None


def member_record(page, include_private=False):
    props = page.get("properties", {})
    teams = relation_ids(props, "Team")

    record = {
        "id": page["id"],
        "name": text_property(props, "Name"),
        "handle": text_property(props, "Handle"),
        "codeforces": text_property(
            props,
            "Codeforces",
            "Codeforces Handle"
        ),
        "academic_year": text_property(props, "Academic Year"),
        "cf_profile_url": (
            props.get("CF Profile URL", {}).get("url")
        ),
        "other_links": text_property(props, "Other Links"),
        "solved_today": (
            props.get("Solved Today?", {}).get("checkbox", False)
        ),
        "streak": (
            props.get("Streak", {}).get("number") or 0
        ),
        "team_id": teams[0] if len(teams) == 1 else None,
        "tasks": []
    }

    if include_private:
        record["whatsapp"] = (
            props.get("WhatsApp", {}).get("phone_number")
        )

    return record


def team_record(page):
    props = page.get("properties", {})

    return {
        "id": page["id"],
        "name": text_property(
            props,
            "Team Name",
            "Name"
        ),
        "plan": select_property(props, "Plan"),
        "member_ids": relation_ids(props, "Members")
    }


def task_record(page):
    props = page.get("properties", {})

    priority = props.get("Priority", {}).get("select") or {}
    deadline = props.get("Deadline", {}).get("date") or {}

    return {
        "id": page["id"],
        "name": text_property(
            props,
            "Name",
            "Task Name"
        ),
        "category": rollup_values(props, "Category"),
        "priority": priority.get("name"),
        "deadline": deadline.get("start"),
        "check": props.get("Check", {}).get("checkbox", False),
        "urls": (
        [props.get("Custom URL", {}).get("url")]
        if props.get("Custom URL", {}).get("url")
        else rollup_values(props, "URL")
        ),
        "member_ids": relation_ids(props, "Member"),
        "team_ids": relation_ids(props, "Team")
    }


def json_response(handler, status, data):
    body = json.dumps(
        data,
        ensure_ascii=False
    ).encode("utf-8")

    handler.send_response(status)
    handler.send_header(
        "Content-Type",
        "application/json; charset=utf-8"
    )
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def fetch_member_page(member_id):
    response = requests.get(
        f"{NOTION_API}/pages/{member_id}",
        headers=notion_headers(),
        timeout=15,
    )
    response.raise_for_status()
    page = response.json()
    if page.get("object") != "page" or page.get("id") != member_id:
        raise ValueError("Invalid member page")

    parent = page.get("parent") or {}
    configured_members_db_id = os.environ.get("MEMBERS_DB_ID", "")
    parent_database_id = parent.get("database_id", "")
    normalized_parent_database_id = str(parent_database_id).replace("-", "").lower()
    normalized_configured_database_id = str(configured_members_db_id).replace("-", "").lower()
    parent_database_matches = (
        bool(normalized_parent_database_id)
        and normalized_parent_database_id == normalized_configured_database_id
    )

    # Log only structural metadata; never log page IDs or environment values.
    logger.warning(
        "MEMBER_PAGE_PARENT_CHECK type=%s database_id_present=%s "
        "configured_database_id_present=%s normalized_database_match=%s "
        "data_source_id_present=%s",
        parent.get("type", "missing"),
        bool(parent_database_id),
        bool(configured_members_db_id),
        parent_database_matches,
        bool(parent.get("data_source_id")),
    )

    if (
        parent.get("type") != "database_id"
        or not parent_database_matches
    ):
        raise ValueError("Requested page is not a member record")

    return page


def activity_refresh_key(prefix, member_id):
    digest = hashlib.sha256(member_id.encode("utf-8")).hexdigest()
    return f"activity-refresh:{prefix}:{digest}"



DIGEST_INDEX_PREFIX = "coach-digests:index:"
DIGEST_ITEM_PREFIX = "coach-digests:item:"


def digest_item_key(digest_id):
    return DIGEST_ITEM_PREFIX + hashlib.sha256(digest_id.encode("utf-8")).hexdigest()


def digest_index_key(date_iso):
    return DIGEST_INDEX_PREFIX + date_iso


DIGEST_LOCK_TTL_SECONDS = 60
DIGEST_STORE_SCRIPT = (
    "local created = redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2], 'NX'); "
    "if created then "
    "redis.call('SADD', KEYS[2], ARGV[3]); "
    "redis.call('EXPIRE', KEYS[2], ARGV[2]); "
    "return 1; "
    "end; "
    "return 0"
)
DIGEST_RELEASE_LOCK_SCRIPT = (
    "if redis.call('GET', KEYS[1]) == ARGV[1] then "
    "return redis.call('DEL', KEYS[1]); "
    "end; "
    "return 0"
)


def store_digest_if_absent(item_key, index_key, record_json, ttl, digest_id):
    """Atomically store a new digest and add it to the daily index."""
    result = redis_command([
        "EVAL", DIGEST_STORE_SCRIPT, "2",
        item_key, index_key, record_json, str(ttl), digest_id,
    ])
    return result == 1 or result == "1"


def acquire_digest_lock(lock_key):
    """Acquire a per-digest lock with an unguessable ownership token."""
    token = secrets.token_urlsafe(32)
    result = redis_command([
        "SET", lock_key, token, "NX", "EX", DIGEST_LOCK_TTL_SECONDS,
    ])
    return token if result == "OK" else None


def release_digest_lock(lock_key, token):
    """Delete the lock only if this request still owns it."""
    return redis_command([
        "EVAL", DIGEST_RELEASE_LOCK_SCRIPT, "1", lock_key, token,
    ])


def cairo_seconds_until_expiry():
    now = datetime.now(ZoneInfo("Africa/Cairo"))
    tomorrow = (now.date()).fromordinal(now.date().toordinal() + 1)
    end = datetime.combine(tomorrow, datetime.min.time(), tzinfo=ZoneInfo("Africa/Cairo"))
    return max(60, int((end - now).total_seconds()))


def read_json_body(handler, max_length=65536):
    length = int(handler.headers.get("Content-Length", "0"))
    if length <= 0 or length > max_length:
        raise ValueError("Invalid request body")
    payload = json.loads(handler.rfile.read(length))
    if not isinstance(payload, dict):
        raise ValueError("Invalid JSON object")
    return payload


def telegram_send(chat_id, message):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Telegram is not configured")
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": str(chat_id), "text": str(message)[:3900],
              "disable_web_page_preview": True},
        timeout=15,
    )
    response.raise_for_status()
    result = response.json()
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise RuntimeError("Telegram rejected the message")
    return result.get("result", {}).get("message_id")


NUDGE_TTL_SECONDS = 14 * 24 * 60 * 60
NUDGE_COOLDOWN_SECONDS = 30 * 60
NUDGE_DAILY_LIMIT = 5
NUDGE_INDEX_PREFIX = "team-nudges:unread:"
NUDGE_ITEM_PREFIX = "team-nudges:item:"
NUDGE_STORE_SCRIPT = (
    "if redis.call('EXISTS', KEYS[1]) == 1 then return 0 end; "
    "local count = redis.call('INCR', KEYS[2]); "
    "if count == 1 then redis.call('EXPIRE', KEYS[2], ARGV[2]); end; "
    "if count > tonumber(ARGV[3]) then redis.call('DECR', KEYS[2]); return -1 end; "
    "redis.call('SET', KEYS[1], '1', 'EX', ARGV[1]); "
    "redis.call('SET', KEYS[3], ARGV[4], 'EX', ARGV[5]); "
    "redis.call('SADD', KEYS[4], ARGV[6]); "
    "redis.call('EXPIRE', KEYS[4], ARGV[5]); "
    "return 1"
)

def nudge_hash(value):
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()

def nudge_index_key(member_id):
    return NUDGE_INDEX_PREFIX + nudge_hash(member_id)

def nudge_item_key(notification_id):
    return NUDGE_ITEM_PREFIX + nudge_hash(notification_id)

def nudge_cooldown_key(sender_id, target_id):
    return "team-nudges:cooldown:" + nudge_hash(str(sender_id) + ":" + str(target_id))

def nudge_daily_key(sender_id, date_iso):
    return "team-nudges:daily:" + nudge_hash(sender_id) + ":" + date_iso

class handler(BaseHTTPRequestHandler):

    def _telegram_health(self):
        try:
            user = get_current_user(self)
            if not user:
                return json_response(
                    self, 401,
                    {"ok": False, "error": "Authentication required"}
                )

            if user.get("role") != "coach":
                return json_response(
                    self, 403,
                    {"ok": False, "error": "Coach access required"}
                )

            token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
            chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
            if not token or not chat_id:
                return json_response(
                    self, 503,
                    {"ok": False, "error": "Telegram credentials are not configured"}
                )

            def telegram_get(method, params=None):
                response = requests.get(
                    f"https://api.telegram.org/bot{token}/{method}",
                    params=params,
                    timeout=10,
                )
                try:
                    payload = response.json()
                except ValueError:
                    payload = {}
                if (
                    not response.ok
                    or not isinstance(payload, dict)
                    or not payload.get("ok")
                ):
                    description = (
                        payload.get("description", "Telegram API request failed")
                        if isinstance(payload, dict)
                        else "Telegram API request failed"
                    )
                    raise RuntimeError(description)
                result = payload.get("result")
                if not isinstance(result, dict):
                    raise RuntimeError("Telegram returned an invalid response")
                return result

            bot = telegram_get("getMe")
            chat = telegram_get("getChat", {"chat_id": chat_id})
            return json_response(self, 200, {
                "ok": True,
                "telegram": {
                    "connected": True,
                    "bot_username": bot.get("username"),
                    "bot_name": bot.get("first_name"),
                    "chat_type": chat.get("type"),
                    "chat_title": chat.get("title") or chat.get("first_name"),
                }
            })

        except requests.RequestException:
            logger.warning("TELEGRAM_CONNECTION_CHECK_NETWORK_ERROR")
            return json_response(
                self, 502,
                {"ok": False, "error": "Could not reach Telegram"}
            )
        except RuntimeError as exc:
            # Never log or return the request URL; it contains the bot token.
            return json_response(
                self, 502,
                {
                    "ok": False,
                    "error": "Telegram rejected the connection check",
                    "details": str(exc)[:240],
                }
            )
        except Exception:
            logger.exception("TELEGRAM_CONNECTION_CHECK_ERROR")
            return json_response(
                self, 500,
                {"ok": False, "error": "Telegram connection check unavailable"}
            )

    def _ingest_coach_digests(self):
        expected = os.environ.get("DIGEST_INGEST_TOKEN", "").strip()
        supplied = self.headers.get("Authorization", "")
        if not expected or not hmac.compare_digest(supplied, "Bearer " + expected):
            return json_response(self, 401, {"error": "Invalid ingestion credentials"})
        try:
            payload = read_json_body(self, 65536)
            date_iso = str(payload.get("date", "")).strip()
            items = payload.get("items")
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_iso):
                return json_response(self, 400, {"error": "Invalid digest date"})
            today = datetime.now(ZoneInfo("Africa/Cairo")).date().isoformat()
            if date_iso != today:
                return json_response(self, 410, {"error": "Digest batch date has expired"})
            if not isinstance(items, list) or len(items) > 100:
                return json_response(self, 400, {"error": "Invalid digest items"})
            ttl = cairo_seconds_until_expiry()
            stored = 0
            index_key = digest_index_key(date_iso)
            for item in items:
                if not isinstance(item, dict):
                    continue
                digest_id = str(item.get("id", "")).strip()
                member_id = str(item.get("member_id", "")).strip()
                chat_id = str(item.get("chat_id", "")).strip()
                message = str(item.get("message", "")).strip()
                if not re.fullmatch(r"[a-f0-9]{64}", digest_id):
                    continue
                if (
                    not re.fullmatch(r"[0-9a-fA-F-]{36}", member_id)
                    or not re.fullmatch(r"-?\d{1,24}", chat_id)
                    or not message or len(message) > 3900
                ):
                    continue
                record = {
                    "id": digest_id, "date": date_iso, "member_id": member_id,
                    "member_name": str(item.get("member_name", ""))[:120],
                    "team_name": str(item.get("team_name", ""))[:120],
                    "chat_id": chat_id, "message": message,
                    "events": item.get("events", []) if isinstance(item.get("events"), list) else [],
                    "status": "pending", "created_at": datetime.now(ZoneInfo("Africa/Cairo")).isoformat()
                }
                key = digest_item_key(digest_id)
                created = store_digest_if_absent(
                    key, index_key,
                    json.dumps(record, ensure_ascii=False),
                    ttl, digest_id,
                )
                if created:
                    stored += 1
            pending_total = 0
            for digest_id in (redis_command(["SMEMBERS", index_key]) or []):
                raw = redis_command(["GET", digest_item_key(str(digest_id))])
                if not isinstance(raw, str):
                    continue
                try:
                    current = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if current.get("date") == date_iso and current.get("status") == "pending":
                    pending_total += 1
            return json_response(self, 200, {
                "ok": True, "stored": stored, "received": len(items),
                "pending_total": pending_total
            })
        except (ValueError, json.JSONDecodeError):
            return json_response(self, 400, {"error": "Invalid digest payload"})
        except Exception:
            logger.exception("COACH_DIGEST_INGEST_ERROR")
            return json_response(self, 500, {"error": "Could not store coach digests"})

    def _review_coach_digest(self, action):
        user = get_current_user(self)
        if not user:
            return json_response(self, 401, {"error": "Authentication required"})
        if user.get("role") != "coach":
            return json_response(self, 403, {"error": "Coach access required"})
        try:
            payload = read_json_body(self, 4096)
            digest_id = str(payload.get("digest_id", "")).strip()
            if not re.fullmatch(r"[a-f0-9]{64}", digest_id):
                return json_response(self, 400, {"error": "Invalid digest id"})
            key = digest_item_key(digest_id)
            lock_key = "coach-digests:lock:" + hashlib.sha256(digest_id.encode()).hexdigest()
            lock_token = acquire_digest_lock(lock_key)
            if lock_token is None:
                return json_response(self, 409, {"error": "Digest is already being processed"})
            try:
                raw = redis_command(["GET", key])
                if not isinstance(raw, str):
                    return json_response(self, 404, {"error": "Digest not found or expired"})
                item = json.loads(raw)
                today = datetime.now(ZoneInfo("Africa/Cairo")).date().isoformat()
                if item.get("date") != today:
                    return json_response(self, 410, {"error": "Digest has expired"})
                if item.get("status") != "pending":
                    return json_response(self, 409, {"error": "Digest is no longer pending"})
                if action == "skip":
                    item["status"] = "skipped"
                    item["reviewed_at"] = datetime.now(ZoneInfo("Africa/Cairo")).isoformat()
                    redis_command(["SET", key, json.dumps(item, ensure_ascii=False), "KEEPTTL"])
                    return json_response(self, 200, {"ok": True, "status": "skipped"})

                item["status"] = "sending"
                item["approved_at"] = datetime.now(ZoneInfo("Africa/Cairo")).isoformat()
                redis_command(["SET", key, json.dumps(item, ensure_ascii=False), "KEEPTTL"])
                try:
                    message_id = telegram_send(item.get("chat_id"), item.get("message", ""))
                except (requests.RequestException, ValueError):
                    # Telegram may have accepted the request before the network failed or response parsing failed.
                    item["status"] = "unknown"
                    redis_command(["SET", key, json.dumps(item, ensure_ascii=False), "KEEPTTL"])
                    return json_response(self, 502, {"error": "Telegram delivery result is uncertain; this digest will not be resent automatically"})
                except Exception:
                    item["status"] = "failed"
                    redis_command(["SET", key, json.dumps(item, ensure_ascii=False), "KEEPTTL"])
                    return json_response(self, 502, {"error": "Telegram rejected the message"})
                item["status"] = "sent"
                item["telegram_message_id"] = message_id
                item["sent_at"] = datetime.now(ZoneInfo("Africa/Cairo")).isoformat()
                redis_command(["SET", key, json.dumps(item, ensure_ascii=False), "KEEPTTL"])
                return json_response(self, 200, {"ok": True, "status": "sent"})
            finally:
                try:
                    release_digest_lock(lock_key, lock_token)
                except Exception:
                    # A failed unlock must not mask a completed Telegram result.
                    # The lock has a short TTL and can safely expire on its own.
                    logger.warning("COACH_DIGEST_LOCK_RELEASE_FAILED")
        except (ValueError, json.JSONDecodeError):
            return json_response(self, 400, {"error": "Invalid review request"})
        except Exception:
            logger.exception("COACH_DIGEST_REVIEW_ERROR")
            return json_response(self, 500, {"error": "Could not process coach digest"})

    def _send_team_nudge(self):
        user = get_current_user(self)
        if not user:
            return json_response(self, 401, {"ok": False, "error": "Authentication required"})

        role = user.get("role")
        if role not in ("trainee", "coach"):
            return json_response(self, 403, {"ok": False, "error": "Access denied"})

        try:
            payload = read_json_body(self, 4096)
            target_id = str(payload.get("target_member_id", "")).strip()
            pattern = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
            if not re.fullmatch(pattern, target_id):
                return json_response(self, 400, {"ok": False, "error": "Invalid teammate"})

            target = member_record(fetch_member_page(target_id))
            team_id = target.get("team_id")
            if not team_id:
                return json_response(self, 403, {"ok": False, "error": "Member team is not uniquely defined"})

            if role == "trainee":
                sender_id = str(user.get("member_id", "")).strip()
                if not re.fullmatch(pattern, sender_id):
                    return json_response(self, 403, {"ok": False, "error": "Trainee profile is incomplete"})
                if sender_id == target_id:
                    return json_response(self, 400, {"ok": False, "error": "You cannot nudge yourself"})
                sender = member_record(fetch_member_page(sender_id))
                if sender.get("team_id") != team_id or team_id != user.get("team_id"):
                    return json_response(self, 403, {"ok": False, "error": "You can nudge teammates only"})
                sender_key = sender_id
                sender_name = (sender.get("name") or "زميلك")[:120]
                from_member_id = sender_id
            else:
                # Coach identity comes from the authenticated server-side session.
                coach_email = str(user.get("email", "")).strip().lower()
                if not coach_email:
                    return json_response(self, 403, {"ok": False, "error": "Coach profile is incomplete"})
                sender_key = "coach:" + coach_email
                sender_name = (str(user.get("name") or "").strip() or "المدرب")[:120]
                from_member_id = None

            now = datetime.now(ZoneInfo("Africa/Cairo"))
            notification_id = secrets.token_hex(16)
            record = {
                "id": notification_id, "type": "nudge", "to_member_id": target_id,
                "from_member_id": from_member_id, "from_name": sender_name,
                "from_role": role, "team_id": team_id,
                "message": "يلا شد حيلك 💪", "created_at": now.isoformat(),
            }
            result = redis_command([
                "EVAL", NUDGE_STORE_SCRIPT, "4",
                nudge_cooldown_key(sender_key, target_id),
                nudge_daily_key(sender_key, now.date().isoformat()),
                nudge_item_key(notification_id), nudge_index_key(target_id),
                str(NUDGE_COOLDOWN_SECONDS), "86400", str(NUDGE_DAILY_LIMIT),
                json.dumps(record, ensure_ascii=False), str(NUDGE_TTL_SECONDS), notification_id,
            ])
            if result in (0, "0"):
                return json_response(self, 429, {"ok": False, "error": "تقدر تنكز الشخص نفسه مرة كل 30 دقيقة."})
            if result in (-1, "-1"):
                return json_response(self, 429, {"ok": False, "error": "وصلت للحد اليومي: 5 نكزات. خلي التشجيع في وقته."})
            if result not in (1, "1"):
                raise RuntimeError("Unexpected nudge storage result")
            return json_response(self, 200, {"ok": True, "notification_id": notification_id, "message": record["message"]})
        except requests.HTTPError:
            logger.warning("TEAM_NUDGE_MEMBER_LOOKUP_FAILED")
            return json_response(self, 502, {"ok": False, "error": "تعذر التحقق من بيانات أعضاء الفريق حالياً"})
        except (ValueError, json.JSONDecodeError):
            return json_response(self, 400, {"ok": False, "error": "Invalid nudge request"})
        except Exception:
            logger.exception("TEAM_NUDGE_SEND_ERROR")
            return json_response(self, 500, {"ok": False, "error": "تعذر إرسال النكز حالياً"})

    def _get_team_nudges(self):
        user = get_current_user(self)
        if not user:
            return json_response(self, 401, {"ok": False, "error": "Authentication required"})
        if user.get("role") != "trainee" or not user.get("member_id"):
            return json_response(self, 403, {"ok": False, "error": "Trainee access required"})
        try:
            recipient_id = user["member_id"]
            index_key = nudge_index_key(recipient_id)
            notification_ids = redis_command(["SMEMBERS", index_key]) or []
            items, stale_ids = [], []
            for notification_id in notification_ids:
                raw = redis_command(["GET", nudge_item_key(str(notification_id))])
                if not isinstance(raw, str):
                    stale_ids.append(str(notification_id))
                    continue
                try:
                    item = json.loads(raw)
                except json.JSONDecodeError:
                    stale_ids.append(str(notification_id))
                    continue
                if item.get("to_member_id") == recipient_id and item.get("type") == "nudge":
                    items.append(item)
                else:
                    stale_ids.append(str(notification_id))
            if stale_ids:
                redis_command(["SREM", index_key, *stale_ids])
            items.sort(key=lambda item: item.get("created_at", ""), reverse=True)
            return json_response(self, 200, {"ok": True, "nudges": items[:20]})
        except Exception:
            logger.exception("TEAM_NUDGE_INBOX_ERROR")
            return json_response(self, 500, {"ok": False, "error": "تعذر تحميل الإشعارات حالياً"})

    def _mark_team_nudge_read(self):
        user = get_current_user(self)
        if not user:
            return json_response(self, 401, {"ok": False, "error": "Authentication required"})
        if user.get("role") != "trainee" or not user.get("member_id"):
            return json_response(self, 403, {"ok": False, "error": "Trainee access required"})
        try:
            payload = read_json_body(self, 4096)
            notification_id = str(payload.get("notification_id", "")).strip()
            if not re.fullmatch(r"[a-f0-9]{32}", notification_id):
                return json_response(self, 400, {"ok": False, "error": "Invalid notification"})
            item_key = nudge_item_key(notification_id)
            raw = redis_command(["GET", item_key])
            if not isinstance(raw, str):
                return json_response(self, 200, {"ok": True, "marked_read": False})
            item = json.loads(raw)
            if item.get("to_member_id") != user["member_id"]:
                return json_response(self, 404, {"ok": False, "error": "Notification not found"})
            removed = redis_command(["SREM", nudge_index_key(user["member_id"]), notification_id])
            redis_command(["DEL", item_key])
            return json_response(self, 200, {"ok": True, "marked_read": bool(removed)})
        except (ValueError, json.JSONDecodeError):
            return json_response(self, 400, {"ok": False, "error": "Invalid notification request"})
        except Exception:
            logger.exception("TEAM_NUDGE_READ_ERROR")
            return json_response(self, 500, {"ok": False, "error": "تعذر تحديث الإشعار حالياً"})
    def do_POST(self):
        query = parse_qs(urlsplit(self.path).query)
        if query.get("action") == ["nudge"]:
            return self._send_team_nudge()
        if query.get("action") == ["read_nudge"]:
            return self._mark_team_nudge_read()
        if query.get("action") == ["ingest_digests"]:
            return self._ingest_coach_digests()
        if query.get("action") in (["approve_digest"], ["skip_digest"]):
            return self._review_coach_digest(
                "approve" if query.get("action") == ["approve_digest"] else "skip"
            )
        try:
            user = get_current_user(self)
            if not user:
                return json_response(self, 401, {"error": "Authentication required"})

            if user.get("role") not in ("coach", "trainee"):
                return json_response(self, 403, {"error": "Access denied"})

            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 4096:
                return json_response(self, 400, {"error": "Invalid request body"})

            try:
                payload = json.loads(self.rfile.read(length))
            except (json.JSONDecodeError, UnicodeDecodeError):
                return json_response(self, 400, {"error": "Invalid JSON"})
            if not isinstance(payload, dict):
                return json_response(self, 400, {"error": "Invalid JSON object"})

            member_id = str(payload.get("member_id", "")).strip()
            if not re.fullmatch(
                r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
                member_id,
            ):
                return json_response(self, 400, {"error": "Invalid member id"})

            page = fetch_member_page(member_id)
            props = page.get("properties", {})
            teams = relation_ids(props, "Team")
            if len(teams) != 1:
                return json_response(self, 403, {"error": "Member team is not uniquely defined"})
            if user["role"] == "trainee" and teams[0] != user["team_id"]:
                return json_response(self, 403, {"error": "You can refresh members of your team only"})

            handle = get_text(props.get("Handle")) or get_text(props.get("Codeforces"))
            if not handle:
                return json_response(self, 422, {"error": "This member has no Codeforces handle"})

            cooldown_key = activity_refresh_key("cooldown", member_id)
            if redis_command(["GET", cooldown_key]):
                return json_response(self, 429, {"error": "This member was refreshed recently; please wait before trying again"})

            lock_key = activity_refresh_key("lock", member_id)
            if redis_command(["SET", lock_key, "1", "NX", "EX", 45]) is None:
                return json_response(self, 409, {"error": "This member is already being refreshed"})

            try:
                today_iso = datetime.now(ZoneInfo("Africa/Cairo")).date().isoformat()
                solved_today, streak = fetch_codeforces_activity(handle, today_iso)
                if solved_today is None or streak is None:
                    return json_response(self, 502, {"error": "Codeforces activity is temporarily unavailable; saved values were not changed"})

                previous_solved = bool(props.get("Solved Today?", {}).get("checkbox", False))
                previous_streak = get_number(props.get("Streak"))
                updated = update_member_activity(
                    member_id, solved_today, streak, previous_solved, previous_streak
                )
                if not updated:
                    return json_response(self, 502, {"error": "Could not save activity to Notion"})

                redis_command(["SET", cooldown_key, "1", "EX", 60])
                return json_response(self, 200, {
                    "ok": True,
                    "member_id": member_id,
                    "solved_today": solved_today,
                    "streak": streak,
                    "changed": solved_today != previous_solved or streak != previous_streak,
                })
            finally:
                redis_command(["DEL", lock_key])

        except requests.HTTPError as error:
            status = error.response.status_code if error.response is not None else 502
            logger.warning("ACTIVITY_REFRESH_UPSTREAM_HTTP_ERROR status=%s", status)
            return json_response(self, 502, {"error": "Could not retrieve member activity"})
        except (requests.RequestException, KeyError, ValueError, RuntimeError):
            logger.exception("ACTIVITY_REFRESH_ERROR")
            return json_response(self, 500, {"error": "Activity refresh service unavailable"})
        except Exception:
            logger.exception("ACTIVITY_REFRESH_UNEXPECTED_ERROR")
            return json_response(self, 500, {"error": "Activity refresh service unavailable"})

    def _coach_digests(self):
        try:
            user = get_current_user(self)
            if not user:
                return json_response(self, 401, {"error": "Authentication required"})
            if user.get("role") != "coach":
                return json_response(self, 403, {"error": "Coach access required"})
            today = datetime.now(ZoneInfo("Africa/Cairo")).date().isoformat()
            ids = redis_command(["SMEMBERS", digest_index_key(today)]) or []
            items = []
            for digest_id in ids:
                raw = redis_command(["GET", digest_item_key(str(digest_id))])
                if not isinstance(raw, str):
                    continue
                try:
                    item = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if item.get("date") == today and item.get("status") in ("pending", "sending", "sent", "skipped", "failed", "unknown"):
                    item.pop("chat_id", None)
                    items.append(item)
            items.sort(key=lambda item: (item.get("team_name", ""), item.get("member_name", "")))
            return json_response(self, 200, {"ok": True, "date": today, "items": items})
        except Exception:
            logger.exception("COACH_DIGEST_LIST_ERROR")
            return json_response(self, 500, {"error": "Could not load coach digests"})

    def do_GET(self):
        query = parse_qs(urlsplit(self.path).query)
        if query.get("action") == ["telegram_health"]:
            return self._telegram_health()
        if query.get("action") == ["coach_digests"]:
            return self._coach_digests()
        if query.get("action") == ["nudges"]:
            return self._get_team_nudges()

        try:
            user = get_current_user(self)

            if not user:
                return json_response(
                    self,
                    401,
                    {"error": "Authentication required"}
                )

            is_coach = user["role"] == "coach"

            # 1. Fetch teams.
            team_pages = query_database(
                os.environ["TEAMS_DB_ID"]
            )

            teams = [
                team_record(page)
                for page in team_pages
            ]

            team_map = {
                team["id"]: team
                for team in teams
            }

            if is_coach:
                visible_team_ids = set(team_map.keys())
            else:
                visible_team_ids = {user["team_id"]}

            # 2. Fetch members.
            if is_coach:
                member_pages = query_database(
                    os.environ["MEMBERS_DB_ID"]
                )
            else:
                member_pages = query_database(
                    os.environ["MEMBERS_DB_ID"],
                    {
                        "property": "Team",
                        "relation": {
                            "contains": user["team_id"]
                        }
                    }
                )

            members = [
                member_record(
                    page,
                    include_private=is_coach
                )
                for page in member_pages
            ]

            # 3. Enrich members with team information.
            for member in members:
                team = team_map.get(member["team_id"])

                member["team_name"] = (
                    team["name"] if team else None
                )
                member["plan"] = (
                    team["plan"] if team else None
                )

            member_ids = {
                member["id"]
                for member in members
            }

            if (
                not is_coach
                and user["member_id"] not in member_ids
            ):
                return json_response(
                    self,
                    403,
                    {"error": "Team access denied"}
                )

            # 4. Fetch tasks.
            if is_coach:
                task_filter = None
            else:
                task_conditions = [
                    {
                        "property": "Team",
                        "relation": {
                            "contains": user["team_id"]
                        }
                    }
                ]

                task_conditions.extend(
                    {
                        "property": "Member",
                        "relation": {
                            "contains": member_id
                        }
                    }
                    for member_id in member_ids
                )

                task_filter = {
                    "or": task_conditions
                }

            task_pages = query_database(
                os.environ["TASKS_DB_ID"],
                task_filter
            )

            member_map = {
                member["id"]: member
                for member in members
            }

            team_tasks = []

            # 5. Attach individual and shared tasks.
            for page in task_pages:
                task = task_record(page)

                task_member_ids = task["member_ids"]
                task_team_ids = task["team_ids"]

                # Shared team task:
                # exactly one team, no member.
                if (
                    len(task_team_ids) == 1
                    and not task_member_ids
                ):
                    team_id = task_team_ids[0]

                    if team_id not in visible_team_ids:
                        continue

                    team = team_map.get(team_id)

                    task.pop("member_ids")
                    task.pop("team_ids")

                    task["team_id"] = team_id
                    task["team_name"] = (
                        team["name"] if team else None
                    )
                    task["plan"] = (
                        team["plan"] if team else None
                    )

                    team_tasks.append(task)
                    continue

                # Individual task:
                # exactly one member, no team.
                if (
                    len(task_member_ids) == 1
                    and not task_team_ids
                    and task_member_ids[0] in member_map
                ):
                    task.pop("member_ids")
                    task.pop("team_ids")

                    member_map[
                        task_member_ids[0]
                    ]["tasks"].append(task)

            # 6. Remove internal fields.
            for team in teams:
                team.pop("member_ids", None)

            visible_teams = [
                team
                for team in teams
                if team["id"] in visible_team_ids
            ]

            return json_response(
                self,
                200,
                {
                    "ok": True,
                    "role": user["role"],
                    "current_member_id": user.get("member_id") if not is_coach else None,
                    "teams": visible_teams,
                    "members": members,
                    "team_tasks": team_tasks
                }
            )

        except Exception:
            logger.exception("TEAM_DATA_API_ERROR")

            return json_response(
                self,
                500,
                {"error": "Team data service unavailable"}
            )
