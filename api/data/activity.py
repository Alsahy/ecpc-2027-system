import hashlib
import json
import logging
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler
from zoneinfo import ZoneInfo

import requests

from api._lib.auth import get_current_user, redis_command

logger = logging.getLogger(__name__)
CAIRO_TZ = ZoneInfo("Africa/Cairo")
CODEFORCES_API = "https://codeforces.com/api/user.status"
WINDOWS = (7, 30, 90, 180, 365)


def respond(handler, status, data):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def cache_key(member_id):
    digest = hashlib.sha256(member_id.encode("utf-8")).hexdigest()
    return f"cf-activity:{digest}"


def get_cached(member_id):
    try:
        raw = redis_command(["GET", cache_key(member_id)])
        if isinstance(raw, str):
            return json.loads(raw)
    except Exception:
        logger.warning("CF_ACTIVITY_CACHE_READ_FAILED", exc_info=True)
    return None


def save_cached(member_id, data):
    try:
        redis_command(["SETEX", cache_key(member_id), 900, json.dumps(data)])
    except Exception:
        logger.warning("CF_ACTIVITY_CACHE_WRITE_FAILED", exc_info=True)


def fetch_solved_dates(handle, today):
    cutoff = today - timedelta(days=364)
    cutoff_ts = int(datetime.combine(cutoff, datetime.min.time(), CAIRO_TZ).timestamp())
    solved_dates = set()
    start = 1
    page_size = 10000

    while True:
        if start > 1:
            time.sleep(2)

        response = requests.get(
            CODEFORCES_API,
            params={"handle": handle, "from": start, "count": page_size},
            timeout=20,
            headers={"User-Agent": "ECPC-2027-Progress-Dashboard"}
        )
        response.raise_for_status()
        payload = response.json()

        if payload.get("status") != "OK":
            raise RuntimeError("Codeforces API returned a non-OK status")

        submissions = payload.get("result") or []
        if not submissions:
            break

        oldest_timestamp = None

        for submission in submissions:
            timestamp = submission.get("creationTimeSeconds")
            if not isinstance(timestamp, (int, float)):
                continue

            oldest_timestamp = timestamp if oldest_timestamp is None else min(oldest_timestamp, timestamp)

            if timestamp < cutoff_ts:
                continue

            if submission.get("verdict") == "OK":
                solved_dates.add(
                    datetime.fromtimestamp(timestamp, CAIRO_TZ).date().isoformat()
                )

        if len(submissions) < page_size:
            break

        if oldest_timestamp is not None and oldest_timestamp < cutoff_ts:
            break

        start += len(submissions)

    return solved_dates


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            user = get_current_user(self)

            if not user:
                return respond(self, 401, {"error": "Authentication required"})

            if user.get("role") != "trainee":
                return respond(self, 403, {"error": "Trainee access required"})

            member_id = user["member_id"]
            cached = get_cached(member_id)
            if cached:
                return respond(self, 200, cached)

            handle = (user.get("handle") or "").strip()
            if not handle:
                return respond(self, 200, {
                    "ok": True,
                    "available": False,
                    "message": "لم يتم تسجيل Codeforces Handle لهذا الحساب.",
                    "solved_today": False,
                    "days_solved": {str(window): 0 for window in WINDOWS}
                })

            today = datetime.now(CAIRO_TZ).date()
            solved_dates = fetch_solved_dates(handle, today)

            counts = {}
            for window in WINDOWS:
                first_day = today - timedelta(days=window - 1)
                counts[str(window)] = sum(
                    1 for day in solved_dates
                    if first_day.isoformat() <= day <= today.isoformat()
                )

            result = {
                "ok": True,
                "available": True,
                "as_of": today.isoformat(),
                "solved_today": today.isoformat() in solved_dates,
                "days_solved": counts
            }
            save_cached(member_id, result)
            return respond(self, 200, result)

        except requests.RequestException:
            logger.warning("CF_ACTIVITY_UPSTREAM_FAILED", exc_info=True)
            return respond(self, 502, {"error": "تعذر جلب نشاط Codeforces حاليًا."})
        except Exception:
            logger.exception("CF_ACTIVITY_API_ERROR")
            return respond(self, 500, {"error": "Activity service unavailable"})
