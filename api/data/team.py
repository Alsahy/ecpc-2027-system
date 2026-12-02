
import logging
import os
import json
from http.server import BaseHTTPRequestHandler

import requests

from api._lib.auth import get_current_user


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


class handler(BaseHTTPRequestHandler):

    def do_GET(self):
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
