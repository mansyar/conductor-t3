# Issues & Roadmap Debt Capture (§8.1–§8.4)

Loaded on demand when `conductor-review` finishes with leftover findings,
deferred debt, or out-of-scope discoveries. Skip completely on a clean `PASS`
with no follow-ups.

---

### 8.1 When to Create Issues

First apply `review.issues.min_severity`: `low` includes all findings, `medium`
excludes Low, and `high` includes only Critical/High. Findings below the
threshold are still recorded in `review.md` Debt with the reason they were not
filed; never drop them silently.

-   Medium finding that cannot be fixed in the phase: one issue per finding.
-   Low findings that are subjective or outside the fix phase: if
    `review.issues.group_low` is true, group them by area into one issue per
    track/area; otherwise create one issue per finding.
-   Out-of-scope discovery: one issue and one roadmap follow-up (Section 8.4).
-   Critical/High that could not be resolved: one issue, plus the override
    recorded in `review.md`.

If `review.issues.enabled` is false, record everything in `review.md` Debt.

### 8.2 Confirmation Gate

1.  After the final verdict and the last re-review, show the proposed batch:
    title, severity, grouping, and labels.
2.  Ask for one confirmation: **Create**, **Edit**, or **Skip**. Do not ask once
    per issue.
3.  If there are no leftover findings, skip this section.
4.  If `review.issues.auto_create` is true, create without the gate. The default
    is `false`.
5.  In a non-interactive run or when `gh` is unavailable/unauthenticated, write
    the proposals to `review.md` Debt and skip creation.

### 8.3 Creation Rules

-   Search existing open issues first:
    `gh issue list --search "<finding>"`. If an open issue already covers it,
    link/comment instead of duplicating.
-   Create at most 10 issues per batch.
-   Use `review.issues.labels` from the Workflow Config, plus
    `severity:<level>` when that label already exists. Add an area label only
    when the repository already uses one. Do not create new labels silently.
-   Title: `[conductor] <severity>: <short finding>`.
-   Body:

    ```markdown
    ## Context

    - Track: `<track-id>`
    - Branch: `<branch>`
    - Review: `conductor/tracks/<track-id>/review.md` (or `revert-review.md` on a revert branch)
    - Finding: `<F-id>` / Phase `<n>`

    ## What

    <the finding>

    ## Why it matters

    <impact and risk>

    ## Where

    `<file>:<line>`

    ## Suggested fix

    <concrete change>

    ## Acceptance criteria

    - [ ] <testable condition>

    ## Notes

    <deferred from PR/issue link, if any>
    ```

-   For a grouped Low issue, use a checklist of entries with `file:line` and a
    one-line fix.
-   Record every issue URL in `review.md` Debt and in the PR template's
    **Follow-ups** section. On T3 Code, also call `link_issue` for each created
    or linked issue URL so T3 Code shows it beside the thread.
-   Commit the updated review artifact:
    `conductor(review): Record follow-up issues for track '<track-id>'` (or
    `... for revert of '<track-id>'` on a revert branch).

### 8.4 Roadmap Capture

For every unresolved finding filed as an issue above — and for out-of-scope
discoveries in particular — also invoke the `conductor-roadmap` skill's
`follow-up` operation with a one-line `title` and
`origin: review:<track-id>` (or `origin: revert:<track-id>` on a revert branch).
This captures a `Next` roadmap item tagged with its origin track. Never hand-edit
`conductor/roadmap.md` yourself.

-   Capture happens inside the Section 8.2 confirmation gate (or with
    `auto_create`): **Create** files both the issue and the roadmap follow-up;
    **Skip** files neither.
-   If `gh` is unavailable or unauthenticated, still capture the roadmap
    follow-up — it is local — and record the issue proposal in `review.md` Debt.
-   Record the returned `RM-<n>` id in `review.md` Debt next to the issue link
    and in the PR template's **Follow-ups** section, so the issue and the
    roadmap item are cross-referenced.
-   If `review.issues.enabled` is false, capture roadmap follow-ups for
    out-of-scope discoveries only (the Debt still records every finding).
