# Implement Recover (§9.2)

Recover an interrupted phase without rewriting history. Recovery never discards
uncommitted work without explicit confirmation.

1.  Select the current `[~]` track or the explicitly named track.
2.  Read `metadata.json`, the plan, and `.conductor/runs/<track-id>.json` when it
    exists. If the run file is missing, rebuild the diagnosis from the plan and
    Git.
3.  Inspect:
    -   Current branch vs `metadata.branch`.
    -   Phase status and `phase_base` (from the run file or the previous phase's
        checkpoint).
    -   `git status --porcelain`, ignoring `.conductor/`.
    -   Commits in `<phase_base>..HEAD`.
    -   Whether the phase has a `Checkpoint` and `Evidence`.
    -   Whether the run file has a resumable `session_id` / `target`.
4.  Classify the state:
    -   Run status `reported` → the subagent finished, but primary verification
        did not. Verification is pending.
    -   Run status `running` or `rework` (or plan status `in_progress`) →
        resumable.
    -   Phase `in_progress` without a run file → rebuild the brief and resume.
    -   Phase `verified` but metadata or evidence disagrees → reconcile.
    -   Run file points at a different phase or a completed track → stale.
    -   Uncommitted code changes → stop and ask the user via the question tool
        to commit or stash.
5.  Present the options that apply:
    -   **Verify Reported Work (Recommended when reported):** run Section 4.7.
    -   **Resume:** continue the phase.
    -   **Restart Phase:** reset the phase to `pending` and run it again.
    -   **Reconcile State:** fix the plan/metadata mismatch.
    -   **Keep Work and Stop:** leave the tree untouched.
    -   **Clean Stale Run State:** remove only the run file.
6.  Execute:
    -   **Verify Reported Work:** continue from Section 4.7 against the existing
        commits and report. Do not relaunch the subagent.
    -   **Resume:** on T3 Code with `delegate_task`, launch a fresh
        `delegate_task` with the brief, failure/next-step context, saved
        `target` (if any), and current commits (never `t3_thread_send` on a
        delegate). On OpenCode (or a native subagent that supports resuming), if
        `session_id` exists, resume that session; otherwise launch a fresh
        subagent. Continue from Section 4.7.
    -   **Restart:** set the phase `pending`, remove `Result`, `Checkpoint`, and
        `Evidence`, keep the old evidence file (the new run overwrites it),
        remove the run file, commit `conductor(plan): Restart phase '<name>'`,
        and start from Section 4.4.
    -   **Reconcile:** recompute `metadata.progress` from the plan. Restore a
        missing `Checkpoint` only when the user identifies the phase commit;
        never guess. Commit `conductor(plan): Reconcile state for phase '<name>'`.
    -   **Keep:** stop and list the exact paths that need attention.
    -   **Clean:** remove the run file only when no phase is running and the
        user confirms via the question tool that no subagent is active.
7.  Never run `git reset --hard`, `git clean`, or `git checkout -- .`. Never
    delete uncommitted work. If the branch is dirty, stop.

**Control tower relaunch (T3 Code only):** if the run file has
`control_tower` set and this thread is dead/stale while its worktree is
intact, the tower may launch a *fresh* implementation thread bound to the
same worktree (`t3_thread_launch` with `existing_worktree`) whose first
message is a recover packet: track id, this run file's path, branch, and
the instruction to run this recover flow. Before relaunching, verify the
old thread is settled/archived or the user confirms it is dead — never run
two live implementation threads for one track. The relaunched thread keeps
the existing `control_tower` fields, sends one `status=running` resume
notice to the tower after triage, and reports the eventual terminal state
as usual.
