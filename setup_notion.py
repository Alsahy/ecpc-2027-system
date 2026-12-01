import json
import os
import sys
import requests

# ==========================================
# إعدادات آمنة عبر Environment Variables
# تنبيه: هذا الملف ينشئ ويعدّل قواعد بيانات Notion (POST/PATCH).
# لا تستخدم معه Token القراءة الخاص بمزامنة الـ Widget.
# ==========================================
NOTION_TOKEN = os.getenv("NOTION_TOKEN", "").strip()
PARENT_PAGE_ID = os.getenv("NOTION_PARENT_PAGE_ID", "4269f76abfb38016ac8fe1a72f37fd3b").strip()

NOTION_VERSION = "2022-06-28"
BASE_URL = "https://api.notion.com/v1"

if not NOTION_TOKEN:
    raise SystemExit("[ERROR] Set NOTION_TOKEN as an environment variable; never hardcode it.")

if os.getenv("NOTION_SCHEMA_WRITE_ENABLED", "").strip().lower() != "true":
    raise SystemExit(
        "[BLOCKED] This script creates/updates Notion databases. "
        "Set NOTION_SCHEMA_WRITE_ENABLED=true only for an intentional schema setup, "
        "using a separate write-enabled integration. Do not use the read-only Widget token."
    )

HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Content-Type": "application/json",
    "Notion-Version": NOTION_VERSION,
}


def api_request(method: str, endpoint: str, payload: dict) -> dict:
    url = f"{BASE_URL}{endpoint}"
    response = requests.request(method, url, headers=HEADERS, json=payload, timeout=30)
    if not response.ok:
        print(f"[ERROR] {method} {endpoint} -> {response.status_code}")
        print(response.text)
        sys.exit(1)
    return response.json()


def make_select_options(names: list[str]) -> list[dict]:
    return [{"name": name} for name in names]


def create_database(title: str, properties: dict) -> str:
    payload = {
        "parent": {"type": "page_id", "page_id": PARENT_PAGE_ID},
        "title": [{"type": "text", "text": {"content": title}}],
        "properties": properties,
    }
    data = api_request("POST", "/databases", payload)
    db_id = data["id"]
    print(f"[CREATED] {title} -> {db_id}")
    return db_id


def patch_database(db_id: str, properties: dict, label: str) -> dict:
    payload = {"properties": properties}
    data = api_request("PATCH", f"/databases/{db_id}", payload)
    print(f"[UPDATED] {label}")
    return data


def main():
    db_ids = {}

    # ==========================================================
    # المرحلة 1: إنشاء الـ 7 قواعد بيانات بالأعمدة الأساسية فقط
    # ==========================================================
    print("--- Phase 1: Creating Databases (Basic Properties) ---")

    # 1. Teams DB
    db_ids["Teams DB"] = create_database(
        "Teams DB",
        {
            "Team Name": {"title": {}},
            "Plan": {
                "select": {
                    "options": make_select_options(["RTHF", "RTP", "RTD", "RTN", "RTG"])
                }
            },
        },
    )

    # 2. Members DB
    db_ids["Members DB"] = create_database(
        "Members DB",
        {
            "Name": {"title": {}},
            "Academic Year": {"rich_text": {}},
            "Codeforces Handle": {"rich_text": {}},
            "CF Profile URL": {"url": {}},
            "Other Links": {"rich_text": {}},
            "Solved Today?": {"checkbox": {}},
            "Streak": {"number": {"format": "number"}},
            "Widget URL": {"url": {}},
        },
    )

    # 3. Master Library DB
    db_ids["Master Library DB"] = create_database(
        "Master Library DB",
        {
            "Name": {"title": {}},
            "Category": {
                "select": {
                    "options": make_select_options(
                        ["Topics", "Alsahy’s Materials", "Side Materials"]
                    )
                }
            },
            "URL": {"url": {}},
            "Default Priority": {
                "select": {
                    "options": make_select_options(
                        ["Urgent", "Important", "Maybe Useful"]
                    )
                }
            },
        },
    )

    # 4. Tasks Tracking DB
    db_ids["Tasks Tracking DB"] = create_database(
        "Tasks Tracking DB",
        {
            "Task Name": {"title": {}},
            "Priority": {
                "select": {
                    "options": make_select_options(
                        ["Urgent", "Important", "Maybe Useful"]
                    )
                }
            },
            "Deadline": {"date": {}},
            "Check": {"checkbox": {}},
        },
    )

    # 5. Daily Excuses DB
    db_ids["Daily Excuses DB"] = create_database(
        "Daily Excuses DB",
        {
            "Excuse Reason": {"title": {}},
            "Date": {"date": {}},
        },
    )

    # 6. Individual Evaluation DB
    individual_criteria = [
        # Coding
        "Implementation Speed",
        "Code Accuracy (Accepted from First Submission)",
        "Debugging Alone",
        # Algorithmic Knowledge
        "Important Topics Knowledge",
        "Problem Abstraction",
        "Complexity Intuition",
        "Ability To Create a New Solution",
        # Mindset & Handling Pressure
        "Overall Discipline (Upsolving & Meeting Deadlines)",
        "Contest Stamina (Focus for longest time)",
        "Flexibility (Changing thinking ideas & changing problem when stuck)",
        # Team Dynamics
        "Keyboard Rotation",
        "Communication & Explaining",
        "Listening other’s ideas",
    ]

    db_ids["Individual Evaluation DB"] = create_database(
        "Individual Evaluation DB",
        {
            "Notes": {"title": {}},
            "Date": {"date": {}},
            "Category": {
                "select": {
                    "options": make_select_options(
                        [
                            "Coding",
                            "Algorithmic Knowledge",
                            "Mindset & Handling Pressure",
                            "Team Dynamics",
                        ]
                    )
                }
            },
            "Criterion": {
                "select": {"options": make_select_options(individual_criteria)}
            },
            "Rating": {
                "select": {
                    "options": make_select_options(
                        ["⭐️", "⭐️⭐️", "⭐️⭐️⭐️", "⭐️⭐️⭐️⭐️", "⭐️⭐️⭐️⭐️⭐️"]
                    )
                }
            },
        },
    )

    # 7. Team Contest Logs DB
    team_criteria = [
        # Resource Management
        "PC Activity",
        "Human Activity",
        "Thinking on Paper",
        "Getting enough needs (Water, Food, Small Rest)",
        "Reference Usage",
        # Team Strategy & Contest Flow
        "Reading Most of the Problems",
        "Scoring Well in the first 30 minutes",
        "Mid-game Performance",
        "Penalty Management",
        "Positive Blind-hour Mentality",
        "Least Wrong Answers",
        # Communication & Mindset
        "Sharing Ideas at the appropriate time",
        "Collaborative Debugging",
        "Morals in negative situation",
        "Morals in positive situation",
        "Composure (Emotional Stability)",
        # Post-contest Duties
        "Upsolving Discipline",
        "Having reflections & getting feedback from teammates",
        "Getting feedback from coach",
        "Team Encouragement & Empathy",
    ]

    team_logs_props = {
        "Contest Name": {"title": {}},
        "Date": {"date": {}},
        "General Notes": {"rich_text": {}},
    }
    for criterion in team_criteria:
        team_logs_props[criterion] = {"number": {"format": "number"}}

    db_ids["Team Contest Logs DB"] = create_database(
        "Team Contest Logs DB", team_logs_props
    )

    # ==========================================================
    # المرحلة 2: إضافة علاقات الـ Relations عبر PATCH
    # ==========================================================
    print("\n--- Phase 2: Adding Relations ---")

    # ربط Members DB -> Teams DB (ثنائي الاتجاه لينشئ عمود Members في Teams DB تلقائياً)
    members_patched = patch_database(
        db_ids["Members DB"],
        {
            "Team": {
                "relation": {
                    "database_id": db_ids["Teams DB"],
                    "type": "dual_property",
                    "dual_property": {},
                }
            }
        },
        "Members DB: Added dual relation 'Team' -> Teams DB",
    )

    # إعادة تسمية العمود العكسي في Teams DB إلى "Members" حرفياً
    synced_prop_id = members_patched["properties"]["Team"]["relation"]["dual_property"][
        "synced_property_id"
    ]
    patch_database(
        db_ids["Teams DB"],
        {synced_prop_id: {"name": "Members"}},
        "Teams DB: Renamed synced relation property to 'Members'",
    )

    # Tasks Tracking DB -> Members DB & Master Library DB
    patch_database(
        db_ids["Tasks Tracking DB"],
        {
            "Member": {
                "relation": {
                    "database_id": db_ids["Members DB"],
                    "type": "single_property",
                    "single_property": {},
                }
            },
            "Material": {
                "relation": {
                    "database_id": db_ids["Master Library DB"],
                    "type": "single_property",
                    "single_property": {},
                }
            },
        },
        "Tasks Tracking DB: Added relations 'Member' and 'Material'",
    )

    # Daily Excuses DB -> Members DB
    patch_database(
        db_ids["Daily Excuses DB"],
        {
            "Member": {
                "relation": {
                    "database_id": db_ids["Members DB"],
                    "type": "single_property",
                    "single_property": {},
                }
            }
        },
        "Daily Excuses DB: Added relation 'Member'",
    )

    # Individual Evaluation DB -> Members DB
    patch_database(
        db_ids["Individual Evaluation DB"],
        {
            "Member": {
                "relation": {
                    "database_id": db_ids["Members DB"],
                    "type": "single_property",
                    "single_property": {},
                }
            }
        },
        "Individual Evaluation DB: Added relation 'Member'",
    )

    # Team Contest Logs DB -> Teams DB
    patch_database(
        db_ids["Team Contest Logs DB"],
        {
            "Team": {
                "relation": {
                    "database_id": db_ids["Teams DB"],
                    "type": "single_property",
                    "single_property": {},
                }
            }
        },
        "Team Contest Logs DB: Added relation 'Team'",
    )

    # ==========================================================
    # المرحلة 3: إضافة أعمدة الـ Rollups عبر PATCH
    # ==========================================================
    print("\n--- Phase 3: Adding Rollups ---")

    patch_database(
        db_ids["Tasks Tracking DB"],
        {
            "Category": {
                "rollup": {
                    "relation_property_name": "Material",
                    "rollup_property_name": "Category",
                    "function": "show_original",
                }
            },
            "URL": {
                "rollup": {
                    "relation_property_name": "Material",
                    "rollup_property_name": "URL",
                    "function": "show_original",
                }
            },
        },
        "Tasks Tracking DB: Added rollups 'Category' and 'URL' from Material",
    )

    # ==========================================================
    # حفظ جميع المعرّفات في db_ids.json
    # ==========================================================
    with open("db_ids.json", "w", encoding="utf-8") as f:
        json.dump(db_ids, f, ensure_ascii=False, indent=2)

    print("\n[SUCCESS] All 7 databases created and linked. IDs saved to db_ids.json.")


if __name__ == "__main__":
    main()
