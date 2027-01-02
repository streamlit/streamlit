---
author: lukasmasuch
created: 2026-12-18
---

# Configurable login lifetime for `st.login`

## Summary

Add a `cookie_ttl` setting to the `[auth]` section of `secrets.toml` that controls how
long a user stays logged in after `st.login()`. It replaces the fixed 30-day lifetime of
the identity cookie. Streamlit enforces it on the server, including in sessions that are
already open.

## Problem

[#10161](https://github.com/streamlit/streamlit/issues/10161) (18 👍) asks to configure
the 30-day lifetime of the login cookie. It names two use cases:

1. **Low-security apps** (internal dashboards, demos) want users to stay logged in longer,
   or never be asked again.
2. **High-security apps** want users to log in more often, for example once a day.

**Current behavior:**

- At login, Streamlit sets the identity cookie (`_streamlit_user`) and the token cookie
  (`_streamlit_user_tokens`) with a fixed 30-day `Max-Age`. The lifetime counts from login
  and activity doesn't extend it.
- The server accepts cookie signatures up to 31 days old. The extra day is a grace period
  carried over from Tornado's 31-day default. It isn't needed: browsers already drop the
  cookie at 30 days.
- `st.user` reads the cookie only when a session connects or reconnects. A tab that stays
  connected keeps the user logged in after the cookie has expired.

**Workarounds:** There is no way to stay logged in for longer than 30 days. To make the
login shorter, the `st.user` docs tell developers to check the ID token's claims
themselves:

```python
import time

import streamlit as st

if st.user.is_logged_in and time.time() - st.user.iat > 24 * 60 * 60:
    st.logout()
```

Every page has to repeat this check, and `st.logout()` also ends the session at the
identity provider when the provider supports it, which the app may not want.
[#16888](https://github.com/streamlit/streamlit/issues/16888) (device-bound sessions)
lists this check as one of only two app-level mitigations for stolen cookies.

## Proposal

### Configuration

```toml
[auth]
redirect_uri = "https://example.com/oauth2callback"
cookie_secret = "xxx"
cookie_ttl = "1d"
```

`cookie_ttl : str`: how long a login lasts, counted from the moment the user logs in.
If it isn't set (default), logins last 30 days, as they do today.

- **Accepted values:** a duration string in the same format as `ttl` in `st.cache_data`,
  such as `"30d"`, `"12h"`, `"90m"`, or `"1h30m"`. A string that is only a number, such
  as `"30"`, raises (see [Values](#values)). `m` means minutes; month and year units
  raise.
- **Range:** from `"1s"` to `"400d"`, in whole seconds.
- **Shared setting:** like `redirect_uri` and `cookie_secret`, it's read from `[auth]` and
  applies to every provider. It works the same in `secrets.toml` and in
  `st.App(secrets=...)`.

Apps need no code changes. The usual login pattern picks up the configured lifetime:

```python
import streamlit as st

if not st.user.is_logged_in:
    st.button("Log in", on_click=st.login)
    st.stop()

st.write(f"Hello, {st.user.name}!")
```

### Naming

**Option 1: `cookie_ttl`** ✅ PREFERRED

- Pros: Sits next to `cookie_secret` and names what the docs already describe ("the
  identity cookie will expire after 30 days"). Reuses `ttl` from `st.cache_data`,
  `st.cache_resource`, and `st.connection`, where it also means "how long until
  something created now expires" ($7, $10). The issue suggests this name.
- Cons: Names the mechanism, not the outcome ($8). This is acceptable because the people
  editing `[auth]` already set `cookie_secret`, and cookie expiry is the standard term for
  this concept, which is the exception $8 allows.

**Option 2: `cookie_max_age`**

- Pros: Mirrors the HTTP `Max-Age` cookie attribute.
- Cons: OIDC has its own `max_age` authorization parameter, which developers set in
  `client_kwargs` to force users to re-enter their credentials. Two `max_age` settings in
  the same section with different meanings and units invite mistakes.

**Option 3: `login_ttl` or `login_expiration`**

- Pros: Names the outcome.
- Cons: Easy to confuse with the login round trip itself, which Streamlit already limits
  to a few minutes, and with the identity provider's own session, which this setting
  doesn't end. $8 says a name must not promise more than the feature delivers.

### Values

- **Units are required.** `cookie_ttl = 30` raises. This deliberately departs from the
  $45 duration grammar, which accepts a bare number as seconds, and follows its rule to
  require a unit where readers would misread a bare number. In a secrets file, next to
  docs that say "30 days", a bare `30` reads as days. A unitless string is worse: `"30"`
  parses as 30 nanoseconds in the `ttl` string format, so it raises too. Following $4,
  numbers can be accepted as seconds later if users ask for it.
- **No "never".** Browsers cap cookie lifetimes: Chrome has limited them to 400 days
  since 2022, as RFC 6265bis recommends, and Safari can drop cookies sooner. A value above
  `"400d"` raises and names `"400d"` as the longest supported lifetime, instead of
  promising something the browser won't keep ($43).
- **Durations under `"1s"` raise**, including zero and negative ones, and so do
  fractions of a second such as `"1.5s"`, because cookie lifetimes count whole seconds.

### Behavior

**What the lifetime controls:**

1. **Browser:** Both auth cookies get a `Max-Age` equal to `cookie_ttl` at login. Activity
   doesn't extend the lifetime, as today.
2. **Server:** Streamlit rejects auth cookies that were signed longer ago than
   `cookie_ttl`. A copied cookie, or one kept by a browser that ignores `Max-Age`, stops
   working at the same time ($48). There is no extra grace day.
3. **Open sessions:** Once `cookie_ttl` has passed since login, the session ends before
   its next script run or data request, even while the tab stays connected. The page
   reloads into a new, logged-out session.

Point 3 changes today's behavior. The options:

**Option A: Also enforce the lifetime in open sessions** ✅ PREFERRED

- Pros: The setting means what it says: no script run sees a login older than
  `cookie_ttl`. Short lifetimes such as `"1h"` also work for users who keep a tab open
  all day, so apps no longer need the manual `iat` check. The cost is one timestamp
  comparison per run.
- Cons: A user can be logged out between two interactions and loses their session state,
  as with logging out today. Any absolute timeout has this cost.

**Option B: Enforce the lifetime only when a session connects**

- Pros: Matches today's behavior exactly.
- Cons: A connected tab keeps the user logged in indefinitely, so short lifetimes mostly
  don't apply to active users, and high-security apps still need the manual check.

Details for Option A:

- Streamlit checks the lifetime before each script run, including fragment runs and runs
  started by `st.rerun()`, and before serving requests that the session handles without a
  run, such as rows of a lazily loaded `st.dataframe` or a file that `st.download_button`
  generates on click. A run that started before the lifetime ended finishes with the
  user still logged in, so `st.user` never changes partway through a run ($33).
- When the lifetime has passed, Streamlit ends the session like `st.logout()`, without
  contacting the identity provider:
  - It skips the run or request, including the interaction's callbacks. Later requests
    find the same expired login, so nothing runs in the session again.
  - It marks the session so a reconnect can't resume it.
  - It reloads the page the user was on or navigating to. The new session reads the
    browser's current cookie, so it's logged out unless the user has logged in again in
    another tab. Session state, fragments, session-scoped caches, and widget values all
    start fresh, so nothing set up during the login outlives it ($48).
- Skipping the interaction's callback deliberately departs from $23 (never skip a user's
  callback silently): running it would act on behalf of a login that has already
  expired. The reload makes the skip visible, and the docs state it next to `cookie_ttl`.
- Streamlit doesn't watch the clock between runs. The reload happens on the session's next
  run or request, whether that comes from an interaction, `st.rerun()`, or `run_every`.
  Until then, the page keeps what it already received, including media files such as
  images and precomputed `st.download_button` data, which the browser fetches by URL
  without a check. An app that should hide content soon after the lifetime ends can add
  `st.set_page_config(run_every=...)`.
- "Logged out" means the same as having no cookie: `st.user.is_logged_in` is `False`, the
  identity claims are gone, and `st.user.tokens` is empty. The provider's session is not
  ended.

**Changing the setting:**

- Streamlit reads `cookie_ttl` each time it sets a cookie or checks a login, so edits to
  `secrets.toml` apply without a restart.
- Lowering the value applies to existing logins, including open sessions, from their next
  connection, run, or request, because Streamlit measures each login against the current
  value.
- Raising the value extends existing logins on the server and in open sessions for the
  same reason, but browsers still drop existing cookies at the `Max-Age` they received.
  Streamlit doesn't store each login's original deadline, because an operator who raises
  the lifetime means to loosen it.
- Rotating `cookie_secret` ends each login the next time one of its tabs connects or
  reconnects, as today. Tabs that stay connected keep their user until `cookie_ttl`
  passes.

**Identity provider sessions:** `cookie_ttl` limits how long Streamlit trusts a login. It
doesn't limit the provider's own session. When a login expires and the user calls
`st.login()` again, a provider with an active session may sign them in without asking for
credentials. With Streamlit's default `prompt="select_account"`, the user only picks their
account. To require credentials again, configure the provider's session policy, or set
`prompt = "login"` or `max_age` in `client_kwargs` where the provider supports them.
Streamlit also can't end the provider session after a login has expired: a "Log out"
click in an open tab only reloads the page, so on a shared device the provider session
stays active. This is the most likely surprise in the high-security use case, so the docs
must state it next to `cookie_ttl`.

**Failures:**

- `st.login()` raises `StreamlitAuthError` for an invalid value, such as a missing unit, an
  unparseable string, a fraction of a second, or a value under `"1s"` or above `"400d"`.
  The message names `cookie_ttl`, the problem, and an example such as `"1d"`. This
  matches how `st.login()` already reports a missing `redirect_uri`. The value doesn't
  depend on data or user input, so the developer sees the error the first time they log
  in ($23).
- `st.login()` also raises when `cookie_ttl` is set in any provider section such as
  `[auth.google]`, including one the call doesn't use, and points to `[auth]`. Otherwise
  the setting would be silently ignored and a short lifetime would quietly become 30 days
  ($23).
- The server runs these checks each time it reads `cookie_ttl` and fails closed. When a
  secrets edit after login makes the value invalid, or leaves `[auth]` unreadable because
  `secrets.toml` no longer parses, it logs an error and treats existing logins as expired.
  It never falls back to 30 days, because a mistyped short lifetime would silently turn
  into a long one ($23, $44). An invalid value then shows its error at the next
  `st.login()`. With an unparseable `secrets.toml`, `st.user` and `st.login()` fail as
  they do today.

**Data exposure:** No new user data reaches the browser, `st.user`, or the logs. The login
time comes from the signature timestamp that each auth cookie already carries.

**Cost:** Apps without `[auth]` pay nothing. For apps with auth, Streamlit parses the value
once per change and compares a timestamp before each run or data request ($52).

**Compatibility:**

- When `cookie_ttl` isn't set, existing apps change in two small ways, both worth a
  release note: the server accepts cookies for 30 days instead of 31 days, and a session
  that stays connected for more than 30 days reloads logged out on its next run.
- Cookies issued before the upgrade are measured from their signing time, so a shorter
  `cookie_ttl` applies to them too.
- Sessions that don't come from an `st.login()` cookie are unaffected. This includes
  AppTest, agent API sessions, and identities from `server.trustedUserHeaders`.
- The cookie names don't change, so the Community Cloud proxy's cookie allowlist keeps
  working.

### Examples

**End logins after 10 hours and require credentials at each login** (default provider,
Microsoft Entra ID):

```toml
[auth]
redirect_uri = "https://example.com/oauth2callback"
cookie_secret = "xxx"
cookie_ttl = "10h"
client_id = "xxx"
client_secret = "xxx"
server_metadata_url = "https://login.microsoftonline.com/{tenant}/v2.0/.well-known/openid-configuration"
client_kwargs = { prompt = "login" }
```

**Keep users of an internal tool logged in as long as browsers allow** (named provider):

```toml
[auth]
redirect_uri = "https://example.com/oauth2callback"
cookie_secret = "xxx"
cookie_ttl = "400d"

[auth.google]
client_id = "xxx"
client_secret = "xxx"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
```

### Implementation notes

- The setting is read and validated in `auth_util.py`: `validate_auth_credentials` checks
  it, and a helper that applies the same checks returns the lifetime in seconds with the
  30-day default. String parsing reuses `time_util.time_to_seconds` and rejects strings
  that are only a number. The helper also rejects month and year units (`M`, `Y`, `y`)
  itself, because pandas 1.x parses `"6M"` as six minutes. An unparseable `secrets.toml`
  yields an `[auth]` section without `cookie_secret`, so the helper treats that as invalid
  rather than unset.
- `starlette_auth_routes.py` uses the lifetime for `Max-Age` and for the cookie-size
  estimate in `_get_auth_cookie_attribute_size`. `decode_signed_value` checks signatures
  against the lifetime instead of `AUTH_COOKIE_MAX_AGE_SECONDS` plus one day.
- The websocket handler reads the login time from the identity cookie's signature
  timestamp (itsdangerous `return_timestamp=True`) and stores it with the session's user
  info. It doesn't add it to the claims that `st.user` exposes.
- `ScriptRunner` checks the login time at the start of each iteration of `_run_script`,
  before it sends `SCRIPT_STARTED`, which clears queued messages. `AppSession` checks it
  before dispatching a backend operation request. Once the lifetime has passed, they skip
  the work, mark the session with `Runtime.mark_session_nonresumable` (the mark
  `st.logout()` sets), and enqueue the existing `auth_redirect` message. The server
  builds its URL from `server.baseUrlPath`, the target page, and the query string,
  instead of reusing a URL the client sent. Unlike `st.logout()`, it doesn't point to
  `/auth/logout`, so the cookies stay and the provider isn't contacted.
- The session's user-info dict isn't cleared, so a run that `runner.fastReruns` is still
  stopping keeps its `st.user`, and the stored login time keeps failing the check until
  the browser reloads. The reload opens an ordinary new session, so the feature needs no
  proto or frontend change and no reset logic.

## Out of Scope (Future Work)

- **Idle timeout (sliding expiry).** Websocket messages can't set cookies, so extending a
  login on activity would need a separate cookie-refresh request. Device-bound sessions
  ([#16888](https://github.com/streamlit/streamlit/issues/16888)) would introduce
  short-lived refreshing cookies and could carry this later.
- **Log out when the browser closes** (a session cookie with no `Max-Age`). This could
  become a separate setting later. Browsers that restore sessions keep such cookies
  anyway, which limits its value.
- **Lifetime from the provider's ID token `exp`**, as suggested in a
  [#10161 comment](https://github.com/streamlit/streamlit/issues/10161#issuecomment-2790383189).
  Google and Microsoft issue ID tokens that expire after about an hour, and the token is
  meant for the initial sign-in, not as a session length. Following it would log most
  users out every hour. Apps can already read `st.user.exp`. This could become an explicit
  opt-in value if users ask for it.
- **Different lifetimes per provider.**
- **A "login expired" state.** The reload starts a new session, so an app can't tell an
  expired login from a user who never logged in, for example to show "Your login
  expired".
- **Access token refresh.** This remains a non-goal, as in
  [Expose ID and access tokens](../2025-11-19-auth-oidc-tokens/product-spec.md).

## Checklist

| Item                         | ✅ or comment                                                                                         |
|------------------------------|-------------------------------------------------------------------------------------------------------|
| Works on SiS, Cloud, etc?    | Cloud and self-hosted: yes. SiS and embedded apps don't support `st.login`.                           |
| No breaking API changes      | Additive. Unset keeps 30 days. Two small behavior changes are listed under Compatibility.             |
| No new dependencies          | ✅ Reuses the `ttl` parser and itsdangerous.                                                           |
| Metrics collected            | When `st.login()` runs: whether `cookie_ttl` is set and whether it's shorter or longer than 30 days. The value itself is never recorded. |
| Any security/legal impact?   | Short lifetimes are enforced on the server and in open sessions. Lifetimes up to 400 days give a stolen cookie more time, so the docs must say so. |
| Any docs changes needed?     | `st.login` (shared settings, 30-day note), `st.logout` (open sessions can expire), `st.user` (`iat`/`exp` note), the authentication guide (provider sessions, `prompt="login"`), and the shared `[auth]` keys in the bundled `developing-with-streamlit` skill's authentication reference. |
