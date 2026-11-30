import json
import os
import time
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

# ================= الإعدادات والمتغيرات =================
NOTION_TOKEN = os.getenv("NOTION_TOKEN", "").strip()
TEAMS_DB_ID = os.getenv("TEAMS_DB_ID", "4269f76abfb3819aad63c522b8e250c8").strip()
MEMBERS_DB_ID = os.getenv("MEMBERS_DB_ID", "4269f76abfb381009852ee9a6888b7dc").strip()
TASKS_DB_ID = os.getenv("TASKS_DB_ID", "4269f76abfb3817ebb85f407b203cdca").strip()
EXCUSES_DB_ID = os.getenv("EXCUSES_DB_ID", "4269f76abfb3813cb149c6c895d4a714").strip()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
SEND_REMINDERS = os.getenv("SEND_REMINDERS", "false").strip().lower() == "true"
SITE_BASE_URL = "https://ecpc-2027-system.vercel.app"

CAIRO_TZ = ZoneInfo("Africa/Cairo")
NOTION_HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": "2022-06-28",
    "Content-Type": "application/json",
}


# ================= دوال مساعدة لـ Notion =================
def notion_query_all(db_id: str, payload: dict | None = None) -> list:
    url = f"https://api.notion.com/v1/databases/{db_id}/query"
    results = []
    body = dict(payload or {})
    while True:
        res = requests.post(url, headers=NOTION_HEADERS, json=body, timeout=25)
        res.raise_for_status()
        data = res.json()
        results.extend(data.get("results", []))
        if not data.get("has_more"):
            break
        body["start_cursor"] = data.get("next_cursor")
    return results


def get_text(prop: dict | None) -> str:
    if not prop:
        return ""
    ptype = prop.get("type")
    if ptype == "title":
        return "".join(t.get("plain_text", "") for t in prop.get("title", [])).strip()
    if ptype == "rich_text":
        return "".join(t.get("plain_text", "") for t in prop.get("rich_text", [])).strip()
    if ptype == "select" and prop.get("select"):
        return prop["select"].get("name", "").strip()
    if ptype == "url":
        return (prop.get("url") or "").strip()
    if ptype == "phone_number":
        return (prop.get("phone_number") or "").strip()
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
    return [r["id"] for r in prop.get("relation", []) if "id" in r]


# ================= فحص Codeforces =================
def check_solved_today_cf(handle: str, today_iso: str) -> bool:
    if not handle:
        return False
    url = f"https://codeforces.com/api/user.status?handle={urllib.parse.quote(handle)}&from=1&count=25"
    try:
        res = requests.get(url, timeout=15)
        if res.status_code != 200:
            return False
        data = res.json()
        if data.get("status") != "OK":
            return False
        for sub in data.get("result", []):
            if sub.get("verdict") == "OK":
                sub_date = datetime.fromtimestamp(sub["creationTimeSeconds"], CAIRO_TZ).strftime("%Y-%m-%d")
                if sub_date == today_iso:
                    return True
    except Exception as e:
        print(f"CF API error for {handle}: {e}")
    return False


# ================= إرسال رسائل تيليجرام =================
def send_telegram_message(chat_id: str, text: str) -> bool:
    if not TELEGRAM_BOT_TOKEN or not chat_id:
        return False
    try:
        res = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={"chat_id": str(chat_id).strip(), "text": text, "disable_web_page_preview": True},
            timeout=15,
        )
        return res.status_code == 200
    except Exception as e:
        print(f"Telegram error for {chat_id}: {e}")
        return False


def build_trainee_reminder(member: dict, overdue_tasks: list) -> str:
    handle = member.get("handle", "")
    widget_url = f"{SITE_BASE_URL}/?handle={urllib.parse.quote(handle)}"
    lines = [f"أهلاً يا {member['name']} 👋"]

    if not member.get("solved_today"):
        lines.append("❌ لسه مفيش مسألة اتحلت النهاردة على Codeforces — حافظ على الـ Streak بتاعك!")
    if overdue_tasks:
        lines.append(f"🔴 عندك {len(overdue_tasks)} مهام متأخرة:")
        for t in overdue_tasks[:3]:
            lines.append(f"• {t['name']} (Deadline: {t['deadline']})")

    lines.append(f"🔗 صفحتك: {widget_url}")
    return "\n".join(lines)


# ================= التنفيذ الرئيسي =================
def main():
    if not NOTION_TOKEN:
        raise ValueError("NOTION_TOKEN environment variable is missing.")

    now_cairo = datetime.now(CAIRO_TZ)
    today_iso = now_cairo.strftime("%Y-%m-%d")
    last_updated_str = now_cairo.strftime("%Y-%m-%d %H:%M (Cairo)")

    # 1. جلب الفرق
    teams_map = {}
    for page in notion_query_all(TEAMS_DB_ID):
        props = page.get("properties", {})
        team_name = ""
        for p in props.values():
            if p.get("type") == "title":
                team_name = get_text(p)
                break
        plan_name = get_text(props.get("Plan")) or "غير محدد"
        teams_map[page["id"]] = {"name": team_name, "plan": plan_name}

    # 2. جلب أعذار اليوم
    excused_keys = set()
    for page in notion_query_all(EXCUSES_DB_ID):
        props = page.get("properties", {})
        if get_date(props.get("Date")) == today_iso:
            name_or_handle = get_text(props.get("Name")).lower()
            if name_or_handle:
                excused_keys.add(name_or_handle)

    # 3. جلب المهام وتجميعها حسب Member ID
    tasks_by_member = {}
    completed_by_member = {}
    for page in notion_query_all(TASKS_DB_ID):
        props = page.get("properties", {})
        member_ids = get_relation_ids(props.get("Member"))
        if not member_ids:
            continue

        task_obj = {
            "id": page["id"],
            "name": get_text(props.get("Name")) or "مهمة بدون اسم",
            "category": get_text(props.get("Category")) or "عام",
            "url": get_text(props.get("URL")),
            "priority": get_text(props.get("Priority")) or "Maybe Useful",
            "deadline": get_date(props.get("Deadline")),
            "check": get_checkbox(props.get("Check")),
        }

        for mid in member_ids:
            if task_obj["check"]:
                completed_by_member.setdefault(mid, []).append(task_obj)
            elif task_obj["deadline"]:
                tasks_by_member.setdefault(mid, []).append(task_obj)

    # 4. جلب الأعضاء وفحص Codeforces
    output_members = []
    reminders_sent = 0

    for page in notion_query_all(MEMBERS_DB_ID):
        mid = page["id"]
        props = page.get("properties", {})

        name = get_text(props.get("Name")) or "متدرب"
        handle = get_text(props.get("Handle"))
        whatsapp = get_text(props.get("WhatsApp"))
        telegram_id = get_text(props.get("Telegram ID"))
        streak = get_number(props.get("Streak"))

        team_ids = get_relation_ids(props.get("Team"))
        team_info = teams_map.get(team_ids[0], {}) if team_ids else {}
        team_name = team_info.get("name") or get_text(props.get("Team")) or "بدون فريق"
        plan_name = get_text(props.get("Plan")) or team_info.get("plan") or "غير محدد"

        solved_today = check_solved_today_cf(handle, today_iso)
        if handle:
            time.sleep(0.35)

        member_tasks = tasks_by_member.get(mid, [])
        member_completed = completed_by_member.get(mid, [])

        member_record = {
            "last_updated": last_updated_str,
            "name": name,
            "handle": handle,
            "team": team_name,
            "plan": plan_name,
            "whatsapp": whatsapp,
            "solved_today": solved_today,
            "streak": streak,
            "tasks": member_tasks,
            "completed_tasks": member_completed,
        }
        output_members.append(member_record)

        # إرسال تنبيه تيليجرام فردي (عند تفعيل SEND_REMINDERS)
        if SEND_REMINDERS and telegram_id:
            is_excused = (handle.lower() in excused_keys) or (name.lower() in excused_keys)
            overdue_tasks = [t for t in member_tasks if t["deadline"] < today_iso]
            if not is_excused and (not solved_today or overdue_tasks):
                msg = build_trainee_reminder(member_record, overdue_tasks)
                if send_telegram_message(telegram_id, msg):
                    reminders_sent += 1
                time.sleep(0.2)

    # 5. حفظ data.json (بدون Telegram ID)
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output_members, f, ensure_ascii=False, indent=2)

    solved_total = sum(1 for m in output_members if m["solved_today"])
    summary = (
        f"📊 تحديث ECPC 2027 ({last_updated_str})\n"
        f"✅ حلّوا اليوم: {solved_total} / {len(output_members)}\n"
        f"📩 تنبيهات تيليجرام مرسلة: {reminders_sent}"
    )
    print(summary)
    send_telegram_message(TELEGRAM_CHAT_ID, summary)


if __name__ == "__main__":
    main()
