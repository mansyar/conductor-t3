# Phase Brief

- Track: <track-id> — <title>
- Phase: <n> — <name>
- Branch: <branch> (already checked out; do not switch)
- Phase base: <sha>

## Read

- conductor/tracks/<track-id>/spec.md
- conductor/tracks/<track-id>/plan.md (Phase <n> only)
- conductor/tech-stack.md
- conductor/workflow.md (Verification Strategy and Workflow Config)
- conductor/code_styleguides/<relevant>.md
- conductor/tracks/<track-id>/review.md (Phase R<n> only; include finding IDs)

## Phase contract

- Goal: <goal>
- Covers: <FR/NFR/AC IDs>
- Touches: <glob paths>
- Verification: <exact command>

## Tasks

- P<n>.T1: <task>
  - P<n>.T1.1: <sub-task>
- P<n>.T2: <task>

## External Inputs (optional — omit if none)

<!-- Pre-fetched URLs, pinned checksums, API snippets, or external context gathered by the primary agent since phase subagents do not use the web. -->

## Evidence

Write the phase report to:
conductor/tracks/<track-id>/verification/phase-<n>.md

Include: title; track, phase, date, branch, base and head commits; result
(verified / failed / blocked / partial); a commands table (layer, command, exit,
summary); an acceptance-criteria table (ID, criterion, evidence, status);
evidence paths; deviations; and notes.

## Rules

- Do not edit plan.md, spec.md, metadata.json, tracks.md, conductor/index.md,
  product docs, review.md, or pr.md.
- Outside code and tests within Touches, you may write only your evidence file
  and artifacts under .conductor/evidence/.
- Stay within Touches. If the goal requires a file outside Touches, make the
  smallest necessary change and record it in deviations.
- If a product or design decision is required, stop and report blocked.
- Do not spawn subagents, ask the user questions, or use the web.
- Run EVERY verification, test, lint, and build command **synchronously in the
  foreground** and wait for each command to exit before moving on. Never
  background commands and never end your turn with a partial "still running /
  awaiting results" message before `phase-<n>.md` is written and you emit the
  final JSON report.
- Prefer the native read, grep, and glob tools over shell equivalents.
- Do not run git push, merge, rebase, reset, clean, switch, checkout, tag, or
  stash.
- Commit task-level changes with conventional messages. Do not amend. Commit the
  evidence file too, or leave it uncommitted for the primary state commit.
- Run the verification command exactly as written. Retry a failing fix at most
  twice. If it still fails, report failed; do not claim success.
- <!-- Include the bullet below ONLY when launching a standalone OpenCode `.opencode/agents/conductor-phase.md` subagent; omit for T3 Code delegates: -->
  If a tool call returns "permission denied", the action is not permitted for
  you. Do not retry, rephrase, or work around it (no pipes, no `&&` chains, no
  wrapper binary, no Code Mode). Bound git output with flags (`git log --oneline
  --max-count=20 <range>`, `git diff --stat`, `git show --stat <sha>`). Your
  shell covers git inspection, `git add`/`git commit` (never `--amend`), and the
  Verification command above; report anything else or anything denied in
  `blockers` with status `"blocked"`.
- End with only this JSON report:

```json
{
  "phase": "<n>",
  "status": "verified | failed | blocked",
  "tasks": [
    { "id": "P1.T1", "status": "done | partial | failed", "commits": ["abc1234"] }
  ],
  "commits": ["abc1234"],
  "files_changed": ["src/example.ts"],
  "verification": {
    "command": "<exact command>",
    "exit_code": 0,
    "evidence": "conductor/tracks/<track-id>/verification/phase-<n>.md"
  },
  "deviations": [{ "file": "src/example.ts", "reason": "..." }],
  "blockers": [
    { "command": "<exact command that was denied>", "why": "..." , "expected": "..." }
  ],
  "notes": "..."
}
```
