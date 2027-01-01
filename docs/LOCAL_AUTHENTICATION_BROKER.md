# Local Authentication Broker

The broker keeps platform credentials outside the repository and decrypts them in the broker or its operator CLI. It is opt-in. Existing integrations continue to use `.env` unless `*_BROKER_MODE=true` is configured for that integration.

## Security boundary

- The broker exposes only named read/write operations. It has no generic proxy, shell, database, URL, or credential endpoint.
- HTTPS destinations must be in the broker allowlist and resolve to public addresses. Redirects and caller-selected hosts are rejected.
- Responses are limited and reduced to operation-specific fields. Credentials are never returned.
- Brokers authenticate OS principals, not a particular agent or LLM. Any process using an authorized principal may call permitted operations.
- Same-user mode does not protect credentials from processes running with unrestricted access to that OS identity. It is development-only unless its deployment risk is explicitly accepted.
- Administrators and a compromised broker process can access decrypted credentials. Neither DPAPI, Keychain, nor Secret Service removes that risk.

## Storage

The encrypted credential file is outside the repository:

- Windows: `%LOCALAPPDATA%\ai.SRE\auth-broker\credentials.json`
- macOS: `~/Library/Application Support/ai.SRE/auth-broker/credentials.json`
- Linux: `${XDG_CONFIG_HOME:-~/.config}/ai-sre/auth-broker/credentials.json`

Set `AISRE_AUTH_BROKER_PROFILE` to use a configured non-default profile. The key is protected through keyring-backed OS facilities. Linux requires a Secret Service backend; the broker rejects plaintext, memory, and locked/unavailable backends. Windows and macOS require a maintained keyring backend for the current OS identity.

The non-secret broker JSON must be outside the repository. A recommended location is `${XDG_CONFIG_HOME:-~/.config}/ai-sre/auth-broker/broker.json` on Linux, `~/Library/Application Support/ai.SRE/auth-broker/broker.json` on macOS, or `%APPDATA%\ai.SRE\auth-broker\broker.json` on Windows. Copy [artifacts/auth_broker_config.example.json](../artifacts/auth_broker_config.example.json) to one of these locations, replace placeholders, and set `AISRE_AUTH_BROKER_CONFIG` to that absolute path. Do not place real credentials in this file.

Backup and recovery are not interchangeable across users or machines. A backup of the encrypted file without its OS-protected key is not recoverable.

## Transport status

Linux supports a Unix-domain socket in same-user mode. The socket and parent directory are restricted to owner-only permissions. Same-user principals are also listed in `allowed_principals`.

Isolated mode is disabled on Linux and macOS by the CLI until verified peer identity and an independently authorized approver channel are demonstrated. A Unix-domain socket or a changed configuration mode alone is not isolation. Same-user mode requires explicit deployment-owner acceptance.

Windows supports a local named pipe in same-user mode. Its DACL grants the broker user access, remote clients are rejected, and both endpoints check the peer's Windows user SID. The server obtains the caller account from the impersonated pipe client rather than trusting a caller-supplied principal. This does not isolate processes running as the same Windows user and is not an independently reviewed production security boundary. Windows isolated mode and independent write approval remain disabled.

## Configuration

Copy `artifacts/auth_broker_config.example.json` outside the repository. Set:

```text
AISRE_AUTH_BROKER_CONFIG=/secure/non-repository/path/broker.json
AISRE_AUTH_BROKER_SOCKET=/secure/non-repository/path/broker.sock
AISRE_AUTH_BROKER_PROFILE=/secure/non-repository/profile
```

Do not put credentials in this JSON. It contains only mode, principals, and HTTPS destination allowlists.

## Install dependencies

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Linux/macOS equivalent:

```bash
python3 -m pip install -r requirements.txt
```

## Enrollment

Enrollment is interactive and masked. It must be run directly by the local operator under the broker identity.

```powershell
.\.venv\Scripts\python.exe -m scripts.auth_broker.cli enroll jira
.\.venv\Scripts\python.exe -m scripts.auth_broker.cli enroll servicenow
.\.venv\Scripts\python.exe -m scripts.auth_broker.cli enroll newrelic
.\.venv\Scripts\python.exe -m scripts.auth_broker.cli enroll confluence
```

Do not pass credentials as command arguments. In isolated mode, run these commands as the broker OS identity. Never import `.env` values automatically.

### One-time environment migration

An operator can explicitly import settings from one chosen environment file into the current broker profile:

```powershell
.\.venv\Scripts\python.exe -m scripts.auth_broker.cli migrate-env --env-file .env --confirm
```

Run the command as the OS identity that owns the broker profile. It reads the named file without loading its values into the process environment, prints group names only, and writes the recognized settings into the encrypted credential store. The source file is not modified or deleted. The import is recorded inside that store and cannot be repeated for the same profile. No migration runs at startup or through an agent request.

Recognized settings use the `AZURE_`, `AZUREPORTAL_`, `CONFLUENCE_`, `DYNATRACE_`, `EMAILER_`, `GITHUB_`, `GIT_`, `GPG_`, `JIRA_`, `NEWRELIC_`, and `SERVICENOW_` prefixes, plus `ENVIRONMENT_PROFILE` and `REQUESTS_CA_BUNDLE`. Other keys are not imported. Duplicate recognized keys, an unreadable existing store, and an unavailable keyring stop the import without replacing the credential file. Do not run enrollment, rotation, or another migration on the same profile concurrently.

Complete Jira and New Relic settings also create the existing broker adapter credential entries. Other settings, including ServiceNow and Confluence, are **stored only**: the migration does not make them available to agents or enable their broker operations. In particular, ServiceNow assignment-group and Confluence space-scope enforcement must be addressed before automatically creating those adapter entries. External SSH and GPG key files and Outlook sessions are not copied. No credentials are validated online, no destination allowlists are changed, and agents are not switched to broker mode.

If an adapter entry already exists, the import fails without replacing it. To explicitly replace conflicting Jira or New Relic entries during the first migration, add `--replace-existing`; unrelated existing entries are retained. The encrypted copy does not remove the plaintext source, and keeping that source retains its existing exposure risk.

## Start and stop

Windows same-user Jira setup, using already enrolled credentials:

```powershell
.\.venv\Scripts\python.exe -m scripts.auth_broker.cli configure-windows
$env:AISRE_AUTH_BROKER_CONFIG = Join-Path $env:LOCALAPPDATA 'ai.SRE\auth-broker\broker.json'
$env:AISRE_AUTH_BROKER_PIPE = '\\.\pipe\ai-sre-auth-broker-jira'
$env:JIRA_BROKER_MODE = 'true'
.\.venv\Scripts\python.exe -m scripts.auth_broker.cli start
.\.venv\Scripts\python.exe -m scripts.auth_broker.cli stop
```

`configure-windows` creates a non-secret configuration containing the enrolled Jira host and the current Windows account. It does not overwrite an existing configuration. With a custom profile, set `AISRE_AUTH_BROKER_PROFILE` first and point `AISRE_AUTH_BROKER_CONFIG` to that profile's `broker.json`. These environment settings apply only to the current process and its children; the Jira agent must receive them in its execution environment.

Linux same-user mode:

```bash
python -m scripts.auth_broker.cli start
python -m scripts.auth_broker.cli status
python -m scripts.auth_broker.cli stop
```

`start` waits for broker readiness and does not install a persistent service. On Linux, it writes a PID file under `AISRE_AUTH_BROKER_PROFILE`; `stop` terminates the recorded broker and removes its socket. On Windows, `stop` sends a request to the configured same-user pipe. Foreground mode remains available with `python -m scripts.auth_broker.cli run` and stops with Ctrl+C.

Python scripts or agent-session wrappers can opt into matching lifecycle with:

```python
from auth_broker.broker_client import BrokerSession

with BrokerSession():
    # Invoke broker-backed integration operations here.
    pass
```

The context starts the broker when the configured transport is unavailable and stops it on session exit only if it started it. It does not provide lifecycle hooks for VS Code agents or external agent frameworks; those frameworks must call `BrokerSession` or `start`/`stop` at their own credentialed workflow boundaries.

## Status and auth checks

```bash
python -m scripts.auth_broker.cli status
python -m scripts.auth_broker.cli rotate
python -m scripts.auth_broker.cli delete
python -m scripts.auth_broker.cli disable
```

Provider auth checks are available only through the `/v1/execute` operation allowlist: `servicenow.auth_check`, `newrelic.auth_check`, `jira.auth_check`, and `confluence.auth_check`.

## Operations

Read operations:

- `servicenow.incident_lookup` by 32-character `sys_id`
- `newrelic.predefined_read` for one allowlisted account ID
- `jira.auth_check`
- `jira.project_list`
- `jira.dashboard_list`
- `jira.issue_search`
- `jira.issue_lookup` by `PROJECT-123`
- `jira.project_issue_types`
- `jira.team_resolve`
- `jira.field_catalog`
- `jira.create_meta`
- `confluence.page_lookup` by numeric page ID

Write operations:

- `jira.issue_create`
- `jira.issue_update`
- `jira.issue_attachment` (base64 content, maximum 1 MiB)
- `jira.add_comment` by issue key and bounded comment body
- `jira.issue_link`

Same-user mode is the default and executes allowlisted write operations directly, without an additional approval token. In isolated mode, every write requires a single-use, short-lived approval bound to operation, canonical payload digest, caller, target, and expiry; independent approval principals must be configured and the approver cannot equal the requester. Same-user mode provides no production-grade approval separation because unrestricted shell access can act under the same identity.

## Opt-in migration

On Linux, set `JIRA_BROKER_MODE=true`, `AISRE_AUTH_BROKER_SOCKET`, and `AISRE_AUTH_BROKER_PRINCIPAL` to move the supported Jira helper call path to the broker. On Windows, set `JIRA_BROKER_MODE=true`, `AISRE_AUTH_BROKER_CONFIG`, and `AISRE_AUTH_BROKER_PIPE`; `JiraClient.from_env().get_issue()` uses the broker and returns only summary, status, and updated fields. Other Jira skill-client operations fail closed in Windows broker mode. Broker unavailable or broker reject behavior raises and does not fall back to `JIRA_*` credentials.

Direct integration behavior remains unchanged while broker mode is disabled.

## Unsupported modes

- OAuth ServiceNow credentials are enrolled/used only through supported repository clients; the initial broker adapter does not fabricate OAuth support.
- Playwright browser-session ServiceNow authentication is not accepted by the broker adapter.
- Jira JQL is accepted only through the typed `jira.issue_search` operation and is bounded to 4000 characters. Arbitrary NRQL, paths, URLs, CQL, and upstream raw response bodies are not exposed.
- Windows and macOS isolated mode and independent write approval remain disabled until separately verified. Windows same-user mode has not undergone independent security review.

## Troubleshooting

- `Secure keyring backend is unavailable`: Linux Secret Service is not running or unlocked. Open the desktop keyring or use an authenticated session manager. Do not set a plaintext fallback.
- `Credential directory permissions are too open`: restore owner-only `700` on the profile directory and `600` on files.
- `Broker pipe is unavailable`: verify the Windows pipe name and broker configuration, and ensure the broker runs under the same Windows user.
- `Platform request rejected (HTTP 401)`: Jira rejected the enrolled credentials; re-enroll valid Jira credentials interactively and retry the authentication check.
- `macOS isolated mode is unsupported`: use same-user mode only with an accepted deployment-owner risk, or add a verified peer-identity transport.
- `Broker is not ready`: verify credentials, keyring, storage permissions, and configuration outside the repository.
