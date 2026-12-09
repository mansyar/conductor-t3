"""Sync tests for the bundled T3 Code host-adapter copies inside skills.

Skills installed outside this repo (global ~/.agents/skills, ~/.config/opencode/skills,
project .agents/skills) resolve references relative to the skill directory, so every
skill that points at the T3 Code adapter must carry its own byte-identical copy of the
canonical rules/conductor_t3code.md. These tests keep the copies from drifting.
"""

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CANONICAL = REPO_ROOT / "rules" / "conductor_t3code.md"

# Skills whose SKILL.md references the T3 Code adapter (Section 5 dashboards and/or
# Section 7 control tower). Each carries references/conductor-t3code.md.
ADAPTER_SKILLS = [
    "conductor-setup",
    "conductor-new-track",
    "conductor-implement",
    "conductor-status",
    "conductor-roadmap",
]


class TestT3CodeAdapterCopies(unittest.TestCase):
    def test_bundled_copies_match_canonical(self):
        canonical = CANONICAL.read_bytes()
        for skill in ADAPTER_SKILLS:
            bundled = (
                REPO_ROOT / "skills" / skill / "references" / "conductor-t3code.md"
            )
            self.assertTrue(bundled.is_file(), f"missing bundled copy: {bundled}")
            self.assertEqual(
                bundled.read_bytes(),
                canonical,
                f"{bundled} differs from canonical {CANONICAL}; re-copy it",
            )

    def test_skills_point_at_bundled_copy_not_repo_rules(self):
        for skill in ADAPTER_SKILLS:
            text = (
                REPO_ROOT / "skills" / skill / "SKILL.md"
            ).read_text(encoding="utf-8")
            self.assertIn(
                "references/conductor-t3code.md",
                text,
                f"{skill}/SKILL.md must reference its bundled adapter copy",
            )
            self.assertNotIn(
                "rules/conductor_t3code.md",
                text,
                f"{skill}/SKILL.md still points at repo-root rules/, which does not "
                "resolve when the skill is installed outside this repo",
            )


if __name__ == "__main__":
    unittest.main()
