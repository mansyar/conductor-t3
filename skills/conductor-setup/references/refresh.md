# Maintenance Refresh (Initialized Project)

Run this protocol when the project is already initialized (`setup_complete` is
`true`). The goal is to pick up changes in the skill's own templates without
re-interviewing the project.

1. **Compare the Configuration:** Read the `## Workflow Config` block of
   `conductor/workflow.md` and the `## Workflow Config` block of
   `assets/workflow.md`. List the keys the template defines that the project
   does not have. Compare only this block; report other template changes as
   informational, not as work to do. Also check that `conductor/roadmap.md`
   exists and that `conductor/index.md` has a `## Roadmap` link to it.
2. **Compare the Installed Agents:** On a standalone OpenCode host — or in any
   dual-host project where `.opencode/agents/` already exists — read the
   template version comment in `.opencode/agents/conductor-phase.md` and
   `.opencode/agents/conductor-reviewer.md` and compare it with the comment in
   `assets/agents/`. A different version means the installed agent is stale.
   Also flag an installed file that still contains a `PROJECT COMMANDS` or
   `PROJECT CHECKS` marker block. On T3 Code without `.opencode/agents/`, skip
   this agent-file check.
3. **Report:** Show one short list of what is out of date: missing config keys
   with their defaults, stale agent files, a missing `roadmap.md` or index link,
   and any other template change worth knowing. When nothing is out of date,
   say the project is current and HALT.
4. **Offer a Single-Choice Question:**
   -   **Refresh (Recommended):** add the missing config keys with their
       defaults, keep every existing value, and refresh the agent files.
   -   **Refresh and review every field:** run the full Section 2.5 interview in
       Customize mode, rewrite `workflow.md`, then refresh the agent files.
   -   **Keep everything:** change nothing and HALT.
   -   **Cancel:** change nothing and HALT.
5. **Apply a Config Refresh:** Edit `conductor/workflow.md` in place. Keep the
   existing text, values, and ordering; add each missing key with the default
   from the template, in the template's own section. Do not reformat the file
   and do not remove values the project set. If `roadmap.md` is missing, create
   it from `conductor-roadmap/assets/roadmap-template.md`; if the index lacks a
   `## Roadmap` link, add it in place. Never overwrite an existing roadmap.
   Leave the files uncommitted and say so — Conductor commits are owned by
   `conductor-implement`.
6. **Refresh the Agents:** When on standalone OpenCode or when
   `.opencode/agents/` already exists, run Section 2.7. The agent files already
   exist, so its Keep / Replace / Back up and Replace question applies. After
   the refresh, each installed file must have no marker block and at least one
   shell allow rule per configured command. On T3 Code without
   `.opencode/agents/`, skip agent file installation.
7. **Report and Halt:** List the config keys added, the agent files refreshed,
   and the files left unchanged. A refresh never starts a track and never
   touches `conductor/tracks/`.
