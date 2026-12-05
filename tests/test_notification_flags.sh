#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
config_script="$repo_root/scripts/configure_notification_flags.sh"

if [[ ! -f "$config_script" ]]; then
  echo "FAIL: configuration script not found: $config_script" >&2
  exit 1
fi

tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT

run_case() {
  local name="$1"
  local event="$2"
  local schedule="$3"
  local dispatch_reminders="$4"
  local dispatch_coach="$5"
  local expected_reminders="$6"
  local expected_coach="$7"
  local env_file="$tmp_dir/github-env"

  : > "$env_file"

  EVENT_NAME="$event" \
  SCHEDULE_REMINDERS="$schedule" \
  DISPATCH_REMINDERS="$dispatch_reminders" \
  DISPATCH_COACH_REPORT="$dispatch_coach" \
  GITHUB_ENV="$env_file" \
    bash "$config_script" >/dev/null

  local actual_reminders actual_coach
  actual_reminders="$(grep '^SEND_REMINDERS=' "$env_file" | cut -d= -f2)"
  actual_coach="$(grep '^SEND_COACH_REPORT=' "$env_file" | cut -d= -f2)"

  if [[ "$actual_reminders" != "$expected_reminders" || "$actual_coach" != "$expected_coach" ]]; then
    echo "FAIL: $name (got reminders=$actual_reminders coach_report=$actual_coach; expected reminders=$expected_reminders coach_report=$expected_coach)" >&2
    exit 1
  fi

  echo "PASS: $name"
}

run_case "scheduled reminders disabled" "schedule" "false" "" "" "false" "true"
run_case "scheduled reminders enabled" "schedule" "true" "" "" "true" "true"
run_case "manual both disabled" "workflow_dispatch" "" "false" "false" "false" "false"
run_case "manual reminders only" "workflow_dispatch" "" "true" "false" "true" "false"
run_case "manual coach report only" "workflow_dispatch" "" "false" "true" "false" "true"
run_case "manual both enabled" "workflow_dispatch" "" "true" "true" "true" "true"
run_case "unrecognized event" "pull_request" "true" "true" "true" "false" "false"

echo "All notification flag tests passed."
