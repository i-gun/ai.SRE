---
name: 'jira-issue-operations'
description: 'Jira Cloud issue operations including Windows auth-broker issue lookup and direct-auth project, dashboard, search, issue, comment, and linking workflows.'
keywords: ['jira', 'issue', 'jql', 'dashboard', 'comment', 'link']
---

# Jira Issue Operations Skill

This skill provides Jira Cloud operational capabilities for project discovery and issue lifecycle management. On Windows, opt-in broker mode supports read-only issue lookup without exposing Jira credentials to the client.

## Reuse-First Tooling Policy
- Prefer existing promoted tooling, shared functions, and approved libraries before adding new automation.
- If a new artifact is needed, extend the smallest existing one or make it promotion-ready with configurable inputs, minimal dependencies, clear logging/error handling, and a usage example.
- Avoid duplicate tooling and propagate any reusable change to relevant agents, prompts, skills, and docs.

## Local Field Catalog Preference
- For any field lookup, field-name resolution, custom-field reference, or create/update payload mapping, prefer `data/jira_field_catalog_2026-08-19T100449Z.json` before making live Jira metadata calls.
- Fall back to live metadata such as `/rest/api/3/issue/createmeta` only when the local catalog is unavailable, stale for the requested project/issue type, or missing the needed field detail.
- Report whether the local catalog or live metadata was used when field resolution affects the operation.

## Credential Requirements

On Windows with `JIRA_BROKER_MODE=true`, configure `AISRE_AUTH_BROKER_CONFIG` and `AISRE_AUTH_BROKER_PIPE`, run the broker authentication check, and use `JiraClient.from_env().get_issue(issue_key)`. This path returns only summary, status, and updated fields; unsupported operations fail closed. Do not fall back to `.env` if the broker or Jira rejects the request. See [broker setup](../../../docs/LOCAL_AUTHENTICATION_BROKER.md).

Otherwise:

The skill expects these variables in `.env`:
- `JIRA_HOST` (example: `https://your-domain.atlassian.net`)
- `JIRA_USERNAME`
- `JIRA_API_TOKEN`

Security rules:
- Do not log credential values
- Do not commit `.env`
- Use `.env.template` for structure and `.env.example` for sanitized examples

## Supported Operations

### 1. Lookup Projects
Retrieve Jira projects accessible to the configured identity.

Behavior:
- Return concise project summaries
- Support bounded result counts
- Treat projects as lookup targets, not admin-managed resources

### 2. Lookup Dashboards
Retrieve Jira dashboards visible to the configured identity.

Behavior:
- Return concise dashboard summaries
- Support bounded result counts
- Treat dashboards as read-only discovery targets

### 3. Search Issues With JQL
Search Jira issues via JQL.

Validation:
- JQL must be provided and non-empty
- Result count must remain bounded

Behavior:
- Default to a concise field set
- Return issue summaries rather than full payloads unless detail is explicitly requested

### 4. Fetch Issue Details
Retrieve a specific issue by key or ID.

Validation:
- Issue identifier required

Behavior:
- Return normalized issue details with focused fields

### 5. Create Issue
Create a Jira issue after collecting required inputs.

Required fields:
- `project_key`
- `issue_type`
- `summary`

Optional fields:
- `description`
- `assignee`
- `priority`
- `labels`
- `components`
- extra field mappings

Validation:
- Missing required fields must be requested from the user before create

**Idempotency rule (mandatory):** Always use `idempotent_create_issue()` instead of `create_issue()` in automated or retry-capable flows. `idempotent_create_issue()` performs a pre-flight JQL search for a recently created issue with the same project, type, and summary before issuing the create POST. If a matching issue is found it is reused; if creation fails (e.g. network timeout) a brief pause is inserted and a recovery search is performed before raising — returning the partially-created ticket rather than creating a second one.

**Prohibition:** Never create throwaway probe issues to introspect field metadata. Use `get_create_meta()` instead; it fetches `allowedValues` and schema via `/rest/api/3/issue/createmeta` without writing any data.

### 6. Update Issue
Update an existing issue with minimal field changes.

Validation:
- Issue identifier required
- At least one field change required

Behavior:
- Patch only requested fields

### 7. Add Comment
Append a comment to an existing issue.

Validation:
- Issue identifier required
- Comment body cannot be empty

### 8. Link Issues
Link two existing issues.

Validation:
- Source issue identifier required
- Destination issue identifier required

Behavior:
- Use explicit link type when provided
- Default link type to `Relates` when omitted
- Optionally add a comment after link creation when requested

### 8A. Add Attachment To Issue (Strict Incident->Problem->Jira Flow)
Upload a file (doc, image, log) as an attachment on an existing issue, for propagating incident
support files during handoff.

Behavior:
- `add_attachment(issue_key, filename=..., content=<bytes>, content_type=...)` uploads via multipart
  to `/rest/api/3/issue/{issueIdOrKey}/attachments`
- Requires `X-Atlassian-Token: no-check` header (Jira XSRF bypass for this endpoint specifically)
- Returns created attachment metadata (`id`, `filename`, `size`)

Validation:
- Issue identifier, filename, and non-empty content are required
- Attachment upload failures are non-blocking for the strict incident->problem->Jira flow
  (report `partial_success`); do not fail an otherwise-successful issue creation over attachment errors

### 8B. Set Affects Version/s From Latest Release (Strict Incident->Problem->Jira Flow)
For the strict incident->problem->Jira handoff (not the CVE DDL handoff in Capability 9), set the
system `Affects Version/s` field to the latest production release using the existing release-calendar
resolver — no new tooling required.

Behavior:
- Resolve `current_release_version` via `ConfluenceClient.resolve_release_calendar()` (same promoted
  resolver used by the CVE flow)
- Apply with `update_issue(issue_key, fields={"versions": [{"name": current_release_version}]})`
- Applies to DDL/ODPT routes in the strict flow only; does not change CVE DDL handoff field mapping

### 9. CVE DDL Handoff Payload Mapping
For CVE INC->PRB->DDL handoff flows, use promoted script:
- `python scripts/jira/create_issue_from_servicenow_handoff.py`

Supported CVE-focused flags:
- `--kind <KIND>`
- `--current-release <VERSION>`
- `--upcoming-release <VERSION>`

Expected behavior for DDL dry-run/execute payloads:
- Summary uses New Relic short description text
- Labels include `L2toL3`, `ODP`, `SRE`, and kind-derived labels
	- `DTE, Inventory` maps to separate `DTE` and `Inventory` labels
- Banner default selection: both `CanadianTire` and `SportChek` when Banner field supports multi-select
	- If Banner is single-select on the target project, apply first available default and require manual live follow-up
- Components mapped from kind as selectable field values
- Root cause selectable value: `Code` (when field exists)
- Resolve release values through `ConfluenceClient.resolve_release_calendar()` before ticket creation.
	`Affected version` is always set to `current_release_version` when that Jira field exists, and
	`Fix Versions` is set to `future_release_version`. Current is the latest production deployment on
	or before the evaluation date; future is the nearest production deployment after it.
- Exclude `RCA_Code` label and avoid evidence-metadata blocks in description templates

## API Endpoints Used

- `GET /rest/api/3/project/search`
- `GET /rest/api/3/dashboard/search`
- `POST /rest/api/3/search`
- `GET /rest/api/3/issue/{issueIdOrKey}`
- `GET /rest/api/3/issue/createmeta` (field metadata — replaces probe pattern)
- `POST /rest/api/3/issue`
- `PUT /rest/api/3/issue/{issueIdOrKey}`
- `POST /rest/api/3/issue/{issueIdOrKey}/comment`
- `POST /rest/api/3/issueLink`
- `POST /rest/api/3/issue/{issueIdOrKey}/attachments` (strict incident->problem->Jira flow support files)

## Field Set for Search and Fetch

The default issue field projection:
- `summary`
- `status`
- `assignee`
- `priority`
- `issuetype`
- `project`
- `labels`
- `updated`

## Validation Standards

- Do not perform write operations when auth validation fails
- Do not send empty JQL, empty comments, or empty issue updates
- Do not assume Jira writeable fields beyond those explicitly requested
- Never enrich issue `summary`, `description`, or comments with internal flow-execution details (flow/run
  identifiers, content-fingerprint hashes, checkpoint names, internal reason codes) from any calling
  automation. Keep that telemetry solely in the calling agent's own structured result payload; only
  human/business-facing content and legitimate structural references (issue keys, INC/PRB numbers)
  belong in issue text.

## Python Implementation

Use [jira_client.py](jira_client.py) for operational code.

Core methods:
- `list_projects(...)`
- `list_dashboards(...)`
- `search_issues(...)`
- `get_issue(...)`
- `create_issue(...)`
- `update_issue(...)`
- `add_comment(...)`
- `link_issues(...)`
- `add_attachment(...)` — strict incident->problem->Jira flow support-file propagation