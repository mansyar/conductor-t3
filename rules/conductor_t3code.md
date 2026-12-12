---
trigger: model_decision
description: T3 Code host adapter mapping Conductor orchestration, PR/CI tools, preview capture, secrets, and opt-in inline HTML dashboards to native T3 Code MCP tools while keeping Conductor artifacts identical across T3 Code and OpenCode.
---

# Conductor T3 Code Host Adapter

These operational rules apply whenever Conductor skills run inside **T3 Code** (detected via `T3CODE_THREAD_ID`, `T3_ACP_MCP_ENDPOINT`, `T3_ACP_MCP_CALL`, or declared `t3-code` MCP tools). They map Conductor's host-agnostic workflow onto T3 Code's native tools without altering any `conductor/**` artifact format or `workflow.md` schema.

## 1. Interaction, Secrets, and Links

-   **Structured Questions:** Use the active provider's native question tool (`ask_question`, `question`, etc.) when declared. Fall back to single-question numbered options in text when unavailable.
-   **Secrets & Credentials:** For human-only exceptions (tokens, logins, API keys, sudo passwords) during setup, verification, or PR auth, call `request_secret` (`delivery: "file"` for shell commands, or `secretRef` for T3 tools) instead of asking the user to paste secrets in chat.
-   **Clickable References:** Link cited files by absolute path (`[plan.md](/abs/path/plan.md)`) and reference any T3 thread by its verbatim `link` returned by `t3_thread_*`.

## 2. Subagent Orchestration (`conductor-implement` & `conductor-review`)

-   **Capability Discovery:** Call `orchestrator_capabilities` once per thread before the first `delegate_task`. Re-call only after an error or a user-requested provider change.
-   **3-Tier Target Routing (`agents.phase` & `agents.reviewer`):**
    1. **Per-run user override** in the prompt (e.g., naming `opencode` or `antigravity` + model/options) always wins.
    2. **Optional `agents.phase` / `agents.reviewer`** in `conductor/workflow.md`: `"inherit"` (default when absent), `"ask"` (prompt once per track/review with live enabled providers/models from `orchestrator_capabilities`), `"<provider>"`, or `"<provider>:<model>"`.
    3. **Default:** `"inherit"`.
    -   Validate any non-`"inherit"` target against `orchestrator_capabilities`. If unavailable or disabled, report it and ask — never switch unasked or silently fall back.
-   **Launch Dispatch:**
    -   Use **`delegate_task`** (`role: "implementation"` for phases, `role: "review"` for reviews, `isolation: "shared"`, `mode: "async"`, with `target: { providerInstanceId, model, options }`) when routing to another provider/model, using custom options, running in background, or when preferred for app-owned orchestration.
    -   Use the active provider's **native subagent tool** when target is `"inherit"` (same provider and model with no extra settings, e.g., `invoke_subagent` on Antigravity, `Agent` on Claude, `spawn_agent` on Codex).
-   **No Polling, Conductor Stop Hook & Async Wait Guard:** Follow a running delegate's `next` guidance and wait for reactive wakeup. Never poll `task_status`, sleep, or loop.
    -   **Autonomous mode on T3 Code (preferred, either provider):** Do **not** prefix prompts with the provider's built-in `/goal` (Antigravity's or OpenCode's) when delegating via T3 Code `delegate_task` or `watch_pull_request` (the built-in `/goal` judge cannot see T3 Code MCP workers, sees `fullyIdle: true`, and burns repeated forced wakeups per turn). Instead, use Conductor's async-aware goal guard for the active provider — Antigravity: plugin `Stop` hook (`hooks.json` → `hooks/goal_guard.py`); OpenCode: goal-guard plugin (`plugins/conductor-goal-guard.js`) — by activating `.conductor/goal.json` and updating `.conductor/runs/<track-id>.json` (`status: "running" | "rework" | "reviewing" | "watching_ci"`) before ending the turn — the guard allows 0-turn reactive sleep during async waits and still nudges continuation if the primary stops prematurely between phases.
    -   **Built-in `/goal` fallback:** If the user explicitly started the session with Antigravity's `/goal` and its `Stop hook blocked termination` wakes the primary while a `delegate_task` is still in flight, do **not** end with `NO_TOOL_CALL` in a loop and do **not** thrash `git status`/`task_status`; discover and call `t3_thread_wait(threadId: <childThreadId>, timeoutMs: 45000)` (repeating on timeout until terminal). When emitting a terminal `CONDUCTOR_STOP` boundary under built-in `/goal`, also emit `<!-- GOAL_COMPLETE -->` (for `awaiting-merge`) or `<!-- GOAL_CANCELLED -->` (for hard stops / user cancel).
    -   Cancel an unneeded or replaced delegate with `task_cancel`.
-   **Fresh Delegate on Rework / Re-Review:** Per T3 Code orchestration rules, every rework attempt or delta re-review using `delegate_task` MUST be a **new `delegate_task`** containing the updated brief, failure output, and current commits — never `t3_thread_send` to a finished child thread.
-   **State & Secret Enforcement:** Because T3 Code delegates do not use `.opencode/agents/` YAML allowlists, the primary agent MUST verify in independent verification (§4.7) that `git diff --name-only <phase_base>..HEAD` touches no files under `conductor/` other than the phase's own evidence file and no `.env` / `.env.*` files (except `.env.example`), and after review (§4) that `git status --porcelain` is clean.

## 3. Pull Requests, CI Watch, and Issues

Prefer T3 Code's native PR and CI tools (discoverable via `tool_search` and callable via `tool_call` when deferred) over forge CLIs, unless the user explicitly asks for `gh`/`glab` or a CLI-only feature (`gh pr create --attach`) is required:

-   **Create / Update / Read / Merge:** Use `pull_request_create` (pushes, opens, and auto-links the PR), `pull_request_read(include: ["checks", ...])`, `pull_request_update`, and `pull_request_merge(expectedHeadSha, method)` — always confirm `expectedHeadSha == git rev-parse HEAD` (the pushed completion commit) before merging, and never set `auto: true` when an explicit user confirmation is required.
-   **Media Upload Fallback:** When visual media must be uploaded with `gh pr create --attach` / `gh pr edit --attach` (GitHub CLI 2.99.0+), run `gh` and immediately call `link_pull_request` with the full PR URL so T3 Code tracks the PR.
-   **Event-Driven CI Watch:** Replace blocking `gh pr checks --watch` with `watch_pull_request(until: "checks")`. Before ending the turn, update `.conductor/runs/<track-id>.json` with `status: "watching_ci"` so Conductor's goal guard lets the turn sleep cleanly, then wait for T3 Code's wakeup and set `status: "complete"` when woken. On check failure, inspect logs with `ci_logs`. Always call `unwatch_pull_request` before handing back to the user. Delegated children NEVER call `watch_pull_request`.
-   **Issue Linking:** Whenever `conductor-review` files or links a GitHub issue, call `link_issue` with its URL so it appears alongside the thread.

## 4. Browser Media Capture (`conductor-implement` §8.2)

-   Use T3 Code's `preview_*` tools **only** when visual media capture is configured (`pr.media` is `always`, or `ask` and confirmed) or the user explicitly requests browser verification. Never use `preview_*` unasked.
-   Open the dev server with `preview_open(target: { kind: "environment-port", port })`, capture screenshots via `preview_snapshot(save: true)` or recordings via `preview_recording_start` / `preview_recording_stop`, copy or move the artifact into `.conductor/media/<track-id>/`, and close any tab you opened with `t3_preview_close` before finishing.

## 5. Opt-In Inline Dashboards (`--ui`)

-   When the user passes `--ui` to `conductor-status` or `conductor-roadmap`, render a self-contained HTML summary validated with `html_preview` and displayed via `html_render` (using T3 theme CSS variables `--background`, `--foreground`, `--card`, `--border`, `--muted`, `--primary`, `--success`, `--warning`, `--destructive`, `--chart-1`..`--chart-6`; no outer page background, outer card border, or `vh` heights).
-   Without `--ui`, always emit the standard Markdown/text report so output remains identical across T3 Code and OpenCode.

## 6. Worktrees and Thread Hygiene

-   Inspect `t3_worktree_status` (falling back to `t3_worktree_list`) before switching or creating track branches so Conductor respects T3 Code's bound worktree checkout. In a fresh 0-commit T3 worktree branch cut from the resolved base, rename it in place with `git branch -m <branch>` instead of stranding T3's initial empty branch.
-   Enrich `conductor-status --all` with `t3_worktree_list` and `t3_thread_list` (mentioning threads by verbatim `link`).
-   During `conductor-implement cleanup`, stop project background tasks (`manage_task`) and offer `t3_thread_organize(action: "settle")` to cleanly trigger `stopOnSettle` project scripts.
-   Use `t3_thread_launch` **only** when the user explicitly selects a new-thread handoff option in `conductor-new-track` §9, explicitly asks to launch a track in a new top-level thread, or the current thread is an activated control tower (Section 7) launching under its standing authorization:
    -   Same worktree: `{ "type": "existing_worktree", "worktreePath": "<worktreePath>" }`.
    -   New worktree from project root: switch project root back to `<base_branch>` (or detach at `<base_sha>`) first so Git frees `<branch>`, then pass `{ "type": "worktree", "baseRef": "<branch>", "startFromOrigin": false }` (omit `branch` to avoid branch-exists errors; `conductor-implement` §3.2 checks out `<branch>` in the new worktree).
    -   Project root: `{ "type": "root" }`.
    -   Always mention the launched thread by its verbatim `link` in your reply.

## 7. Control Tower (Multi-Thread Dispatch)

Control tower mode is an **opt-in T3 Code-only** role: one long-lived thread at the project root mints tracks and arbitrates decisions while each track runs in its own implementation thread (a full `conductor-implement` primary in its own worktree, still delegating phases via Section 2). It is **off by default** and dormant on every non-T3 host; it never alters any committed `conductor/**` artifact format. Two layers, deliberately separate:

-   **Policy (committed, shared):** optional `tower:` section in `conductor/workflow.md` — `enabled: false` (default; an absent section means the same), `max_parallel: 3`, `report_mode: "queue"`. Policy alone never makes a thread a tower.
-   **Role (runtime, per-thread, gitignored):** `.conductor/control-tower.json` in the project-root checkout binds the tower role to one `threadId`:

    ```json
    {
      "active": true,
      "thread_id": "<t3 thread id>",
      "link": "<verbatim link or null>",
      "environment_id": "<environment id or null>",
      "project_root": "<absolute path>",
      "activated_at": "<ISO timestamp>",
      "max_parallel": 3,
      "report_mode": "queue",
      "tracks": {
        "<track-id>": {
          "thread_id": "<impl thread id or null while queued>",
          "link": "<verbatim link or null>",
          "worktree_path": "<absolute path or null>",
          "branch": "<branch>",
          "base_branch": "<base>",
          "depends_on": [],
          "state": "queued|running|awaiting-decision|awaiting-merge|blocked|action-needed|failed|merging|merged|cleaned",
          "pr_url": null,
          "head_sha": null,
          "queued_at": "<ISO timestamp>",
          "launched_at": "<ISO timestamp or null>",
          "last_report_at": "<ISO timestamp or null>"
        }
      }
    }
    ```

**Activation handshake** (triggered by the user declaring e.g. "make this thread the control tower"): (1) confirm peer-thread tools (`t3_thread_launch`, `t3_thread_send`, `t3_thread_read`) are discoverable — if not, refuse activation with the reason instead of faking it; (2) confirm this thread is bound to the project-root checkout — a thread inside a track worktree cannot mint tracks, so direct the user to a root thread (or `t3_worktree_handoff`) instead; (3) if `control-tower.json` already names a different active `thread_id`, stop and ask whether to replace that tower — **one active tower per project**, never two; (4) write the runtime file (own thread id: the `t3_thread_launch` return when this thread was spawned by an agent; otherwise `currentThreadId` from `t3_thread_search` — verified in POC, formats may differ (`mcp:launch:<uuid>` vs bare uuid), keep the form your tools accepted), pin the thread via `t3_thread_organize(action: "pin")`, and state the standing authorization back in plain words. **Deactivation** ("tower off") sets `active: false`: no new spawns, but in-flight tracks keep reporting to this thread until drained (`cleaned`), and the ledger is retained for the next activation's reconciliation sweep.

**Standing authorization boundary:** activation pre-authorizes only the *launch* of an implementation thread per track — after the normal per-track spec/plan approval in `conductor-new-track` — and *settling* that impl thread after its `cleaned` report. It never pre-authorizes merging (always asked), secret entry, or implementation by the tower itself.
-   **Impl thread model:** pinning is independent of the tower's own model and of delegate routing (`agents.*`). Resolve per spawn: explicit user instruction for that spawn > workflow `tower.impl_model` (`"inherit"` default = the tower thread's current model) > inherited. A non-`"inherit"` value (`"<provider>:<model>"`) is validated once against `orchestrator_capabilities` and passed as `modelSelection` (`instanceId`/`model`) to `t3_thread_launch`; record the resolved value as `impl_model` in the ledger entry. Validation failure → ask the user, never silently inherit a different model than configured.

**Tower thread rules:**

-   The tower **never implements a spawned track and never writes `conductor/**` inside an impl thread's worktree**. It owns: `roadmap.md` and track scaffolding before launch (existing skills), the ledger, and the merge queue. Each impl thread is the sole writer of its track's state on its branch (existing `conductor-implement` ownership).
-   On each `conductor-new-track` run, classify from the runtime file: *active + `thread_id` is this thread* → tower flow; *active but a different thread* → this thread is not a dispatcher (notify with the tower's verbatim `link`, offer foreground mode, never become a second tower); *inactive/absent* → unchanged §9 flow. Policy `tower.enabled: true` in a non-tower thread only adds an "activate this thread as tower, then spawn" §9 option.
-   **Identity verification (never from memory):** thread ids are looked up, never recalled — after compaction or a long session a remembered id may be hallucinated, and a wrong id silently misroutes spawns, decisions, and reports. Immediately before (a) spawning an impl thread, (b) sending a `CONDUCTOR_DECISION`, and (c) writing any ledger entry: re-read `.conductor/control-tower.json` fresh from disk; confirm your own id via `t3_thread_search` (`currentThreadId`) matches the ledger's `thread_id` — on mismatch stop and ask the user, never overwrite silently; take the impl thread's id from ledger `tracks[<id>].thread_id` and verify with `t3_thread_read` that its `delegatedFrom.threadId` is this tower and its branch/worktree match the ledger. Fill spawn-prompt `<tower-thread-id>`/`<tower-link>` placeholders only from these verified values. The impl side mirrors this: take the tower id only from the run file's `control_tower` field (written at spawn), verify it with `t3_thread_read` before the first report, and on missing/unreadable field fail local (`report_error` + local surface) — never guess an id from conversation.
-   **Slots:** `queued` holds no slot; `running`, `awaiting-decision`, `awaiting-merge`, `blocked`, `action-needed`, `failed`, `merging`, and `merged` (not yet cleaned) each hold one, up to `max_parallel`. At cap, scaffold the track, record it `queued`, and say so — do not launch. When a `cleaned` report frees a slot, auto-launch the oldest queued track whose `depends_on` are all merged ancestors of the base (existing dependency rule); otherwise it stays queued.
-   **Worktree lifecycle:** when an impl thread reports `cleaned`, the tower settles it (`t3_thread_organize(action: "settle", threadId: <ledger `tracks[<id>].thread_id`, identity-verified>`) and records `settled_at` in the ledger entry — standing authorization, no per-track ask (settling is reversible and keeps thread history). Neither tower nor impl shell-deletes T3-managed worktree directories or runs `git worktree remove --force` on a T3 thread's worktree: physical removal belongs to T3's storage cleanup sweeps (Settings → Worktrees → Cleanup: *Delete settled worktrees* with a retention, or *Delete merged worktrees*), which protect live sessions, open terminals, local changes, and shared worktrees, and recreate the checkout if the thread is messaged again while its branch still exists (Conductor cleanup deletes the track branch, so a settled impl thread is normally read-only history — follow-ups start as a new track/thread). Without an enabled storage rule, settling only tidies lifecycle/UI; disk is reclaimed only when the user enables a rule or clicks *Delete now*.
-   **Reporting up:** impl threads send terminal reports with `t3_thread_send(mode: "queue")` (never `steer` — a report must not hijack the tower's current turn) *before* emitting their `CONDUCTOR_STOP` line. Report grammar (single line, machine-checkable):

    ```text
    CONDUCTOR_REPORT track=<id> status=awaiting-merge pr=<url> head=<sha> archived=conductor/archive/<id>
    CONDUCTOR_REPORT track=<id> status=blocked reason=<slug> evidence=<path|none> next="<one-line decision needed>"
    CONDUCTOR_REPORT track=<id> status=failed reason=<slug> evidence=<path|none>
    CONDUCTOR_REPORT track=<id> status=action-needed kind=secret thread=<impl link>
    CONDUCTOR_REPORT track=<id> status=running note="<blocker cleared>"
    CONDUCTOR_REPORT track=<id> status=merged pr=<url> merge=<sha>
    CONDUCTOR_REPORT track=<id> status=cleaned
    ```

    Dedupe on `(track, status, head)`; verify any surprising report against ground truth before acting — impl worktree run file (`.conductor/runs/<track-id>.json`) and live PR state outrank the report, which outranks the ledger. The tower is the ledger's only writer.
-   **Decisions down:** the tower asks the user in the tower thread (question tool), then sends one decision message back (`mode: "queue"`): `CONDUCTOR_DECISION track=<id> action=merge|leave-open|stop|rework detail="<optional>"`. For `action=merge` the decision must also carry `expect=merged,cleaned` — set `expect_cleaned: true` (with `decision_at`) in the ledger entry — and immediately afterwards the tower queues one reminder (`CONDUCTOR_REMINDER track=<id> after merge and cleanup send status=merged then status=cleaned`); queue mode lands it as the impl thread's next turn after the executor turn, where the impl verifies its run file/branch state and sends any missing expected report (duplicates are deduped). If the impl thread already has a pending user question, answer that via `t3_pending_request` instead and do not also send a decision (one answer, one execution). The impl thread executes the decision in its own checkout; executing it — and answering a reminder — is not goal continuation and must not reactivate `.conductor/goal.json`.
-   **Merge queue:** FIFO by `awaiting-merge` report time, one merge instruction outstanding at a time. After a merge, instruct the next impl thread to fetch/rebase in its own worktree and resolve registry conflicts (`tracks.md`, `index.md`) there — the tower never resolves another thread's branch.
-   **Secrets:** credential prompts (`request_secret`, `gh auth`) happen locally in the impl thread. Reports carry only `action-needed` + the impl `link`; secret content never enters a report or the ledger. On resume the impl sends the single non-terminal `status=running` notice.
-   **Tower loss:** one send attempt, no retry loop. On failure the impl records the intended report (`last_report`/`report_error` in its run file), surfaces locally, and stops. A later tower (same checkout) reconciles on activation and whenever a report names an unknown track: ledger → each impl worktree's run file → live PR state, then continues.
-   **Human override:** a direct user instruction inside an impl thread always executes locally; routing is a default channel, not a permission system. The impl thread still reports the outcome (`merged`/`cleaned`/new state) afterward so the ledger stays truthful.
-   **Multi-project:** one tower per project root. Activate only in a thread whose `project_root` matches this checkout; never spawn tracks for another project.
-   **Verification:** `conductor-status --doctor` deterministically cross-checks the ledger (invalid JSON, missing tower/impl thread ids, slot cap, ledger-vs-run-file drift, missing branches, and `merged`/`cleaned` merges that are not ancestors of the base branch — notably `merge == head` not on base, which means the merge may not have landed; do not reuse the slot until verified). The doctor is read-only and never writes the ledger.
