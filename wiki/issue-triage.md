# Issue triage

How the team triages GitHub issues: what each label means, what to do with a new issue, and how to pick a priority. The engineer on the Interrupt rotation works through the open items on the [Interrupt rotation dashboard](https://issues.streamlit.app/interrupt_rotation). The [AI issue triage workflow](../.github/workflows/ai-issue-triage.yml) follows this document too (see [AI triage](#ai-triage)).

## Labels

Run `gh label list -L 300` for the full list with descriptions. Only use labels that exist.

### Type

Every issue has exactly one main type label.

| Label | Use for |
|-------|---------|
| `type:bug` | Something isn't working as expected |
| `type:enhancement` | Feature requests and enhancements |
| `type:docs` | Changes to the docs or docstrings |
| `type:question` | Usage questions that belong in the [forum](https://discuss.streamlit.io/) |
| `type:no-streamlit-issue` | Not a valid issue, such as a debugging question or a problem outside Streamlit |

Add `type:regression` alongside `type:bug` when a confirmed bug worked as expected in an earlier Streamlit version.

### Feature and area

Every issue needs at least one `feature:*` or `area:*` label. Use `feature:*` for a specific command or feature, such as `feature:st.dataframe` or `feature:multipage-apps`, and `area:*` for cross-cutting topics, such as `area:layout`, `area:performance`, or `area:security`. Add several when an issue spans more than one.

### Status

| Label | Meaning |
|-------|---------|
| `status:needs-triage` | Not triaged yet. The bug report and docs templates add it to new issues. |
| `status:confirmed` | A reproduction or code analysis confirmed the bug |
| `status:cannot-reproduce` | The team couldn't reproduce the bug with the information given |
| `status:awaiting-user-response` | Waiting for the reporter to answer a question |
| `status:awaiting-team-response` | Waiting for the team to answer |
| `status:intended-behavior` | The reported behavior is intended |
| `status:duplicate` | Duplicate of another issue |
| `status:unlikely` | Enhancement we will probably not build, but want feedback on |

The other `status:*` labels are for community PRs.

### Priority

Every confirmed bug gets exactly one priority label, from `priority:P0` (critical) to `priority:P4` (low). See [Priorities](#priorities) for how to choose one.

### Other labels

- `upstream`: The bug is in an upstream library, such as Base Web, Glide Data Grid, Vega-Lite, Plotly, or Arrow.
- `ai-review`: Adding it to an issue runs the [AI triage](#ai-triage). The workflow removes it again when it finishes.

## Triage process

Issues with `status:needs-triage` need triage. To triage an issue, try to reproduce it.

**If you can reproduce the issue:**

1. Add `status:confirmed` and remove `status:needs-triage`.
2. Add a priority label (see [Priorities](#priorities)).
   - For a P0 bug, start working on a fix or get the people who can act on it involved right away.
   - For a P1 or P2 bug, consider fixing it yourself. Fixing these is a core responsibility of the Interrupt rotation.
3. Add the matching `feature:*` or `area:*` labels.
4. If it's a regression, add `type:regression`.
5. If the bug is in an upstream library, add `upstream`.
6. Reply with a comment that thanks the reporter for filing the issue.

Optionally, add a repro app for confirmed bugs and link it from the issue. This is best effort. Either create `issues/gh-<issue-number>/app.py` in [streamlit/st-issues](https://github.com/streamlit/st-issues), or add `issues/<issue-number>/repro_app.py` (and optionally `repro_app_verify.py`) to the [agent wiki](https://github.com/streamlit/streamlit.wiki.git), as described in the [`sharing-pr-agent-artifacts`](../.claude/skills/sharing-pr-agent-artifacts/SKILL.md) skill.

**If you can't reproduce the issue, or the report doesn't have enough information to debug it:**

1. Add `status:cannot-reproduce` and `status:awaiting-user-response`, and remove `status:needs-triage`.
2. Reply with a comment that thanks the reporter and asks for the information needed to reproduce the issue. Say what you tried and what you saw.

**If it's not a bug but intended behavior:**

1. Add `status:intended-behavior` and remove `status:needs-triage`.
2. Reply with a comment that thanks the reporter and explains that the behavior is intended.
3. Close the issue, unless the report also asks for a change worth tracking. In that case, keep it open and change the type label, for example to `type:enhancement` or `type:docs`.

## Priorities

Each priority's SLA, the target time to fix the bug, starts when the issue is created.

| Priority | SLA |
|----------|-----|
| `priority:P0` | Fix within 1 day |
| `priority:P1` | Fix within 1 week |
| `priority:P2` | Fix within 2 weeks |
| `priority:P3` | None |
| `priority:P4` | None |

The Interrupt rotation dashboard lists P0–P2 bugs with their SLA status. Make sure these bugs are assigned and someone is working on them.

### P0

- A primary Streamlit user journey is effectively broken for nearly all users.
- A high-risk security or compliance issue, even if it isn't visible to users right away.

**Action:** Fix it as soon as possible and ship a hotfix.

### P1

- Streamlit blocks most users from doing something, and there is no workaround.
- A new or high-profile feature is visibly broken in a common scenario.
- Streamlit causes a major incident with an internal hosting partner (Community Cloud or Streamlit in Snowflake).
- A non-blocking but noticeable regression (more than 5% of users will notice) in a primary user journey or Streamlit behavior, including:
  - A performance regression
  - A visual or design issue
  - A behavior change that breaks backwards compatibility

**Action:** If found before a release, don't release. If found after a release, fix it within the SLA and assess a hotfix.

### P2

- Streamlit blocks many users from doing something, but there is a workaround.
- Something is visibly broken in an `experimental_` feature.
- Streamlit blocks many users from doing something with a key dependency.
- A less noticeable regression (visual, design, or performance) or confusing behavior.

**Action:** If it's a regression or has a straightforward, low-risk fix, try to fix it in the next release. Otherwise, assess case by case.

### P3 and P4

- Streamlit blocks users in specific situations, such as when using an outside dependency.
- Small stylistic changes.
- Very specific scenarios that are hard to reproduce.

The difference is whether the bug is worth fixing yet:

- **P3:** Worth fixing at some point, without urgency.
- **P4:** Not worth fixing until we get more signals or information, such as more affected users or a clearer use case.

Choosing between them is a judgment call. Upvotes and comments on the issue can help decide, and can even show enough visibility to move a bug to P2.

**Action:** Fix P3 bugs opportunistically, but core engineers shouldn't prioritize them. We may accept an outside contribution or fix one as a papercut. Leave P4 bugs until new signals come in.

## AI triage

Adding the `ai-review` label to an issue runs [`ai-issue-triage.yml`](../.github/workflows/ai-issue-triage.yml). An agent reads the issue, this document, and the source code, and the workflow posts the agent's analysis and related issues as a comment. It works for every issue type:

- **All issues** get `feature:*` or `area:*` labels. Issues without a type label, or still in triage, also get a type label.
- **Bug reports** also get a reproduction attempt. The agent writes a repro app (checking any code from the issue before it runs it) and runs it in a sandbox with the latest Streamlit release, as a separate user without access to the workflow's secrets. When the bug reproduces, it also tests `streamlit-nightly` to see whether `develop` already fixed it, and a version the reporter says worked, to check for a regression. When it doesn't, the agent tests the version the reporter uses, to find bugs that a later release already fixed or that only occur in `streamlit-nightly`. For bugs that need an environment the sandbox doesn't have, such as Windows, Firefox, or Safari, the agent analyzes the code instead.
- **Repro apps and notes** go to `issues/<issue-number>/` in the agent wiki, and the comment links them. The workflow never replaces existing files there, so the agent reruns an existing repro instead of writing a new one, and the comment links it too. Repro apps are named `repro_app.py` and `repro_app_verify.py`, which the [issue explorer](https://issues.streamlit.app/) runs when a viewer opts in. When a repro looks unsafe to run in that public app, for example because it reads secrets or makes network requests, the agent names it `triage_repro_app.py` instead, which the explorer doesn't run. After you review one, copy it to `repro_app.py` (and `repro_app_verify.py`).

For bug reports that still have `status:needs-triage`, the workflow applies one triage outcome:

- **Confirmed:** `status:confirmed` and one `priority:P*` label. It adds `type:regression` when there is evidence that the behavior worked in an earlier version, and `upstream` when the root cause is in an upstream library.
- **Cannot reproduce:** `status:cannot-reproduce` and `status:awaiting-user-response`. The comment says what the agent tried and asks the reporter for the missing information.
- **No outcome:** The agent leaves the triage to a maintainer, for example when the bug needs an environment the sandbox doesn't have and the code doesn't settle it, is already fixed on `develop` or in a release newer than the reporter's version, or is intended behavior, or when the issue reports a possible security vulnerability. `status:needs-triage` stays, and the comment explains what a maintainer should check. For a possible vulnerability, the agent doesn't try to reproduce it or share files, and the public comment leaves out exploit details and points the reporter to the [security policy](../SECURITY.md).

The workflow doesn't override a maintainer's triage:

- It only replaces a type label or applies a triage outcome while the issue has `status:needs-triage`. Otherwise, it only adds a type label to an issue that has none.
- Only a bug outcome removes `status:needs-triage`. An issue the agent reclassifies as another type keeps it, so a maintainer confirms the new type.
- It never closes issues.

To re-triage an issue, for example after the reporter answered, add `status:needs-triage` and `ai-review` again. A confirmed or cannot-reproduce outcome replaces the previous outcome's status, priority, `type:regression`, and `upstream` labels, and an issue the agent reclassifies as another type loses them. With no outcome, the previous labels stay, so remove any that no longer apply. Review the labels the workflow applied, especially a P0 or P1 priority, which starts a short SLA on the Interrupt rotation dashboard.
