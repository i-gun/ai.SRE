---
name: 'jira-authentication'
description: 'Jira Cloud authentication using Windows auth-broker or .env-based host, username, and API token for secure REST API access.'
keywords: ['jira', 'authentication', 'env', 'token', 'validation']
---

# Jira Authentication Skill

This skill validates Jira Cloud authentication before operational project, dashboard, or issue actions are executed. On Windows with `JIRA_BROKER_MODE=true`, use the broker instead of reading Jira credentials from `.env`; see [broker setup](../../../docs/LOCAL_AUTHENTICATION_BROKER.md).

Read the project-root `.env` read-only using the existing loader when needed and permitted. Follow [integration governance](../../../docs/INTEGRATION_GOVERNANCE.md#2-environment-credentials-env-file); never bypass an access denial.

## Reuse-First Tooling Policy
- Prefer existing promoted tooling, shared functions, and approved libraries before adding new automation.
- If a new artifact is needed, extend the smallest existing one or make it promotion-ready with configurable inputs, minimal dependencies, clear logging/error handling, and a usage example.
- Avoid duplicate tooling and propagate any reusable change to relevant agents, prompts, skills, and docs.

## Required Environment Variables

For Windows broker mode, require `AISRE_AUTH_BROKER_CONFIG`, `AISRE_AUTH_BROKER_PIPE`, and `JIRA_BROKER_MODE=true`. Call `BrokerClient().execute("jira.auth_check", {})` inside `BrokerSession()` from `scripts.auth_broker.broker_client`. A rejected or unavailable broker must stop the workflow; do not fall back to `.env`. Never display the returned account identifier unless needed.

For direct authentication:

- `JIRA_HOST`
- `JIRA_USERNAME`
- `JIRA_API_TOKEN`

## Responsibilities

1. Validate required credential fields exist
2. Validate host format (`http://` or `https://`)
3. Normalize host by removing trailing slash
4. Provide safe config object for downstream skills
5. Protect secrets from logs and user-facing messages

## Validation Failure Conditions

- Missing one or more required variables
- Invalid host format
- Empty username or API token

## Security Rules

- Never print plaintext API tokens
- Never include credentials in stack traces shown to users
- Never write secrets to generated files

## Integration

Primary consumer:
- `jira-issue-operations`

Implementation file:
- `jira_env.py`