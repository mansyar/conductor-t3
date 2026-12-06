"""Tests for hooks/goal_guard.py (Conductor Antigravity Stop hook)."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK_PATH = REPO_ROOT / "hooks" / "goal_guard.py"
HOOKS_JSON_PATH = REPO_ROOT / "hooks.json"

SPEC = importlib.util.spec_from_file_location("conductor_goal_guard", HOOK_PATH)
goal_guard = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(goal_guard)


def _setup_track(
    root: Path,
    track_id: str = "20261206-demo",
    *,
    goal_active: bool = True,
    goal_extra: dict | None = None,
    run_status: str | None = "complete",
    verified_phases: int = 1,
    total_phases: int = 2,
) -> Path:
    tdir = root / "conductor" / "tracks" / track_id
    tdir.mkdir(parents=True, exist_ok=True)

    plan_lines = [f"# Plan: {track_id}\n"]
    for idx in range(1, total_phases + 1):
        status = "verified" if idx <= verified_phases else "pending"
        plan_lines.append(
            f"## Phase {idx}: Step {idx}\n"
            f"- **Goal:** Do step {idx}\n"
            f"- **Status:** {status}\n\n"
            f"- [{'x' if status == 'verified' else ' '}] **P{idx}.T1: Task {idx}** — covers: FR-1\n"
        )
    (tdir / "plan.md").write_text("\n".join(plan_lines), encoding="utf-8")
    (tdir / "metadata.json").write_text(
        json.dumps({"id": track_id, "status": "in_progress"}),
        encoding="utf-8",
    )

    runs_dir = root / ".conductor" / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    if run_status is not None:
        (runs_dir / f"{track_id}.json").write_text(
            json.dumps(
                {
                    "track": track_id,
                    "phase": 1,
                    "status": run_status,
                    "session_id": "task-123",
                }
            ),
            encoding="utf-8",
        )

    goal_data = {
        "track": track_id,
        "active": goal_active,
        "mode": "until-awaiting-merge",
    }
    if goal_extra:
        goal_data.update(goal_extra)
    goal_path = root / ".conductor" / "goal.json"
    goal_path.write_text(json.dumps(goal_data), encoding="utf-8")
    return goal_path


def _write_transcript(path: Path, entries: list[dict]) -> str:
    path.write_text(
        "\n".join(json.dumps(e) for e in entries) + "\n",
        encoding="utf-8",
    )
    return str(path)


class GoalGuardTests(unittest.TestCase):
    def test_hooks_json_is_valid_antigravity_stop_hook(self):
        data = json.loads(HOOKS_JSON_PATH.read_text(encoding="utf-8"))
        self.assertIn("conductor-goal-guard", data)
        stop_hooks = data["conductor-goal-guard"]["Stop"]
        self.assertEqual(len(stop_hooks), 1)
        self.assertEqual(stop_hooks[0]["type"], "command")
        self.assertIn("hooks/goal_guard.py", stop_hooks[0]["command"])

    def test_no_goal_file_allows_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = goal_guard.evaluate_stop(
                {
                    "cwd": tmp,
                    "terminationReason": "NO_TOOL_CALL",
                    "fullyIdle": True,
                }
            )
            self.assertEqual(res, {})

    def test_inactive_goal_allows_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _setup_track(root, goal_active=False)
            res = goal_guard.evaluate_stop(
                {
                    "cwd": str(root),
                    "terminationReason": "NO_TOOL_CALL",
                    "fullyIdle": True,
                }
            )
            self.assertEqual(res, {})

    def test_non_no_tool_call_termination_allows_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _setup_track(root, run_status="complete")
            for reason in ("USER_CANCELED", "ERROR", "MAX_INVOCATIONS"):
                res = goal_guard.evaluate_stop(
                    {
                        "cwd": str(root),
                        "terminationReason": reason,
                        "fullyIdle": True,
                    }
                )
                self.assertEqual(res, {}, msg=f"expected allow stop for {reason}")

    def test_native_background_task_not_idle_allows_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _setup_track(root, run_status="complete")
            res = goal_guard.evaluate_stop(
                {
                    "cwd": str(root),
                    "terminationReason": "NO_TOOL_CALL",
                    "fullyIdle": False,
                }
            )
            self.assertEqual(res, {})

    def test_async_delegate_or_ci_watch_sleeps_cleanly_and_keeps_goal_active(self):
        for status in ("running", "rework", "reviewing", "watching_ci"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                goal_path = _setup_track(root, run_status=status)
                res = goal_guard.evaluate_stop(
                    {
                        "cwd": str(root),
                        "terminationReason": "NO_TOOL_CALL",
                        "fullyIdle": True,
                        "conversationId": "conv-1",
                    }
                )
                self.assertEqual(res, {}, msg=f"should sleep for run status={status}")
                saved = json.loads(goal_path.read_text(encoding="utf-8"))
                self.assertTrue(saved["active"])

    def test_separate_review_run_file_sleeps_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _setup_track(root, run_status="complete")
            (root / ".conductor" / "runs" / "20261206-demo-review.json").write_text(
                json.dumps({"status": "reviewing", "session_id": "rev-1"}),
                encoding="utf-8",
            )
            res = goal_guard.evaluate_stop(
                {
                    "cwd": str(root),
                    "terminationReason": "NO_TOOL_CALL",
                    "fullyIdle": True,
                }
            )
            self.assertEqual(res, {})

    def test_parallel_per_phase_run_files_sleep_until_all_siblings_finish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            goal_path = _setup_track(
                root, run_status="complete", verified_phases=1, total_phases=3
            )
            runs_dir = root / ".conductor" / "runs"
            # Phase 2 finished, Phase 3 still running in parallel worktree.
            (runs_dir / "20261206-demo-phase-2.json").write_text(
                json.dumps({"phase": 2, "status": "complete"}), encoding="utf-8"
            )
            (runs_dir / "20261206-demo-phase-3.json").write_text(
                json.dumps({"phase": 3, "status": "running", "session_id": "task-p3"}),
                encoding="utf-8",
            )
            payload = {
                "cwd": str(root),
                "terminationReason": "NO_TOOL_CALL",
                "fullyIdle": True,
            }
            self.assertEqual(goal_guard.evaluate_stop(payload), {})
            self.assertTrue(json.loads(goal_path.read_text(encoding="utf-8"))["active"])

            # Once Phase 3 also finishes, premature stop triggers continuation.
            (runs_dir / "20261206-demo-phase-3.json").write_text(
                json.dumps({"phase": 3, "status": "complete"}), encoding="utf-8"
            )
            self.assertEqual(goal_guard.evaluate_stop(payload).get("decision"), "continue")

    def test_parallel_workers_running_takes_precedence_over_failed_sibling(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            goal_path = _setup_track(root, run_status=None)
            runs_dir = root / ".conductor" / "runs"
            (runs_dir / "20261206-demo.json").write_text(
                json.dumps(
                    {
                        "track": "20261206-demo",
                        "status": "complete",
                        "workers": [
                            {"phase": 2, "status": "failed", "session_id": "t2"},
                            {"phase": 3, "status": "running", "session_id": "t3"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            payload = {
                "cwd": str(root),
                "terminationReason": "NO_TOOL_CALL",
                "fullyIdle": True,
            }
            # Still running Phase 3 -> sleep cleanly, keep goal active.
            self.assertEqual(goal_guard.evaluate_stop(payload), {})
            self.assertTrue(json.loads(goal_path.read_text(encoding="utf-8"))["active"])

            # Once Phase 3 finishes, the failed sibling stops & deactivates goal.
            (runs_dir / "20261206-demo.json").write_text(
                json.dumps(
                    {
                        "track": "20261206-demo",
                        "status": "complete",
                        "workers": [
                            {"phase": 2, "status": "failed", "session_id": "t2"},
                            {"phase": 3, "status": "complete", "session_id": "t3"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(goal_guard.evaluate_stop(payload), {})
            saved = json.loads(goal_path.read_text(encoding="utf-8"))
            self.assertFalse(saved["active"])
            self.assertEqual(saved["stopped_reason"], "run-failed")

    def test_hard_stop_run_status_deactivates_goal(self):
        for status in ("failed", "blocked"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                goal_path = _setup_track(root, run_status=status)
                res = goal_guard.evaluate_stop(
                    {
                        "cwd": str(root),
                        "terminationReason": "NO_TOOL_CALL",
                        "fullyIdle": True,
                    }
                )
                self.assertEqual(res, {})
                saved = json.loads(goal_path.read_text(encoding="utf-8"))
                self.assertFalse(saved["active"])
                self.assertEqual(saved["stopped_reason"], f"run-{status}")

    def test_premature_stop_between_phases_forces_continue_and_binds_conversation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            goal_path = _setup_track(
                root, run_status="complete", verified_phases=1, total_phases=3
            )
            res = goal_guard.evaluate_stop(
                {
                    "cwd": str(root),
                    "terminationReason": "NO_TOOL_CALL",
                    "fullyIdle": True,
                    "conversationId": "conv-primary",
                }
            )
            self.assertEqual(res.get("decision"), "continue")
            self.assertIn("20261206-demo", res["reason"])
            self.assertIn("phases verified: 1/3", res["reason"])

            saved = json.loads(goal_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["conversation_id"], "conv-primary")
            self.assertEqual(saved["stalled_continuations"], 1)

            # A different conversation in the same repo must not be hijacked.
            other = goal_guard.evaluate_stop(
                {
                    "cwd": str(root),
                    "terminationReason": "NO_TOOL_CALL",
                    "fullyIdle": True,
                    "conversationId": "conv-other",
                }
            )
            self.assertEqual(other, {})

    def test_subagent_brief_prompt_never_hijacked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _setup_track(root, run_status="complete")
            res = goal_guard.evaluate_stop(
                {
                    "cwd": str(root),
                    "terminationReason": "NO_TOOL_CALL",
                    "fullyIdle": True,
                    "lastUserInput": "Read .conductor/runs/20261206-demo/phase-2-brief.md first.",
                }
            )
            self.assertEqual(res, {})

    def test_conductor_stop_in_transcript_deactivates_goal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            goal_path = _setup_track(root, run_status="complete")
            tpath = _write_transcript(
                root / "transcript.jsonl",
                [
                    {"type": "USER_INPUT", "content": "implement track"},
                    {
                        "type": "PLANNER_RESPONSE",
                        "content": "PR is open.\nCONDUCTOR_STOP reason=awaiting-merge pr=https://example/1",
                    },
                ],
            )
            res = goal_guard.evaluate_stop(
                {
                    "cwd": str(root),
                    "terminationReason": "NO_TOOL_CALL",
                    "fullyIdle": True,
                    "transcriptPath": tpath,
                }
            )
            self.assertEqual(res, {})
            saved = json.loads(goal_path.read_text(encoding="utf-8"))
            self.assertFalse(saved["active"])
            self.assertEqual(saved["stopped_reason"], "awaiting-merge")

    def test_earlier_ask_question_in_turn_does_not_block_continuation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _setup_track(root, run_status="complete")
            tpath = _write_transcript(
                root / "transcript.jsonl",
                [
                    {"type": "USER_INPUT", "content": "implement track"},
                    {
                        "type": "PLANNER_RESPONSE",
                        "tool_calls": [{"name": "ask_question"}],
                        "content": "",
                    },
                    {"type": "GENERIC", "content": "User answered: Yes"},
                    {
                        "type": "PLANNER_RESPONSE",
                        "content": "Phase 1 verified. Summarizing here.",
                    },
                ],
            )
            res = goal_guard.evaluate_stop(
                {
                    "cwd": str(root),
                    "terminationReason": "NO_TOOL_CALL",
                    "fullyIdle": True,
                    "transcriptPath": tpath,
                }
            )
            self.assertEqual(res.get("decision"), "continue")

    def test_trailing_pending_ask_question_allows_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _setup_track(root, run_status="complete")
            tpath = _write_transcript(
                root / "transcript.jsonl",
                [
                    {"type": "USER_INPUT", "content": "implement track"},
                    {
                        "type": "PLANNER_RESPONSE",
                        "tool_calls": [{"name": "ask_question"}],
                        "content": "",
                    },
                ],
            )
            res = goal_guard.evaluate_stop(
                {
                    "cwd": str(root),
                    "terminationReason": "NO_TOOL_CALL",
                    "fullyIdle": True,
                    "transcriptPath": tpath,
                }
            )
            self.assertEqual(res, {})

    def test_user_cancel_deactivates_goal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            goal_path = _setup_track(root, run_status="complete")
            res = goal_guard.evaluate_stop(
                {
                    "cwd": str(root),
                    "terminationReason": "NO_TOOL_CALL",
                    "fullyIdle": True,
                    "lastUserInput": "stop the track run",
                }
            )
            self.assertEqual(res, {})
            saved = json.loads(goal_path.read_text(encoding="utf-8"))
            self.assertFalse(saved["active"])
            self.assertEqual(saved["stopped_reason"], "user-cancelled")

    def test_stall_breaker_deactivates_after_max_stalled_continuations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            goal_path = _setup_track(
                root,
                run_status="complete",
                goal_extra={"max_stalled_continuations": 2},
            )
            payload = {
                "cwd": str(root),
                "terminationReason": "NO_TOOL_CALL",
                "fullyIdle": True,
            }
            # 1st and 2nd continuations proceed without progress change.
            self.assertEqual(goal_guard.evaluate_stop(payload).get("decision"), "continue")
            self.assertEqual(goal_guard.evaluate_stop(payload).get("decision"), "continue")
            # 3rd stop with identical state trips the stall breaker.
            self.assertEqual(goal_guard.evaluate_stop(payload), {})
            saved = json.loads(goal_path.read_text(encoding="utf-8"))
            self.assertFalse(saved["active"])
            self.assertEqual(saved["stopped_reason"], "stalled")

    def test_cli_stdin_stdout_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _setup_track(root, run_status="running")
            payload = json.dumps(
                {
                    "cwd": str(root),
                    "terminationReason": "NO_TOOL_CALL",
                    "fullyIdle": True,
                }
            )
            proc = subprocess.run(
                [sys.executable, str(HOOK_PATH)],
                input=payload,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(json.loads(proc.stdout), {})

            # Flip to complete -> CLI emits continue JSON.
            (root / ".conductor" / "runs" / "20261206-demo.json").write_text(
                json.dumps({"track": "20261206-demo", "status": "complete"}),
                encoding="utf-8",
            )
            proc2 = subprocess.run(
                [sys.executable, str(HOOK_PATH)],
                input=payload,
                capture_output=True,
                text=True,
                check=True,
            )
            out2 = json.loads(proc2.stdout)
            self.assertEqual(out2.get("decision"), "continue")


if __name__ == "__main__":
    unittest.main()
