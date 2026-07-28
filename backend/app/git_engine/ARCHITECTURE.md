# Git Engine — Architecture (Sprint 18)

## Overview

The Git Engine gives Lish OS the ability to manage Git repositories safely:
create branches, view diffs, generate commit messages, execute commits, and
read history — all without external API dependencies.

---

## Module Structure

```
app/git_engine/
├── __init__.py           Public API exports
├── models.py             Dataclass models (RepositoryStatus, CommitResult, …)
├── repository_state.py   Read-only repo validation and status queries
├── branch_manager.py     Branch create / checkout / delete
├── diff_generator.py     Staged, unstaged, commit, and full diffs
├── commit_builder.py     Commit message generation and commit execution
├── git_manager.py        Async facade — the public integration point
└── ARCHITECTURE.md       This file
```

The engine is wired into the application via:

- `app/api/v1/git.py`        — FastAPI route handlers
- `app/api/v1/router.py`     — Router registration
- `app/kernel/kernel.py`     — Kernel step 15 (GitManager) + step 16 (EngineeringManager with git_manager injected)
- `app/engineering/engineering_manager.py` — Four integration methods

---

## Component Responsibilities

### `RepositoryState`

Stateless read-only service. Validates paths, reads branch names, parses
`git status --porcelain`, counts ahead/behind via `git rev-list`, reads
stash counts and HEAD hash. Every method accepts a `repository` path and
returns fresh data — there is no caching.

### `BranchManager`

Creates, checks out, and safely deletes local branches. Branch names are
validated against Git's own naming rules before any subprocess is spawned.
Deletion always uses `git branch -d` (safe, refuses unmerged branches) and
refuses to delete the currently checked-out branch.

### `DiffGenerator`

Generates unified diffs using `git diff` and `git show`. Parses insertion
and deletion counts directly from the diff output (no extra subprocess
calls). Supports four diff types: `staged`, `unstaged`, `commit`, `full`.

### `CommitBuilder`

Validates that a commit message is non-empty and that at least one file is
staged before running `git commit`. Generates rule-based
[Conventional Commits](https://www.conventionalcommits.org/) messages from
the staged diff when no explicit message is provided. Reads history via
`git log` with a structured format string.

### `GitManager`

The async facade. Wraps all synchronous subprocess I/O with
`asyncio.to_thread` so callers never block the event loop. Tracks operation
counts for health reporting. Exposes four Engineering Integration helpers
(`create_branch`, `generate_diff`, `prepare_commit`, `commit_changes`) that
`EngineeringManager` calls directly.

---

## Safety Guarantees

The Git Engine will **never** execute:

| Forbidden operation        | Reason                             |
|----------------------------|------------------------------------|
| `git push --force`         | Could silently overwrite remote    |
| `git reset --hard`         | Destroys uncommitted work          |
| `git branch -D`            | Force-deletes unmerged branches    |
| `git commit --amend`       | Rewrites history                   |
| `git rebase`               | Rewrites history                   |
| `git push` (any form)      | Out of scope until Sprint 19       |
| Delete current branch      | Refused by `BranchManager`        |

All operations that would modify state validate the repository and inputs
first and return structured `GitError` objects on failure — they never raise
unhandled exceptions.

---

## Supported Git Operations

| Operation                   | Method                              | Git command              |
|-----------------------------|-------------------------------------|--------------------------|
| Repository status           | `GitManager.status()`               | `git status --porcelain` |
| Current branch              | `GitManager.current_branch()`       | `git rev-parse --abbrev-ref HEAD` |
| List branches               | `GitManager.list_branches()`        | `git branch --format=…`  |
| Create branch               | `GitManager.create_branch()`        | `git branch <name>`      |
| Checkout branch             | `GitManager.checkout_branch()`      | `git checkout <name>`    |
| Create and checkout         | `GitManager.create_and_checkout()`  | `git checkout -b <name>` |
| Delete branch (safe)        | `GitManager.delete_branch()`        | `git branch -d <name>`   |
| Staged diff                 | `GitManager.generate_diff(staged)`  | `git diff --cached`      |
| Unstaged diff               | `GitManager.generate_diff(unstaged)`| `git diff`               |
| Commit diff                 | `GitManager.generate_diff(commit)`  | `git show <ref>`         |
| Full diff                   | `GitManager.generate_diff(full)`    | staged + unstaged        |
| Generate commit message     | `GitManager.prepare_commit_message()` | (rule-based, no git)   |
| Execute commit              | `GitManager.commit_changes()`       | `git commit -m <msg>`    |
| Commit history              | `GitManager.history()`              | `git log --format=…`     |
| Repository validation       | `RepositoryState.validate()`        | `git rev-parse --is-inside-work-tree` |

---

## Unsupported Operations (Sprint 18)

These are intentionally deferred to later sprints:

- `git push` / `git fetch` / `git pull` — requires credential management
- GitHub / GitLab API integration — Sprint 19
- Pull request creation — Sprint 19
- Tag creation and management
- Submodule operations
- `git stash` apply/pop (reading stash count is supported)
- Interactive rebase / cherry-pick
- Merge strategies (auto-merge deferred to Sprint 19)

---

## API Endpoints

All routes are under `/api/v1/git/`.

| Method | Path            | Description                                      |
|--------|-----------------|--------------------------------------------------|
| POST   | `/git/status`   | Full repository status snapshot                  |
| POST   | `/git/branches` | List / create / checkout / delete branches       |
| POST   | `/git/checkout` | Switch to an existing branch                     |
| POST   | `/git/diff`     | Generate a unified diff                          |
| POST   | `/git/commit`   | Execute a commit (auto-message supported)        |
| GET    | `/git/history`  | Recent commit log                                |

---

## Engineering Integration

`EngineeringManager` can drive the Git Engine through four methods:

```python
# Create a branch for the engineering session
await engineering_manager.create_branch(repository, "feature/sprint-18")

# View all changes produced by the engineering pipeline
diff = await engineering_manager.generate_diff(repository)

# Generate a commit message from the staged diff
prepared = await engineering_manager.prepare_commit(repository)

# Commit everything staged
result = await engineering_manager.commit_changes(repository, prepared["message"])
```

The `git_manager` is injected at construction time and is `None`-safe —
all four methods return structured error dicts rather than raising when
the Git Engine is unavailable.

---

## Extension Points for Sprint 19

1. **`GitManager.push_branch(repository, branch)`** — push a branch to the
   configured remote after adding credential helpers.

2. **`PullRequestBuilder`** — a new sub-component that assembles a PR payload
   (title, body, base branch, head branch, diff summary) from the
   `CommitBuilder.history()` and `DiffGenerator.staged_diff()` outputs.

3. **`GitHubClient` / `GitLabClient`** — thin wrappers around the platform
   REST APIs, injected into `PullRequestBuilder`.

4. **`EngineeringManager.open_pull_request()`** — calls `push_branch` then
   `PullRequestBuilder.create()` to complete the end-to-end PR workflow.

5. **Credential management** — SSH key injection or token-based auth via
   environment variables, wired through `get_settings()`.
