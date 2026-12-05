#!/usr/bin/env bash
set -euo pipefail

: "${GITHUB_ENV:?GITHUB_ENV must point to the GitHub Actions environment file}"

event_name="${EVENT_NAME:-}"
schedule_reminders="${SCHEDULE_REMINDERS:-}"
dispatch_reminders="${DISPATCH_REMINDERS:-}"
dispatch_coach_report="${DISPATCH_COACH_REPORT:-}"

reminders=false
coach_report=false

if [[ "$event_name" == "schedule" ]]; then
  [[ "$schedule_reminders" == "true" ]] && reminders=true
  coach_report=true
elif [[ "$event_name" == "workflow_dispatch" ]]; then
  [[ "$dispatch_reminders" == "true" ]] && reminders=true
  [[ "$dispatch_coach_report" == "true" ]] && coach_report=true
fi

{
  echo "SEND_REMINDERS=$reminders"
  echo "SEND_COACH_REPORT=$coach_report"
} >> "$GITHUB_ENV"

echo "Notification configuration: event=$event_name, reminders=$reminders, coach_report=$coach_report"
