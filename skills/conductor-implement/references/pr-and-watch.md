# PR Body, Media Capture, Push, Archive, CI Watch & Merge (§8.2–§8.5)

Loaded on demand when `conductor-implement` enters Section 8 or when
`implement watch [<track-id>]` is invoked.

### 8.2 Generate the PR Body

Read `conductor-implement/assets/pr-template.md` and fill it from:
`metadata.json`, `plan.md`, the phase evidence files, `review.md`, and the final
diff. Write `conductor/tracks/<track-id>/pr.md`.

**Media (optional, visual tracks only):**

1.  Read `pr.media` from the Workflow Config. `never` → skip this whole block.
2.  Decide whether the track is visual: the spec, the plan, or the phase goals
    mention UI, screen, layout, chart, animation, or a rendered result. A
    non-visual track skips this block.
3.  For a visual track: before capturing, verify that upload is supported
    (`pr.tool` is `gh` and `gh --version` is 2.99.0 or later — media upload is
    GitHub CLI 2.99.0+ only). If `pr.tool` is not `gh`, skip media and say so;
    if `gh` is too old, warn the user before capturing and ask whether to skip
    media or wait for an upgrade. Otherwise, with `pr.media: "always"`, capture
    the demo without asking. With `pr.media: "ask"`, ask once: "Include a visual
    demo in the PR body?" **No** → skip the block and leave the `## Media`
    section out of `pr.md`. **Yes** → continue.
4.  Capture the demo with the tooling the host provides — on T3 Code, use the
    shared browser tools (`preview_open` with
    `target: { kind: "environment-port", port }`, `preview_snapshot(save: true)`
    for screenshots, or `preview_recording_start` / `preview_recording_stop` for
    recordings, then `t3_preview_close` for any tab you opened); on OpenCode or
    other hosts, use a browser tool, Playwright, or an installed Playwright CLI.
    Prefer a short GIF of the affected flow; a single screenshot is enough for a
    static layout change.
    -   Save it under `.conductor/media/<track-id>/`. Never commit media to the
        repository: binary files on a long-lived branch bloat every future
        clone.
    -   Keep it small: at or below 10 MB, at most 10 fps, a few seconds long.
        Prefer GIF over MP4 unless the user asks for video.
    -   Capture against the branch under review, and note the commit SHA the
        capture demonstrates.
    -   When the host has no capture tooling, say so and skip the media. Never
        fabricate an image and never reference a file that was not captured.
5.  Reference the file in `pr.md` with a path relative to the repository root
    and an alt text, for example
    `![Login error state](.conductor/media/<track-id>/login-error.png)`.
    Section 8.3 uploads it and rewrites the reference to a hosted URL.

### 8.3 Push and Open the PR

1.  Detect a remote with `git remote`. If there is no remote, go to Section 8.4
    with `pr_url: null`; the completion commit is the deliverable.
2.  Push: `git push -u origin <branch>` (or `git push` when the upstream is
    already set).
3.  Read `pr.enabled`. If it is false, go to Section 8.4 with `pr_url: null`;
    the pushed branch is the deliverable.
4.  If `pr.enabled` is true:
    -   **On T3 Code (native PR tools preferred):** When no media needs
        `gh --attach`, prefer T3 Code's native PR tools over forge CLIs:
        -   Inspect any existing PR with `pull_request_read`.
            -   `OPEN`: update the body via `pull_request_update` using the
                contents of `conductor/tracks/<track-id>/pr.md`, and ensure the
                PR is linked via `link_pull_request`.
            -   `MERGED`: record its URL in `pr_url` and continue to Section
                8.4.
            -   `CLOSED`: stop and ask whether to reopen it or open a new PR.
        -   **Create:** call `pull_request_create` with `title`
            (`<type>(<scope>): <track title>`), `body` (contents of `pr.md`),
            and `base` (`pr.base or base_branch`). It pushes the branch, opens
            the PR, and links it to the thread automatically.
        -   When visual media was captured in Section 8.2 and needs GitHub
            upload (`--attach`), use the `gh` CLI path below and immediately
            call `link_pull_request` with the full PR URL so T3 Code tracks it.
    -   **On OpenCode (or CLI fallback):** Use `pr.tool` from the Workflow
        Config. Default: `gh`. Build the title `<type>(<scope>): <track title>`
        and use `pr.base or base_branch` as the base.
    -   **Media (GitHub only):** when Section 8.2 captured media, the upload
        needs `gh` 2.99.0 or later. Check `gh --version`.
        -   Too old → tell the user to update GitHub CLI (`gh upgrade`, or
            install from https://cli.github.com) and ask whether to create the
            PR now without the media or to wait for the update. Never look for
            another upload path.
        -   `pr.tool` is not `gh` → skip the media and say so. Media upload is
            GitHub-only.
    -   **Existing PR:** inspect it with `gh pr view <branch>` (or
        `gh pr list --head <branch>`).
        -   `OPEN`: update the body with
            `gh pr edit <url> --body-file conductor/tracks/<track-id>/pr.md`,
            adding `--attach <media path>` when media was captured.
        -   `MERGED`: record its URL in `pr_url` and continue to Section 8.4.
        -   `CLOSED`: stop and ask whether to reopen it or open a new PR. Do not
            make the completion commit while the PR is closed and unmerged.
    -   **Create:**
        ```bash
        gh pr create \
          --base <pr.base or base_branch> \
          --head <branch> \
          --title "<type>(<scope>): <title>" \
          --body-file conductor/tracks/<track-id>/pr.md \
          --attach .conductor/media/<track-id>/<file>
        ```
        Include `--attach` only when media was captured. Run the command from
        the repository root: `--body-file` paths resolve against the body
        file's directory and then the working directory, and the reference in
        the body must match the `--attach` path.
    -   **`glab`:** use the equivalent `glab mr create` and `glab mr view`/
        `glab mr update` commands with the same source branch, target branch,
        title, and body. Apply the same `OPEN`/`MERGED`/`CLOSED` handling.
        Media is not uploaded for `glab`.
    -   **Other tool:** do not invent commands. Treat PR creation as
        unavailable and continue to Section 8.4 with `pr_url: null`.
5.  Refresh the PR body file **only when media was attached via `gh`** (skip
    when native `pull_request_create` was used without media): run
    `gh pr view <url> --json body` and write the `body` value to
    `conductor/tracks/<track-id>/pr.md` with the file write tool, not a shell
    redirect — `gh` rewrote the local path into the hosted URL, so the archived
    body keeps working links.
6.  If `gh` exits non-zero but prints a PR URL, the PR exists with the
    attachments that succeeded. Report that, keep the PR URL, and continue.
7.  If the configured tool is missing, unauthenticated, or fails, treat PR
    creation as unavailable and continue to Section 8.4 with `pr_url: null`.
    Give the user the host's compare URL:
    -   GitHub:
        `https://github.com/<owner>/<repo>/compare/<base>...<branch>?expand=1`
    -   GitLab: the equivalent merge-request URL for the repository.
8.  Do not poll for merge here. Section 8.5 handles CI watch and merge gate.
    Never merge the PR without an explicit confirmation asked via the question
    tool.
9.  Emit a transcript-visible line:
    `CONDUCTOR_PROGRESS gate=pr-open url=<pr_url|null>`.

### 8.4 Complete and Archive

One commit finishes the track. It is the last commit on the branch; no commit is
made after it, before or after the merge.

1.  Stage any untracked files created inside `conductor/tracks/<track-id>/`
    (such as `pr.md`) first (`git add conductor/tracks/<track-id>`), then run
    `git mv conductor/tracks/<track-id> conductor/archive/<track-id>`. Confirm
    `conductor/tracks/<track-id>` no longer exists on disk.
2.  Update `conductor/tracks.md`: change `[~]` to `[x]` and rewrite the line's
    link to `./archive/<track-id>/index.md`. Keep the line; registry lines are a
    permanent ledger and are never removed.
3.  Update `conductor/archive/<track-id>/metadata.json`:
    -   `status: "complete"`
    -   `archived_at` and `archive_path: "conductor/archive/<track-id>"`
    -   `updated_at`
    -   `pr_url`: the PR URL from Section 8.3, or `null` when there is no PR.
        PR state is not stored; verify it live via `pr_url`. Never amend this
        file after the merge: there is no post-merge commit.
4.  Retire this track's roadmap row. Follow `conductor-roadmap` §3.7 `retire`:
    delete the row in `Now`, `Next`, or `Later` whose `track` cell is
    `<track-id>`. If the file is absent, no row matches, or the match is
    ambiguous, leave it untouched and say so. Never touch other rows or add a
    "Done" section — the roadmap is forward-looking. The registry, archive
    metadata, and PR keep the shipped history.
5.  Stage the archive directory, `conductor/tracks.md`, and
    `conductor/roadmap.md` when step 4 changed it. Commit:
    `chore(conductor): Complete and archive track '<track-id>'`.
    If the PR merge later conflicts on `conductor/roadmap.md`, keep the base's
    other rows and this track's row removed.
6.  Push when a remote exists. This commit must touch only `conductor/**`;
    cleanup relies on that when it compares the branch tip with the PR head.
7.  Emit a transcript-visible line:
    `CONDUCTOR_PROGRESS gate=completion status=archived registry=[x] metadata=conductor/archive/<track-id>/metadata.json`.
8.  Proceed to Section 8.5 when a PR exists. Never merge the PR without an
    explicit confirmation asked via the question tool.

### 8.5 Watch CI and Offer a Merge

When no PR exists (`pr_url` is `null`), skip this section.

**Phase A — Watch CI (`pr.watch_ci: true` only):**

If `pr.watch_ci` is `false`, skip directly to **Phase B — Merge Gate** (in Goal
Mode or when invoked via `implement watch`), or stop with the open PR URL in a
plain non-goal run.

1.  **Snapshot the PR & verify head parity:**
    -   Capture `local_head = git rev-parse HEAD` (the pushed completion commit
        from Section 8.4).
    -   **On T3 Code:** call `pull_request_read(include: ["checks"])` to inspect
        state, draft status, mergeability, reviews, `headSha`, and checks.
    -   **On OpenCode / CLI:**
        `gh pr view <url> --json state,isDraft,mergeable,reviewDecision,headRefOid,statusCheckRollup`.
2.  **Handle post-push check registration:** Because Section 8.4 just pushed the
    completion commit, GitHub may take a few seconds to index `local_head` or
    register workflow runs for it.
    -   On T3 Code, if `headSha != local_head` or checks are still pending /
        registering and `pr.watch_ci` is `true`, proceed to step 3
        (`watch_pull_request`) rather than treating an initial empty checks list
        as "no checks configured".
    -   Only report "no checks configured" when `headSha == local_head` and the
        repository has no status checks for the PR; then continue to Phase B if
        in Goal Mode, or stop otherwise.
3.  **Watch checks:**
    -   **On T3 Code (event-driven — never poll or sleep):** update
        `.conductor/runs/<track-id>.json` with `status: "watching_ci"` and
        `updated_at` (so Conductor's Antigravity `Stop` hook allows 0-turn
        reactive sleep), call `watch_pull_request(url: <url>, until: "checks")`,
        and end your turn to wait for T3 Code's wakeup. Delegated children never
        watch. If an outer goal judge wakes the turn early without a PR event,
        do not call `watch_pull_request` again — wait for the wakeup. When woken
        by T3 Code, set `.conductor/runs/<track-id>.json` `status: "complete"`,
        re-read readiness with `pull_request_read(include: ["checks"])`, and on
        failure pull failing check tails with `ci_logs`. Always call
        `unwatch_pull_request` before handing back to the user.
    -   **On OpenCode / CLI:** Watch with a cap:
        ```bash
        gh pr checks <url> --watch --interval 20
        ```
        Call it once, with the harness timeout set to `pr.watch_timeout_minutes`
        (default 15). `gh` has no timeout flag of its own.
4.  If the call times out or checks are still pending, report the pending checks
    and stop. Say plainly that watching stopped; do not imply CI failed and do
    not promise background monitoring.
5.  If any check failed, report the failing check names (and failing log tail
    from `ci_logs` on T3 Code) and stop. Do not offer a merge. The completion
    commit already exists, so do not add fix commits to the archived track. A
    post-completion CI failure is handled outside this flow: fix it on a new
    track or update the PR manually, then re-run `implement watch`.

**Phase B — Merge Readiness Gate (runs after checks pass, or in Goal Mode when
`pr.watch_ci: false` or no checks are configured):**

6.  Re-read live PR state (`pull_request_read` on T3 Code, or `gh pr view` on
    OpenCode / CLI) and require all of:
    -   `headSha` (or `headRefOid`) equals `git rev-parse HEAD` (confirming the
        archived completion commit is on the PR head)
    -   mergeable (`MERGEABLE`)
    -   not a draft (`isDraft: false`)
    -   review decision is neither `"REVIEW_REQUIRED"` nor
        `"CHANGES_REQUESTED"`

    If a condition fails, report which one, emit
    `CONDUCTOR_STOP reason=awaiting-merge pr=<url> archived=conductor/archive/<track-id>`
    in Goal Mode, and stop. Never bypass required review, branch protection, or
    a draft state. In tower mode, first send
    `CONDUCTOR_REPORT track=<id> status=blocked reason=merge-not-ready evidence=<none>` naming the failed condition in your local report; the tower arbitrates next steps.
    **Tower-mode variant (steps 7–11):** when the run file has
    `control_tower` set, do not ask the question locally. Instead send
    `CONDUCTOR_REPORT track=<id> status=awaiting-merge pr=<url> head=<sha> archived=conductor/archive/<track-id>`
    to the tower (`t3_thread_send(mode: "queue")`, one attempt), emit the
    `CONDUCTOR_STOP reason=awaiting-merge` line, and stop. Steps 8–11 below
    then run unchanged when the tower returns `CONDUCTOR_DECISION …
    action=merge`; `action=leave-open|stop` ends the turn with no local
    question pending; `action=rework` means push the requested fix commits
    on `<branch>`, re-read PR state until `headSha == git rev-parse HEAD`,
    and send a fresh `awaiting-merge` report with the new head. A merge
    rejection in step 10 (e.g. conflicts after the base advanced) is reported
    to the tower as `status=blocked reason=merge-conflict` with the host
    message in `next=` — the tower serializes the merge queue and tells this
    thread to fetch/rebase in its own worktree; never resolve another
    branch's conflicts here. On `action=merge` carrying
    `expect=merged,cleaned`, execute steps 8–11 and write the run-file
    transitions *before* sending (step 11): `status: "merged"` +
    `last_report` = the intended merged line once `MERGED` is proven, then
    `status: "cleaned"` + `last_report` = the intended cleaned line after the
    branch deletions — regardless of send outcome. A later queued
    `CONDUCTOR_REMINDER` turn is an executor turn, not goal continuation:
    re-check the run file and branch state, send any missing expected report
    (one attempt each), otherwise reply that it already reported and stop;
    never reactivate `.conductor/goal.json` for it.
7.  Ask one single-choice question: **Merge now** (Recommended), **Leave open**,
    **Stop**. Use the host's native question tool (`question` on OpenCode,
    `ask_question` on T3 Code / Antigravity); otherwise numbered text options,
    one question at a time. State the order in the question so the sequence is
    explicit: the track is already archived in the completion commit and pushed;
    merging the PR is the second and final step, after which the branch is
    deleted locally and on the remote.
    After asking, emit `CONDUCTOR_STOP reason=awaiting-merge pr=<url> archived=conductor/archive/<track-id>` and stop the goal. This stops the autonomous run only; the user's answer is a direct instruction that you then execute below — it is not a continuation of the goal.
8.  On **Merge now**, merge with the configured method and without deleting
    branches:
    -   **On T3 Code:** call `pull_request_merge` with `expectedHeadSha` (the
        verified `headSha == git rev-parse HEAD` from step 6) and
        `method: <pr.merge_method>` (`merge`, `squash`, or `rebase`; default
        `merge`). Never pass `auto: true`.
    -   **On OpenCode / CLI:**
        ```bash
        gh pr merge <url> --merge
        ```
        Use `--squash` or `--rebase` when `pr.merge_method` says so; default
        `merge`. Never pass `--admin`, `--auto`, or `--delete-branch`. Branch
        deletion stays in Section 9.3.
9.  For `glab`, use `glab mr view` and `glab mr merge` with the same checks and
    the same confirmation.
10. If the host rejects the merge (protection rules, conflicts, stale head),
    report its message verbatim and stop. Do not retry with elevated flags.
11. On success, report the merge commit, then clean up the branch locally and on
    the remote without asking again: the merge you just performed is the proof.
    -   Refresh live PR state (`pull_request_read` on T3 Code, or
        `gh pr view <url> --json state,mergeCommit` on CLI) and require
        `state: "MERGED"` before deleting anything.
    -   Fetch the updated base (`git fetch origin`) so remote-tracking refs
        contain the merge commit.
    -   If the current branch is the merged branch, check out the base branch
        and fast-forward it cleanly (`git merge --ff-only origin/<base_branch>`)
        when possible. When the base is checked out in another worktree, detach
        this worktree's HEAD (`git checkout --detach`) and continue.
    -   `git branch -d <branch>`. If `-d` refuses because local `<base_branch>`
        could not be fast-forwarded or the merge method was `squash`/`rebase`,
        and live PR state confirmed `state: "MERGED"`, use
        `git branch -D <branch>`.
    -   If deletion fails because the branch is checked out in another
        worktree, detach that worktree when it is not the main worktree and
        retry; if it is the main worktree, report it and leave the branch.
    -   `git push origin --delete <branch>` when
        `git ls-remote --heads origin <branch>` still shows the branch.
    -   Then run `references/cleanup.md` (§9.3) for any other merged branches
        and for the background-process step. Do not re-confirm this branch; it
        is gone.
    -   **Tower mode:** after the merge and the branch deletions above,
        report terminal state to the tower — `status=merged` (with `pr` and
        `merge=<merge-sha>`) once `MERGED` is proven, then `status=cleaned`
        once the local/remote branch is gone and any §9.3 cleanup for this
        track finished. `cleaned` is what frees the tower slot. Write each
        transition to the run file *before* sending (status + `last_report` =
        the intended line, `updated_at` refreshed) so the evidence survives a
        forgotten or failed send; if the send fails, also record
        `report_error` and stop.
