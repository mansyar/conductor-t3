# Upgrading from Conductor 1.x

Run this protocol when `upgrade_required` is `true` or the user invoked
`setup upgrade`. This is a migration, not a fresh interview. Preserve what the
project already decided.

If no `conductor/` artifacts exist, there is nothing to upgrade. Run the normal
Section 2 flow. If `upgrade_required` is `false` and the user forced
`setup upgrade`, the project is already on v2. Say so. Offer to regenerate
`workflow.md` or merge `index.md` only if the user wants that; otherwise cancel
without changing anything.

1. **Explain and Choose a Mode:** Explain that the existing `conductor/`
   directory is from an older Conductor version. Offer:
    - **Upgrade in place (Recommended):** keep the context docs and migrate the
      scaffolding and track metadata.
    - **Fresh start:** back up the old directory and run setup from the
      beginning.
    - **Cancel:** leave the project unchanged.

2. **Back Up Before Writing:** For either migrating mode, copy `conductor/` to
   `.conductor/backups/conductor-v1-<timestamp>/`. Create `.conductor/` and add
   it to `.gitignore` first if needed. Confirm the backup exists before
   modifying anything. The backup is local and is not committed.

3. **Preserve Context Documents:** Do not rewrite `product.md`,
   `tech-stack.md`, or `product-guidelines.md` by default.
    - If one is missing, run its section from Section 2.
    - If the user asks for a gap interview, run the relevant coverage checklist
      from Sections 2.1-2.3 and append only the missing answers.
    - Record any unanswered checklist items in the migration report as
      assumptions or open questions. Do not invent product decisions.

4. **Regenerate the Workflow:** Run Section 2.5 against the existing repository
   and context docs. The old `workflow.md` does not contain the Workflow Config
   or Verification Strategy required by the current skills. Write the new file.

5. **Merge the Index:** If `conductor/index.md` exists, update it in place:
    - Add `<!-- conductor-version: 2 -->` after the title if it is absent.
    - Ensure the `## Tracks` section links to `./tracks.md` and `./tracks/`.
    - Ensure the `## Roadmap` section links to `./roadmap.md`.
    - Ensure the Capabilities section links only to artifacts that exist.
    - Preserve unknown sections, custom links, and user-authored notes. Do not
      replace the file with the template.
    If `index.md` is missing, write the template from Section 3.

6. **Scaffold and Ignore:** If missing, create `conductor/tracks.md` with
   `# Tracks` and a blank line, `conductor/tracks/.gitkeep`, and
   `conductor/roadmap.md` from `conductor-roadmap/assets/roadmap-template.md`.
   Never overwrite an existing roadmap. Ensure `.gitignore` contains
   `.conductor/`.

7. **Install Current Subagents / Verify Orchestration:** Run Section 2.7. On T3
   Code, verify `orchestrator_capabilities` without requiring `.opencode/agents/`
   unless the project also uses OpenCode; on other non-OpenCode hosts, note that
   the skills will fall back to the host's general subagent. If the user wants
   the optional project instructions, run Section 2.9 now and include `AGENTS.md`
   in the upgrade commit.

8. **Migrate Track Metadata Only:** For every
   `conductor/tracks/*/metadata.json`, preserve the existing fields and add any
   missing v2 fields:
    - `priority: "medium"`, `depends_on: []`
    - `spec: "spec.md"`, `plan: "plan.md"`
    - `branch: null`, `base_branch: "<configured base>"`, `base_sha: null`
    - `progress: { "phases_total": 0, "phases_verified": 0, "tasks_total": 0, "tasks_done": 0 }`
    - `last_checkpoint: null`
    - `review_verdict: null`, `review_rounds: 0`
    - `doc_sync: "pending"`
    - `pr_url: null`
    - `reverted_at: null`, `revert_commit: null`, `revert_pr_url: null`
    - `archived_at: null`, `archive_path: null`
    - `legacy: true`, `migrated_at: "<ISO timestamp>"`, `migrated_from: "1.x"`

   Mark every track whose metadata was incomplete or whose `spec.md`/`plan.md`
   does not use stable requirement IDs, phase contracts, and task IDs as
   `legacy: true`. Do **not** rewrite old specs or plans automatically. The
   conversion requires judgment, and a bad automatic rewrite is worse than an
   explicit recreate.

9. **Write the Migration Report:** Create `conductor/migration-report.md` from
   `assets/migration-report-template.md`. List every track, its status, what was
   missing, and the recommended action:
    - **Active legacy track:** recreate it with `conductor-new-track`, using the
      old `spec.md` as an import source, then convert or archive the old track.
    - **Completed legacy track:** keep it as historical, or recreate it only if
      the team wants the new review/evidence trail.
    - **Legacy worktrees:** if `.conductor/worktrees/` exists with entries,
      note that v2 runs in the current worktree and creates no worktrees.
      Recommend the user run `git worktree prune` and delete the directory
      manually after checking the entries are no longer needed.
    - **Reverted/abandoned legacy track:** leave it marked `[-]`; do not revive
      it automatically.

10. **Commit the Upgrade:** Stage `conductor/`, `.gitignore` if changed,
    installed `.opencode/agents/` files, and `AGENTS.md` if the optional block
    was added. Do not stage `.conductor/backups/`. Commit:
    `conductor(setup): Upgrade Conductor to v2`.

11. **Explain the Limits:** Tell the user that legacy tracks are intentionally
    blocked by `conductor-implement`, `conductor-review`, and phase revert until
    they are recreated or manually repaired. `conductor-status` will show them
    as `legacy`. When a track is repaired, remove `legacy: true` from its
    metadata and update the plan/spec to the v2 contract.

**Fresh-start variant:** after the backup in step 2, do not run steps 3-10.
Instead run the normal Section 2 flow, including Section 2.9 if the user wants
the optional project instructions, then Section 3. The old directory remains in
`.conductor/backups/`; History in Git still contains the old files.
