"""Tests for conductor-setup resume.py dual-host (T3 Code + OpenCode) detection."""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RESUME_PATH = (
    Path(__file__).resolve().parent.parent
    / "skills"
    / "conductor-setup"
    / "scripts"
    / "resume.py"
)

SPEC = importlib.util.spec_from_file_location("conductor_resume", RESUME_PATH)
resume = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(resume)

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


def _populate_complete_v2(root: Path, *, with_opencode_agents: bool = False):
    cdir = root / "conductor"
    (cdir / "code_styleguides").mkdir(parents=True)
    (cdir / "tracks").mkdir(parents=True)
    (cdir / "product.md").write_text("# Product\n", encoding="utf-8")
    (cdir / "tech-stack.md").write_text("# Stack\n", encoding="utf-8")
    (cdir / "product-guidelines.md").write_text("# Guidelines\n", encoding="utf-8")
    (cdir / "workflow.md").write_text("## Workflow Config\n", encoding="utf-8")
    (cdir / "tracks.md").write_text("# Tracks\n", encoding="utf-8")
    (cdir / "roadmap.md").write_text("# Roadmap\n", encoding="utf-8")
    (cdir / "index.md").write_text(
        "# Project Context\n<!-- conductor-version: 2 -->\n"
        "## Tracks\n- [Tracks Registry](./tracks.md)\n",
        encoding="utf-8",
    )
    (root / ".gitignore").write_text(".conductor/\n", encoding="utf-8")
    if with_opencode_agents:
        agents = root / ".opencode" / "agents"
        agents.mkdir(parents=True)
        (agents / "conductor-phase.md").write_text("# phase\n", encoding="utf-8")
        (agents / "conductor-reviewer.md").write_text("# reviewer\n", encoding="utf-8")


class ResumeHostDetectionTests(unittest.TestCase):
    def _run_in(self, directory: Path, env_overrides: dict):
        old_cwd = os.getcwd()
        try:
            os.chdir(directory)
            with mock.patch.dict(os.environ, _clean_env(**env_overrides), clear=True):
                return resume.determine_resumption()
        finally:
            os.chdir(old_cwd)

    def test_t3code_complete_without_opencode_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _populate_complete_v2(root, with_opencode_agents=False)
            result = self._run_in(root, {"T3CODE_THREAD_ID": "thread-123"})
            self.assertEqual(result["host"], "t3code")
            self.assertTrue(result["checks"]["t3code_detected"])
            self.assertFalse(result["checks"]["opencode_detected"])
            self.assertTrue(result["setup_complete"])
            self.assertIsNone(result["next_step"])

    def test_t3code_takes_precedence_in_dual_host_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _populate_complete_v2(root, with_opencode_agents=False)
            (root / ".opencode").mkdir()
            result = self._run_in(
                root,
                {"T3_ACP_MCP_ENDPOINT": "http://127.0.0.1:9999", "OPENCODE": "1"},
            )
            self.assertEqual(result["host"], "t3code")
            self.assertTrue(result["checks"]["t3code_detected"])
            self.assertTrue(result["checks"]["opencode_detected"])
            self.assertTrue(result["setup_complete"])

    def test_standalone_opencode_requires_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _populate_complete_v2(root, with_opencode_agents=False)
            result = self._run_in(root, {"OPENCODE": "1"})
            self.assertEqual(result["host"], "opencode")
            self.assertFalse(result["checks"]["t3code_detected"])
            self.assertTrue(result["checks"]["opencode_detected"])
            self.assertFalse(result["setup_complete"])
            self.assertEqual(result["next_step"]["step"], "Conductor Subagents")

    def test_standalone_opencode_complete_with_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _populate_complete_v2(root, with_opencode_agents=True)
            result = self._run_in(root, {"OPENCODE": "1"})
            self.assertEqual(result["host"], "opencode")
            self.assertTrue(result["checks"]["agents_installed"])
            self.assertTrue(result["setup_complete"])
            self.assertIsNone(result["next_step"])

    def test_generic_greenfield_starts_at_product_definition(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run_in(Path(tmp), {})
            self.assertEqual(result["host"], "generic")
            self.assertFalse(result["setup_complete"])
            self.assertFalse(result["upgrade_required"])
            self.assertEqual(result["next_step"]["step"], "Product Definition")

    def test_legacy_v1_upgrade_detected_on_t3code(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "conductor").mkdir()
            (root / "conductor" / "index.md").write_text("# Old Index\n", encoding="utf-8")
            result = self._run_in(root, {"T3_ACP_MCP_CALL": "acp-mcp-call.cmd"})
            self.assertEqual(result["host"], "t3code")
            self.assertTrue(result["upgrade_required"])
            self.assertEqual(result["next_step"]["step"], "Upgrade Legacy Conductor")


if __name__ == "__main__":
    unittest.main()
