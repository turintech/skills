"""Skills name Web UI actions and links the way the Web UI does.

False positive, never dismiss; Settings, not Project Settings.
"""
import pathlib
import re
import unittest

SKILLS = pathlib.Path(__file__).resolve().parents[2] / "plugins/artemis/skills"


class WebUiActionNames(unittest.TestCase):
    def test_no_skill_says_dismiss(self):
        for path in sorted(SKILLS.rglob("*.md")):
            for n, line in enumerate(path.read_text().splitlines(), 1):
                with self.subTest(f"{path.relative_to(SKILLS)}:{n}"):
                    self.assertIsNone(re.search(r"\bdismiss", line, re.I), line)

    def test_no_skill_says_project_settings(self):
        # The project's settings link reads Settings since artemis-ui #4886.
        for path in sorted(SKILLS.rglob("*.md")):
            for n, line in enumerate(path.read_text().splitlines(), 1):
                with self.subTest(f"{path.relative_to(SKILLS)}:{n}"):
                    self.assertNotIn("Project Settings", line)

    def test_chat_link_opens_on_the_sessions_page(self):
        # The project's Agents page is Sessions since artemis-ui #5103.
        text = (SKILLS / "cli-follow-along/SKILL.md").read_text()
        self.assertIn("/sessions?panelTab=<chat-id>", text)
        # Released CLIs still print chat links under /agents.
        self.assertRegex(text, r"Older CLIs print a chat's link under `/agents`.*open it under `/sessions`")

    def test_agents_page_is_named_only_for_older_deployments(self):
        agents = re.compile(r"Agents page|/agents\b|\*\*Agents\*\*|Overview, Agents")
        for name in ("cli-follow-along", "platform-tour"):
            path = SKILLS / name / "SKILL.md"
            for n, line in enumerate(path.read_text().splitlines(), 1):
                if not agents.search(line):
                    continue
                with self.subTest(f"{name}/SKILL.md:{n}"):
                    if line.startswith("|"):
                        # A route table row: only its last column, older deployments, may name it.
                        newer = "|".join(line.strip("|").split("|")[:-1])
                        self.assertIsNone(agents.search(newer), line)
                    else:
                        self.assertIn("older", line.lower())

    def test_maintain_names_the_false_positive_command(self):
        text = (SKILLS / "maintain/SKILL.md").read_text()
        self.assertIn("artemis maintain issues false-positive <id>...", text)


if __name__ == "__main__":
    unittest.main()
