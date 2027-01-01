# Project Overview

This project contains GitHub Copilot AI tools agents and skills for advanced development workflows.

## Quick Start

### Credential Configuration
All integrations read credentials from `.env` in the project root:

```bash
# Copy template to .env (not committed to repository)
cp .env.template .env

# Edit with your credentials
SERVICENOW_HOST=https://your-instance.service-now.com
SERVICENOW_USERNAME=your_user
SERVICENOW_PASSWORD=your_secure_password
SERVICENOW_ASSIGNMENT_GROUPS=Group1,Group2
```

**Security:** `.env` is in `.gitignore` — NEVER commit credentials.

### Use Agents for Operations
Always use agent delegation (`@AgentName`) rather than creating custom scripts:

```bash
@ServiceNow, [operation description]
@Jira, [operation description]
@Confluence, [operation description]
@AzureGit, [operation description]
@NewRelic, [operation description]
@Dynatrace, [operation description]
@RCA, [incident identifier or description]
@Emailer, [operation description]
```

Agents automatically handle credential loading, validation, and error handling.

### Data Bootstrap (Required After Clone)
The `data/` folder is intentionally gitignored for security and does not synchronize across environments.

Before running repository-mapping workflows, generate local data with available agents:

1. Preferred path: `@NewRelic, export current APM service names for account 1679802 and save locally to data/newrelic_apm_service_names_1679802.txt, data/newrelic_apm_service_names_1679802.csv, and data/newrelic_apm_services_1679802.json`
2. Non-chat automation fallback:

```bash
python scripts/newrelic/generate_service_catalog.py --account-id 1679802 --since "30 days ago" --pretty-json
```

This generates the same three files under `data/`.

3. Run: `@Confluence, analyze services in data/newrelic_apm_service_names_1679802.txt`
4. Run: `@AzureGit, map services in data/newrelic_apm_service_names_1679802.txt to repositories`

### Development & Governance
- **Integration Governance** — See [INTEGRATION_GOVERNANCE.md](docs/INTEGRATION_GOVERNANCE.md) for credential handling, script placement, and best practices
- **Agent Capabilities** — See [AGENT_CAPABILITIES.md](docs/AGENT_CAPABILITIES.md) for the current agent catalog, skills, scopes, and operational constraints
- **Hook Setup** — See [GIT_HOOKS_IMPLEMENTATION.md](docs/GIT_HOOKS_IMPLEMENTATION.md) for automated documentation and formatting
- **Repository Mapping (Primary)** — [COMBINED_SERVICE_REPOSITORY_MAPPING_REPORT.md](docs/COMBINED_SERVICE_REPOSITORY_MAPPING_REPORT.md) is the canonical combined view (AzureGit + Confluence + Jira label signal run).
- **Repository Mapping (Supporting)**
  - [AZUREGIT_REPOSITORY_MAPPING_REPORT.md](docs/AZUREGIT_REPOSITORY_MAPPING_REPORT.md) — Project/repository inventory snapshot (278 repos across 15 projects)
  - [SERVICE_REPOSITORY_MAPPING_REPORT.md](docs/SERVICE_REPOSITORY_MAPPING_REPORT.md) — AzureGit-focused service-to-repository baseline analysis
- **Knowledge Mapping** — Run `@Confluence` agent to regenerate service documentation analysis. Current summary: 3.9% coverage, 124 services with documentation gaps. Cross-check with [COMBINED_SERVICE_REPOSITORY_MAPPING_REPORT.md](docs/COMBINED_SERVICE_REPOSITORY_MAPPING_REPORT.md).
- **ServiceNow Resolution Skill Pack** — See [README-SN-RESOLVE.md](.github/prompts/README-SN-RESOLVE.md) for reusable Gigya, RTCDP, and SFSC incident resolution workflows

## Project Structure

### Agent and skill structure

Recent workflow consolidation moved reusable instructions from standalone prompt files into
agent-owned skills. Reusable workflow instructions are maintained as skills in
`.github/skills/<skill-name>/SKILL.md`.
Agent definitions expose the skills they own; invoke cross-system workflows through their
orchestrating agent (such as `@Advisor` or `@RCA`) and delegate platform-specific work to the
corresponding integration agent. This keeps workflow orchestration separate from platform access.

The former standalone prompt files are retained as `.prompt.md.bak` archival copies under
`.github/prompts/`; the `README-*.md` files there are workflow indexes that link to the maintained
skills. Update the skill and its owning agent definition when changing a workflow.

```
├── .github/
│   ├── agents/              # AI agent definitions
│   │   ├── advisor.agent.md
│   │   ├── azuregit.agent.md
│   │   ├── confluence.agent.md
│   │   ├── emailer.agent.md
│   │   ├── gitter.agent.md
│   │   ├── jira.agent.md
│   │   ├── newrelic.agent.md
│   │   ├── rca.agent.md
│   │   └── servicenow.agent.md
│   ├── prompts/             # Archived prompt backups and workflow indexes
│   │   ├── *.prompt.md.bak
│   │   ├── README-SN-RESOLVE.md
│   │   └── README-SN-PRB-Jira.md
│   └── skills/              # Domain-specific skill implementations
│       ├── rca-intake/
│       │   └── SKILL.md
│       ├── cve-impact-analysis/
│       │   └── SKILL.md
│       ├── servicenow-resolve-incident-strict/
│       │   └── SKILL.md
│       └── gitter-credentials/
│           ├── SKILL.md
│           ├── SETUP.md
│           ├── README.md
│           ├── ARCHITECTURE.md
│           ├── gitter_credentials.py
│           └── gitter_credentials.js
│       └── servicenow-authentication/
│           ├── SKILL.md
│           └── servicenow_env.py
│       └── servicenow-incident-operations/
│           ├── SKILL.md
│           ├── README.md
│           └── servicenow_client.py
│       └── jira-authentication/
│           ├── SKILL.md
│           └── jira_env.py
│       └── jira-issue-operations/
│           ├── SKILL.md
│           ├── README.md
│           └── jira_client.py
│       └── confluence-authentication/
│           ├── SKILL.md
│           └── confluence_env.py
│       └── confluence-knowledge-operations/
│           ├── SKILL.md
│           ├── README.md
│           └── confluence_client.py
│       └── azuregit-authentication/
│           ├── SKILL.md
│           └── azuregit_env.py
│       └── azuregit-repository-operations/
│           ├── SKILL.md
│           ├── README.md
│           └── azuregit_client.py
│       └── newrelic-authentication/
│           └── SKILL.md
│       └── newrelic-alert-operations/
│           └── SKILL.md
│       └── newrelic-log-operations/
│           ├── SKILL.md
│           └── README.md
│       └── rca-log-forensics/
│           └── SKILL.md
│       └── rca-incident-similarity/
│           └── SKILL.md
│       └── rca-servicenow-mining/
│           └── SKILL.md
│       └── rca-jira-lifecycle/
│           └── SKILL.md
│       └── rca-confluence-context/
│           └── SKILL.md
│       └── rca-azuregit-attribution/
│           └── SKILL.md
│       └── rca-cross-system-correlation/
│           └── SKILL.md
│       └── rca-visualization/
│           └── SKILL.md
│       └── rca-report-authoring/
│           └── SKILL.md
│       └── emailer-connection/
│           ├── SKILL.md
│           └── outlook_env.py
│       └── emailer-mail-operations/
│           ├── SKILL.md
│           ├── README.md
│           └── outlook_client.py
├── docs/                    # Project and implementation documentation
│   ├── GIT_HOOKS_IMPLEMENTATION.md
│   ├── GITTER_CREDENTIALS_SKILL_SUMMARY.md
│   ├── INTEGRATION_GOVERNANCE.md
│   └── NEWRELIC_SERVICENOW_ORCHESTRATOR_USAGE.md
├── scripts/                 # Core operational scripts
│   └── confluence/
│       ├── common.py
│       ├── search_space_pages.py
│       ├── search_content.py
│       └── build_service_flow_graph.py
│   └── newrelic/
│       ├── common.py
│       ├── search_logs.py
│       ├── analyze_trends.py
│       ├── trace_dependencies.py
│       ├── root_cause_analysis.py
│       └── generate_service_catalog.py
│   └── azuregit/
│       ├── common.py
│       └── fetch_repo_map.py
│   └── orchestration/
│       └── newrelic_servicenow_alert_orchestrator.py
│   └── servicenow/
│       ├── common.py
│       ├── batch_resolve_triggered_incidents.py
│       ├── create_issue_from_problem.py
├── data/                    # Local generated input data (gitignored, not synchronized)
│   ├── newrelic_apm_service_names_1679802.txt
│   ├── newrelic_apm_service_names_1679802.csv
│   └── newrelic_apm_services_1679802.json
├── artifacts/               # Gitignored: local-only temp scripts and generated outputs
│   └── servicenow/
│       └── archive/
│           ├── diagnose_issue_table.py
│           ├── execute_incident_operations.py
│           ├── resolve_incident_script.py
│           ├── search_final_resolved_incidents.py
│           ├── search_resolved_incidents.py
│           └── test_query_variations.py
├── tests/
│   ├── test_confluence_client.py
│   ├── test_newrelic_scripts.py
│   ├── test_newrelic_servicenow_alert_orchestrator.py
│   ├── test_servicenow_client.py
│   └── test_servicenow_scripts.py
├── git-hooks/               # Hook sources tracked in repo
├── .env.template            # Environment configuration template
├── .env.example             # Example configuration
├── .gitignore               # Git security excludes
└── README.md                # This file
```

## Agents

### Advisor Agent
Senior advisor specializing in GitHub Copilot AI tools architecture and enterprise adoption strategies.

### Gitter Agent
Expert Git workflow strategist for repository optimization and team collaboration using `.env` credentials.

### ServiceNow Agent
Incident lifecycle operations agent for secure ServiceNow communication using `.env` credentials, including incident creation, assignment/reassignment, priority changes, and incident-to-problem linkage.

### Jira Agent
Jira Cloud operations agent for project lookup, dashboard discovery, issue search, fetch, create, update, comment, and issue linking using `.env` credentials.

### Confluence Agent
Confluence knowledge operations agent for scoped page browsing, CQL search, content retrieval, cross-page service relationship discovery, and service-flow graph generation using `.env` credentials.

### AzureGit Agent
Azure DevOps Git read-only operations agent for scoped multi-project repository lookup, code search, and lightweight codebase analysis using `.env` credentials.

### AzurePortal Agent
Azure public-cloud read-only agent for bounded Resource Graph discovery, workspace-based Application Insights telemetry, Azure Monitor Logs and metrics, fired alerts, monitoring definitions, and Activity Log. Uses explicit Entra identity and configured scope allowlists.

### NewRelic Agent
New Relic observability agent for log search, trend analysis, dependency traversal, automated root cause analysis, and alert acknowledgment across configured accounts using `.env` credentials. Primary account: CTC Production `1679802`.

### Dynatrace Agent
Dynatrace observability intelligence agent for single-environment Grail/DQL log search, anomaly trends, Smartscape service dependency traversal, and Davis AI evidence-led problem investigation. It can post an audit-trail acknowledgment comment with explicit user intent; it never changes a problem's status.

### RCA Agent
Elite RCA Orchestrator for end-to-end, evidence-driven root cause analysis. Correlates New Relic observability, ServiceNow incidents, Jira work tracking, Confluence knowledge, and AzureGit source attribution into a defensible RCA package. Requires explicit `APPROVE_RUN_RCA` command to begin execution. Use the [rca-intake skill](.github/skills/rca-intake/SKILL.md) to initiate an investigation.

### Emailer Agent
Local mail integration agent operating against the already-authenticated Outlook desktop client via Windows COM automation. Centralizes redaction-aware, recipient-governed draft composition and recursive inbox/folder reading using non-secret `.env` configuration.

## Skills

### Gitter Credentials Skill
Secure credential management for Git operations with support for SSH keys, tokens, and GPG signing loaded from `.env`.

### ServiceNow Authentication Skill
Credential validation and normalization for ServiceNow host, username, and password loaded from `.env`.

### ServiceNow Incident Operations Skill
ServiceNow Incident, Problem, and Issue Table API operations for scoped incident retrieval/creation, assignment/reassignment, work-note updates, matrix-based priority changes, incident-to-problem linkage, issue-from-problem creation, and validated resolution workflows.

### Jira Authentication Skill
Credential validation and normalization for Jira Cloud host, username, and API token loaded from `.env`.

### Jira Issue Operations Skill
Jira Cloud Project, Dashboard, and Issue API operations for search, fetch, create, update, comment, and issue-link workflows.

### Confluence Authentication Skill
Credential validation and normalization for Confluence access using the Jira Cloud host and username, a dedicated `CONFLUENCE_API_TOKEN`, and a Confluence space key from `.env`.

### Confluence Knowledge Operations Skill
Confluence Cloud content operations for space browsing, CQL search, page retrieval, schema/service signal extraction, relationship linking, and service-flow graph construction.

### AzureGit Authentication Skill
Credential validation and normalization for Azure DevOps organization, scoped project allowlist, PAT, and optional API version loaded from `.env`.

### AzureGit Repository Operations Skill
Read-only Azure DevOps Git operations for repository discovery, file listing, content search, and lightweight repository structure analysis across scoped projects.

### AzurePortal Authentication Skill
Validates explicit Azure CLI, managed-identity, or service-principal authentication and tenant, subscription, workspace, resource-group, resource, and query-bound configuration.

### AzurePortal Resource Operations Skill
Read-only Azure Resource Graph discovery, ambiguity-safe resource resolution, non-secret metadata, and workspace-based Application Insights resource-to-workspace mapping.

### AzurePortal Monitoring Operations Skill
Fixed-template Azure Monitor Logs and Application Insights queries, schema metadata, bounded metrics and comparisons, fired alerts, monitoring definitions, Activity Log, and diagnostic settings.

### NewRelic Authentication Skill
Credential validation and normalization for New Relic API key and comma-separated account ID list loaded from `.env`.

### NewRelic Alert Operations Skill
Fetch open unacknowledged New Relic issues scoped to account `1679802` and policies matching Digital Operations prefix, then acknowledge them with platform-resolved username.

### NewRelic Log Operations Skill
New Relic log search, trend analysis, pod restart checking, JWT/auth anomaly detection, dependency traversal, and automated RCA scoring across configured accounts.

### Dynatrace Authentication Skill
Validates the Dynatrace environment URL, API token, and comment attribution username loaded from `.env`; credentials are never emitted in user-facing output or generated artifacts.

### Dynatrace Monitoring Operations Skill
Provides scoped Grail/DQL log search and trend analysis, Smartscape dependency traversal, and root-cause analysis that prioritizes native Davis AI evidence before bounded fallback log-pattern analysis.

### Dynatrace Problem Operations Skill
Searches and retrieves Dynatrace Problems v2 records and posts audit-trail comments. Dynatrace does not offer an acknowledgment status mutation, so comments always leave the problem's `OPEN` or `CLOSED` state unchanged.

### RCA Log Forensics Skill
Multi-account New Relic log forensics for deep error collection, burst detection, novelty scoring, pod restart analysis, JWT/auth anomaly detection, and pre/post-incident trend comparison.

### RCA Incident Similarity Skill
Discovers and differentially compares historical ServiceNow incidents against a target incident using signal matching, symptom overlap, resolution pattern mining, and recurrence scoring.

### RCA ServiceNow Mining Skill
Extracts structured timeline, assignee history, work notes, resolution notes, and linked problem/task records from a target ServiceNow incident.

### RCA Jira Lifecycle Skill
Jira lifecycle interpretation for discovering related issues, transition history, comment analysis, component and label ownership, fix-version linking, and dependency chain mapping.

### RCA Confluence Context Skill
Retrieves architecture documentation, service ownership pages, runbooks, known-error records, and prior RCA guidance from Confluence relevant to a target incident or service.

### RCA AzureGit Attribution Skill
Scoped repository discovery, service-name-driven code search, call-path tracing, fault location hypothesis generation, and confidence-scored attribution for RCA source analysis.

### RCA Cross-System Correlation Skill
Builds a unified causal timeline, scores competing hypotheses, rejects weak candidates, and produces a root cause determination with contributing factors from all evidence streams.

### RCA Visualization Skill
Produces structured chart data, error volume trend tables, latency overlays, incident timeline Mermaid diagrams, and causal relationship graphs from correlated evidence streams.

### RCA Report Authoring Skill
Assembles the complete, structured RCA markdown document from all stream outputs, including executive summary, technical timeline, evidence matrix, code attribution pack, corrective actions, and validation plan.

### Emailer Connection Skill
Validates the local Outlook desktop COM connection and normalizes non-secret `.env` configuration (mailbox address, watched folders, recipient allowlist, send mode, redaction ruleset path).

### Emailer Mail Operations Skill
Redaction-aware draft-for-review composition and recursive inbox/folder reading against the validated local Outlook session, with fail-closed recipient domain allowlisting.

### Confluence Scripts & Tests
- Helper scripts in `scripts/confluence/` support page browsing, CQL search, and service-flow graph generation.
- Unit tests in `tests/test_confluence_client.py` validate graph extraction and CQL space-scoping behavior.

### ServiceNow Script Safety
- Core mutation scripts under `scripts/servicenow/` are parameterized and default to read-only mode.
- Use explicit execution flags only after reviewing listed records and input values.

### Orchestration Script Safety
- Cross-system mutation scripts under `scripts/orchestration/` also default to read-only mode.
- Use explicit execution flags and alert-count thresholds before acknowledging alerts or creating/updating incidents.

### Test Commands
- Run the full suite with `python -m unittest discover -s tests`.
- Use targeted module runs for focused validation while editing individual integrations.

### CI Validation
- GitHub Actions runs the discovered Python unit test suite on pushes and pull requests via [.github/workflows/python-tests.yml](.github/workflows/python-tests.yml).

## File Changes Log

This section is automatically maintained by pre-commit hooks.


## Recent Changes

**Updated: 2026-08-17 12:07:50**

**Files Modified** (3):
- `git-hooks/HOOKS_DOCUMENTATION.md` - 10 line changes
- `git-hooks/post-checkout` - 0 line changes
- `git-hooks/pre-commit` - 0 line changes



## Recent Changes

**Updated: 2026-08-19 13:23:58**

**New Files Added** (2):
- `scripts/jira/export_field_catalog.py` - Python implementation
- `scripts/servicenow/export_table_fields.py` - Python implementation

**Files Modified** (19):
- `.github/agents/jira.agent.md` - 11 line changes
- `.github/agents/servicenow.agent.md` - 7 line changes
- `.github/prompts/cve-impact-analysis.prompt.md` - 27 line changes
- `.github/prompts/cve-impact-daily-operator.prompt.md` - 27 line changes
- `.github/prompts/cve-impact-execute.prompt.md` - 21 line changes
- `.github/prompts/expiring-secrets-analysis.prompt.md` - 25 line changes
- `.github/prompts/expiring-secrets-daily-operator.prompt.md` - 10 line changes
- `.github/prompts/expiring-secrets-execute.prompt.md` - 9 line changes
- `.github/skills/confluence-knowledge-operations/SKILL.md` - 13 line changes
- `.github/skills/confluence-knowledge-operations/confluence_client.py` - 90 line changes
- `.github/skills/jira-issue-operations/SKILL.md` - 13 line changes
- `.github/skills/jira-issue-operations/jira_client.py` - 10 line changes
- `.github/skills/servicenow-incident-operations/servicenow_client.py` - 5 line changes
- `scripts/jira/create_issue_from_servicenow_handoff.py` - 50 line changes
- `scripts/jira/create_secrets_ddl_bet.py` - 77 line changes
- `scripts/servicenow/create_cve_incident_problem.py` - 60 line changes
- `scripts/servicenow/cve_payload_preview.py` - 47 line changes
- `tests/test_confluence_client.py` - 54 line changes
- `tests/test_servicenow_client.py` - 4 line changes



## Recent Changes

**Updated: 2026-08-26 11:29:23**

**New Files Added** (3):
- `.github/CODEOWNERS`
- `.github/prompts/gitter-pull-request.prompt.md` - Documentation
- `scripts/gitter/verify_branch_protection.py` - Python implementation

**Files Modified** (14):
- `.env.example` - 3 line changes
- `.env.template` - 31 line changes
- `.github/agents/gitter.agent.md` - 16 line changes
- `.github/prompts/gitter-repository-sync.prompt.md` - 36 line changes
- `.github/prompts/jira-create-issue-from-servicenow-handoff.prompt.md` - 56 line changes
- `.github/prompts/servicenow-incident-to-prb-jira-strict.prompt.md` - 108 line changes
- `.github/skills/gitter-credentials/SKILL.md` - 26 line changes
- `.github/skills/gitter-credentials/gitter_credentials.py` - 27 line changes
- `.github/skills/jira-issue-operations/SKILL.md` - 37 line changes
- `.github/skills/jira-issue-operations/jira_client.py` - 56 line changes
- `.github/skills/servicenow-incident-operations/SKILL.md` - 43 line changes
- `.github/skills/servicenow-incident-operations/servicenow_client.py` - 76 line changes
- `.github/workflows/python-tests.yml` - 8 line changes
- `docs/GITTER_CREDENTIALS_SKILL_SUMMARY.md` - 3 line changes



## Recent Changes

**Updated: 2026-08-30 16:21:08**

**New Files Added** (9):
- `.github/agents/emailer.agent.md` - Documentation
- `.github/skills/emailer-connection/SKILL.md` - Documentation
- `.github/skills/emailer-connection/outlook_env.py` - Python implementation
- `.github/skills/emailer-mail-operations/README.md` - Documentation
- `.github/skills/emailer-mail-operations/SKILL.md` - Documentation
- `.github/skills/emailer-mail-operations/outlook_client.py` - Python implementation
- `scripts/emailer/build_folder_map.py` - Python implementation
- `scripts/emailer/redaction_rules.json`
- `scripts/emailer/send_test_email.py` - Python implementation

**Files Modified** (3):
- `.env.example` - 9 line changes
- `README.md` - 20 line changes
- `requirements.txt` - 3 line changes



## Recent Changes

**Updated: 2026-08-30 16:34:25**

**Files Modified** (1):
- `requirements.txt` - 4 line changes



## Recent Changes

**Updated: 2026-08-30 17:02:41**

**Files Modified** (3):
- `.github/agents/gitter.agent.md` - 6 line changes
- `.github/prompts/gitter-pull-request.prompt.md` - 54 line changes
- `.github/prompts/gitter-repository-sync.prompt.md` - 51 line changes



## Recent Changes

**Updated: 2026-08-30 17:33:46**

**Files Modified** (3):
- `.github/agents/gitter.agent.md` - 3 line changes
- `.github/prompts/gitter-pull-request.prompt.md` - 8 line changes
- `.github/prompts/gitter-repository-sync.prompt.md` - 25 line changes



## Recent Changes

**Updated: 2026-09-07 14:06:03**

**New Files Added** (7):
- `.github/agents/dynatrace.agent.md` - Documentation
- `.github/skills/dynatrace-authentication/SKILL.md` - Documentation
- `.github/skills/dynatrace-authentication/dynatrace_env.py` - Python implementation
- `.github/skills/dynatrace-monitoring-operations/SKILL.md` - Documentation
- `.github/skills/dynatrace-monitoring-operations/dynatrace_client.py` - Python implementation
- `.github/skills/dynatrace-problem-operations/SKILL.md` - Documentation
- `.github/skills/dynatrace-problem-operations/dynatrace_problems_client.py` - Python implementation

**Files Modified** (3):
- `.env.example` - 10 line changes
- `.env.template` - 42 line changes
- `docs/INTEGRATION_GOVERNANCE.md` - 91 line changes



## Recent Changes

**Updated: 2026-09-07 14:27:37**

**New Files Added** (1):
- `docs/AGENT_CAPABILITIES.md` - Documentation

**Files Modified** (1):
- `README.md` - 16 line changes



## Recent Changes

**Updated: 2026-11-08 20:26:30**

**New Files Added** (26):
- `.github/skills/agent-handoff-result-schema/SKILL.md` - Documentation
- `.github/skills/cve-impact-analysis/SKILL.md` - Documentation
- `.github/skills/cve-impact-daily-operator/SKILL.md` - Documentation
- `.github/skills/cve-impact-execute/SKILL.md` - Documentation
- `.github/skills/expiring-secrets-analysis/SKILL.md` - Documentation
- `.github/skills/expiring-secrets-daily-operator/SKILL.md` - Documentation
- `.github/skills/expiring-secrets-execute/SKILL.md` - Documentation
- `.github/skills/gitter-pull-request/SKILL.md` - Documentation
- `.github/skills/gitter-repository-sync/SKILL.md` - Documentation
- `.github/skills/jira-create-issue-from-servicenow-handoff/SKILL.md` - Documentation
- `.github/skills/newrelic-servicenow-orchestrator-30m-odp/SKILL.md` - Documentation
- `.github/skills/rca-azuregit-code-attribution/SKILL.md` - Documentation
- `.github/skills/rca-deep-investigation/SKILL.md` - Documentation
- `.github/skills/rca-executive-summary/SKILL.md` - Documentation
- `.github/skills/rca-final-report-assembly/SKILL.md` - Documentation
- `.github/skills/rca-hypothesis-stress-test/SKILL.md` - Documentation
- `.github/skills/rca-intake/SKILL.md` - Documentation
- `.github/skills/rca-similar-incident-comparison/SKILL.md` - Documentation
- `.github/skills/servicenow-assign-unassigned-incidents/SKILL.md` - Documentation
- `.github/skills/servicenow-finalize-incident-from-jira-result/SKILL.md` - Documentation
- `.github/skills/servicenow-incident-to-prb-jira-strict/SKILL.md` - Documentation
- `.github/skills/servicenow-raise-priority-strict/SKILL.md` - Documentation
- `.github/skills/servicenow-resolve-gigya-incidents/SKILL.md` - Documentation
- `.github/skills/servicenow-resolve-incident-strict/SKILL.md` - Documentation
- `.github/skills/servicenow-resolve-rtcdp-incidents/SKILL.md` - Documentation
- `.github/skills/servicenow-resolve-sfsc-incidents/SKILL.md` - Documentation

**Files Modified** (8):
- `.env.template` - 4 line changes
- `.github/agents/servicenow.agent.md` - 4 line changes
- `.github/prompts/README-SN-PRB-Jira.md` - 24 line changes
- `.github/prompts/README-SN-RESOLVE.md` - 16 line changes
- `.github/skills/gitter-credentials/SKILL.md` - 4 line changes
- `README.md` - 22 line changes
- `docs/NEWRELIC_SERVICENOW_ORCHESTRATOR_USAGE.md` - 4 line changes
- `scripts/orchestration/newrelic_servicenow_alert_orchestrator.py` - 12 line changes



## Recent Changes

**Updated: 2026-11-21 17:03:07**

**New Files Added** (13):
- `.github/agents/azureportal.agent.md` - Documentation
- `.github/skills/azureportal-authentication/SKILL.md` - Documentation
- `.github/skills/azureportal-authentication/azureportal_env.py` - Python implementation
- `.github/skills/azureportal-authentication/azureportal_errors.py` - Python implementation
- `.github/skills/azureportal-authentication/azureportal_query_templates.py` - Python implementation
- `.github/skills/azureportal-authentication/azureportal_transport.py` - Python implementation
- `.github/skills/azureportal-monitoring-operations/SKILL.md` - Documentation
- `.github/skills/azureportal-monitoring-operations/azureportal_monitoring_client.py` - Python implementation
- `.github/skills/azureportal-resource-operations/SKILL.md` - Documentation
- `.github/skills/azureportal-resource-operations/azureportal_resource_client.py` - Python implementation
- `docs/AZUREPORTAL.md` - Documentation
- `docs/SERVICENOW_AUTHENTICATION.md` - Documentation
- `tests/test_azureportal.py` - Python implementation

**Files Modified** (49):
- `.copilot-instructions.md` - 16 line changes
- `.env.example` - 32 line changes
- `.env.template` - 66 line changes
- `.github/agents/advisor.agent.md` - 3 line changes
- `.github/agents/gitter.agent.md` - 8 line changes
- `.github/agents/jira.agent.md` - 4 line changes
- `.github/agents/rca.agent.md` - 4 line changes
- `.github/agents/servicenow.agent.md` - 15 line changes
- `.github/prompts/README-SN-PRB-Jira.md` - 18 line changes
- `.github/prompts/README-SN-RESOLVE.md` - 6 line changes
- `.github/skills/agent-handoff-result-schema/SKILL.md` - 9 line changes
- `.github/skills/cve-impact-analysis/SKILL.md` - 6 line changes
- `.github/skills/cve-impact-daily-operator/SKILL.md` - 7 line changes
- `.github/skills/cve-impact-execute/SKILL.md` - 6 line changes
- `.github/skills/expiring-secrets-analysis/SKILL.md` - 6 line changes
- `.github/skills/expiring-secrets-daily-operator/SKILL.md` - 7 line changes
- `.github/skills/expiring-secrets-execute/SKILL.md` - 6 line changes
- `.github/skills/gitter-pull-request/SKILL.md` - 26 line changes
- `.github/skills/gitter-repository-sync/SKILL.md` - 22 line changes
- `.github/skills/jira-create-issue-from-servicenow-handoff/SKILL.md` - 8 line changes
- `.github/skills/newrelic-servicenow-orchestrator-30m-odp/SKILL.md` - 5 line changes
- `.github/skills/rca-azuregit-code-attribution/SKILL.md` - 6 line changes
- `.github/skills/rca-deep-investigation/SKILL.md` - 5 line changes
- `.github/skills/rca-executive-summary/SKILL.md` - 5 line changes
- `.github/skills/rca-final-report-assembly/SKILL.md` - 5 line changes
- `.github/skills/rca-hypothesis-stress-test/SKILL.md` - 5 line changes
- `.github/skills/rca-intake/SKILL.md` - 7 line changes
- `.github/skills/rca-similar-incident-comparison/SKILL.md` - 5 line changes
- `.github/skills/servicenow-assign-unassigned-incidents/SKILL.md` - 8 line changes
- `.github/skills/servicenow-authentication/SKILL.md` - 17 line changes
- `.github/skills/servicenow-authentication/servicenow_env.py` - 53 line changes
- `.github/skills/servicenow-finalize-incident-from-jira-result/SKILL.md` - 8 line changes
- `.github/skills/servicenow-incident-operations/README.md` - 11 line changes
- `.github/skills/servicenow-incident-operations/SKILL.md` - 11 line changes
- `.github/skills/servicenow-incident-operations/servicenow_client.py` - 136 line changes
- `.github/skills/servicenow-incident-to-prb-jira-strict/SKILL.md` - 6 line changes
- `.github/skills/servicenow-raise-priority-strict/SKILL.md` - 6 line changes
- `.github/skills/servicenow-resolve-gigya-incidents/SKILL.md` - 8 line changes
- `.github/skills/servicenow-resolve-incident-strict/SKILL.md` - 6 line changes
- `.github/skills/servicenow-resolve-rtcdp-incidents/SKILL.md` - 8 line changes
- `.github/skills/servicenow-resolve-sfsc-incidents/SKILL.md` - 8 line changes
- `README.md` - 27 line changes
- `docs/AGENT_CAPABILITIES.md` - 33 line changes
- `docs/INTEGRATION_GOVERNANCE.md` - 28 line changes
- `requirements.txt` - 3 line changes
- `scripts/servicenow/common.py` - 40 line changes
- `tests/test_servicenow_client.py` - 122 line changes
- `tests/test_servicenow_env.py` - 25 line changes
- `tests/test_servicenow_scripts.py` - 43 line changes



## Recent Changes

**Updated: 2026-12-17 14:56:34**

**Files Modified** (22):
- `.github/agents/advisor.agent.md` - 6 line changes
- `.github/agents/azuregit.agent.md` - 4 line changes
- `.github/agents/azureportal.agent.md` - 3 line changes
- `.github/agents/confluence.agent.md` - 4 line changes
- `.github/agents/dynatrace.agent.md` - 4 line changes
- `.github/agents/emailer.agent.md` - 4 line changes
- `.github/agents/gitter.agent.md` - 4 line changes
- `.github/agents/jira.agent.md` - 4 line changes
- `.github/agents/newrelic.agent.md` - 4 line changes
- `.github/agents/rca.agent.md` - 12 line changes
- `.github/agents/servicenow.agent.md` - 4 line changes
- `.github/skills/azuregit-authentication/SKILL.md` - 4 line changes
- `.github/skills/azureportal-authentication/SKILL.md` - 4 line changes
- `.github/skills/confluence-authentication/SKILL.md` - 4 line changes
- `.github/skills/dynatrace-authentication/SKILL.md` - 4 line changes
- `.github/skills/emailer-connection/SKILL.md` - 4 line changes
- `.github/skills/gitter-credentials/SKILL.md` - 4 line changes
- `.github/skills/jira-authentication/SKILL.md` - 4 line changes
- `.github/skills/newrelic-authentication/SKILL.md` - 4 line changes
- `.github/skills/servicenow-authentication/SKILL.md` - 4 line changes
- `docs/AGENT_CAPABILITIES.md` - 26 line changes
- `docs/INTEGRATION_GOVERNANCE.md` - 16 line changes



## Recent Changes

**Updated: 2026-12-17 16:59:09**

**Files Modified** (4):
- `.copilot-instructions.md` - 19 line changes
- `README.md` - 8 line changes
- `docs/AGENT_CAPABILITIES.md` - 5 line changes
- `docs/INTEGRATION_GOVERNANCE.md` - 5 line changes



## Recent Changes

**Updated: 2026-12-29 21:22:30**

**New Files Added** (3):
- `scripts/servicenow/playwright_session_auth.py` - Python implementation
- `scripts/servicenow/session_cache.py` - Python implementation
- `tests/test_servicenow_playwright_session.py` - Python implementation

**Files Modified** (11):
- `.env.example` - 28 line changes
- `.env.template` - 44 line changes
- `.github/agents/servicenow.agent.md` - 25 line changes
- `.github/skills/servicenow-authentication/SKILL.md` - 15 line changes
- `.github/skills/servicenow-authentication/servicenow_env.py` - 12 line changes
- `.github/skills/servicenow-incident-operations/README.md` - 6 line changes
- `.github/skills/servicenow-incident-operations/SKILL.md` - 11 line changes
- `.github/skills/servicenow-incident-operations/servicenow_client.py` - 81 line changes
- `docs/INTEGRATION_GOVERNANCE.md` - 6 line changes
- `docs/SERVICENOW_AUTHENTICATION.md` - 90 line changes
- `requirements.txt` - 3 line changes



## Recent Changes

**Updated: 2026-12-30 11:59:52**

**Files Modified** (3):
- `.github/skills/gitter-credentials/SKILL.md` - 7 line changes
- `.github/skills/gitter-credentials/gitter_credentials.py` - 6 line changes
- `tests/test_gitter_credentials.py` - 31 line changes



## Recent Changes

**Updated: 2027-01-01 20:07:39**

**New Files Added** (11):
- `artifacts/auth_broker_config.example.json`
- `docs/LOCAL_AUTHENTICATION_BROKER.md` - Documentation
- `scripts/auth_broker/__init__.py` - Python implementation
- `scripts/auth_broker/app.py` - Python implementation
- `scripts/auth_broker/broker_client.py` - Python implementation
- `scripts/auth_broker/cli.py` - Python implementation
- `scripts/auth_broker/core.py` - Python implementation
- `scripts/auth_broker/env_migration.py` - Python implementation
- `scripts/auth_broker/operations.py` - Python implementation
- `scripts/auth_broker/windows_pipe.py` - Python implementation
- `tests/test_auth_broker.py` - Python implementation

**Files Modified** (10):
- `.env.template` - 20 line changes
- `.github/agents/jira.agent.md` - 12 line changes
- `.github/skills/jira-authentication/SKILL.md` - 10 line changes
- `.github/skills/jira-issue-operations/SKILL.md` - 10 line changes
- `.github/skills/jira-issue-operations/jira_client.py` - 140 line changes
- `docs/INTEGRATION_GOVERNANCE.md` - 17 line changes
- `requirements.txt` - 8 line changes
- `scripts/bootstrap_shared.py` - 22 line changes
- `scripts/jira/http_common.py` - 38 line changes
- `tests/test_jira_client.py` - 19 line changes



## Recent Changes

**Updated: 2027-01-01 20:08:07**

**Files Modified** (4):
- `.github/agents/servicenow.agent.md` - 31 line changes
- `.github/skills/servicenow-authentication/SKILL.md` - 28 line changes
- `.github/skills/servicenow-incident-operations/SKILL.md` - 30 line changes
- `docs/SERVICENOW_AUTHENTICATION.md` - 13 line changes


