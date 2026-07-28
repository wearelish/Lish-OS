# Review Engine — Architecture (Sprint 20)

## Overview

The **Autonomous Review Engine** is a read-only analysis subsystem for
Lish OS that inspects GitHub pull requests, evaluates CI results, parses
reviewer feedback, and produces an actionable review report.

It integrates into the existing engineering workflow introduced in
Sprint 18 (Git Engine) and Sprint 19 (GitHub PR Engine):

```
Create Branch
    ↓
Commit
    ↓
Push
    ↓
Create PR   (Sprint 19)
    ↓
Analyze Review   ← Sprint 20
    ↓
Generate Review Report
```

---

## Package Structure

```
backend/app/review_engine/
├── __init__.py              Public API surface
├── models.py                Typed dataclasses (no Pydantic at engine layer)
├── exceptions.py            Exception hierarchy rooted at ReviewEngineError
├── ci_analyzer.py           Fetches and classifies CI failures
├── review_parser.py         Fetches PR metadata, decisions, and comments
├── recommendation_engine.py Derives prioritised recommendations
├── report_builder.py        Assembles the final ReviewReport
├── review_manager.py        Pipeline orchestrator and in-memory cache
└── ARCHITECTURE.md          This document
```

The API layer lives outside this package:

```
backend/app/api/v1/review.py   FastAPI router with 4 endpoints
```

---

## Component Responsibilities

### `ReviewEngineManager` (review_manager.py)

The single public entry point.  Orchestrates the six-stage pipeline:

1. **Fetch review summary** — `ReviewParser.fetch_review_summary()`
2. **Fetch CI result** — `CIAnalyzer.fetch_ci_result()`
3. **Classify failures** — `CIAnalyzer.classify_failures()`
4. **Detect duplicates** — `ReviewParser.detect_duplicate_comments()`
5. **Generate recommendations** — `RecommendationEngine.generate()`
6. **Build report** — `ReportBuilder.build()`

Uses `asyncio.to_thread` so callers can `await` without blocking the
event loop.  Caches completed reports in an in-memory dict keyed by PR
number.

### `ReviewParser` (review_parser.py)

Fetches PR data from the GitHub REST API:
- PR metadata (title, author, branches, file stats)
- Review decisions per reviewer (most recent decision wins)
- Inline diff comments and PR-level (issue) comments
- Duplicate comment detection using token-set Jaccard similarity

**Safety:** Read-only. Never submits reviews, approves, or comments.

### `CIAnalyzer` (ci_analyzer.py)

Fetches CI check-run data from the GitHub Checks API:
- Maps check-run names to failure categories (lint, test, type-check, …)
- Extracts file paths, line numbers, and rule IDs from log excerpts
- Classifies each failure with a `Severity` level
- Provides targeted parsers for lint, test, and type-check output formats

**Safety:** Read-only. Never re-runs jobs or modifies workflow files.

### `RecommendationEngine` (recommendation_engine.py)

Derives a prioritised list of `Recommendation` objects from:
- CI failure categories (one recommendation per distinct category)
- Review decisions (changes_requested → address feedback)
- Comment density per file (high-volume files flagged)
- PR size thresholds (warn on large changesets)
- Duplicate comment groups (recurring reviewer themes)
- Critical-severity classifications (security escalation)

Priority scoring: CRITICAL=1–10, HIGH=11–30, MEDIUM=31–50, LOW=51–70,
INFO=71–99. Lower number = higher urgency.

### `ReportBuilder` (report_builder.py)

Assembles all computed data into a single `ReviewReport`:
- Derives `OverallStatus` via a deterministic decision tree
- Records analysis wall-clock duration
- Provides `build_markdown_summary()` for human-readable output
- Returns a fully JSON-serialisable dataclass object

---

## Review Pipeline

```
analyze(owner, repo, pr_number)
    │
    ├─ Stage 1: ReviewParser.fetch_review_summary()
    │      ├─ GET /repos/:owner/:repo/pulls/:number
    │      ├─ GET /repos/:owner/:repo/pulls/:number/reviews
    │      ├─ GET /repos/:owner/:repo/pulls/:number/comments
    │      └─ GET /repos/:owner/:repo/issues/:number/comments
    │
    ├─ Stage 2: CIAnalyzer.fetch_ci_result()
    │      └─ GET /repos/:owner/:repo/commits/:sha/check-runs
    │
    ├─ Stage 3: CIAnalyzer.classify_failures()
    │      └─ Pattern-match job names + log excerpts → FailureClassification[]
    │
    ├─ Stage 4: ReviewParser.detect_duplicate_comments()
    │      └─ Token-set Jaccard similarity → [[ReviewComment]]
    │
    ├─ Stage 5: RecommendationEngine.generate()
    │      └─ CI + review + size + duplicates → Recommendation[]
    │
    └─ Stage 6: ReportBuilder.build()
           └─ Derive OverallStatus → ReviewReport
```

---

## CI Analysis Flow

```
fetch_ci_result(owner, repo, pr, commit_sha)
    │
    └─ GET /commits/:sha/check-runs
           │
           ├─ Parse each check-run → CIJob
           │      ├─ name, status, conclusion, timestamps, log_excerpt
           │      └─ is_failed = conclusion in {"failure", "timed_out", "action_required"}
           │
           ├─ Determine CIStatus:
           │      failure  → FAILURE
           │      all pass → SUCCESS
           │      in_prog  → PENDING
           │      cancel   → CANCELLED
           │      else     → UNKNOWN
           │
           └─ Return CIResult

classify_failures(ci_result)
    │
    └─ For each failed CIJob:
           ├─ _categorise_job(name) → FailureCategory via regex patterns
           ├─ _compute_severity(category, log) → Severity
           │      ├─ SECURITY jobs → CRITICAL
           │      ├─ CVE / secret pattern in log → upgrades to CRITICAL
           │      ├─ TEST / TYPE_CHECK / BUILD → HIGH
           │      └─ LINT → MEDIUM
           ├─ _extract_rule(log) → rule ID (e.g. "E501", "ANN001")
           └─ _extract_file_line(log) → (file_path, line_number)
```

---

## OverallStatus Decision Tree

```
has CRITICAL classification?   → FAILING
CI status == FAILURE?          → FAILING
changes_requested > 0?         → FAILING
CI status == PENDING?          → PENDING
PR is draft?                   → WARNING
has HIGH classification?       → WARNING
CI SUCCESS + no changes req'd? → PASSING
else                           → WARNING / UNKNOWN
```

---

## Safety Guarantees

The Review Engine is **strictly read-only** at every layer:

| Action                         | Review Engine |
|-------------------------------|:-------------:|
| Submit GitHub review           | ✗ Never       |
| Approve pull request           | ✗ Never       |
| Request changes on PR          | ✗ Never       |
| Dismiss a review               | ✗ Never       |
| Merge pull request             | ✗ Never       |
| Post a comment                 | ✗ Never       |
| Re-run CI job                  | ✗ Never       |
| Push commit                    | ✗ Never       |
| Modify repository files        | ✗ Never       |
| Modify GitHub labels           | ✗ Never       |
| Read PR metadata               | ✓ Allowed     |
| Read reviews and comments      | ✓ Allowed     |
| Read CI check-run results      | ✓ Allowed     |

These constraints are enforced by:
1. Only calling `GET` endpoints in all engine components.
2. The `GitHubClient._request()` wrapper accepts any HTTP method —
   the Review Engine only passes `"GET"` to it.
3. No write operations exist anywhere in the `review_engine/` package.

---

## Extension Points

### Adding a new failure category

1. Add a new `FailureCategory` value to `models.py`.
2. Add a detection regex to `_JOB_CATEGORY_PATTERNS` in `ci_analyzer.py`.
3. Add a `Severity` mapping to `_SEVERITY_MAP` in `ci_analyzer.py`.
4. Add a `_category_recommendation()` mapping in `recommendation_engine.py`.

### Adding a new recommendation source

1. Add a new `_from_*()` method to `RecommendationEngine`.
2. Call it inside `RecommendationEngine.generate()`.

### Persisting reports to a database

Replace the `self._reports` dict in `ReviewEngineManager` with a
database-backed store.  The `ReviewReport.to_dict()` method already
returns a fully JSON-serialisable representation ready for storage.

### Integrating a new CI provider

Implement a provider-specific `fetch_ci_result()` method variant in
`CIAnalyzer` (e.g., fetching from CircleCI or Jenkins).  The rest of
the pipeline is CI-provider-agnostic.

---

## API Endpoints

| Method | Path                                    | Description                              |
|--------|-----------------------------------------|------------------------------------------|
| POST   | `/api/v1/review/analyze`                | Trigger a full review analysis           |
| GET    | `/api/v1/review/{number}`               | Fetch a cached ReviewReport              |
| GET    | `/api/v1/review/{number}/report`        | Get the full report (Markdown + JSON)    |
| GET    | `/api/v1/review/{number}/recommendations` | Get prioritised recommendations only   |

---

## Sprint 21 TODOs

- **Persistent storage** — store `ReviewReport` objects in PostgreSQL
  so reports survive process restarts.
- **Webhook trigger** — fire `analyze()` automatically when a PR is
  opened or updated via a GitHub webhook endpoint.
- **PR comment posting** — add an *opt-in* action that posts the
  Markdown summary as a PR comment (must remain behind an explicit flag).
- **Multi-run diffing** — compare successive review reports to show
  improvements over time.
- **Coverage analysis** — integrate pytest-cov / nyc output parsing
  into `CIAnalyzer` and add a `COVERAGE` category recommendation.
- **AI-assisted summarisation** — use the Ollama runtime to summarise
  long review comment threads into a single sentence.
- **Rate-limit handling** — add retry-with-backoff in `CIAnalyzer` and
  `ReviewParser` for `GitHubRateLimitError`.
