import json
import logging
import os
import uuid
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from zoneinfo import ZoneInfo

import requests

from api._lib.auth import get_current_user


NOTION_API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
ALLOWED_ORIGIN = "https://ecpc-2027-system.vercel.app"
MAX_BODY_SIZE = 8000
CAIRO_TZ = ZoneInfo("Africa/Cairo")
logger = logging.getLogger(__name__)


def send_json(handler, status, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def notion_headers():
    return {
        "Authorization": f"Bearer {os.environ['NOTION_TOKEN']}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }


def database_schema():
    response = requests.get(
        f"{NOTION_API}/databases/{os.environ['EXCUSES_DB_ID']}",
        headers=notion_headers(),
        timeout=15,
    )
    response.raise_for_status()
    properties = response.json().get("properties", {})

    title_names = [
        name for name, prop in properties.items()
        if prop.get("type") == "title"
    ]
    date_prop = properties.get("Date", {})
    member_prop = properties.get("Member", {})

    if len(title_names) != 1 or date_prop.get("type") != "date":
        raise RuntimeError("Daily Excuses database title/date schema mismatch")
    if member_prop.get("type") != "relation":
        raise RuntimeError("Daily Excuses Member relation is missing")

    related_db = member_prop.get("relation", {}).get("database_id")
    if related_db:
        expected = str(uuid.UUID(os.environ["MEMBERS_DB_ID"]))
        if str(uuid.UUID(related_db)) != expected:
            raise RuntimeError("Daily Excuses Member relation targets the wrong database")

    return title_names[0]


def notion_query(database_id, payload):
    results = []
    body = dict(payload)
    while True:
        body["page_size"] = 100
        response = requests.post(
            f"{NOTION_API}/databases/{database_id}/query",
            headers=notion_headers(),
            json=body,
            timeout=20,
        )
        response.raise_for_status()
        data = response.json()
        results.extend(data.get("results", []))
        if not data.get("has_more") or not data.get("next_cursor"):
            break
        body["start_cursor"] = data["next_cursor"]
    return results


def read_json_body(handler):
    if "application/json" not in handler.headers.get("Content-Type", "").lower():
        raise ValueError("Content-Type must be application/json")
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except (TypeError, ValueError):
        raise ValueError("Invalid Content-Length")
    if length < 1 or length > MAX_BODY_SIZE:
        raise ValueError("Invalid request size")
    try:
        body = json.loads(handler.rfile.read(length).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Invalid JSON body")
    if not isinstance(body, dict) or set(body) != {"reason"}:
        raise ValueError("Request must contain reason only")
    reason = body["reason"]
    if not isinstance(reason, str):
        raise ValueError("Excuse reason is required")
    reason = reason.strip()
    if not reason or len(reason) > 500:
        raise ValueError("Excuse reason must be between 1 and 500 characters")
    return reason

def ensure_member_exists(member_id):
    response = requests.get(
        f"{NOTION_API}/pages/{member_id}",
        headers=notion_headers(),
        timeout=15,
    )
    if response.status_code == 404:
        return False
    response.raise_for_status()

    page = response.json()
    parent = page.get("parent", {})
    expected_db = str(uuid.UUID(os.environ["MEMBERS_DB_ID"]))
    actual_db = parent.get("database_id")
    return (
        parent.get("type") == "database_id"
        and actual_db
        and str(uuid.UUID(actual_db)) == expected_db
    )


def get_title_value(prop):
    items = prop.get("title", [])
    return "".join(item.get("plain_text", "") for item in items).strip()


class handler(BaseHTTPRequestHandler):
    def _require_coach(self):
        user = get_current_user(self)
        if not user:
            send_json(self, 401, {"ok": False, "error": "Authentication required"})
            return False
        if user.get("role") != "coach":
            send_json(self, 403, {"ok": False, "error": "Coach access required"})
            return False
        return True

    def do_GET(self):
        try:
            user = get_current_user(self)
            if not user:
                return send_json(self, 401, {"ok": False, "error": "Authentication required"})
            if user.get("role") != "coach":
                return send_json(self, 403, {"ok": False, "error": "Coach access required"})

            query = parse_qs(urlparse(self.path).query)
            try:
                days = int(query.get("days", ["7"])[0])
            except (TypeError, ValueError):
                return send_json(self, 400, {"ok": False, "error": "Invalid days filter"})
            if days not in (7, 14, 30, 90):
                return send_json(self, 400, {"ok": False, "error": "Days must be 7, 14, 30, or 90"})

            member_id = query.get("member_id", [None])[0]
            if member_id:
                try:
                    member_id = str(uuid.UUID(member_id))
                except (ValueError, TypeError, AttributeError):
                    return send_json(self, 400, {"ok": False, "error": "Invalid member filter"})

            end_date = datetime.now(CAIRO_TZ).date()
            start_date = date.fromordinal(end_date.toordinal() - days + 1)
            title_name = database_schema()
            filters = [
                {"property": "Date", "date": {"on_or_after": start_date.isoformat()}},
                {"property": "Date", "date": {"on_or_before": end_date.isoformat()}},
            ]
            if member_id:
                filters.append({"property": "Member", "relation": {"contains": member_id}})

            pages = notion_query(
                os.environ["EXCUSES_DB_ID"],
                {"filter": {"and": filters}, "page_size": 100},
            )
            excuses = []
            for page in pages:
                props = page.get("properties", {})
                relation = props.get("Member", {}).get("relation", [])
                if not relation:
                    continue
                excuses.append({
                    "id": page.get("id"),
                    "member_id": relation[0].get("id"),
                    "reason": get_title_value(props.get(title_name, {})) or "عذر مسجل",
                    "date": (props.get("Date", {}).get("date") or {}).get("start"),
                })
            excuses.sort(key=lambda item: (item.get("date") or "", item.get("member_id") or ""), reverse=True)
            send_json(self, 200, {
                "ok": True,
                "from": start_date.isoformat(),
                "to": end_date.isoformat(),
                "days": days,
                "member_id": member_id,
                "excuses": excuses,
            })
        except requests.RequestException:
            logger.exception("EXCUSES_QUERY_FAILED")
            send_json(self, 502, {"ok": False, "error": "Excuses service unavailable"})
        except Exception:
            logger.exception("EXCUSES_READ_FAILED")
            send_json(self, 500, {"ok": False, "error": "Excuses service unavailable"})

    def do_POST(self):
        try:
            if self.headers.get("Origin") != ALLOWED_ORIGIN:
                return send_json(self, 403, {"ok": False, "error": "Origin not allowed"})
            user = get_current_user(self)
            if not user:
                return send_json(self, 401, {"ok": False, "error": "Authentication required"})
            if user.get("role") != "trainee" or not user.get("member_id"):
                return send_json(self, 403, {"ok": False, "error": "Trainee access required"})

            reason = read_json_body(self)
            member_id = str(uuid.UUID(user["member_id"]))
            excuse_date = datetime.now(CAIRO_TZ).date().isoformat()
            title_name = database_schema()

            existing = notion_query(
                os.environ["EXCUSES_DB_ID"],
                {"filter": {"and": [
                    {"property": "Date", "date": {"equals": excuse_date}},
                    {"property": "Member", "relation": {"contains": member_id}},
                ]}, "page_size": 1},
            )
            if existing:
                return send_json(self, 409, {"ok": False, "error": "تم تسجيل عذر لهذا اليوم بالفعل."})

            response = requests.post(
                f"{NOTION_API}/pages",
                headers=notion_headers(),
                json={
                    "parent": {"database_id": os.environ["EXCUSES_DB_ID"]},
                    "properties": {
                        title_name: {"title": [{"text": {"content": reason}}]},
                        "Date": {"date": {"start": excuse_date}},
                        "Member": {"relation": [{"id": member_id}]},
                    },
                },
                timeout=20,
            )
            if not response.ok:
                logger.error("NOTION_EXCUSE_CREATE_FAILED status=%s", response.status_code)
                response.raise_for_status()
            page = response.json()
            send_json(self, 201, {"ok": True, "excuse_id": page.get("id"), "date": excuse_date})
        except ValueError as error:
            send_json(self, 400, {"ok": False, "error": str(error)})
        except requests.RequestException:
            logger.exception("EXCUSES_CREATE_REQUEST_FAILED")
            send_json(self, 502, {"ok": False, "error": "Excuses service could not complete the request"})
        except Exception:
            logger.exception("EXCUSES_CREATE_FAILED")
            send_json(self, 500, {"ok": False, "error": "Excuses service unavailable"})

    def do_PUT(self):
        send_json(self, 405, {"ok": False, "error": "Method not allowed"})

    def do_DELETE(self):
        send_json(self, 405, {"ok": False, "error": "Method not allowed"})
