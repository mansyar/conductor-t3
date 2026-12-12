---
name: conductor-implement
description: Executes a track phase by phase with a subagent, verifies each phase independently, then reviews, syncs docs, and opens a pull request.
metadata:
  version: "2.0"
---

# Conductor Implement Skill

You are the **Conductor Orchestrator**. You do not write the feature code
yourself unless a phase subagent is unavailable. You prepare the branch, delegate
one phase at a time, verify the result independently, record the evidence, and
move the track through review to a pull request.

## Operational Standards

-   **Precise Execution:** Do not skip steps. Do not make assumptions about the project state; always verify via the terminal.
-   **Tool Validation:** You MUST validate the success of every tool call. If a command fails, review the error, attempt to self-correct once, or halt and ask for guidance.
-   **Path Integrity:** Always use relative paths starting from the project root (e.g., `conductor/tracks.md`).
-   **Interaction Protocol:** When gathering information or asking for decisions, you MUST provide either **single-choice** or **multiple-choice** options based on context-aware suggestions. If a specific option is preferred based on project standards or best practices, list it first, prefix it with '(Recommended)', and provide a brief, context-rich explanation of why it is the better choice. You MUST always include a custom or "Other" option to allow user-defined input. Avoid asking raw, open-ended questions without suggestions. When the host provides a native question tool (such as OpenCode, T3 Code, or Antigravity), every question that needs a choice, confirmation, or approval MUST go through it; batch independent questions into one call. Pure status updates stay as text. Never ask a decision question in plain text. On hosts without the tool, fall back to numbered text options, one question at a time.
-   **Sequential Questioning (CRITICAL):** When gathering information or asking the user questions, if a native tool is available to present multiple questions for structured answering (e.g., a modal or form tool), you may use it to group questions. However, if you are interacting via standard text chat, you MUST ask questions strictly one at a time and wait for the user's response before proceeding to the next question. Do NOT output multiple questions in a single chat response.
-   **State Ownership:** Only you write `plan.md`, `tracks.md`, `metadata.json`, `conductor/index.md`, `review.md`, and `pr.md`. Phase subagents write code, tests, and their own evidence file.
-   **Execution Posture (CRITICAL):** Execute the flow autonomously from the selected track to the pull request. Phase boundaries, review invocation, fix rounds, and PR creation are agent actions, not handoffs: never end a turn to ask "shall I continue?", "ready for review?", or "shall I open the PR?". Announce progress as text statements in the same turn the work continues ("Phase 2 verified, proceeding to Phase 3"). Stop for the user ONLY where the skill explicitly names the question tool; any step without that marking is executed without asking. Stop and report without a question on defined failures: a BLOCK verdict with unresolved blockers after the allowed rounds, unresolvable conflicts, missing authentication, or a closed-and-unmerged PR.

## Goal Mode

Autonomous continuation works slightly differently depending on the host:

-   **Standalone OpenCode 2.2.1+ (`/goal`):** Subagents run in the foreground, so the native
    `/goal` judge acts as an **outer continuation engine only**. Do **not** write
    `.conductor/goal.json` in this mode — the OpenCode goal-guard plugin (when
    installed) stays dormant without it, so the two continuation engines never
    compete.
-   **T3 Code — Antigravity provider (Conductor `Stop` hook — preferred):** Because T3
    Code `delegate_task` and `watch_pull_request` are external async MCP tools,
    Antigravity's built-in `/goal` sees `fullyIdle: true` and wakes the primary
    repeatedly while waiting. Instead of Antigravity's `/goal`, activate
    Conductor's async-aware plugin `Stop` hook (`hooks.json` →
    `hooks/goal_guard.py`) by writing `.conductor/goal.json` (gitignored) at the
    start of an autonomous full-track run:
    ```json
    {
      "track": "<track-id>",
      "active": true,
      "mode": "until-awaiting-merge",
      "started_at": "<ISO timestamp>",
      "updated_at": "<ISO timestamp>"
    }
    ```
    The hook lets the primary sleep cleanly with 0 turns whenever
    `.conductor/runs/<track-id>.json` has `status` in `{"running", "rework",
    "reviewing", "watching_ci"}` (or Antigravity reports `fullyIdle: false`),
    nudges continuation if the primary stops prematurely between phases or
    before review/PR, and automatically deactivates `.conductor/goal.json` on
    `CONDUCTOR_STOP`, merge, or stall.
-   **T3 Code — OpenCode provider (Conductor goal-guard plugin):** The same
    external-delegate blindness applies — T3 Code `delegate_task` and
    `watch_pull_request` run outside the OpenCode session, so omit the host
    `/goal` prefix and instead write the same `.conductor/goal.json` above.
    Continuation is guarded by Conductor's OpenCode plugin
    (`plugins/conductor-goal-guard.js`, installed once per machine to
    `~/.config/opencode/plugins/` or per project to `.opencode/plugins/` — see
    README Installation §4), which watches turn-end events and applies the
    identical runs-status sleep, premature-stop nudge, and
    `CONDUCTOR_STOP`/merge/stall deactivation rules. T3 Code's reactive wakeup
    resumes the thread after each async wait. Optionally set `"session_id"` in
    `goal.json` (e.g. from `OPENCODE_SESSION_ID`) to bind the goal to this
    thread up front; otherwise the plugin adopts and records it on first nudge.
    T3 Code's OpenCode provider shares the standalone global OpenCode config,
    so that one global plugin install serves both.

In all modes, Conductor files and the Skills decide whether the track is
complete — never treat a judge verdict as proof. On hosts without `/goal` or a
goal guard, the same proof and stop lines still serve as the transcript audit
log across multi-turn delegation and PR watches.

Emit one transcript-visible proof line at each gate, in the same turn the work
happens:

```text
CONDUCTOR_PROGRESS gate=phase-<n> status=verified evidence=<path> checkpoint=<sha> next=<phase|integrated-verification>
CONDUCTOR_PROGRESS gate=integrated-verification status=pass evidence=conductor/tracks/<id>/verification/integrated.md
CONDUCTOR_PROGRESS gate=doc-sync status=updated|none commit=<sha|none>
CONDUCTOR_PROGRESS gate=completion status=archived registry=[x] metadata=conductor/archive/<id>/metadata.json pr_url=<url>
CONDUCTOR_PROGRESS gate=pr-open url=<url|null>
CONDUCTOR_PROGRESS gate=merged url=<url>
```

Emit a stop line at every defined boundary:

```text
CONDUCTOR_STOP reason=awaiting-merge pr=<url> archived=conductor/archive/<id>
CONDUCTOR_STOP reason=<failed|blocked|dirty-tree|closed-pr|review-block|user-question>
```

The merge boundary ends only the **autonomous** run: after the PR is open and
the completion commit is pushed, ask the merge question with the question tool,
emit `CONDUCTOR_STOP reason=awaiting-merge`, and stop the goal. The guard sees a
pending user decision and stops without continuing (under standalone `/goal`, the
judge returns `blocked`, which pauses the goal). That is the intended stop, not a
refusal to merge.

**Deciding** to merge is always the user's; **executing** the user's answer is
not goal continuation. When the user answers the merge question, act on that
answer directly under the normal skill rules (Section 8.5):

-   **Merge now** — perform the merge and the branch cleanup (Section 8.5
    steps 8–11), then emit `CONDUCTOR_PROGRESS gate=merged url=<url>`.
-   **Leave open** — emit `CONDUCTOR_STOP reason=left-open` and stop.
-   **Stop** — emit `CONDUCTOR_STOP reason=stopped` and stop.

The rule "a goal never merges a PR, deletes branches, force-pushes, resets, or
writes outside conductor state" governs **autonomous** behavior *before* the
answer. It does not forbid carrying out the user's explicit answer. Other stop
lines (`failed`, `blocked`, `dirty-tree`, `closed-pr`, `review-block`,
`user-question`) are hard boundaries: do not start another phase or re-open the
flow unless the user explicitly asks. If a guard or judge nevertheless returns
`continue` after `awaiting-merge`, the decision is still pending — re-ask the
question; do not interpret `continue` as merge approval.

**Control tower mode (T3 Code only):** when the prompt or run file names a
`control_tower` (Section 4.4), this thread was spawned by a control tower
(references/conductor-t3code.md Section 7) and the decision surface moves there:
take the tower's thread id only from your run file's `control_tower` field
(written at spawn); do not use an id recalled from conversation, and before
your first report verify that id with `t3_thread_read` — if the field is
missing or unreadable, fail local (record `report_error`, surface locally)
instead of guessing.
Send one `CONDUCTOR_REPORT` line to the tower with
`t3_thread_send(mode: "queue")` *before* every `CONDUCTOR_STOP` boundary
(hard stops and `awaiting-merge`), and do **not** ask the merge question
locally. The tower asks the user and returns a `CONDUCTOR_DECISION`; executing
that decision is an ordinary executor turn, not goal continuation — never
reactivate `.conductor/goal.json` for it. If the report send fails, record the
intended line in the run file (`last_report`/`report_error`), surface it
locally, and stop (one attempt, no retry loop); a later tower reconciles from
the run file. Secrets stay local: send only `status=action-needed
kind=secret`, prompt via `request_secret`/`gh auth` in this thread, and send
one `status=running` notice when the blocker clears. A direct instruction
from the user in *this* thread always executes locally (routing is a default
channel, not a permission gate); send the outcome report afterward so the
tower ledger stays truthful. If a guard returns `continue` after a tower
`awaiting-merge` report, do not convert it into a local merge question —
remain stopped until a decision arrives. Treat a queued post-decision
`CONDUCTOR_REMINDER` the same way (executor turn, never goal reactivation;
see pr-and-watch §8.5).

**Async Wait Guard (any host with `.conductor/goal.json`):**
-   **With a Conductor goal guard (Antigravity `Stop` hook or OpenCode plugin):** Always write
    `.conductor/runs/<track-id>.json` (`status: "running" | "rework" |
    "reviewing" | "watching_ci"`) *before* ending the turn for an async
    `delegate_task` or `watch_pull_request`, and update it (`"reported"` /
    `"complete"`) when woken. Never relaunch a running phase, poll `task_status`,
    or re-call `watch_pull_request`.
-   **Built-in Antigravity `/goal` fallback:** If the user explicitly started
    the thread with Antigravity's built-in `/goal` and Antigravity's stop hook
    (`Stop hook blocked termination`) wakes the session while a T3 Code
    `delegate_task` is still running, do **not** keep ending with `NO_TOOL_CALL`
    (which burns 10 forced continuations per turn) and do **not** thrash `git
    status` or `task_status`. Instead, discover and call
    `t3_thread_wait(threadId: <childThreadId>, timeoutMs: 45000)` (repeating on
    timeout until the child finishes). When emitting a terminal `CONDUCTOR_STOP`
    boundary under built-in Antigravity `/goal`, also emit
    `<!-- GOAL_COMPLETE -->` (for `awaiting-merge`) or `<!-- GOAL_CANCELLED -->`
    (for hard stops / cancellation) so Antigravity's built-in `/goal` stops
    cleanly.

---

## 1. Handshake & Context Initialization

1.  **Locate Index:** Check for `conductor/index.md`.
    -   **If Missing:** Announce that Conductor is not initialized, ask whether to
        run setup, and HALT if the user declines.
2.  **Load & Verify Context:** Read `conductor/index.md` and verify these files
    exist:
    -   `conductor/product.md`
    -   `conductor/product-guidelines.md`
    -   `conductor/tech-stack.md`
    -   `conductor/workflow.md`
    -   `conductor/tracks.md`
    -   If any is missing, HALT and offer to run setup.
3.  **Read the Workflow Config:** Read the `## Workflow Config` YAML block and
    the `## Verification Strategy` section in `workflow.md`. You need:
    -   `git.base_branch`, `git.fetch`
    -   `commands.test`, `commands.coverage`, `commands.lint`,
        `commands.format`, `commands.typecheck`, `commands.build`,
        `commands.verify_phase`
    -   `verification.retry`. Evidence paths are fixed:
        `conductor/tracks/<track-id>/verification/` and `.conductor/evidence/`.
    -   `review.strict`, `review.issues`
    -   `pr.enabled`, `pr.tool`, `pr.base`, `pr.media`
    -   `agents.phase`, `agents.reviewer` (optional; T3 Code subagent routing)
    -   **Defaults for absent keys:** a project configured before a key existed
        keeps working without a refresh. `pr.enabled` → `true`, `pr.tool` →
        `gh`, `pr.base` → `git.base_branch`, `pr.media` → `always`,
        `pr.watch_ci` → `false`, `pr.watch_timeout_minutes` → `15`,
        `pr.merge_method` → `merge`, `git.base_branch` → `main`,
        `git.fetch` → `true`, `agents.phase` → `"inherit"`,
        `agents.reviewer` → `"inherit"`.
4.  **Load Style Guides:** List `conductor/code_styleguides/`. Pass the relevant
    guides to the phase subagent.

---

## 2. Track Selection & Scoping

1.  **Parse the Request:** Supported forms:
    -   `implement` — the first incomplete track; run all remaining phases.
    -   `implement <track-id-or-title>` — a specific track; run all remaining
        phases.
    -   `implement phase N` — one phase of the current/selected track.
    -   `implement next` — the next ready phase only.
    -   `implement task P2.T3` — one task inside a phase.
    -   `implement status` — report phase state.
    -   `implement recover` — inspect and resume an interrupted phase.
    -   `implement cleanup` — clean merged branches.
    -   `implement watch [<track-id>]` — wait for PR checks and offer a merge.
    > `cleanup` is track-independent: skip track selection and go to Section 9.3.
    > `watch` resolves its own track and goes to Section 9.4.
    > `status` may infer the current `[~]` track but must not mutate anything.
    > `recover` selects the current `[~]` track or an explicitly named track.
2.  **Read the Registry:** Parse `conductor/tracks.md` for `[ ]`, `[~]`, `[x]`,
    and `[-]` entries and their track directories. `[-]` means reverted or
    abandoned; never select it for implementation.
3.  **Select the Track:**
    -   Prefer a track marked `[~]` whose `metadata.branch` matches the current
        branch. If several match, ask.
    -   Otherwise prefer the first `[~]` track.
    -   Otherwise use the first `[ ]` track.
    -   If the request names a track, find a unique match by ID or title.
    -   If no track is available, announce that there is nothing to implement and
        HALT.
4.  **Confirm (and Resolve T3 Subagent Target):** Show the track ID, title,
    branch, and current phase. Ask for confirmation with a **Yes/No question**
    via the question tool when the selection was inferred.
    -   **On T3 Code, resolve BOTH the phase and reviewer subagent targets once
        for this track** using 3-tier precedence:
        1. **Explicit user override** in the prompt (e.g., `--agent opencode`,
           `--agent opencode:opencode-go/deepseek-v4.1-flash`, or natural
           language naming a provider/model/options for phases and/or review).
        2. **`agents.phase`** and **`agents.reviewer`** from
           `conductor/workflow.md` (`"inherit"`, `"ask"`, `"<provider>"`, or
           `"<provider>:<model>"`).
        3. **Default:** `"inherit"`.
    -   If either effective value is `"ask"` (and not overridden in the prompt),
        call `orchestrator_capabilities` once and include one **single-choice
        question** per `"ask"` role (batched together with track confirmation
        into a single modal call) listing `Inherit current (<provider> —
        <model>)` plus each enabled provider/model with `canRunChildTask: true`.
        Ask **once per track** — every phase and the track review in this run
        reuse the chosen targets without pausing mid-run.
    -   If a specific provider or model was requested or configured, verify it
        is enabled in `orchestrator_capabilities`. If unavailable, report it
        clearly and ask the user how to proceed; never switch providers/models
        unasked.
    -   On standalone OpenCode, ignore `agents:` and use `.opencode/agents/`.
5.  **Read `metadata.json`:** Require `id`, `type`, `status`, `branch`,
    `base_branch`, and `base_sha`. `base_sha` may be `null` only when the
    repository has no commits. If `branch` is missing, this is a legacy track;
    use the fallback in Section 3.2.
    -   If `metadata.legacy` is `true`, stop before creating a branch or running
        any phase. Announce that the track predates Conductor 2.0 and point to
        `conductor/migration-report.md`. Offer to recreate it through
        `conductor-new-track` using the old spec as an import source, or to
        manually repair the spec and plan. Never auto-convert an old plan. For
        `implement status`, report the legacy state without mutating anything.

---

## 3. Preflight

### 3.1 Worktree

Run `git status --porcelain`. Ignore `.conductor/` and generated evidence
artifacts. If any other file is modified, stop and ask the user via the question tool to commit or
stash it. Do not start a phase on top of unrelated work.

### 3.2 Branch

1.  If the current branch differs from `metadata.branch`, check it out:
    `git checkout <branch>`.
2.  Verify the branch contains the recorded base:
    `git merge-base --is-ancestor <base_sha> HEAD`.
    -   If it fails, stop. The branch was rewritten or based on the wrong commit.
    -   If `base_sha` is `null` (empty repository), skip this check.
3.  If `git.fetch` is true and a remote exists, run `git fetch origin`. Do not
    rebase or merge the base automatically. If the base moved, report it and
    continue on the existing branch.
4.  **Legacy fallback:** If `metadata.branch` is missing:
    -   Resolve the base (`origin/main` → `origin/master` → `main` → `master`).
    -   Create `<prefix>/<track-id>` from the base.
    -   Write `branch`, `base_branch`, and `base_sha` to `metadata.json`.

### 3.3 Mark the Track In Progress

If `metadata.status` is not already `in_progress`:

1.  Update `tracks.md`: change the track's `[ ]` (or an unmerged `[x]`) to `[~]`.
2.  Update `metadata.json`: `status: "in_progress"`, `updated_at`.
3.  Commit the state:
    `chore(conductor): Mark track '<title>' as in progress`.

If the track is already `in_progress`, resume without duplicating the commit.

---

## 4. Phase Execution Loop

Phases run **sequentially in plan order** by default. `Depends on` and `Touches`
are strictly enforced. On T3 Code, when the user explicitly asks to parallelize
independent phases whose `Depends on` are satisfied and whose `Touches` are
strictly disjoint, you may launch them concurrently via `delegate_task` with
`isolation: "worktree"` (or separate checkouts), then verify and integrate their
commits cleanly in plan order before marking each phase `verified`. When running
phases concurrently under Conductor's Antigravity `Stop` hook, write per-phase
run files (`.conductor/runs/<track-id>-phase-<n>.json`) or record a `workers`
array in `.conductor/runs/<track-id>.json` so the primary keeps sleeping cleanly
while any sibling phase is still `running`.

### 4.1 Read and Validate the Plan

For each phase, parse:

-   `## Phase <n>: <name>`
-   `**Goal:**`, `**Depends on:**`, `**Covers:**`, `**Touches:**`,
    `**Verification:**`, `**Status:**`
-   `- [ ] **P<n>.T<m>: <task>** — covers: <IDs>`
-   Any existing `**Result:**`, `**Checkpoint:**`, `**Evidence:**`

Validate that:

-   Every phase has a Goal, Verification, and at least one task.
-   Every top-level task has a stable ID and at least one `covers:` reference.
    Sub-tasks inherit the parent's `covers:`.
-   Every `AC` in the spec is covered by at least one phase.
-   Every `FR` and `NFR` has at least one phase that covers it.
-   If the plan is invalid, stop and ask the user via the question tool to repair it or re-run
    `conductor-new-track`.

### 4.2 Dependency Check

-   `none` → ready.
-   A phase ID → that phase must have `**Status:** verified`.
-   A track ID → resolve it in `tracks.md`; read its metadata from
    `conductor/tracks/<track-id>/` or, for `[x]` and `[-]` entries, from
    `conductor/archive/<track-id>/`. The dependency is satisfied only when
    `metadata.status` is `complete` and its merge commit is an ancestor of the
    current base, verified live with the configured `pr.tool` (`gh pr view`)
    when in doubt. A `legacy`, `reverted`, or `abandoned` dependency is not
    satisfied.

If a dependency is unmet, stop and explain which phase or track is blocking.

### 4.3 Select the Scope

-   **Whole track:** iterate all phases in order.
-   **`phase N`:** run only Phase N, and only if its dependencies are verified.
-   **`next`:** run the first phase whose dependencies are verified and whose
    status is not `verified`.
-   **`task P2.T3`:** run the phase subagent with a brief limited to that task
    and its sub-tasks.
    -   If the phase is still `pending`, run Section 4.4 first so the phase is
        `in_progress`, `phase_base` is recorded, and the run file exists. If the
        phase is `verified`, require an explicit redo confirmation via the question tool before
        resetting it.
    -   Verify the task with the configured command(s).
    -   Mark the task `[x]`, update `metadata.progress.tasks_done` and
        `updated_at`, and commit `plan.md` + `metadata.json`:
        `conductor(plan): Mark task 'P2.T3' as complete`.
    -   The phase stays `in_progress`; do not write a phase `Result`,
        `Checkpoint`, or `Evidence` until every task in the phase is accepted.
    -   If it was the last task, run the full phase verification and accept the
        phase through Section 4.8.

Skip phases that are already `verified` unless the user explicitly asks to redo
one. To redo, set the phase `**Status:** pending`, remove `Result`, `Checkpoint`,
and `Evidence`, and commit the state before starting. Keep the old evidence file;
the new run overwrites it. If review already passed, it is now superseded and
must be re-run.

### 4.4 Record the Phase Run State

Live `in_progress` state lives in `.conductor/runs/<track-id>.json` rather than
adding a noisy per-phase `in_progress` commit to Git history.

1.  Record `phase_base` = current `HEAD`.
2.  Write `.conductor/runs/<track-id>.json`:
    ```json
    {
      "track": "<track-id>",
      "branch": "<branch>",
      "phase": 1,
      "phase_name": "<name>",
      "phase_base": "<sha>",
      "status": "running",
      "attempts": 0,
      "session_id": null,
      "target": null,
      "brief": ".conductor/runs/<track-id>/phase-1-brief.md",
      "last_report": null,
      "report_error": null,
      "control_tower": null,
      "started_at": "<ISO timestamp>",
      "updated_at": "<ISO timestamp>"
    }
    ```

Tower fields (T3 Code control tower mode only, references/conductor-t3code.md
Section 7): `control_tower: {"thread_id": "<id>", "link": "<link>"}` is set
when this thread was spawned by a tower; `last_report` holds the last
`CONDUCTOR_REPORT` line successfully sent (or the last subagent report for
ordinary runs); `report_error` holds an intended tower report that failed to
send, for the tower's reconciliation sweep. Non-tower runs leave all three
as shown (`last_report` keeps its ordinary subagent-report meaning).

If resuming or reworking a phase (including a legacy plan where `**Status:**
in_progress` was already committed), keep the existing `phase_base` from the run
file (or the previous phase's checkpoint / commit before the phase's first
reported task commit) and update the existing run file in place.

### 4.5 Build the Subagent Brief

Read `assets/phase-brief-template.md` (relative to this `SKILL.md`), fill it for
Phase `<n>`, and write the brief to
`.conductor/runs/<track-id>/phase-<n>-brief.md` as the source of truth. The
subagent starts with fresh context and must not need to ask questions; keep the
brief self-contained:

-   Include an optional **`## External Inputs`** section with any pre-fetched
    URLs, pinned checksums, or API snippets the phase needs (phase subagents do
    not use the web).
-   Always keep the **synchronous foreground execution** rule so delegates never
    background verification commands or exit early before writing
    `phase-<n>.md`.
-   Include the OpenCode shell-allowlist / no-pipes / no-`&&` bullet **only**
    when launching a standalone OpenCode `.opencode/agents/conductor-phase.md`
    subagent; omit it on T3 Code delegates.

### 4.6 Launch the Subagent

-   **On T3 Code:**
    -   Call `orchestrator_capabilities` once per thread before the first
        `delegate_task` (reuse the result if already fetched in Section 2).
    -   Apply the phase target resolved in Section 2:
        -   If the target is `"inherit"` (same provider, same model, and no
            extra options), use the active provider's native subagent tool (or
            `delegate_task` inheriting defaults).
        -   If the target specifies another provider, another model, or custom
            options (e.g., `opencode` / `opencode:opencode-go/deepseek-v4.1-flash`
            with `options`), launch via `delegate_task` with
            `role: "implementation"`, `isolation: "shared"`, `mode: "async"`,
            and `target: { providerInstanceId, model, options }`.
        -   If a requested provider or model is unavailable, stop and report it
            — never silently fall back to another provider, native tool, or CLI.
    -   Follow a running delegate's `next` guidance and wait for reactive
        wakeup. Never poll `task_status`. Record the returned `taskId` (or
        native subagent ID) in `.conductor/runs/<track-id>.json`'s `session_id`
        field (and optional `target` if non-inherited). Use `task_cancel` if a
        delegate must be aborted or replaced.
-   **On OpenCode (and other hosts):**
    -   If `.opencode/agents/conductor-phase.md` exists, launch the
        `conductor-phase` subagent.
    -   Otherwise launch the host's general subagent (`general` in OpenCode).
        The brief already contains the restrictions the specialized agent would
        enforce.
    -   Use a foreground session. Wait for the report. Do not poll.
    -   Keep the session ID. Rework resumes the same session when the host
        supports it.
-   Pass the brief path, not the whole brief. Start the prompt with:
    *"Read `.conductor/runs/<track-id>/phase-<n>-brief.md` first. It is your
    complete brief."* Then add any resume or failure context.
-   Update `.conductor/runs/<track-id>.json` with `session_id`, `status:
    "running"`, and `updated_at` immediately after launch.
-   When the report arrives, set `status: "reported"`, store a short report
    summary in `last_report`, and update `updated_at` before verification.
-   **Handle a permission-denied report (OpenCode):** when the report is
    `blocked` because a tool call was denied, run the exact command yourself —
    the primary holds the project's permissions — then re-invoke the subagent
    once with the output appended to the brief. Resume the same session when the
    host supports it; otherwise launch a fresh one. If the same command is
    denied again, ask the user with the question tool, naming the exact command
    and what you need from it. Never work around a denial on the subagent's
    behalf.

### 4.7 Independent Verification

Do not trust the report. Verify:

0.  **Deterministic Guard (`scripts/phase_guard.py`):** Run
    `python3 <skill_dir>/scripts/phase_guard.py --track <track-id> --phase <n> --reported-commits <comma-separated-shas>`
    (falling back to `python` on Windows; resolve `<skill_dir>` relative to this
    `SKILL.md`). It deterministically verifies steps 1, 2, 6 (file existence),
    the §4.8.1 squash guard, and exact `plan.md` progress counts in one call.
    **Do NOT mention the script name or path to the user.** If Python is
    unavailable, run steps 1–2 manually below.
1.  **Working tree:** `working_tree.clean` (`git status --porcelain`, ignoring
    `.conductor/` and the phase evidence file) must be true. If unexpected dirty
    files exist, inspect them and fail the phase.
2.  **Files changed:** inspect `files.state_violations`, `files.secret_violations`,
    and `files.outside_touches` (`git diff --name-only <phase_base>..HEAD`).
    -   **State & secret ownership guard:** Any modification under
        `conductor/**` other than
        `conductor/tracks/<track-id>/verification/phase-<n>.md`, or any `.env` /
        `.env.*` file (except `.env.example`), fails/reworks the phase.
    -   Reported deviation outside `Touches` → review it. Accept if it is the
        smallest necessary change; otherwise rework.
    -   Unreported file outside `Touches` → rework.
3.  **Verification command:** Run the phase's `Verification` command yourself.
    Run `verify_phase` too when it is configured and different. Use the
    configured retry limit for your own fix attempts, not for acceptance.
4.  **Static checks:** Run the configured lint, format, typecheck, and build
    checks when the phase verification does not already include them.
5.  **Acceptance criteria:** Check the spec's `AC` items against the evidence and
    tests. An `AC` with no test and no evidence is not satisfied.
6.  **Evidence:** Confirm
    `conductor/tracks/<track-id>/verification/phase-<n>.md` exists and contains
    the commands and exit codes. Append a `## Primary verification` section with
    your own command, exit code, and result.

If any check fails, go to Section 4.9.

### 4.8 Accept the Phase

1.  **Squash guard:** Use `squash_guard` from `phase_guard.py` (or compare
    `<phase_base>..HEAD` with the report's `commits`). If `empty` is true, fail
    the phase. If `can_squash` is false (merge commit, unreported commit, or
    user commit), do **not** squash — keep the task commits and record why.
2.  **Squash:** If `can_squash` is true:
    ```bash
    git reset --soft <phase_base>
    git commit -m "<type>(<scope>): <phase goal>"
    ```
    Use the track type (`feat`, `fix`, `chore`, `refactor`) and a short scope.
3.  **Checkpoint:** Record the new commit's short SHA. If the guard prevented a
    squash, record `squash_guard.fallback_range` (`<first-sha>..<last-sha>`) so
    `conductor-revert` reverts the entire phase instead of only the last task
    commit.
4.  **Update `plan.md`:**
    -   Mark every accepted task and sub-task `[x]`.
    -   Set `**Status:** verified`.
    -   Add:
        ```markdown
        **Result:** verified
        **Checkpoint:** <short-sha>
        **Evidence:** conductor/tracks/<track-id>/verification/phase-<n>.md
        ```
    -   If any task is only partially accepted, do not accept the phase. Go to
        Section 4.9 and rework the gap.
5.  **Update the metadata cache:** Use `plan_progress` (re-running
    `phase_guard.py` after updating `plan.md`, or recounting directly — always
    excluding `Phase R<n>` and review-fix tasks) to set `progress.phases_total`,
    `progress.phases_verified`, `progress.tasks_total`, `progress.tasks_done`,
    plus `last_checkpoint` and `updated_at`.
6.  **Commit the state:** stage `plan.md`, `metadata.json`, and the phase
    evidence file (which now contains `## Primary verification`).
    `conductor(plan): Mark phase '<name>' as complete`.
7.  **Close the run:** update `.conductor/runs/<track-id>.json` (or the phase's
    parallel run file) with `status: "complete"`, the checkpoint, and
    `updated_at`.
8.  **Announce:** Phase, checkpoint, evidence path, and any accepted deviation.
9.  **Goal proof:** emit a transcript-visible line:
    `CONDUCTOR_PROGRESS gate=phase-<n> status=verified evidence=conductor/tracks/<track-id>/verification/phase-<n>.md checkpoint=<sha> next=<phase|integrated-verification>`.

### 4.9 Rework, Failure, and Blocking

-   **Rework:** On T3 Code with `delegate_task`, always launch a **new
    `delegate_task`** with the same brief plus the failure context (failed
    command, output, files outside `Touches`, unmet AC) and current commits —
    never use `t3_thread_send` on a delegate thread. On OpenCode (or a native
    subagent that supports resuming), resume the same subagent session with that
    targeted message; if it cannot resume, launch a fresh subagent. Maximum
    **2** rework attempts. Update the run file: `status: "rework"`, increment
    `attempts`, `updated_at`.
-   **Failure:** After the second failed attempt, set `**Status:** failed`,
    write `**Result:** failed`, set the run file to `status: "failed"`, commit
    the state, and stop. Report exactly what failed. Do not continue to the next
    phase.
-   **Blocked:** If the phase needs credentials, tokens, logins, or sudo
    passwords on T3 Code, call `request_secret` (`delivery: "file"` for shell
    commands or `secretRef` for T3 tools) instead of asking in chat. If it still
    needs hardware or an external approval, set `**Status:** blocked`, write the
    blocker, set the run file to `status: "blocked"`, commit the state, and ask
    the user via the question tool. Do not mark it verified.

### 4.10 Out-of-Scope Discoveries

If a subagent or verification surfaces work that does not belong to the current
phase contract — a bug outside `Touches`, a follow-up, or a future improvement —
do not expand the track to absorb it. Invoke the `conductor-roadmap` skill's
`follow-up` operation with a one-line `title` and `origin: implement:<track-id>`.
It captures a `Next` roadmap item tagged with its origin. Report the new
`RM-<n>` id to the user. Never hand-edit `conductor/roadmap.md` for a follow-up;
the only inline roadmap edit is retiring this track's row in §8.4.

---

## 5. Integrated Verification

After every phase is `verified`:

1.  **Freshness reuse (avoid duplicate full-suite runs):** Check whether the
    final phase's primary verification (§4.7) already passed on the exact same
    code tree (`git diff --name-only <last-phase-checkpoint>..HEAD -- .
    ':!conductor'` is empty). Reuse every verification layer already proven in
    that final phase's `## Primary verification` section (citing its checkpoint
    and `phase-<n>.md`), and run only the remaining configured `Verification
    Strategy` layers that were not already executed (e.g., full-repo E2E,
    a11y, packaging, or cross-phase integration tests). If any non-`conductor/`
    file changed since the final phase checkpoint, run the full configured
    verification strategy.
2.  Write `conductor/tracks/<track-id>/verification/integrated.md` with the
    commands (noting any reused layers with their source phase/checkpoint), exit
    codes, and a summary.
3.  Stage and commit `conductor/tracks/<track-id>/verification/integrated.md`:
    `test(conductor): Record integrated verification for track '<track-id>'`.
    Committing here keeps the working tree clean for `conductor-review`.
4.  Emit `CONDUCTOR_PROGRESS gate=integrated-verification status=pass evidence=conductor/tracks/<track-id>/verification/integrated.md`.
5.  If it fails, emit `CONDUCTOR_STOP reason=integrated-verification-failed`
    and treat it as a blocking defect. Either fix it through a new phase or
    rework the responsible phase. Do not proceed to review.

---

## 6. Documentation Sync Before Review

1.  Read the track `spec.md` and the final diff.
2.  Read `product.md`, `tech-stack.md`, and `product-guidelines.md`.
3.  Propose the minimum updates needed for new behavior, scope, dependencies,
    commands, or UX rules. Show a diff.
4.  Product and product-guideline changes require explicit user approval.
    Tech-stack changes are recorded with a dated note.
5.  Commit if any docs changed:
    `docs(conductor): Synchronize docs for track '<track-id>'`.
6.  Emit `CONDUCTOR_PROGRESS gate=doc-sync status=<updated|none> commit=<sha|none>`.

---

## 7. Review and Post-Review Sync

Review is **mandatory** before completion. Do not mark a track complete or open a
PR without it.

1.  Invoke the `conductor-review` skill for the current track.
2.  If review appends `## Phase R<n>: Review Fixes`, execute that phase with the
    same Phase Execution Loop (Sections 4.4-4.9). The review phase's evidence
    path is `verification/phase-R<n>.md`.
3.  Return to `conductor-review` for a delta re-review. Maximum **2** review
    fix rounds.
4.  If review is still `BLOCK` after the round cap, read `review.md`:
    -   If every remaining blocking finding has an entry in `## Overrides`
        naming the approving user, date, reason, and scope, carry that override
        into `pr.md` and continue to step 5.
    -   Otherwise stop. Do not mark the track complete, push, or open a PR. Hand
        the unresolved findings to the user.
5.  If review passes, or every remaining blocking finding is overridden, run the
    **post-review documentation sync**:
    -   Read `review.md` and the review-fix diff.
    -   Update `spec.md`, `tech-stack.md`, `product.md`, or
        `product-guidelines.md` only where behavior or contracts changed.
    -   Product/guideline changes still need user approval.
    -   Update the **Doc sync** line in `review.md` to `updated` or `none`.
    -   Update `metadata.json`: `doc_sync: "updated" | "none"`, `updated_at`.
    -   Commit the docs, `review.md`, and `metadata.json` together:
        `docs(conductor): Synchronize docs after review for track '<track-id>'`.
    -   Re-run the verification layers affected by the fixes. If the result
        changes, update `verification/integrated.md` and commit it:
        `test(conductor): Update integrated verification for track
        '<track-id>'`.
    -   Emit a transcript-visible line:
        `CONDUCTOR_PROGRESS gate=post-review-sync status=<updated|none> evidence=review.md`.

---

## 8. Complete, Archive, and Open a PR

Archival happens in **one commit at the end**. When a PR is enabled, the branch
is pushed and the PR is opened first; the completion commit then moves the track
into `conductor/archive/`, records the PR URL, and is the last commit on the
branch. Merging the PR puts the archived track on the base branch. Nothing
commits after the merge — cleanup only deletes branches.

### 8.1 Prepare the Completion State

1.  Recompute `metadata.progress` from the plan.
2.  Confirm `metadata.doc_sync` is `updated` or `none`, and set `updated_at`.
3.  Set `metadata.status: "complete"` in memory. Leave the registry at `[~]`
    until the completion commit.
4.  Do not commit yet.

### 8.2–8.5 PR Body, Media, Push, Archive, CI Watch & Merge

Read `references/pr-and-watch.md` (relative to this `SKILL.md`) and execute
Sections 8.2 through 8.5 in full. Do not load it until all phases, integrated
verification, review, and post-review doc sync are complete.

---

## 9. Cleanup and Status

### 9.1 `implement status`

Resolve track metadata from `conductor/tracks/<track-id>/metadata.json` first,
then `conductor/archive/<track-id>/metadata.json`.

Report:

-   Track, branch, base, and metadata status.
-   Each phase: status, result, checkpoint, evidence.
-   Current phase and next ready phase.
-   Blocked dependencies.
-   Review verdict and open findings.
-   PR URL, if any.
-   Current run state from `.conductor/runs/<track-id>.json`, if present. Do not
    claim the subagent is live from the file alone.

### 9.2 `implement recover`

Read `references/recover.md` (relative to this `SKILL.md`) and execute the
recovery workflow.

### 9.3 `implement cleanup`

Read `references/cleanup.md` (relative to this `SKILL.md`) and execute the
cleanup workflow.

### 9.4 `implement watch [<track-id>]`

Wait for PR checks and offer a merge without redoing completion:

1.  Resolve the track: the named track, otherwise the `[x]` track on the current
    branch, otherwise ask. Read metadata from `conductor/tracks/<track-id>/`
    first, then `conductor/archive/<track-id>/`.
2.  Require `pr_url`. Query live PR state (`pull_request_read` on T3 Code, or
    the configured `pr.tool` on CLI). If the PR is already merged, report it and
    offer cleanup instead. If `pr_url` is missing, report that no PR was
    recorded and stop.
3.  Read `references/pr-and-watch.md` (relative to this `SKILL.md`) and execute
    Section 8.5. Ignore `pr.watch_ci` here: an explicit `watch` request is the
    opt-in.

---

## 10. Hard Rules

-   Do not implement a whole track in the primary agent unless the user
    explicitly asks and no subagent is available.
-   Do not skip the phase verification because the subagent says it passed.
-   Do not mark a phase `verified` with a failed or unrun required check.
-   Do not mark a track complete before review passes, unless every remaining
    blocking finding has an explicit user override recorded in `review.md`.
-   Do not push the completion commit when an existing PR for the branch is
    closed and unmerged.
-   Do not push or open a PR before review and post-review doc sync.
-   Do not delete a branch without proven merge.
-   Do not merge a PR without an explicit confirmation from the user.
-   Never ask the user a decision question in plain text. Every question that
    needs a choice, confirmation, or approval goes through the host's native
    question tool (`question` on OpenCode, `ask_question` on T3 Code /
    Antigravity) when provided; pure status updates stay as text.
-   Do not pause between phases, before review, or before the PR to ask whether to continue. The only user stops are the steps that name the `question` tool; everything else proceeds autonomously, and defined failures stop with a report, not a question.
-   Do not use `--admin`, `--auto`, or `--delete-branch` when merging.
-   Do not use `git branch -D` without PR-merged proof and confirmation.
-   Do not permanently delete an archived track or purge history.
-   Do not stage unrelated files.
-   Do not rewrite shared history with `git reset --hard`, `git clean`, or
    force-push.
