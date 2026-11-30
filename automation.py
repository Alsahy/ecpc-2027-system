import html
import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

# =========================================================
# الإعدادات والـ Environment Variables
# =========================================================
CAIRO_TZ = ZoneInfo("Africa/Cairo")
NOTION_VERSION = "2022-06-28"
DB_IDS_PATH = Path("db_ids.json")
OUTPUT_JSON_PATH = Path("data.json")

NOTION_TOKEN = os.environ["NOTION_TOKEN"].strip()
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"].strip()
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"].strip()

NOTION_HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": NOTION_VERSION,
    "Content-Type": "application/json",
}


# =========================================================
# تحميل معرفات قواعد البيانات من db_ids.json
# =========================================================
def load_db_ids(path: Path) -> dict[str, str]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


# =========================================================
# دوال Notion API المساعدة
# =========================================================
def query_notion_database(database_id: str, filter_payload: dict | None = None) -> list[dict]:
    url = f"https://api.notion.com/v1/databases/{database_id}/query"
    results: list[dict] = []
    has_more = True
    next_cursor = None

    while has_more:
        payload: dict = {}
        if filter_payload:
            payload["filter"] = filter_payload
        if next_cursor:
            payload["start_cursor"] = next_cursor

        resp = requests.post(url, headers=NOTION_HEADERS, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        results.extend(data.get("results", []))
        has_more = data.get("has_more", False)
        next_cursor = data.get("next_cursor")
        time.sleep(0.35)

    return results


def update_notion_page(page_id: str, properties: dict) -> None:
    url = f"https://api.notion.com/v1/pages/{page_id}"
    resp = requests.patch(url, headers=NOTION_HEADERS, json={"properties": properties}, timeout=30)
    resp.raise_for_status()
    time.sleep(0.35)


def extract_title(prop: dict | None) -> str:
    if not prop or prop.get("type") != "title":
        return ""
    return "".join(part.get("plain_text", "") for part in prop.get("title", [])).strip()


def extract_rich_text(prop: dict | None) -> str:
    if not prop or prop.get("type") != "rich_text":
        return ""
    return "".join(part.get("plain_text", "") for part in prop.get("rich_text", [])).strip()


def extract_select(prop: dict | None) -> str:
    if not prop or prop.get("type") != "select":
        return ""
    sel = prop.get("select")
    return sel.get("name", "").strip() if sel else ""


def extract_checkbox(prop: dict | None) -> bool:
    if not prop or prop.get("type") != "checkbox":
        return False
    return bool(prop.get("checkbox", False))


def extract_date_raw(prop: dict | None) -> str:
    if not prop or prop.get("type") != "date":
        return ""
    d = prop.get("date")
    if not d or not d.get("start"):
        return ""
    return str(d["start"]).strip()


def extract_relation_ids(prop: dict | None) -> list[str]:
    if not prop or prop.get("type") != "relation":
        return []
    return [item["id"] for item in prop.get("relation", []) if "id" in item]


def extract_rollup_value(prop: dict | None) -> str:
    if not prop or prop.get("type") != "rollup":
        return ""
    rollup = prop.get("rollup", {})
    r_type = rollup.get("type")

    if r_type == "array":
        for item in rollup.get("array", []):
            item_type = item.get("type")
            if item_type == "select" and item.get("select"):
                return item["select"].get("name", "").strip()
            if item_type == "url" and item.get("url"):
                return item["url"].strip()
            if item_type == "rich_text":
                txt = "".join(p.get("plain_text", "") for p in item.get("rich_text", [])).strip()
                if txt:
                    return txt
            if item_type == "title":
                txt = "".join(p.get("plain_text", "") for p in item.get("title", [])).strip()
                if txt:
                    return txt
    elif r_type == "string":
        return (rollup.get("string") or "").strip()

    return ""


# =========================================================
# دوال التوقيت والديدلاين (توقيت القاهرة)
# =========================================================
def parse_deadline_cairo(raw_date: str) -> tuple[datetime, bool]:
    if "T" in raw_date:
        normalized = raw_date.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=CAIRO_TZ)
        else:
            dt = dt.astimezone(CAIRO_TZ)
        return dt, False

    dt_date = datetime.strptime(raw_date[:10], "%Y-%m-%d").replace(
        hour=23, minute=59, second=59, tzinfo=CAIRO_TZ
    )
    return dt_date, True


# =========================================================
# دوال Codeforces API
# =========================================================
def fetch_cf_solved_dates(handle: str) -> tuple[set[str], str | None]:
    if not handle:
        return set(), "No Codeforces handle"

    url = f"https://codeforces.com/api/user.status?handle={handle}&from=1&count=300"
    try:
        resp = requests.get(url, timeout=20)
        data = resp.json()
        if resp.status_code != 200 or data.get("status") != "OK":
            comment = data.get("comment", f"HTTP {resp.status_code}")
            return set(), f"CF API Error ({handle}): {comment}"

        solved_dates: set[str] = set()
        for sub in data.get("result", []):
            if sub.get("verdict") == "OK" and "creationTimeSeconds" in sub:
                dt_cairo = datetime.fromtimestamp(sub["creationTimeSeconds"], tz=CAIRO_TZ)
                solved_dates.add(dt_cairo.strftime("%Y-%m-%d"))

        time.sleep(0.5)
        return solved_dates, None
    except Exception as exc:
        return set(), f"CF Request Failed ({handle}): {exc}"


def calculate_streak(today_dt: datetime, solved_dates: set[str], excused_dates: set[str]) -> int:
    active_dates = solved_dates | excused_dates
    today_str = today_dt.strftime("%Y-%m-%d")

    cursor = today_dt if today_str in active_dates else (today_dt - timedelta(days=1))

    streak = 0
    while cursor.strftime("%Y-%m-%d") in active_dates:
        streak += 1
        cursor -= timedelta(days=1)

    return streak


# =========================================================
# إرسال تقرير Telegram للكوتش فقط
# =========================================================
def send_telegram_message(text: str) -> None:
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    max_len = 4000
    chunks = [text[i : i + max_len] for i in range(0, len(text), max_len)]

    for chunk in chunks:
        payload = {
            "chat_id": TELEGRAM_CHAT_ID,
            "text": chunk,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        resp = requests.post(url, json=payload, timeout=20)
        resp.raise_for_status()
        time.sleep(0.3)


# =========================================================
# المنطق الرئيسي للنظام
# =========================================================
def main() -> None:
    db_ids = load_db_ids(DB_IDS_PATH)
    teams_db_id = db_ids["Teams DB"]
    members_db_id = db_ids["Members DB"]
    tasks_db_id = db_ids["Tasks Tracking DB"]
    excuses_db_id = db_ids["Daily Excuses DB"]

    now_cairo = datetime.now(CAIRO_TZ)
    today_str = now_cairo.strftime("%Y-%m-%d")
    last_updated_str = now_cairo.strftime("%Y-%m-%d %H:%M (Cairo)")

    # 1. قراءة الفرق (Teams DB)
    teams_map: dict[str, dict[str, str]] = {}
    for page in query_notion_database(teams_db_id):
        props = page["properties"]
        teams_map[page["id"]] = {
            "name": extract_title(props.get("Team Name")),
            "plan": extract_select(props.get("Plan")),
        }

    # 2. قراءة المتدربين (Members DB)
    members_by_id: dict[str, dict] = {}
    for page in query_notion_database(members_db_id):
        props = page["properties"]
        member_id = page["id"]
        team_ids = extract_relation_ids(props.get("Team"))
        team_info = teams_map.get(team_ids[0], {}) if team_ids else {}

        members_by_id[member_id] = {
            "page_id": member_id,
            "name": extract_title(props.get("Name")),
            "handle": extract_rich_text(props.get("Codeforces Handle")),
            "team": team_info.get("name", ""),
            "plan": team_info.get("plan", ""),
            "solved_today": False,
            "streak": 0,
            "excused_dates": set(),
            "excuse_reason_today": "",
            "tasks": [],
            "completed_tasks": [],
            "tasks_meta": [],
        }

    # 3. قراءة الأعذار اليومية (Daily Excuses DB)
    for page in query_notion_database(excuses_db_id):
        props = page["properties"]
        raw_date = extract_date_raw(props.get("Date"))
        excuse_date = raw_date[:10] if raw_date else ""
        reason = extract_rich_text(props.get("Excuse Reason"))
        member_rel_ids = extract_relation_ids(props.get("Member"))

        if not excuse_date or not member_rel_ids:
            continue

        for m_id in member_rel_ids:
            if m_id in members_by_id:
                members_by_id[m_id]["excused_dates"].add(excuse_date)
                if excuse_date == today_str:
                    members_by_id[m_id]["excuse_reason_today"] = reason

    # 4. قراءة المهام (Tasks Tracking DB) — المفتوحة بديدلاين + أرشيف المكتملة
    for page in query_notion_database(tasks_db_id):
        props = page["properties"]
        is_checked = extract_checkbox(props.get("Check"))
        raw_deadline = extract_date_raw(props.get("Deadline"))
        member_rel_ids = extract_relation_ids(props.get("Member"))

        if not member_rel_ids:
            continue

        deadline_date_str = raw_deadline[:10] if raw_deadline else ""

        task_obj = {
            "id": page["id"],
            "name": extract_title(props.get("Task Name")),
            "category": extract_rollup_value(props.get("Category")),
            "url": extract_rollup_value(props.get("URL")),
            "priority": extract_select(props.get("Priority")) or "Maybe Useful",
            "deadline": deadline_date_str,
            "check": is_checked,
        }

        if is_checked:
            for m_id in member_rel_ids:
                if m_id in members_by_id:
                    members_by_id[m_id]["completed_tasks"].append(task_obj)
            continue

        if not raw_deadline:
            continue

        deadline_dt, _ = parse_deadline_cairo(raw_deadline)

        for m_id in member_rel_ids:
            if m_id in members_by_id:
                members_by_id[m_id]["tasks"].append(task_obj)
                members_by_id[m_id]["tasks_meta"].append(
                    {
                        "name": task_obj["name"],
                        "deadline_str": deadline_date_str,
                        "deadline_dt": deadline_dt,
                    }
                )

    # 5. فحص Codeforces وتحديث Notion وتجهيز بيانات data.json
    cf_errors: list[str] = []
    widget_records: list[dict] = []

    for m_id, member in members_by_id.items():
        solved_dates, cf_err = fetch_cf_solved_dates(member["handle"])
        if cf_err:
            cf_errors.append(cf_err)

        solved_today = today_str in solved_dates
        streak = calculate_streak(now_cairo, solved_dates, member["excused_dates"])

        member["solved_today"] = solved_today
        member["streak"] = streak

        update_notion_page(
            m_id,
            {
                "Solved Today?": {"checkbox": solved_today},
                "Streak": {"number": streak},
            },
        )

        widget_records.append(
            {
                "id": m_id,
                "last_updated": last_updated_str,
                "name": member["name"],
                "handle": member["handle"],
                "team": member["team"],
                "plan": member["plan"],
                "solved_today": solved_today,
                "streak": streak,
                "tasks": member["tasks"],
                "completed_tasks": member["completed_tasks"],
            }
        )

    output_payload = widget_records[0] if len(widget_records) == 1 else widget_records
    OUTPUT_JSON_PATH.write_text(
        json.dumps(output_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 6. بناء وإرسال التقرير اليومي المدمج عبر Telegram للكوتش فقط
    solved_lines: list[str] = []
    excused_lines: list[str] = []
    missed_lines: list[str] = []
    due_soon_lines: list[str] = []
    overdue_lines: list[str] = []

    for member in members_by_id.values():
        safe_name = html.escape(member["name"] or "بدون اسم")
        safe_team = html.escape(member["team"] or "غير محدد")
        label = f"<b>{safe_name}</b> ({safe_team} | 🔥 {member['streak']})"

        if member["solved_today"]:
            solved_lines.append(f"✅ {label}")
        elif today_str in member["excused_dates"]:
            excuse_txt = html.escape(member["excuse_reason_today"] or "بدون سبب")
            excused_lines.append(f"🟡 {label} — <i>{excuse_txt}</i>")
        else:
            missed_lines.append(f"❌ {label} — لا يوجد عذر")

        for t_meta in member["tasks_meta"]:
            safe_task = html.escape(t_meta["name"] or "مهمة بدون اسم")
            remaining = t_meta["deadline_dt"] - now_cairo

            if remaining < timedelta(0):
                overdue_lines.append(
                    f"• <b>{safe_name}</b>: {safe_task} (الديدلاين: {t_meta['deadline_str']})"
                )
            elif remaining <= timedelta(hours=24):
                due_soon_lines.append(
                    f"• <b>{safe_name}</b>: {safe_task} (الديدلاين: {t_meta['deadline_str']})"
                )

    report_lines = [
        f"📊 <b>تقرير ECPC 2027 اليومي — {today_str}</b>",
        f"🕒 توقيت القاهرة: {now_cairo.strftime('%H:%M')}",
        "",
        f"✅ <b>حلّوا اليوم ({len(solved_lines)}):</b>",
        *(solved_lines or ["لا يوجد."]),
        "",
        f"🟡 <b>أعذار اليوم ({len(excused_lines)}):</b>",
        *(excused_lines or ["لا يوجد."]),
        "",
        f"❌ <b>لم يحلّوا بدون عذر ({len(missed_lines)}):</b>",
        *(missed_lines or ["ممتاز! الكل ملتزم."]),
        "",
        f"⏳ <b>مهام متبقي عليها 24 ساعة أو أقل ({len(due_soon_lines)}):</b>",
        *(due_soon_lines or ["لا يوجد."]),
        "",
        f"🔴 <b>مهام متأخرة Overdue ({len(overdue_lines)}):</b>",
        *(overdue_lines or ["لا يوجد."]),
    ]

    if cf_errors:
        safe_errors = [f"• {html.escape(err)}" for err in cf_errors]
        report_lines.extend(["", "⚙️ <b>تنبيهات Codeforces API:</b>", *safe_errors])

    send_telegram_message("\n".join(report_lines))


if __name__ == "__main__":
    main()
