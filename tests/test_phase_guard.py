"""Tests for conductor-implement scripts/phase_guard.py deterministic verifier."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GUARD_PATH = (
    REPO_ROOT / "skills" / "conductor-implement" / "scripts" / "phase_guard.py"
)

SPEC = importlib.util.spec_from_file_location("conductor_phase_guard", GUARD_PATH)
phase_guard = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(phase_guard)


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _init_track_repo(root: Path, track_id: str = "20261206-demo") -> str:
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test User")
    (root / ".gitignore").write_text(".conductor/\n", encoding="utf-8")

    tdir = root / "conductor" / "tracks" / track_id
    tdir.mkdir(parents=True)
    (tdir / "plan.md").write_text(
        "# Plan\n\n"
        "## Phase 1: Core store\n"
        "- **Goal:** Build store\n"
        "- **Touches:** `src/store/`, `tests/store/*.test.ts`\n"
        "- **Status:** pending\n\n"
        "- [ ] **P1.T1: Add store** — covers: FR-1\n"
        "- [ ] **P1.T2: Add tests** — covers: AC-1\n\n"
        "## Phase 2: UI\n"
        "- **Goal:** Build UI\n"
        "- **Touches:** `src/ui/`\n"
        "- **Status:** pending\n\n"
        "- [ ] **P2.T1: Add view** — covers: FR-2\n\n"
        "## Phase R1: Review Fixes\n"
        "- **Goal:** Fix findings\n"
        "- **Touches:** `src/store/`\n"
        "- **Status:** verified\n\n"
        "- [x] **R1.T1: Fix nit** — covers: F1\n",
        encoding="utf-8",
    )
    (tdir / "metadata.json").write_text(
        json.dumps({"id": track_id, "status": "in_progress"}),
        encoding="utf-8",
    )
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "chore(conductor): init track")
    base_sha = _git(root, "rev-parse", "HEAD")

    runs_dir = root / ".conductor" / "runs"
    runs_dir.mkdir(parents=True)
    (runs_dir / f"{track_id}.json").write_text(
        json.dumps({"track": track_id, "phase": 1, "phase_base": base_sha, "status": "reported"}),
        encoding="utf-8",
    )
    return base_sha


class PhaseGuardTests(unittest.TestCase):
    def test_clean_in_scope_phase_passes_and_allows_squash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tid = "20261206-demo"
            _init_track_repo(root, tid)

            (root / "src" / "store").mkdir(parents=True)
            (root / "src" / "store" / "index.ts").write_text("export const x = 1;\n", encoding="utf-8")
            (root / "tests" / "store").mkdir(parents=True)
            (root / "tests" / "store" / "index.test.ts").write_text("test('ok', () => {});\n", encoding="utf-8")
            _git(root, "add", "-A")
            _git(root, "commit", "-m", "feat(store): add store and tests")
            c1 = _git(root, "rev-parse", "--short", "HEAD")

            ev = root / "conductor" / "tracks" / tid / "verification" / "phase-1.md"
            ev.parent.mkdir(parents=True)
            ev.write_text("# Phase 1 Verification\n", encoding="utf-8")

            res = phase_guard.inspect_phase(root, tid, "1", reported_commits=[c1])
            self.assertTrue(res["ok"], msg=res["blockers"])
            self.assertTrue(res["working_tree"]["clean"])
            self.assertEqual(res["files"]["state_violations"], [])
            self.assertEqual(res["files"]["secret_violations"], [])
            self.assertEqual(res["files"]["outside_touches"], [])
            self.assertTrue(res["evidence"]["exists"])
            self.assertFalse(res["evidence"]["has_primary_verification"])
            self.assertTrue(res["squash_guard"]["can_squash"])
            # Excludes Phase R1 from totals
            self.assertEqual(res["plan_progress"]["phases_total"], 2)
            self.assertEqual(res["plan_progress"]["phases_verified"], 0)
            self.assertEqual(res["plan_progress"]["tasks_total"], 3)
            self.assertEqual(res["plan_progress"]["tasks_done"], 0)

    def test_detects_state_secret_and_touches_violations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tid = "20261206-demo"
            _init_track_repo(root, tid)

            # Forbidden edits: plan.md, .env.local, and out-of-scope file
            (root / "conductor" / "tracks" / tid / "plan.md").write_text("# tampered\n", encoding="utf-8")
            (root / ".env.local").write_text("SECRET=1\n", encoding="utf-8")
            (root / ".env.example").write_text("SECRET=\n", encoding="utf-8")
            (root / "src" / "other").mkdir(parents=True)
            (root / "src" / "other" / "leak.ts").write_text("export {};\n", encoding="utf-8")
            ev = root / "conductor" / "tracks" / tid / "verification" / "phase-1.md"
            ev.parent.mkdir(parents=True)
            ev.write_text("# Phase 1\n## Primary verification\npass\n", encoding="utf-8")

            _git(root, "add", "-A")
            _git(root, "commit", "-m", "feat: naughty commit")

            res = phase_guard.inspect_phase(root, tid, "1")
            self.assertFalse(res["ok"])
            self.assertIn(f"conductor/tracks/{tid}/plan.md", res["files"]["state_violations"])
            self.assertIn(".env.local", res["files"]["secret_violations"])
            self.assertNotIn(".env.example", res["files"]["secret_violations"])
            self.assertIn("src/other/leak.ts", res["files"]["outside_touches"])
            self.assertTrue(res["evidence"]["has_primary_verification"])

    def test_squash_guard_blocks_unreported_commit_and_gives_fallback_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tid = "20261206-demo"
            _init_track_repo(root, tid)

            (root / "src" / "store").mkdir(parents=True)
            (root / "src" / "store" / "a.ts").write_text("export const a = 1;\n", encoding="utf-8")
            _git(root, "add", "-A")
            _git(root, "commit", "-m", "feat(store): a")
            c1 = _git(root, "rev-parse", "--short", "HEAD")

            (root / "src" / "store" / "b.ts").write_text("export const b = 2;\n", encoding="utf-8")
            _git(root, "add", "-A")
            _git(root, "commit", "-m", "feat(store): b")
            c2 = _git(root, "rev-parse", "--short", "HEAD")

            ev = root / "conductor" / "tracks" / tid / "verification" / "phase-1.md"
            ev.parent.mkdir(parents=True)
            ev.write_text("# Phase 1\n", encoding="utf-8")

            res = phase_guard.inspect_phase(root, tid, "1", reported_commits=[c1])
            self.assertFalse(res["squash_guard"]["can_squash"])
            self.assertEqual(len(res["squash_guard"]["unreported_commits"]), 1)
            self.assertTrue(res["squash_guard"]["unreported_commits"][0].startswith(c2[:7]))
            self.assertEqual(
                res["squash_guard"]["fallback_range"],
                f"{c1[:7]}..{c2[:7]}",
            )

    def test_dirty_unrelated_file_flags_blocker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tid = "20261206-demo"
            _init_track_repo(root, tid)
            (root / "README.md").write_text("dirty\n", encoding="utf-8")

            res = phase_guard.inspect_phase(root, tid, "1")
            self.assertFalse(res["ok"])
            self.assertFalse(res["working_tree"]["clean"])
            self.assertIn("README.md", res["working_tree"]["unexpected_dirty"])

    def test_cli_outputs_valid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tid = "20261206-demo"
            _init_track_repo(root, tid)
            proc = subprocess.run(
                [sys.executable, str(GUARD_PATH), "--track", tid, "--phase", "1", "--cwd", str(root)],
                capture_output=True,
                text=True,
                check=True,
            )
            data = json.loads(proc.stdout)
            self.assertEqual(data["track"], tid)
            self.assertEqual(data["phase"], "1")
            self.assertEqual(data["plan_progress"]["phases_total"], 2)


if __name__ == "__main__":
    unittest.main()
