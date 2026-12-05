import hashlib
import json
import os
import time
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests


# ================= الإعدادات =================
NOTION_TOKEN = os.getenv("NOTION_TOKEN", "").strip()
TEAMS_DB_ID = os.getenv("TEAMS_DB_ID", "4269f76abfb3819aad63c522b8e250c8").strip()
MEMBERS_DB_ID = os.getenv("MEMBERS_DB_ID", "4269f76abfb381009852ee9a6888b7dc").strip()
TASKS_DB_ID = os.getenv("TASKS_DB_ID", "4269f76abfb3817ebb85f407b203cdca").strip()
EXCUSES_DB_ID = os.getenv("EXCUSES_DB_ID", "4269f76abfb3813cb149c6c895d4a714").strip()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
SEND_REMINDERS = os.getenv("SEND_REMINDERS", "false").strip().lower() == "true"
SEND_COACH_REPORT = os.getenv("SEND_COACH_REPORT", "false").strip().lower() == "true"
EVENT_NAME = os.getenv("GITHUB_EVENT_NAME", "manual").strip()

SITE_BASE_URL = "https://ecpc-2027-system.vercel.app"
STATE_PATH = Path("notification_state.json")
CAIRO_TZ = ZoneInfo("Africa/Cairo")

NOTION_HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": "2022-06-28",
    "Content-Type": "application/json",
}


# ================= أدوات عامة =================
def stable_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def notion_query_all(db_id: str) -> list:
    url = f"https://api.notion.com/v1/databases/{db_id}/query"
    results = []
    body = {"page_size": 100}

    while True:
        response = requests.post(
            url, headers=NOTION_HEADERS, json=body, timeout=25
        )
        response.raise_for_status()
        data = response.json()
        results.extend(data.get("results", []))

        if not data.get("has_more"):
            break

        cursor = data.get("next_cursor")
        if not cursor:
            break
        body["start_cursor"] = cursor

    return results


def get_text(prop: dict | None) -> str:
    if not prop:
        return ""
    ptype = prop.get("type")

    if ptype == "title":
        return "".join(x.get("plain_text", "") for x in prop.get("title", [])).strip()
    if ptype == "rich_text":
        return "".join(x.get("plain_text", "") for x in prop.get("rich_text", [])).strip()
    if ptype == "select" and prop.get("select"):
        return prop["select"].get("name", "").strip()
    if ptype == "url":
        return (prop.get("url") or "").strip()
    if ptype == "phone_number":
        return (prop.get("phone_number") or "").strip()
    if ptype == "number" and prop.get("number") is not None:
        return str(prop["number"])
    if ptype == "rollup":
        rollup = prop.get("rollup") or {}
        if rollup.get("type") == "array":
            for item in rollup.get("array", []):
                value = get_text(item)
                if value:
                    return value
        elif rollup.get("type") in ("number", "date"):
            return str(rollup.get(rollup["type"]) or "").strip()
    return ""


def get_number(prop: dict | None) -> int:
    if not prop or prop.get("type") != "number" or prop.get("number") is None:
        return 0
    return int(prop["number"])


def get_checkbox(prop: dict | None) -> bool:
    return bool(prop and prop.get("type") == "checkbox" and prop.get("checkbox"))


def get_date(prop: dict | None) -> str:
    if not prop or prop.get("type") != "date" or not prop.get("date"):
        return ""
    return (prop["date"].get("start") or "")[:10]


def get_relation_ids(prop: dict | None) -> list[str]:
    if not prop or prop.get("type") != "relation":
        return []
    return [item["id"] for item in prop.get("relation", []) if item.get("id")]


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {
            "version": 1,
            "initialized": False,
            "task_assignments": {},
            "task_overdue": {},
            "sent_events": {},
            "coach_report_dates": [],
        }

    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError("Notification state is unreadable; refusing to reset it.") from error

    if state.get("version") != 1:
        raise RuntimeError("Unsupported notification state version.")

    state.setdefault("initialized", False)
    state.setdefault("task_assignments", {})
    state.setdefault("task_overdue", {})
    state.setdefault("sent_events", {})
    state.setdefault("coach_report_dates", [])
    return state


def save_state(state: dict) -> None:
    temporary = STATE_PATH.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary.replace(STATE_PATH)


def prune_state(state: dict, today_iso: str) -> None:
    cutoff = (datetime.strptime(today_iso, "%Y-%m-%d") - timedelta(days=400)).date()
    retained = {}
    for key, item in state.get("sent_events", {}).items():
        sent_date = (item or {}).get("date", "")
        try:
            parsed = datetime.strptime(sent_date, "%Y-%m-%d").date()
        except ValueError:
            continue
        if parsed >= cutoff:
            retained[key] = item
    state["sent_events"] = retained

    retained_reports = []
    for report_date in state.get("coach_report_dates", []):
        try:
            if datetime.strptime(report_date, "%Y-%m-%d").date() >= cutoff:
                retained_reports.append(report_date)
        except ValueError:
            continue
    state["coach_report_dates"] = retained_reports


# ================= Codeforces activity =================
def calculate_streak(accepted_dates: set[str], today_iso: str) -> int:
    """Keep yesterday's streak alive during today; expire it after a full missed day."""
    today = datetime.strptime(today_iso, "%Y-%m-%d").date()
    anchor = today if today_iso in accepted_dates else today - timedelta(days=1)
    streak = 0
    while anchor.isoformat() in accepted_dates:
        streak += 1
        anchor -= timedelta(days=1)
    return streak


def fetch_codeforces_activity(handle: str, today_iso: str) -> tuple[bool | None, int | None]:
    """Return (solved_today, streak); None values mean Codeforces data is unknown."""
    if not handle:
        return None, None

    endpoint = "https://codeforces.com/api/user.status"
    offset = 1
    page_size = 1000
    accepted_dates: set[str] = set()
    today = datetime.strptime(today_iso, "%Y-%m-%d").date()

    try:
        while True:
            response = requests.get(
                endpoint,
                params={"handle": handle, "from": offset, "count": page_size},
                timeout=25,
            )
            response.raise_for_status()
            data = response.json()
            if data.get("status") != "OK":
                return None, None

            submissions = data.get("result", [])
            if not isinstance(submissions, list):
                return None, None
            if not submissions:
                break

            passed_streak_boundary = False
            for submission in submissions:
                created = submission.get("creationTimeSeconds")
                if not created:
                    continue

                submission_day = datetime.fromtimestamp(int(created), CAIRO_TZ).date()
                if submission.get("verdict") == "OK":
                    accepted_dates.add(submission_day.isoformat())

                if today.isoformat() in accepted_dates:
                    anchor = today - timedelta(days=1)
                elif submission_day < today:
                    anchor = today - timedelta(days=1)
                else:
                    anchor = today

                while anchor.isoformat() in accepted_dates:
                    anchor -= timedelta(days=1)

                if submission_day < anchor:
                    passed_streak_boundary = True
                    break

            if passed_streak_boundary or len(submissions) < page_size:
                break

            offset += len(submissions)
            time.sleep(0.5)

        return today_iso in accepted_dates, calculate_streak(accepted_dates, today_iso)

    except (requests.RequestException, ValueError, KeyError, TypeError, OverflowError):
        print(f"Codeforces activity unavailable for handle={handle!r}.")
        return None, None


def update_member_activity(
    page_id: str,
    solved_today: bool,
    streak: int,
    previous_solved_today: bool,
    previous_streak: int,
) -> bool:
    """Persist verified activity to Notion; avoid unnecessary page writes."""
    if solved_today == previous_solved_today and streak == previous_streak:
        return True

    url = f"https://api.notion.com/v1/pages/{page_id}"
    payload = {
        "properties": {
            "Solved Today?": {"checkbox": solved_today},
            "Streak": {"number": streak},
        }
    }
    try:
        response = requests.patch(url, headers=NOTION_HEADERS, json=payload, timeout=25)
        response.raise_for_status()
        print(
            f"Notion activity updated: member_hash={stable_hash(page_id)}, "
            f"solved_today={solved_today}, streak={streak}"
        )
        return True
    except requests.RequestException as error:
        print(
            f"Notion activity update failed: member_hash={stable_hash(page_id)}, "
            f"error={type(error).__name__}"
        )
        return False


# ================= Telegram =================
def send_telegram_message(chat_id: str, message: str) -> bool:
    if not TELEGRAM_BOT_TOKEN or not chat_id:
        return False

    try:
        response = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={
                "chat_id": str(chat_id).strip(),
                "text": message[:3900],
                "disable_web_page_preview": True,
            },
            timeout=20,
        )
        if response.status_code != 200:
            try:
                error_data = response.json()
                description = error_data.get("description", "No description")
            except ValueError:
                description = response.text[:300] or "Empty response"
            print(
                f"Telegram API rejected a message: "
                f"http_status={response.status_code}, description={description}"
            )
            return False

        result = response.json()
        if result.get("ok") is not True:
            print(
                "Telegram API returned ok=false: "
                f"description={result.get('description', 'No description')}"
            )
            return False
        message_id = result.get("result", {}).get("message_id")
        print(f"Telegram accepted message: message_id={message_id}")
        return True
    except (requests.RequestException, ValueError) as error:
        print(f"Telegram delivery failed: {type(error).__name__}.")
        return False


def build_trainee_digest(member: dict, events: dict) -> str:
    lines = [f"ملخص ECPC 2027 اليومي — {member['name']} 👋"]

    sections = [
        ("new_tasks", "🆕 مهام أُسندت إليك اليوم"),
        ("due_tomorrow", "⏰ مواعيدها غدًا"),
        ("overdue", "🔴 مهام تحولت إلى متأخرة"),
    ]

    for key, heading in sections:
        items = events.get(key, [])
        if not items:
            continue
        lines.extend(["", f"{heading} ({len(items)}):"])
        for task in items[:12]:
            deadline = f" — {task['deadline']}" if task.get("deadline") else ""
            lines.append(f"• {task['name']}{deadline}")
        if len(items) > 12:
            lines.append(f"• ومهام أخرى عددها {len(items) - 12}")

    if events.get("unsolved_today"):
        lines.extend([
            "",
            "❌ لم يتم رصد حل Accepted على Codeforces اليوم.",
            "حافظ على الاستمرارية وراجع صفحة تقدمك.",
        ])

    handle = member.get("handle", "")
    profile_url = f"{SITE_BASE_URL}/?handle={urllib.parse.quote(handle)}"
    lines.extend(["", f"🔗 صفحتك: {profile_url}"])
    return "\n".join(lines)[:3900]


def build_coach_report(
    today_iso: str,
    time_str: str,
    solved_lines: list[str],
    excused_lines: list[str],
    unsolved_lines: list[str],
    unknown_lines: list[str],
    due_lines: list[str],
    overdue_lines: list[str],
    trainee_digests_sent: int,
) -> str:
    parts = [
        f"تقرير ECPC 2027 اليومي — {today_iso}",
        f"🕒 توقيت القاهرة: {time_str}",
        "",
        f"✅ حلّوا اليوم ({len(solved_lines)}):",
        "\n".join(solved_lines) if solved_lines else "لا يوجد.",
        "",
        f"🟡 أعذار اليوم ({len(excused_lines)}):",
        "\n".join(excused_lines) if excused_lines else "لا يوجد.",
        "",
        f"❌ لم يحلّوا بدون عذر ({len(unsolved_lines)}):",
        "\n".join(unsolved_lines) if unsolved_lines else "لا يوجد.",
        "",
        f"⚪ تعذر التحقق من Codeforces ({len(unknown_lines)}):",
        "\n".join(unknown_lines) if unknown_lines else "لا يوجد.",
        "",
        f"⏳ مواعيد اليوم وغدًا ({len(due_lines)}):",
        "\n".join(due_lines) if due_lines else "لا يوجد.",
        "",
        f"🔴 مهام متأخرة ({len(overdue_lines)}):",
        "\n".join(overdue_lines) if overdue_lines else "لا يوجد.",
        "",
        f"📩 ملخصات المتدربين المرسلة: {trainee_digests_sent}",
    ]
    return "\n".join(parts)[:3900]


# ================= اكتشاف المهام والمستلمين =================
def get_task_title(properties: dict) -> str:
    for prop in properties.values():
        if prop.get("type") == "title":
            value = get_text(prop)
            if value:
                return value
    return get_text(properties.get("Name")) or "مهمة بدون اسم"


def build_task_records(task_pages: list, members: list, teams_map: dict) -> dict:
    members_by_team = {}
    for member in members:
        for team_id in member["team_ids"]:
            members_by_team.setdefault(team_id, []).append(member["id"])

    task_records = {}
    known_member_ids = {member["id"] for member in members}

    for page in task_pages:
        props = page.get("properties", {})
        member_ids = get_relation_ids(props.get("Member"))
        team_ids = get_relation_ids(props.get("Team"))

        if len(member_ids) == 1 and not team_ids:
            if member_ids[0] not in known_member_ids:
                continue
            recipient_ids = [member_ids[0]]
            scope = "individual"
        elif len(team_ids) == 1 and not member_ids:
            recipient_ids = members_by_team.get(team_ids[0], [])
            scope = "shared"
        else:
            # Ignore malformed or ambiguous relations, matching the platform API.
            continue

        task = {
            "id": page["id"],
            "name": get_task_title(props),
            "category": get_text(props.get("Category")) or "عام",
            "url": get_text(props.get("Custom URL")) or get_text(props.get("URL")),
            "priority": get_text(props.get("Priority")) or "Maybe Useful",
            "deadline": get_date(props.get("Deadline")),
            "check": get_checkbox(props.get("Check")),
            "created_date": (page.get("created_time") or "")[:10],
            "scope": scope,
            "team_id": team_ids[0] if team_ids else "",
        }
        task_records[task["id"]] = {"task": task, "recipients": recipient_ids}

    return task_records


def make_event_key(event_type: str, task_id: str, recipient_id: str, version: str = "") -> str:
    raw = "|".join((event_type, task_id, recipient_id, version))
    return stable_hash(raw)


def add_event(events_by_member: dict, hashes_by_member: dict, member_id: str,
              event_type: str, task: dict | None, event_hash: str) -> None:
    events_by_member.setdefault(member_id, {
        "new_tasks": [],
        "due_tomorrow": [],
        "overdue": [],
        "unsolved_today": False,
    })
    hashes_by_member.setdefault(member_id, set()).add(event_hash)
    if task is not None:
        events_by_member[member_id][event_type].append(task)
    else:
        events_by_member[member_id]["unsolved_today"] = True


# ================= التنفيذ الرئيسي =================
def main():
    if not NOTION_TOKEN:
        raise ValueError("NOTION_TOKEN environment variable is missing.")

    now = datetime.now(CAIRO_TZ)
    today_iso = now.strftime("%Y-%m-%d")
    tomorrow_iso = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    yesterday_iso = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    time_str = now.strftime("%H:%M")

    # Two UTC cron entries cover Cairo winter/summer time.
    # Scheduled delivery is allowed only during the 21:00 Cairo hour.
    scheduled_delivery_window = EVENT_NAME != "schedule" or now.hour == 21
    trainee_delivery_enabled = SEND_REMINDERS and scheduled_delivery_window
    coach_report_enabled = SEND_COACH_REPORT and scheduled_delivery_window

    state = load_state()
    prune_state(state, today_iso)

    # 1. Teams
    teams_map = {}
    for page in notion_query_all(TEAMS_DB_ID):
        props = page.get("properties", {})
        team_name = ""
        for prop in props.values():
            if prop.get("type") == "title":
                team_name = get_text(prop)
                break
        teams_map[page["id"]] = {
            "name": team_name,
            "plan": get_text(props.get("Plan")) or "غير محدد",
        }

    # 2. Today's excuses
    excuses_by_member = {}
    excuses_by_identity = {}
    for page in notion_query_all(EXCUSES_DB_ID):
        props = page.get("properties", {})
        if get_date(props.get("Date")) != today_iso:
            continue

        reason = (
            get_text(props.get("Excuse Reason"))
            or get_text(props.get("Reason"))
            or get_text(props.get("Name"))
            or "عذر مسجل"
        )
        for member_id in get_relation_ids(props.get("Member")):
            excuses_by_member[member_id] = reason

        legacy_identity = (
            get_text(props.get("Name")) or get_text(props.get("Handle"))
        ).lower()
        if legacy_identity:
            excuses_by_identity[legacy_identity] = reason

    # 3. Members
    members = []
    for page in notion_query_all(MEMBERS_DB_ID):
        props = page.get("properties", {})
        team_ids = get_relation_ids(props.get("Team"))
        team_info = teams_map.get(team_ids[0], {}) if team_ids else {}
        members.append({
            "id": page["id"],
            "name": get_text(props.get("Name")) or "متدرب",
            "handle": get_text(props.get("Handle")),
            "telegram_id": get_text(props.get("Telegram ID")),
            "streak": get_number(props.get("Streak")),
            "solved_today": get_checkbox(props.get("Solved Today?")),
            "team_ids": team_ids,
            "team": team_info.get("name") or "بدون فريق",
            "plan": get_text(props.get("Plan")) or team_info.get("plan") or "غير محدد",
        })
    # 4. All task scopes, including shared team tasks and tasks without deadlines.
    task_pages = notion_query_all(TASKS_DB_ID)
    task_records = build_task_records(task_pages, members, teams_map)

    # Keep only the individual pending tasks needed for the coach's due-date report.
    tasks_by_member = {}
    for record in task_records.values():
        task = record["task"]
        if task["scope"] == "individual" and not task["check"] and task["deadline"]:
            member_id = record["recipients"][0]
            tasks_by_member.setdefault(member_id, []).append(task)

    # 5. Daily Codeforces status and coach report data.
    solved_lines, excused_lines, unsolved_lines, unknown_lines = [], [], [], []
    due_lines, overdue_lines = [], []
    solved_status = {}

    for member in members:
        mid = member["id"]
        solved, verified_streak = fetch_codeforces_activity(member["handle"], today_iso)
        solved_status[mid] = solved
        if solved is not None and verified_streak is not None:
            update_member_activity(
                mid, solved, verified_streak,
                member["solved_today"], member["streak"],
            )
            member["solved_today"] = solved
            member["streak"] = verified_streak
        if member["handle"]:
            time.sleep(0.5)

        excuse = (
            excuses_by_member.get(mid)
            or excuses_by_identity.get(member["handle"].lower())
            or excuses_by_identity.get(member["name"].lower())
        )
        member_tasks = tasks_by_member.get(mid, [])
        if solved is True:
            solved_lines.append(f"✅ {member['name']} ({member['team']} | 🔥 {member['streak']})")
        elif excuse:
            excused_lines.append(f"🟡 {member['name']} ({member['team']} | 🔥 {member['streak']}) — {excuse}")
        elif solved is False:
            unsolved_lines.append(f"❌ {member['name']} ({member['team']} | 🔥 {member['streak']}) — لا يوجد عذر")
        else:
            unknown_lines.append(f"⚪ {member['name']} ({member['team']}) — تعذر التحقق")

        for task in member_tasks:
            deadline = task["deadline"]
            if deadline < today_iso:
                overdue_lines.append(f"- {member['name']}: {task['name']} (الديدلاين: {deadline})")
            elif today_iso <= deadline <= tomorrow_iso:
                due_lines.append(f"- {member['name']}: {task['name']} (الديدلاين: {deadline})")

    # Include shared tasks once in the coach report, not once per teammate.
    for record in task_records.values():
        task = record["task"]
        if task["scope"] != "shared" or task["check"] or not task["deadline"]:
            continue
        deadline = task["deadline"]
        team_name = teams_map.get(task["team_id"], {}).get("name") or "فريق"
        if deadline < today_iso:
            overdue_lines.append(f"- {team_name} (مهمة مشتركة): {task['name']} (الديدلاين: {deadline})")
        elif today_iso <= deadline <= tomorrow_iso:
            due_lines.append(f"- {team_name} (مهمة مشتركة): {task['name']} (الديدلاين: {deadline})")

    if not trainee_delivery_enabled and not coach_report_enabled:
        print(
            f"Data sync completed without sending. event={EVENT_NAME}, "
            f"cairo_time={time_str}, "
            f"trainee_delivery_enabled={trainee_delivery_enabled}, "
            f"coach_report_enabled={coach_report_enabled}"
        )
        return

    digests_sent = 0
    processed_event_hashes = {}
    if trainee_delivery_enabled:
        # 6. Discover events for a single daily digest per trainee.
        events_by_member = {}
        hashes_by_member = {}
        current_assignments = {}
        current_overdue = {}
        overdue_transition_members = {}

        for task_id, record in task_records.items():
            task = record["task"]
            recipients = record["recipients"]
            task_hash = stable_hash(task_id)
            current_recipient_hashes = sorted(stable_hash(mid) for mid in recipients)
            current_assignments[task_hash] = current_recipient_hashes

            previous_recipients = set(state["task_assignments"].get(task_hash, []))
            for mid in recipients:
                recipient_hash = stable_hash(mid)
                is_new_assignment = (
                    recipient_hash not in previous_recipients
                    if state["initialized"]
                    else task["created_date"] == today_iso
                )
                if is_new_assignment:
                    event_hash = make_event_key("new_task", task_id, mid, today_iso)
                    if event_hash not in state["sent_events"]:
                        add_event(events_by_member, hashes_by_member, mid,
                                  "new_tasks", task, event_hash)

                deadline = task["deadline"]
                overdue_state_key = stable_hash(f"{task_id}|{mid}")
                is_overdue = bool(not task["check"] and deadline and deadline < today_iso)
                was_overdue = bool(state["task_overdue"].get(overdue_state_key, False))
                current_overdue[overdue_state_key] = is_overdue

                if is_overdue and not was_overdue:
                    # On the first activation, only alert tasks that became overdue
                    # yesterday; older overdue tasks are treated as baseline.
                    if state["initialized"] or deadline == yesterday_iso:
                        event_hash = make_event_key("overdue", task_id, mid, today_iso)
                        if event_hash not in state["sent_events"]:
                            add_event(events_by_member, hashes_by_member, mid,
                                      "overdue", task, event_hash)
                            overdue_transition_members[overdue_state_key] = mid

                if task["check"]:
                    continue

                if deadline == tomorrow_iso:
                    event_hash = make_event_key("due_tomorrow", task_id, mid, deadline)
                    if event_hash not in state["sent_events"]:
                        add_event(events_by_member, hashes_by_member, mid,
                                  "due_tomorrow", task, event_hash)

        # 7. Add the 9pm Codeforces event only when verification is definitive.
        for member in members:
            mid = member["id"]
            if solved_status.get(mid) is False:
                event_hash = make_event_key("unsolved", today_iso, mid, today_iso)
                if event_hash not in state["sent_events"]:
                    add_event(events_by_member, hashes_by_member, mid,
                              "unsolved_today", None, event_hash)

        # 8. One combined Telegram digest per trainee; excuses suppress the entire digest.
        failed_digest_members = set()
        for member in members:
            mid = member["id"]
            events = events_by_member.get(mid)
            if not events:
                continue

            excuse = (
                excuses_by_member.get(mid)
                or excuses_by_identity.get(member["handle"].lower())
                or excuses_by_identity.get(member["name"].lower())
            )
            event_hashes = hashes_by_member.get(mid, set())

            if excuse:
                for event_hash in event_hashes:
                    processed_event_hashes[event_hash] = {
                        "date": today_iso,
                        "status": "suppressed_excuse",
                    }
                continue

            if not member["telegram_id"]:
                for event_hash in event_hashes:
                    processed_event_hashes[event_hash] = {
                        "date": today_iso,
                        "status": "skipped_no_telegram",
                    }
                continue

            message = build_trainee_digest(member, events)
            if send_telegram_message(member["telegram_id"], message):
                digests_sent += 1
                for event_hash in event_hashes:
                    processed_event_hashes[event_hash] = {
                        "date": today_iso,
                        "status": "sent",
                    }
            else:
                failed_digest_members.add(mid)
                print(f"Digest delivery failed for member_hash={stable_hash(mid)}.")

        state["sent_events"].update(processed_event_hashes)

        # Rebuild the assignment snapshot from live tasks; deleted tasks disappear.
        # Keep newly-added recipients out when their digest failed, so the next
        # scheduled run can rediscover and retry their new-assignment event.
        state["task_assignments"] = {}
        for task_id, record in task_records.items():
            task_hash = stable_hash(task_id)
            previous = set(state["task_assignments"].get(task_hash, []))
            current = set(current_assignments.get(task_hash, []))
            failed_new_recipients = {
                stable_hash(mid)
                for mid in record["recipients"]
                if mid in failed_digest_members and stable_hash(mid) not in previous
            }
            state["task_assignments"][task_hash] = sorted(current - failed_new_recipients)

        next_overdue_state = {}
        for state_key, is_overdue in current_overdue.items():
            member_id = overdue_transition_members.get(state_key)
            was_overdue = bool(state["task_overdue"].get(state_key, False))
            if is_overdue and member_id in failed_digest_members and not was_overdue:
                next_overdue_state[state_key] = False
            else:
                next_overdue_state[state_key] = is_overdue
        state["task_overdue"] = next_overdue_state
        state["initialized"] = True

    # 9. One coach report per Cairo date.
    coach_report_sent = False
    coach_report_skipped_duplicate = (
        coach_report_enabled and today_iso in state["coach_report_dates"]
    )
    if coach_report_enabled and not coach_report_skipped_duplicate:
        report = build_coach_report(
            today_iso, time_str, solved_lines, excused_lines,
            unsolved_lines, unknown_lines, due_lines, overdue_lines,
            digests_sent,
        )
        coach_report_sent = send_telegram_message(TELEGRAM_CHAT_ID, report)
        if coach_report_sent:
            state["coach_report_dates"].append(today_iso)

    save_state(state)

    print(
        "Daily notification digest completed: "
        f"trainee_digests_sent={digests_sent}, "
        f"coach_report_sent={coach_report_sent}, "
        f"coach_report_skipped_duplicate={coach_report_skipped_duplicate}, "
        f"events_recorded={len(processed_event_hashes)}, "
        f"cairo_date={today_iso}, cairo_time={time_str}"
    )


if __name__ == "__main__":
    main()
