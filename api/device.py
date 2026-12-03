import json
import logging
import os
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from api._lib.device_auth import (
    DEVICE_TOKEN_TTL,
    InvalidGoogleCredential,
    get_device_user,
    issue_device_token,
    revoke_device_token,
)
from api.data.team import (
    json_response,
    member_record,
    query_database,
    task_record,
    team_record,
)

logger = logging.getLogger(__name__)


def parse_deadline(value):
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return None


class handler(BaseHTTPRequestHandler):

    def _action(self):
        values = parse_qs(
            urlsplit(self.path).query,
            keep_blank_values=True
        ).get("action", [])
        return values[0] if len(values) == 1 else None

    def _issue_token(self):
        try:
            raw_length = self.headers.get("Content-Length", "0")
            try:
                length = int(raw_length)
            except (TypeError, ValueError):
                return json_response(
                    self, 400, {"ok": False, "error": "Invalid request"}
                )

            if length <= 0 or length > 12000:
                return json_response(
                    self, 400, {"ok": False, "error": "Invalid request"}
                )

            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                return json_response(
                    self, 400, {"ok": False, "error": "Invalid request"}
                )

            credential = body.get("credential")
            if not isinstance(credential, str) or not credential.strip():
                return json_response(
                    self, 400, {"ok": False, "error": "Missing Google credential"}
                )

            token, member = issue_device_token(credential.strip())
            return json_response(self, 200, {
                "ok": True,
                "access_token": token,
                "token_type": "Bearer",
                "expires_in": DEVICE_TOKEN_TTL,
                "user": {
                    "role": member.get("role") or "trainee",
                    "name": member.get("name") or "متدرب",
                    "handle": member.get("handle") or "",
                    "email": member.get("email"),
                    "team_assignments": member.get("team_assignments", [])
                }
            })

        except InvalidGoogleCredential:
            return json_response(
                self, 401, {"ok": False, "error": "Invalid Google identity"}
            )
        except PermissionError:
            return json_response(
                self, 403,
                {"ok": False, "error": "Account is not authorized for device access"}
            )
        except Exception:
            logger.exception("DEVICE_AUTH_API_ERROR")
            return json_response(
                self, 500,
                {"ok": False, "error": "Device authentication unavailable"}
            )

    def _revoke_token(self):
        try:
            if not revoke_device_token(self):
                return json_response(
                    self, 401, {"ok": False, "error": "Authentication required"}
                )
            return json_response(self, 200, {"ok": True})
        except Exception:
            logger.exception("DEVICE_REVOKE_API_ERROR")
            return json_response(
                self, 500,
                {"ok": False, "error": "Device revocation unavailable"}
            )

    def _widget_data(self):
        try:
            user = get_device_user(self)
            if not user:
                return json_response(
                    self, 401,
                    {"ok": False, "error": "Device authentication required"}
                )

            member_id = user.get("member_id")
            team_id = user.get("team_id")
            if not member_id or not team_id:
                return json_response(
                    self, 403,
                    {"ok": False, "error": "Trainee profile is incomplete"}
                )

            members = query_database(
                os.environ["MEMBERS_DB_ID"],
                {"property": "Team", "relation": {"contains": team_id}}
            )
            member_page = next(
                (page for page in members if page.get("id") == member_id),
                None
            )
            if not member_page:
                return json_response(
                    self, 403, {"ok": False, "error": "Member access denied"}
                )

            member = member_record(member_page)
            team_pages = query_database(os.environ["TEAMS_DB_ID"])
            team = next(
                (team_record(page) for page in team_pages if page.get("id") == team_id),
                None
            )
            today = datetime.now(ZoneInfo("Africa/Cairo")).date()

            task_filter = {
                "or": [
                    {"property": "Member", "relation": {"contains": member_id}},
                    {"property": "Team", "relation": {"contains": team_id}}
                ]
            }
            pages = query_database(os.environ["TASKS_DB_ID"], task_filter)

            tasks = []
            for page in pages:
                task = task_record(page)
                member_ids = task["member_ids"]
                team_ids = task["team_ids"]

                is_personal = (
                    len(member_ids) == 1
                    and member_ids[0] == member_id
                    and not team_ids
                )
                is_shared = (
                    len(team_ids) == 1
                    and team_ids[0] == team_id
                    and not member_ids
                )
                if not (is_personal or is_shared):
                    continue

                deadline = parse_deadline(task.get("deadline"))
                task["scope"] = "team" if is_shared else "personal"
                task["is_overdue"] = bool(
                    not task.get("check") and deadline and deadline < today
                )
                task["days_until_deadline"] = (
                    (deadline - today).days if deadline else None
                )
                tasks.append(task)

            open_tasks = [task for task in tasks if not task["check"]]
            open_tasks.sort(key=lambda task: (
                task["deadline"] is None,
                task["deadline"] or "9999-12-31",
                task["name"].lower()
            ))

            return json_response(self, 200, {
                "ok": True,
                "generated_on": today.isoformat(),
                "user": {
                    "name": member.get("name") or user.get("name") or "متدرب",
                    "handle": member.get("handle") or "",
                    "team_name": team.get("name") if team else None,
                    "solved_today": bool(member.get("solved_today")),
                    "streak": member.get("streak") or 0
                },
                "summary": {
                    "open": len(open_tasks),
                    "completed": sum(1 for task in tasks if task["check"]),
                    "overdue": sum(
                        1 for task in open_tasks if task["is_overdue"]
                    ),
                    "due_today": sum(
                        1 for task in open_tasks
                        if task.get("deadline") == today.isoformat()
                    )
                },
                "tasks": open_tasks[:5]
            })

        except Exception:
            logger.exception("DEVICE_WIDGET_DATA_API_ERROR")
            return json_response(
                self, 500,
                {"ok": False, "error": "Widget data service unavailable"}
            )

    def do_POST(self):
        action = self._action()
        if action == "issue":
            return self._issue_token()
        if action == "revoke":
            return self._revoke_token()
        if action == "data":
            return json_response(
                self, 405, {"ok": False, "error": "Method not allowed"}
            )
        return json_response(
            self, 404, {"ok": False, "error": "Unknown device endpoint"}
        )

    def do_GET(self):
        action = self._action()
        if action == "data":
            return self._widget_data()
        if action in ("issue", "revoke"):
            return json_response(
                self, 405, {"ok": False, "error": "Method not allowed"}
            )
        return json_response(
            self, 404, {"ok": False, "error": "Unknown device endpoint"}
        )
