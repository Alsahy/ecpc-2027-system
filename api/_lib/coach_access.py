import json
import os
import uuid


def get_coach_team_ids(email):
    """Return the explicitly assigned Notion team IDs for a coach email.

    COACH_TEAM_ACCESS_JSON must be a JSON object whose keys are normalized
    email addresses and whose values are non-empty arrays of Notion team IDs.
    Missing or malformed assignments fail closed.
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
    if not isinstance(assigned, list) or not assigned:
        return None

    team_ids = []
    for value in assigned:
        if not isinstance(value, str):
            raise RuntimeError("Coach team assignments must be string IDs")
        try:
            team_id = str(uuid.UUID(value.strip()))
        except (ValueError, AttributeError):
            raise RuntimeError("Invalid team ID in coach assignments")
        if team_id not in team_ids:
            team_ids.append(team_id)

    return team_ids or None
