#!/usr/bin/env python3
"""Deterministic §4.7/§4.8 phase verification & squash-guard inspector.

Runs in a single read-only call to validate:
1. Working tree cleanliness (ignoring `.conductor/` and the phase evidence file).
2. State & secret ownership guards (`conductor/**` and `.env*`).
3. `Touches` scope compliance against `plan.md` (or `--touches`).
4. Phase evidence file existence and primary verification marker.
5. Squash guard (empty range, merge commits, unreported commits, fallback range).
6. Exact `plan.md` progress counts (excluding `Phase R<n>` review-fix phases).
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

PHASE_HEADING_RE = re.compile(r"^##\s+Phase\s+([^\s:]+)\s*:\s*(.*)$", re.IGNORECASE)
REVIEW_PHASE_ID_RE = re.compile(r"^R\d+$", re.IGNORECASE)
STATUS_RE = re.compile(r"(?mi)^\s*(?:-\s*)?\*\*Status:\*\*\s*([^\s]+)")
TOUCHES_RE = re.compile(r"(?mi)^\s*(?:-\s*)?\*\*Touches:\*\*\s*(.+)$")
TASK_RE = re.compile(r"^\s*-\s*\[( |x|X)\]\s*\*\*P\d+\.T\d+(?:\.\d+)*\b")

ALLOWED_ENV_NAMES = frozenset({".env.example", ".env.sample", ".env.template"})


def _run_git(cwd: Path, *args: str) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except OSError as exc:
        return 1, "", str(exc)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _norm_path(p: str) -> str:
    s = p.replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s.lstrip("/")


def _parse_plan(plan_text: str) -> dict[str, Any]:
    """Parse implementation phase/task counts and per-phase Touches globs."""
    phases_total = 0
    phases_verified = 0
    tasks_total = 0
    tasks_done = 0
    touches_by_phase: dict[str, list[str]] = {}

    current_id: str | None = None
    current_is_review = False
    current_lines: list[str] = []

    def _flush() -> None:
        nonlocal phases_total, phases_verified, tasks_total, tasks_done
        if current_id is None:
            return
        body = "\n".join(current_lines)
        tm = TOUCHES_RE.search(body)
        if tm:
            raw_items = [
                item.strip().strip("`").strip()
                for item in tm.group(1).split(",")
                if item.strip()
            ]
            touches_by_phase[current_id.upper()] = [
                _norm_path(x) for x in raw_items if x and x.lower() not in ("none", "n/a", "—", "-")
            ]
        else:
            touches_by_phase[current_id.upper()] = []

        if current_is_review:
            return

        phases_total += 1
        sm = STATUS_RE.search(body)
        if sm and sm.group(1).strip().lower() == "verified":
            phases_verified += 1

        for line in current_lines:
            m = TASK_RE.match(line)
            if m:
                tasks_total += 1
                if m.group(1).lower() == "x":
                    tasks_done += 1

    for line in plan_text.splitlines():
        hm = PHASE_HEADING_RE.match(line.strip())
        if hm:
            _flush()
            current_id = hm.group(1).strip()
            current_is_review = bool(REVIEW_PHASE_ID_RE.match(current_id))
            current_lines = []
        elif current_id is not None:
            current_lines.append(line)
    _flush()

    return {
        "phases_total": phases_total,
        "phases_verified": phases_verified,
        "tasks_total": tasks_total,
        "tasks_done": tasks_done,
        "touches_by_phase": touches_by_phase,
    }


def _matches_touch(file_path: str, pattern: str) -> bool:
    fp = _norm_path(file_path)
    pat = _norm_path(pattern)
    if not pat:
        return False
    # Directory prefix (e.g. `src/auth/` or `src/auth` matching `src/auth/a.ts`)
    if pat.endswith("/"):
        return fp.startswith(pat)
    if fp == pat or fp.startswith(pat + "/"):
        return True
    # Standard glob match, including `**` normalized to `*` for fnmatch
    if fnmatch.fnmatch(fp, pat):
        return True
    if "**/" in pat and fnmatch.fnmatch(fp, pat.replace("**/", "")):
        return True
    if "**" in pat and fnmatch.fnmatch(fp, pat.replace("**", "*")):
        return True
    return False


def _is_secret_file(file_path: str) -> bool:
    name = os.path.basename(_norm_path(file_path)).lower()
    if name in ALLOWED_ENV_NAMES:
        return False
    return name == ".env" or name.startswith(".env.")


def _resolve_phase_base(root: Path, track_id: str, phase: str, explicit_base: str | None) -> str | None:
    if explicit_base:
        return explicit_base
    candidates = [
        root / ".conductor" / "runs" / f"{track_id}-phase-{phase}.json",
        root / ".conductor" / "runs" / f"{track_id}.json",
    ]
    for path in candidates:
        data = _read_json(path)
        if data and data.get("phase_base"):
            return str(data["phase_base"])
    return None


def inspect_phase(
    root: Path,
    track_id: str,
    phase: str,
    *,
    phase_base: str | None = None,
    reported_commits: list[str] | None = None,
    touches_override: list[str] | None = None,
) -> dict[str, Any]:
    root = root.resolve()
    evidence_rel = _norm_path(f"conductor/tracks/{track_id}/verification/phase-{phase}.md")
    evidence_path = root / evidence_rel

    plan_path = root / "conductor" / "tracks" / track_id / "plan.md"
    plan_text = plan_path.read_text(encoding="utf-8") if plan_path.is_file() else ""
    parsed_plan = _parse_plan(plan_text) if plan_text else {
        "phases_total": 0,
        "phases_verified": 0,
        "tasks_total": 0,
        "tasks_done": 0,
        "touches_by_phase": {},
    }

    resolved_base = _resolve_phase_base(root, track_id, phase, phase_base)
    _, head_sha, _ = _run_git(root, "rev-parse", "HEAD")

    # Prefer `Touches` from `phase_base` so a subagent cannot bypass scope by editing plan.md.
    touches_source_plan = parsed_plan
    if touches_override is None and resolved_base:
        rc_bp, base_plan_text, _ = _run_git(
            root, "show", f"{resolved_base}:conductor/tracks/{track_id}/plan.md"
        )
        if rc_bp == 0 and base_plan_text:
            touches_source_plan = _parse_plan(base_plan_text)

    touches = (
        [_norm_path(x) for x in touches_override if x.strip()]
        if touches_override is not None
        else touches_source_plan["touches_by_phase"].get(phase.upper(), [])
    )

    # 1. Working tree check (ignoring `.conductor/` and this phase's evidence file/dir)
    _, st_out, _ = _run_git(root, "status", "--porcelain")
    unexpected_dirty: list[str] = []
    evidence_dir = _norm_path(f"conductor/tracks/{track_id}/verification/")
    for raw_line in st_out.splitlines():
        if len(raw_line) < 4:
            continue
        path_part = raw_line[3:].strip()
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1].strip()
        norm = _norm_path(path_part)
        if (
            norm == ".conductor"
            or norm.startswith(".conductor/")
            or norm == evidence_rel
            or norm == evidence_dir
            or norm == evidence_dir.rstrip("/")
        ):
            continue
        unexpected_dirty.append(norm)

    # 2. Diff files & ownership / Touches checks
    changed_files: list[str] = []
    state_violations: list[str] = []
    secret_violations: list[str] = []
    in_touches: list[str] = []
    outside_touches: list[str] = []

    if resolved_base:
        rc_diff, diff_out, _ = _run_git(root, "diff", "--name-only", f"{resolved_base}..HEAD")
        if rc_diff == 0 and diff_out:
            changed_files = [_norm_path(line) for line in diff_out.splitlines() if line.strip()]

    for fp in changed_files:
        if fp.startswith("conductor/") and fp != evidence_rel:
            state_violations.append(fp)
        if _is_secret_file(fp):
            secret_violations.append(fp)
        if fp == evidence_rel:
            continue
        if not touches or any(_matches_touch(fp, pat) for pat in touches):
            in_touches.append(fp)
        else:
            outside_touches.append(fp)

    # 3. Evidence check
    evidence_exists = evidence_path.is_file()
    has_primary_verification = False
    if evidence_exists:
        ev_text = evidence_path.read_text(encoding="utf-8", errors="replace")
        has_primary_verification = bool(re.search(r"(?mi)^##\s+Primary verification\b", ev_text))

    # 4. Squash guard
    full_commits: list[str] = []
    short_commits: list[str] = []
    merge_commits: list[str] = []
    unreported_commits: list[str] = []

    if resolved_base:
        rc_rev, rev_out, _ = _run_git(root, "rev-list", "--reverse", f"{resolved_base}..HEAD")
        if rc_rev == 0 and rev_out:
            full_commits = [c.strip() for c in rev_out.splitlines() if c.strip()]
            short_commits = [c[:7] for c in full_commits]

        rc_m, m_out, _ = _run_git(root, "rev-list", "--merges", f"{resolved_base}..HEAD")
        if rc_m == 0 and m_out:
            merge_commits = [c.strip()[:7] for c in m_out.splitlines() if c.strip()]

        if reported_commits is not None:
            reported_norm = [c.strip().lower() for c in reported_commits if c.strip()]
            for full_sha in full_commits:
                low = full_sha.lower()
                if not any(low.startswith(r) or r.startswith(low) for r in reported_norm):
                    unreported_commits.append(full_sha[:7])

    is_empty = len(full_commits) == 0
    can_squash = bool(resolved_base) and (not is_empty) and (not merge_commits) and (not unreported_commits)
    fallback_range = (
        f"{short_commits[0]}..{short_commits[-1]}" if len(short_commits) >= 2
        else (short_commits[0] if short_commits else None)
    )

    blockers: list[str] = []
    if not resolved_base:
        blockers.append("phase_base could not be resolved (pass --phase-base or ensure run file exists).")
    if unexpected_dirty:
        blockers.append(f"Working tree has unexpected dirty files: {', '.join(unexpected_dirty)}")
    if state_violations:
        blockers.append(f"Subagent modified forbidden conductor state files: {', '.join(state_violations)}")
    if secret_violations:
        blockers.append(f"Subagent modified secret/env files: {', '.join(secret_violations)}")
    if is_empty and resolved_base:
        blockers.append(f"Commit range {resolved_base[:7]}..HEAD is empty.")
    if not evidence_exists:
        blockers.append(f"Missing phase evidence file: {evidence_rel}")

    return {
        "track": track_id,
        "phase": phase,
        "phase_base": resolved_base,
        "head": head_sha or None,
        "working_tree": {
            "clean": len(unexpected_dirty) == 0,
            "unexpected_dirty": unexpected_dirty,
        },
        "files": {
            "touches": touches,
            "changed": changed_files,
            "state_violations": state_violations,
            "secret_violations": secret_violations,
            "in_touches": in_touches,
            "outside_touches": outside_touches,
        },
        "evidence": {
            "path": evidence_rel,
            "exists": evidence_exists,
            "has_primary_verification": has_primary_verification,
        },
        "squash_guard": {
            "commits": short_commits,
            "empty": is_empty,
            "merge_commits": merge_commits,
            "unreported_commits": unreported_commits,
            "can_squash": can_squash,
            "fallback_range": fallback_range,
        },
        "plan_progress": {
            "phases_total": parsed_plan["phases_total"],
            "phases_verified": parsed_plan["phases_verified"],
            "tasks_total": parsed_plan["tasks_total"],
            "tasks_done": parsed_plan["tasks_done"],
        },
        "ok": len(blockers) == 0,
        "blockers": blockers,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Conductor phase verification & squash-guard inspector.")
    parser.add_argument("--track", required=True, help="Track ID (e.g. 20261206-my-track)")
    parser.add_argument("--phase", required=True, help="Phase ID (e.g. 1, 2, R1)")
    parser.add_argument("--phase-base", default=None, help="Base commit SHA before phase started")
    parser.add_argument(
        "--reported-commits",
        default=None,
        help="Comma-separated commit SHAs reported by the phase subagent",
    )
    parser.add_argument(
        "--touches",
        default=None,
        help="Comma-separated Touches globs (defaults to plan.md Phase Touches)",
    )
    parser.add_argument("--cwd", default=".", help="Repository root (default: current working directory)")
    args = parser.parse_args(argv)

    reported = (
        [c.strip() for c in args.reported_commits.split(",") if c.strip()]
        if args.reported_commits is not None
        else None
    )
    touches = (
        [t.strip() for t in args.touches.split(",") if t.strip()]
        if args.touches is not None
        else None
    )

    result = inspect_phase(
        Path(args.cwd),
        args.track,
        args.phase,
        phase_base=args.phase_base,
        reported_commits=reported,
        touches_override=touches,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
