import json
import os
import re
import secrets
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import requests

# =========================================================
# الإعدادات والمتغيرات البيئية (تُقرأ من GitHub Secrets)
# =========================================================
CAIRO_TZ = ZoneInfo("Africa/Cairo")
NOTION_VERSION = "2022-06-28"

NOTION_TOKEN = os.environ["NOTION_TOKEN"].strip()
TEAMS_DB_ID = os.environ["TEAMS_DB_ID"].strip()
MEMBERS_DB_ID = os.environ["MEMBERS_DB_ID"].strip()
TASKS_DB_ID = os.environ["TASKS_DB_ID"].strip()
EXCUSES_DB_ID = os.environ["EXCUSES_DB_ID"].strip()
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"].strip()
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"].strip()
WIDGET_BASE_URL = os.environ["WIDGET_BASE_URL"].strip().rstrip("/")
SEND_TELEGRAM_REPORT = os.environ.get("SEND_TELEGRAM_REPORT", "true").lower() == "true"

DATA_DIR = Path("data")
DATA_DIR.mkdir(exist_ok=True)

NOTION_HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": NOTION_VERSION,
    "Content-Type": "application/json",
}


# =========================================================
# دوال Notion API المساعدة
# =========================================================
def query_notion_database(database_id: str, filter_payload: dict | None = None) -> list[dict]:
    url = f"https://api.notion.com/v1/databases/{database_id}/query"
    results = []
    has_more = True
    next_cursor = None

    while has_more:
        payload = {}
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


def extract_url(prop: dict | None) -> str:
    if not prop or prop.get("type") != "url":
        return ""
    return (prop.get("url") or "").strip()


def extract_checkbox(prop: dict | None) -> bool:
    if not prop or prop.get("type") != "checkbox":
        return False
    return bool(prop.get("checkbox", False))


def extract_date(prop: dict | None) -> str:
    if not prop or prop.get("type") != "date":
        return ""
    d = prop.get("date")
    if not d or not d.get("start"):
        return ""
    return d["start"][:10]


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


def extract_widget_id(widget_url: str) -> str:
    if not widget_url:
        return ""
    parsed = urlparse(widget_url)
    qs = parse_qs(parsed.query)
    raw_id = (qs.get("id") or [""])[0].strip()
    if raw_id and re.match(r"^[a-zA-Z0-9_-]+$", raw_id):
        return raw_id
    return ""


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

        solved_dates = set()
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

    if today_str in active_dates:
        cursor = today_dt
    else:
        cursor = today_dt - timedelta(days=1)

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
    now_cairo = datetime.now(CAIRO_TZ)
    today_str = now_cairo.strftime("%Y-%m-%d")
    last_updated_str = now_cairo.strftime("%Y-%m-%d %H:%M (Cairo)")

    # 1. جلب الفرق (Teams DB)
    teams_map: dict[str, dict] = {}
    for page in query_notion_database(TEAMS_DB_ID):
        props = page["properties"]
        teams_map[page["id"]] = {
            "name": extract_title(props.get("Team Name")),
            "plan": extract_select(props.get("Plan")),
        }

    # 2. جلب المتدربين (Members DB)
    members_by_id: dict[str, dict] = {}
    handle_to_member_id: dict[str, str] = {}

    for page in query_notion_database(MEMBERS_DB_ID):
        props = page["properties"]
        member_id = page["id"]
        name = extract_title(props.get("Name"))
        handle = extract_rich_text(props.get("Codeforces Handle"))
        team_ids = extract_relation_ids(props.get("Team"))
        team_info = teams_map.get(team_ids[0], {}) if team_ids else {}
        widget_url = extract_url(props.get("Widget URL"))

        members_by_id[member_id] = {
            "page_id": member_id,
            "name": name,
            "handle": handle,
            "team": team_info.get("name", "غير محدد"),
            "plan": team_info.get("plan", "غير محدد"),
            "widget_url": widget_url,
            "solved_today": False,
            "streak": 0,
            "excused_dates": set(),
            "excuse_reason_today": "",
            "tasks": [],
        }

        if handle:
            handle_to_member_id[handle.lower()] = member_id

    # 3. جلب الأعذار (Daily Excuses DB) وربط غير المربوط تلقائياً
    unmatched_excuses: list[str] = []
    for page in query_notion_database(EXCUSES_DB_ID):
        props = page["properties"]
        excuse_page_id = page["id"]
        excuse_date = extract_date(props.get("Date"))
        reason = extract_rich_text(props.get("Excuse Reason"))
        member_rel_ids = extract_relation_ids(props.get("Member"))
        handle_title = extract_title(props.get("Codeforces Handle"))

        linked_member_id = member_rel_ids[0] if member_rel_ids else ""

        if not linked_member_id and handle_title:
            matched_id = handle_to_member_id.get(handle_title.strip().lower())
            if matched_id:
                update_notion_page(
                    excuse_page_id,
                    {"Member": {"relation": [{"id": matched_id}]}},
                )
                linked_member_id = matched_id
            else:
                unmatched_excuses.append(
                    f"• <code>{handle_title}</code> ({excuse_date or 'بدون تاريخ'}): {reason}"
                )

        if linked_member_id and linked_member_id in members_by_id and excuse_date:
            members_by_id[linked_member_id]["excused_dates"].add(excuse_date)
            if excuse_date == today_str:
                members_by_id[linked_member_id]["excuse_reason_today"] = reason

    # 4. جلب المهام (Tasks Tracking DB)
    for page in query_notion_database(TASKS_DB_ID):
        props = page["properties"]
        member_rel_ids = extract_relation_ids(props.get("Member"))
        if not member_rel_ids:
            continue

        task_obj = {
            "name": extract_title(props.get("Task Name")),
            "category": extract_rollup_value(props.get("Category")),
            "url": extract_rollup_value(props.get("URL")),
            "priority": extract_select(props.get("Priority")) or "Maybe Useful",
            "deadline": extract_date(props.get("Deadline")),
            "check": extract_checkbox(props.get("Check")),
        }

        for m_id in member_rel_ids:
            if m_id in members_by_id:
                members_by_id[m_id]["tasks"].append(task_obj)

    # 5. فحص Codeforces، تحديث Notion، وتوليد ملفات JSON المنفصلة
    cf_errors: list[str] = []
    active_widget_files: set[str] = set()

    for m_id, member in members_by_id.items():
        solved_dates, cf_err = fetch_cf_solved_dates(member["handle"])
        if cf_err:
            cf_errors.append(cf_err)

        solved_today = today_str in solved_dates
        streak = calculate_streak(now_cairo, solved_dates, member["excused_dates"])

        member["solved_today"] = solved_today
        member["streak"] = streak

        # التأكد من وجود كود سري للـ Widget وتحديثه في Notion إذا كان فارغاً
        widget_id = extract_widget_id(member["widget_url"])
        notion_updates = {
            "Solved Today?": {"checkbox": solved_today},
            "Streak": {"number": streak},
        }

        if not widget_id:
            widget_id = secrets.token_hex(6)
            new_widget_url = f"{WIDGET_BASE_URL}/?id={widget_id}"
            member["widget_url"] = new_widget_url
            notion_updates["Widget URL"] = {"url": new_widget_url}

        update_notion_page(m_id, notion_updates)

        # حفظ ملف JSON الخاص بالمتدرب فقط
        file_name = f"{widget_id}.json"
        active_widget_files.add(file_name)
        widget_payload = {
            "last_updated": last_updated_str,
            "name": member["name"],
            "handle": member["handle"],
            "team": member["team"],
            "plan": member["plan"],
            "solved_today": solved_today,
            "streak": streak,
            "tasks": member["tasks"],
        }
        (DATA_DIR / file_name).write_text(
            json.dumps(widget_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    # تنظيف أي ملفات قديمة لم تعد مرتبطة بمتدرب (مثل ملف التجربة)
    for existing_file in DATA_DIR.glob("*.json"):
        if existing_file.name not in active_widget_files:
            existing_file.unlink()

    # 6. بناء وإرسال تقرير Telegram للكوتش فقط
    if SEND_TELEGRAM_REPORT:
        solved_list = []
        excused_list = []
        missed_list = []
        overdue_alerts = []

        for member in members_by_id.values():
            label = f"<b>{member['name']}</b> ({member['team']} | 🔥 {member['streak']})"
            if member["solved_today"]:
                solved_list.append(f"✅ {label}")
            elif today_str in member["excused_dates"]:
                reason_txt = member["excuse_reason_today"] or "بدون سبب"
                excused_list.append(f"🟡 {label} — <i>{reason_txt}</i>")
            else:
                missed_list.append(f"❌ {label}")

            overdue_count = sum(
                1
                for t in member["tasks"]
                if not t["check"] and t["deadline"] and t["deadline"] < today_str
            )
            if overdue_count > 0:
                overdue_alerts.append(f"🔴 <b>{member['name']}</b>: {overdue_count} مهام متأخرة")

        lines = [
            f"📊 <b>تقرير ECPC 2027 اليومي — {today_str}</b>",
            f"🕒 توقيت القاهرة: {now_cairo.strftime('%H:%M')}",
            "",
            f"✅ <b>حلّوا اليوم ({len(solved_list)}):</b>",
            *(solved_list or ["لا يوجد"]),
            "",
            f"🟡 <b>أعذار اليوم ({len(excused_list)}):</b>",
            *(excused_list or ["لا يوجد"]),
            "",
            f"❌ <b>لم يحلّوا بدون عذر ({len(missed_list)}):</b>",
            *(missed_list or ["ممتاز! الكل ملتزم."]),
        ]

        if overdue_alerts:
            lines.extend(["", "⚠️ <b>متأخرات المهام (Overdue):</b>", *overdue_alerts])

        if unmatched_excuses:
            lines.extend(
                ["", "🚨 <b>أعذار بـ Handle غير معروف (تحتاج مراجعة):</b>", *unmatched_excuses]
            )

        if cf_errors:
            lines.extend(["", "⚙️ <b>تنبيهات Codeforces API:</b>", *[f"• {e}" for e in cf_errors]])

        send_telegram_message("\n".join(lines))


if __name__ == "__main__":
    main()
