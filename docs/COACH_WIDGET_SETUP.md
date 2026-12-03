# Coach Widget setup

The Coach Android widget is designed for one Coach account: the Google account configured in the Vercel environment variable `COACH_EMAIL`.

## Required configuration

- Keep the existing `COACH_EMAIL` value set to the Coach's verified Google account.
- No `COACH_TEAM_ACCESS_JSON` variable is required.
- The Coach Widget automatically reads all teams from the configured Notion Teams database. It does not require per-team assignment records.

After changing `COACH_EMAIL`, redeploy the Vercel project and sign in again on the Coach device.

## Coach widget behavior

- Compact mode shows trainee count, trainees with a solve recorded today, attention count, overdue tasks, and pending shared team tasks.
- Expanded mode adds up to two attention rows.
- The widget switches presentation when its minimum height reaches 190dp.
- The widget is display-only. Selecting its heading or attention area opens the Coach dashboard.
- Attention rules currently flag members with at least two overdue personal tasks, or a member with a task due today and no solve recorded today. These are prompts for coach review, not judgments about effort.

## Security

Only the Google account matching `COACH_EMAIL` receives the Coach device role. Other authorized accounts must exist as trainees in the Members database. Coach and trainee device tokens remain role-separated, and the widget cache is encrypted using Android Keystore.
