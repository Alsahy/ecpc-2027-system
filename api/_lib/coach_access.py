import json
import os
import uuid


def get_coach_team_ids(email):
    """Return explicit coach assignments.

    COACH_TEAM_ACCESS_JSON maps lowercase email addresses to arrays of team
    identifiers. Values may be Notion team UUIDs or exact team names. Names
    are normalized with casefold() and resolved uniquely against Notion.
    """
    normalized_email = (email or "").strip().lower()
    if not normalized_email:
        return None

    raw = os.environ.get("COACH_TEAM_ACCESS_JSON", "").strip()
    if not raw:
        return None

    try:
        assignments = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        raise RuntimeError("COACH_TEAM_ACCESS_JSON must contain valid JSON")

    if not isinstance(assignments, dict):
        raise RuntimeError("COACH_TEAM_ACCESS_JSON must be a JSON object")

    assigned = assignments.get(normalized_email)
    primary_email = os.environ.get("COACH_EMAIL", "").strip().lower()
    if assigned is None and normalized_email == primary_email:
        assigned = assignments.get("__primary__")
    if not isinstance(assigned, list) or not assigned:
        return None

    normalized = []
    for value in assigned:
        if not isinstance(value, str) or not value.strip():
            raise RuntimeError("Coach team assignments must be non-empty strings")
        value = value.strip()
        try:
            value = str(uuid.UUID(value))
        except ValueError:
            if len(value) > 100:
                raise RuntimeError("Coach team name is too long")
            value = value.casefold()
        if value not in normalized:
            normalized.append(value)

    return normalized or None
