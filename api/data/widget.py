import logging
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo
from http.server import BaseHTTPRequestHandler

from api._lib.auth import get_current_user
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

    def do_GET(self):
        try:
            user = get_current_user(self)

            if not user:
                return json_response(
                    self, 401, {"ok": False, "error": "Authentication required"}
                )

            # The first widget release is trainee-focused. Coach data spans
            # multiple teams and should get a separately designed summary.
            if user.get("role") != "trainee":
                return json_response(
                    self, 403, {"ok": False, "error": "Widget is currently available to trainees"}
                )

            member_id = user.get("member_id")
            team_id = user.get("team_id")
            if not member_id or not team_id:
                return json_response(
                    self, 403, {"ok": False, "error": "Trainee profile is incomplete"}
                )

            members = query_database(
                os.environ["MEMBERS_DB_ID"],
                {
                    "property": "Team",
                    "relation": {"contains": team_id}
                }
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
                    {
                        "property": "Member",
                        "relation": {"contains": member_id}
                    },
                    {
                        "property": "Team",
                        "relation": {"contains": team_id}
                    }
                ]
            }
            pages = query_database(
                os.environ["TASKS_DB_ID"],
                task_filter
            )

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
                    not task.get("check")
                    and deadline
                    and deadline < today
                )
                task["days_until_deadline"] = (
                    (deadline - today).days if deadline else None
                )
                tasks.append(task)

            open_tasks = [task for task in tasks if not task["check"]]
            open_tasks.sort(
                key=lambda task: (
                    task["deadline"] is None,
                    task["deadline"] or "9999-12-31",
                    task["name"].lower()
                )
            )

            completed_count = sum(1 for task in tasks if task["check"])
            overdue_count = sum(1 for task in open_tasks if task["is_overdue"])
            today_tasks = [
                task for task in open_tasks
                if task.get("deadline") == today.isoformat()
            ]

            return json_response(
                self,
                200,
                {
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
                        "completed": completed_count,
                        "overdue": overdue_count,
                        "due_today": len(today_tasks)
                    },
                    "tasks": open_tasks[:5]
                }
            )

        except Exception:
            logger.exception("WIDGET_DATA_API_ERROR")
            return json_response(
                self, 500, {"ok": False, "error": "Widget data service unavailable"}
            )
