---
title: Integration Governance & Best Practices
description: Guidelines for using agents, skills, credentials, and script placement in ai.SRE project
---

# Integration Governance & Best Practices

This document establishes governance rules for working with agents, skills, integrations, and script placement in the ai.SRE project.

## Core Principles

### 1. Agent/Skill Delegation First
**When an agent or skill exists for an operation, use it directly rather than creating workarounds.**

**Examples:**
- ✅ Use `@ServiceNow` agent for incident operations → automatically handles credential loading, API calls, and error handling
- ✅ Use `@Jira` agent for issue operations → built-in validation and lifecycle management
- ❌ DO NOT create custom Python scripts as replacements when the skill provides the functionality

**Benefits:**
- Credentials handled securely by skill loader (more robust than custom parsing)
- Agent automatically respects scope constraints and governance rules
- Error handling and retry logic already implemented
- Audit trail maintained by agent/skill layer

### 2. Environment Credentials (`.env` File)
Integration agents may read the project-root `.env` **read-only**, using their existing
loaders, when needed for an authorized task. Never hardcode credentials or request them in chat.
An agent must not create, edit, copy, print, or expose `.env` or its credential values.

Organization content-exclusion rules take precedence over repository instructions.
If `.env` access is denied, stop and ask an authorized administrator to review
the policy; do not bypass the denial using another tool or loader.

The shared bootstrap preserves existing process environment values by default; `.env`
fills missing values. AzurePortal may authenticate with an existing Azure CLI or managed
identity, and Emailer uses an already-signed-in Outlook session rather than an `.env`
secret. See the [agent authentication reference](AGENT_CAPABILITIES.md#agent-authentication)
and each integration's authentication skill for its actual configuration and validation.

**Configuration:**
```bash
# Required variables for ServiceNow integration
SERVICENOW_HOST=https://your-instance.service-now.com
SERVICENOW_USERNAME=integration_user
SERVICENOW_PASSWORD=secure_password_with_special_chars_preserved
SERVICENOW_ASSIGNMENT_GROUPS=Group1,Group2

# Required variables for Jira integration
JIRA_HOST=https://your-domain.atlassian.net
JIRA_USERNAME=automation@example.com
JIRA_API_TOKEN=api_token_value

# Required for Confluence; JIRA_HOST and JIRA_USERNAME are shared
CONFLUENCE_API_TOKEN=separate_confluence_token_value
CONFLUENCE_SPACE_KEY=PLATFORM

# Required variables for New Relic
NEWRELIC_API_KEY=key_value
NEWRELIC_ACCOUNT_IDS=id1,id2
```

**Security Rules:**
- `.env` is in `.gitignore` — NEVER commit credentials to version control
- Use `.env.example` (sanitized) and `.env.template` for documentation
- Where allowed and needed, `.env` is read by the existing skill/agent loaders without modification
- Special characters in passwords are preserved when using agent delegation

**Credential Loading:**
- Skills use environment variable parsing that respects context (comments, quotes, special chars)
- Do NOT use `python-dotenv` directly in ad-hoc scripts (limited parsing)
- Always delegate to agent/skill for credential loading

### 3. Local Authentication Broker (Opt-In)

The repository's existing `.env` behavior remains the default. Integration scripts must not switch to the local broker unless the integration owner sets an explicit `*_BROKER_MODE=true` option.

In broker mode:
- Never read or import `.env` credentials through that integration path.
- The operator may explicitly run the one-time `migrate-env` broker CLI procedure; it is not an integration runtime path and must never run automatically or expose credential values.
- Never fall back to direct credentials if the broker is unavailable or rejects a request.
- Use only allowlisted operations and configured HTTPS destinations.
- Writes require the broker's exact-payload, single-use approval mechanism and the integration's existing workflow/idempotency checks.
- Same-user mode is development-only unless the deployment owner accepts the unrestricted same-identity process risk.
- Windows and macOS isolated transport claims require demonstrated OS peer identity and ACL enforcement. See [LOCAL_AUTHENTICATION_BROKER.md](LOCAL_AUTHENTICATION_BROKER.md).

### 4. Script Placement Hierarchy

**A. Temporary/Diagnostic Scripts → `artifacts/`**

Use for one-time exploration, debugging, or proof-of-concept work.

```
artifacts/
├── test_connection_diagnostic.py          # Temporary connectivity test
├── debug_incident_fields.ps1             # Ad-hoc field inspection
└── explore_incident_pattern.py           # Quick analysis script
```

**Rules:**
- Remove immediately after use/troubleshooting is complete
- Never commit temporary scripts to repository
- Do NOT use for production operations
- Clearly name to indicate temporary nature (e.g., `debug_`, `test_`, `tmp_`)

**Example workflow:**
```bash
# Create temporary diagnostic
artifacts/test_connection.py       # Create for debugging
# Run diagnostic
python artifacts/test_connection.py
# Remove after issue resolved
rm artifacts/test_connection.py
```

**B. Reusable Scripts → `scripts/<service>/<operation>.py`**

Use for scripts that support multiple workflows or are part of operational procedures.

```
scripts/
├── servicenow/
│   ├── batch_resolve_triggered_incidents.py
│   ├── create_issue_from_problem.py
│   └── common.py                           # Shared helpers
├── jira/
│   ├── search_issues.py
│   ├── create_issues_from_problems.py
│   └── common.py
├── newrelic/
│   ├── analyze_trends.py
│   ├── root_cause_analysis.py
│   ├── search_logs.py
│   ├── trace_dependencies.py
│   └── common.py
└── orchestration/
    └── newrelic_servicenow_alert_orchestrator.py
```

**Rules:**
- Scripts here are production-ready and documented
- Must include credential loading from `.env` (via skill bootstrap)
- Should follow service-oriented organization
- Include `common.py` for shared bootstrap and helper functions
- Document expected `.env` variables at top of script
- Mutating scripts must default to read-only mode and require an explicit execution flag
- Batch mutation scripts must enforce a reviewed incident-count gate before applying writes
- Add to repository with version control

**Example structure (servicenow/common.py):**
```python
#!/usr/bin/env python3
"""Shared bootstrap helpers for ServiceNow operational scripts."""

from pathlib import Path
from dotenv import load_dotenv
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[2]
INCIDENT_SKILL_PATH = PROJECT_ROOT / ".github" / "skills" / "servicenow-incident-operations"

def bootstrap(*, include_auth: bool = False):
    """Load .env and register skill import paths."""
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        load_dotenv(env_path)
    
    skill_paths = [INCIDENT_SKILL_PATH]
    for path in skill_paths:
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    return PROJECT_ROOT
```

### 4. Agent/Skill Adherence

**Respect the scope and description of each agent/skill. Do NOT create workarounds.**

**Service Integration Matrix:**

| Operation | Recommended | Why |
|-----------|------------|-----|
| Fetch ServiceNow incidents | `@ServiceNow` agent | Automatic scope enforcement, credential handling |
| Resolve ServiceNow incidents | `@ServiceNow` agent | Full lifecycle management, validation |
| Create Jira issues | `@Jira` agent | Project validation, field mapping |
| Search Confluence | `@Confluence` agent | CQL support, space scoping |
| Parse/load credentials | Agent/Skill | Robust `.env` handling, context awareness |
| Custom script if needed | Only after skill assessment | Script goes to `scripts/` or `artifacts/` per rules |

**Escalation:**
- If no agent/skill exists for needed operation, create reusable script in `scripts/<service>/` 
- Document why agent delegation was insufficient
- Add script to version control if permanent

### 6. Artifact Promotion Lifecycle

When a temporary artifact gets reused beyond one incident, promote it into `scripts/<service>/` and keep a short migration note in `docs/`.

Recent promotions:
- `artifacts/jira_cve_search.py`, `artifacts/jira_cve_probe_transitions.py`, `artifacts/jira_cve_bulk_close.py` -> `scripts/jira/cve_task_manager.py`
- `artifacts/nr_dashboard_fetch.py`, `artifacts/nr_analyze_tab.py` -> `scripts/newrelic/dashboard_catalog.py`

Promotion details and usage examples: `docs/PROMOTED_ARTIFACTS_2026-08-07.md`

### 5. Documentation Standards

**Every integration should document:**

1. **Credential requirements** — List all `.env` variables needed
2. **Security model** — How credentials are stored/loaded
3. **Scope constraints** — What operations are in/out of scope
4. **Usage examples** — How to invoke via agent or script
5. **Error handling** — What errors to expect and how to resolve
6. **Audit trail** — How operations are logged/tracked

**Example (for new skill):**
```markdown
# ServiceNow XYZ Operation Skill

## Credential Requirements
Requires in `.env`:
- SERVICENOW_HOST
- SERVICENOW_USERNAME
- SERVICENOW_PASSWORD
- SERVICENOW_ASSIGNMENT_GROUPS

## Security
- Credentials never logged
- Skill loader validates before API calls
- `.env` in `.gitignore`

## Scope
- Incidents in designated groups only
- Active incidents only (excludes Resolved)
- Read-only unless explicitly authorized

## Usage
Use `@ServiceNow` agent: "@ServiceNow, [operation description]"

## Scripts
Permanent scripts at: `scripts/servicenow/operation_name.py`
```

## Workflow Examples

### Example 0: AzureGit Project/Repository Mapping Refresh

**Problem:** Need latest Azure DevOps project/repository mapping for scoped analysis.

**Correct Approach:**
```bash
python scripts/azuregit/fetch_repo_map.py --force-refresh
```

**Why:**
- Uses AzureGit skill bootstrap and `.env` credentials
- Writes normalized artifact to `artifacts/azuregit_repo_map.json`
- Avoids stale mapping during repository discovery and reporting
- Supports cache-based refresh via `--max-age-hours` when fresh fetch is not required

### Example 1: Batch Incident Resolution

**Problem:** Resolve 182 "Triggered : " incidents with specific fields.

**✅ Correct Approach:**
```bash
# Use @ServiceNow agent with prepared prompt
@ServiceNow, fetch all active incidents...
```

**Why:**
- Agent handles credential loading from `.env` securely
- API calls, validation, and error handling built-in
- 182 incidents resolved with 100% success
- No custom scripts needed

**❌ Incorrect Approach (what was attempted):**
```bash
# Create custom Python script using python-dotenv
python batch_resolve_triggered_incidents.py
# Result: Credentials parsed incorrectly (# treated as comment)
# Problem: Reinvented the wheel when @ServiceNow skill exists
```

**Key Learning:** Always delegate to agent first; only create scripts if skill doesn't exist.

### Example 2: Diagnostic/Troubleshooting

**Problem:** API connection returning 401, need to debug credentials.

**✅ Correct Approach:**
```bash
# Create temporary diagnostic script in artifacts/
artifacts/test_sn_connection.py    # Create for debugging
python artifacts/test_sn_connection.py  # Run diagnostic
# [Identify that password # was being truncated]
rm artifacts/test_sn_connection.py     # Remove after resolved
```

**Why:**
- Temporary scripts go to `artifacts/`
- Cleaned up after diagnostic use
- Not committed to repository

**Permanent Alternative (if needed repeatedly):**
```bash
# Keep in artifacts/ unless adopted as a long-term operational command
artifacts/servicenow/archive/test_connection.py
```

## Archive Retention Policy

- `artifacts/servicenow/archive/` is for historical diagnostics and one-off operational scripts kept temporarily for traceability.
- Review archived scripts during adjacent cleanup work and remove entries that are no longer referenced by docs, tickets, or active runbooks.
- Do not promote archived scripts back into `scripts/` without parameterization, documentation, and explicit execution gates.

## Corporate TLS Interception (SSL Decryption) — Team Device Setup

Several integrations (e.g. `@Dynatrace` against a Managed/SAP-hosted cluster URL) sit behind
Canadian Tire's corporate SSL-decryption proxy. Python's `requests`/`urllib3` stack does **not**
use the Windows certificate store — it only trusts its bundled `certifi` CA list — so a request
can fail with `SSLError: CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate` even
when the same URL loads fine in a browser (which uses the OS store, or already cached the
missing intermediate).

### Resolved — working CA bundle (confirmed 2026-09-07)

A working combined CA bundle (certifi's public CA list + Canadian Tire's SSL-decryption chain)
is available at **`certs/CTE_SSLDECRYPTION_SUBCA_2028.pem`**. It is gitignored (matches the
repo's blanket `*.pem` rule) — each device must obtain it independently; it is not distributed
via version control.

**Setup on a new device:**
1. Place a verified copy of the bundle at `certs/CTE_SSLDECRYPTION_SUBCA_2028.pem` (create the
   `certs/` folder if absent).
2. Add to your local `.env`:
   ```
   REQUESTS_CA_BUNDLE=certs/CTE_SSLDECRYPTION_SUBCA_2028.pem
   ```
3. No code changes are required — `requests`/`urllib3` read `REQUESTS_CA_BUNDLE` from the
   environment automatically for any `verify=True` (default) call, including the `@Dynatrace`
   agent's client.
4. Verify with `@Dynatrace, verify connection to the live platform` — expect a clean pass with
   no certificate errors and no `verify=False` bypass.

**Do not treat `certs/` as disposable "regenerate on demand" data** the way `data/` files are
treated — this is trust-anchor material, not a cache. If the bundle needs replacing (e.g. after
a proxy CA rotation), repeat the diagnosis steps below to obtain a fresh copy, don't assume the
old one still resolves.

### Confirmed root cause (validated 2026-09-07)

The proxy issues leaf certificates signed by:
```
CN=CTE_SSLDECRYPTION_SUBCA_2028, OU=NSA, O=Canadian Tire Corporation Limited, L=Toronto, S=Ontario, C=CA
```
On an affected device, this sub-CA (and its root) may be **entirely absent** from the Windows
certificate stores (`Cert:\LocalMachine\Root`, `Cert:\LocalMachine\CA`), not just missing from
Python's trust bundle. This was confirmed via `System.Security.Cryptography.X509Certificates.X509Chain`,
which returned `ChainBuildResult: False` / `PartialChain` — meaning the OS itself does not have a
full trust path either, independent of Python.

**Do not confuse this with unrelated enterprise root CAs that may already be installed for other
tooling** (e.g. an `EPAm Root Enterprise CA` used for a different vendor's endpoints) — verify the
actual issuer of the failing host's leaf certificate before assuming any locally present CA will fix it.

### Diagnosis steps (reusable for any future TLS failure on a new host)

1. Identify the actual issuing CA of the failing host, don't guess:
   ```powershell
   $h = "<failing-host>"
   $tcp = New-Object System.Net.Sockets.TcpClient($h, 443)
   $ssl = New-Object System.Net.Security.SslStream($tcp.GetStream(), $false, ({ $true }))
   $ssl.AuthenticateAsClient($h)
   $chain = New-Object System.Security.Cryptography.X509Certificates.X509Chain
   $chain.ChainPolicy.RevocationMode = [System.Security.Cryptography.X509Certificates.X509RevocationMode]::NoCheck
   $built = $chain.Build($ssl.RemoteCertificate)
   Write-Host ("ChainBuildResult: " + $built)
   foreach ($el in $chain.ChainElements) { Write-Host ("SUBJECT: " + $el.Certificate.Subject); Write-Host ("ISSUER: " + $el.Certificate.Issuer) }
   foreach ($status in $chain.ChainStatus) { Write-Host ("StatusFlag: " + $status.Status + " - " + $status.StatusInformation) }
   $ssl.Close(); $tcp.Close()
   ```
2. Search the local trust stores for that exact issuer CN (not just "any corporate-looking CA"):
   ```powershell
   Get-ChildItem -Path Cert:\LocalMachine\Root,Cert:\LocalMachine\CA,Cert:\CurrentUser\Root,Cert:\CurrentUser\CA -Recurse |
     Where-Object { $_.Subject -match "<issuer CN substring>" } | Select-Object PSParentPath, Subject, Thumbprint, NotAfter
   ```
3. If `ChainBuildResult` is `False`/`PartialChain` and the issuer isn't found, the device is missing
   the corporate CA — this is an IT/Security provisioning gap, not something to work around locally.

### Required remediation (must go through IT/Security — do not self-issue a substitute)

- Request installation/GPO re-sync of `CTE_SSLDECRYPTION_SUBCA_2028` (and its root) into the
  Windows Trusted Root/Intermediate CA stores on the affected device.
- Once installed in Windows, either:
  - Re-run the affected integration directly (if it relies on OS trust via `truststore` or similar), or
  - Export the CA chain to a `.pem` and set `REQUESTS_CA_BUNDLE` (or `SSL_CERT_FILE`) to a bundle
    combining it with `certifi`'s default list, since `requests`/`urllib3` ignore the OS store.
- **Do not** disable certificate verification (`verify=False`) as a permanent fix. It is acceptable
  **only** as a single, clearly-labeled, ad-hoc diagnostic call to confirm credentials/endpoint
  correctness while the real CA install is pending — never as standing configuration, and never
  committed into client code.
- **Do not** substitute an unrelated locally-present enterprise CA (e.g. from a different vendor
  tool) — confirm the actual issuer per the diagnosis steps above before trusting any bundle.

### Example 3: Coordinated Service Discovery Across AzureGit & Confluence

**Problem:** Analyze NewRelic APM services to understand repository mapping and documentation coverage.

**✅ Correct Approach:**
1. Preferred path: run `@NewRelic, export current APM service names for account 1679802 and save locally to data/newrelic_apm_service_names_1679802.txt, data/newrelic_apm_service_names_1679802.csv, and data/newrelic_apm_services_1679802.json`
2. Non-chat automation fallback: run `python scripts/newrelic/generate_service_catalog.py --account-id 1679802 --since "30 days ago" --pretty-json`
3. Run in parallel:
  - `@Confluence, analyze services in data/newrelic_apm_service_names_1679802.txt`
  - `@AzureGit, map services in data/newrelic_apm_service_names_1679802.txt to repositories`
4. Commit only team-visible reports as authoritative outputs:
  - `docs/COMBINED_SERVICE_REPOSITORY_MAPPING_REPORT.md` (canonical combined mapping)
  - `docs/AZUREGIT_REPOSITORY_MAPPING_REPORT.md` (project/repo inventory baseline)
  - `docs/SERVICE_REPOSITORY_MAPPING_REPORT.md` (AzureGit-focused service-to-repo baseline)

**Why:**
- `data/` is local and gitignored for security; each environment generates its own copy
- `@NewRelic` remains the primary and governed path; the script is only for non-chat automation
- `docs/` reports are the durable, shareable output — not local JSON files
- Local `artifacts/` JSONs are generated on-demand; never relied upon as static data sources

**Output Structure:**
```
data/                                          # Local generated input data (gitignored)
  └── newrelic_apm_service_names_1679802.txt  # Source-of-truth APM service list

docs/                                          # Committed authoritative reports
  ├── COMBINED_SERVICE_REPOSITORY_MAPPING_REPORT.md
  ├── AZUREGIT_REPOSITORY_MAPPING_REPORT.md
  └── SERVICE_REPOSITORY_MAPPING_REPORT.md

artifacts/  [gitignored]                       # Local-only generated outputs
  ├── azuregit_repo_map.json                  # Regenerate: fetch_repo_map.py
  └── azuregit_service_repository_map.json    # Regenerate: map_services_to_repositories.py
```

### Example 4: Creating Reusable Operational Script

**Problem:** Need permanent script to search ServiceNow incidents with custom filter.

**✅ Correct Approach:**
```bash
# Place in scripts/servicenow/ per hierarchy
scripts/servicenow/search_incidents_by_pattern.py

# At top of script:
"""
Dependencies:
- Requires SERVICENOW_HOST, SERVICENOW_USERNAME, SERVICENOW_PASSWORD in .env
- Loads credentials via skill bootstrap
"""

# Use common.py for credential loading
from common import bootstrap
bootstrap()
from servicenow_client import ServiceNowClient
```

**Why:**
- Organized per service (servicenow/)
- Uses bootstrap pattern to load `.env` credentials securely
- Reusable and versioned


## Validation Checklist

Before creating a new script or integration:

- [ ] Does an agent/skill already exist for this operation?
  - YES → Use `@AgentName` delegation
  - NO → Continue to next check
- [ ] Is this a temporary diagnostic/test?
  - YES → Place in `artifacts/` and plan removal
  - NO → Continue to next check
- [ ] Is this reusable across multiple workflows?
  - YES → Place in `scripts/<service>/` 
  - NO → Still place in `scripts/<service>/` if part of operational library
- [ ] Does the script read credentials?
  - YES → Use `.env` via common.py bootstrap
  - NO → Document why credentials not needed
- [ ] Is this documented?
  - YES → Include in version control
  - NO → Add documentation before commit
- [ ] Will this be maintained long-term?
  - YES → Add to scripts library and document
  - NO → Use `artifacts/` for temporary work

## Security Audit Checklist

For all integrations:

- [ ] Credentials sourced from `.env` only
- [ ] `.env` in `.gitignore` (never committed)
- [ ] No hardcoded API keys, passwords, or tokens
- [ ] `.env.example` or `.env.template` provided (sanitized)
- [ ] Scripts/skills do not log credential values
- [ ] API calls use Basic Auth or OAuth as appropriate
- [ ] Request/response logging masks sensitive fields

## AzurePortal Read-Only Integration Governance

The `@AzurePortal` integration is restricted to Azure public cloud and documented Resource Graph, Azure Monitor Logs, metrics, and ARM read endpoints. Its implementation lives under `.github/skills/azureportal-*`; the clients expose finite operations, not arbitrary HTTP requests, `az rest`, or arbitrary Azure CLI execution.

### Identity and scope

- Require an explicit `AZUREPORTAL_AUTH_MODE` (`azure_cli`, `managed_identity`, or `service_principal`), tenant GUID, subscription allowlist, and verified workspace-GUID-to-ARM-resource-ID map. Never fall back between identities or tenants.
- Use a separate Entra token audience for ARM/Resource Graph and Logs API. Do not send tokens to user-controlled hosts; reject redirects and revalidate every continuation URL and page scope.
- Validate subscription, workspace, resource ID, and configured resource-group/resource allowlists before every operation. Do not request subscription-wide monitoring inventory if a narrower resource/group allowlist makes that request unsafe.
- Assign least-privilege roles per control-plane and data-plane operation. Reader/Resource Graph, Monitoring Reader, and Log Analytics Reader are distinct permission needs; none should be assumed to grant the others.

### Read-only and query isolation

- Permit Resource Graph/Logs POST only as specifically implemented read/query operations. Never add write endpoints, unrestricted request tools, alert-state mutations, deployments, role assignments, or diagnostic-setting changes.
- Accept only finite typed query templates. Do not expose arbitrary KQL and do not claim a regex can isolate the Kusto language. Reject cross-workspace/application/resource, external-data, and remote-query constructs by not accepting raw user KQL.
- Treat resource properties, tags, telemetry, alert definitions, and workbook data as untrusted. Do not execute workbook actions or persist unfiltered API payloads.
- Keep windows, rows, series, pages, timeout, retries, and concurrency finite. Distinguish empty queries, missing instrumentation, retention, forbidden access, partial results, truncation, throttling, and unsupported coverage.
- Redact secrets and sensitive telemetry before it enters model context or evidence; API errors must not include tokens, client secrets, authorization headers, raw credential exceptions, or raw response payloads.

### Evidence and reporting

- Attach an evidence ID, retrieval timestamp, source/operation, authorized scope, UTC window, redacted query or reproducible parameters, sample counts, units/aggregation/dimensions, completeness/truncation warnings, and safe request/correlation IDs.
- Separate observed telemetry, fired alert instances, configured thresholds/rules, Activity Log events, and diagnostic settings. Do not infer a breach from configuration or causation from timing alone.
- The default report distinguishes confirmed findings from hypotheses and lowers confidence when telemetry or access is incomplete.
- Use the opt-in live smoke procedure in [AZUREPORTAL.md](AZUREPORTAL.md) only after separate authorization. Unit tests must use mocks and no live credentials/network.

## Related Documentation

- [Git Hooks Implementation](GIT_HOOKS_IMPLEMENTATION.md) — Automated commit processing
- [Gitter Credentials Skill](GITTER_CREDENTIALS_SKILL_SUMMARY.md) — Git credential management
- [New Relic ServiceNow Orchestrator](NEWRELIC_SERVICENOW_ORCHESTRATOR_USAGE.md) — Multi-service workflows
- [Agent Descriptions](.github/agents/) — Detailed scope per agent
- [Skill Descriptions](.github/skills/) — Integration details and requirements

## Summary

| Scenario | Action | Location |
|----------|--------|----------|
| Incident resolution needed | Use `@ServiceNow` agent | Direct delegation |
| One-time connectivity test | Create script | `artifacts/` (temp) |
| Recurring incident search | Create script | `scripts/servicenow/` |
| Batch multi-service workflow | Use orchestrator | `scripts/orchestration/` |
| Diagnostic debugging | Create script | `artifacts/` (remove after) |
| Integration unavailable | Create reusable script | `scripts/<service>/` |

**Default: Always try agent/skill first. Create scripts only if no suitable agent exists.**
