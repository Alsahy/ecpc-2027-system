# Coach Widget setup

The Coach Android widget uses a separate device token and a server-side team allowlist.

## Required Vercel environment variable

Create `COACH_TEAM_ACCESS_JSON` in the Vercel project settings. Its value must be a JSON object mapping each coach's lowercase Google account email to the exact team names or Notion page IDs of the teams assigned to that coach.

Example (replace every placeholder with real values):

```json
{
  "__primary__": [
    "Ba7r",
    "Samadony"
  ],
  "another-coach@example.com": [
    "Another Team"
  ]
}
```

- Team entries may be exact team names (recommended for easier setup) or Notion page UUIDs from the Teams database. Team names are case-insensitive but must resolve to exactly one team.
- Use `__primary__` for the existing `COACH_EMAIL` account. Additional coach entries use their lowercase Google email.
- A coach with no explicit entry is not authorized for Coach device access.
- A device token stores the assigned team identifiers and is rejected if the allowlist changes.
- Never put this mapping in frontend JavaScript or commit real emails/team IDs to the repository.

After adding or changing this variable, redeploy the Vercel project so the serverless functions receive the updated configuration.

## Coach widget behavior

- Compact mode shows trainee count, trainees with a solve recorded today, attention count, overdue tasks, and pending shared team tasks.
- Expanded mode adds up to two attention rows.
- The widget switches presentation when its minimum height reaches 190dp.
- The widget is display-only. Selecting its heading or attention area opens the Coach dashboard.
- Attention rules currently flag members with at least two overdue personal tasks, or a member with a task due today and no solve recorded today. These are prompts for coach review, not judgments about effort.

## Security

Coach device tokens are separate from trainee access at the data endpoint. The Coach widget endpoint only returns teams listed in the server-side allowlist and members/tasks related to those teams. The widget cache is encrypted using Android Keystore.