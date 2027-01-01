---
name: 'servicenow-incident-operations'
description: 'ServiceNow incident operations skill for scoped incident/problem/issue lifecycle flows including incident retrieval/creation, assignment/reassignment, work-note updates, matrix-based priority changes, incident-to-problem linkage, native ServiceNow->Jira capability detection, and controlled resolution with strict validation using .env-based username/password/host authentication. In INC→PRB→Issue flows, native ServiceNow->Jira is preferred when available; Jira delegation is used when native path is unavailable or unverified, without PTASK fallback artifact creation.'
keywords: ['servicenow', 'incident', 'itsm', 'work_notes', 'resolution', 'table-api']
---

# ServiceNow Incident Operations Skill

This skill provides operational capabilities for incident lifecycle management in ServiceNow using `.env` credentials.

## Reuse-First Tooling Policy
- Prefer existing promoted tooling, shared functions, and approved libraries before adding new automation.
- If a new artifact is needed, extend the smallest existing one or make it promotion-ready with configurable inputs, minimal dependencies, clear logging/error handling, and a usage example.
- Avoid duplicate tooling and propagate any reusable change to relevant agents, prompts, skills, and docs.

## Credential Requirements

The skill expects these variables in `.env`:
- `SERVICENOW_HOST` (example: `https://your-instance.service-now.com`)
- `SERVICENOW_AUTH_MODE`: `basic` (default), `oauth_client_credentials`, or `playwright_session`
- Basic only: `SERVICENOW_USERNAME`, `SERVICENOW_PASSWORD`
- OAuth only: `SERVICENOW_CLIENT_ID`, `SERVICENOW_CLIENT_SECRET`
- Optional OAuth: `SERVICENOW_TOKEN_URL`, `SERVICENOW_OAUTH_SCOPE`,
  `SERVICENOW_OAUTH_CLIENT_AUTH_METHOD`
- `SERVICENOW_ASSIGNMENT_GROUPS` (comma-separated list of designated assignment group names or sys_ids)

See `docs/SERVICENOW_AUTHENTICATION.md`. Rejected Basic or OAuth credentials fall
back to an interactive browser login unless `SERVICENOW_PLAYWRIGHT_FALLBACK=false`;
actions then run as the person who signs in.
`SERVICENOW_PLAYWRIGHT_SESSION_CACHE=true` (default off) reuses that login
across runs from a DPAPI-encrypted local file, so writes run as whoever last
signed in; any program running as that Windows user can decrypt it.

For interactive/Playwright authentication or fallback, follow the authentication
skill's shared embedded-page lifecycle. Use the existing ServiceNow page in the
user's embedded browser and its page tools to inspect, navigate, and click or
select visible controls as needed. Use page-scoped Playwright only if the other
page tools are insufficient, such as when they cannot inspect the relevant
iframe; do not launch a separate Chrome window or use the computer-use desktop
UI. When fields, controls, or the workflow are unclear,
consult the application's Help/Learn guidance and ask the user to choose or
clarify rather than guessing. Preserve existing scope and approval safeguards.

Keep the same page and session open through the entire workflow, including
delegated subtasks, handoffs, and verification; do not close or release them
until all are complete. If the page ID or session cannot be shared with a
participant, is lost, or tooling cannot meet this requirement, stop the affected
work and report the limitation; never bypass authentication, authorization, or
a 403. Do not invoke the standalone Playwright helper directly or through
automatic fallback: it launches and closes its own browser. Keeping a session
open does not enable cross-run caching.

For browser-based writes, validate and submit each record's individual form,
then read back the saved state, changed fields, and any submitted notes before
proceeding. A success message alone is not verification. If readback is
unavailable or does not match, report the outcome as unverified or mismatched
and stop dependent actions. Before each strict INC→PRB→Jira resolution, inspect
that incident's current `vendor_ticket` and complete the required PRB/Jira parity
checks; neither a previous record's checks nor a success message substitutes.
All existing scope, approval, validation, and strict-flow safeguards still apply.

Security rules:
- Do not log credential values
- Do not commit `.env`
- Use `.env.template` for structure and `.env.example` for sanitized examples

## Supported Operations

### 1. Fetch Assigned Incidents
Retrieve incidents scoped to designated assignment groups from `SERVICENOW_ASSIGNMENT_GROUPS`, optionally filtered by:
- A specific user (`assigned_to`)
- A specific assignment group (`assignment_group`) that must be in the designated allowlist

Default behavior:
- Active incidents only
- Restricted to designated assignment groups
- Sorted by `sys_updated_on` descending
- Configurable `limit`

State handling guardrails:
- For prompts that require non-resolved incidents, apply both:
    - server-side filtering (`state!=6`), and
    - defensive client-side filtering using normalized state values
- Treat any of the following as resolved and exclude from processing:
    - `6`
    - `6 - Resolved`
    - `Resolved` (or display values containing `Resolved`)
- Never fetch/update records already in resolved state for non-resolved workflows

Optional retrieval mode:
- Unassigned incidents only (`unassigned_only=true`)

### 2. Create Incident From Scratch
Create incident records after collecting and validating required user inputs.

Required fields:
- `short_description`
- `description`
- `caller_id`

Optional fields:
- `assignment_group` (must be in designated groups; defaults to first designated group)
- `category`
- `subcategory`
- `impact`
- `urgency`
- `work_notes`

Validation:
- Missing required fields must be requested from user before create
- `impact` and `urgency` must be one of `1`, `2`, `3`
- `assignment_group` must remain in designated allowlist

### 3. Update Work Notes
Update incident with progress notes via `work_notes`.

Optional controlled field updates:
- `state`
- `assigned_to`
- `assignment_group` (must remain within designated groups)

Validation:
- Incident identifier required (`number` or `sys_id`)
- Work note cannot be empty
- Target incident must belong to a designated assignment group

### 4. Assign or Reassign Incident
Assign incident ownership with controlled reassignment behavior.

Supported behavior:
- Assign currently unassigned incidents
- Reassign incidents already owned by others when explicitly requested
- Optionally add assignment transition `work_notes`

Validation:
- Incident identifier required (`number` or `sys_id`)
- `assigned_to` required
- Reassign can be blocked by policy when `allow_reassign=false`

### 5. Resolve Incident with Validation
Performs validation prior to closure:
- Incident exists and is active
- Resolution note quality threshold is met
- `close_code` and `close_notes` provided

Update payload may include:
- `state` (resolved)
- `close_code`
- `close_notes`
- optional transition `work_notes`

### 6. Change Priority via Impact/Urgency Matrix
Adjust incident priority by updating `impact` and `urgency` fields according to matrix rules.

Priority Data Lookup Rules:

| Impact | Urgency | Priority |
| --- | --- | --- |
| 1 - High | 1 - High | 1 - Critical |
| 1 - High | 2 - Medium | 2 - High |
| 1 - High | 3 - Low | 3 - Moderate |
| 2 - Medium | 1 - High | 2 - High |
| 2 - Medium | 2 - Medium | 3 - Moderate |
| 2 - Medium | 3 - Low | 4 - Low |
| 3 - Low | 1 - High | 3 - Moderate |
| 3 - Low | 2 - Medium | 4 - Low |
| 3 - Low | 3 - Low | 5 - Planning |

Supported request formats:
- Numeric priority (`1` to `5`)
- Short form (`P1` to `P5`)
- Text form (`priority 1` to `priority 5`)

Behavior:
- Do not patch `priority` directly
- Compute deterministic default impact/urgency pair for target priority
- Update `impact` and `urgency`
- Optionally append `work_notes`
- Validate resulting priority when returned by ServiceNow response

Deterministic default pair by target priority:
- P1 -> impact=1, urgency=1
- P2 -> impact=1, urgency=2
- P3 -> impact=2, urgency=2
- P4 -> impact=2, urgency=3
- P5 -> impact=3, urgency=3

### 7. Raise Problem (PRB) From Incident And Link
Create a problem from an existing incident and link records.


### 10. Build CVE Incident/Problem Payload Preview
Generate deterministic, dry-run ServiceNow incident/problem payloads from New Relic CVE data.

Promoted script:
- `python scripts/servicenow/cve_payload_preview.py --cve <CVE_OR_GHSA> --kind <KIND> --newrelic-url <ONENR_URL>`

Expected behavior:
- Uses New Relic grouped and detail queries to compose ServiceNow-ready payloads
- Incident and Problem `short_description` format:
    - `[kind] severity vulnerability found cve_id`
- Description format:
    - `Vulnerability in NR - <newrelic_url>`
    - `Summary:` (title/details from New Relic)
    - `Affected services:` (`service | package | package.version | remediation.upgradeAction`)
    - `Additional information:` (`disclosureUrl`)
- Excludes explicit metadata lines (`CVE`, `Severity`, `Kind`, `Window`) in description body
- Returns JSON payload preview only; does not create or update records
Behavior:
- Resolve incident by `number` or `sys_id`
- Create `problem` record with required mapping:
    - `origin_task` <- incident `sys_id` (reference-safe write; displays incident `number` on Problem form)
    - `category` <- `Application`
    - `subcategory` <- `E-Commerce`
    - `problem_statement` <- incident `short_description`
    - `description` <- incident `description` (copied as-is; no rephrasing/enrichment)
    - `service_offering` <- incident `cmdb_ci` (blank if empty)
    - `cmdb_ci` <- incident `cmdb_ci` (blank if empty)
- Patch incident `problem_id` with created problem `sys_id`
- Optionally append incident `work_notes` describing the linkage

Validation:
- Source incident must exist in designated scope
- Created problem must return `sys_id`
- Incident linkage update must succeed

**Origin task / first_reported_by_task linkage note (strict incident->problem->Jira flow only):**
`origin_task` is not reliably readable on this instance (see platform findings memory). Immediately
after `create_problem_from_incident(...)`, call `update_problem_fields(problem_sys_id=..., fields={"first_reported_by_task": incident_sys_id})`
and treat `first_reported_by_task` as the authoritative linkage-verification field, with `origin_task`
as best-effort/secondary. This is additive-only and does not change the base create payload used by
other flows.

### 12. Fetch Incident Attachments (Strict Incident->Problem->Jira Flow)
List and download file attachments (docs, images) from a source incident so they can be re-uploaded
to the resulting Jira issue.

Behavior:
- `list_incident_attachments(incident_sys_id=...)` lists `sys_attachment` metadata (`sys_id`, `file_name`,
  `content_type`, `size_bytes`) scoped to `table_name=incident^table_sys_id=<incident sys_id>`
- `download_attachment(attachment_sys_id=...)` returns raw file bytes for a single attachment

Validation:
- Attachment propagation failures are non-blocking for this flow (`partial_success`), never a reason
  to skip incident resolution on their own

### 8. Route Issue Creation From Problem (Native ServiceNow->Jira Preferred)
When explicitly requested, route issue creation from a problem.

Architecture policy:
- `/api/now/table/issue` does not exist on this instance.
- Native ServiceNow->Jira may be represented by integration fields/actions on
    Problem or Problem Task records.
- For INC→PRB→Issue flows:
    1) detect native capability first,
    2) execute native route only when available,
    3) otherwise delegate to `@Jira`.
- Do not create PTASK as fallback artifact in the unavailable branch.

Behavior:
- Resolve problem by `number` or `sys_id`
- Classify native capability (`available | conditionally_available | unavailable`)
- If `available`, execute native ServiceNow->Jira route and verify issue identifier
- If `conditionally_available` or `unavailable`, return Jira handoff payload for `@Jira`
- Enforce Jira issue type policy in handoff for DDL/ODPT routes: required type is `Problem`

Validation:
- Source problem must exist
- Routing project must be DDL or ODPT for standard flows
- Never silently downgrade required issue type from `Problem` to `Task`

### 11. CVE Incident/Problem Create-Reuse Execution (Dry-Run or Execute)
Create or reuse Incident/Problem records for a CVE+kind pair using the deterministic CVE payload template.

Promoted script:
- `python scripts/servicenow/create_cve_incident_problem.py --cve <CVE_OR_GHSA> --kind <KIND> [--execute]`

Behavior:
- Generates payload preview from New Relic grouped+detail data (same template as Capability 10)
- Reuse discovery order within designated assignment groups:
    - Exact short_description match
    - Fallback `short_descriptionLIKE<cve_id>`
- Decision policy:
    - Reuse both INC/PRB when both exist
    - If INC exists and PRB missing, create PRB from incident (execute mode only)
    - If neither exists, create INC then create PRB link (execute mode only)
- Default mode is dry-run and returns hypothetical actions without writes

Validation:
- In execute mode, `caller_id` is required when a new incident must be created
- Assignment group scope must remain within `SERVICENOW_ASSIGNMENT_GROUPS`
- Output must include payload preview, reuse search evidence, action decision, and created record summaries

## API Endpoints Used

- `GET /api/now/table/incident`
- `POST /api/now/table/incident`
- `PATCH /api/now/table/incident/{sys_id}`
- `GET /api/now/table/problem`
- `POST /api/now/table/problem`
- `PATCH /api/now/table/problem/{sys_id}`
- `GET /api/now/table/problem_task`
- `POST /api/now/table/problem_task`
- `GET /api/now/attachment` (incident attachment metadata; strict incident->problem->Jira flow)
- `GET /api/now/attachment/{sys_id}/file` (incident attachment download; strict incident->problem->Jira flow)

> `/api/now/table/issue` does **not** exist on this instance and must not be used.

## Field Set for Listing

The default list projection:
- `sys_id`
- `number`
- `short_description`
- `state`
- `priority`
- `assigned_to`
- `assignment_group`
- `sys_updated_on`

## Assignment Group Scope Enforcement

- `list_incidents(...)` always applies designated assignment group filtering
- `list_incidents(assignment_group=...)` is allowed only when the value is in `SERVICENOW_ASSIGNMENT_GROUPS`
- Incident lookup by `number` or `sys_id` is rejected when the incident is outside designated groups

## Resolution Validation Standard

A valid resolution note should include:
1. Remediation action performed
2. Confirmation of service restoration
3. Follow-up recommendations if relevant

Reject low-quality notes such as:
- "fixed"
- "resolved"
- "done"

**No internal flow-execution detail enrichment (all incident/problem write paths):** `description`,
`work_notes`, and `close_notes` must contain only human/business-facing content (incident narrative,
remediation, linkage references such as INC/PRB/Jira numbers). Never write internal automation
bookkeeping — flow/run identifiers, content-fingerprint hashes, checkpoint names, internal reason codes —
into any of these fields. Keep that telemetry solely in the calling agent's own structured result payload.

**Handoff-closure exception (strict incident->problem->Jira flow only):** when an incident is being
resolved solely because ownership moved to a linked Jira issue (PRB + Jira issue both created and
parity-verified), accept the compact template below in place of the 3-part quality note. This does not
relax the standard for any other resolution path:
- `"Incident closed. Investigation ongoing under scope of <ISSUE_KEY> (<issue_url>)."`
- Acceptance requires the note to contain a resolvable Jira issue key/URL; a bare "closed" note without
  a linked issue reference is still rejected.

## Python Implementation

Use [servicenow_client.py](servicenow_client.py) for operational code.

Core methods:
- `list_incidents(...)`
- `list_incidents(..., exclude_resolved=True)` for unresolved-only workflows
- `create_incident(...)`
- `add_work_note(...)`
- `assign_incident(...)`
- `set_priority_by_matrix(...)`
- `create_problem_from_incident(...)` — returns `{problem, incident}`
- `update_problem_fields(...)` — additive patch helper (used by strict flow for `first_reported_by_task` backfill)
- `list_incident_attachments(...)` / `download_attachment(...)` — strict flow attachment propagation to Jira
- `create_issue_from_problem(...)` — optional native helper mode that creates PTASK
- `detect_native_jira_from_problem_capability(...)` — native capability classification
- `create_native_jira_issue_from_problem(...)` — native route execution when available
- `create_issue_from_problem_with_routing(...)` — native or Jira delegation routing API
- `resolve_incident(...)`

> **Credential loading:** `ServiceNowConfig.from_env()` uses `os.getenv()`.  When
> loading `.env` with `python-dotenv`, passwords containing a trailing `#` are
> silently truncated (dotenv treats unquoted `#` as a comment).  Always read `.env`
> directly (line-by-line split on `=`) or quote the value: `PASSWORD="value#"`.

## Usage Example

```python
from servicenow_client import ServiceNowClient

client = ServiceNowClient.from_env()

# List incidents for designated groups, additionally filtered by user
items = client.list_incidents(assigned_to="john.doe", limit=20)

# Create new incident from scratch
new_inc = client.create_incident(
    short_description="Payroll sync job failed in production",
    description="Nightly payroll import failed with API timeout and partial writes.",
    caller_id="john.doe",
    assignment_group="Service Desk",
    impact="2",
    urgency="2",
    work_note="[INTAKE] Created from support request and routed to designated team.",
)

# Add work note
client.add_work_note(
    incident_number="INC0012345",
    work_note="[INVESTIGATION] Restarted dependent middleware and validated service health.",
)

# Assign or reassign owner
client.assign_incident(
    incident_number="INC0012345",
    assigned_to="john.doe",
    allow_reassign=True,
    work_note="[ASSIGNMENT] Ownership moved to on-call engineer.",
)

# Change priority to P3 by matrix (updates impact/urgency)
client.set_priority_by_matrix(
    incident_number="INC0012345",
    target_priority="P3",
    work_note="[PRIORITY] Business impact reassessed; set to moderate.",
)

# Raise PRB from incident and link records
linked = client.create_problem_from_incident(
    incident_number="INC0012345",
    problem_short_description="Recurring payroll sync failures",
    problem_description="Multiple payroll incidents indicate a systemic integration issue.",
    work_note="[PRB] Linked incident to new problem for root-cause analysis.",
)

# PRB mapped fields are auto-populated from incident:
# origin_task, category/subcategory defaults, problem_statement,
# description, service_offering, and cmdb_ci.

# Raise issue from problem with fixed project selection
issue_linked = client.create_issue_from_problem(
    problem_number="PRB0012345",
    issue_short_description="Customer checkout outage follow-up",
    issue_description="Track delivery remediation tasks tied to PRB root cause.",
)
# select_project is always set to Digital Delivery.

# Resolve incident
client.resolve_incident(
    incident_number="INC0012345",
    close_code="Solved (Permanently)",
    close_notes=(
        "Applied configuration correction to queue consumer, restarted service, "
        "and confirmed normal processing for 30 minutes without recurrence."
    ),
    work_note="[RESOLUTION] Incident moved to resolved state after validation.",
)
```

## Error Handling Expectations

- Config errors: missing env vars or malformed host
- Auth errors: unauthorized or forbidden
- Data errors: incident not found or invalid update fields
- Workflow errors: invalid state transitions

Each error should return:
- clear category
- concise reason
- remediation guidance

## Extension Points

Future behavior enhancements can include:
- configurable state mappings by tenant
- custom mandatory fields per assignment group
- bulk incident update workflows
- SLA-aware prioritization support
