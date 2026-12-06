import logging
import os
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler
from zoneinfo import ZoneInfo

from api._lib.device_auth import get_device_user
from api.data.team import (
    json_response,
    member_record,
    query_database,
    task_record,
    team_record,
)

logger = logging.getLogger(__name__)
CAIRO_TZ = ZoneInfo("Africa/Cairo")


def parse_deadline(value):
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return None


def relation_filter(property_name, ids):
    conditions = [
        {"property": property_name, "relation": {"contains": item_id}}
        for item_id in ids
    ]
    if len(conditions) == 1:
        return conditions[0]
    return {"or": conditions}


class handler(BaseHTTPRequestHandler):

    def do_GET(self):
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

            # There is one coach account today: COACH_EMAIL. It can view
            # every team in the configured Teams database.
            team_pages = query_database(os.environ["TEAMS_DB_ID"])
            teams = [team_record(page) for page in team_pages]
            visible_team_ids = {
                team["id"] for team in teams if team.get("id")
            }
            if not visible_team_ids:
                return json_response(
                    self, 200,
                    {
                        "ok": True,
                        "generated_on": datetime.now(CAIRO_TZ).date().isoformat(),
                        "coach": {
                            "name": user.get("name") or "Coach",
                            "email": user.get("email")
                        },
                        "teams": [],
                        "summary": {
                            "total_trainees": 0,
                            "solved_today": 0,
                            "not_solved_today": 0,
                            "needs_attention": 0,
                            "overdue_tasks": 0,
                            "due_today_tasks": 0,
                            "pending_team_tasks": 0,
                            "open_personal_tasks": 0
                        },
                        "attention": []
                    }
                )

            members_filter = relation_filter("Team", sorted(visible_team_ids))
            member_pages = query_database(
                os.environ["MEMBERS_DB_ID"], members_filter
            )
            members = []
            for page in member_pages:
                member = member_record(page)
                if member.get("id") and member.get("team_id") in visible_team_ids:
                    members.append(member)
            member_map = {member["id"]: member for member in members}
            for member in members:
                team = next(
                    (item for item in teams if item["id"] == member["team_id"]),
                    None
                )
                member["team_name"] = team["name"] if team else None
                member["overdue_count"] = 0
                member["due_today_count"] = 0

            task_conditions = [
                {
                    "property": "Team",
                    "relation": {"contains": team_id}
                }
                for team_id in sorted(visible_team_ids)
            ]
            task_conditions.extend(
                {
                    "property": "Member",
                    "relation": {"contains": member_id}
                }
                for member_id in member_map
            )
            task_filter = (
                task_conditions[0]
                if len(task_conditions) == 1
                else {"or": task_conditions}
            )
            task_pages = query_database(
                os.environ["TASKS_DB_ID"], task_filter
            )

            today = datetime.now(CAIRO_TZ).date()
            overdue_tasks = 0
            pending_team_tasks = 0
            personal_open_tasks = 0
            due_today_tasks = 0

            for page in task_pages:
                task = task_record(page)
                member_ids = task["member_ids"]
                related_team_ids = task["team_ids"]
                deadline = parse_deadline(task.get("deadline"))
                is_open = not task.get("check")
                is_overdue = bool(is_open and deadline and deadline < today)
                is_due_today = bool(is_open and deadline and deadline == today)

                is_shared = (
                    len(related_team_ids) == 1
                    and related_team_ids[0] in visible_team_ids
                    and not member_ids
                )
                is_personal = (
                    len(member_ids) == 1
                    and member_ids[0] in member_map
                    and not related_team_ids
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
                    personal_open_tasks += 1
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
            alerts.sort(
                key=lambda item: (
                    0 if item["priority"] == "high" else 1,
                    -item["count"],
                    item["name"].lower()
                )
            )

            return json_response(self, 200, {
                "ok": True,
                "generated_on": today.isoformat(),
                "coach": {
                    "name": user.get("name") or "Coach",
                    "email": user.get("email")
                },
                "teams": [
                    {"id": team["id"], "name": team.get("name")}
                    for team in teams
                ],
                "summary": {
                    "total_trainees": len(members),
                    "solved_today": solved_today,
                    "not_solved_today": max(0, len(members) - solved_today),
                    "needs_attention": len(alerts_by_member),
                    "overdue_tasks": overdue_tasks,
                    "due_today_tasks": due_today_tasks,
                    "pending_team_tasks": pending_team_tasks,
                    "open_personal_tasks": personal_open_tasks
                },
                "attention": alerts[:8]
            })

        except Exception:
            logger.exception("COACH_WIDGET_DATA_API_ERROR")
            return json_response(
                self, 500,
                {"ok": False, "error": "Coach widget service unavailable"}
            )
