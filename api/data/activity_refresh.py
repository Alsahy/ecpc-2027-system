import hashlib
import json
import logging
import os
import re
from http.server import BaseHTTPRequestHandler

import requests

from api._lib.auth import get_current_user, redis_command
from api.data.team import json_response
from automation import (
    fetch_codeforces_activity,
    get_number,
    get_text,
    update_member_activity,
)

NOTION_API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
logger = logging.getLogger(__name__)


def notion_headers():
    return {
        "Authorization": f"Bearer {os.environ['NOTION_TOKEN']}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }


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
    return page


def member_team_ids(page):
    return [
        item.get("id")
        for item in page.get("properties", {}).get("Team", {}).get("relation", [])
        if item.get("id")
    ]


def rate_limit_key(member_id):
    digest = hashlib.sha256(member_id.encode("utf-8")).hexdigest()
    return f"activity-refresh:cooldown:{digest}"


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            user = get_current_user(self)
            if not user:
                return json_response(self, 401, {"error": "Authentication required"})

            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 4096:
                return json_response(self, 400, {"error": "Invalid request body"})

            try:
                payload = json.loads(self.rfile.read(length))
            except (json.JSONDecodeError, UnicodeDecodeError):
                return json_response(self, 400, {"error": "Invalid JSON"})

            member_id = str(payload.get("member_id", "")).strip()
            if not re.fullmatch(
                r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
                member_id,
            ):
                return json_response(self, 400, {"error": "Invalid member id"})

            page = fetch_member_page(member_id)
            teams = member_team_ids(page)
            if len(teams) != 1:
                return json_response(self, 403, {"error": "Member team is not uniquely defined"})

            if user["role"] == "trainee" and teams[0] != user["team_id"]:
                return json_response(self, 403, {"error": "You can refresh members of your team only"})

            props = page.get("properties", {})
            handle = get_text(props.get("Handle")) or get_text(props.get("Codeforces"))
            if not handle:
                return json_response(self, 422, {"error": "This member has no Codeforces handle"})

            if redis_command(["GET", rate_limit_key(member_id)]):
                return json_response(self, 429, {"error": "This member was refreshed recently; please wait before trying again"})

            lock_key = f"activity-refresh:lock:{hashlib.sha256(member_id.encode('utf-8')).hexdigest()}"
            if redis_command(["SET", lock_key, "1", "NX", "EX", 45]) is None:
                return json_response(self, 409, {"error": "This member is already being refreshed"})

            try:
                from datetime import datetime
                from zoneinfo import ZoneInfo

                today_iso = datetime.now(ZoneInfo("Africa/Cairo")).date().isoformat()
                solved_today, streak = fetch_codeforces_activity(handle, today_iso)

                if solved_today is None or streak is None:
                    return json_response(
                        self,
                        502,
                        {"error": "Codeforces activity is temporarily unavailable; saved values were not changed"},
                    )

                previous_solved = bool(props.get("Solved Today?", {}).get("checkbox", False))
                previous_streak = get_number(props.get("Streak"))
                updated = update_member_activity(
                    member_id,
                    solved_today,
                    streak,
                    previous_solved,
                    previous_streak,
                )
                if not updated:
                    return json_response(self, 502, {"error": "Could not save activity to Notion"})

                redis_command(["SET", rate_limit_key(member_id), "1", "EX", 60])
                return json_response(
                    self,
                    200,
                    {
                        "ok": True,
                        "member_id": member_id,
                        "solved_today": solved_today,
                        "streak": streak,
                        "changed": (
                            solved_today != previous_solved
                            or streak != previous_streak
                        ),
                    },
                )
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

    def do_GET(self):
        return json_response(self, 405, {"error": "Method not allowed"})
