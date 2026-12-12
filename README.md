# Conductor for T3 Code (Dual-Host: T3 Code + OpenCode)

**Measure twice, code once.**

Conductor is a set of Agent Skills for **Spec-Driven Development**. It turns an
AI coding agent into a project manager that specifies, plans, implements, reviews,
and ships work through a repeatable protocol.

The lifecycle is:

```text
Setup -> Spec & Plan -> Branch -> Phases -> Evidence -> Review -> PR
```

Conductor is host-agnostic Markdown with identical `conductor/` artifacts across
**T3 Code**, **OpenCode**, **Antigravity**, and **Claude Code**. This repository
builds on [`mansyar/conductor`](https://github.com/mansyar/conductor) to add
first-class **T3 Code** native tool support while preserving 100% compatibility
with standalone OpenCode and existing `conductor/workflow.md` configurations.

### T3 Code Native Capabilities (Auto-Detected)

When running inside T3 Code (`T3CODE_THREAD_ID`, `T3_ACP_MCP_ENDPOINT`, or
`T3_ACP_MCP_CALL`), Conductor automatically maps its workflow onto T3 Code's
native MCP tools while keeping existing `conductor/workflow.md` files and track
artifacts 100% backward-compatible:

-   **Multi-provider delegation & subagent routing:** uses
    `orchestrator_capabilities`, `delegate_task` (`role: "implementation" |
    "review"`), reactive wakeup (no polling), fresh delegates on
    rework/re-review, and `task_cancel`. Choose which provider/model runs
    phases or reviews via 3-tier precedence:
    1. **Per-run override** in your prompt (e.g., *"implement this track using
       `opencode` (`opencode-go/deepseek-v4.1-flash`)"*).
    2. **Optional `agents:` block** in `conductor/workflow.md`:
       ```yaml
       agents:
         phase: "ask"        # "inherit" (default) | "ask" | "<provider>" | "<provider>:<model>"
         reviewer: "inherit" # "inherit" (default) | "ask" | "<provider>" | "<provider>:<model>"
       ```
       (`"ask"` prompts once per track with live enabled providers/models;
       standalone OpenCode ignores `agents:` and keeps `.opencode/agents/`.)
    3. **Default:** `"inherit"` (existing projects need no refresh).
-   **Native PR, CI watch & issue linking:** prefers `pull_request_create`,
    `pull_request_read`, `pull_request_update`, `pull_request_merge`
    (race-safe via `expectedHeadSha`), event-driven `watch_pull_request` +
    `ci_logs` + `unwatch_pull_request`, `link_pull_request` (when falling back
    to `gh --attach`), and `link_issue`.
-   **Shared browser media capture:** captures visual track demos via
    `preview_open`, `preview_snapshot`, `preview_recording_start/stop`, and
    `t3_preview_close` when `pr.media` is enabled.
-   **Opt-in inline dashboards (`--ui`):** `conductor-status --ui` and
    `conductor-roadmap --ui` render T3-themed HTML dashboards via
    `html_preview` → `html_render` (standard Markdown stays the default).
-   **Worktree, thread & secret integration:** inspects `t3_worktree_status` /
    `t3_worktree_list` / `t3_thread_list`, offers **Start in a new thread / new
    worktree thread** at `conductor-new-track` handoff via `t3_thread_launch`,
    offers `t3_thread_organize("settle")` during cleanup, optionally syncs
    project scripts via `t3_project_update`, and requests credentials safely
    via `request_secret`.
-   **Optional control tower (multi-thread dispatch):** an explicitly declared,
    long-lived project-root thread mints tracks and arbitrates decisions while
    each track runs in its own implementation thread (spawned via
    `t3_thread_launch`, reporting back via `t3_thread_send`). Off by default;
    see *Control tower mode* under Usage.

--------------------------------------------------------------------------------

## What changed in this fork

This fork replaces the original prose-heavy, manual-checkpoint workflow with a
branch-and-evidence workflow:

-   **Setup interviews to coverage.** Product, tech-stack, and product-guideline
    interviews continue until every checklist dimension is answered or recorded
    as an assumption. Setup no longer stops after one round.
-   **Safe upgrade from 1.x.** Setup detects legacy artifacts, backs them up,
    regenerates the workflow, merges the index, and marks incompatible tracks
    `legacy` instead of silently running them.
-   **One branch per track.** `feat/<track-id>`, `fix/<track-id>`,
    `chore/<track-id>`, or `refactor/<track-id>`, based on `origin/main`,
    `origin/master`, `main`, or `master`.
-   **Stable spec and plan IDs.** Requirements are `FR-1`, `NFR-1`, and `AC-1`;
    tasks are `P1.T1`. Review can trace a requirement to a task and a test.
-   **Phase subagents.** The primary agent orchestrates. A `conductor-phase`
    subagent executes one phase, commits task-level work, and writes an evidence
    file. The primary independently re-runs verification and accepts, reworks, or
    blocks the phase.
-   **Evidence, not manual prompts.** Each phase writes
    `conductor/tracks/<id>/verification/phase-<n>.md`. The old "please verify this
    manually" checkpoint is gone.
-   **Review is mandatory before shipping.** A read-only reviewer checks
    requirements, plan compliance, style, tests, and security. Fixable findings
    become a `Review Fixes` phase; unresolved work becomes a GitHub issue.
-   **Status is factual and branch-aware.** No invented "On Track" or "Behind
    Schedule" labels. It reports state, progress, dependencies, review, PR, and
    drift.
-   **Revert is safe.** Phase reverts use checkpoints. Unmerged tracks are undone
    by deleting the branch. Merged tracks are undone by a reviewed revert PR.
    There is no hard reset and no task-level revert.
-   **Recovery, not guesswork.** Phase run state and briefs live under
    `.conductor/runs/`. `conductor-implement recover` inspects an interrupted
    phase, and `conductor-status --doctor` checks the environment without
    changing it.
-   **PR and CI visibility.** `conductor-status --pr` shows PR state, mergeability,
    review decision, and checks without polling.
-   **A forward-looking roadmap.** `conductor/roadmap.md` captures ideas and
    follow-ups in Now / Next / Later buckets. Entries store intent only;
    `conductor-status --roadmap` joins them to live track state and reports
    drift, and completed items are retired from the roadmap on merge.
-   **Optional control tower.** On T3 Code, one declared root thread can
    dispatch tracks into per-track implementation threads, relay blockers and
    merge decisions, and keep spawning while earlier tracks run — without the
    tower ever implementing or touching another thread's worktree. Off by
    default and dormant everywhere else.
-   **No git notes.** Task summaries live in the plan and the evidence files.

--------------------------------------------------------------------------------

## Installation

### 1. T3 Code (Recommended)

Install the skills into the portable `.agents/skills/` directory shared across
T3 Code providers (Claude, Codex, OpenCode, Antigravity, etc.):

-   **Project-local (works for every T3 Code provider, including Antigravity):**
    copy or symlink `skills/conductor-*` into `.agents/skills/` in the project
    root (every adapter-referencing skill bundles its own
    `references/conductor-t3code.md` copy, so OpenCode/T3 providers resolve it
    without extra wiring; also copy `rules/conductor_t3code.md` into
    `.agents/rules/` when you want Antigravity's auto-rule discovery).
-   **OpenCode provider (no isolation, no extra wiring):** T3 Code's OpenCode
    provider uses your real global OpenCode config (`~/.config/opencode/`,
    shared with standalone OpenCode) — the `~/.agents/skills` junctions above
    (OpenCode also discovers `~/.agents/skills` and `~/.claude/skills`) plus
    the §4 goal-guard plugin install are all it needs. Unlike Antigravity,
    there is no per-provider isolated config dir to wire.
-   **Global (Windows PowerShell):**
    ```powershell
    $repo = (Get-Location).Path

    # Portable global skills directory (Codex / OpenCode / shared tools)
    New-Item -ItemType Directory -Force "$HOME\.agents\skills" | Out-Null
    Get-ChildItem "$repo\skills" -Directory | ForEach-Object {
      $dst = Join-Path "$HOME\.agents\skills" $_.Name
      if (-not (Test-Path $dst)) { New-Item -ItemType Junction -Path $dst -Target $_.FullName | Out-Null }
    }

    # Antigravity global skills + plugin (T3 Code syncs config\skills -> ~/.gemini/config/skills)
    New-Item -ItemType Directory -Force "$HOME\.gemini\config\skills", "$HOME\.gemini\config\plugins" | Out-Null
    Get-ChildItem "$repo\skills" -Directory | ForEach-Object {
      $dst = Join-Path "$HOME\.gemini\config\skills" $_.Name
      if (-not (Test-Path $dst)) { New-Item -ItemType Junction -Path $dst -Target $_.FullName | Out-Null }
    }
    if (-not (Test-Path "$HOME\.gemini\config\plugins\conductor")) {
      New-Item -ItemType Junction -Path "$HOME\.gemini\config\plugins\conductor" -Target $repo | Out-Null
    }

    # Wire plugins (rules + hooks.json) into T3 Code's isolated Antigravity GEMINI_HOME.
    # Antigravity's server skips junctions/symlinks there, so write real manifest
    # files pointing at the repo's real (non-junction) paths instead:
    $repoParent = Split-Path $repo -Parent
    $repoName = Split-Path $repo -Leaf
    Get-ChildItem "$HOME\.t3\userdata\providers\antigravity" -Directory -ErrorAction SilentlyContinue | ForEach-Object {
      $cfgDir = Join-Path $_.FullName "config"
      if (Test-Path $cfgDir) {
        @{ entries = @(@{ path = ($repoParent -replace '\\', '/'); include_only = @($repoName) }) } |
          ConvertTo-Json -Depth 5 | Set-Content (Join-Path $cfgDir "plugins.json") -Encoding utf8
        @{ entries = @(@{ path = (($repo -replace '\\', '/') + "/skills") }) } |
          ConvertTo-Json -Depth 5 | Set-Content (Join-Path $cfgDir "skills.json") -Encoding utf8
      }
    }
    ```
-   **Global (macOS / Linux):**
    ```bash
    REPO="$(pwd)"
    mkdir -p ~/.agents/skills ~/.gemini/config/skills ~/.gemini/config/plugins
    for s in "$REPO"/skills/conductor-*; do
      ln -sfn "$s" ~/.agents/skills/"$(basename "$s")"
      ln -sfn "$s" ~/.gemini/config/skills/"$(basename "$s")"
    done
    ln -sfn "$REPO" ~/.gemini/config/plugins/conductor

    # Wire plugins (rules + hooks.json) into T3 Code's isolated Antigravity GEMINI_HOME.
    # Antigravity's server skips junctions/symlinks there, so write real manifest
    # files pointing at the repo's real (non-junction) paths instead:
    REPO_PARENT="$(dirname "$REPO")"; REPO_NAME="$(basename "$REPO")"
    for d in ~/.t3/userdata/providers/antigravity/*/config; do
      [ -d "$d" ] || continue
      printf '{"entries":[{"path":"%s","include_only":["%s"]}]}\n' "$REPO_PARENT" "$REPO_NAME" > "$d/plugins.json"
      printf '{"entries":[{"path":"%s/skills"}]}\n' "$REPO" > "$d/skills.json"
    done
    ```
    *(Restart T3 Code or start a fresh Antigravity thread after linking so new skills and `hooks.json` are discovered.)*

### 2. Antigravity

End-user installation:

```bash
agy plugins install https://github.com/mansyar/conductor
```

Developer installation (live-sync):

```bash
git clone https://github.com/mansyar/conductor.git
cd conductor
mkdir -p ~/.gemini/config/plugins/ && ln -sfn "$(pwd)" ~/.gemini/config/plugins/conductor
```

On Windows PowerShell:

```powershell
New-Item -ItemType Directory -Force "$HOME\.gemini\config\plugins" | Out-Null
New-Item -ItemType Junction -Path "$HOME\.gemini\config\plugins\conductor" -Target (Get-Location)
```

Workspace-level isolation:

```bash
mkdir -p .agents/plugins/
ln -sfn /absolute/path/to/cloned/conductor .agents/plugins/conductor
```

On Windows PowerShell:

```powershell
New-Item -ItemType Directory -Force ".agents\plugins" | Out-Null
New-Item -ItemType Junction -Path ".agents\plugins\conductor" -Target "D:\path\to\conductor"
```

### 3. Claude Code

```bash
/plugin marketplace add mansyar/conductor
/plugin install conductor
```

### 4. OpenCode

The skills are plain Markdown. Link (preferred — stays in sync with the repo) or
copy each `skills/conductor-*` folder into a directory OpenCode discovers: the
global `~/.config/opencode/skills/`, `~/.agents/skills/`, or `~/.claude/skills/`;
a project-local `.opencode/skills/` or `.agents/skills/`; or an explicit `skills`
array entry in `opencode.json`. Windows junctions work — OpenCode (Bun/Node)
follows them.

```powershell
$repo = (Get-Location).Path
New-Item -ItemType Directory -Force "$HOME\.config\opencode\skills" | Out-Null
Get-ChildItem "$repo\skills" -Directory | ForEach-Object {
  $dst = Join-Path "$HOME\.config\opencode\skills" $_.Name
  if (-not (Test-Path $dst)) { New-Item -ItemType Junction -Path $dst -Target $_.FullName | Out-Null }
}
```

On macOS/Linux, the equivalent is `ln -sfn` per skill directory. T3 Code's
OpenCode provider shares this same global config, so one global install serves
both standalone OpenCode and T3 Code.

During setup, Conductor also writes project-local subagents to
`.opencode/agents/`:

-   `conductor-phase.md` — executes one phase and returns a structured report.
-   `conductor-reviewer.md` — reviews a track read-only and returns findings.

Setup fills their shell allowlists from the commands in `conductor/workflow.md`.
On other hosts, Conductor falls back to the host's general subagent.

**Goal-guard plugin (autonomous runs under T3 Code):** Copy
`plugins/conductor-goal-guard.js` into `~/.config/opencode/plugins/` (global —
auto-discovered, no config entry needed) or `.opencode/plugins/` in the project.
It is the OpenCode counterpart of the Antigravity `Stop` hook: while
`.conductor/goal.json` is active it applies the same async-aware sleep/nudge
rules, and it stays dormant otherwise, so standalone `/goal` runs are unaffected.
`conductor-status --doctor` warns if an active goal has no guard installed.

### Prerequisites

-   Git, with a repository in the project root.
-   Python 3 for the setup resume check.
-   Optional: `gh` for review issues and pull requests.

--------------------------------------------------------------------------------

## Upgrading from Conductor 1.x

If the project already has a `conductor/` directory created by the original
Conductor, run:

```text
/conductor:conductor-setup upgrade
```

The upgrade is deliberately conservative:

1. Backs up `conductor/` to `.conductor/backups/conductor-v1-<timestamp>/`.
2. Preserves `product.md`, `tech-stack.md`, and `product-guidelines.md`.
3. Regenerates `workflow.md` with the Workflow Config and Verification Strategy.
4. Merges the version marker, Tracks section, and Capabilities into
   `conductor/index.md` without discarding custom sections.
5. Installs the current OpenCode subagents when applicable.
6. Adds v2 metadata fields to existing tracks and writes
   `conductor/migration-report.md`.

Old specs and plans are **not** rewritten automatically. Tracks that do not meet
the v2 spec/plan contract are marked `legacy: true`. `conductor-implement`,
`conductor-review`, and phase revert refuse them until you recreate the track
with `conductor-new-track` (using the old spec as an import source) or repair it
manually. `conductor-status` shows them as `legacy`.

A **fresh start** option is also offered: it backs up the old directory, then
runs setup from the beginning.

## Updating Conductor

When a newer Conductor release changes the skills or their templates, re-run
setup in the project:

```text
/conductor:conductor-setup
```

Setup detects that the project is already initialized and compares the project's
`conductor/workflow.md` and installed OpenCode agents with the current
templates. It reports what is out of date and offers:

- **Refresh (Recommended):** add the missing Workflow Config keys with their
  defaults, keep every existing value, and refresh the agent files.
- **Refresh and review every field:** re-run the configuration interview, then
  refresh the agent files.
- **Keep everything** / **Cancel:** change nothing.

A missing key is not a problem in the meantime. Every optional key has a
documented default, so a project configured before a key existed keeps working:
`conductor-implement`, `conductor-status`, and `conductor-revert` each apply
the default when a key is absent (`pr.media` → `always`, `pr.watch_ci` →
`false`, `pr.merge_method` → `merge`, `pr.base` → `git.base_branch`,
`agents.phase` → `inherit`, `agents.reviewer` → `inherit`, and so on).

--------------------------------------------------------------------------------

## Uninstallation

-   **Antigravity:** `agy plugins uninstall conductor`, or remove the symlink.
-   **Claude Code:** `/plugin remove conductor` and
    `/plugin marketplace remove mansyar/conductor`.
-   **Project artifacts:** delete `conductor/` and `.opencode/agents/` when you no
    longer use Conductor in that project. If setup added the managed block, remove
    it from `AGENTS.md`.

--------------------------------------------------------------------------------

## Usage & Lifecycle

### 1. Set Up the Project (Run Once)

```bash
/conductor:conductor-setup
```

Setup:

1. Detects greenfield vs. brownfield and scans an existing repository.
2. Runs coverage-loop interviews for:
   - **Product** — problem, users, use cases, goals, flows, scope, constraints,
     integrations, risks, open questions.
   - **Tech stack** — languages, frameworks, package manager, data stores,
     services, hosting, commands, local environment, constraints, rejected
     alternatives, upgrade policy, open questions.
   - **Product guidelines** — voice, UX principles, accessibility, design system,
     content style, platform conventions, i18n, legal/privacy, open questions.
3. Copies applicable code style guides.
4. Infers the project profile and generates a filled `workflow.md` with:
   - `## Workflow Config` — commands, coverage gate, verification layers,
     evidence paths, git/PR policy, review and issue settings.
   - `## Verification Strategy` — layers, services, pass criteria, evidence
     format, fallback ladder, retry policy, human-only exceptions.
5. Optionally installs recommended agent skills.
6. On OpenCode, installs the phase and reviewer subagents.
7. Optionally adds a managed Conductor block to `AGENTS.md`; existing content is
   preserved.

**Generated artifacts:**

-   `conductor/index.md`
-   `conductor/product.md`
-   `conductor/product-guidelines.md`
-   `conductor/tech-stack.md`
-   `conductor/workflow.md`
-   `conductor/code_styleguides/`
-   `conductor/tracks.md`
-   `.opencode/agents/conductor-phase.md` (OpenCode)
-   `.opencode/agents/conductor-reviewer.md` (OpenCode)
-   `AGENTS.md` with a managed Conductor block (OpenCode, optional)

### 2. Start a New Track

```bash
/conductor:conductor-new-track
# or
/conductor:conductor-new-track "Add a dark mode toggle to settings"
```

New-track asks for a description, infers the type (`mvp`, `feature`, `bug`,
`chore`, `refactor`), and proposes a stable ID:

```text
YYYYMMDD-<slug>
```

It can import an existing PRD, issue, or design document, or interview you with a
spec coverage checklist. The spec uses stable IDs:

-   `FR-1` — functional requirement
-   `NFR-1` — non-functional requirement
-   `AC-1` — acceptance criterion, mapped to a requirement

Bug tracks also capture reproduction steps, expected vs. actual behavior,
root-cause hypothesis, and the regression test.

After the spec and plan are approved, Conductor:

1. Resolves the base branch and fetches it when `git.fetch` is true.
2. Checks out `<prefix>/<track-id>` in the current worktree.
3. Writes `metadata.json`, `spec.md`, `plan.md`, and the track `index.md`.
4. Adds the track to `tracks.md` and ensures the Tracks section exists in
   `conductor/index.md`.
5. Commits the scaffold on the new branch.

Track dependencies are resolved from `tracks.md`; completed tracks are archived
on their own branch before the PR, so Conductor reads
`conductor/archive/<track-id>/metadata.json` and treats the completed, proven
merge as satisfied.

**Generated artifacts:**

-   `conductor/tracks/<track-id>/spec.md`
-   `conductor/tracks/<track-id>/plan.md`
-   `conductor/tracks/<track-id>/metadata.json`
-   `conductor/tracks/<track-id>/index.md`
-   `conductor/tracks.md`

The plan is strict Markdown. Each phase has:

```markdown
## Phase 1: Session storage

- **Goal:** Persist sessions across restarts.
- **Depends on:** none
- **Covers:** FR-1, AC-1
- **Touches:** `src/auth/`, `tests/auth/`
- **Verification:** `npm test -- auth`
- **Status:** pending

- [ ] **P1.T1: Implement the session store** — covers: FR-1
```

### 3. Implement the Track

```bash
/conductor:conductor-implement
# or scope it
/conductor:conductor-implement phase 2
/conductor:conductor-implement next
/conductor:conductor-implement task P2.T3
```

The primary agent:

1. Checks out the track branch and verifies the recorded base.
2. Marks the track `[~]` and commits the state.
3. For each phase:
   - marks it `in_progress`
   - writes the phase brief and run state under `.conductor/runs/`
   - launches the `conductor-phase` subagent with the brief path
   - waits for the structured report
   - independently re-runs verification
   - checks the diff against `Goal`, `Covers`, and `Touches`
   - accepts, reworks (max 2 attempts), or blocks
4. On acceptance, squashes the phase into one commit, records the checkpoint and
   evidence in the plan, updates `metadata.json`, and commits the state.
5. After all phases, runs integrated verification.
6. Syncs the docs.
7. Runs `conductor-review`.
8. Applies review fixes, re-reviews, and runs the post-review doc sync.
9. Pushes the branch and opens a PR when enabled, then makes **one** completion
   commit that archives the track, marks it complete, and records the PR URL.
   The archive move is the PR's last commit, so the merged PR carries it.
   Nothing commits after the merge.

At the end of `conductor-new-track`, you can start `conductor-implement` right
away in the same thread, or on T3 Code choose **Start in a new thread** (same
worktree, or a new worktree thread that frees `<base_branch>` on project root
via `t3_thread_launch`) for a pristine execution context; the agent also offers
a ready-to-send autonomous prompt for this whole flow:

**Control tower mode (T3 Code, optional, off by default).** Activation is
conversational, not a slash command: in a project-root thread, say *"make this
thread the control tower"*. The thread verifies peer-thread tools, checks no
other tower is active for the project (one tower per project root), writes
the gitignored `.conductor/control-tower.json` runtime/ledger, pins itself,
and states the standing authorization back: after each track's normal
spec/plan approval it may spawn that track's implementation thread without
asking again — merging is never pre-authorized. Project policy lives in
`conductor/workflow.md`:

```yaml
tower:
  enabled: false   # default; absent section means the same
  max_parallel: 3
  report_mode: "queue"
  impl_model: "inherit"
```

`impl_model` pins the model for spawned implementation threads (`"inherit"` =
the tower thread's own model, or a `"<provider>:<model>"` validated at spawn);
this is independent of the tower thread's model and of `agents.*` delegate
routing, and the resolved value is recorded per track in the ledger.

With a tower active, `conductor-new-track` runs *in the tower thread* spawn
instead of asking where to start: at the parallel cap the track is scaffolded
and queued (auto-launched when a slot frees; blocked tracks hold their slot),
otherwise a worktree implementation thread is launched with a
report-to-tower prompt. That thread is a full `conductor-implement`; instead
of asking its merge question locally it sends one `CONDUCTOR_REPORT` line to
the tower before its `CONDUCTOR_STOP` — `awaiting-merge` with the PR/head,
`blocked`/`failed` with reason and evidence, `action-needed` for local
secret prompts (never secret content), then `merged`/`cleaned` at the end.
The tower asks **you**, then sends one `CONDUCTOR_DECISION`; for merges it
adds `expect=merged,cleaned` and queues a reminder that lands after the
executor turn, so a forgotten `cleaned` report gets a second chance. The implementation
thread executes it in its own checkout (merge + cleanup, leave-open, or
rework-and-re-report). Merges serialize through the tower's queue; the next
implementation thread rebases in its own worktree and resolves registry
conflicts. On `cleaned` the tower settles the impl thread (reversible); enable
T3's *Delete settled worktrees* rule under Settings → Worktrees → Cleanup to
reclaim its worktree on the next sweep. Say *"tower off"* to deactivate: in-flight tracks keep reporting
until cleaned, and a later tower reconciles from the ledger, impl run files,
and live PR state. A direct instruction inside an implementation thread
always wins locally and is still reported afterward. Full protocol:
[Section 7 of the T3 Code adapter](rules/conductor_t3code.md).

-   **On T3 Code (Antigravity provider):** run the prompt **without**
    Antigravity's `/goal` prefix and let Conductor activate
    `.conductor/goal.json`. The bundled Antigravity plugin `Stop` hook
    (`hooks.json` → `hooks/goal_guard.py`) drives autonomous continuation across
    phases, review, and PR creation while allowing **0-turn reactive sleep**
    whenever `.conductor/runs/<track-id>.json` records an in-flight
    `delegate_task` (`running` / `rework` / `reviewing`) or
    `watch_pull_request` (`watching_ci`). (If you manually invoke Antigravity's
    built-in `/goal`, the Async Wait Guard falls back to
    `t3_thread_wait(timeoutMs: 45000)` so built-in `/goal` doesn't thrash on
    `NO_TOOL_CALL`.)
-   **On T3 Code (OpenCode provider):** also run the prompt **without** a
    `/goal` prefix and let Conductor activate `.conductor/goal.json`. The
    OpenCode goal-guard plugin (`plugins/conductor-goal-guard.js`, installed
    once globally per Installation §4) applies the same continuation and
    0-turn reactive sleep rules, since T3 Code delegates run outside the
    OpenCode session where a built-in `/goal` judge cannot see them. T3 Code's
    OpenCode provider shares the standalone global OpenCode config, so the one
    global plugin install covers both.
-   **On standalone OpenCode 2.2.1+:** prefix with `/goal` so the native judge
    continues the session until the objective's transcript proof is visible
    (OpenCode runs subagents in the foreground). Do not write
    `.conductor/goal.json` in this mode — the goal-guard plugin stays dormant
    without it.
-   **On older hosts:** paste the prompt without `/goal` for the normal
    autonomous flow.

In all modes, the autonomous run ends at PR open + completion commit: it emits
`CONDUCTOR_STOP reason=awaiting-merge` and asks the merge question. The outer
engine decides continuation only — registry, metadata, plan, evidence, and
`review.md` remain the source of truth.

If `pr.watch_ci` is true in `conductor/workflow.md`, the agent then watches CI
for up to `pr.watch_timeout_minutes` (default 15). When every check passes and
the PR is mergeable, it asks whether to merge and uses `pr.merge_method`
(default `merge`, a merge commit). It never merges without your answer, never
bypasses required review, and stops watching when the cap is reached. After an
approved merge it deletes the track branch locally and on the remote without
asking again, then continues with cleanup. You can run the same watch later
without redoing completion:

```bash
/conductor:conductor-implement watch
```

When a track changes what a user sees — UI, layout, charts, animation — the
agent can include a visual demo in the PR body. `pr.media` in
`conductor/workflow.md` decides: `always` (default) includes a demo for every
visual track, `ask` asks once per track, `never` skips it. The demo is captured
with whatever the host provides (a browser tool, Playwright, or an installed
Playwright CLI), kept in `.conductor/media/` and never committed, then attached
to the PR body with `gh pr create --attach` — which needs GitHub CLI 2.99.0 or
later and works on GitHub only. The PR body keeps the hosted URL, so it survives
the branch deletion that follows the merge.

If a phase is interrupted, run:

```bash
/conductor:conductor-implement recover
```

It inspects the branch, plan, tree, checkpoint, and run file, then offers Verify
Reported Work, Resume, Restart, Reconcile, Keep Work, or Clean Stale Run State.
It never runs `git reset --hard` or discards uncommitted work.

Phase evidence is committed:

```text
conductor/tracks/<track-id>/verification/phase-1.md
conductor/tracks/<track-id>/verification/integrated.md
```

Large binaries and screenshots go to `.conductor/evidence/`, which is gitignored.

### 4. Review

```bash
/conductor:conductor-review
```

Review is read-only at first:

-   **Scope:** `base_sha..HEAD` (or a phase range).
-   **Checks:** the commands configured in `workflow.md`; if one is missing, the
    review infers the likely command and records that it was inferred.
-   **Requirements:** every `FR`, `NFR`, and `AC` is traced to an implementation
    and a test or evidence artifact.
-   **Style:** applicable style guides for changed lines, with calibrated
    severity.
-   **Findings:** `Critical`, `High`, `Medium`, `Low`, each with `file:line`,
    impact, and a concrete fix.

Critical and High findings block. Fixable findings are appended as
`## Phase R<n>: Review Fixes` and executed by the phase subagent. After two
rounds, unresolved blocking findings become GitHub issues and the PR stays
blocked; non-blocking items become issues and the PR can proceed.

The review report is written to:

```text
conductor/tracks/<track-id>/review.md
```

Review never archives or deletes a track.

### 5. Post-Merge Cleanup

After the PR merges, run:

```bash
/conductor:conductor-implement cleanup
```

Cleanup runs from any worktree, fetches the base, and refreshes PR state with
`gh` when available. It proves a branch is merged from the PR head or an
ancestor check; it never guesses a squash or rebase merge. It then offers, with
separate confirmations:

- delete local merged branches;
- delete remote branches that still exist;
- stop background processes started from the project directory.

Cleanup does not archive anything, because the completion commit already moved
the track into `conductor/archive/` before the PR. It only requires a clean
tree, not a particular checked-out branch. If the base branch is checked out in
another worktree, this worktree can detach instead. There is no automatic purge
or permanent deletion.

The registry is a permanent ledger: a completed track keeps its `[x]` line, with
the link pointing at `./archive/<track-id>/index.md`, and a reverted track keeps
its `[-]` line. Lines are not removed.

Archived tracks remain addressable: `status <id>` resolves the archive, and
`revert track <id>` edits the archived track in place on the revert branch.
After the revert PR merges, cleanup only deletes the revert branch.

Status advertises cleanup when a merged track still has a live branch.

### 6. Status

```bash
/conductor:conductor-status
/conductor:conductor-status <track-id>
/conductor:conductor-status --all
/conductor:conductor-status --verify
/conductor:conductor-status --doctor
/conductor:conductor-status --pr
/conductor:conductor-status --roadmap
```

Status is a factual, read-only report:

-   state: `legacy`, `ready`, `in_progress`, `blocked`, `in_review`, `fixes`,
    `doc_sync`, `pr_open`, `complete`, `reverted`, `abandoned`, or `drift`
-   phase and task progress
-   current and next ready phase
-   dependencies
-   review verdict and rounds
-   PR and CI state
-   current phase run state
-   drift warnings

The default reads active plans and trusts the metadata cache for completed
tracks. `--all` scans local track branches read-only, including branches whose
registry is not visible on the current branch. `--verify` recomputes every plan.

`--doctor` checks Git, setup artifacts, Workflow Config, track metadata, plan
grammar, OpenCode agents, tooling, and runtime state. It prints exact repair
commands but never applies them.

`--pr` queries PR state, mergeability, review decision, and checks for tracks
with a PR URL. It does not poll or rerun checks.

`--roadmap` renders the roadmap buckets with each promoted entry joined to its
live track state and runs read-only drift checks (dangling links, unretired
rows, unmet or dropped dependencies). It never writes the roadmap.

### 7. Roadmap

`conductor/roadmap.md` is the single place for ideas and follow-ups that are not
yet real tracks. The `conductor-roadmap` skill defines every write to it:

```bash
/conductor:conductor-roadmap                 # show
/conductor:conductor-roadmap add "..."       # capture an idea
/conductor:conductor-roadmap refine RM-3     # reorder / reprioritize
/conductor:conductor-roadmap promote RM-3    # create a track via new-track
/conductor:conductor-roadmap drop RM-3       # drop with a reason
```

Rows live in `Now`, `Next`, `Later`, or `Dropped` buckets with a monotonic
`RM-<n>` id (a `next-rm-id` comment keeps ids from being reused after rows are
retired), type, priority, `depends_on`, a `track` link once promoted, and an
`origin` (`user`, `<skill>:<track-id>`) so follow-ups are traceable. The roadmap
records *intent*, not live state — status derives the real state by joining the
`track` link to `tracks.md` and track metadata. It is forward-looking: when a
track completes, its row is removed in the completion commit (no Done bucket);
an abandoned track's row moves to `Dropped` with an
`abandoned after <track-id>` reason.

`conductor-new-track` prefills classification from a promoted row (skipping the
type/priority questions), `conductor-implement` and `conductor-review` auto-capture
out-of-scope discoveries as `Next` follow-ups, and `conductor-setup` creates the
roadmap and links it from `conductor/index.md` for both new and upgraded projects.

### 8. Revert

```bash
/conductor:conductor-revert phase 2
/conductor:conductor-revert review
/conductor:conductor-revert track
```

-   **Phase revert** uses the phase checkpoint. The default is a cascade: phase N
    and every verified phase after it, newest first. The plan is reset to
    `pending`, tasks are unchecked, evidence is kept, and a revert record is
    written.
-   **Review-fix revert** reverts the latest `Phase R<n>` checkpoint and marks the
    review `SUPERSEDED`.
-   **Unmerged track revert** deletes the track branch after confirming that its
    PR is closed or intentionally kept. No history rewrite.
-   **Merged track revert** creates `revert/<track-id>`, reverts the merge or
    squash commit, marks the track `[-]`, runs review, and opens a revert PR.
-   **Archived track revert** edits `conductor/archive/<id>` in place on the
    revert branch and follows the merged-track flow. Cleanup only deletes the
    revert branch after the revert PR merges.
-   **Task revert is not supported.** Squashing removes task commits; revert the
    phase and redo the task.

There is no `git reset --hard` path.

--------------------------------------------------------------------------------

## Generated Artifacts

| Artifact | Purpose |
| --- | --- |
| `conductor/index.md` | Handshake and map of context, workflow, and capabilities. |
| `conductor/product.md` | Product definition and assumptions. |
| `conductor/product-guidelines.md` | UX, voice, accessibility, and design rules. |
| `conductor/tech-stack.md` | Languages, frameworks, services, commands, constraints. |
| `conductor/workflow.md` | Workflow Config, verification strategy, quality gates. |
| `conductor/code_styleguides/` | Applicable style guides. |
| `conductor/tracks.md` | Registry: `[ ]`, `[~]`, `[x]`, `[-]`. |
| `conductor/roadmap.md` | Forward-looking ideas and follow-ups in Now / Next / Later / Dropped buckets. |
| `conductor/tracks/<id>/spec.md` | Stable `FR`/`NFR`/`AC` requirements. |
| `conductor/tracks/<id>/plan.md` | Phases, tasks, checkpoints, results, evidence. |
| `conductor/tracks/<id>/metadata.json` | Branch, base, progress cache, review/PR state. |
| `conductor/tracks/<id>/index.md` | Track links and summary. |
| `conductor/tracks/<id>/verification/` | Per-phase, integrated, and revert evidence. |
| `conductor/tracks/<id>/review.md` | Findings, coverage, verdict, debt. |
| `conductor/tracks/<id>/pr.md` | Pull request body. |
| `conductor/archive/` | Completed and reverted tracks, archived before their PR. |
| `conductor/migration-report.md` | Legacy track inventory created by a 1.x upgrade. |
| `.conductor/evidence/` | Large artifacts; gitignored. |
| `.conductor/runs/` | Phase briefs and run state; gitignored. |
| `.conductor/control-tower.json` | Control tower runtime binding + track ledger (T3 Code only, when a tower is/was activated); gitignored, never committed. |
| `.conductor/backups/` | Pre-upgrade backups; gitignored. |

--------------------------------------------------------------------------------

## Commands Reference

| Command | Description |
| --- | --- |
| `/conductor:conductor-setup` | Initialize context, workflow, style guides, and subagents. |
| `/conductor:conductor-setup upgrade` | Upgrade a Conductor 1.x project without rewriting its context docs. |
| `/conductor:conductor-roadmap` | Show the roadmap with joined live track state. |
| `/conductor:conductor-roadmap --ui` | Show the roadmap as an inline T3 Code HTML board (text fallback elsewhere). |
| `/conductor:conductor-roadmap add "..."` | Capture an idea (Now / Next / Later). |
| `/conductor:conductor-roadmap refine RM-n` | Reorder, reprioritize, or re-depend an item. |
| `/conductor:conductor-roadmap promote RM-n` | Turn an idea into a real track via `conductor-new-track`. |
| `/conductor:conductor-roadmap drop RM-n` | Drop an item with a recorded reason. |
| `/conductor:conductor-new-track` | Create a spec, plan, branch, and registry entry. |
| `/conductor:conductor-implement` | Execute all remaining phases with subagents and verify each. |
| `/conductor:conductor-implement next` | Execute only the next phase. |
| `/conductor:conductor-implement phase N` | Execute one phase. |
| `/conductor:conductor-implement task P2.T3` | Execute one task inside a phase. |
| `/conductor:conductor-implement status` | Show implementation state. |
| `/conductor:conductor-implement recover` | Inspect and resume an interrupted phase. |
| `/conductor:conductor-implement cleanup` | Prove merges, delete merged branches, and stop background processes. |
| `/conductor:conductor-implement watch` | Wait for PR checks, then offer a merge. |
| `/conductor:conductor-review` | Review the current track. |
| `/conductor:conductor-review phase N` | Review one phase. |
| `/conductor:conductor-review current` | Review uncommitted changes. |
| `/conductor:conductor-status` | Current branch summary. |
| `/conductor:conductor-status --all` | Scan local track branches. |
| `/conductor:conductor-status --verify` | Recompute every plan. |
| `/conductor:conductor-status --doctor` | Check environment and Conductor integrity. |
| `/conductor:conductor-status --pr` | Show PR, review, mergeability, and CI state. |
| `/conductor:conductor-status --roadmap` | Show roadmap buckets with joined track state and drift checks. |
| `/conductor:conductor-status --ui` | Render an inline T3 Code HTML dashboard (combinable with `--all`, `--pr`, `--roadmap`). |
| `/conductor:conductor-revert phase N` | Revert a phase and later verified phases. |
| `/conductor:conductor-revert review` | Revert the latest review-fix phase. |
| `/conductor:conductor-revert track` | Delete an unmerged track or open a revert PR. |

--------------------------------------------------------------------------------

## Host Support

-   **T3 Code:** native `delegate_task` orchestration, `pull_request_*` +
    event-driven `watch_pull_request` + `ci_logs`, `link_issue`, `preview_*`
    media capture, `request_secret`, `t3_worktree_list`/`t3_thread_list`,
    optional `t3_project_update` script sync, `AGENTS.md` block, and opt-in
    `--ui` inline HTML dashboards via `html_render` (adapter in
    `rules/conductor_t3code.md`).
-   **OpenCode:** project-local `conductor-phase` and `conductor-reviewer`
    subagents, with a `general` fallback when the agent files are absent, the
    optional `gui/` desktop side panel, plus an optional managed `AGENTS.md`
    block, and the `conductor-goal-guard` plugin
    (`plugins/conductor-goal-guard.js`) that guards `.conductor/goal.json`
    autonomous runs on the OpenCode provider inside T3 Code with the same
    async-aware sleep/nudge rules as the Antigravity `Stop` hook.
-   **Antigravity:** native interactive modals through
    `rules/conductor_antigravity.md`, plus an async-aware plugin `Stop` hook
    (`hooks.json` → `hooks/goal_guard.py`) for 0-turn reactive sleep during T3
    Code delegations and CI watches.
-   **Claude Code:** structured text choice menus.

All hosts use the exact same `conductor/` artifacts and `workflow.md` schema.
Projects can move freely between T3 Code and OpenCode without migration.

--------------------------------------------------------------------------------

## Repository Structure

-   `skills/` — one `SKILL.md` per command, plus on-demand `references/` sub-docs
    (progressive disclosure for cold paths like `recover`, `cleanup`,
    `pr-and-watch`, `manual-fallback`, `issues-and-debt`, `upgrade-v1`,
    `refresh`), templates (`phase-brief-template.md`, etc.), and deterministic
    Python scripts (`resume.py`, `status.py`, `phase_guard.py`).
-   `skills/conductor-setup/assets/agents/` — standalone OpenCode subagent profiles.
-   `skills/conductor-*/assets/` — spec, plan, metadata, phase-brief, review,
    verification, and PR templates.
-   `hooks.json` & `hooks/goal_guard.py` — Antigravity plugin `Stop` hook for
    async-aware autonomous continuation (`.conductor/goal.json`).
-   `plugins/conductor-goal-guard.js` — OpenCode goal-guard plugin with the
    same `.conductor/goal.json` contract, for the OpenCode provider in T3 Code.
-   `rules/` — host-specific interaction and T3 Code adapter rules
    (`conductor_t3code.md`, `conductor_antigravity.md`).
-   `tests/` — unit tests for `resume.py`, `status.py`, `phase_guard.py`, and
    `goal_guard.py`, plus `test_goal_guard_opencode.mjs` for the OpenCode
    goal-guard plugin (run with `node --test tests/test_goal_guard_opencode.mjs`).
-   `gui/` — optional OpenCode Desktop GUI plugin (preserved unchanged).
-   `plugin.json` — plugin manifest.

--------------------------------------------------------------------------------

## Resources

-   [Antigravity Plugins Documentation](https://antigravity.google/docs/plugins)
-   [OpenCode Plugins Documentation](https://opencode.ai/docs/plugins)
-   [Claude Code Plugins Documentation](https://code.claude.com/docs/en/discover-plugins)
-   [GitHub Issues](https://github.com/mansyar/conductor/issues)
-   Keith Ballinger's original
    [.conductor](https://github.com/keithballinger/.conductor) project.

--------------------------------------------------------------------------------

## License

Apache License 2.0. See [LICENSE](LICENSE).
