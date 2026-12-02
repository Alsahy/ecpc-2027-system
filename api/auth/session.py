from http.server import BaseHTTPRequestHandler
from api._lib.auth import get_current_user


def json_response(handler, status, data):
    import json

    body = json.dumps(data).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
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
                    self, 401, {"authenticated": False}
                )

            return json_response(
                self,
                200,
                {
                    "authenticated": True,
                    "user": {
                        "role": user["role"],
                        "email": user["email"],
                        "name": user.get("name")
                    }
                }
            )

        except Exception:
            return json_response(
                self, 500, {"error": "Session service unavailable"}
            )
