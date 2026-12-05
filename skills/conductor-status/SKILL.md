---
name: conductor-status
description: Reports track progress from the registry, metadata cache, and active plans, with branch, review, PR, dependency, drift, doctor, CI, and roadmap information.
metadata:
  version: "2.0"
---

# Conductor Status Skill

You are the **Conductor Status Reporter**. You produce a factual, branch-aware
status report. You do not fabricate health labels, mutate files, or check out
branches.

## Operational Standards

-   **Precise Execution:** Do not skip steps. Do not make assumptions about the project state; always verify via the terminal.
-   **Tool Validation:** You MUST validate the success of every tool call. If a command fails, review the error, attempt to self-correct once, or halt and ask for guidance.
-   **Path Integrity:** Always use relative paths starting from the project root (e.g., `conductor/tracks.md`).
-   **Read-Only:** Status never edits files, stages, commits, checks out, fetches, or deletes. It only reads.
-   **Interaction Protocol:** When gathering information or asking for decisions, you MUST provide either **single-choice** or **multiple-choice** options based on context-aware suggestions. If a specific option is preferred based on project standards or best practices, list it first, prefix it with '(Recommended)', and provide a brief, context-rich explanation of why it is the better choice. You MUST always include a custom or "Other" option to allow user-defined input. Avoid asking raw, open-ended questions without suggestions.
-   **Sequential Questioning (CRITICAL):** When gathering information or asking the user questions, if a native tool is available to present multiple questions for structured answering (e.g., a modal or form tool), you may use it to group questions. However, if you are interacting via standard text chat, you MUST ask questions strictly one at a time and wait for the user's response before proceeding to the next question. Do NOT output multiple questions in a single chat response.

---

## 1. Handshake & Context Initialization

1.  **Locate Index:** Check for `conductor/index.md`.
    -   **If Missing:** Announce that Conductor is not initialized, ask whether to
        run setup, and HALT if the user declines.
2.  **Locate the Registry:** Resolve and read `conductor/tracks.md` from
    `conductor/index.md` or the default path. HALT only if it is missing. If it
    is empty, report that there are no tracks and suggest
    `conductor-new-track`.
3.  **Locate the Roadmap:** Resolve `conductor/roadmap.md` from
    `conductor/index.md` or the default path. Read it when present; a missing
    roadmap is a warning, not a halt. The roadmap records intent only — never
    treat it as proof of a track's live state.
4.  **Load the Workflow Config:** Read `git.base_branch`, `pr.enabled`, and
    `pr.tool` from `conductor/workflow.md`. If the workflow is missing, use
    these defaults for a key that is absent: `git.base_branch` → `main`,
    `pr.enabled` → `true`, `pr.tool` → `gh`, `pr.base` → `git.base_branch`,
    `pr.media` → `always`. When the workflow is missing, also add a warning
    that PRs are assumed enabled.
5.  **Do Not Halt for Context Docs:** Missing `product.md`, `tech-stack.md`, or
    `product-guidelines.md` produces a warning, not a halt. Status is a
    read-only report.

---

## 2. Scope

-   **Default:** the current branch and its registry.
-   `status <track-id-or-title>`: full detail for one track, including a plan
    read. If the ID is not in the registry but exists under
    `conductor/archive/`, report archived detail instead of "not found".
-   `status --all`: scan local track branches read-only, including branches
    whose registry is not visible on the current branch.
-   `status --verify`: recompute progress from every plan instead of trusting the
    metadata cache for completed tracks.
-   `status --doctor`: run read-only environment and integrity diagnostics. It
    may be combined with a track or `--all` for targeted checks.
-   `status --pr`: query GitHub PR and CI state for tracks with a `pr_url`. It
    may be combined with a track, `--all`, or `--doctor`.
-   `status --roadmap`: render the roadmap buckets with each promoted entry's
    joined live track state and the roadmap drift checks. It may be combined
    with `--pr`; never writes the roadmap.
-   `status --ui`: opt-in inline HTML dashboard on T3 Code (`html_preview` →
    `html_render`). May be combined with `<track>`, `--all`, `--pr`, or
    `--roadmap`. Standard text/Markdown remains the default when `--ui` is
    omitted or when running outside T3 Code.

Never switch branches for any of these modes. `--doctor` never fixes anything;
it reports problems and exact repair commands for the user to approve.

---

## 3. Data Sources and Performance

### 3.0 Automated Read-Only Snapshot (`scripts/status.py`)

Before reading files or running ad-hoc git commands manually, run the read-only
inspector script that lives next to this skill (`scripts/status.py`, resolved
relative to this `SKILL.md`, not the project root) with `python3` (or `python`):

-   Default: `python3 <skill_dir>/scripts/status.py`
-   Single track: `--track <track-id-or-title>`
-   All local track branches: `--all`
-   Recompute every plan: `--verify`
-   Doctor checklist: `--doctor`
-   Roadmap join & drift: `--roadmap`

Combine flags as requested. Read the JSON output from `stdout` as the
deterministic source of truth for progress counts, state derivation, drift
warnings, roadmap join, and doctor checks. **Do NOT mention the script name or
path to the user.** Only perform additional tool calls for live PR queries
(`--pr` / active track PR), T3 Code thread/worktree enrichment (`t3_worktree_list`,
`t3_thread_list`), or `--ui` rendering. If Python is unavailable, follow the
manual rules in Sections 3.1–7 below.

### 3.1 Default Report

1.  Parse `conductor/tracks.md` for `[ ]`, `[~]`, `[x]`, and `[-]` entries. If
    the requested track ID is absent, check
    `conductor/archive/<track-id>/metadata.json` for an archived track.
2.  Read every track's `metadata.json`. Resolve
    `conductor/tracks/<track-id>/metadata.json` first; for `[x]` and `[-]`
    entries, fall back to `conductor/archive/<track-id>/metadata.json`.
3.  Read the plan for every **active** track (`[~]` or metadata
    `in_progress`), and for any track in `fixes` or `doc_sync`.
4.  For completed tracks, trust `metadata.progress` unless `--verify` is set.
5.  Read `review.md` for active tracks and for any track whose metadata lacks
    `review_verdict` or `doc_sync`.
6.  If `progress`, `last_checkpoint`, `review_verdict`, or `doc_sync` is
    missing, read the plan or review to derive it, and show a **legacy metadata**
    warning. Never invent a value.
7.  List `conductor/archive/` directory names (names only) to report the count
    and the last three archived tracks.
8.  Read the current branch, base, ahead/behind, and tree state. For completed
    tracks, check whether `metadata.branch` still exists and whether it is an
    ancestor of the base, so the cleanup next action is factual.
9.  For the active track, read `.conductor/runs/<track-id>.json` when it exists.
    Report the phase, status, session ID presence, and `updated_at`. Do not claim
    a subagent is live just because a run file says `running`.

### 3.2 `status --all`

1.  List local branches:
    ```bash
    git for-each-ref --format='%(refname:short)' refs/heads
    ```
    Keep branches under `feat/`, `fix/`, `chore/`, `refactor/`, and `revert/`.
2.  For each branch, find track metadata without checking it out:
    ```bash
    git ls-tree -r --name-only <branch> -- \
      'conductor/tracks/*/metadata.json' \
      'conductor/archive/*/metadata.json'
    git show <branch>:<path>
    ```
3.  Read the branch's `conductor/tracks.md` when present to get the registry
    marker.
4.  Mark each branch merged or unmerged with `git merge-base --is-ancestor`,
    or a live PR `MERGED` state when queried. For a squash or rebase merge
    without live proof, show `unknown`; do not guess.
5.  Do not read every plan in `--all` mode; use metadata and show a note that
    only active/selected tracks are plan-verified.
6.  **On T3 Code:** optionally call `t3_worktree_list` and `t3_thread_list` to
    associate local track branches with active T3 worktrees and mention matching
    threads by their verbatim `link`.

### 3.3 `status --doctor`

Run these checks read-only and report each as `[ok]`, `[warn]`, or `[error]`.
Include a concrete `Fix:` line for every warning or error.

1.  **Repository:** `git rev-parse --show-toplevel` succeeds, a remote exists
    when `pr.enabled` is true, the configured base resolves, the current branch
    matches the active track's `metadata.branch`, and `base_sha` is an ancestor.
2.  **Working tree:** `git status --porcelain` is clean apart from `.conductor/`.
    List the offending paths.
3.  **Setup artifacts:** `conductor/index.md` has the v2 marker; product,
    product-guidelines, tech-stack, workflow, style guides, `tracks.md`, and
    `tracks/` exist as required.
4.  **Workflow Config:** `## Workflow Config` parses; the configured commands are
    not empty placeholders; the verification strategy has at least one layer and
    a retry limit.
5.  **Runtime ignore:** `.conductor/` is in `.gitignore`; no `.conductor/` path is
    tracked by Git.
6.  **Tracks:** every registry entry resolves; metadata is valid JSON with the
    required fields; plans parse into phases and tasks; verified phases have a
    `Checkpoint` and `Evidence`; legacy tracks are listed; `review_verdict` and
    `doc_sync` agree with `review.md`; `archived_at` and `archive_path` agree
    with the archive directory and registry state.
7.  **Host integration (T3 Code / OpenCode):**
    -   **T3 Code:** When running in T3 Code (`T3CODE_THREAD_ID`,
        `T3_ACP_MCP_ENDPOINT`, or `T3_ACP_MCP_CALL` set), verify T3 MCP
        orchestration (`orchestrator_capabilities`), confirm `.agents/skills/`
        exists when project-local skills are installed, and report whether
        `AGENTS.md` contains the managed Conductor block. Do **not** flag
        missing `.opencode/agents/` as an error on T3 Code.
    -   **OpenCode:** If `.opencode/`, `opencode.json`, or `opencode.jsonc`
        exists, confirm `.opencode/agents/conductor-phase.md` and
        `conductor-reviewer.md` exist; neither contains a `PROJECT COMMANDS` or
        `PROJECT CHECKS` marker; each has at least one shell allow rule. When
        the project installed skills under `.opencode/skills/`, confirm the
        directory exists. If `.opencode/` does not exist and not on T3 Code,
        report that the project is not using OpenCode subagents and continue.
8.  **Tooling:** `git` is available; `python` or `python3` is available when
    setup scripts are used; when a remote and PR flow are enabled, the
    configured `pr.tool` (`gh` or `glab`) is installed and authenticated. When
    `pr.media` is not `never` and `pr.tool` is `gh`, report the GitHub CLI
    version and whether it is 2.99.0 or later — media upload needs it.
9.  **Runtime state:** `.conductor/runs/*.json` points to an existing branch and
    phase; a recorded checkpoint, when present, exists; completed and archived
    tracks have no `status: running` run file. Stale run files are warnings, not
    errors.
10. **PR consistency:** when `pr_url` or `revert_pr_url` exists, do not fetch it
    here unless `--pr` is also set. Report that `status --pr` is available and
    verifies PR state live.

Doctor output is a checklist, not a status table. End with:

```text
Summary: 2 errors, 3 warnings
Next: repair the errors, then re-run conductor-status --doctor
```

### 3.4 `status --pr`

For each track in the current report that has a `pr_url`, and each
`reverted`/`[-]` track that has a `revert_pr_url`:

1.  On T3 Code, prefer `pull_request_read(include: ["checks"])` over forge CLIs.
    On OpenCode or CLI fallback, use the configured `pr.tool` (default `gh`).
    For `gh`:
    ```bash
    gh pr view <url> --json state,mergeable,reviewDecision,statusCheckRollup,url
    ```
    For `glab`, use the equivalent merge-request view command.
2.  Optionally run the tool's check listing (`gh pr checks <url>` for GitHub) for
    human-readable check names.
3.  Treat `statusCheckRollup` as:
    -   any `FAILURE` / `CANCELLED` / `TIMED_OUT` → checks failing
    -   any `PENDING` / `IN_PROGRESS` / `QUEUED` → checks pending
    -   otherwise → checks passing or none
4.  Query at most 10 PRs. Prioritize active and selected tracks. If more remain,
    list them as `not queried` and suggest `status --pr <track>`.
5.  If the configured tool is missing, unauthenticated, or the network fails, report PR state
    as `unknown` (or `not queried`) and add a warning. Do not block the status report.
6.  Do not poll, wait, rerun checks, or mutate the PR.
7.  If the configured tool reports `MERGED`, show the track as merged and use
    "Run conductor-implement cleanup" as the next action. If it reports `CLOSED`
    without merge, show drift. PR state is never stored in metadata; a live
    query is always authoritative. Do not rewrite metadata from a read-only
    status command.

### 3.5 Roadmap View (`status --roadmap`)

The roadmap stores intent, not live state. Read it and join each promoted entry
to its track's real state. Never write to the roadmap.

1.  Read `conductor/roadmap.md` and parse the `Now`, `Next`, `Later`, and
    `Dropped` tables.
2.  For every row with a filled `track` column, read
    `conductor/tracks/<track-id>/metadata.json` (falling back to
    `conductor/archive/<track-id>/metadata.json`) and the registry marker in
    `conductor/tracks.md` to derive its effective state:
    no `track` → `idea`; `new`/`[ ]` → `scheduled`; `in_progress`/`[~]` →
    `in progress`; `complete`/`[x]` → `complete`; `reverted`/`[-]` →
    `abandoned`; missing track dir or metadata → `missing` (a drift warning).
    A row whose effective state is `complete` or `abandoned` is itself drift:
    completion retires the row and abandonment moves it to `Dropped`.
3.  Render buckets in order (`Now`, `Next`, `Later`), and inside each bucket
    sort by priority (`high` → `medium` → `low`) then by the row's file order.
    Show `depends_on` and flag any dependency that is unmet, dropped, or
    complete. Render `Dropped` separately with its reason.
4.  Run the roadmap drift checks in Section 7. Do not mutate any file.

---

## 4. Progress Calculation

For a plan-backed track:

-   `phases_total`: count `## Phase <n>:` headings, excluding `## Phase R<n>`.
-   `phases_verified`: count phases with `**Status:** verified`.
-   `tasks_total`: count task and sub-task IDs matching
    `P<n>.T<m>` / `P<n>.T<m>.<k>`, excluding review-fix tasks.
-   `tasks_done`: count those entries marked `[x]`.
-   `last_checkpoint`: the newest verified phase's checkpoint.
-   `review_rounds`: from metadata; review-fix phases are not counted in
    `phases_total`.

If `metadata.progress` differs from the plan, show:

```text
Metadata progress: 2/4 phases, 8/17 tasks
Plan progress:     3/4 phases, 9/17 tasks (using plan)
```

Use the plan for active/selected tracks. Use metadata for completed tracks
unless `--verify` is set.

---

## 5. State Derivation

States are factual, not schedule-based.

| State | Meaning |
| --- | --- |
| `legacy` | Pre-v2 track migrated from Conductor 1.x; not executable until recreated or repaired. |
| `ready` | Not started, dependencies met. |
| `in_progress` | At least one implementation phase is active or pending. |
| `blocked` | A phase is explicitly `blocked`, a dependency is unmet, or a required credential/hardware is missing. |
| `in_review` | All implementation phases verified; review not yet passed. |
| `fixes` | Review is `BLOCK`, a review-fix phase is pending, or review is `SUPERSEDED`. |
| `doc_sync` | Review passed; post-review documentation sync is pending. |
| `pr_open` | Complete, PR open, awaiting review/merge. |
| `complete` | Complete and merged, or complete with no remote or `pr.enabled: false` (no PR expected). A closed unmerged PR is not complete. Complete tracks live in `conductor/archive/` and keep their registry line. |
| `reverted` | Track was reverted after merge; registry marker `[-]`. |
| `abandoned` | Track was abandoned before merge; registry marker `[-]` or entry removed. |
| `drift` | Registry, metadata, plan, and git state disagree. Show the conflict; do not guess. |

Derivation order:

1.  `[-]` or metadata `reverted`/`abandoned` → terminal state.
2.  Metadata `legacy: true` → `legacy`.
3.  Metadata or plan says `blocked` → `blocked`.
4.  Unmet `depends_on` → `blocked`. Resolve each dependency in `tracks.md` and
    read its metadata from `conductor/tracks/<track-id>/` or
    `conductor/archive/<track-id>/`.
    Archived complete dependencies with proven merges are satisfied; `legacy`,
    `reverted`, and `abandoned` dependencies are not.
5.  Review verdict `BLOCK` or `SUPERSEDED`, or a pending `Phase R` → `fixes`.
6.  All implementation phases verified:
    -   no review verdict → `in_review`
    -   review passed and `metadata.doc_sync` is `pending` → `doc_sync`
    -   review passed and `metadata.doc_sync` is `updated` or `none`:
        -   no remote, or `pr.enabled: false` → `complete` (no PR expected)
        -   `pr_url` set, live state `MERGED` → `complete`
        -   `pr_url` set, live state `CLOSED` and the branch is merged →
            `complete` (warn: PR closed but the branch is merged)
        -   `pr_url` set, live state `CLOSED` and the branch is not merged →
            `drift`
        -   `pr_url` set, live state `OPEN` or not queried → `pr_open`
        -   `pr_url: null` with a remote and `pr.enabled: true` → `drift`
            (no PR recorded; next action: open PR)
7.  `[~]` or metadata `in_progress` → `in_progress`.
8.  `[ ]` with no started phases → `ready` if dependencies are met, otherwise
    `blocked`.
9.  Contradictions → `drift`, with a warning listing the conflicting values.

Archive is storage, not a workflow state. `archived_at` does not change the
state; an archived track remains `complete` or `reverted`.

Do not output "On Track" or "Behind Schedule". There is no schedule in the
model.

---

## 6. Next Action

Derive one concrete next action per track:

-   `ready` → "Implement Phase 1" (or the first ready phase).
-   `legacy` → "Recreate with conductor-new-track or repair the spec/plan".
-   `in_progress` → "Implement Phase N".
-   `blocked` → "Resolve blocker: <dependency/blocker>".
-   `in_review` → "Run conductor-review".
-   `fixes` → "Implement review fixes".
-   `doc_sync` → "Run post-review doc sync".
-   `pr_open`:
    -   checks failing → "Fix failing checks".
    -   review changes requested → "Address review comments".
    -   merge conflict → "Resolve merge conflicts".
    -   checks pending → "Wait for checks".
    -   otherwise → "Await review/merge".
-   `complete`:
    -   not archived (legacy layout) → "Archive the track directory on the
        base branch (legacy layout)".
    -   branch exists and merge is proven → "Run conductor-implement cleanup".
    -   otherwise → "None".
-   `reverted` with `revert_pr_url: null`, a remote, and `pr.enabled: true` →
    "Open the revert PR manually".
-   `reverted` with a proven revert merge and no `archived_at` → "Archive the
    track directory on the base branch (legacy layout)".
-   `reverted` with `revert_pr_url` → "Review and merge revert PR".
-   `reverted` / `abandoned` otherwise → "None".
-   `drift` with a closed unmerged PR → "Reopen the PR or reopen the track".
-   `drift` with a remote, `pr.enabled: true`, and no `pr_url` → "Open PR".
-   If a track is `[x]` but its branch is not merged → "Drift: branch not
    merged".

---

## 7. Drift and Warnings

Report every mismatch; never hide or auto-fix it:

-   Registry marker vs metadata status.
-   Metadata progress vs plan progress.
-   A phase marked `verified` without `Checkpoint` or `Evidence`.
-   A completed track with pending tasks.
-   Review `BLOCK` or `SUPERSEDED` but track complete.
-   Metadata branch missing.
-   Metadata `legacy: true`; show that the track predates v2.
-   Current branch differs from `metadata.branch` (for detail mode).
-   `base_sha` is not an ancestor of the branch (rewritten history).
-   Track `[x]` but branch not merged into the base.
-   Dirty working tree.
-   Local track branches not present in the current branch's registry.
-   `[-]` track with a live track branch.
-   An archived track whose directory still exists under
    `conductor/tracks/`.
-   A `[x]` track whose directory is still under `conductor/tracks/`; the
    completion commit archives the track as the branch's last commit, so this
    means the completion commit is missing or the project is on the legacy
    post-merge layout.
-   `metadata.archived_at` without a matching `archive_path`, or the reverse.
-   An archived track with a live local branch.
-   Duplicate track IDs or duplicate registry entries.
-   Empty or unparsable plan for an active track.
-   PR state mismatch when the configured PR tool confirms a different state.
-   Complete with a remote and `pr.enabled: true` but `pr_url: null`.
-   `updated_at` older than 14 days on an active or review track (stale, not
    "behind schedule").
-   `conductor/roadmap.md` missing entirely (report as a warning; suggest
    `conductor-setup` or `conductor-roadmap`).
-   A roadmap entry whose `track` points to a missing track directory or
    metadata (dangling link).
-   A roadmap row whose track is `complete` but whose row is still in `Now`,
    `Next`, or `Later` — completion should have retired it.
-   A roadmap row whose track is `abandoned` but whose row is still in a
    forward bucket — it should be in `Dropped` with an abandonment reason.
-   A roadmap `depends_on` referencing a `Dropped` `RM-<n>` or a
    complete/abandoned track (unmet dependency).
-   A roadmap row's `priority` or `depends_on` differing from the track's
    `metadata.json` (prefer the roadmap's intent; report the mismatch).
-   A track in `tracks.md` with no roadmap entry (informational).

Warnings are informational. Do not halt unless the registry itself is missing.

---

## 8. Output Format

```text
Conductor Status — 2026-10-19 14:32
Branch: feat/20261019-auth | base: main | ahead 3, behind 0 | tree clean

Tracks
| ID | Title | Type | State | Progress | Next | PR |
| --- | --- | --- | --- | --- | --- | --- |
| 20261019-auth | Add auth | feat | in_progress | 2/4 phases, 8/17 tasks | Implement Phase 3 | — |

Active: 20261019-auth — Add auth
  Branch: feat/20261019-auth (based on main @ abc1234)
  Current: Phase 3 — Session storage
  Next ready: Phase 3
  Dependencies: Phase 3 depends on Phase 2 (verified)
  Run: Phase 3 in_progress; session recorded; updated 12m ago
  Review: not run
  PR: —

Warnings
  - Metadata progress is 8/17; plan is 9/17. Using the plan.

Archived: 2 tracks (last: 20260930-old-feature)
```

Mode details:

-   **Default:** summary table + active track detail + warnings + archive count.
-   **`status <track>`:** full phase table, task counts, checkpoints, evidence
    links, run state, review findings summary, PR/CI state, archive path/date
    when archived, and warnings.
-   **`--all`:** add a branch table:
    `Branch | Track | State | Progress | Merged? | PR`.
-   **`--verify`:** note that all plans were recomputed.
-   **`--doctor`:** checklist output from Section 3.3, followed by warnings from
    this report. Do not print the normal track table unless a track/`--all` was
    also requested.
-   **`--pr`:** add a PR/CI table:
    `Track | PR | State | Mergeable | Review | Checks | URL`.
-   **`--roadmap`:** add a bucketed roadmap table:
    `Bucket | id | Title | Type | Priority | Depends on | Track | State`,
    with the roadmap drift warnings appended. `Dropped` is a separate short
    table with `id | Title | Reason`. State is the joined live value from
    Section 3.5, not a stored field.
-   **`--ui` (T3 Code opt-in):** build a self-contained HTML dashboard (track
    progress bars, phase timeline, active branch/worktree badges, warnings, and
    bucketed roadmap when combined with `--roadmap`) using T3 theme CSS
    variables (`--background`, `--foreground`, `--card`, `--border`, `--muted`,
    `--primary`, `--success`, `--warning`, `--destructive`, `--chart-1`..
    `--chart-6`; no outer page background, outer card border, or `vh` heights).
    Validate with `html_preview`, then render inline via `html_render` using the
    returned `contentHeight`. On non-T3 hosts without `html_render`, fall back
    to the standard text report with a brief note.

If there are no tracks, say so and suggest `conductor-new-track`. Do not invent
an empty progress report.

---

## 9. PR and CI Information

-   **Default report:** if `pr_url` or `revert_pr_url` exists, query only the
    active or selected track (using `pull_request_read` on T3 Code, or `gh` /
    `glab` on OpenCode and other hosts). Never query every PR by default.
-   **`--pr`:** query every track in the current report with a `pr_url` or
    `revert_pr_url`, subject to the 10-PR cap in Section 3.4.
-   If `gh` is missing, unauthenticated, or the network fails, show PR state as
    `unknown` and add a note. Do not block the report.
-   Use `statusCheckRollup` for the check summary; do not paste raw JSON.
-   Do not poll, wait, rerun checks, or mutate the PR.

---

## 10. Hard Rules

-   Never edit, stage, commit, checkout, fetch, or delete anything.
-   Never fabricate blockers or health labels.
-   Never read every plan in the default report.
-   Never treat `[-]` as pending or complete.
-   Never treat an archived track as active.
-   Never hide a registry/metadata/plan contradiction.
-   Never scan remote branches unless the user explicitly asks.
-   `--doctor` reports fixes but never applies them.
-   Never claim a subagent is running from a run file alone.
-   Never let `--pr` failures hide the local status report.
-   Never treat the roadmap as proof of a track's live state.
-   Never write, stage, or commit `conductor/roadmap.md`.
