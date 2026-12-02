import json
import logging
import os
import re
import uuid
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

import requests

from api._lib.auth import get_current_user


NOTION_API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
ALLOWED_ORIGIN = "https://ecpc-2027-system.vercel.app"
MAX_BODY_SIZE = 8000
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


def notion_request(method, endpoint, payload=None):
    response = requests.request(
        method,
        f"{NOTION_API}{endpoint}",
        headers=notion_headers(),
        json=payload,
        timeout=20,
    )
    if not response.ok:
        logger.error("NOTION_TEAM_LINKS_FAILED method=%s status=%s", method, response.status_code)
        response.raise_for_status()
    return response.json()


def title_text(prop):
    return "".join(item.get("plain_text", "") for item in prop.get("title", [])).strip()


def resolve_database():
    configured_id = os.getenv("TEAM_LINKS_DB_ID", "").strip()
    if configured_id:
        return str(uuid.UUID(configured_id))

    data = notion_request("POST", "/search", {
        "query": "Team Links",
        "filter": {"property": "object", "value": "database"},
        "page_size": 100,
    })
    matches = []
    for item in data.get("results", []):
        title = "".join(
            part.get("plain_text", "")
            for part in item.get("title", [])
        ).strip()
        if title.casefold() == "team links":
            matches.append(item.get("id"))

    if len(matches) != 1:
        raise RuntimeError("Team Links database was not uniquely found or is not shared with the integration")
    return str(uuid.UUID(matches[0]))


def database_schema():
    database_id = resolve_database()
    data = notion_request("GET", f"/databases/{database_id}")
    props = data.get("properties", {})

    title_names = [name for name, prop in props.items() if prop.get("type") == "title"]
    if len(title_names) != 1:
        raise RuntimeError("Team Links database must have exactly one title property")

    expected = {"URL": "url", "Team": "relation", "Added By": "rich_text"}
    for name, kind in expected.items():
        if props.get(name, {}).get("type") != kind:
            raise RuntimeError(f"Team Links schema mismatch: {name}")

    group_type = props.get("Group", {}).get("type")
    if group_type not in ("rich_text", "select"):
        raise RuntimeError("Team Links schema mismatch: Group")

    related_db = props["Team"].get("relation", {}).get("database_id")
    if related_db and str(uuid.UUID(related_db)) != str(uuid.UUID(os.environ["TEAMS_DB_ID"])):
        raise RuntimeError("Team Links Team relation targets the wrong database")

    return database_id, title_names[0], group_type


def read_body(handler):
    if "application/json" not in handler.headers.get("Content-Type", "").lower():
        raise ValueError("Content-Type must be application/json")
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except (ValueError, TypeError):
        raise ValueError("Invalid Content-Length")
    if length < 1 or length > MAX_BODY_SIZE:
        raise ValueError("Invalid request size")
    try:
        body = json.loads(handler.rfile.read(length).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Invalid JSON")
    if not isinstance(body, dict):
        raise ValueError("Invalid request body")
    return body


def validate_url(value):
    if not isinstance(value, str):
        raise ValueError("رابط غير صالح")
    value = value.strip()
    if len(value) > 2000:
        raise ValueError("الرابط طويل جدًا")
    from urllib.parse import urlparse as parse_url
    parsed = parse_url(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("استخدم رابط HTTP أو HTTPS صالح")
    return value


def validate_team_id(value):
    try:
        return str(uuid.UUID(str(value).strip()))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("فريق غير صالح")


def ensure_team(team_id):
    page = notion_request("GET", f"/pages/{team_id}")
    parent = page.get("parent", {})
    if parent.get("type") != "database_id":
        return False
    return str(uuid.UUID(parent.get("database_id", ""))) == str(uuid.UUID(os.environ["TEAMS_DB_ID"]))


def query_links(database_id, team_id):
    results = []
    cursor = None
    while True:
        payload = {
            "page_size": 100,
            "filter": {
                "property": "Team",
                "relation": {"contains": team_id},
            },
        }
        if cursor:
            payload["start_cursor"] = cursor
        data = notion_request("POST", f"/databases/{database_id}/query", payload)
        results.extend(data.get("results", []))
        if not data.get("has_more") or not data.get("next_cursor"):
            break
        cursor = data["next_cursor"]
    return results


def link_record(page, title_name, group_type):
    props = page.get("properties", {})
    group_prop = props.get("Group", {})
    if group_type == "select":
        group = (group_prop.get("select") or {}).get("name") or "عام"
    else:
        group = "".join(x.get("plain_text", "") for x in group_prop.get("rich_text", [])) or "عام"
    relation = props.get("Team", {}).get("relation", [])
    added_by = "".join(x.get("plain_text", "") for x in props.get("Added By", {}).get("rich_text", []))
    return {
        "id": page.get("id"),
        "name": title_text(props.get(title_name, {})),
        "url": props.get("URL", {}).get("url"),
        "group": group,
        "added_by": added_by,
        "team_id": relation[0].get("id") if relation else None,
    }


class handler(BaseHTTPRequestHandler):
    def _user(self):
        user = get_current_user(self)
        if not user:
            send_json(self, 401, {"ok": False, "error": "Authentication required"})
            return None
        if user.get("role") not in ("coach", "trainee"):
            send_json(self, 403, {"ok": False, "error": "Permission denied"})
            return None
        return user

    def _target_team(self, user, requested=None):
        if user["role"] == "trainee":
            if requested and str(uuid.UUID(requested)) != user["team_id"]:
                raise PermissionError("يمكنك الوصول إلى روابط فريقك فقط")
            return user["team_id"]
        if not requested:
            raise ValueError("team_id is required for coach requests")
        return validate_team_id(requested)

    def do_GET(self):
        try:
            user = self._user()
            if not user:
                return
            params = parse_qs(urlparse(self.path).query)
            team_id = self._target_team(user, params.get("team_id", [None])[0])
            database_id, title_name, group_type = database_schema()
            pages = query_links(database_id, team_id)
            links = []
            for page in pages:
                link = link_record(page, title_name, group_type)
                if not link["name"] or not link["url"]:
                    continue
                try:
                    link["url"] = validate_url(link["url"])
                except ValueError:
                    continue
                links.append(link)
            send_json(self, 200, {"ok": True, "team_id": team_id, "links": links})
        except PermissionError as error:
            send_json(self, 403, {"ok": False, "error": str(error)})
        except requests.RequestException:
            logger.exception("TEAM_LINKS_READ_REQUEST_FAILED")
            send_json(self, 502, {"ok": False, "error": "تعذر تحميل روابط الفريق"})
        except Exception:
            logger.exception("TEAM_LINKS_READ_FAILED")
            send_json(self, 500, {"ok": False, "error": "تعذر تحميل روابط الفريق"})

    def do_POST(self):
        try:
            if self.headers.get("Origin") != ALLOWED_ORIGIN:
                return send_json(self, 403, {"ok": False, "error": "Origin not allowed"})
            user = self._user()
            if not user:
                return
            body = read_body(self)
            if set(body) != {"name", "url", "group", "team_id"}:
                raise ValueError("البيانات المرسلة غير مكتملة أو تحتوي حقولًا غير متوقعة")

            name = body["name"]
            group = body["group"]
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 150:
                raise ValueError("اسم الرابط مطلوب وبحد أقصى 150 حرفًا")
            if not isinstance(group, str) or len(group.strip()) > 80:
                raise ValueError("اسم المجموعة غير صالح")
            name, group = name.strip(), group.strip() or "عام"
            url = validate_url(body["url"])
            team_id = self._target_team(user, body["team_id"])
            if not ensure_team(team_id):
                return send_json(self, 400, {"ok": False, "error": "الفريق غير موجود"})

            database_id, title_name, group_type = database_schema()
            group_value = {"select": {"name": group}} if group_type == "select" else {
                "rich_text": [{"text": {"content": group}}]
            }
            actor = user.get("name") or user.get("email") or "Coach"
            response = notion_request("POST", "/pages", {
                "parent": {"database_id": database_id},
                "properties": {
                    title_name: {"title": [{"text": {"content": name}}]},
                    "URL": {"url": url},
                    "Group": group_value,
                    "Team": {"relation": [{"id": team_id}]},
                    "Added By": {"rich_text": [{"text": {"content": actor[:100]}}]},
                },
            })
            send_json(self, 201, {
                "ok": True,
                "link": link_record(response, title_name, group_type),
            })
        except PermissionError as error:
            send_json(self, 403, {"ok": False, "error": str(error)})
        except ValueError as error:
            send_json(self, 400, {"ok": False, "error": str(error)})
        except requests.RequestException:
            logger.exception("TEAM_LINKS_CREATE_REQUEST_FAILED")
            send_json(self, 502, {"ok": False, "error": "تعذر حفظ الرابط"})
        except Exception:
            logger.exception("TEAM_LINKS_CREATE_FAILED")
            send_json(self, 500, {"ok": False, "error": "تعذر حفظ الرابط"})
