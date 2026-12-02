import argparse
import base64
import html
import json
import math
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import requests
from weasyprint import HTML

# =========================================================
# الإعدادات الأساسية والـ Master Schema
# =========================================================
CAIRO_TZ = ZoneInfo("Africa/Cairo")
NOTION_VERSION = "2022-06-28"
DB_IDS_PATH = Path("db_ids.json")
REPORTS_DIR = Path("reports")

NOTION_TOKEN = os.environ.get("NOTION_TOKEN", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip()
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

if not NOTION_TOKEN:
    print("[ERROR] متغير البيئة NOTION_TOKEN غير مضبوط.")
    sys.exit(1)

NOTION_HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": NOTION_VERSION,
    "Content-Type": "application/json",
}

TEAM_AXES: dict[str, list[str]] = {
    "Resource Management": [
        "PC Activity",
        "Human Activity",
        "Thinking on Paper",
        "Getting enough needs (Water, Food, Small Rest)",
        "Reference Usage",
    ],
    "Team Strategy & Contest Flow": [
        "Reading Most of the Problems",
        "Scoring Well in the first 30 minutes",
        "Mid-game Performance",
        "Penalty Management",
        "Positive Blind-hour Mentality",
        "Least Wrong Answers",
    ],
    "Communication & Mindset": [
        "Sharing Ideas at the appropriate time",
        "Collaborative Debugging",
        "Morals in negative situation",
        "Morals in positive situation",
        "Composure (Emotional Stability)",
    ],
    "Post-contest Duties": [
        "Upsolving Discipline",
        "Having reflections & getting feedback from teammates",
        "Getting feedback from coach",
        "Team Encouragement & Empathy",
    ],
}

AXIS_LABELS_EN_SHORT = {
    "Resource Management": "Resource\nManagement",
    "Team Strategy & Contest Flow": "Team Strategy &\nContest Flow",
    "Communication & Mindset": "Communication &\nMindset",
    "Post-contest Duties": "Post-contest\nDuties",
}

AXIS_LABELS_AR = {
    "Resource Management": "إدارة الموارد",
    "Team Strategy & Contest Flow": "استراتيجية الكونتست",
    "Communication & Mindset": "التواصل والعقلية",
    "Post-contest Duties": "واجبات ما بعد الكونتست",
}


# =========================================================
# دوال مساعدة لـ Notion API
# =========================================================
def load_db_ids(path: Path) -> dict[str, str]:
    if not path.exists():
        print(f"[ERROR] ملف {path} غير موجود.")
        sys.exit(1)
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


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


def extract_text_any(prop: dict | None) -> str:
    if not prop:
        return ""
    p_type = prop.get("type")
    if p_type == "title":
        return "".join(p.get("plain_text", "") for p in prop.get("title", [])).strip()
    if p_type == "rich_text":
        return "".join(p.get("plain_text", "") for p in prop.get("rich_text", [])).strip()
    return ""


def extract_select(prop: dict | None) -> str:
    if not prop or prop.get("type") != "select":
        return ""
    sel = prop.get("select")
    return sel.get("name", "").strip() if sel else ""


def extract_checkbox(prop: dict | None) -> bool:
    if not prop or prop.get("type") != "checkbox":
        return False
    return bool(prop.get("checkbox", False))


def extract_number(prop: dict | None) -> float | None:
    if not prop or prop.get("type") != "number":
        return None
    val = prop.get("number")
    return float(val) if val is not None else None


def extract_date_iso(prop: dict | None) -> str:
    if not prop or prop.get("type") != "date":
        return ""
    d = prop.get("date")
    if not d or not d.get("start"):
        return ""
    return str(d["start"]).strip()[:10]


def extract_relation_ids(prop: dict | None) -> list[str]:
    if not prop or prop.get("type") != "relation":
        return []
    return [item["id"] for item in prop.get("relation", []) if "id" in item]


def parse_star_rating(rating_str: str) -> int:
    return rating_str.count("⭐")


def validate_report_inputs(start_str: str, end_str: str, team_name: str) -> None:
    """Validate untrusted workflow/CLI inputs before making external requests."""
    date_pattern = re.compile(r"^\\d{4}-\\d{2}-\\d{2}$")

    for label, value in (("البداية", start_str), ("النهاية", end_str)):
        if not date_pattern.fullmatch(value):
            raise ValueError(f"تاريخ {label} يجب أن يكون بالصيغة YYYY-MM-DD.")
        try:
            datetime.strptime(value, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError(f"تاريخ {label} غير صالح.") from exc

    start_dt, end_dt = parse_date_bounds(start_str, end_str)
    if start_dt > end_dt:
        raise ValueError("تاريخ البداية يجب أن يكون قبل أو مساوياً لتاريخ النهاية.")

    if len(team_name) > 100:
        raise ValueError("اسم الفريق يجب ألا يتجاوز 100 حرف.")
    if any(ord(char) < 32 or ord(char) == 127 for char in team_name):
        raise ValueError("اسم الفريق يحتوي على محارف تحكم غير مسموح بها.")


def parse_date_bounds(start_str: str, end_str: str) -> tuple[datetime, datetime]:
    start_dt = datetime.strptime(start_str, "%Y-%m-%d").replace(
        hour=0, minute=0, second=0, tzinfo=CAIRO_TZ
    )
    end_dt = datetime.strptime(end_str, "%Y-%m-%d").replace(
        hour=23, minute=59, second=59, tzinfo=CAIRO_TZ
    )
    if start_dt > end_dt:
        raise ValueError("تاريخ البداية يجب أن يكون قبل أو مساوياً لتاريخ النهاية.")
    return start_dt, end_dt


# =========================================================
# دوال Telegram Bot API (للكوتش فقط)
# =========================================================
def send_telegram_document(file_path: Path, caption: str) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("[WARN] TELEGRAM_BOT_TOKEN أو TELEGRAM_CHAT_ID غير مضبوط؛ تم تخطي الإرسال.")
        return

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendDocument"
    with file_path.open("rb") as f:
        files = {"document": (file_path.name, f, "application/pdf")}
        data = {
            "chat_id": TELEGRAM_CHAT_ID,
            "caption": caption,
            "parse_mode": "HTML",
        }
        resp = requests.post(url, data=data, files=files, timeout=60)
        resp.raise_for_status()
    time.sleep(0.5)


def send_telegram_text(text: str) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    resp = requests.post(url, json=payload, timeout=20)
    resp.raise_for_status()
    time.sleep(0.3)


# =========================================================
# دوال Codeforces API
# =========================================================
def fetch_cf_member_stats(handle: str, start_dt: datetime, end_dt: datetime) -> dict:
    stats = {
        "handle": handle,
        "solved_count": 0,
        "rating_start": None,
        "rating_end": None,
        "rating_delta": None,
        "contests_participated": 0,
        "error": None,
    }
    if not handle:
        stats["error"] = "لا يوجد Handle"
        return stats

    start_ts = int(start_dt.timestamp())
    end_ts = int(end_dt.timestamp())

    try:
        status_url = f"https://codeforces.com/api/user.status?handle={handle}&from=1&count=1000"
        resp = requests.get(status_url, timeout=25)
        data = resp.json()
        if resp.status_code == 200 and data.get("status") == "OK":
            unique_solved: set[tuple] = set()
            for sub in data.get("result", []):
                ts = sub.get("creationTimeSeconds", 0)
                if start_ts <= ts <= end_ts and sub.get("verdict") == "OK":
                    prob = sub.get("problem", {})
                    key = (prob.get("contestId"), prob.get("index"), prob.get("name"))
                    unique_solved.add(key)
            stats["solved_count"] = len(unique_solved)
        else:
            stats["error"] = data.get("comment", f"HTTP {resp.status_code}")
    except Exception:
        stats["error"] = "Codeforces API request failed."

    time.sleep(0.5)

    try:
        rating_url = f"https://codeforces.com/api/user.rating?handle={handle}"
        resp = requests.get(rating_url, timeout=25)
        data = resp.json()
        if resp.status_code == 200 and data.get("status") == "OK":
            history = data.get("result", [])
            before_period = [r for r in history if r.get("ratingUpdateTimeSeconds", 0) < start_ts]
            in_period = [
                r for r in history
                if start_ts <= r.get("ratingUpdateTimeSeconds", 0) <= end_ts
            ]

            if in_period:
                stats["contests_participated"] = len(in_period)
                stats["rating_start"] = in_period[0].get("oldRating")
                stats["rating_end"] = in_period[-1].get("newRating")
                if stats["rating_start"] is not None and stats["rating_end"] is not None:
                    stats["rating_delta"] = stats["rating_end"] - stats["rating_start"]
            elif before_period:
                last_r = before_period[-1].get("newRating")
                stats["rating_start"] = last_r
                stats["rating_end"] = last_r
                stats["rating_delta"] = 0
    except Exception:
        pass

    time.sleep(0.5)
    return stats


# =========================================================
# سحب وتحليل بيانات الفريق من Notion
# =========================================================
def fetch_all_teams(db_ids: dict[str, str]) -> list[dict]:
    teams_pages = query_notion_database(db_ids["Teams DB"])
    teams = []
    for page in teams_pages:
        t_name = extract_text_any(page["properties"].get("Team Name"))
        if t_name:
            teams.append(
                {
                    "id": page["id"],
                    "name": t_name,
                    "plan": extract_select(page["properties"].get("Plan")) or "غير محدد",
                }
            )
    return teams


def fetch_team_data(
    db_ids: dict[str, str], target_team: dict, start_str: str, end_str: str
) -> dict:
    start_dt, end_dt = parse_date_bounds(start_str, end_str)
    team_id = target_team["id"]

    # 1. جلب أعضاء الفريق من Members DB
    members_filter = {"property": "Team", "relation": {"contains": team_id}}
    member_pages = query_notion_database(db_ids["Members DB"], members_filter)

    members: dict[str, dict] = {}
    for page in member_pages:
        props = page["properties"]
        m_id = page["id"]
        handle = extract_text_any(props.get("Codeforces Handle"))
        members[m_id] = {
            "id": m_id,
            "name": extract_text_any(props.get("Name")),
            "handle": handle,
            "streak": int(extract_number(props.get("Streak")) or 0),
            "cf": fetch_cf_member_stats(handle, start_dt, end_dt),
            "tasks_total": 0,
            "tasks_done": 0,
            "evals": [],
        }

    # 2. جلب سجل الكونتستات الجماعية (Team Contest Logs DB)
    contest_filter = {
        "and": [
            {"property": "Team", "relation": {"contains": team_id}},
            {"property": "Date", "date": {"on_or_after": start_str}},
            {"property": "Date", "date": {"on_or_before": end_str}},
        ]
    }
    contest_pages = query_notion_database(db_ids["Team Contest Logs DB"], contest_filter)

    contests: list[dict] = []
    for page in contest_pages:
        props = page["properties"]
        c_date = extract_date_iso(props.get("Date"))
        c_name = extract_text_any(props.get("Contest Name")) or "كونتست بدون اسم"
        c_notes = extract_text_any(props.get("General Notes"))

        axes_scores: dict[str, float] = {}
        all_vals: list[float] = []
        criteria_raw: dict[str, float] = {}

        for axis, criteria_list in TEAM_AXES.items():
            axis_vals = []
            for crit in criteria_list:
                val = extract_number(props.get(crit))
                if val is not None:
                    axis_vals.append(val)
                    all_vals.append(val)
                    criteria_raw[crit] = val
            axes_scores[axis] = round(sum(axis_vals) / len(axis_vals), 2) if axis_vals else 0.0

        overall_avg = round(sum(all_vals) / len(all_vals), 2) if all_vals else 0.0
        contests.append(
            {
                "name": c_name,
                "date": c_date,
                "notes": c_notes,
                "axes": axes_scores,
                "criteria": criteria_raw,
                "overall_avg": overall_avg,
            }
        )

    contests.sort(key=lambda x: x["date"])

    axis_names = list(TEAM_AXES.keys())
    if len(contests) >= 2:
        mid = len(contests) // 2
        early_group = contests[:mid]
        late_group = contests[mid:]
    else:
        early_group = contests
        late_group = contests

    def avg_axes(group: list[dict]) -> dict[str, float]:
        res = {}
        for ax in axis_names:
            vals = [c["axes"][ax] for c in group if c["axes"].get(ax, 0) > 0]
            res[ax] = round(sum(vals) / len(vals), 2) if vals else 0.0
        return res

    radar_early = avg_axes(early_group)
    radar_late = avg_axes(late_group)

    # 3. جلب التقييمات الفردية (Individual Evaluation DB)
    eval_filter = {
        "and": [
            {"property": "Date", "date": {"on_or_after": start_str}},
            {"property": "Date", "date": {"on_or_before": end_str}},
        ]
    }
    eval_pages = query_notion_database(db_ids["Individual Evaluation DB"], eval_filter)

    for page in eval_pages:
        props = page["properties"]
        rel_ids = extract_relation_ids(props.get("Member"))
        cat = extract_select(props.get("Category")) or "عام"
        crit = extract_select(props.get("Criterion")) or ""
        stars = parse_star_rating(extract_select(props.get("Rating")))
        note = extract_text_any(props.get("Notes"))
        e_date = extract_date_iso(props.get("Date"))

        for m_id in rel_ids:
            if m_id in members and stars > 0:
                members[m_id]["evals"].append(
                    {
                        "date": e_date,
                        "category": cat,
                        "criterion": crit,
                        "rating": stars,
                        "note": note,
                    }
                )

    for m in members.values():
        m["evals"].sort(key=lambda x: x["date"])
        by_cat: dict[str, list[int]] = defaultdict(list)
        for ev in m["evals"]:
            by_cat[ev["category"]].append(ev["rating"])

        m["eval_summary"] = {
            cat: round(sum(vals) / len(vals), 2) for cat, vals in by_cat.items()
        }
        all_r = [ev["rating"] for ev in m["evals"]]
        m["eval_overall"] = round(sum(all_r) / len(all_r), 2) if all_r else None
        if len(all_r) >= 2:
            half = len(all_r) // 2
            early_r = sum(all_r[:half]) / half
            late_r = sum(all_r[half:]) / (len(all_r) - half)
            m["eval_trend"] = round(late_r - early_r, 2)
        else:
            m["eval_trend"] = None

    # 4. جلب المهام (Tasks Tracking DB)
    tasks_filter = {
        "and": [
            {"property": "Deadline", "date": {"on_or_after": start_str}},
            {"property": "Deadline", "date": {"on_or_before": end_str}},
        ]
    }
    task_pages = query_notion_database(db_ids["Tasks Tracking DB"], tasks_filter)

    team_tasks_total = 0
    team_tasks_done = 0
    for page in task_pages:
        props = page["properties"]
        rel_ids = extract_relation_ids(props.get("Member"))
        is_done = extract_checkbox(props.get("Check"))

        for m_id in rel_ids:
            if m_id in members:
                members[m_id]["tasks_total"] += 1
                team_tasks_total += 1
                if is_done:
                    members[m_id]["tasks_done"] += 1
                    team_tasks_done += 1

    team_completion_rate = (
        round((team_tasks_done / team_tasks_total) * 100, 1) if team_tasks_total > 0 else 0.0
    )

    return {
        "team": target_team,
        "period": {"start": start_str, "end": end_str},
        "members": list(members.values()),
        "contests": contests,
        "radar_early": radar_early,
        "radar_late": radar_late,
        "tasks_summary": {
            "total": team_tasks_total,
            "done": team_tasks_done,
            "rate": team_completion_rate,
        },
    }


# =========================================================
# توليد الرسوم البيانية باستخدام Matplotlib
# =========================================================
def generate_radar_chart(radar_early: dict[str, float], radar_late: dict[str, float], out_path: Path) -> None:
    axes_keys = list(TEAM_AXES.keys())
    labels = [AXIS_LABELS_EN_SHORT[k] for k in axes_keys]
    early_vals = [radar_early.get(k, 0.0) for k in axes_keys]
    late_vals = [radar_late.get(k, 0.0) for k in axes_keys]

    num_vars = len(axes_keys)
    angles = [n / float(num_vars) * 2 * math.pi for n in range(num_vars)]
    angles += angles[:1]
    early_vals += early_vals[:1]
    late_vals += late_vals[:1]

    fig, ax = plt.subplots(figsize=(6.2, 5.2), subplot_kw=dict(polar=True))
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#F8FAFC")

    ax.set_theta_offset(math.pi / 2)
    ax.set_theta_direction(-1)
    ax.set_xticks(angles[:-1])
    ax.set_xticklabels(labels, fontsize=9.5, fontweight="bold", color="#0A1931")
    ax.set_ylim(0, 5)
    ax.set_yticks([1, 2, 3, 4, 5])
    ax.set_yticklabels(["1", "2", "3", "4", "5"], fontsize=8, color="#64748B")
    ax.grid(color="#CBD5E1", linestyle="--", linewidth=0.8)

    ax.plot(angles, early_vals, color="#94A3B8", linewidth=2, linestyle="--", label="Start of Period")
    ax.fill(angles, early_vals, color="#94A3B8", alpha=0.18)

    ax.plot(angles, late_vals, color="#06B6D4", linewidth=2.6, label="End of Period")
    ax.fill(angles, late_vals, color="#06B6D4", alpha=0.25)

    ax.legend(loc="upper right", bbox_to_anchor=(1.22, 1.12), frameon=True, facecolor="#FFFFFF", fontsize=9)
    plt.title("Team 4-Axes Comparison (1-5)", size=12, fontweight="bold", color="#0A1931", pad=22)
    plt.tight_layout()
    plt.savefig(out_path, dpi=200)
    plt.close(fig)


def generate_line_chart(contests: list[dict], out_path: Path) -> None:
    fig, ax = plt.subplots(figsize=(6.8, 4.4))
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#F8FAFC")

    if not contests:
        ax.text(0.5, 0.5, "No Contest Logs in Selected Period", ha="center", va="center", fontsize=11, color="#64748B")
        ax.axis("off")
        plt.savefig(out_path, dpi=200)
        plt.close(fig)
        return

    x_labels = [f"{c['date'][5:]}\n{c['name'][:14]}" for c in contests]
    y_vals = [c["overall_avg"] for c in contests]
    x_pos = list(range(len(contests)))

    ax.plot(x_pos, y_vals, marker="o", markersize=7, linewidth=2.5, color="#0A1931", markerfacecolor="#06B6D4")
    ax.fill_between(x_pos, y_vals, color="#06B6D4", alpha=0.12)

    for x, y in zip(x_pos, y_vals):
        ax.annotate(
            f"{y:.2f}",
            (x, y),
            textcoords="offset points",
            xytext=(0, 9),
            ha="center",
            fontsize=8.5,
            fontweight="bold",
            color="#0A1931",
        )

    ax.set_ylim(0, 5.4)
    ax.set_xticks(x_pos)
    ax.set_xticklabels(x_labels, fontsize=8.5, color="#334155")
    ax.set_ylabel("Average Score (out of 5)", fontsize=9.5, fontweight="bold", color="#0A1931")
    ax.set_title("Team Contest Performance Progression", fontsize=12, fontweight="bold", color="#0A1931", pad=12)
    ax.grid(axis="y", linestyle="--", alpha=0.6, color="#CBD5E1")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    plt.tight_layout()
    plt.savefig(out_path, dpi=200)
    plt.close(fig)


def image_to_data_uri(img_path: Path) -> str:
    b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{b64}"


# =========================================================
# استدعاء Gemini API لتوليد التحليل العربي التحفيزي
# =========================================================
def generate_ai_analysis(report_data: dict) -> str:
    if not GEMINI_API_KEY:
        return (
            "لم يتم تفعيل مفتاح GEMINI_API_KEY، لذلك لم يتم توليد التحليل الآلي. "
            "أضف المفتاح في GitHub Secrets لتفعيل الفقرة التحليلية التحفيزية."
        )

    compact_summary = {
        "team_name": report_data["team"]["name"],
        "plan": report_data["team"]["plan"],
        "period": report_data["period"],
        "contests_count": len(report_data["contests"]),
        "radar_start": report_data["radar_early"],
        "radar_end": report_data["radar_late"],
        "contest_scores": [
            {"date": c["date"], "name": c["name"], "avg": c["overall_avg"], "notes": c["notes"]}
            for c in report_data["contests"]
        ],
        "tasks_completion": report_data["tasks_summary"],
        "members": [
            {
                "name": m["name"],
                "cf_solved_in_period": m["cf"]["solved_count"],
                "cf_rating_delta": m["cf"]["rating_delta"],
                "tasks_done": f"{m['tasks_done']}/{m['tasks_total']}",
                "eval_overall": m["eval_overall"],
                "eval_trend": m["eval_trend"],
            }
            for m in report_data["members"]
        ],
    }

    prompt = (
        "أنت كوتش برمجة تنافسية خبير (ECPC 2027). أمامك ملخص بيانات فريق خلال فترة تدريبية محددة بصيغة JSON.\n"
        "اكتب فقرة تحليلية تحفيزية احترافية باللغة العربية الفصحى البسيطة موجهة مباشرة للفريق، "
        "تغطي بوضوح النقاط الثلاث التالية في 3 فقرات قصيرة أو نقاط منظمة:\n"
        "1. أكبر نقطة تطور لاحظناها في أداء الفريق.\n"
        "2. أبرز الإنجازات الرقمية خلال الفترة (مسائل Codeforces، المهام، الـ Rating، أو الكونتستات).\n"
        "3. التركيز المطلوب للفترة القادمة للوصول لمستوى أعلى.\n"
        "لا تستخدم تنسيق Markdown معقد (لا جداول ولا عناوين #)، واكتب بأسلوب واقعي، داعم، ومباشر.\n\n"
        f"البيانات:\n{json.dumps(compact_summary, ensure_ascii=False)}"
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.65, "maxOutputTokens": 900},
    }

    try:
        resp = requests.post(url, json=payload, timeout=45)
        resp.raise_for_status()
        data = resp.json()
        candidates = data.get("candidates", [])
        if candidates:
            parts = candidates[0].get("content", {}).get("parts", [])
            text = "".join(p.get("text", "") for p in parts).strip()
            if text:
                return text
        return "تعذر استخراج نص التحليل من Gemini API."
    except Exception:
        return "تعذر الاتصال بخدمة التحليل الذكي حاليًا."


# =========================================================
# بناء قالب HTML وتحويله إلى PDF باستخدام WeasyPrint
# =========================================================
def build_html_report(
    report_data: dict, radar_uri: str, line_uri: str, ai_analysis: str
) -> str:
    team = report_data["team"]
    period = report_data["period"]
    contests = report_data["contests"]
    members = report_data["members"]
    tasks_sum = report_data["tasks_summary"]

    total_cf_solved = sum(m["cf"]["solved_count"] for m in members)
    avg_contest_score = (
        round(sum(c["overall_avg"] for c in contests) / len(contests), 2) if contests else 0.0
    )

    member_rows_html = []
    for m in members:
        cf = m["cf"]
        r_start = cf["rating_start"] if cf["rating_start"] is not None else "—"
        r_end = cf["rating_end"] if cf["rating_end"] is not None else "—"
        delta = cf["rating_delta"]
        if delta is None:
            delta_str = "—"
            delta_cls = ""
        elif delta > 0:
            delta_str = f"+{delta}"
            delta_cls = "pos"
        elif delta < 0:
            delta_str = f"{delta}"
            delta_cls = "neg"
        else:
            delta_str = "0"
            delta_cls = ""

        t_rate = round((m["tasks_done"] / m["tasks_total"]) * 100, 1) if m["tasks_total"] > 0 else 0.0
        eval_avg = f"{m['eval_overall']} / 5" if m["eval_overall"] is not None else "لا يوجد"
        if m["eval_trend"] is not None:
            sign = "+" if m["eval_trend"] > 0 else ""
            eval_avg += f" ({sign}{m['eval_trend']})"

        member_rows_html.append(
            f"""
            <tr>
              <td class="bold">{html.escape(m['name'])}</td>
              <td class="ltr">@{html.escape(m['handle'] or '—')}</td>
              <td class="center bold">{cf['solved_count']}</td>
              <td class="center ltr">{r_start} → {r_end} <span class="{delta_cls}">({delta_str})</span></td>
              <td class="center">{m['tasks_done']} / {m['tasks_total']} ({t_rate}%)</td>
              <td class="center">{html.escape(eval_avg)}</td>
            </tr>
            """
        )

    axes_rows_html = []
    for ax_key in TEAM_AXES:
        e_val = report_data["radar_early"].get(ax_key, 0.0)
        l_val = report_data["radar_late"].get(ax_key, 0.0)
        diff = round(l_val - e_val, 2)
        diff_cls = "pos" if diff > 0 else ("neg" if diff < 0 else "")
        diff_txt = f"+{diff}" if diff > 0 else f"{diff}"
        axes_rows_html.append(
            f"""
            <tr>
              <td class="bold">{html.escape(AXIS_LABELS_AR[ax_key])} <span class="muted">({html.escape(ax_key)})</span></td>
              <td class="center">{e_val} / 5</td>
              <td class="center">{l_val} / 5</td>
              <td class="center bold {diff_cls}">{diff_txt}</td>
            </tr>
            """
        )

    contest_notes_html = []
    for c in contests:
        contest_notes_html.append(
            f"""
            <tr>
              <td class="ltr center">{html.escape(c['date'])}</td>
              <td class="bold">{html.escape(c['name'])}</td>
              <td class="center bold">{c['overall_avg']} / 5</td>
              <td>{html.escape(c['notes'] or 'لا توجد ملاحظات مسجلة.')}</td>
            </tr>
            """
        )

    ai_paragraphs = "".join(
        f"<p>{html.escape(line.strip())}</p>"
        for line in ai_analysis.splitlines()
        if line.strip()
    )

    generated_at = datetime.now(CAIRO_TZ).strftime("%Y-%m-%d %H:%M (Cairo)")

    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="UTF-8" />
  <title>تقرير أداء الفريق - {html.escape(team['name'])}</title>
  <style>
    @page {{ size: A4; margin: 16mm 14mm; }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: 'Amiri', 'Noto Naskh Arabic', 'DejaVu Sans', sans-serif;
      color: #0F172A;
      background: #FFFFFF;
      font-size: 11.5px;
      line-height: 1.65;
    }}
    .header {{
      background: #0A1931;
      color: #F8FAFC;
      padding: 20px 24px;
      border-radius: 12px;
      border-bottom: 4px solid #06B6D4;
      margin-bottom: 18px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    .header h1 {{ font-size: 20px; font-weight: 800; margin-bottom: 4px; }}
    .header .sub {{ font-size: 11.5px; color: #CBD5E1; }}
    .badge-plan {{
      background: rgba(6, 182, 212, 0.2);
      color: #22D3EE;
      border: 1px solid #06B6D4;
      padding: 4px 12px;
      border-radius: 999px;
      font-weight: 700;
      font-size: 11px;
    }}
    .kpi-grid {{ display: flex; gap: 10px; margin-bottom: 18px; }}
    .kpi-card {{
      flex: 1;
      background: #F8FAFC;
      border: 1px solid #E2E8F0;
      border-top: 3px solid #06B6D4;
      border-radius: 10px;
      padding: 10px 12px;
      text-align: center;
    }}
    .kpi-label {{ font-size: 10px; color: #64748B; margin-bottom: 4px; }}
    .kpi-val {{ font-size: 16px; font-weight: 800; color: #0A1931; }}
    .section {{ margin-bottom: 18px; page-break-inside: avoid; }}
    .section-title {{
      font-size: 14px;
      font-weight: 800;
      color: #0A1931;
      border-right: 4px solid #06B6D4;
      padding-right: 10px;
      margin-bottom: 10px;
    }}
    .ai-box {{
      background: #F0F9FF;
      border: 1px solid #BAE6FD;
      border-right: 4px solid #0A1931;
      border-radius: 10px;
      padding: 14px 16px;
    }}
    .ai-box p {{ margin-bottom: 8px; font-size: 11.5px; color: #0F172A; }}
    .ai-box p:last-child {{ margin-bottom: 0; }}
    .charts-grid {{ display: flex; gap: 12px; align-items: center; justify-content: space-between; }}
    .chart-box {{
      flex: 1;
      border: 1px solid #E2E8F0;
      border-radius: 10px;
      padding: 8px;
      text-align: center;
      background: #FFFFFF;
    }}
    .chart-box img {{ max-width: 100%; height: auto; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 10.5px; }}
    th {{ background: #0A1931; color: #FFFFFF; padding: 8px; text-align: right; font-weight: 700; }}
    td {{ padding: 7px 8px; border-bottom: 1px solid #E2E8F0; }}
    tr:nth-child(even) td {{ background: #F8FAFC; }}
    .center {{ text-align: center; }}
    .ltr {{ direction: ltr; unicode-bidi: embed; }}
    .bold {{ font-weight: 700; }}
    .muted {{ color: #64748B; font-size: 9.5px; }}
    .pos {{ color: #059669; font-weight: 700; }}
    .neg {{ color: #DC2626; font-weight: 700; }}
    .footer {{
      margin-top: 20px;
      padding-top: 10px;
      border-top: 1px solid #E2E8F0;
      text-align: center;
      font-size: 9.5px;
      color: #64748B;
    }}
  </style>
</head>
<body>
  <header class="header">
    <div>
      <h1>تقرير الأداء التحليلي — فريق {html.escape(team['name'])}</h1>
      <div class="sub">الفترة: {html.escape(period['start'])} إلى {html.escape(period['end'])} | ECPC 2027 Training System</div>
    </div>
    <span class="badge-plan">الخطة: {html.escape(team['plan'])}</span>
  </header>

  <section class="kpi-grid">
    <div class="kpi-card">
      <div class="kpi-label">عدد الكونتستات</div>
      <div class="kpi-val">{len(contests)}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">متوسط الأداء الجماعي</div>
      <div class="kpi-val">{avg_contest_score} / 5</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">نسبة إنجاز المهام</div>
      <div class="kpi-val">{tasks_sum['rate']}%</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">مسائل Codeforces المحلولة</div>
      <div class="kpi-val">{total_cf_solved}</div>
    </div>
  </section>

  <section class="section">
    <h2 class="section-title">التحليل القيادي والتوصيات (AI Coach Insights)</h2>
    <div class="ai-box">{ai_paragraphs}</div>
  </section>

  <section class="section">
    <h2 class="section-title">الرسوم البيانية لتطور الأداء الجماعي</h2>
    <div class="charts-grid">
      <div class="chart-box"><img src="{radar_uri}" alt="Radar Chart" /></div>
      <div class="chart-box"><img src="{line_uri}" alt="Line Chart" /></div>
    </div>
  </section>

  <section class="section">
    <h2 class="section-title">تفصيل المحاور الجماعية الأربعة</h2>
    <table>
      <thead>
        <tr>
          <th>المحور</th>
          <th class="center">أول الفترة</th>
          <th class="center">آخر الفترة</th>
          <th class="center">التغير</th>
        </tr>
      </thead>
      <tbody>{''.join(axes_rows_html)}</tbody>
    </table>
  </section>

  <section class="section">
    <h2 class="section-title">ملخص الأداء الفردي لأعضاء الفريق</h2>
    <table>
      <thead>
        <tr>
          <th>الاسم</th>
          <th>Codeforces</th>
          <th class="center">المسائل المحلولة</th>
          <th class="center">تطور الـ Rating</th>
          <th class="center">إنجاز المهام</th>
          <th class="center">التقييم الفردي</th>
        </tr>
      </thead>
      <tbody>
        {''.join(member_rows_html) or '<tr><td colspan="6" class="center">لا يوجد أعضاء مسجلون.</td></tr>'}
      </tbody>
    </table>
  </section>

  <section class="section">
    <h2 class="section-title">سجل الكونتستات والملاحظات العامة</h2>
    <table>
      <thead>
        <tr>
          <th class="center">التاريخ</th>
          <th>اسم الكونتست</th>
          <th class="center">المتوسط</th>
          <th>الملاحظات العامة</th>
        </tr>
      </thead>
      <tbody>
        {''.join(contest_notes_html) or '<tr><td colspan="4" class="center">لا توجد كونتستات مسجلة خلال هذه الفترة.</td></tr>'}
      </tbody>
    </table>
  </section>

  <footer class="footer">
    تم توليد التقرير آلياً بتاريخ {html.escape(generated_at)} — نظام التدريب والمتابعة ECPC 2027
  </footer>
</body>
</html>
"""


def sanitize_filename(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_\-\u0600-\u06FF]+", "_", name).strip("_")


def process_single_team(
    db_ids: dict[str, str],
    team_obj: dict,
    start_date: str,
    end_date: str,
    send_telegram: bool,
) -> Path:
    print(f"\n=== جاري تجهيز تقرير فريق: {team_obj['name']} ===")
    report_data = fetch_team_data(db_ids, team_obj, start_date, end_date)

    safe_team = sanitize_filename(team_obj["name"])
    base_name = f"{safe_team}_{start_date}_to_{end_date}"
    radar_path = REPORTS_DIR / f"{base_name}_radar.png"
    line_path = REPORTS_DIR / f"{base_name}_line.png"
    pdf_path = REPORTS_DIR / f"Report_{base_name}.pdf"

    generate_radar_chart(report_data["radar_early"], report_data["radar_late"], radar_path)
    generate_line_chart(report_data["contests"], line_path)
    ai_analysis = generate_ai_analysis(report_data)

    html_content = build_html_report(
        report_data,
        image_to_data_uri(radar_path),
        image_to_data_uri(line_path),
        ai_analysis,
    )
    HTML(string=html_content).write_pdf(str(pdf_path))
    print(f"[SUCCESS] تم إنشاء التقرير: {pdf_path}")

    if send_telegram:
        caption = (
            f"📄 <b>تقرير فريق {html.escape(team_obj['name'])}</b> ({html.escape(team_obj['plan'])})\n"
            f"📅 الفترة: {start_date} إلى {end_date}"
        )
        send_telegram_document(pdf_path, caption)
        print(f"[TELEGRAM] تم إرسال التقرير للكوتش.")

    return pdf_path


def main() -> None:
    parser = argparse.ArgumentParser(description="توليد تقارير PDF تحليلية لفرق ECPC 2027")
    parser.add_argument("--team", type=str, default="", help="اسم فريق محدد (اتركه فارغاً مع --all لكل الفرق)")
    parser.add_argument("--all", action="store_true", help="توليد التقارير لجميع الفرق")
    parser.add_argument("--start", type=str, required=True, help="تاريخ البداية YYYY-MM-DD")
    parser.add_argument("--end", type=str, required=True, help="تاريخ النهاية YYYY-MM-DD")
    parser.add_argument("--send-telegram", action="store_true", help="إرسال التقارير إلى تيليجرام الكوتش")
    args = parser.parse_args()

    try:
        validate_report_inputs(args.start, args.end, args.team)
    except ValueError as exc:
        parser.error(str(exc))

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    db_ids = load_db_ids(DB_IDS_PATH)
    all_teams = fetch_all_teams(db_ids)

    if args.all or not args.team.strip():
        target_teams = all_teams
    else:
        q = args.team.strip().lower()
        target_teams = [t for t in all_teams if t["name"].strip().lower() == q]
        if not target_teams:
            available = ", ".join(t["name"] for t in all_teams)
            raise ValueError(f"لم يتم العثور على الفريق '{args.team}'. المتاح: {available}")

    if args.send_telegram:
        send_telegram_text(
            f"🚀 <b>جاري توليد تقارير الأداء ({len(target_teams)} فرق)</b>\n"
            f"📅 الفترة: {args.start} إلى {args.end}"
        )

    errors = []
    for team_obj in target_teams:
        try:
            process_single_team(db_ids, team_obj, args.start, args.end, args.send_telegram)
        except Exception:
            err_msg = f"❌ فشل توليد تقرير فريق {team_obj['name']}."
            print(err_msg)
            errors.append(err_msg)

    if args.send_telegram:
        if errors:
            send_telegram_text("⚠️ <b>تم الانتهاء مع بعض الأخطاء:</b>\n" + "\n".join(errors))
        else:
            send_telegram_text("✅ <b>تم توليد وإرسال جميع التقارير بنجاح!</b>")


if __name__ == "__main__":
    main()
