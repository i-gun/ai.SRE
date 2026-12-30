# ServiceNow Incident Operations Skill

This skill enables secure ServiceNow incident operations from the local project using credentials from `.env`.

## Capabilities

- List incidents assigned to a user and/or assignment group
- Create incidents from scratch with required field validation
- Assign or reassign incidents
- Add work notes to incidents
- Change priority via impact/urgency matrix (do not patch priority directly)
- Raise problem (PRB) from incident and link records
- Route issue creation from problem using native ServiceNow->Jira when available, with Jira delegation fallback
- Resolve incidents with validation gates
- Apply minimal controlled updates to operational fields

## Required Environment Variables

Set these in `.env`:

- `SERVICENOW_HOST`
- `SERVICENOW_AUTH_MODE`: `basic` (default), `oauth_client_credentials`, or `playwright_session`
- Optional: `SERVICENOW_PLAYWRIGHT_FALLBACK` (default `true`), browser login when credentials are rejected
- Optional: `SERVICENOW_PLAYWRIGHT_SESSION_CACHE` (default `false`), encrypted reuse of the browser login across runs
- Basic only: `SERVICENOW_USERNAME`, `SERVICENOW_PASSWORD`
- OAuth only: `SERVICENOW_CLIENT_ID`, `SERVICENOW_CLIENT_SECRET`
- Optional OAuth: `SERVICENOW_TOKEN_URL`, `SERVICENOW_OAUTH_SCOPE`,
  `SERVICENOW_OAUTH_CLIENT_AUTH_METHOD`
- `SERVICENOW_ASSIGNMENT_GROUPS` (comma-separated allowlist of assignment group names or sys_ids)

See `docs/SERVICENOW_AUTHENTICATION.md` for configuration and read-only testing.

## Key Files

- `SKILL.md` - behavior and capability definition
- `servicenow_client.py` - implementation for ServiceNow incident operations

## Quick Examples

```python
from servicenow_client import ServiceNowClient

client = ServiceNowClient.from_env()

incidents = client.list_incidents(assigned_to="john.doe", limit=10)
print(f"Found {len(incidents)} incidents")

# Create new incident
created = client.create_incident(
	short_description="VPN authentication failures for remote users",
	description="Users report MFA loop and cannot establish VPN sessions.",
	caller_id="john.doe",
	assignment_group="Service Desk",
	impact="2",
	urgency="2",
	work_note="[INTAKE] Created via support channel and triaged.",
)

# Reassign incident ownership
client.assign_incident(
	incident_number="INC0038826",
	assigned_to="jane.doe",
	allow_reassign=True,
	work_note="[ASSIGNMENT] Reassigned based on support rota.",
)

# Raise priority to P3 by setting impact/urgency from matrix
client.set_priority_by_matrix(
	incident_number="INC0038826",
	target_priority="P3",
	work_note="[PRIORITY] Business impact reassessed; escalating to P3.",
)

# Raise PRB from incident and link
linked = client.create_problem_from_incident(
	incident_number="INC0038826",
	problem_short_description="Recurring VPN MFA failures",
	problem_description="Multiple incidents indicate a systemic issue in VPN identity flow.",
	work_note="[PRB] Incident linked to problem for root-cause analysis.",
)

# Route issue creation from problem
issue_route = client.create_issue_from_problem_with_routing(
	problem_number="PRB0038826",
	routing_project="DDL",
	required_issue_type="Problem",
)

Routing policy applied during create_issue_from_problem_with_routing(...):
- Native ServiceNow->Jira is used only when capability is available.
- If native path is unavailable/unverified, return Jira handoff payload and delegate.
- Do not create PTASK as fallback artifact in the unavailable branch.
- Select Project <- Digital Delivery

PRB mapping rules applied from source incident during create_problem_from_incident(...):
- Origin task <- incident number
- Category <- Application
- Subcategory <- E-Commerce
- Problem statement <- incident short description
- Description <- incident description
- Service offering <- incident cmdb_ci / Configuration item (blank if empty)
- Configuration item <- incident cmdb_ci (blank if empty)

All incident retrieval is automatically constrained to `SERVICENOW_ASSIGNMENT_GROUPS`.

Priority matrix default pairs used by `set_priority_by_matrix(...)`:
- P1 -> impact=1, urgency=1
- P2 -> impact=1, urgency=2
- P3 -> impact=2, urgency=2
- P4 -> impact=2, urgency=3
- P5 -> impact=3, urgency=3

## Safety Notes

- Never commit `.env`
- Never print passwords in logs
- Validate close notes before resolving incidents
- Prefer adding work notes before changing terminal states
