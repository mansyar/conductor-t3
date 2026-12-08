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
-   Use `t3_thread_launch` **only** when the user explicitly selects a new-thread handoff option in `conductor-new-track` §9 or explicitly asks to launch a track in a new top-level thread:
    -   Same worktree: `{ "type": "existing_worktree", "worktreePath": "<worktreePath>" }`.
    -   New worktree from project root: switch project root back to `<base_branch>` (or detach at `<base_sha>`) first so Git frees `<branch>`, then pass `{ "type": "worktree", "baseRef": "<branch>", "startFromOrigin": false }` (omit `branch` to avoid branch-exists errors; `conductor-implement` §3.2 checks out `<branch>` in the new worktree).
    -   Project root: `{ "type": "root" }`.
    -   Always mention the launched thread by its verbatim `link` in your reply.
