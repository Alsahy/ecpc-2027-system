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
    InvalidDevicePairing,
    create_device_pairing,
    exchange_device_pairing,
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
from api._lib.auth import get_current_user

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

            token, user = issue_device_token(credential.strip())
            return json_response(self, 200, {
                "ok": True,
                "access_token": token,
                "token_type": "Bearer",
                "expires_in": DEVICE_TOKEN_TTL,
                "user": {
                    "role": user["role"],
                    "name": user.get("name") or (
                        "Coach" if user["role"] == "coach" else "متدرب"
                    ),
                    "handle": user.get("handle") or ""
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

    def _read_json_body(self, max_length=12000):
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            raise ValueError("Invalid request")
        if length <= 0 or length > max_length:
            raise ValueError("Invalid request")
        body = json.loads(self.rfile.read(length))
        if not isinstance(body, dict):
            raise ValueError("Invalid request")
        return body

    def _start_pairing(self):
        try:
            user = get_current_user(self)
            if not user:
                return json_response(
                    self, 401, {"ok": False, "error": "Sign in to ECPC first"}
                )
            if user.get("role") != "trainee":
                return json_response(
                    self, 403, {"ok": False, "error": "Desktop widget is currently for trainees"}
                )

            code = create_device_pairing(user)
            return json_response(self, 200, {
                "ok": True,
                "pair_code": code,
                "expires_in": 180
            })
        except PermissionError:
            return json_response(
                self, 403, {"ok": False, "error": "Account is not authorized for device access"}
            )
        except Exception:
            logger.exception("DEVICE_PAIR_START_ERROR")
            return json_response(
                self, 500, {"ok": False, "error": "Unable to start desktop pairing"}
            )

    def _exchange_pairing(self):
        try:
            body = self._read_json_body()
            code = body.get("pair_code")
            token, user = exchange_device_pairing(code)
            return json_response(self, 200, {
                "ok": True,
                "access_token": token,
                "token_type": "Bearer",
                "expires_in": DEVICE_TOKEN_TTL,
                "user": {
                    "role": user["role"],
                    "name": user.get("name") or "متدرب",
                    "handle": user.get("handle") or ""
                }
            })
        except InvalidDevicePairing:
            return json_response(
                self, 401, {"ok": False, "error": "Pairing code is invalid or expired"}
            )
        except (ValueError, json.JSONDecodeError):
            return json_response(
                self, 400, {"ok": False, "error": "Invalid request"}
            )
        except Exception:
            logger.exception("DEVICE_PAIR_EXCHANGE_ERROR")
            return json_response(
                self, 500, {"ok": False, "error": "Unable to complete desktop pairing"}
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

    def _coach_widget_data(self):
        try:
            user = get_device_user(self)
            if not user:
                return json_response(
                    self, 401,
                    {"ok": False, "error": "Device authentication required"}
                )

            if user.get("role") != "coach":
                return json_response(
                    self, 403,
                    {"ok": False, "error": "Coach access required"}
                )

            today = datetime.now(ZoneInfo("Africa/Cairo")).date()
            team_pages = query_database(os.environ["TEAMS_DB_ID"])
            teams = [
                team_record(page)
                for page in team_pages
            ]
            visible_team_ids = {
                team["id"] for team in teams if team.get("id")
            }

            empty_summary = {
                "total_trainees": 0,
                "solved_today": 0,
                "not_solved_today": 0,
                "needs_attention": 0,
                "overdue_tasks": 0,
                "due_today_tasks": 0,
                "pending_team_tasks": 0,
                "open_personal_tasks": 0
            }

            if not visible_team_ids:
                return json_response(self, 200, {
                    "ok": True,
                    "generated_on": today.isoformat(),
                    "coach": {
                        "name": user.get("name") or "Coach",
                        "email": user.get("email")
                    },
                    "teams": [],
                    "summary": empty_summary,
                    "attention": []
                })

            member_pages = query_database(os.environ["MEMBERS_DB_ID"])
            members = []
            for page in member_pages:
                member = member_record(page)
                if member.get("id") and member.get("team_id") in visible_team_ids:
                    members.append(member)

            team_map = {team["id"]: team for team in teams}
            member_map = {member["id"]: member for member in members}
            for member in members:
                team = team_map.get(member.get("team_id"))
                member["team_name"] = team.get("name") if team else None
                member["overdue_count"] = 0
                member["due_today_count"] = 0

            task_pages = query_database(os.environ["TASKS_DB_ID"])
            overdue_tasks = 0
            due_today_tasks = 0
            pending_team_tasks = 0
            open_personal_tasks = 0

            for page in task_pages:
                task = task_record(page)
                member_ids = task["member_ids"]
                team_ids = task["team_ids"]
                deadline = parse_deadline(task.get("deadline"))
                is_open = not task.get("check")
                is_overdue = bool(is_open and deadline and deadline < today)
                is_due_today = bool(is_open and deadline and deadline == today)

                is_shared = (
                    len(team_ids) == 1
                    and team_ids[0] in visible_team_ids
                    and not member_ids
                )
                is_personal = (
                    len(member_ids) == 1
                    and member_ids[0] in member_map
                    and not team_ids
                )

                if is_shared:
                    if is_open:
                        pending_team_tasks += 1
                    if is_overdue:
                        overdue_tasks += 1
                    if is_due_today:
                        due_today_tasks += 1
                    continue

                if not is_personal:
                    continue

                member = member_map[member_ids[0]]
                if is_open:
                    open_personal_tasks += 1
                if is_overdue:
                    member["overdue_count"] += 1
                    overdue_tasks += 1
                if is_due_today:
                    member["due_today_count"] += 1
                    due_today_tasks += 1

            solved_today = sum(
                1 for member in members if member.get("solved_today")
            )
            alerts_by_member = {}
            for member in members:
                overdue_count = member["overdue_count"]
                due_today_count = member["due_today_count"]

                if overdue_count >= 2:
                    alerts_by_member[member["id"]] = {
                        "member_id": member["id"],
                        "name": member.get("name") or "متدرب",
                        "team_name": member.get("team_name"),
                        "type": "multiple_overdue",
                        "priority": "high",
                        "reason": "Repeated overdue tasks",
                        "count": overdue_count
                    }

                if due_today_count > 0 and not member.get("solved_today"):
                    if member["id"] not in alerts_by_member:
                        alerts_by_member[member["id"]] = {
                            "member_id": member["id"],
                            "name": member.get("name") or "متدرب",
                            "team_name": member.get("team_name"),
                            "type": "due_today_not_solved",
                            "priority": "normal",
                            "reason": "Due today with no solve recorded",
                            "count": due_today_count
                        }

            alerts = list(alerts_by_member.values())
            alerts.sort(key=lambda item: (
                0 if item["priority"] == "high" else 1,
                -item["count"],
                item["name"].lower()
            ))

            summary = {
                "total_trainees": len(members),
                "solved_today": solved_today,
                "not_solved_today": max(0, len(members) - solved_today),
                "needs_attention": len(alerts_by_member),
                "overdue_tasks": overdue_tasks,
                "due_today_tasks": due_today_tasks,
                "pending_team_tasks": pending_team_tasks,
                "open_personal_tasks": open_personal_tasks
            }

            return json_response(self, 200, {
                "ok": True,
                "generated_on": today.isoformat(),
                "coach": {
                    "name": user.get("name") or "Coach",
                    "email": user.get("email")
                },
                "teams": [
                    {"id": team["id"], "name": team.get("name")}
                    for team in teams if team["id"] in visible_team_ids
                ],
                "summary": summary,
                "attention": alerts[:8]
            })

        except Exception:
            logger.exception("COACH_WIDGET_DATA_API_ERROR")
            return json_response(
                self, 500,
                {"ok": False, "error": "Coach widget service unavailable"}
            )

    def do_POST(self):
        action = self._action()
        if action == "issue":
            return self._issue_token()
        if action == "pair_start":
            return self._start_pairing()
        if action == "pair_exchange":
            return self._exchange_pairing()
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
        if action == "coach_data":
            return self._coach_widget_data()
        if action in ("issue", "revoke", "pair_start", "pair_exchange"):
            return json_response(
                self, 405, {"ok": False, "error": "Method not allowed"}
            )
        return json_response(
            self, 404, {"ok": False, "error": "Unknown device endpoint"}
        )
