# GitHub Engine — Architecture (Sprint 19)

## Overview

The GitHub Engine gives Lish OS the ability to interact with GitHub
repositories: push branches, create and update pull requests, assign
reviewers, and apply labels — all without merging, approving, or
bypassing branch protection.

It is built as a clean layer on top of the Sprint 18 Git Engine.
Local Git operations (branch creation, commits, diffs) remain in
`app/git_engine/`.  Only GitHub API calls live here.

---

## Module Structure

```
app/github_engine/
├── __init__.py             Public API exports
├── exceptions.py           Exception hierarchy (GitHubEngineError → …)
├── models.py               Dataclass models (RepositoryInfo, PullRequestResult, …)
├── labels.py               Label catalogue and auto-suggestion
├── github_client.py        Authenticated GitHub REST API wrapper (httpx)
├── pull_request_builder.py PR title/body assembly + create/update delegation
├── review_manager.py       Reviewer assignment (no auto-approve)
├── github_manager.py       Async facade — the public integration point
└── ARCHITECTURE.md         This file
```

The engine is wired into the application via:

- `app/api/v1/github.py`          — FastAPI route handlers
- `app/api/v1/router.py`          — Router registration (Sprint 19 slot)
- `app/kernel/kernel.py`          — Kernel step 17 (GitHubManager)
- `app/engineering/engineering_manager.py` — `push_branch` + `open_pull_request`

---

## Component Responsibilities

### `GitHubClient`

The **only** component that makes network calls to the GitHub REST API v3.
Responsibilities:

- Inject `Authorization: Bearer <token>` on every request.
- Set `Accept: application/vnd.github+json` and the API version header.
- Map HTTP error status codes to typed exceptions (see Error Mapping below).
- Execute `git push` via subprocess (credential helpers honoured automatically).
- Never store, log, or return the access token value.

### `PullRequestBuilder`

Stateless assembler.  Given commit history and a diff result, it:

1. Derives a PR **title** (override → latest commit subject → branch name → fallback).
2. Builds a Markdown **description** (preamble + commit table + diff statistics).
3. Suggests **labels** from `LabelCatalogue`.
4. Delegates `create_pull_request` / `update_pull_request` / `get_pull_request`
   to `GitHubClient`.

### `ReviewManager`

Handles reviewer assignment:

- `request_reviewers` — individual GitHub logins.
- `request_team_reviewers` — GitHub team slugs (organisation repos only).
- `list_requested_reviewers` — returns current users + teams.
- `remove_reviewer` — removes a single reviewer.

It will **never** submit an `APPROVE` event or dismiss existing reviews.

### `LabelCatalogue`

Pure Python, zero network calls.  Maintains a curated list of 12 well-known
labels (`bug`, `enhancement`, `documentation`, …) with hex colours and
keyword lists.  The `suggest()` method combines signals from the branch name,
commit subjects, and diff content to recommend labels automatically.

### `GitHubManager`

The async facade.  Wraps all synchronous I/O (HTTP + subprocess) with
`asyncio.to_thread` so callers never block the event loop.  Tracks operation
counts for health reporting.  This is the only class other subsystems should
depend on.

---

## Authentication Flow

```
Environment variable GITHUB_TOKEN
          │
          ▼
   Settings.github_token          (pydantic-settings field)
          │
          ▼
   _github_token_provider()       (closure in kernel.py step 17)
          │
          ▼
   GitHubClient._token_provider   (called on every request)
          │
          ▼
   Authorization: Bearer <token>  (injected in _request())
```

Key guarantees:

1. The token is **never** stored as a plain string on any object.
2. The token provider is called at request time, so token rotation is
   transparent.
3. The token is **never** logged — debug output shows only the first 4
   characters followed by `***`.
4. The token is **never** included in exception messages, API responses,
   or health reports.

---

## GitHub API Boundaries

| Operation                  | Endpoint                                     | Method |
|----------------------------|----------------------------------------------|--------|
| Validate repository        | `/repos/{owner}/{repo}`                      | GET    |
| Create pull request        | `/repos/{owner}/{repo}/pulls`                | POST   |
| Update pull request        | `/repos/{owner}/{repo}/pulls/{number}`       | PATCH  |
| Get pull request           | `/repos/{owner}/{repo}/pulls/{number}`       | GET    |
| Request reviewers          | `/repos/{owner}/{repo}/pulls/{n}/requested_reviewers` | POST |
| Remove reviewer            | `/repos/{owner}/{repo}/pulls/{n}/requested_reviewers` | DELETE |
| List reviewers             | `/repos/{owner}/{repo}/pulls/{n}/requested_reviewers` | GET  |
| Get current labels         | `/repos/{owner}/{repo}/issues/{n}/labels`   | GET    |
| Apply labels               | `/repos/{owner}/{repo}/issues/{n}/labels`   | PUT    |

The client will **never** call:
- `POST /repos/{owner}/{repo}/pulls/{n}/merge` — merge forbidden
- `POST /repos/{owner}/{repo}/pulls/{n}/reviews` (APPROVE event) — auto-approve forbidden
- Any endpoint that modifies branch protection rules

---

## Error Mapping

| HTTP status | Condition                        | Exception raised            |
|-------------|----------------------------------|-----------------------------|
| 401         | Any                              | `GitHubAuthError`           |
| 403         | `"rate limit"` in message        | `GitHubRateLimitError`      |
| 403         | Other                            | `GitHubAuthError`           |
| 404         | Any                              | `GitHubRepositoryError`     |
| 422         | `"already exists"` in errors     | `GitHubPRAlreadyExistsError`|
| 422         | Other                            | `GitHubPullRequestError`    |
| 429         | Any                              | `GitHubRateLimitError`      |
| Other 4xx/5xx | Any                           | `GitHubEngineError`         |
| Network / timeout | Any                        | `GitHubEngineError`         |

All exceptions extend `GitHubEngineError` and implement `to_dict()`.

---

## Safety Guarantees

The GitHub Engine will **never** execute:

| Forbidden operation              | Reason                                |
|----------------------------------|---------------------------------------|
| `git push --force`               | Silently overwrites remote history    |
| Merge pull request               | Must be a human decision              |
| Approve review (APPROVE event)   | Must be a human decision              |
| Dismiss existing reviews         | Must be a human decision              |
| Bypass branch protection rules   | Violates repository governance policy |
| Log or return access tokens      | Security: token confidentiality       |
| Push when working tree is dirty  | Ensures clean, intentional commits    |

---

## API Endpoints

All routes are under `/api/v1/github/`.

| Method  | Path                          | Description                              | Status |
|---------|-------------------------------|------------------------------------------|--------|
| POST    | `/github/push`                | Push a local branch to its remote        | 200    |
| POST    | `/github/pull-request`        | Create a new pull request                | 201    |
| PATCH   | `/github/pull-request`        | Update an existing pull request          | 200    |
| POST    | `/github/reviewers`           | Request reviewers on a pull request      | 200    |
| POST    | `/github/labels`              | Apply labels to a pull request           | 200    |
| GET     | `/github/pull-request/{n}`    | Fetch live pull request status           | 200    |

Error responses follow the same HTTP status mapping as the client error table.
Access tokens are never accepted as request body fields.

---

## Engineering Integration

`EngineeringManager` can now drive the complete delivery workflow:

```python
# 1. Create branch (Git Engine)
await engineering_manager.create_branch(repo, "feature/sprint-19")

# 2. Generate code (Collaboration Engine)
# 3. Run tests (Validation Engine)

# 4. Commit changes (Git Engine)
prepared = await engineering_manager.prepare_commit(repo)
await engineering_manager.commit_changes(repo, prepared["message"])

# 5. Push branch (GitHub Engine)
push = await engineering_manager.push_branch(repo, "feature/sprint-19")

# 6. Create pull request (GitHub Engine)
pr = await engineering_manager.open_pull_request(
    owner="acme",
    repository_name="platform",
    repository_path=repo,
    head="feature/sprint-19",
    base="main",
)
# pr["number"], pr["url"] available immediately
```

The `github_manager` is injected via `set_github_manager()` after the kernel
initialises both subsystems.  All methods are None-safe — they return
structured error dicts when the GitHub Engine is unavailable rather than
raising.

---

## Kernel Wiring

```
Kernel.initialize()
  ...
  15. GitManager       (app/git_engine/git_manager.py)
  16. EngineeringManager (wired with git_manager)
  17. GitHubManager    (app/github_engine/github_manager.py)
      └── engineering_manager.set_github_manager(github_manager)
```

The `GitHubManager` is accessible via `kernel.github_manager`.

---

## Extension Points for Sprint 20

1. **`GitHubClient.create_label()`** — create missing labels in the repository
   before applying them, so `LabelResult.failed` can be eliminated.

2. **`GitHubClient.list_pull_requests()`** — list open PRs for a repository,
   enabling the Engineering Engine to detect and re-use an existing PR.

3. **`ReviewManager.submit_comment()`** — post a PR review comment (not an
   approval) so the Engineering Engine can annotate diffs automatically.

4. **Webhook receiver** — accept GitHub webhook events (`pull_request`,
   `check_run`) to trigger re-validation when CI fails on a managed PR.

5. **GitLab parity** — introduce a `GitLabClient` implementing the same
   interface as `GitHubClient` so the `PullRequestBuilder` and
   `ReviewManager` work against GitLab merge requests without changes.

6. **Token refresh** — extend `TokenProvider` to support OAuth device-flow
   token refresh so long-running Kernel instances don't expire mid-session.
