
import os
import json
import uuid
import logging
from http.server import BaseHTTPRequestHandler

import requests

from api._lib.auth import get_current_user


NOTION_API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
ALLOWED_ORIGIN = "https://ecpc-2027-system.vercel.app"
MAX_BODY_SIZE = 5_000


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
        raise ValueError("Request body must be an object")

    if set(body.keys()) != {"task_id", "check"}:
        raise ValueError("Expected task_id and check only")

    return body


def validate_task_id(value):
    if not isinstance(value, str):
        raise ValueError("Invalid task ID")

    try:
        return str(uuid.UUID(value.strip()))
    except (ValueError, AttributeError):
        raise ValueError("Invalid task ID")


def get_notion_task(task_id):
    response = requests.get(
        f"{NOTION_API}/pages/{task_id}",
        headers=notion_headers(),
        timeout=15
    )

    if response.status_code == 404:
        return None

    response.raise_for_status()

    return response.json()


def classify_task(page):
    parent = page.get("parent", {})

    tasks_database_id = str(
        uuid.UUID(os.environ["TASKS_DB_ID"])
    )

    if parent.get("type") != "database_id":
        return None

    if parent.get("database_id") != tasks_database_id:
        return None

    properties = page.get("properties", {})

    member_relation = (
        properties.get("Member", {}).get("relation", [])
    )
    team_relation = (
        properties.get("Team", {}).get("relation", [])
    )

    # Individual task: one Member and no Team.
    if len(member_relation) == 1 and len(team_relation) == 0:
        return {
            "type": "individual",
            "member_id": member_relation[0].get("id")
        }

    # Shared team task: one Team and no Member.
    if len(team_relation) == 1 and len(member_relation) == 0:
        return {
            "type": "shared",
            "team_id": team_relation[0].get("id")
        }

    # Reject malformed or ambiguous task relations.
    return None


def update_notion_checkbox(task_id, check):
    response = requests.patch(
        f"{NOTION_API}/pages/{task_id}",
        headers=notion_headers(),
        json={
            "properties": {
                "Check": {
                    "checkbox": check
                }
            }
        },
        timeout=20
    )

    if not response.ok:
        logging.error(
            "NOTION_UPDATE_TASK_FAILED status=%s",
            response.status_code
        )
        response.raise_for_status()

    return response.json()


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

            task_id = validate_task_id(body.get("task_id"))
            check = body.get("check")

            if not isinstance(check, bool):
                raise ValueError("check must be true or false")

            page = get_notion_task(task_id)

            if not page:
                send_json(self, 404, {
                    "ok": False,
                    "error": "Task not found"
                })
                return

            task = classify_task(page)

            if not task:
                send_json(self, 400, {
                    "ok": False,
                    "error": "Invalid task relations"
                })
                return

            if user["role"] == "trainee":
                if task["type"] == "individual":
                    if task["member_id"] != user.get("member_id"):
                        send_json(self, 403, {
                            "ok": False,
                            "error": "You can only update your own tasks"
                        })
                        return

                elif task["type"] == "shared":
                    if task["team_id"] != user.get("team_id"):
                        send_json(self, 403, {
                            "ok": False,
                            "error": "You can only update tasks for your team"
                        })
                        return

            update_notion_checkbox(task_id, check)

            send_json(self, 200, {
                "ok": True,
                "task_id": task_id,
                "check": check
            })

        except ValueError as error:
            send_json(self, 400, {
                "ok": False,
                "error": str(error)
            })

        except requests.RequestException:
            logging.exception("TASK_UPDATE_REQUEST_FAILED")
            send_json(self, 502, {
                "ok": False,
                "error": "Task service could not complete the request"
            })

        except Exception:
            logging.exception("TASK_UPDATE_FAILED")
            send_json(self, 500, {
                "ok": False,
                "error": "Task service unavailable"
            })

    def do_GET(self):
        send_json(self, 405, {
            "ok": False,
            "error": "Method not allowed"
        })
