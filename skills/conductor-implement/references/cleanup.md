# Implement Cleanup (§9.3)

Cleanup is track-independent. Do not select a track. It deletes merged branches;
archival already happened at completion, so cleanup never moves or commits track
files. It works from any worktree, including a detached HEAD.

Resolve track metadata from `conductor/tracks/<track-id>/metadata.json` first,
then `conductor/archive/<track-id>/metadata.json`.

1.  **Preflight:** Require a clean tree. No particular branch is required.
    -   `git status --porcelain`, ignoring `.conductor/`. If anything else is
        dirty, stop and ask the user via the question tool to commit or stash it.
    -   Fetch the base when a remote exists and `git.fetch` is true.
    -   If the current branch is a track or revert branch, Step 5 handles it;
        do not demand a base checkout.

2.  **Refresh PR state:** For every `[x]` track with `pr_url` and every `[-]`
    track with `revert_pr_url`, query the PR: on T3 Code, prefer
    `pull_request_read`; on OpenCode or CLI fallback, use the configured
    `pr.tool` (default `gh`). For `gh`:

    ```bash
    gh pr view <url> --json state,mergeCommit,headRefOid,mergedAt,url
    ```

    For `glab`, use the equivalent merge-request view command. Keep the result
    in memory. Do not write metadata unless the user confirms cleanup via the
    question tool. If the configured tool is missing or unauthenticated, mark
    the state unknown and use local proof only.

3.  **Prove the merge before deleting anything:**
    -   **PR merged:** `state: "MERGED"`. Compare `headRefOid` with the local
        branch tip.
    -   **Local merge or fast-forward:** the branch has no PR, but
        `git merge-base --is-ancestor <branch> <base>` succeeds.
    -   **Squash or rebase with no PR proof:** do not guess. Show
        `git log <base> --grep "<track-id>"` and ask the user to confirm via the
        question tool. Never delete a branch on a guess.

    If the branch tip differs from the PR head, the branch advanced after the PR.
    Accept the difference only when every extra commit touches `conductor/**`
    (`git diff --name-only <headRefOid>..<branch>`); the expected case is the
    completion commit from Section 8.4, which archives the track after the PR
    was opened. Any changed file outside `conductor/**` means real drift: warn
    and leave the branch alone.

4.  **Present the candidates:** one table with track ID, branch, PR, merge proof,
    archive location, and whether a remote branch exists. Candidate branches are
    `metadata.branch` for `[x]` tracks and `revert/<track-id>` for `[-]` tracks.
    Show other prefix branches separately; never delete them without an explicit
    per-branch confirmation. Ask for confirmation separately for:
    -   Deleting local branches.
    -   Deleting remote branches, when the remote branch still exists.

    Allow **All**, **Select**, and **Skip** for each.

    Branches already deleted by Section 8.5 after an approved merge are not
    candidates and are not asked about again.

    On hosts with a native question tool (OpenCode, T3 Code, Antigravity),
    present these confirmations with it: one grouped call containing one
    single-choice question per category (**All**, **Select**, **Skip**), and
    when the user chooses **Select**, a follow-up multi-select question listing
    that category's candidates. Use a plain Yes/No question for the unproven
    squash-or-rebase confirmation in step 3. On other hosts, fall back to the
    Interaction Protocol: numbered options in text, one question at a time.

5.  **Delete local branches:**
    -   `git branch -d <branch>` when the branch is an ancestor of the base or
        its upstream is gone and the PR proved the merge.
    -   `git branch -D <branch>` only with PR-merged proof and explicit
        confirmation.
    -   If the current branch is the candidate, check out the base branch when
        possible. If the base is already checked out in another worktree, detach
        the current worktree's HEAD (`git checkout --detach`) after the deletion
        confirmation.
    -   If deletion fails because the branch is checked out in another
        worktree, locate it with `git worktree list` (and `t3_worktree_list` on
        T3 Code). If it is not the main worktree, detach its HEAD with
        `git -C <path> checkout --detach` and retry the deletion. Never use
        `--force` there and never delete the worktree directory. If it is the
        main worktree, stop and ask the user via the question tool to switch it
        to another branch first.
    -   Never delete an unmerged branch, a branch whose non-`conductor/**`
        commits are newer than the PR head, or a branch belonging to a dirty
        worktree.

6.  **Delete remote branches:** Check `git ls-remote --heads origin <branch>`.
    If it still exists and the user confirmed, run
    `git push origin --delete <branch>`. Do not delete a remote branch whose PR
    is not merged.

7.  **Stop background processes:** End every background process started from the
    project working directory during this track's work — dev servers, file
    watchers, and watch-mode test runners — so nothing keeps running from a
    deleted branch's checkout. On OpenCode, terminate the session's background
    shells whose working directory is the project root. On T3 Code, stop
    project background tasks via `manage_task` and optionally ask whether to
    settle the thread via `t3_thread_organize(action: "settle")` (which also
    triggers `stopOnSettle` project scripts). If a background process cannot be
    attributed to this project, report it and leave it running.

8.  **No purge:** Never permanently delete an archived track. There is no
    automatic retention or purge step. A user who wants deletion must do it
    manually with a separate explicit confirmation.

9.  Report stopped background processes, deleted branches, skipped candidates,
    and any branch whose merge could not be proven.

10. **Control tower mode (T3 Code only):** when cleanup follows a track whose
    run file has `control_tower` set, after this track's branch deletions are
    done send `CONDUCTOR_REPORT track=<id> status=cleaned` to the tower (one
    `t3_thread_send(mode: "queue")` attempt; on failure record it in
    `report_error` in the run file). Before sending, set the run file to
    `status: "cleaned"` with `last_report` = the intended line so the evidence
    survives a forgotten or failed send. The tower frees the track's slot only on
    `cleaned` — reporting it here, not at merge time, is what lets a queued
    track auto-launch. Cleanup of other projects' or non-tower tracks sends
    nothing. The impl thread never settles itself and never deletes its own
    worktree directory: on `cleaned` the tower settles this thread (standing
    authorization), and T3's storage cleanup removes the checkout according to
    the user's Settings → Worktrees → Cleanup rules.
