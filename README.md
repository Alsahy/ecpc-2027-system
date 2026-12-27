# ECPC 2027 System

An integrated team-management and training-continuity platform built to support ECPC 2027 preparation.

The system connects trainees, teams, coaches, tasks, deadlines, daily problem-solving activity, automated reminders, team reports, and Android home-screen widgets.

## Project Goals

The platform focuses on **commitment and continuity** throughout the ECPC preparation journey.

It aims to:
- Give trainees a clear view of their tasks and deadlines.
- Help coaches monitor team progress and identify members who need attention.
- Keep team and individual tasks organized through Notion.
- Automate daily synchronization and reminders.
- Generate periodic team reports.
- Provide Android home-screen widgets for quick access to relevant information.

## Main Features

### Trainee Dashboard
- View personal and team information.
- View individual and shared team tasks.
- Track deadlines and task completion.
- Access relevant Codeforces information and links.
- Interact with the system through the configured Google Apps Script integration.

### Coach Dashboard
- Access team and member information.
- Monitor task completion and member activity.
- Review team-level tasks and individual assignments.
- Access coach-oriented management functionality.

### Android Companion App
- Native Android home-screen widgets for trainees and coaches.
- Google identity authentication.
- Dedicated device access tokens.
- Encrypted local token and widget-data storage.
- Periodic background refresh and manual refresh.
- Support for widget themes and resizing.

### Automation
- Daily Notion synchronization.
- Aggregated Telegram reminders.
- Optional manual reminder execution.
- Team PDF report generation.
- Optional AI-generated report analysis through Gemini.

## Architecture Overview

| Layer | Technology / Responsibility |
|---|---|
| Web frontend | HTML, CSS, JavaScript |
| Primary data source | Notion API |
| Web integrations | Google Apps Script |
| Backend | Python serverless functions on Vercel |
| Authentication | Google Identity, session authentication |
| Session and device-token storage | Upstash Redis |
| Automation | GitHub Actions |
| Notifications | Telegram Bot API |
| AI report analysis | Gemini API |
| Android app | Kotlin, AndroidX, Jetpack components |
| Android background work | WorkManager |

Notion is the primary data source. The web frontend uses the configured Apps Script integration for selected operations and reads generated `data.json` where applicable. The Android app communicates with dedicated Vercel API endpoints.

## Repository Structure

```text
.
├── .github/
│   └── workflows/
│       ├── daily_sync.yml
│       └── generate_reports.yml
├── android/
│   ├── app/
│   ├── gradle/
│   ├── build.gradle.kts
│   ├── settings.gradle.kts
│   └── README.md
├── api/
│   ├── _lib/
│   │   ├── auth.py
│   │   └── device_auth.py
│   ├── data/
│   │   ├── team.py
│   │   └── coach_widget.py
│   └── device.py
├── automation.py
├── generate_report.py
├── setup_notion.py
├── index.html
├── team.html
├── coach-x7k9m2.html
├── data.json
├── db_ids.json
├── requirements.txt
├── pyproject.toml
├── vercel.json
├── README.md
└── PROJECT_CONTEXT.md
```

Some generated, local, or environment-specific files are intentionally excluded from version control.

## Backend API

The Android device API exposes these operations:

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/auth/device` | Exchange a verified Google credential for a device token |
| POST | `/api/auth/device_revoke` | Revoke the current device token |
| GET | `/api/data/widget_device` | Retrieve trainee widget data |
| GET | `/api/data/coach_widget` | Retrieve coach widget data |

The web data endpoint is implemented in `api/data/team.py` and uses the configured Vercel function route.

### Access Control

- Google identity is verified on the backend.
- Device tokens are stored in Redis using an HMAC-derived key.
- Device tokens expire after 30 days.
- Trainee access is restricted to the member's current team.
- Coach access is determined by the configured primary coach account.
- Device membership and team assignments are revalidated against Notion.

See `PROJECT_CONTEXT.md` for the detailed API contracts and authorization logic.

## Configuration

Secrets and environment-specific values must never be committed to Git.

Configure the required variables in the appropriate environment.

### Core Notion Configuration
- `NOTION_TOKEN`
- `TEAMS_DB_ID`
- `MEMBERS_DB_ID`
- `TASKS_DB_ID`
- `EXCUSES_DB_ID`

### Authentication and Redis
- `GOOGLE_CLIENT_ID`
- `SESSION_SECRET`
- `UPSTASH_REDIS_REST_URL`
- `UPSTASH_REDIS_REST_TOKEN`
- `COACH_EMAIL`

### Telegram
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `SEND_REMINDERS`

### Gemini
- `GEMINI_API_KEY`
- `GEMINI_MODEL`

### Android Build
- `ECPC_GOOGLE_WEB_CLIENT_ID`

The Android Google web client ID is supplied through Gradle properties or the environment. Do not put credentials directly into source files.

Consult the source code and `PROJECT_CONTEXT.md` before changing configuration names or authentication behavior.

## Local Development

### Python

The root project declares Python 3.12.

Install dependencies using the project's selected Python environment and package manager.

```bash
python3 -m pip install -r requirements.txt
```

Check Python syntax:

```bash
python3 -m compileall -q api
```

### Android

Requirements:
- JDK 17
- Android SDK Platform 36
- Android Build Tools 36.0.0
- Gradle wrapper 8.13
- Android Gradle Plugin 8.11.1
- Kotlin 2.2.21

Build and run unit tests:

```bash
cd android
./gradlew testDebugUnitTest assembleDebug
```

The debug APK is generated under:

```text
android/app/build/outputs/apk/debug/
```

A successful build does not by itself verify Google sign-in or widget behavior on a physical device.

## Automation

### Daily Sync and Reminders

`.github/workflows/daily_sync.yml`:
- Runs on a scheduled trigger.
- Can also be started manually.
- Reads Notion data and updates `data.json`.
- Can send Telegram reminders according to the workflow inputs and environment configuration.

### Team PDF Reports

`.github/workflows/generate_reports.yml`:
- Is manually triggered.
- Accepts a start date and end date.
- Can generate a report for one team or all teams.
- Sends generated reports through Telegram.

## Deployment

The production web application is configured for Vercel.

Production URL:

https://ecpc-2027-system.vercel.app

Deployment configuration is maintained in `vercel.json`.

Do not deploy, change production environment variables, or modify production data without explicit authorization and a review of the impact.

## Security Notes

- Never commit `.env` files, access tokens, API keys, private keys, or local Android signing credentials.
- Do not expose secret values in logs, documentation, screenshots, or issue reports.
- Preserve the existing authentication and team-isolation checks.
- Review changes to device-token issuance, revocation, and Redis key derivation carefully.
- Treat Notion as the authoritative source for membership and team assignments.
- Do not weaken authorization to make a frontend or widget feature work.

## Current Verification Status

Previously verified:
- Python backend syntax compilation.
- Android unit tests.
- Android debug APK build.
- Vercel production build.
- Source-file secret scan.
- Rewritten Git history scan in a separate cleanup clone.

Not yet verified end-to-end:
- Android Google sign-in on a physical device or emulator.
- Real-world widget refresh and rendering across launchers.
- Full production workflow behavior after the latest local changes.

The Git history cleanup has not yet been integrated into the original working repository or pushed to the remote.

## Further Documentation

See **[PROJECT_CONTEXT.md](PROJECT_CONTEXT.md)** for:
- Detailed architecture.
- API request and response behavior.
- Authentication and authorization rules.
- Notion data model.
- Android implementation details.
- Automation and deployment configuration.
- Known gaps and verification status.
- Instructions for safely continuing development.
