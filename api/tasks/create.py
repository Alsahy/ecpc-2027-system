
import os
import json
import uuid
import logging
from datetime import date
from urllib.parse import urlparse
from http.server import BaseHTTPRequestHandler

import requests

from api._lib.auth import get_current_user


NOTION_API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
ALLOWED_ORIGIN = "https://ecpc-2027-system.vercel.app"
MAX_BODY_SIZE = 10_000


def send_json(handler, status, payload):
    body = json.dumps(
        payload, ensure_ascii=False
    ).encode("utf-8")

    handler.send_response(status)
    handler.send_header(
        "Content-Type", "application/json; charset=utf-8"
    )
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def notion_headers():
    return {
        "Authorization": f"Bearer {os.environ['NOTION_TOKEN']}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json"
    }


def read_json_body(handler):
    content_type = handler.headers.get("Content-Type", "")

    if "application/json" not in content_type.lower():
        raise ValueError("Content-Type must be application/json")

    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except (TypeError, ValueError):
        raise ValueError("Invalid Content-Length")

    if length < 1 or length > MAX_BODY_SIZE:
        raise ValueError("Invalid request size")

    raw_body = handler.rfile.read(length)

    try:
        body = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Invalid JSON body")

    if not isinstance(body, dict):
        raise ValueError("Request body must be a JSON object")

    allowed_fields = {"name", "member_id", "deadline", "url"}

    if set(body.keys()) - allowed_fields:
        raise ValueError("Unexpected request fields")

    return body


def validate_task_name(value):
    if not isinstance(value, str):
        raise ValueError("Task name is required")

    name = value.strip()

    if not name:
        raise ValueError("Task name is required")

    if len(name) > 200:
        raise ValueError("Task name is too long")

    return name


def validate_member_id(value):
    if not isinstance(value, str):
        raise ValueError("Invalid member")

    try:
        return str(uuid.UUID(value.strip()))
    except (ValueError, AttributeError):
        raise ValueError("Invalid member")


def validate_deadline(value):
    if not isinstance(value, str):
        raise ValueError("A valid deadline is required")

    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        raise ValueError("Deadline must use YYYY-MM-DD format")


def validate_url(value):
    if value is None or value == "":
        return None

    if not isinstance(value, str):
        raise ValueError("Invalid URL")

    value = value.strip()

    if len(value) > 2000:
        raise ValueError("URL is too long")

    parsed = urlparse(value)

    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise ValueError("URL must be a valid HTTP or HTTPS URL")

    return value


def validate_tasks_database_schema():
    database_id = os.environ["TASKS_DB_ID"]

    response = requests.get(
        f"{NOTION_API}/databases/{database_id}",
        headers=notion_headers(),
        timeout=15
    )
    response.raise_for_status()

    properties = response.json().get("properties", {})

    expected_types = {
        "Name": "title",
        "Member": "relation",
        "Check": "checkbox",
        "Priority": "select",
        "Deadline": "date",
        "Custom URL": "url"
    }

    for property_name, expected_type in expected_types.items():
        actual = properties.get(property_name, {}).get("type")

        if actual != expected_type:
            raise RuntimeError(
                f"Tasks database schema mismatch: {property_name}"
            )

    priority_options = properties["Priority"]["select"].get(
        "options", []
    )

    if not any(
        option.get("name") == "Maybe Useful"
        for option in priority_options
    ):
        raise RuntimeError(
            "Default task priority option is missing"
        )


def get_member_team(member_id):
    response = requests.get(
        f"{NOTION_API}/pages/{member_id}",
        headers=notion_headers(),
        timeout=15
    )

    if response.status_code == 404:
        return None

    response.raise_for_status()

    page = response.json()
    parent = page.get("parent", {})

    members_database_id = str(
        uuid.UUID(os.environ["MEMBERS_DB_ID"])
    )

    if parent.get("type") != "database_id":
        return None

    if parent.get("database_id") != members_database_id:
        return None

    properties = page.get("properties", {})
    team_relation = properties.get("Team", {}).get("relation", [])

    if len(team_relation) != 1:
        return None

    return team_relation[0].get("id")


def create_notion_task(name, member_id, deadline, custom_url):
    properties = {
        "Name": {
            "title": [
                {
                    "text": {
                        "content": name
                    }
                }
            ]
        },
        "Member": {
            "relation": [
                {"id": member_id}
            ]
        },
        "Check": {
            "checkbox": False
        },
        "Priority": {
            "select": {
                "name": "Maybe Useful"
            }
        },
        "Deadline": {
            "date": {
                "start": deadline
            }
        }
    }

    if custom_url:
        properties["Custom URL"] = {
            "url": custom_url
        }

    response = requests.post(
        f"{NOTION_API}/pages",
        headers=notion_headers(),
        json={
            "parent": {
                "database_id": os.environ["TASKS_DB_ID"]
            },
            "properties": properties
        },
        timeout=20
    )

    if not response.ok:
        logging.error(
            "NOTION_CREATE_TASK_FAILED status=%s",
            response.status_code
        )
        response.raise_for_status()

    return response.json().get("id")


class handler(BaseHTTPRequestHandler):

    def do_POST(self):
        try:
            if self.headers.get("Origin") != ALLOWED_ORIGIN:
                send_json(self, 403, {
                    "ok": False,
                    "error": "Origin not allowed"
                })
                return

            user = get_current_user(self)

            if not user:
                send_json(self, 401, {
                    "ok": False,
                    "error": "Authentication required"
                })
                return

            if user.get("role") not in ("trainee", "coach"):
                send_json(self, 403, {
                    "ok": False,
                    "error": "Permission denied"
                })
                return

            body = read_json_body(self)

            name = validate_task_name(body.get("name"))
            member_id = validate_member_id(body.get("member_id"))
            deadline = validate_deadline(body.get("deadline"))
            custom_url = validate_url(body.get("url"))

            target_team_id = get_member_team(member_id)

            if not target_team_id:
                send_json(self, 400, {
                    "ok": False,
                    "error": "Target member is invalid"
                })
                return

            if (
                user["role"] == "trainee"
                and target_team_id != user.get("team_id")
            ):
                send_json(self, 403, {
                    "ok": False,
                    "error": "You can only assign tasks within your team"
                })
                return

            validate_tasks_database_schema()

            task_id = create_notion_task(
                name=name,
                member_id=member_id,
                deadline=deadline,
                custom_url=custom_url
            )

            if not task_id:
                raise RuntimeError("Notion did not return a task ID")

            send_json(self, 201, {
                "ok": True,
                "task_id": task_id
            })

        except ValueError as error:
            send_json(self, 400, {
                "ok": False,
                "error": str(error)
            })

        except requests.RequestException:
            logging.exception("TASK_CREATE_REQUEST_FAILED")
            send_json(self, 502, {
                "ok": False,
                "error": "Task service could not complete the request"
            })

        except Exception:
            logging.exception("TASK_CREATE_FAILED")
            send_json(self, 500, {
                "ok": False,
                "error": "Task service unavailable"
            })

    def do_GET(self):
        send_json(self, 405, {
            "ok": False,
            "error": "Method not allowed"
        })
