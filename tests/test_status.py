"""Tests for conductor-status scripts/status.py deterministic inspector."""

import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

STATUS_PATH = (
    Path(__file__).resolve().parent.parent
    / "skills"
    / "conductor-status"
    / "scripts"
    / "status.py"
)

SPEC = importlib.util.spec_from_file_location("conductor_status", STATUS_PATH)
status_mod = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(status_mod)

HOST_ENV_KEYS = (
    "T3CODE_THREAD_ID",
    "T3_ACP_MCP_ENDPOINT",
    "T3_ACP_MCP_CALL",
    "OPENCODE",
    "OPENCODE_SESSION_ID",
    "AI_AGENT",
)


def _clean_env(**overrides):
    env = {k: v for k, v in os.environ.items() if k not in HOST_ENV_KEYS}
    env.update(overrides)
    return env


def _git(cwd: Path, *args):
    subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )


def _init_project(root: Path):
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test User")
    (root / ".gitignore").write_text(".conductor/\n", encoding="utf-8")
    cdir = root / "conductor"
    (cdir / "tracks").mkdir(parents=True)
    (cdir / "archive").mkdir(parents=True)
    (cdir / "product.md").write_text("# Product\n", encoding="utf-8")
    (cdir / "tech-stack.md").write_text("# Stack\n", encoding="utf-8")
    (cdir / "product-guidelines.md").write_text("# Guidelines\n", encoding="utf-8")
    (cdir / "index.md").write_text(
        "# Project Context\n<!-- conductor-version: 2 -->\n## Tracks\n- [Tracks](./tracks.md)\n",
        encoding="utf-8",
    )
    (cdir / "workflow.md").write_text(
        "# Workflow\n\n## Workflow Config\n\n```yaml\n"
        "commands:\n  test: \"pytest\"\n"
        "git:\n  base_branch: \"main\"\n"
        "pr:\n  enabled: false\n  tool: \"gh\"\n"
        "agents:\n  phase: \"inherit\"\n  reviewer: \"inherit\"\n"
        "```\n",
        encoding="utf-8",
    )
    (cdir / "tracks.md").write_text("# Tracks\n\n", encoding="utf-8")
    (cdir / "roadmap.md").write_text(
        "# Conductor Roadmap\n<!-- next-rm-id: 3 -->\n\n"
        "## Now\n| id | title | type | priority | depends_on | track | origin |\n| --- | --- | --- | --- | --- | --- | --- |\n"
        "| RM-1 | Build auth | feature | high | — | 20261206-auth | user |\n\n"
        "## Next\n| id | title | type | priority | depends_on | track | origin |\n| --- | --- | --- | --- | --- | --- | --- |\n"
        "| RM-2 | Follow up | chore | low | RM-99 | — | user |\n\n"
        "## Later\n| id | title | type | priority | depends_on | track | origin |\n| --- | --- | --- | --- | --- | --- | --- |\n\n"
        "## Dropped\n| id | title | reason |\n| --- | --- | --- |\n"
        "| RM-99 | Old idea | dropped |\n",
        encoding="utf-8",
    )


class StatusInspectorTests(unittest.TestCase):
    def _collect(self, root: Path, env_overrides: dict, **kwargs):
        old_cwd = os.getcwd()
        try:
            os.chdir(root)
            with mock.patch.dict(os.environ, _clean_env(**env_overrides), clear=True):
                return status_mod.collect_status(**kwargs)
        finally:
            os.chdir(old_cwd)

    def test_plan_progress_excludes_review_phase_and_detects_metadata_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            tid = "20261206-auth"
            tdir = root / "conductor" / "tracks" / tid
            tdir.mkdir(parents=True)
            (root / "conductor" / "tracks.md").write_text(
                f"# Tracks\n\n- [~] **Track: Add auth** — [{tid}](./tracks/{tid}/index.md) — feature — high\n",
                encoding="utf-8",
            )
            (tdir / "metadata.json").write_text(
                json.dumps(
                    {
                        "id": tid,
                        "title": "Add auth",
                        "type": "feature",
                        "status": "in_progress",
                        "priority": "high",
                        "branch": f"feat/{tid}",
                        "base_branch": "main",
                        "progress": {
                            "phases_total": 2,
                            "phases_verified": 0,
                            "tasks_total": 2,
                            "tasks_done": 0,
                        },
                        "review_verdict": None,
                        "doc_sync": "pending",
                    }
                ),
                encoding="utf-8",
            )
            (tdir / "plan.md").write_text(
                "## Phase 1: Store\n"
                "- **Status:** verified\n"
                "- **Checkpoint:** abc1234\n"
                "- **Evidence:** conductor/tracks/20261206-auth/verification/phase-1.md\n"
                "- [x] **P1.T1: Add store** — covers: FR-1\n\n"
                "## Phase 2: API\n"
                "- **Status:** pending\n"
                "- [ ] **P2.T1: Add route** — covers: FR-2\n\n"
                "## Phase R1: Review Fixes\n"
                "- **Status:** verified\n"
                "- [x] **R1.T1: Fix nit** — covers: F1\n",
                encoding="utf-8",
            )
            _git(root, "add", "-A")
            _git(root, "commit", "-m", "init")

            data = self._collect(root, {"T3CODE_THREAD_ID": "t-1"}, roadmap=True)
            self.assertEqual(data["host"], "t3code")
            self.assertEqual(len(data["tracks"]), 1)
            track = data["tracks"][0]
            self.assertEqual(track["state"], "in_progress")
            self.assertEqual(track["progress"]["phases_total"], 2)
            self.assertEqual(track["progress"]["phases_verified"], 1)
            self.assertEqual(track["progress"]["tasks_total"], 2)
            self.assertEqual(track["progress"]["tasks_done"], 1)
            self.assertTrue(any("Metadata progress" in w for w in track["warnings"]))
            # Roadmap join & dropped dependency warning
            now_row = data["roadmap"]["buckets"]["Now"][0]
            self.assertEqual(now_row["effective_state"], "in progress")
            self.assertTrue(
                any("dropped item 'RM-99'" in w for w in data["roadmap"]["warnings"])
            )

    def test_doctor_t3code_does_not_error_without_opencode_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            (root / "AGENTS.md").write_text(
                "<!-- conductor:start -->\n## Conductor\n<!-- conductor:end -->\n",
                encoding="utf-8",
            )
            _git(root, "add", "-A")
            _git(root, "commit", "-m", "init")

            data = self._collect(root, {"T3CODE_THREAD_ID": "t-1"}, doctor=True)
            self.assertEqual(data["doctor"]["errors"], 0)
            self.assertTrue(
                any(c["area"] == "host_t3code" and c["status"] == "ok" for c in data["doctor"]["checks"])
            )

    def test_doctor_standalone_opencode_flags_missing_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            _git(root, "add", "-A")
            _git(root, "commit", "-m", "init")

            data = self._collect(root, {"OPENCODE": "1"}, doctor=True)
            self.assertGreaterEqual(data["doctor"]["errors"], 2)
            self.assertTrue(
                any(c["area"] == "host_opencode" and c["status"] == "error" for c in data["doctor"]["checks"])
            )

    def test_archived_track_complete_and_unretired_roadmap_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            tid = "20261206-auth"
            adir = root / "conductor" / "archive" / tid
            adir.mkdir(parents=True)
            (root / "conductor" / "tracks.md").write_text(
                f"# Tracks\n\n- [x] **Track: Add auth** — [{tid}](./archive/{tid}/index.md) — feature — high\n",
                encoding="utf-8",
            )
            (adir / "metadata.json").write_text(
                json.dumps(
                    {
                        "id": tid,
                        "title": "Add auth",
                        "type": "feature",
                        "status": "complete",
                        "priority": "high",
                        "branch": f"feat/{tid}",
                        "base_branch": "main",
                        "progress": {
                            "phases_total": 1,
                            "phases_verified": 1,
                            "tasks_total": 1,
                            "tasks_done": 1,
                        },
                        "review_verdict": "PASS",
                        "doc_sync": "none",
                        "pr_url": None,
                        "archived_at": "2026-12-06T00:00:00Z",
                        "archive_path": f"conductor/archive/{tid}",
                    }
                ),
                encoding="utf-8",
            )
            _git(root, "add", "-A")
            _git(root, "commit", "-m", "init")

            data = self._collect(root, {"T3CODE_THREAD_ID": "t-1"}, roadmap=True)
            track = data["tracks"][0]
            self.assertEqual(track["state"], "complete")
            self.assertTrue(track["archived"])
            self.assertEqual(data["archived"]["count"], 1)
            self.assertTrue(
                any("should have been retired" in w for w in data["roadmap"]["warnings"])
            )

    def test_doctor_flags_stale_or_archived_active_goal_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            tid = "20261206-auth"
            adir = root / "conductor" / "archive" / tid
            adir.mkdir(parents=True)
            (adir / "metadata.json").write_text(
                json.dumps({"id": tid, "status": "complete"}),
                encoding="utf-8",
            )
            (root / ".conductor").mkdir(parents=True, exist_ok=True)
            (root / ".conductor" / "goal.json").write_text(
                json.dumps({"track": tid, "active": True}),
                encoding="utf-8",
            )
            _git(root, "add", "-A")
            _git(root, "commit", "-m", "init")

            data = self._collect(root, {"T3CODE_THREAD_ID": "t-1"}, doctor=True)
            goal_checks = [
                c for c in data["doctor"]["checks"] if ".conductor/goal.json" in c["message"]
            ]
            self.assertEqual(len(goal_checks), 1)
            self.assertEqual(goal_checks[0]["status"], "warn")
            self.assertIn("archived", goal_checks[0]["message"])

    def test_doctor_warns_when_opencode_goal_guard_plugin_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            tid = "20261207-demo"
            (root / "conductor" / "tracks" / tid).mkdir(parents=True)
            (root / ".conductor").mkdir(parents=True, exist_ok=True)
            (root / ".conductor" / "goal.json").write_text(
                json.dumps({"track": tid, "active": True}),
                encoding="utf-8",
            )
            _git(root, "add", "-A")
            _git(root, "commit", "-m", "init")

            empty_cfg = root / "empty-opencode-config"
            fake_home = str(root / "fake-home")

            def fake_expanduser(path):
                return fake_home if path == "~" else path

            env = {
                "OPENCODE": "1",
                "OPENCODE_CONFIG_DIR": str(empty_cfg),
                "XDG_CONFIG_HOME": str(empty_cfg),
            }
            with mock.patch("os.path.expanduser", fake_expanduser):
                data = self._collect(root, env, doctor=True)
            guard_checks = [
                c
                for c in data["doctor"]["checks"]
                if "goal-guard plugin" in c["message"]
            ]
            self.assertEqual(len(guard_checks), 1)
            self.assertEqual(guard_checks[0]["status"], "warn")

            plugin_dir = root / ".opencode" / "plugins"
            plugin_dir.mkdir(parents=True)
            (plugin_dir / "conductor-goal-guard.js").write_text(
                "// guard\n", encoding="utf-8"
            )
            with mock.patch("os.path.expanduser", fake_expanduser):
                data = self._collect(root, env, doctor=True)
            self.assertFalse(
                any(
                    "goal-guard plugin" in c["message"]
                    for c in data["doctor"]["checks"]
                )
            )


    def _write_tower(self, root: Path, payload):
        cdir = root / ".conductor"
        cdir.mkdir(exist_ok=True)
        text = payload if isinstance(payload, str) else json.dumps(payload)
        (cdir / "control-tower.json").write_text(text, encoding="utf-8")

    def test_control_tower_absent_and_policy_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            data = self._collect(root, {"T3CODE_THREAD_ID": "t-1"})
            tower = data["control_tower"]
            self.assertFalse(tower["present"])
            self.assertFalse(tower["active"])
            self.assertEqual(tower["slots_used"], 0)
            self.assertEqual(tower["awaiting_decision"], [])
            # No tower section in workflow.md -> off-by-default policy values.
            self.assertIs(data["workflow_config"]["tower.enabled"], False)
            self.assertEqual(data["workflow_config"]["tower.max_parallel"], 3)

            (root / "conductor" / "workflow.md").write_text(
                "# Workflow\n\n## Workflow Config\n\n```yaml\n"
                "git:\n  base_branch: \"main\"\n"
                "tower:\n  enabled: true\n  max_parallel: 2\n  report_mode: \"queue\"\n"
                "```\n",
                encoding="utf-8",
            )
            data = self._collect(root, {"T3CODE_THREAD_ID": "t-1"})
            self.assertIs(data["workflow_config"]["tower.enabled"], True)
            self.assertEqual(data["workflow_config"]["tower.max_parallel"], 2)
            self.assertEqual(data["workflow_config"]["tower.report_mode"], "queue")

    def test_control_tower_ledger_slots_and_awaiting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            self._write_tower(
                root,
                {
                    "active": True,
                    "thread_id": "tower-1",
                    "link": "[Tower](t3-thread://x)",
                    "environment_id": "env-1",
                    "max_parallel": 2,
                    "report_mode": "queue",
                    "tracks": {
                        "track-a": {"state": "running", "branch": "feat/a"},
                        "track-b": {"state": "blocked", "branch": "feat/b"},
                        "track-c": {"state": "awaiting-merge", "branch": "feat/c"},
                        "track-d": {"state": "queued", "branch": "feat/d"},
                        "track-e": {"state": "cleaned", "branch": "feat/e"},
                    },
                },
            )
            data = self._collect(root, {"T3CODE_THREAD_ID": "t-1"})
            tower = data["control_tower"]
            self.assertTrue(tower["present"])
            self.assertTrue(tower["active"])
            self.assertEqual(tower["thread_id"], "tower-1")
            self.assertEqual(tower["max_parallel"], 2)
            # blocked and awaiting-merge hold their slots; queued/cleaned do not.
            self.assertEqual(tower["slots_used"], 3)
            self.assertEqual(tower["slots_free"], 0)
            self.assertEqual(tower["awaiting_decision"], ["track-b", "track-c"])

    def test_doctor_flags_invalid_control_tower_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            self._write_tower(root, "{not json")
            data = self._collect(root, {"T3CODE_THREAD_ID": "t-1"}, doctor=True)
            self.assertTrue(
                any(
                    c["area"] == "control_tower"
                    and c["status"] == "warn"
                    and ".conductor/control-tower.json" in c["message"]
                    for c in data["doctor"]["checks"]
                )
            )

    def test_doctor_flags_suspicious_tower_merge_not_on_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            (root / "seed.txt").write_text("seed\n", encoding="utf-8")
            _git(root, "add", "seed.txt")
            _git(root, "commit", "-m", "chore: seed")
            _git(root, "checkout", "-b", "feat/poc-x")
            (root / "poc-x.txt").write_text("x\n", encoding="utf-8")
            _git(root, "add", "poc-x.txt")
            _git(root, "commit", "-m", "feat(poc): x")
            sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=root, text=True
            ).strip()
            _git(root, "checkout", "main")
            self._write_tower(
                root,
                {
                    "active": True,
                    "thread_id": "tower-1",
                    "max_parallel": 2,
                    "tracks": {
                        "poc-x": {
                            "state": "cleaned",
                            "branch": "feat/poc-x",
                            "head_sha": sha,
                            "merge_sha": sha,
                        }
                    },
                },
            )
            data = self._collect(root, {"T3CODE_THREAD_ID": "t-1"}, doctor=True)
            self.assertTrue(
                any(
                    c["area"] == "control_tower"
                    and c["status"] == "warn"
                    and "merge == its own head" in c["message"]
                    for c in data["doctor"]["checks"]
                )
            )

    def test_doctor_flags_tower_cleaned_but_runfile_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            (root / "seed.txt").write_text("seed\n", encoding="utf-8")
            _git(root, "add", "seed.txt")
            _git(root, "commit", "-m", "chore: seed")
            _git(root, "branch", "feat/poc-y")
            self._write_tower(
                root,
                {
                    "active": True,
                    "thread_id": "tower-1",
                    "max_parallel": 2,
                    "tracks": {
                        "poc-y": {
                            "state": "cleaned",
                            "branch": "feat/poc-y",
                            "head_sha": None,
                            "merge_sha": None,
                        }
                    },
                },
            )
            runs = root / ".conductor" / "runs"
            runs.mkdir(parents=True, exist_ok=True)
            (runs / "poc-y.json").write_text(
                json.dumps(
                    {"track": "poc-y", "status": "running", "branch": "feat/poc-y"}
                ),
                encoding="utf-8",
            )
            data = self._collect(root, {"T3CODE_THREAD_ID": "t-1"}, doctor=True)
            self.assertTrue(
                any(
                    c["area"] == "control_tower"
                    and c["status"] == "warn"
                    and "still says 'running'" in c["message"]
                    for c in data["doctor"]["checks"]
                )
            )


    def test_doctor_flags_active_tower_without_thread_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            self._write_tower(
                root,
                {"active": True, "thread_id": None, "max_parallel": 2, "tracks": {}},
            )
            data = self._collect(root, {"T3CODE_THREAD_ID": "t-1"}, doctor=True)
            self.assertTrue(
                any(
                    c["area"] == "control_tower"
                    and c["status"] == "warn"
                    and "no thread_id; tower identity" in c["message"]
                    for c in data["doctor"]["checks"]
                )
            )

    def test_doctor_flags_running_track_without_thread_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            self._write_tower(
                root,
                {
                    "active": True,
                    "thread_id": "tower-1",
                    "max_parallel": 2,
                    "tracks": {
                        "poc-z": {"state": "running", "branch": "feat/poc-z"}
                    },
                },
            )
            data = self._collect(root, {"T3CODE_THREAD_ID": "t-1"}, doctor=True)
            self.assertTrue(
                any(
                    c["area"] == "control_tower"
                    and c["status"] == "warn"
                    and "decisions cannot be routed" in c["message"]
                    for c in data["doctor"]["checks"]
                )
            )


    def test_tower_impl_model_policy_parsed_and_ledger_passthrough(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_project(root)
            wf = root / "conductor" / "workflow.md"
            wf.write_text(
                "# Project Workflow\n\n## Workflow Config\n\n```yaml\ntower:\n  enabled: true\n  impl_model: \"opencode-go:deepseek-flash\"\n```\n",
                encoding="utf-8",
            )
            self._write_tower(
                root,
                {
                    "active": True,
                    "thread_id": "tower-1",
                    "max_parallel": 2,
                    "tracks": {
                        "poc-m": {
                            "state": "running",
                            "thread_id": "impl-1",
                            "impl_model": "opencode-go:deepseek-flash",
                        }
                    },
                },
            )
            data = self._collect(root, {"T3CODE_THREAD_ID": "t-1"})
            self.assertEqual(
                data["workflow_config"]["tower.impl_model"],
                "opencode-go:deepseek-flash",
            )
            tower = data["control_tower"]
            self.assertEqual(tower["impl_model"], "opencode-go:deepseek-flash")
            self.assertEqual(
                tower["tracks"]["poc-m"]["impl_model"],
                "opencode-go:deepseek-flash",
            )


if __name__ == "__main__":
    unittest.main()
