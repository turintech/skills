"""runner-setup registers the CLI as a runner, starts it, and reports it only once the platform lists it online."""
import pathlib
import unittest

SKILL = pathlib.Path(__file__).resolve().parents[2] / "plugins/artemis/skills/runner-setup/SKILL.md"


def section(text, heading):
    start = text.index(heading)
    return text[start:text.find("\n## ", start + 1)]


class RunnerStart(unittest.TestCase):
    def test_register_comes_before_start(self):
        text = SKILL.read_text()
        configure = text.index("artemis runner configure --non-interactive --name <unique-name>")
        start = text.index("nohup artemis runner start > runner.log 2>&1 &")
        self.assertLess(configure, start)

    def test_a_connected_log_line_is_not_reported_as_up(self):
        """The runner logs that it connected before the platform counts it, so the report waits for Verify."""
        start = section(SKILL.read_text(), "## Start the runner")
        self.assertIn("run *Verify* next, and only once the runner shows online there, report", start)

    def test_verify_waits_for_the_listing_to_show_it_online(self):
        verify = section(SKILL.read_text(), "## Verify")
        self.assertIn("artemis --output-format json runner list", verify)
        self.assertIn('r.get("numOnline", 0) > 0', verify)

    def test_a_project_without_a_runner_gets_this_one(self):
        verify = section(SKILL.read_text(), "## Verify")
        self.assertIn('artemis project runner set --project "<project-id>" --runner "<runner-name>"', verify)
        self.assertIn("never replace one the project already has without asking", verify)


if __name__ == "__main__":
    unittest.main()
