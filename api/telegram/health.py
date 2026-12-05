import logging
import os
from http.server import BaseHTTPRequestHandler

import requests

from api._lib.auth import get_current_user
from api.data.team import json_response


logger = logging.getLogger(__name__)
TELEGRAM_API = "https://api.telegram.org"


def telegram_get(token, method, params=None):
    response = requests.get(
        f"{TELEGRAM_API}/bot{token}/{method}",
        params=params,
        timeout=10,
    )

    try:
        payload = response.json()
    except ValueError:
        payload = {}

    if not response.ok or not isinstance(payload, dict) or not payload.get("ok"):
        description = (
            payload.get("description", "Telegram API request failed")
            if isinstance(payload, dict)
            else "Telegram API request failed"
        )
        raise RuntimeError(description)

    result = payload.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("Telegram returned an invalid response")

    return result


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            user = get_current_user(self)
            if not user:
                return json_response(
                    self, 401,
                    {"ok": False, "error": "Authentication required"}
                )

            if user.get("role") != "coach":
                return json_response(
                    self, 403,
                    {"ok": False, "error": "Coach access required"}
                )

            token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
            chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

            if not token or not chat_id:
                return json_response(
                    self, 503,
                    {
                        "ok": False,
                        "error": "Telegram credentials are not configured"
                    }
                )

            bot = telegram_get(token, "getMe")
            chat = telegram_get(token, "getChat", {"chat_id": chat_id})

            return json_response(self, 200, {
                "ok": True,
                "telegram": {
                    "connected": True,
                    "bot_username": bot.get("username"),
                    "bot_name": bot.get("first_name"),
                    "chat_type": chat.get("type"),
                    "chat_title": chat.get("title") or chat.get("first_name"),
                }
            })

        except requests.RequestException:
            logger.warning("TELEGRAM_CONNECTION_CHECK_NETWORK_ERROR")
            return json_response(
                self, 502,
                {"ok": False, "error": "Could not reach Telegram"}
            )
        except RuntimeError as exc:
            # Telegram's description is safe to show; never log the request URL,
            # because it contains the bot token.
            return json_response(
                self, 502,
                {"ok": False, "error": "Telegram rejected the connection check",
                 "details": str(exc)[:240]}
            )
        except Exception:
            logger.exception("TELEGRAM_CONNECTION_CHECK_ERROR")
            return json_response(
                self, 500,
                {"ok": False, "error": "Telegram connection check unavailable"}
            )

    def do_POST(self):
        return json_response(
            self, 405,
            {"ok": False, "error": "Method not allowed"}
        )
