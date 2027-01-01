---
name: 'confluence-authentication'
description: 'Confluence Cloud authentication and configuration validation using the shared Jira host and username, a dedicated Confluence API token, and scoped space keys.'
keywords: ['confluence', 'authentication', 'env', 'space', 'validation']
---

# Confluence Authentication Skill

This skill validates and normalizes Confluence access configuration from `.env` before Confluence knowledge operations are executed.

Read the project-root `.env` read-only using the existing loader when needed and permitted. Follow [integration governance](../../../docs/INTEGRATION_GOVERNANCE.md#2-environment-credentials-env-file); never bypass an access denial.

## Reuse-First Tooling Policy
- Prefer existing promoted tooling, shared functions, and approved libraries before adding new automation.
- If a new artifact is needed, extend the smallest existing one or make it promotion-ready with configurable inputs, minimal dependencies, clear logging/error handling, and a usage example.
- Avoid duplicate tooling and propagate any reusable change to relevant agents, prompts, skills, and docs.

## Required Environment Variables

- `JIRA_HOST`
- `JIRA_USERNAME`
- `CONFLUENCE_API_TOKEN`
- `CONFLUENCE_SPACE_KEY` — single key or comma-separated list (e.g. `PLATFORM,DEV,OPS`)

Confluence requires its own token; `JIRA_API_TOKEN` is not a fallback. Configure the token with the minimum Confluence permissions needed.

## Responsibilities

1. Validate required credential fields exist
2. Validate host format (`http://` or `https://`)
3. Normalize host by removing trailing slash
4. Parse `CONFLUENCE_SPACE_KEY` as a comma-separated list and normalize each key to uppercase
5. Validate that at least one non-empty space key is present
6. Provide safe config object for downstream skills
7. Protect secrets from logs and user-facing messages

## Validation Failure Conditions

- Missing one or more required variables
- Invalid host format
- Empty username, API token, or space key list

## Security Rules

- Never print plaintext API tokens
- Never include credentials in stack traces shown to users
- Never write secrets to generated files

## Integration

Primary consumer:
- `confluence-knowledge-operations`

Implementation file:
- `confluence_env.py`
