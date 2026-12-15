"""A reused runner is this machine's own `artemis runner start`, never another runner that happens to be online."""
import pathlib
import unittest

SKILLS = pathlib.Path(__file__).resolve().parents[2] / "plugins/artemis/skills"


def skill(name):
    return (SKILLS / name / "SKILL.md").read_text()


class RunnerReuse(unittest.TestCase):
    def test_runner_setup_matches_the_local_process_by_name(self):
        section = skill("runner-setup").split("## Whose runner is that?")[1].split("\n## ")[0]
        self.assertIn("a local `artemis runner start` process", section)
        for source in ("`--name`", "`runner.name`", "the hostname"):
            self.assertIn(source, section)
        self.assertIn("start one here rather than borrowing a name", section)

    def test_quickstart_reuses_only_this_machines_runner(self):
        row = next(line for line in skill("quickstart").splitlines() if line.startswith("| Runner |"))
        self.assertIn("a local `artemis runner start` process", row)
        self.assertIn("*Whose runner is that?*", row)


if __name__ == "__main__":
    unittest.main()
