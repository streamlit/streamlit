---
author: kmcgrady
created: 2026-05-18
---

# Configurable OIDC logout parameters

## Summary

Add a `logout_params` option to the `[auth]` section of `secrets.toml`, or to a provider's
section, that lets developers override the query parameters sent during OIDC RP-Initiated
Logout. This fixes providers that diverge from the spec (AWS Cognito) or need extra
parameters Streamlit doesn't send (MS Entra).

## Problem

`st.logout()` hardcodes `post_logout_redirect_uri` and `id_token_hint` per the
[OIDC RP-Initiated Logout spec](https://openid.net/specs/openid-connect-rpinitiated-1_0.html).
Several major providers need something else:

| Provider   | Issue                                                        | GitHub Issue |
|------------|--------------------------------------------------------------|--------------|
| AWS Cognito | Expects `logout_uri` instead of `post_logout_redirect_uri`, and errors without it | [#14601](https://github.com/streamlit/streamlit/issues/14601) |
| MS Entra   | Shows an account picker on logout unless the request includes a `logout_hint` | [#14290](https://github.com/streamlit/streamlit/issues/14290) |

Both break or degrade the logout UX with no workaround available to users today.

**Current behavior in `build_logout_url()`:** constructs a URL with fixed param names
`post_logout_redirect_uri`, `client_id`, and optionally `id_token_hint`. No configuration
surface exists to change these.

## Proposal

### Configuration

A single `logout_params` key holds a table of query parameters to apply on top of the ones
Streamlit builds by default:

```toml
[auth]
logout_params = { logout_hint = "{login_hint}" }
```

`logout_params` is a table of query parameter names to text values (see Validation and
failures). Its default is `{}`, which produces today's behavior exactly. A single flat
option (rather than a dedicated `[auth.logout]` section with named keys) keeps the config
surface minimal and is more generic: renaming, suppressing, and adding params all go
through one mechanism. Provider names can't contain underscores, so `logout_params` never
collides with a provider section.

**Placement.** The parameters describe a provider's quirks, so `logout_params` can also go
in a provider's own section:

- With a single provider configured directly under `[auth]`, `[auth].logout_params` is that
  provider's table.
- With named providers (`[auth.<provider>]`), a provider's own `logout_params` applies to
  that provider. A provider without one falls back to `[auth].logout_params`.
- The provider's table replaces the `[auth]` table entirely. The two tables are not merged.

### Semantics

Streamlit builds a default param set: `client_id`, `post_logout_redirect_uri`, and (when an
ID token is available) `id_token_hint`. `logout_params` is **merged on top** of that set:

- **Add or override:** a key with a non-empty value sets that query param. Values support
  `{field}` template substitution (see below).
- **Remove:** a key mapped to an empty string (`""`) drops that param from the URL. This is
  how a standard param like `id_token_hint` is suppressed.
- **Untouched:** params not named in `logout_params` keep their default values.

Param order is not significant; resolved values are URL-encoded.

### Template substitution

Values support `{field}` placeholders resolved from a single namespace containing:

- The standard values Streamlit computes: `{post_logout_redirect_uri}`, `{client_id}`,
  `{id_token_hint}`. These take precedence over user claims with the same name.
- The claims the identity provider returned when the current user signed in, as saved in
  the login cookie (e.g. `{email}`, `{name}`, `{sub}`, `{login_hint}`). Values that
  `server.trustedUserHeaders` sets on `st.user` aren't used.

Rules:

- A placeholder is a plain name: ASCII letters, digits, and underscores, not starting with
  a digit. Streamlit never evaluates values as Python format strings, so format specs,
  attribute access, and indexing aren't supported. Any other text, including braces that
  don't form a placeholder, is sent as-is. There's no escape syntax: in `{{email}}`, the
  inner `{email}` is still substituted.
- A value can mix text and placeholders (`"user-{sub}"`).
- String and number claims are inserted as text, and booleans as `true` or `false`. A claim
  that is absent, empty, a list, or a dictionary counts as missing.
- If any referenced field is missing, Streamlit **skips that entry** and logs a warning
  naming the param and the field. A default param with the same name keeps its value, and
  no empty value is sent to the provider.

### Validation and failures

- `logout_params` must be a table, and each value must be a string, number, or boolean.
  Numbers and booleans are sent as text (`true`/`false` for booleans). Arrays, nested
  tables, and TOML dates and times are invalid values.
- `st.login()` validates the table that applies to the chosen provider, along with the
  other auth settings, and raises a `StreamlitAuthError` that names `logout_params` and
  explains the expected shape. A misconfiguration therefore surfaces the first time anyone
  logs in, not at logout ($23).
- If the table is invalid at logout anyway (for example, after secrets changed),
  `st.logout()` logs an error, clears the session, and redirects to the app without
  visiting the provider. This is the same fallback used today when the provider has no
  `end_session_endpoint`.

### Behavior

`build_logout_url()` receives the applicable `logout_params`, resolves templates, and
applies the merge rules above to the default param set. No change to the `st.logout()` API
signature. Fully backward-compatible: when the `logout_params` table that applies to a
provider is absent or empty, logout behaves exactly as it does today.

### Examples

**AWS Cognito.** Cognito's `/logout` endpoint redirects to `logout_uri` after sign-out and
requires it (or a `redirect_uri` that sends the user back to the sign-in page). Rename is
expressed as add-new-key + remove-old-key:

```toml
[auth]
logout_params = { logout_uri = "{post_logout_redirect_uri}", post_logout_redirect_uri = "", id_token_hint = "" }
```

The app's `redirect_uri` (the `/oauth2callback` URL) must be listed under **Allowed
sign-out URLs** in the Cognito app client. Cognito ignores the other params once
`logout_uri` and `client_id` are present. Removing `post_logout_redirect_uri` and
`id_token_hint` keeps the URL clean and the ID token out of it.

**MS Entra** (skip the account picker):

```toml
[auth]
logout_params = { logout_hint = "{login_hint}" }
```

Microsoft's [sign-out docs](https://learn.microsoft.com/en-us/entra/identity-platform/v2-protocols-oidc#send-a-sign-out-request)
say to send the value of the `login_hint` optional claim as `logout_hint`, and not to use a
UPN or email. The claim must be enabled on the ID token in the app registration (**Token
configuration** > **Add optional claim** > **ID** > `login_hint`). Without it, the field is
missing, so Streamlit skips `logout_hint` with a warning and Entra shows the account picker
as before.

**Multiple providers.** Each provider gets its own table:

```toml
[auth]
redirect_uri = "https://example.com/oauth2callback"
cookie_secret = "..."

[auth.microsoft]
client_id = "..."
client_secret = "..."
server_metadata_url = "https://login.microsoftonline.com/<tenant>/v2.0/.well-known/openid-configuration"
logout_params = { logout_hint = "{login_hint}" }

[auth.cognito]
client_id = "..."
client_secret = "..."
server_metadata_url = "https://cognito-idp.<region>.amazonaws.com/<pool-id>/.well-known/openid-configuration"
logout_params = { logout_uri = "{post_logout_redirect_uri}", post_logout_redirect_uri = "", id_token_hint = "" }
```

**Custom provider** (non-standard param names + a static param):

```toml
[auth]
logout_params = { returnTo = "{post_logout_redirect_uri}", post_logout_redirect_uri = "", id_token_hint = "", federated = "true" }
```

### What's OIDC spec vs our addition

| Parameter | OIDC RP-Initiated Logout Spec | Our addition |
|-----------|-------------------------------|--------------|
| `post_logout_redirect_uri` | Defined in spec (Section 2) | Can be renamed (add new key + remove this one) or removed |
| `id_token_hint` | Defined in spec (Section 2) | Can be renamed or suppressed (`""`) |
| `client_id` | Defined in spec (Section 2) | Included by default; can be overridden or removed like any other param |
| `logout_hint` | Defined in spec (Section 2), not sent by default | Can be added with a template such as `"{login_hint}"` |
| arbitrary params | N/A | Any extra key in `logout_params` is appended to the URL |

The OIDC spec defines the standard parameter names. Our configuration exists to send the
optional ones Streamlit doesn't fill in and to accommodate providers that don't follow the
spec.

## Out of Scope (Future Work)

- **`end_session_endpoint` override:** Some providers don't advertise this in their
  metadata. Could be added as a sibling key later.
- **Disable the logout redirect entirely:** Restoring the pre-1.53 "clear the cookie
  only" behavior (requested in [#14290](https://github.com/streamlit/streamlit/issues/14290))
  is a separate, complementary change tracked on its own.
- **Logout callback/hook:** Server-side post-logout actions.

## Checklist

| Item                         | Status                                                    |
|------------------------------|-----------------------------------------------------------|
| Works on SiS, Cloud, etc?    | N/A on SiS (auth disabled). Works on Cloud and self-hosted. |
| No breaking API changes      | Additive config only; absent config = current behavior    |
| No new dependencies          | None                                                      |
| Metrics collected            | Could track `logout_params` presence in secrets            |
| Any security/legal impact?   | Low. Values go to the provider's own `end_session_endpoint`, which isn't configurable, in the browser's redirect URL, so they can appear in browser history and logs. The docs say not to put secrets in them. Placeholders are never evaluated as format strings, values are URL-encoded, and substituted claims come from the same provider. |
| Any docs changes needed?     | Auth docs: document `logout_params` for non-standard providers |
