---
name: 'servicenow-authentication'
description: 'ServiceNow authentication and configuration validation using environment-selected Basic or OAuth client credentials for service-account API access.'
keywords: ['servicenow', 'authentication', 'env', 'credentials', 'validation']
---

# ServiceNow Authentication Skill

This skill validates and normalizes ServiceNow credentials from `.env` before operational incident actions are executed.

## Reuse-First Tooling Policy
- Prefer existing promoted tooling, shared functions, and approved libraries before adding new automation.
- If a new artifact is needed, extend the smallest existing one or make it promotion-ready with configurable inputs, minimal dependencies, clear logging/error handling, and a usage example.
- Avoid duplicate tooling and propagate any reusable change to relevant agents, prompts, skills, and docs.

## Required Environment Variables

- `SERVICENOW_HOST`
- `SERVICENOW_AUTH_MODE`: `basic` (default), `oauth_client_credentials`, or
  `playwright_session` (interactive browser login; HTTPS host required)
- Optional: `SERVICENOW_PLAYWRIGHT_FALLBACK` (default `true`) uses a browser
  login when Basic or OAuth credentials are rejected; actions then run as the
  signed-in user. Session module: `scripts/servicenow/playwright_session_auth.py`
- Optional: `SERVICENOW_PLAYWRIGHT_SESSION_CACHE` (default `false`) saves the
  browser session DPAPI-encrypted under `%LOCALAPPDATA%` for reuse, limited by
  `SERVICENOW_PLAYWRIGHT_SESSION_MAX_AGE_HOURS` (default `8`). Any program
  running as the same Windows user can decrypt it; enable only on user request.
  Module CLI: `--status`, `--logout` (local only; server session stays)
- Basic only: `SERVICENOW_USERNAME`, `SERVICENOW_PASSWORD`
- OAuth only: `SERVICENOW_CLIENT_ID`, `SERVICENOW_CLIENT_SECRET`
- Optional OAuth: `SERVICENOW_TOKEN_URL`, `SERVICENOW_OAUTH_SCOPE`,
  `SERVICENOW_OAUTH_CLIENT_AUTH_METHOD`
- `SERVICENOW_ASSIGNMENT_GROUPS` (comma-separated list of allowed assignment group names or sys_ids)

See `docs/SERVICENOW_AUTHENTICATION.md`. OAuth requires HTTPS. Username may remain
as a workflow identity; its password is not required or sent in OAuth mode.

## Playwright Browser Lifecycle

- For `playwright_session` or interactive fallback, use the existing shared
  ServiceNow page in the user's embedded browser; the user completes SSO/MFA.
  Inspect and navigate that page using the embedded browser page tools, and
  click or select visible controls as needed. Use page-scoped Playwright only
  when the other page tools are insufficient, such as when they cannot inspect
  an iframe. Do not launch a separate Chrome window or use the computer-use
  desktop UI.
- If fields, controls, or the workflow are unclear, consult the application's
  Help/Learn guidance and ask the user for a choice or clarification rather
  than guessing. Preserve all existing scope and approval safeguards.
- Keep the same page and session open through all tasks, delegated subtasks,
  handoffs, and verification; do not close, release, dispose, or log out until
  all are complete. Coordinate without exporting cookies. If the required page
  ID or shared session is unavailable to a participant, the session is lost,
  or tooling cannot honor this lifecycle, stop the affected work and report
  the limitation; never bypass authentication, authorization, or a 403.
- This in-workflow lifetime does not authorize persistence across runs. The
  encrypted session cache remains opt-in only, with the safeguards above. Never
  print, export, or copy session cookies.
- The current `scripts/servicenow/playwright_session_auth.py` launches its own
  browser and closes it immediately after authentication. Do not use it directly
  or via automatic fallback for this workflow. If a client cannot avoid that
  fallback while meeting these requirements, stop and report the limitation.

## Responsibilities

1. Validate required credential fields exist
2. Validate host format (`http://` or `https://`)
3. Normalize host by removing trailing slash
4. Provide safe config object for downstream skills
5. Protect secrets from logs and user-facing messages
6. Parse and validate designated assignment groups allowlist

## Validation Failure Conditions

- Missing one or more required variables
- Invalid host format
- Empty username or password in Basic mode
- Invalid mode, missing OAuth credentials, or unsafe OAuth token URL
- Missing or empty assignment group allowlist

## Security Rules

- Never print plaintext password
- Never include credentials in stack traces shown to users
- Never write secrets to generated files

## Integration

Primary consumer:
- `servicenow-incident-operations`

Implementation file:
- `servicenow_env.py`
