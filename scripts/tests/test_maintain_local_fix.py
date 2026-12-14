"""Maintain's own-coding-agent route keeps its order and reads the Branch back.

Brief first, claim, submit, then read the Branch ID from issues get.
"""
import pathlib
import unittest

SKILLS = pathlib.Path(__file__).resolve().parents[2] / "plugins/artemis/skills"


class MaintainLocalFix(unittest.TestCase):
    def section(self):
        text = (SKILLS / "maintain/SKILL.md").read_text()
        start = text.index("### Your own coding agent")
        return text[start:text.index("\n## ", start)]

    def test_steps_run_in_order(self):
        section = self.section()
        steps = [
            "artemis maintain issues prompt",
            "--to triaged --source local_agent",
            "--to in_progress --source local_agent",
            "`git status`",
            "artemis maintain issues submit-local-fix",
            "artemis maintain issues get",
        ]
        positions = [section.find(step) for step in steps]
        self.assertNotIn(-1, positions, steps)
        self.assertEqual(positions, sorted(positions), steps)

    def test_names_the_branch_id(self):
        self.assertIn("Branch ID", self.section())

    def test_project_names_resolve_over_every_page(self):
        text = (SKILLS / "maintain/SKILL.md").read_text()
        requirements = text[text.index("## Requirements"):text.index("\n## ", text.index("## Requirements") + 1)]
        self.assertIn("project list --all", requirements)


if __name__ == "__main__":
    unittest.main()
