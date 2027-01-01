# ServiceNow Authentication

Select the primary authentication mode with SERVICENOW_AUTH_MODE. If absent,
the default is basic, preserving existing configurations. There is no automatic
fallback between Basic and OAuth. Rejected credentials in either mode fall back
to an interactive browser login (see below). Assignment-group restrictions
remain unchanged.

## Browser Session (Playwright)

For agent-led interactive workflows, the ServiceNow agent and authentication
skill require the user's existing shared embedded page. Navigate and use visible
controls with the embedded browser page tools; use page-scoped Playwright only
when those tools are insufficient, such as when they cannot inspect an iframe.
Keep the same page and session open through all subtasks and verification.
Preserve existing scope and approval safeguards. The standalone implementation
described below launches and closes its own browser, including on automatic
fallback, and cannot meet that requirement. Do not use it for those workflows;
if the shared page or required page ID is unavailable, stop and report the
tooling limitation. Do not bypass authentication or a 403.

```dotenv
SERVICENOW_AUTH_MODE=playwright_session
SERVICENOW_HOST=https://<instance>.service-now.com
SERVICENOW_ASSIGNMENT_GROUPS=<approved-group-names>
```

Install with `python -m pip install -r requirements.txt`. The installed Google
Chrome is used, or Microsoft Edge if Chrome cannot start; set
`SERVICENOW_PLAYWRIGHT_CHANNEL=chrome|msedge` to force one. The browser starts
with a clean profile, not your everyday one. A visible window opens; complete
SSO/MFA within 180 seconds. Requests then reuse that session with its
`X-UserToken`. By default cookies and token stay in memory only, so every new
process needs a new login.

Check a login with one read-only request:

```powershell
python scripts\servicenow\playwright_session_auth.py --host https://<instance>.service-now.com
```

### Saved session (opt-in, Windows only)

```dotenv
SERVICENOW_PLAYWRIGHT_SESSION_CACHE=true
SERVICENOW_PLAYWRIGHT_SESSION_MAX_AGE_HOURS=8
```

One SSO/MFA login is then reused by later processes, with no browser window,
until ServiceNow rejects the session or the maximum age passes. The age counts
from the interactive login; reuse does not extend it. ServiceNow and SSO
timeouts still apply and can end the session much sooner.

- Location: `%LOCALAPPDATA%\ai.SRE\servicenow\<host>.session`.
- Content: cookies for the exact ServiceNow host, the session token, host and
  login time. Identity-provider cookies are not saved.
- Encryption: Windows DPAPI, current user. If it is unavailable the session
  stays in memory; nothing is written unencrypted.
- A saved session is checked with one read-only request before use. Expired,
  rejected, corrupt or other-host files are deleted and a new login starts.
  Network and server errors keep the file.
- A write rejected on a saved session is not replayed.
- Never read or written when `CI` is set.

```powershell
python scripts\servicenow\playwright_session_auth.py --status
python scripts\servicenow\playwright_session_auth.py --logout
```

Both take the host from `SERVICENOW_HOST` or `--host`. `--status` sends a
read-only request, which may count as activity for the inactivity timeout.
`--logout` deletes the local file only; **it does not end the server session.**

**Security trade-off:** the file is a sign-in credential on disk that can read
and write ServiceNow as you. DPAPI protects it from other Windows users and from
copying to another machine, but **any program running as you can decrypt it.**
An expired file is removed only at its next use or by `--logout`, and turning
the setting off does not delete it. Confirm that your security policy permits
saved session cookies before enabling this.

### Fallback from Basic or OAuth

Enabled by default; set `SERVICENOW_PLAYWRIGHT_FALLBACK=false` to disable it.

- Triggers: HTTP 401 from the API, or HTTP 400/401 from the OAuth token endpoint.
- Does not trigger on 403, server or network errors, missing configuration, or
  when the `CI` variable is set.
- The rejected request is sent once through the browser session, including
  writes. Later requests in the same process stay on that session.
- **Identity changes:** actions run and are audited as the person who signs in,
  with that person's roles, not as the configured service account.
- Unattended runs outside CI wait up to 180 seconds before failing. Disable the
  fallback for scheduled jobs.
- A failed login is not retried. An expired session is not replayed.

Obtain security approval for browser-session API access and verify it with a
read-only lookup on a non-production instance before relying on it.

## Basic Authentication

```dotenv
SERVICENOW_AUTH_MODE=basic
SERVICENOW_HOST=https://<instance>.service-now.com
SERVICENOW_USERNAME=<existing-user>
SERVICENOW_PASSWORD="<existing-password>"
SERVICENOW_ASSIGNMENT_GROUPS=<approved-group-names>
```

## OAuth Service Account

```dotenv
SERVICENOW_AUTH_MODE=oauth_client_credentials
SERVICENOW_HOST=https://<instance>.service-now.com
SERVICENOW_CLIENT_ID=<application-client-id>
SERVICENOW_CLIENT_SECRET="<application-client-secret>"
SERVICENOW_OAUTH_CLIENT_AUTH_METHOD=client_secret_post
SERVICENOW_ASSIGNMENT_GROUPS=<approved-group-names>
```

Optional variables:
- SERVICENOW_TOKEN_URL: defaults to the instance URL plus /oauth_token.do.
  HTTPS on the same origin is required; redirects are not followed.
- SERVICENOW_OAUTH_SCOPE: omit unless administrators specify a scope value.
- SERVICENOW_USERNAME: optional identity for workflows that default caller or
  assignee to this value. It does not select or prove the OAuth execution user.
- SERVICENOW_OAUTH_CLIENT_AUTH_METHOD: client_secret_post (default) sends the
  application credentials in the form body; client_secret_basic sends them
  through HTTP Basic client authentication at the token endpoint only.

The platform must map the application to the intended service account and grant
the required roles, ACLs, and API access. No service account password is required
or sent in OAuth mode, even if an old password remains configured.
Tokens are kept in memory, reused, and reacquired before expiry. No refresh token
is required. Apart from the 401 browser fallback above, API failures do not
replay writes or switch modes.
Never print, commit, or include secrets/tokens in artifacts. Retain TLS validation.

## Testing and Switching

Run mocked tests before live testing:
`python -m unittest discover -s tests -p 'test_servicenow_[ce]*.py'`

After an approved administrator handoff, populate the selected mode in .env and
start a fresh script process. Existing terminal variables can override .env;
use the repository's SERVICENOW_OVERRIDE_ENV option when appropriate.
First test a read-only lookup of an approved incident in an allowed assignment
group and verify the effective service account through platform audit evidence.
Live writes require separate authorization. Switch back by setting the mode to
basic with valid Basic credentials and restarting the script process.
