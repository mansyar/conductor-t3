#!/usr/bin/env python3
"""Conductor Antigravity Stop hook: async-aware autonomous goal continuation.

Replaces Antigravity's built-in `/goal` stop hook for Conductor track runs so
the primary agent can sleep cleanly with 0 turns while T3 Code async delegates
(`delegate_task`) or PR CI watches (`watch_pull_request`) are in flight, while
still nudging the primary agent to continue if it stops prematurely between
phases, verification, review, or PR creation.

Contract (Antigravity `Stop` hook):
- Reads camelCase JSON payload from stdin.
- Writes `{}` to stdout to allow the turn to end / sleep cleanly.
- Writes `{"decision": "continue", "reason": "..."}` to force continuation.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Run statuses where an external async worker (delegate_task / watch_pull_request)
# owns execution and will reactively wake this thread on completion.
ASYNC_WAIT_STATUSES = frozenset({"running", "rework", "reviewing", "watching_ci"})

# Run statuses representing a hard stop boundary that must not auto-continue.
HARD_STOP_RUN_STATUSES = frozenset({"failed", "blocked"})

DEFAULT_MAX_STALLED = 3

STOP_LINE_RE = re.compile(r"\bCONDUCTOR_STOP\b(?:\s+reason=([^\s]+))?")
MERGED_LINE_RE = re.compile(r"\bCONDUCTOR_PROGRESS\b[^\n]*\bgate=merged\b")
COMPLETION_LINE_RE = re.compile(r"\bCONDUCTOR_PROGRESS\b[^\n]*\bgate=completion\b")
GOAL_TERMINAL_RE = re.compile(r"<!--\s*GOAL_(?:COMPLETE|CANCELLED)\s*-->")
USER_CANCEL_RE = re.compile(r"^\s*(?:stop|cancel|abort|halt|pause)\b", re.IGNORECASE)
SUBAGENT_BRIEF_RE = re.compile(
    r"\.conductor[/\\]runs[/\\][^\s]+(?:phase-[^\s]*brief|review-brief)",
    re.IGNORECASE,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _find_workspace_root(payload: dict[str, Any]) -> Path | None:
    raw = payload.get("cwd")
    if not raw:
        ws = payload.get("workspacePaths")
        if isinstance(ws, list) and ws:
            raw = ws[0]
    if not raw or not isinstance(raw, str):
        return None

    start = Path(raw)
    if not start.exists():
        return None

    # Walk upward to locate `.conductor/goal.json`, stopping at repo root (`.git`)
    # or filesystem root.
    cur = start.resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / ".conductor" / "goal.json").is_file():
            return candidate
        if (candidate / ".git").exists():
            return candidate
    return cur


def _deactivate_goal(goal_path: Path, goal: dict[str, Any], reason: str) -> None:
    updated = dict(goal)
    updated["active"] = False
    updated["stopped_reason"] = reason
    updated["updated_at"] = _now_iso()
    _write_json_atomic(goal_path, updated)


def _inspect_transcript(transcript_path: str | None) -> dict[str, Any]:
    """Inspect the latest turn (after the last USER_INPUT) in Antigravity's JSONL transcript."""
    info: dict[str, Any] = {
        "stop_reason": None,
        "has_merged": False,
        "has_completion": False,
        "has_goal_terminal": False,
        "has_pending_question": False,
    }
    if not transcript_path:
        return info

    path = Path(transcript_path)
    if not path.is_file():
        return info

    try:
        # Read tail bounded to the last 256 KB so large transcripts stay fast.
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > 262_144:
                fh.seek(size - 262_144)
                fh.readline()  # discard partial line
            raw_lines = fh.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return info

    entries: list[dict[str, Any]] = []
    for line in raw_lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            entries.append(obj)

    if not entries:
        return info

    # Slice to steps since the last explicit USER_INPUT.
    last_user_idx = -1
    for i, entry in enumerate(entries):
        if entry.get("type") == "USER_INPUT":
            last_user_idx = i
    turn_entries = entries[last_user_idx + 1 :] if last_user_idx >= 0 else entries

    # Scan planner responses in the current turn (newest first for stop reason).
    for entry in reversed(turn_entries):
        if entry.get("type") != "PLANNER_RESPONSE":
            continue
        content = str(entry.get("content") or "")
        if not info["stop_reason"]:
            m = STOP_LINE_RE.search(content)
            if m:
                info["stop_reason"] = m.group(1) or "conductor-stop"
        if MERGED_LINE_RE.search(content):
            info["has_merged"] = True
        if COMPLETION_LINE_RE.search(content):
            info["has_completion"] = True
        if GOAL_TERMINAL_RE.search(content):
            info["has_goal_terminal"] = True

    # Only treat an interactive question as pending when the very last step in
    # the turn is a planner call to `ask_question`/`question` with no tool
    # result recorded after it.
    if turn_entries:
        last_entry = turn_entries[-1]
        if last_entry.get("type") == "PLANNER_RESPONSE":
            tool_calls = last_entry.get("tool_calls") or []
            if isinstance(tool_calls, list):
                for tc in tool_calls:
                    if isinstance(tc, dict) and tc.get("name") in ("ask_question", "question"):
                        info["has_pending_question"] = True

    return info


def _parse_phase_counts(plan_path: Path) -> tuple[int, int] | None:
    """Return (verified_phases, total_phases) for implementation phases in plan.md."""
    try:
        text = plan_path.read_text(encoding="utf-8")
    except OSError:
        return None

    sections = re.split(r"(?m)^##\s+Phase\s+", text)
    if len(sections) <= 1:
        return None

    total = 0
    verified = 0
    for sec in sections[1:]:
        header = sec.splitlines()[0] if sec else ""
        # Exclude review-fix phases (`Phase R1: ...`).
        if re.match(r"^R\d+\b", header.strip(), re.IGNORECASE):
            continue
        total += 1
        if re.search(r"(?mi)^\s*(?:-\s*)?\*\*Status:\*\*\s*verified\b", sec):
            verified += 1
    return (verified, total)


def _iter_track_run_files(root: Path, track_id: str) -> list[Path]:
    """Return all `.conductor/runs/` JSON state files associated with `track_id`."""
    runs_dir = root / ".conductor" / "runs"
    if not runs_dir.is_dir():
        return []

    seen: set[Path] = set()
    files: list[Path] = []

    def _add(p: Path) -> None:
        if p.is_file() and p not in seen:
            seen.add(p)
            files.append(p)

    _add(runs_dir / f"{track_id}.json")
    for p in sorted(runs_dir.glob(f"{track_id}-*.json")):
        _add(p)
    sub_dir = runs_dir / track_id
    if sub_dir.is_dir():
        for p in sorted(sub_dir.glob("*.json")):
            _add(p)
    return files


def _compute_progress_fingerprint(root: Path, track_id: str) -> str:
    hasher = hashlib.sha256()

    # Best-effort git HEAD.
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if proc.returncode == 0:
            hasher.update(proc.stdout.strip().encode("utf-8"))
    except (OSError, subprocess.SubprocessError):
        pass

    candidate_files = [
        *_iter_track_run_files(root, track_id),
        root / "conductor" / "tracks.md",
        root / "conductor" / "tracks" / track_id / "plan.md",
        root / "conductor" / "tracks" / track_id / "metadata.json",
        root / "conductor" / "tracks" / track_id / "review.md",
        root / "conductor" / "tracks" / track_id / "pr.md",
        root / "conductor" / "archive" / track_id / "metadata.json",
    ]
    for path in candidate_files:
        hasher.update(str(path.name).encode("utf-8"))
        try:
            data = path.read_bytes()
            hasher.update(hashlib.sha256(data).digest())
        except OSError:
            hasher.update(b"<missing>")

    return hasher.hexdigest()[:16]


def _check_active_async_wait(root: Path, track_id: str) -> tuple[str | None, str | None]:
    """Return (wait_status, hard_stop_status) from `.conductor/runs/`.

    Scans the primary run file, per-phase/review sibling files
    (`<track-id>-*.json` and `<track-id>/*.json`), and optional `workers` /
    `phases` / `active_phases` entries so parallel phase runs sleep cleanly
    until every concurrent worker finishes. Active waits always take precedence
    over a completed or failed sibling.
    """
    hard_stop: str | None = None
    for run_path in _iter_track_run_files(root, track_id):
        run_data = _read_json(run_path)
        if not run_data:
            continue

        statuses: list[str] = []
        top_status = str(run_data.get("status") or "").strip().lower()
        if top_status:
            statuses.append(top_status)

        for list_key in ("workers", "phases", "active_phases"):
            entries = run_data.get(list_key)
            if isinstance(entries, list):
                for entry in entries:
                    if isinstance(entry, dict):
                        st = str(entry.get("status") or "").strip().lower()
                        if st:
                            statuses.append(st)

        for st in statuses:
            if st in ASYNC_WAIT_STATUSES:
                return (st, None)
            if st in HARD_STOP_RUN_STATUSES and hard_stop is None:
                hard_stop = st

    return (None, hard_stop)


def evaluate_stop(payload: dict[str, Any]) -> dict[str, Any]:
    """Core Stop hook decision function. Returns `{}` to allow stop, or `{"decision": "continue", ...}`."""
    if not isinstance(payload, dict):
        return {}

    # 1. Only intercept normal NO_TOOL_CALL endings.
    term_reason = payload.get("terminationReason")
    if term_reason and term_reason != "NO_TOOL_CALL":
        return {}

    # 2. If Antigravity itself reports active background tasks/subagents, let it sleep.
    if payload.get("fullyIdle") is False:
        return {}

    # 3. Never hijack a Conductor phase/review subagent.
    last_input = str(payload.get("lastUserInput") or "")
    if SUBAGENT_BRIEF_RE.search(last_input):
        return {}

    # 4. Locate workspace and active `.conductor/goal.json`.
    root = _find_workspace_root(payload)
    if root is None:
        return {}

    goal_path = root / ".conductor" / "goal.json"
    goal = _read_json(goal_path)
    if not goal or goal.get("active") is not True:
        return {}

    track_id = str(goal.get("track") or "").strip()
    if not track_id:
        return {}

    # 5. Respect conversation scoping so other threads in the same repo are untouched.
    conv_id = str(payload.get("conversationId") or "").strip()
    goal_conv_id = str(goal.get("conversation_id") or "").strip()
    if goal_conv_id and conv_id and goal_conv_id != conv_id:
        return {}

    # 6. Respect explicit user cancellation in the latest user prompt.
    if USER_CANCEL_RE.match(last_input):
        _deactivate_goal(goal_path, goal, "user-cancelled")
        return {}

    # 7. Check transcript boundaries (CONDUCTOR_STOP, merged, goal markers, pending ask_question).
    transcript_info = _inspect_transcript(payload.get("transcriptPath"))
    if transcript_info["stop_reason"]:
        _deactivate_goal(goal_path, goal, transcript_info["stop_reason"])
        return {}
    if transcript_info["has_merged"] or transcript_info["has_goal_terminal"]:
        _deactivate_goal(goal_path, goal, "completed")
        return {}
    if transcript_info["has_pending_question"]:
        # Let the user answer the modal without interrupting.
        return {}

    # 8. Core async wait guard: sleep cleanly when delegate_task / review / watch_pull_request is running.
    wait_status, hard_stop = _check_active_async_wait(root, track_id)
    if wait_status:
        return {}
    if hard_stop:
        _deactivate_goal(goal_path, goal, f"run-{hard_stop}")
        return {}

    # 9. Check whether the track is already archived and complete without a pending PR merge prompt.
    archive_meta = _read_json(root / "conductor" / "archive" / track_id / "metadata.json")
    if archive_meta and archive_meta.get("status") == "complete":
        if archive_meta.get("pr_url") is None and transcript_info["has_completion"]:
            _deactivate_goal(goal_path, goal, "archived-no-pr")
            return {}

    # 10. Stall guard: avoid infinite loops when no Conductor state or commit changes.
    max_stalled = goal.get("max_stalled_continuations")
    if not isinstance(max_stalled, int) or max_stalled < 1:
        max_stalled = DEFAULT_MAX_STALLED

    fingerprint = _compute_progress_fingerprint(root, track_id)
    prev_fingerprint = goal.get("last_progress_fingerprint")
    stalled_count = goal.get("stalled_continuations")
    if not isinstance(stalled_count, int) or stalled_count < 0:
        stalled_count = 0

    if fingerprint == prev_fingerprint:
        if stalled_count >= max_stalled:
            _deactivate_goal(goal_path, goal, "stalled")
            return {}
        next_stalled = stalled_count + 1
    else:
        next_stalled = 1

    updated_goal = dict(goal)
    if conv_id and not goal_conv_id:
        updated_goal["conversation_id"] = conv_id
    updated_goal["last_progress_fingerprint"] = fingerprint
    updated_goal["stalled_continuations"] = next_stalled
    updated_goal["updated_at"] = _now_iso()
    _write_json_atomic(goal_path, updated_goal)

    # Build a crisp continuation nudge naming the current Conductor state.
    status_bits: list[str] = []
    if archive_meta and archive_meta.get("status") == "complete":
        status_bits.append("track is archived; finish Section 8.5 (ask the merge question via the question tool and emit CONDUCTOR_STOP reason=awaiting-merge)")
    else:
        plan_counts = _parse_phase_counts(root / "conductor" / "tracks" / track_id / "plan.md")
        if plan_counts is not None:
            verified, total = plan_counts
            status_bits.append(f"phases verified: {verified}/{total}")
        meta = _read_json(root / "conductor" / "tracks" / track_id / "metadata.json")
        if meta and meta.get("review_verdict"):
            status_bits.append(f"review verdict: {meta['review_verdict']}")

    state_summary = f" ({'; '.join(status_bits)})" if status_bits else ""
    reason = (
        f"Conductor autonomous goal is active for track '{track_id}'{state_summary}. "
        "No subagent or CI watch is currently marked running in `.conductor/runs/`. "
        "Continue autonomously to the next step per `conductor-implement` without asking to proceed. "
        "If launching a delegate or CI watch, update `.conductor/runs/<track-id>.json` first so you can sleep cleanly; "
        "if blocked or awaiting merge, emit `CONDUCTOR_STOP reason=<reason>`."
    )
    return {
        "decision": "continue",
        "reason": reason,
    }


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except (OSError, ValueError):
        print("{}")
        return 0

    result = evaluate_stop(payload)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
