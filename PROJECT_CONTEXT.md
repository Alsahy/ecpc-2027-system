# ECPC 2027 System — Technical Project Context

This document is a technical handoff for developers and AI coding tools continuing work on the ECPC 2027 System.

It describes the known architecture, important implementation decisions, API behavior, security boundaries, current verification status, and constraints for future changes.

Do not treat this document as permission to modify production systems, publish commits, rewrite Git history, or delete project files.

---

# 1. Project Purpose

The ECPC 2027 System supports the organization and continuity of an ECPC training community.

Its primary objective is commitment and consistency:
- Make assignments and deadlines visible.
- Support daily problem-solving habits.
- Give trainees access to relevant team information.
- Help coaches identify members who need attention.
- Reduce repetitive manual follow-up through automation.
- Provide a mobile home-screen widget experience.

This is an integrated system, not an isolated dashboard or a demo application.

# 2. High-Level Architecture

The system has five major areas:

1. Web frontend.
2. Python backend and Vercel API.
3. Notion data layer.
4. Scheduled automation and reporting.
5. Native Android companion application.

## 2.1 Web Frontend

Known root-level frontend files:

- `index.html`
- `team.html`
- `coach-x7k9m2.html`

Supporting files:
- `data.json`
- `db_ids.json`

The frontend uses JavaScript `fetch()` calls to interact with configured services.

The inspected references show:
- Google Apps Script is used for selected read/write operations.
- `data.json` is fetched directly by some pages.
- Notion operations are not implemented exclusively through the Vercel API.

Do not replace the Apps Script integration or change its contract without inspecting its current implementation and understanding its dependencies.

The configured Apps Script URL and deployment settings are environment-specific and must not be invented or exposed in public documentation.

## 2.2 Python Backend

The backend uses Python HTTP handlers compatible with the Vercel Python function environment.

Important modules:

```text
api/
├── device.py
├── _lib/
│   ├── auth.py
│   └── device_auth.py
└── data/
    ├── team.py
    └── coach_widget.py
```

Responsibilities:

- `api/_lib/auth.py`: session authentication, Redis-backed session operations, member lookup, and current-user resolution.
- `api/_lib/device_auth.py`: Google credential verification and device-token lifecycle.
- `api/device.py`: device-token issuance, revocation, and trainee widget data.
- `api/data/team.py`: Notion querying, record normalization, and authenticated team data.
- `api/data/coach_widget.py`: coach-only widget summary and attention alerts.

The code uses `BaseHTTPRequestHandler` and returns JSON responses.

## 2.3 Notion

Notion is the primary data source.

The implementation uses these database environment variables:

- `TEAMS_DB_ID`
- `MEMBERS_DB_ID`
- `TASKS_DB_ID`
- `EXCUSES_DB_ID`

The main data API reads Teams, Members, and Tasks.

The Notion API version currently used by the team data module is:

`2022-06-28`

The task title property is named `Name`, with fallback handling for `Task Name`.

Other property names used by the inspected code include:

### Members
- `Name`
- `Handle`
- `Codeforces`
- `Codeforces Handle`
- `Academic Year`
- `CF Profile URL`
- `Other Links`
- `Solved Today?`
- `Streak`
- `Team`
- `WhatsApp`

### Teams
- `Team Name`
- `Name`
- `Plan`
- `Members`

### Tasks
- `Name`
- `Task Name`
- `Category`
- `Priority`
- `Deadline`
- `Check`
- `Custom URL`
- `URL`
- `Member`
- `Team`

Do not rename Notion properties without updating all dependent code, Apps Script logic, automations, and integrations.

## 2.4 Redis

Redis is used by the authentication implementation for session and device-token-related data.

The device-token implementation:
- Derives the Redis key using HMAC-SHA256.
- Uses `SESSION_SECRET` as the HMAC secret.
- Requires a secret length of at least 32 bytes.
- Stores the device identity record with a Redis expiration.
- Does not use the raw device token as the Redis key.

The session implementation is in `api/_lib/auth.py`.

Inspect the full implementation before changing session formats, Redis key names, or authentication behavior.

## 2.5 Android

The native Android application is located in `android/`.

Package:

`com.ecpc2027.widget`

Main technologies:
- Kotlin
- AndroidX
- Credential Manager
- Google Identity
- Preferences DataStore
- Android Keystore
- AES-GCM
- WorkManager
- App widgets and RemoteViews
- Jetpack Glance components are also present in the source tree.

The project contains both classic AppWidget/RemoteViews implementation files and Glance-related files. Do not assume every Glance class is part of the active rendering path. Inspect references before changing or removing any implementation.

# 3. Authentication and Authorization

## 3.1 Device Authentication Flow

The Android application obtains a Google credential through Credential Manager.

The backend verifies the Google ID token using:

- `google.oauth2.id_token.verify_oauth2_token`
- `google.auth.transport.requests.Request`
- `GOOGLE_CLIENT_ID`

The backend checks:
- The token is valid.
- An email is present.
- The email is verified.
- The account is authorized.

The backend then issues an application-specific device token.

## 3.2 Device Token

The token:
- Has an `ecpcd_` prefix.
- Is generated using a cryptographically secure random token generator.
- Has a 30-day TTL.
- Is sent to clients as a Bearer token.
- Is stored in Redis under an HMAC-derived key.
- Can be revoked.

The Redis record contains the user's role and identity information, including creation time.

`get_device_user()` revalidates the user against current authorization data.

For trainees, it checks that:
- The account is still a recognized member.
- The member ID still matches the stored record.
- The current team ID still matches the stored record.

For coaches, it checks that the account still matches the configured `COACH_EMAIL`.

This revalidation is intentional. Do not remove it as an optimization without a security review.

## 3.3 Roles

There are two relevant roles:

### Coach
The primary coach account is selected using:

`COACH_EMAIL`

The coach can access all configured teams through the coach-authorized APIs.

### Trainee
Other authorized accounts must be found in the Members database.

Trainee access is restricted to their current member and team records.

Do not trust role, member ID, or team ID supplied by the client. The backend must derive authorization from verified identity and current server-side data.

# 4. API Contracts

The following contracts are based on the inspected source code.

## 4.1 Device Token Issuance

Endpoint:

`POST /api/auth/device`

The Vercel rewrite routes this request to:

`/api/device?action=issue`

Request body:

```json
{
  "credential": "<Google ID token>"
}
```

Successful response:

```json
{
  "ok": true,
  "access_token": "<application device token>",
  "token_type": "Bearer",
  "expires_in": 2592000,
  "user": {
    "role": "trainee",
    "name": "Example",
    "handle": "example",
    "email": "example@example.com",
    "team_assignments": []
  }
}
```

The `user` fields are assembled from the authorized user record. Some fields may be empty or absent depending on the account.

Relevant error statuses:
- `400`: invalid request or missing credential.
- `401`: invalid Google identity.
- `403`: account is not authorized.
- `500`: authentication service failure.

The response's `expires_in` is based on `DEVICE_TOKEN_TTL`.

## 4.2 Device Token Revocation

Endpoint:

`POST /api/auth/device_revoke`

Vercel rewrite:

`/api/device?action=revoke`

The client sends the current token in the Authorization header:

```http
Authorization: Bearer ecpcd_...
```

Successful response:

```json
{
  "ok": true
}
```

Invalid or missing authentication returns `401`.

Revocation deletes the HMAC-derived token key from Redis.

## 4.3 Trainee Widget Data

Endpoint:

`GET /api/data/widget_device`

Vercel rewrite:

`/api/device?action=data`

Requires:

```http
Authorization: Bearer <device-token>
```

The endpoint:
1. Validates the device token.
2. Confirms the user is a trainee with a valid member and team.
3. Queries members in the authorized team.
4. Confirms the authenticated member is present in that team.
5. Queries tasks related to the member or team.
6. Filters task relationships to valid personal/shared task shapes.
7. Computes deadline information using `Africa/Cairo`.

The response includes:

- `ok`
- `generated_on`
- `user`
- `summary`
- `tasks`

User information includes:
- Name
- Handle
- Team name
- Solved-today state
- Streak

Summary includes:
- Open tasks
- Completed tasks
- Overdue tasks
- Tasks due today

Only open tasks are returned in the `tasks` array, with a maximum of five tasks.

Tasks are ordered by:
1. Tasks with deadlines before tasks without deadlines.
2. Earlier deadlines first.
3. Task name as a tie-breaker.

Each task includes:
- Its normalized Notion fields.
- `scope`: `personal` or `team`.
- `is_overdue`.
- `days_until_deadline`.

The task relationship rules are strict:

### Personal Task
- Exactly one related member.
- No related team.
- The member must be the authenticated trainee.

### Shared Team Task
- Exactly one related team.
- No related member.
- The team must be the authenticated trainee's team.

Do not broaden these rules without considering cross-team data leakage.

## 4.4 Coach Widget Data

Endpoint:

`GET /api/data/coach_widget`

Requires a valid device Bearer token and the coach role.

The handler:
1. Validates the device identity.
2. Rejects non-coach accounts.
3. Loads all configured teams.
4. Loads members belonging to those teams.
5. Loads shared team tasks and personal member tasks.
6. Calculates team-wide activity and deadline metrics.
7. Generates attention alerts.

The response includes:
- `ok`
- `generated_on`
- `coach`
- `teams`
- `summary`
- `attention`

Summary fields:
- `total_trainees`
- `solved_today`
- `not_solved_today`
- `needs_attention`
- `overdue_tasks`
- `due_today_tasks`
- `pending_team_tasks`
- `open_personal_tasks`

Attention alert types currently implemented:

### `multiple_overdue`
A member has at least two overdue tasks.

Priority:

`high`

### `due_today_not_solved`
A member has one or more tasks due today and has not recorded a solve today.

Priority:

`normal`

Alerts are sorted by:
1. High priority first.
2. Larger count first.
3. Member name alphabetically.

The response returns at most eight alerts.

All date comparisons use the Cairo timezone.

## 4.5 Web Team Data API

The handler is implemented in:

`api/data/team.py`

It uses the session-based authentication function:

`get_current_user(self)`

The endpoint:
1. Authenticates the current user.
2. Loads team records.
3. Determines visible team IDs.
4. Loads authorized member records.
5. Enriches members with team name and plan.
6. Loads relevant task records.
7. Attaches personal tasks to members.
8. Returns shared team tasks separately.

The response shape is:

```json
{
  "ok": true,
  "role": "trainee",
  "teams": [],
  "members": [],
  "team_tasks": []
}
```

The exact external URL depends on the Vercel function route configuration.

### Coach Behavior
- Can access all configured teams.
- Loads all members.
- Receives member records with `include_private=True`.
- The current private field explicitly included by `member_record()` is WhatsApp.
- Can load all tasks.

### Trainee Behavior
- Can access only their assigned team.
- The authenticated member must be present in the fetched team members.
- Receives team tasks and individual tasks associated with members in their authorized team.
- Does not receive private WhatsApp fields.

### Task Attachment Rules

Shared team task:
- Exactly one team relation.
- No member relation.
- Team must be visible to the current user.

Individual task:
- Exactly one member relation.
- No team relation.
- Member must be in the authorized member map.

Internal relationship fields are removed from the returned task records after they have been used for authorization and attachment.

# 5. Notion Record Normalization

The data layer exposes helper functions:

- `query_database()`
- `text_property()`
- `relation_ids()`
- `rollup_values()`
- `select_property()`
- `member_record()`
- `team_record()`
- `task_record()`
- `json_response()`

`query_database()`:
- Uses the Notion database query endpoint.
- Requests up to 100 records per page.
- Handles pagination through `next_cursor`.
- Supports optional Notion filters.
- Uses request timeouts.
- Logs failed query status without logging the Notion token.

`member_record()` normalizes member data and optionally includes private WhatsApp information.

`team_record()` normalizes team identity, name, plan, and member relations.

`task_record()` normalizes:
- Task name
- Category rollup
- Priority
- Deadline
- Completion checkbox
- Custom URL or URL rollup
- Member relations
- Team relations

Be careful when changing normalization helpers: multiple API handlers depend on them.

# 6. Android Implementation

## 6.1 Build Configuration

Known project configuration:

| Setting | Value |
|---|---|
| Package | `com.ecpc2027.widget` |
| Gradle wrapper | 8.13 |
| Android Gradle Plugin | 8.11.1 |
| Kotlin | 2.2.21 |
| Compile SDK | 36 |
| Target SDK | 36 |
| Minimum SDK | 26 |
| JVM | 17 |
| Version code | 1 |
| Version name | 0.1.0 |

The API base URL is currently configured as:

`https://ecpc-2027-system.vercel.app`

The Google web client ID is supplied through:

`ECPC_GOOGLE_WEB_CLIENT_ID`

It can be provided using Gradle properties or an environment variable.

Never commit the actual client configuration if it contains sensitive environment-specific information.

## 6.2 Main Components

The inspected source includes components for:

- Main activity and sign-in.
- Credential Manager integration.
- Device token exchange.
- Device API client.
- Encrypted token storage.
- Encrypted trainee widget cache.
- Encrypted coach widget cache.
- Trainee widget receiver and updater.
- Coach widget receiver and updater.
- Widget refresh worker.
- WorkManager scheduling.
- Widget theme preferences.
- Glance-related widget/action components.

Important source files include:

- `DeviceTokenStore.kt`
- `DeviceApi.kt`
- `CoachWidgetCacheStore.kt`
- `WidgetCacheStore.kt`
- `WidgetRefreshScheduler.kt`
- `WidgetRefreshWorker.kt`
- `WidgetThemeStore.kt`
- `MainActivity.kt`
- `EcpcWidgetUpdater.kt`
- `CoachWidgetUpdater.kt`
- `CoachWidgetReceiver.kt`

Inspect the complete source and references before changing class responsibilities or removing files.

## 6.3 Local Security

The Android implementation uses:
- Android Keystore.
- AES-GCM encryption.
- Preferences DataStore.
- Encrypted token persistence.
- Encrypted widget snapshot caches.

The application has handling for corrupted encrypted token data and reauthentication requirements.

Do not replace encrypted storage with plaintext preferences.

## 6.4 Background Refresh

The app uses WorkManager for periodic background refresh.

The known intended interval is 30 minutes.

There is also a manual refresh mechanism.

Android background execution is subject to OS scheduling constraints. Do not promise exact refresh timing.

## 6.5 Widget Behavior

The trainee widget focuses on tasks and deadlines.

The coach widget presents a summarized team view and attention alerts.

The trainee widget should not become a general analytics dashboard. Preserve its focused purpose unless the product requirements explicitly change.

The coach widget and trainee widget have different data models and should remain separate where their behavior differs.

## 6.6 Android Verification

Previously verified:
- `testDebugUnitTest`
- `assembleDebug`
- APK generation.

Not verified end-to-end:
- Google sign-in on a real device or emulator.
- Actual device-token exchange from the installed app.
- Widget rendering on different launchers and screen sizes.
- Real background refresh under Android power-management conditions.
- Release signing and distribution.

A successful Gradle build is not proof that the complete mobile authentication flow works.

# 7. Automation and Reporting

## 7.1 Daily Sync

File:

`.github/workflows/daily_sync.yml`

Workflow name:

`ECPC 2027 Daily Sync & Reminders`

Triggers:
- Scheduled cron.
- Manual `workflow_dispatch`.

Scheduled cron:

`0 19 * * *` UTC

This corresponds to 21:00 Cairo during UTC+2 periods. Cairo's UTC offset changes seasonally, so this cron does not guarantee 21:00 local time throughout the year.

Manual input:
- `send_reminders`

The workflow:
1. Checks out the repository.
2. Sets up Python 3.11.
3. Installs `requests`.
4. Runs `automation.py`.
5. Commits and pushes `data.json` if it changed.

Required workflow secrets:
- `NOTION_TOKEN`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

The `SEND_REMINDERS` environment variable controls reminder sending.

The workflow currently requests:

`permissions: contents: write`

Review this permission and the automated commit behavior before changing repository permissions or branch protection.

## 7.2 Team PDF Reports

File:

`.github/workflows/generate_reports.yml`

Workflow name:

`Generate Team PDF Reports`

Manual inputs:
- `start_date`
- `end_date`
- `team_name`

An empty team name triggers all-team reporting.

The workflow:
1. Installs system dependencies and Arabic fonts.
2. Sets up Python 3.11.
3. Installs report-generation dependencies.
4. Runs `generate_report.py`.
5. Sends generated reports to the configured Telegram destination.

Required secrets:
- `NOTION_TOKEN`
- `GEMINI_API_KEY`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

Gemini analysis is optional in the report-generation implementation when its API key is unavailable.

## 7.3 Python Version Difference

The root project declares Python 3.12 in:
- `.python-version`
- `pyproject.toml`

The inspected GitHub Actions workflows use Python 3.11.

Do not silently change either side. First verify dependency compatibility and the intended runtime for each workflow.

# 8. Vercel Deployment

Production URL:

`https://ecpc-2027-system.vercel.app`

The current `vercel.json` contains:

```json
{
  "framework": null,
  "buildCommand": "mkdir -p public && cp *.html data.json public/",
  "outputDirectory": "public",
  "rewrites": [
    {
      "source": "/api/auth/device",
      "destination": "/api/device?action=issue"
    },
    {
      "source": "/api/auth/device_revoke",
      "destination": "/api/device?action=revoke"
    },
    {
      "source": "/api/data/widget_device",
      "destination": "/api/device?action=data"
    }
  ]
}
```

The coach widget endpoint is implemented in:

`api/data/coach_widget.py`

Its direct route is expected to be provided by the Vercel function routing behavior.

Do not add rewrites or new serverless functions without checking the current Vercel function count and deployment constraints.

The project previously encountered Vercel Hobby function-count concerns. Prefer preserving the existing consolidated device handler when adding compatible device actions.

Previously verified:
- Vercel production build using `npx vercel@latest build --prod`.

A successful local Vercel build does not prove that every production integration is operational.

# 9. Environment Variables

Names only. Never write actual values in this file or in logs.

## Notion
- `NOTION_TOKEN`
- `TEAMS_DB_ID`
- `MEMBERS_DB_ID`
- `TASKS_DB_ID`
- `EXCUSES_DB_ID`

## Authentication
- `GOOGLE_CLIENT_ID`
- `SESSION_SECRET`
- `COACH_EMAIL`

## Redis
- `UPSTASH_REDIS_REST_URL`
- `UPSTASH_REDIS_REST_TOKEN`

## Telegram
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `SEND_REMINDERS`

## Gemini
- `GEMINI_API_KEY`
- `GEMINI_MODEL`

## Android
- `ECPC_GOOGLE_WEB_CLIENT_ID`

The root automation, reporting scripts, and backend functions may use overlapping but not identical subsets of these variables.

Do not assume that a variable required by one runtime is automatically available in another runtime.

# 10. Security and Data Boundaries

These are critical invariants.

1. Never commit secrets.
2. Never log raw tokens or credentials.
3. Never trust client-supplied roles or team IDs.
4. Revalidate trainee membership and team assignment.
5. Preserve coach-only authorization checks.
6. Preserve team isolation.
7. Keep private member fields restricted to authorized coach paths.
8. Preserve HMAC-derived Redis keys for device tokens.
9. Preserve device-token expiration and revocation.
10. Keep Android token and cache data encrypted.
11. Avoid returning internal Notion relation IDs unless the API contract requires them.
12. Do not broaden task filters without checking cross-team data exposure.

A previous repository history scan found a historical Notion token in an old commit. A separate cleanup clone was rewritten and scanned successfully, but that rewritten history has not yet been integrated into the original working repository or pushed.

The working source was also updated to read the Notion token from the environment.

Do not restore the old hardcoded token or the historical commit containing it.

# 11. Current Project State

The following status reflects the last recorded project checks. Re-run relevant checks before relying on them after further changes.

## Verified Previously
- Android source restored into the working project.
- Android unit tests passed.
- Android debug APK built successfully.
- Python API syntax compilation passed.
- Required Python authentication dependency imports succeeded.
- Vercel production build succeeded.
- Required production environment-variable presence was checked.
- Local build artifacts and environment files were excluded through `.gitignore`.
- Source-only secret scan found no leaks.
- Rewritten cleanup clone history scan found no leaks.
- A backup Git bundle was created and verified.

## Not Yet Verified
- Physical-device Android authentication and widget behavior.
- Full end-to-end production API behavior after the latest local changes.
- Final public repository state.
- Integration of rewritten Git history into the original working repository.
- Final public release readiness after documentation review.

## Git History Cleanup

A separate cleanup clone exists at:

`/tmp/ecpc-2027-system-history-cleanup`

A backup bundle exists at:

`/tmp/ecpc-2027-system-before-history-cleanup.bundle`

The original working repository contains local modifications and untracked restored project files.

Do not run destructive reset, clean, checkout, or history-rewrite commands in the original working directory.

Do not force-push rewritten history without explicit approval.

# 12. Known Documentation and Configuration Gaps

- `android/README.md` contains statements that may be stale, including wrapper-file and Android workflow references. Verify against the current repository before relying on them.
- The root frontend uses a configured Apps Script integration whose full contract should be inspected before modifying it.
- Redis environment variable names are documented from the inspected `api/_lib/auth.py` implementation.
- Python runtime versions differ between root configuration and GitHub Actions.
- The daily cron is fixed to UTC and does not follow Cairo daylight-saving changes.
- Android real-device testing remains outstanding.
- Release signing and distribution have not been verified.

Do not hide these gaps by describing them as completed features.

# 13. Development Rules for AI Coding Tools

Any AI coding tool continuing this project must follow these rules.

## Before Editing
1. Inspect the current Git status.
2. Read this file and the root README.
3. Inspect the relevant implementation and its callers.
4. Identify API contracts and dependencies.
5. Preserve existing user changes.
6. Separate verified facts from assumptions.

## While Editing
1. Make the smallest safe change.
2. Preserve existing features and architecture.
3. Do not remove files merely because they appear unused.
4. Do not replace a working integration without understanding its contract.
5. Do not change database property names casually.
6. Do not weaken authentication or authorization.
7. Do not introduce new serverless functions without checking deployment constraints.
8. Do not expose or copy secrets into source files.
9. Do not add unrelated refactoring to a targeted fix.
10. Keep trainee and coach behavior separate where requirements differ.

## Before Declaring Completion
Run the relevant checks, which may include:

```bash
python3 -m compileall -q api
git diff --check
```

For Android:

```bash
cd android
./gradlew testDebugUnitTest assembleDebug
```

For Vercel:

```bash
npx vercel@latest build --prod
```

Only claim a test passed if it was actually executed and its result was inspected.

## Actions Requiring Explicit Human Approval
- Committing changes.
- Pushing to GitHub.
- Force-pushing or rewriting remote history.
- Making the repository public.
- Deploying to production.
- Changing production secrets or environment variables.
- Deleting project files or data.
- Changing Notion databases or production records.
- Revoking production credentials.
- Publishing or distributing Android builds.

## Final Principle

Treat this repository as an existing integrated production-oriented system.

The goal is to improve and complete it while preserving its working components, data boundaries, security decisions, and operational behavior—not to rebuild it from scratch or simplify it by removing functionality.
