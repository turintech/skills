"""Every project runs on the runner the CLI starts, so no skill sends anyone to the retired Python runner."""
import pathlib
import re
import unittest

SKILLS = pathlib.Path(__file__).resolve().parents[2] / "plugins/artemis/skills"
RETIRED = re.compile(
    r"python runner|artemis-runner(?:-min| start| upgrade)|public/artemis-runner|registration token"
    r"|runner[ _-]?kind|process logs|THANOS_API_KEY|--no-delete-task-output",
    re.I,
)


class NoPythonRunner(unittest.TestCase):
    def test_no_skill_mentions_the_python_runner_or_runner_kinds(self):
        found = [
            f"{path.relative_to(SKILLS)}:{n}: {m.group()}"
            for path in sorted(SKILLS.rglob("*.md"))
            for n, line in enumerate(path.read_text().splitlines(), 1)
            for m in RETIRED.finditer(line)
        ]
        self.assertEqual(found, [], "the runner is `artemis runner start`; see runner-setup")

    def test_the_pattern_catches_what_it_is_for(self):
        for text in ("a Python runner", "`artemis-runner start`", "`artemis-runner-min`", "`--runner-kind go`",
                     "`runnerKind`", "the project's runner kind", "`artemis process logs <id>`"):
            with self.subTest(text):
                self.assertRegex(text, RETIRED)
        for text in ("`artemis runner start`", "<absolute-home>/artemis-runner", "`runner list`"):
            with self.subTest(text):
                self.assertNotRegex(text, RETIRED)


if __name__ == "__main__":
    unittest.main()
