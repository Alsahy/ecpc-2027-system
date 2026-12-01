ECPC - Security Step 2

Files in this patch:
- setup_notion.py: removes the embedded Notion token and reads NOTION_TOKEN from the environment.
- .gitignore: ignores local environment files and Python artifacts.

IMPORTANT:
setup_notion.py creates and modifies Notion databases using POST/PATCH. It is NOT a read-only sync script.
Do not run it with the new read-only Widget integration token. It is blocked unless
NOTION_SCHEMA_WRITE_ENABLED=true is explicitly set, and should only be used intentionally
with a separate write-enabled integration.

Do not commit .env files or paste tokens into chat.
