#!/usr/bin/env bash
set -euo pipefail

ANDROID_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GRADLE_VERSION="8.13"
GRADLE_HOME="${HOME}/.gradle/manual/gradle-${GRADLE_VERSION}"
SDK_ROOT="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"

if [[ -z "${SDK_ROOT}" ]]; then
  echo "Android SDK not found. Set ANDROID_HOME or ANDROID_SDK_ROOT first." >&2
  exit 1
fi

if [[ ! -x "${GRADLE_HOME}/bin/gradle" ]]; then
  mkdir -p "$(dirname "${GRADLE_HOME}")"
  ARCHIVE="$(mktemp)"
  trap 'rm -f "${ARCHIVE}"' EXIT
  curl --fail --location --silent --show-error \
    "https://services.gradle.org/distributions/gradle-${GRADLE_VERSION}-bin.zip" \
    --output "${ARCHIVE}"
  unzip -q "${ARCHIVE}" -d "$(dirname "${GRADLE_HOME}")"
fi

exec "${GRADLE_HOME}/bin/gradle" \
  --no-daemon \
  -p "${ANDROID_DIR}" \
  :app:assembleDebug \
  "$@"
