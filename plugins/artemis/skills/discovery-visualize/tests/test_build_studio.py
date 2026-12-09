#!/usr/bin/env python3
"""Checks for the chart studio page and its builder: the builder's rules as decision tables, the page's logic run in node,
and the drawn page in headless Chrome."""

from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import build_studio  # noqa: E402
import collect_discovery  # noqa: E402
from studio_fixtures import (  # noqa: E402
    edited, embedded, failed_run, project_sharing_only_controls, project_snapshot, project_where_run_2_has_only, redrawable, run_snapshot,
    unsteered, with_intervals, with_nan_std,
)

NODE = shutil.which("node")
PAGE = (ROOT / "assets" / "chart-studio.html").read_text(encoding="utf-8")


def studio_function(name: str) -> str:
    """One function of the page's script, to run in node."""
    start = PAGE.index("function " + name + "(")
    return PAGE[start:PAGE.index("\nfunction ", start + 1)]


def studio_vars(first: str, last: str | None = None) -> str:
    """The page's `var FIRST = ...` line, through the `var LAST = ...` line, to run in node."""
    start = PAGE.index("var " + first + " = ")
    return PAGE[start:PAGE.index("\n", PAGE.index("var " + (last or first) + " = "))] + "\n"


def node_json(src: str):
    return json.loads(subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=60, check=True).stdout)


def core() -> str:
    return build_studio.CORE.read_text(encoding="utf-8") + "\n"


def node_rows(test: unittest.TestCase, prelude: str, rows) -> None:
    """A decision table on the page's own functions: each (JS expression, expected JSON value) row, evaluated in one node run."""
    got = node_json(prelude + "\nconsole.log(JSON.stringify([" + ",\n".join(expr for expr, _ in rows) + "]));")
    for (expr, want), value in zip(rows, got):
        with test.subTest(expr=expr):
            test.assertEqual(value, want)


# Snapshot variants the tables below share. Each call builds a fresh one, so a row may change it.
def bare() -> dict:
    """No AI Metric: no AI chart and no second metric for the trade-off."""
    snap = run_snapshot()
    snap["metrics"] = [m for m in snap["metrics"] if m["kind"] != "quality"]
    for v in snap["versions"]:
        v["metrics"].pop("quality_score", None)
    return snap


def gated() -> dict:
    """Two targets with every compared version but one failing the gate. The builder once counted gate failures the page leaves
    out: --only tradeoff built, and the page drew nothing."""
    snap = two_targets()
    compared = [v for v in snap["versions"] if (v["metrics"].get("compile_runtime") or {}).get("vsBaseline")]
    for v in compared[1:]:
        v["gateFailed"] = True
    return redrawable(snap)


def undirected() -> dict:
    """Two targets, compile_runtime with no stored direction."""
    snap = two_targets()
    next(m for m in snap["metrics"] if m["key"] == "compile_runtime")["higherIsBetter"] = None
    return redrawable(snap)


def pre_tradeoff() -> dict:
    """A good two-metric run collected before the collector wrote tradeoffMetrics."""
    snap = two_targets()
    del snap["tradeoffMetrics"]
    return snap


def without(key: str) -> dict:
    snap = run_snapshot()
    del snap[key]
    return snap


def changed(snap: dict, **fields) -> dict:
    snap.update(fields)
    return snap


def project_with(change) -> dict:
    project = project_snapshot(2)
    change(project)
    return project


def named(project: dict, *names) -> dict:
    for r, name in zip(project["runs"], names):
        if name is None:
            r["run"].pop("projectName", None)
        else:
            r["run"]["projectName"] = name
    return project


def with_dead_run() -> dict:
    project = project_snapshot(2)
    project["runs"].insert(0, failed_run())
    project["skipped"] = [{"id": "gone-run-1", "status": "failed", "reason": "no comparison"}]
    return project


def unmeasured_first(n: int) -> dict:
    project = project_snapshot(n)
    project["runs"][0]["metrics"] = []  # readings, but on no metric the run defines
    return project


class BuildTests(unittest.TestCase):
    """The builder's rules: what it refuses, which cards a dataset can draw, how datasets are assembled, escaping, and the CLI."""

    def test_the_builder_refuses_what_it_cannot_draw_with_a_reason(self) -> None:
        # (row, snapshots, build arguments, the reason the error gives)
        def no_run() -> dict:
            snap = run_snapshot()
            snap["run"] = None
            return snap

        def no_base_metrics() -> dict:
            snap = run_snapshot()
            snap["baseline"] = {}
            return snap

        def old_schema() -> dict:
            snap = run_snapshot()
            snap["schemaVersion"] = 1
            return snap

        rows = [
            # Snapshots that are not a collector snapshot, or miss what the page reads.
            ("a list", lambda: [[run_snapshot()]], {}, "expected a collector snapshot"),
            ("no run", lambda: [no_run()], {}, "`run` is missing or is not a JSON object"),
            ("no baseline", lambda: [without("baseline")], {}, "`baseline` is missing"),
            ("no baseline metrics", lambda: [no_base_metrics()], {}, "`baseline.metrics` is missing"),
            ("no winners", lambda: [without("perMetricWinners")], {}, "`perMetricWinners` is missing"),
            ("versions not a list", lambda: [changed(run_snapshot(), versions={})], {}, "`versions` is missing or is not a list"),
            ("a version not an object", lambda: [changed(run_snapshot(), versions=["v1"])], {}, "an item of `versions` is not a JSON object"),
            ("a metric not an object", lambda: [changed(run_snapshot(), metrics=["x"])], {}, "an item of `metrics` is not a JSON object"),
            ("skipped not objects", lambda: [changed(project_snapshot(2), skipped=["x"])], {}, "`skipped` is not a list of JSON objects"),
            ("a reading not an object", lambda: [{"schemaVersion": 2, "kind": "project", "projectId": 7, "runs": [changed(run_snapshot(), versions=[{"version": 1, "metrics": {"compile_runtime": 5}}])]}],
             {}, "metric reading is not a JSON object"),
            ("readings on no defined metric", lambda: [changed(run_snapshot(), metrics=[])], {}, "no measured version"),
            ("a project run not an object", lambda: [{"schemaVersion": 2, "kind": "project", "runs": [None]}], {}, "not a JSON object"),
            ("an old schema", lambda: [old_schema()], {}, "schemaVersion"),
            ("no measured version", lambda: [failed_run()], {}, "no measured version"),
            # Bad command-line input.
            ("no snapshot", lambda: [], {}, "at least one"),
            ("more labels than snapshots", lambda: [run_snapshot()], {"labels": ["a", "b"]}, "more --label"),
            ("--failed malformed", lambda: [run_snapshot()], {"failed": ["1-2-3"]}, "expected N:SESSION:VERSIONS"),
            ("--failed on a missing snapshot", lambda: [run_snapshot()], {"failed": ["2:1:1"]}, "no snapshot 2"),
            ("--failed on a run's session 2", lambda: [run_snapshot()], {"failed": ["1:2:1"]}, "only session is 1"),
            ("--failed past a project's sessions", lambda: [project_snapshot(2)], {"failed": ["1:3:1"]}, "has 2 session"),
            ("--failed on a missing version", lambda: [run_snapshot()], {"failed": ["1:1:99"]}, "no version 99"),
            ("--only an unknown card", lambda: [run_snapshot()], {"only": "pie"}, "--only must be one of"),
            # --tradeoff names two different metrics the trade-off card can draw.
            ("--tradeoff one metric", lambda: [two_targets()], {"tradeoff": "latency_ms"}, "--tradeoff 'latency_ms': give two different metric keys"),
            ("--tradeoff the same metric twice", lambda: [two_targets()], {"tradeoff": "latency_ms,latency_ms"}, "give two different metric keys"),
            ("--tradeoff an unknown metric", lambda: [two_targets()], {"tradeoff": "latency_ms,no_such_metric"}, "--tradeoff: no_such_metric is not a measured metric"),
            ("--tradeoff a metric with no direction", lambda: [undirected()], {"tradeoff": "compile_runtime,latency_ms"}, "--tradeoff: compile_runtime is not a measured metric"),
            ("--tradeoff past gate failures", lambda: [gated()], {"tradeoff": "compile_runtime,latency_ms"}, "--tradeoff: .* is not a measured metric"),
            # --only refuses a chart the data cannot draw.
            ("--only sessions on one run", lambda: [bare()], {"only": "sessions"}, "--only sessions: one run has no sessions chart"),
            ("--only ai with no AI Metric", lambda: [bare()], {"only": "ai"}, "--only ai: no version has an AI Metric score"),
            ("--only pareto with no two metrics", lambda: [bare()], {"only": "pareto"}, "--only pareto: no two metrics"),
            ("--only tradeoff on one measured metric", lambda: [run_snapshot()], {"only": "tradeoff"}, "--only tradeoff: a trade-off needs two measured metrics"),
            ("--only pareto where the trade-off draws", lambda: [two_targets()], {"only": "pareto"}, "--only pareto: the trade-off card draws this run's trade-off"),
        ]
        for name, snaps, kwargs, reason in rows:
            with self.subTest(row=name), self.assertRaisesRegex(ValueError, reason), contextlib.redirect_stderr(io.StringIO()):
                build_studio.build(snaps(), **kwargs)

    def test_drawable_says_which_cards_a_dataset_can_draw(self) -> None:
        # (snapshot, card, None when it draws, else a phrase of the reason it gives)
        rows = [
            ("run", run_snapshot, "time", None),
            ("unsteered run", lambda: unsteered(run_snapshot()), "time", "no steers"),
            ("run", run_snapshot, "tradeoff", "needs two measured metrics"),
            ("two targets", two_targets, "tradeoff", None),
            ("two targets, before tradeoffMetrics", pre_tradeoff, "tradeoff", "collect it again"),
            ("two targets, empty tradeoffMetrics", lambda: changed(pre_tradeoff(), tradeoffMetrics=[]), "tradeoff", "needs two measured metrics"),
            ("two targets, gate failures", gated, "tradeoff", "needs two measured metrics"),
            ("two targets", two_targets, "pareto", "the trade-off card draws this run's trade-off"),  # one trade-off card, never both
            ("run", run_snapshot, "pareto", None),
            ("no AI Metric", bare, "pareto", "no two metrics"),
            ("run", run_snapshot, "ai", None),
            ("no AI Metric", bare, "ai", "no version has an AI Metric score"),
            ("run", run_snapshot, "sessions", "one run has no sessions chart"),
            ("project", lambda: project_snapshot(2), "sessions", None),
        ]
        for name, snap, card, want in rows:
            ds = embedded(build_studio.build([snap()]))["datasets"][0]
            with self.subTest(snapshot=name, card=card):
                got = build_studio.drawable(card, ds)
                if want is None:
                    self.assertIsNone(got)
                else:
                    self.assertIsNotNone(got)
                    self.assertIn(want, got)

    def test_datasets_are_assembled_from_the_snapshots(self) -> None:
        # (row, snapshots, build arguments, what the embedded data holds). Keys: shape (snapshot or sessions, per dataset), sessions
        # (dataset 1's run ids), labels, correctness (per dataset), stderr (phrases said), tradeoff and only (the payload's presets).
        rows = [
            ("a run is one dataset", lambda: [run_snapshot()], {}, {"shape": ["snapshot"], "tradeoff": None, "only": None}),
            ("a project is its runs as sessions", lambda: [project_snapshot(3)], {"labels": ["Build time"]},
             {"shape": ["sessions"], "sessions": ["run-0", "run-1", "run-2"], "labels": ["Build time"]}),
            ("a one-run project is drawn as that run", lambda: [project_snapshot(1)], {}, {"shape": ["snapshot"]}),
            ("the same run twice gets two entries", lambda: [run_snapshot(), run_snapshot()], {}, {"shape": ["snapshot", "snapshot"]}),
            ("a run with readings on no defined metric is left out", lambda: [unmeasured_first(3)], {},
             {"sessions": ["run-1", "run-2"], "stderr": ["left out run run-0"]}),
            ("--failed is deduplicated; the project name is the label", lambda: [named(project_snapshot(2), "Build time", "Build time")], {"failed": ["1:1:2,2"]},
             {"correctness": [{"1": [2]}], "labels": ["Build time"]}),
            ("a repeat --failed for a session adds to it", lambda: [named(project_snapshot(2), "Build time", "Build time")], {"failed": ["1:1:2", "1:1:3"]},
             {"correctness": [{"1": [2, 3]}]}),
            ("no project name: the project id is the label", lambda: [named(project_snapshot(2), None, "Build time")], {}, {"labels": ["Project proj-1"]}),
            ("--failed lands on the named session; a lone run stays a run", lambda: [run_snapshot(), project_snapshot(2)], {"failed": ["2:2:3,1", "1:1:2"]},
             {"shape": ["snapshot", "sessions"], "correctness": [{"1": [2]}, {"2": [1, 3]}]}),
            ("a run with no measured version is left out and named; SESSION counts after it", lambda: [with_dead_run()], {"failed": ["1:2:1"]},
             {"sessions": ["run-0", "run-1"], "correctness": [{"2": [1]}],
              "stderr": ["left out run dead-run (failed)", "skipped run gone-run (failed): no comparison"]}),
            ("--tradeoff presets the trade-off axes", lambda: [two_targets()], {"tradeoff": "compile_runtime,latency_ms"},
             {"tradeoff": {"x": "compile_runtime", "y": "latency_ms"}}),
            ("no --tradeoff, no preset", lambda: [two_targets()], {}, {"tradeoff": None}),
            ("--only ai with an AI Metric", lambda: [run_snapshot()], {"only": "ai"}, {"only": "ai"}),
            ("--only pareto with no trade-off", lambda: [run_snapshot()], {"only": "pareto"}, {"only": "pareto"}),
            ("--only sessions on a project", lambda: [project_snapshot(2)], {"only": "sessions"}, {"only": "sessions"}),
        ]
        for name, snaps, kwargs, want in rows:
            with self.subTest(row=name):
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    html = build_studio.build(snaps(), **kwargs)
                for key in ("__TITLE__", "__STUDIO_DATA__"):
                    self.assertNotIn(key, html)
                payload = embedded(html)
                data = payload["datasets"]
                self.assertEqual(len({d["id"] for d in data}), len(data), "every dataset has its own id")
                if "shape" in want:
                    self.assertEqual([("snapshot" in d, "sessions" in d) for d in data], [(s == "snapshot", s == "sessions") for s in want["shape"]])
                    for d, s in zip(data, want["shape"]):
                        if s == "snapshot":
                            self.assertTrue(d["id"].startswith("r-"), d["id"])
                if "sessions" in want:
                    self.assertEqual([s["run"]["id"] for s in data[0]["sessions"]], want["sessions"])
                if "labels" in want:
                    self.assertEqual([d["label"] for d in data], want["labels"])
                if "correctness" in want:
                    self.assertEqual([d.get("correctness") for d in data], want["correctness"])
                for said in want.get("stderr", []):
                    self.assertIn(said, err.getvalue())
                for preset in ("tradeoff", "only"):
                    if preset in want:
                        self.assertEqual(payload.get(preset), want[preset], preset)

    def test_data_and_title_are_escaped(self) -> None:
        # (field, value, what the built page must not hold, what it must hold); the data still reads back as it was.
        script = "A <!-- B </script><script>alert(1)</script>"
        rows = [
            ("project name", script, ["</script><script>alert(1)", "<!-- B"], []),
            ("title", "A<b>&", [], ["<title>A&lt;b>&amp;</title>"]),
        ]
        for field, value, absent, present in rows:
            with self.subTest(field=field):
                snap = run_snapshot()
                if field == "title":
                    html = build_studio.build([snap], title=value)
                else:
                    snap["run"]["projectName"] = value
                    html = build_studio.build([snap])
                    self.assertEqual(embedded(html)["datasets"][0]["label"], value)
                for text in absent:
                    self.assertNotIn(text, html)
                for text in present:
                    self.assertIn(text, html)

    def test_the_cli_writes_the_page_or_refuses_with_a_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            snap, listed, bad = tmp / "snap.json", tmp / "list.json", tmp / "bad.json"
            snap.write_text(json.dumps(run_snapshot()), encoding="utf-8")
            listed.write_text("[]", encoding="utf-8")
            bad.write_text("{not json", encoding="utf-8")
            # (row, arguments before --output, exit code, stdout phrase, stderr phrase, what the written page holds)
            rows = [
                ("writes the page", ["--snapshot", str(snap)], 0, "wrote", None, {}),
                ("--label and --failed reach the page", ["--snapshot", str(snap), "--label", "Build time", "--failed", "1:1:2"], 0, "wrote", None,
                 {"label": "Build time", "correctness": {"1": [2]}}),
                ("a missing snapshot", ["--snapshot", str(tmp / "missing.json")], 2, None, "No such file", None),
                ("a list, not a snapshot", ["--snapshot", str(listed)], 2, None, "expected a collector snapshot", None),
                ("not JSON", ["--snapshot", str(bad)], 2, None, f"{bad} is not JSON", None),
                ("--only a chart the data cannot draw", ["--snapshot", str(snap), "--only", "sessions"], 2, None, "--only sessions:", None),
            ]
            for i, (name, args, code, out_says, err_says, page) in enumerate(rows):
                out = tmp / f"page-{i}.html"
                with self.subTest(row=name), contextlib.redirect_stdout(io.StringIO()) as said, contextlib.redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(build_studio.main(args + ["--output", str(out)]), code)
                    if out_says:
                        self.assertIn(out_says, said.getvalue())
                    if err_says:
                        self.assertIn(err_says, err.getvalue())
                    if page is None:
                        self.assertFalse(out.exists(), "a refusal writes no page")
                    else:
                        data = embedded(out.read_text(encoding="utf-8"))["datasets"][0]
                        for key, value in page.items():
                            self.assertEqual(data[key], value, key)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(build_studio.main(["--snapshot", str(snap), "--output", str(tmp / "no" / "dir.html")]), 2, "an output folder that is not there")


@unittest.skipUnless(NODE, "node not installed")
class BestRuleTests(unittest.TestCase):
    """The one line that says how Best was chosen, on the page's own function in node."""

    def test_a_best_that_failed_the_gate_is_named_as_gated(self) -> None:
        prelude = "\n".join(studio_function(n) for n in ("mlabel", "isArtemisBest", "bestRuleText")) + "\n" + (
            'var pm = {key: "latency_ms", unit: "ms"}, ui = {label: "v2"};'
            'var D = function (byComposite, webUiBest, gated) { return {best: {byComposite: byComposite}, s: {webUiBest: webUiBest}, gated: gated, gateName: "Gate ok"}; };')
        node_rows(self, prelude, [
            ("bestRuleText(D(true, ui, []), pm)", "Best = highest Composite score across all metrics."),
            ("bestRuleText(D(false, ui, ['v2']), pm)",
             "Best = not led with: Artemis's Best, v2, failed the gate (Gate ok below 1). The page leads with the Top on Latency (ms)."),
            ("bestRuleText(D(false, ui, ['v3']), pm)", "Best = not on Latency (ms): Artemis's Best has no change on it. The page leads with the Top on Latency (ms)."),
            ("bestRuleText(D(false, null, []), pm)", "Best = not shown: Artemis names no Best for this run. The page leads with the Top on Latency (ms)."),
            ("bestRuleText({best: null}, pm)", None),
        ])

    def test_a_gate_failure_is_worded_below_1_never_0(self) -> None:
        # A version fails the gate when its mean is below 1 (three of four runs passing is 0.75), so no line says "= 0".
        self.assertIsNone(re.search(r"[gG]ateName\W{0,4} = 0", PAGE))


@unittest.skipUnless(NODE, "node not installed")
class ChangeWordingTests(unittest.TestCase):
    """How a change is coloured and worded, on the page's own functions in node: falcon's verdict colour, else green or red by
    direction, a change that rounds to 0.0% is no change, and one plain phrase."""

    def test_a_bar_takes_the_verdict_colour_else_green_or_red_by_direction(self) -> None:
        # No neutral dashed "1 run each, so no significance" bars. A bar with falcon's verdict keeps its colour (no significant
        # difference stays amber); one with no verdict (one run, pending) is green when better, red when worse.
        prelude = (studio_vars("GLYPH") + studio_vars("VERDICT") + core() + "\n".join(studio_function(n) for n in ("vFill", "directionOf", "rankedKey", "rankedInk", "rankedSeries", "rankedWord"))
                   + "\n" + studio_vars("DIRECTION", "DIRECTION_SAY")
                   + 'var T = {better: "GREEN", worse: "RED", noise: "AMBER", neutral: "GREY", pending: "PEND"}, ink = function (v, p) { return rankedInk(T, rankedKey(v, directionOf(p))); };'
                   + "var rounded = function (p) { var d = directionOf(p); return [d, rankedKey('pending', d), rankedInk(T, rankedKey('pending', d)), rankedWord({ dir: d })]; };")
        node_rows(self, prelude, [
            ("ink('noise', 4)", "AMBER"), ("ink('noise', -4)", "AMBER"),  # no significant difference stays amber
            ("ink('better', 9)", "GREEN"), ("ink('worse', -9)", "RED"),
            ("ink('pending', 3)", "GREEN"), ("ink('pending', -3)", "RED"), ("ink(null, -2)", "RED"),  # no verdict: by direction
            ("ink('pending', 0)", "GREY"),  # exactly 0 has no direction
            ("rounded(0.04)", ["same", "same", "GREY", "= no change"]), ("rounded(-0.04)", ["same", "same", "GREY", "= no change"]),  # rounds to 0.0%
            ("rankedSeries(T, ['noise', 'dir-better', 'same'], true).map(function (s) { return [s.key, s.color, s.label]; })",  # only what is drawn
             [["noise", "AMBER", "≈ No significant difference"], ["dir-better", "GREEN", "▲ Better than the original (1 run each)"], ["same", "GREY", "= No change (1 run each)"]]),
        ])

    def test_a_conclusion_says_a_change_once_with_its_verdict_or_direction(self) -> None:
        prelude = (studio_vars("GLYPH") + studio_vars("VERDICT") + studio_vars("DIRECTION_SAY") + core()
                   + "\n".join(studio_function(n) for n in ("directionOf", "outcome", "rankedWord"))
                   + "\nvar html = function (s) { var a = [].slice.call(arguments, 1); return s.reduce(function (o, x, i) { return o + x + (i < a.length ? a[i] : ''); }, ''); };"
                   "var vw = function (v, w) { return '[' + v + ':' + (w || VERDICT_SAY[v]) + ']'; }, VERDICT_SAY = { better: 'significantly improved', worse: 'significantly regressed', noise: 'no significant difference' };")
        node_rows(self, prelude, [
            ("outcome({ verdict: 'noise' }, true)", "[noise:no significant difference]"),
            ("outcome({ verdict: 'pending' }, true)", "[none:1 run each]"),
            ("outcome(null, false)", "[none:no verdict]"),
            ("outcome(null, true)", "[none:1 run each]"),
            ("rankedWord({ dir: 'better' })", "▲ better"),
            ("rankedWord({ dir: 'same' })", "= no change"),
        ])

    def test_a_change_reads_as_one_plain_phrase_in_its_directions_colour(self) -> None:
        # "40.5% better than the original (lower is better)", never "40.5% lower, better, lower is better"; a change that rounds to
        # 0.0% is unchanged, never better or worse, and takes no green or red.
        def phrase(hib, p):
            return f"betterPhrase({{ higherIsBetter: {json.dumps(hib)} }}, {json.dumps(p)})"
        rows = []
        for hib, way in ((True, "higher"), (False, "lower")):
            rows += [(phrase(hib, 40.5), f"40.5% better than the original ({way} is better)"), (phrase(hib, -12), f"12.0% worse than the original ({way} is better)"),
                     (phrase(hib, 0), f"unchanged from the original ({way} is better)"), (phrase(hib, 0.04), f"unchanged from the original ({way} is better)")]
        rows += [(phrase(None, 3), "3.0% better than the original"), (phrase(False, None), None)]
        def cls(p):
            return f"/class=([^>]*)>/.exec(chgSpan({{ higherIsBetter: false }}, {json.dumps(p)}))[1]"
        rows += [(cls(0.04), "num"), (cls(-0.04), "num"), (cls(5), "num v-better"), (cls(-5), "num v-worse")]
        prelude = (core() + "var NO_PCT = 'n/a', html = function (s) { var a = [].slice.call(arguments, 1); return s.reduce(function (o, x, i) { return o + x + (i < a.length ? a[i] : ''); }, ''); };\n"
                   + studio_function("directionOf") + "\n" + studio_function("chgSpan"))
        node_rows(self, prelude, rows)
        stacked = re.compile(r"\d%[^,]*, (better|worse), (lower|higher) is better")
        self.assertFalse([want for _, want in rows if isinstance(want, str) and stacked.search(want)])


def two_targets(close: bool = False) -> dict:
    """compile_runtime as a second measured target: v2 (40, -10) and v4 (30, 0) lead; v4 edges v1 (20, -5),
    clear of it on latency unless close, when the intervals overlap."""
    snap = run_snapshot()
    next(m for m in snap["metrics"] if m["key"] == "compile_runtime")["kind"] = "target"
    for v in snap["versions"]:
        for key in ("latency_ms", "compile_runtime"):
            vb = ((v["metrics"].get(key) or {}).get("vsBaseline"))
            if vb and vb.get("improvementPct") is not None:
                half = 12 if close else 3
                vb.update(ciLowPct=vb["improvementPct"] - half, ciHighPct=vb["improvementPct"] + half, verdict="noise" if close else "better" if vb["improvementPct"] > 3 else "worse" if vb["improvementPct"] < -3 else "noise")
    return redrawable(snap)  # compile_runtime became a target after collecting


@unittest.skipUnless(NODE, "node not installed")
class SelectionAndCornerTests(unittest.TestCase):
    """One version selection shared by every card of a run, the markers by role, one trade-off card, and "Better on both" kept off
    every mark, the Original and reference points included. The page's own functions, run in node."""

    @staticmethod
    def fns(*names: str) -> str:
        return "\n".join(studio_function(n) for n in names) + "\n"

    node = staticmethod(node_json)
    H = "function h(type, props) { return { type: type, props: props || {}, children: [].slice.call(arguments, 2) }; }\n"
    STORE = "var mem = {}; function load(k, d) { return k in mem ? mem[k] : d; } function store(k, v) { mem[k] = v; }\n"

    def test_a_change_to_the_picked_versions_reaches_every_card_of_that_run_only(self) -> None:
        bus = "var PICKED_SUBS = {};\n" + self.fns("busKey", "readBus", "writeBus", "subscribeBus", "pickedKey", "readPicked", "writePicked", "subscribePicked", "togglePicked")
        call = """var seen = { ranked: [], table: [], other: [] };
          var stopRanked = subscribePicked("d:r1", function (o) { seen.ranked.push(o); });
          subscribePicked("d:r1", function (o) { seen.table.push(o); });
          subscribePicked("d:r2", function (o) { seen.other.push(o); });
          writePicked("d:r1", togglePicked(readPicked("d:r1"), "v3"));
          stopRanked();
          writePicked("d:r1", togglePicked(readPicked("d:r1"), "v3"));
          console.log(JSON.stringify({ seen: seen, stored: readPicked("d:r1"), key: pickedKey("d:r1") }));"""
        got = self.node(self.STORE + bus + call)
        self.assertEqual(got["seen"]["ranked"], [["v3"]], "a card listening gets the change; once it unmounts, nothing more")
        self.assertEqual(got["seen"]["table"], [["v3"], []], "every card on the run sees the untick and the tick back")
        self.assertEqual(got["seen"]["other"], [], "another run's (or session's) cards are untouched")
        self.assertEqual(got["stored"], [], "the list is stored, so a reload keeps it")
        self.assertEqual(got["key"], "d:r1:picked", "under the run's scope, so Reset (forget(dataset + ':')) clears it")

    def test_selected_versions_are_their_own_list_beside_the_hidden_ones(self) -> None:
        bus = "var PICKED_SUBS = {};\n" + self.fns("busKey", "readBus", "writeBus", "subscribeBus", "togglePicked")
        call = """var hid = [], sel = [];
          subscribeBus("d:r1", "picked", function (o) { hid.push(o); }); subscribeBus("d:r1", "focus", function (o) { sel.push(o); });
          writeBus("d:r1", "focus", togglePicked(readBus("d:r1", "focus"), "v12"));
          writeBus("d:r1", "focus", togglePicked(readBus("d:r1", "focus"), "v3"));
          writeBus("d:r1", "focus", togglePicked(readBus("d:r1", "focus"), "v12"));
          console.log(JSON.stringify({ hid: hid, sel: sel, key: busKey("d:r1", "focus") }));"""
        got = self.node(self.STORE + bus + call)
        self.assertEqual(got["sel"], [["v12"], ["v12", "v3"], ["v3"]], "select, select another, click again to clear")
        self.assertEqual(got["hid"], [], "selecting never hides")
        self.assertEqual(got["key"], "d:r1:focus", "under the run's scope, so Reset clears it")

    def test_a_selected_version_dims_the_rest_only_while_it_is_shown(self) -> None:
        # Select v2 by its table name, then untick its box: no card may fade every mark with none left to emphasise.
        # (selected, versions on the card, hidden, whether the card emphasises the selection)
        rows = [(["v2"], ["v1", "v2", "v3"], [], True), (["v2"], ["v1", "v2", "v3"], ["v2"], False),
                (["v2", "v3"], ["v1", "v2", "v3"], ["v2"], True), (["v9"], ["v1", "v2", "v3"], [], False)]
        node_rows(self, self.fns("focusShown"), [(f"focusShown({json.dumps(f)}, {json.dumps(v)}, {json.dumps(o)})", want) for f, v, o, want in rows])

    def pick_js(self) -> str:
        # A tiny React stand-in: h builds plain objects, the context is whatever the test provides.
        return ("var CTX = null, React = { createContext: function () { return {}; }, useContext: function () { return CTX; } };"
                + self.H + "var PickCtx = React.createContext(null);\n" + self.fns("pickable", "Pick"))

    def test_a_mark_selects_its_version_and_never_navigates(self) -> None:
        call = """var calls = [], window = { open: function (u) { calls.push(["open", u]); } }, location = { assign: function (u) { calls.push(["go", u]); } }, tip = { show: function (l, href) { calls.push(["show", l, href]); }, hide: function () { calls.push(["hide"]); }, hideSoon: function () { calls.push(["hideSoon"]); },
              openFor: function () { return true; }, focusLink: function () { calls.push(["link"]); return true; }, contains: function () { return false; } };
          CTX = { focusV: ["v3"], toggleFocus: function (l) { calls.push(["toggle", l]); }, tip: tip };
          var el = pickable("https://a/versions/x", "v12", { type: "circle" }, false, ["v12: try"]), g = Pick(Object.assign({}, el.props, { children: el.children[0] }));
          var ev = function (key, shift) { var e = { key: key, shiftKey: !!shift, prevented: false, preventDefault: function () { e.prevented = true; }, stopPropagation: function () {}, currentTarget: "mark" }; return e; };
          g.props.onClick(ev()); var enter = ev("Enter"); g.props.onKeyDown(enter); var space = ev(" "); g.props.onKeyDown(space);
          g.props.onKeyDown(ev("Escape")); var tab = ev("Tab"); g.props.onKeyDown(tab); g.props.onMouseEnter(ev()); g.props.onFocus(ev());
          var mouse = Pick(Object.assign({}, pickable(null, "v3", {}, true, null).props, { children: {} }));
          CTX = null; var bare = Pick({ label: "v1", children: "child" });
          console.log(JSON.stringify({ type: g.type, cls: g.props.className, role: g.props.role, tab: g.props.tabIndex, pressed: g.props["aria-pressed"], href: "href" in g.props,
            calls: calls, prevented: [enter.prevented, space.prevented, tab.prevented], mouse: [mouse.props.className, mouse.props.tabIndex, mouse.props["aria-hidden"]], bare: bare }));"""
        got = self.node(self.pick_js() + call)
        self.assertEqual(got["type"], "g", "a group, not an <a>: a click never opens Artemis")
        self.assertFalse(got["href"])
        self.assertEqual((got["role"], got["tab"], got["pressed"]), ("button", 0, "false"), "a keyboard stop that says whether it is selected")
        self.assertEqual(got["calls"][:3], [["toggle", "v12"], ["toggle", "v12"], ["toggle", "v12"]], "click, Enter and Space all toggle the selection")
        self.assertEqual(got["calls"][3:], [["hide"], ["link"], ["show", "v12", "https://a/versions/x"], ["show", "v12", "https://a/versions/x"]],
                         "Escape closes the tooltip, Tab goes into its link, hover and focus open it with the version's Artemis link")
        self.assertEqual(got["prevented"], [True, True, True])
        self.assertEqual(got["mouse"], ["vmark focused", -1, "true"], "a bar beside its tabbable label is mouse-only, and shows it is selected")
        self.assertEqual(got["bare"], "child", "outside a card it draws the mark alone")

    def test_a_sessions_bar_is_drawn_plain_and_a_ranked_bar_selects(self) -> None:
        call = """var T = { card: "C", neutral: "N" }, colors = function () { return "G"; };
          var sp = { x: 10, y: 5, width: 40, height: 20, index: 0, payload: { label: "Session 1|version 3", tip: ["Session 1"], shown: 4, clip: 0 } };
          var plain = hbarShape(T, colors, true)(sp), ranked = hbarShape(T, colors)(Object.assign({}, sp, { payload: { v: "v3", href: "h", tip: ["v3"], shown: 4, clip: 0 } }));
          console.log(JSON.stringify({ plain: plain.type === Pick, ranked: ranked.type === Pick, label: ranked.props.label, href: ranked.props.href, mouseOnly: ranked.props.mouseOnly }));"""
        got = self.node(self.pick_js() + self.fns("hbarShape") + call)
        self.assertEqual((got["plain"], got["ranked"]), (False, True), "a sessions bar never opens VTip or selects a label no other card knows")
        self.assertEqual((got["label"], got["href"], got["mouseOnly"]), ("v3", "h", True))

    def test_the_version_tooltip_is_a_non_modal_dialog_its_mark_points_at(self) -> None:
        call = """var tip = { show: function () {}, hide: function () {}, hideSoon: function () {}, openFor: function (l) { return l === "v12"; }, focusLink: function () { return false; }, contains: function () { return false; } };
          CTX = { focusV: [], toggleFocus: function () {}, tip: tip, tipId: "ds-ranked-vtip" };
          var open = Pick(Object.assign({}, pickable("h", "v12", {}, false, ["v12"]).props, { children: {} })), shut = Pick(Object.assign({}, pickable("h", "v3", {}, false, ["v3"]).props, { children: {} }));
          var mouse = Pick(Object.assign({}, pickable("h", "v12", {}, true, ["v12"]).props, { children: {} }));
          console.log(JSON.stringify([open.props["aria-describedby"] || null, shut.props["aria-describedby"] || null, mouse.props["aria-describedby"] || null]));"""
        got = self.node(self.pick_js() + call)
        self.assertEqual(got, ["ds-ranked-vtip", None, None], "the focused mark whose tooltip is open points at it")

    def test_escape_on_the_mark_or_in_the_tooltip_closes_it(self) -> None:
        # Escape in the tooltip once hid it and gave focus back to the mark, whose focus opened it again in the same render.
        call = """var state = null, rect = { left: 0, top: 0, right: 10, width: 800 }, ctl;
          var o = { now: function () { return state; }, set: function (v) { state = v; }, tipRef: { current: null }, timer: { current: 0 }, from: { current: null }, quiet: { current: null },
                    card: function () { return { getBoundingClientRect: function () { return rect; } }; }, hoverMs: function () { return 0; } };
          ctl = tipController(o);
          CTX = { focusV: [], toggleFocus: function () {}, tip: ctl, tipId: "t" };
          var g = Pick(Object.assign({}, pickable("h", "v12", {}, false, ["v12"]).props, { children: {} }));
          var mark = { getBoundingClientRect: function () { return rect; }, focus: function () { g.props.onFocus({ currentTarget: mark }); } };
          var key = function (k) { return { key: k, shiftKey: false, preventDefault: function () {}, stopPropagation: function () {}, currentTarget: mark }; };
          mark.focus(); var opened = !!state; g.props.onKeyDown(key("Escape")); var onMark = state;
          mark.focus(); var again = !!state; ctl.escape(); var inTip = state, quiet = o.quiet.current;
          mark.focus(); var reopen = !!state;
          console.log(JSON.stringify({ opened: opened, onMark: onMark, again: again, inTip: inTip, quiet: quiet, reopen: reopen, back: o.from.current === mark }));"""
        got = self.node(self.pick_js() + self.fns("tipController") + call)
        self.assertTrue(got["opened"] and got["again"], "focus opens the tooltip")
        self.assertIsNone(got["onMark"], "Escape on the focused mark closes it")
        self.assertIsNone(got["inTip"], "Escape in the tooltip closes it, though focus goes back to the mark")
        self.assertIsNone(got["quiet"], "only that one return of focus is skipped")
        self.assertTrue(got["reopen"], "focusing the mark later opens it again")

    def test_every_marker_and_legend_triangle_by_role(self) -> None:
        # One marker scheme on every trade-off and Pareto view: Best a solid purple triangle with its halo, every other version an
        # open purple triangle, the original a grey (slate) triangle; every legend triangle comes from legendTri.
        prelude = (self.H + self.fns("legendTri", "bestLegend", "origLegend", "origTriMark", "origTri", "versionTri")
                   + 'var T = { accent: "ACC", card: "CARD", orig: "ORIG", halo: "HALO" };'
                   + "var one = function (e) { return { cls: e.props.className, fill: e.props.fill, stroke: e.props.stroke }; };"
                   + "var tri = function (e) { return [e.type, e.props.fill, e.props.stroke, e.props.opacity === undefined ? null : e.props.opacity, e.props.points]; };")
        node_rows(self, prelude, [
            ("one(versionTri(T, 0, 0, 8, true))", {"cls": "vtri best", "fill": "ACC", "stroke": "ACC"}),  # the Best: solid purple
            ("one(versionTri(T, 0, 0, 8, false))", {"cls": "vtri", "fill": "CARD", "stroke": "ACC"}),  # every other version: open purple
            ("one(origTriMark(T, 0, 0, 11))", {"cls": "otri", "fill": "ORIG", "stroke": "CARD"}),  # the original: grey, never orange
            ("bestLegend(T).map(function (e) { return [e.type, e.props.fill]; })", [["circle", "HALO"], ["polygon", "currentColor"]]),
            ("[origLegend(T).type, origLegend(T).props.fill, origLegend(T).props.stroke]", ["polygon", "currentColor", "CARD"]),
            ('tri(legendTri("currentColor"))', ["polygon", "currentColor", "currentColor", None, "0 -6.5 5.5 4.5 -5.5 4.5"]),  # 5.5 by default
            ('tri(legendTri("CARD", 0.75))', ["polygon", "CARD", "currentColor", 0.75, "0 -6.5 5.5 4.5 -5.5 4.5"]),
            ('tri(legendTri("currentColor", undefined, 6.5, "CARD"))', ["polygon", "currentColor", "CARD", None, "0 -7.5 6.5 5.5 -6.5 5.5"]),
        ])

    def test_a_run_draws_one_trade_off_card_never_both(self) -> None:
        # A run with two measured metrics and an AI Metric once drew the trade-off card and, further down, an old Pareto card.
        # The builder's half (drawable and --only pareto) is in BuildTests' tables; this is the page's.
        def flags(**f):
            return json.dumps(dict({"multi": False, "tradeoff": False, "pareto": False, "steered": False, "boxes": False, "ai": False}, **f))
        node_rows(self, core() + self.fns("oneTradeOff"), [
            ("oneTradeOff({ x: 'a' }, { x: 'b' })", None),  # the trade-off wins
            ("oneTradeOff({ x: 'a' }, null)", {"x": "a"}),  # the Pareto card only without one
            ("oneTradeOff(null, null)", None),
            (f"railViews({flags(tradeoff=True, pareto=True)}).filter(function (v) {{ return v === 'tradeoff' || v === 'pareto'; }})", ["tradeoff"]),  # one rail item
            (f"railViews({flags(pareto=True)}).filter(function (v) {{ return v === 'tradeoff' || v === 'pareto'; }})", ["pareto"]),
            # The rail lists each view with data in order, All versions last.
            (f"railViews({flags()})", ["best", "change", "table"]),  # a bare run: chart 1, every version, the table
            (f"railViews({flags(multi=True, tradeoff=True, pareto=True, steered=True, boxes=True, ai=True)})",
             ["sessions", "best", "change", "tradeoff", "time", "box", "ai", "table"]),
            (f"railViews({flags(pareto=True)})", ["best", "change", "pareto", "table"]),
            (f"railViews({flags(boxes=True)})", ["best", "change", "box", "table"]),
        ])

    CORNER = {
        "marker": "var textW = function (s) { return String(s).length * 8; };\n",
        "page": "var PHONE_W = 560; function textW(s, px) { return String(s).length * px * 0.62; }\n",
    }

    def corner_js(self) -> str:
        return self.CORNER["page"] + core() + self.fns("overlaps", "originBox", "refBox", "cornerSpot", "niceStep", "niceAxis", "pctAxes")

    def test_better_on_both_never_sits_on_a_mark(self) -> None:
        # Values once passed only the version markers, so the text could cover the stock reference near the better corner.
        # (text width, a corner and what is in the plot, where the text goes: inside its corner, above the plot, or left out)
        small = "cornerSpot({ x: '%s', y: '%s' }, 'Better on both', [%s], 0, 300, 0, 200)"
        big = "cornerSpot({ x: '%s', y: '%s' }, 'Better on both ↙', [%s], 78, 1000, 24, 340)"
        def pick(call):
            return f"(function (s) {{ return s && {{ inside: s.inside, y: s.y }}; }})({call})"
        node_rows(self, self.CORNER["marker"] + self.fns("overlaps", "cornerSpot"), [
            (pick(small % ("left", "bottom", "[200, 10, 216, 26]")), {"inside": True, "y": 194}),  # a free corner keeps the text inside it
            (pick(small % ("left", "bottom", "[20, 180, 36, 196]")), None),  # a bottom corner with a marker in it drops the text
            (pick(small % ("right", "top", "[280, 4, 296, 20]")), {"inside": False, "y": -8}),  # a top corner with a marker: above the plot
        ])
        node_rows(self, self.corner_js(), [
            (big % ("left", "bottom", "") + " !== null", True),
            (big % ("left", "bottom", "refBox(118, 332, 'stock Q4_K_M')"), None),  # a reference in the corner: the text is left out
            (big % ("left", "bottom", "originBox(98, 310)"), None),  # the Original's triangle and label count too
            (big % ("left", "top", "refBox(118, 54, 'stock')"), {"box": None, "y": 16, "inside": False}),  # at the top it moves above
            ("overlaps([0, 0, 10, 10], [10, 0, 20, 10])", False),  # boxes that only touch don't overlap
            ("overlaps([0, 0, 10, 10], [9, 9, 20, 20])", True),
        ])

    def test_two_targets_percent_view_keeps_better_on_both_clear_of_v4_at_desktop_width(self) -> None:
        # The risky case: on % change v4 plots at (-30%, 0), on the bottom row near the lower-left corner box.
        snap = two_targets()
        hib = {m["key"]: m["higherIsBetter"] for m in snap["metrics"]}
        pts = []
        for v in snap["versions"]:
            a, b = ((v["metrics"].get(k) or {}).get("vsBaseline") or {} for k in ("latency_ms", "compile_runtime"))
            if a.get("improvementPct") is None or b.get("improvementPct") is None or v.get("gateFailed"):
                continue
            sx, sy = (-1 if hib["latency_ms"] is False else 1), (-1 if hib["compile_runtime"] is False else 1)
            def turn(s, lo, hi):
                return [lo, hi] if s > 0 else [-hi, -lo]
            xl, xh = turn(sx, a["ciLowPct"], a["ciHighPct"])
            yl, yh = turn(sy, b["ciLowPct"], b["ciHighPct"])
            pts.append({"label": v["label"], "x": sx * a["improvementPct"], "y": sy * b["improvementPct"], "xlo": xl, "xhi": xh, "ylo": yl, "yhi": yh})
        call = f"""var pts = {json.dumps(pts)}, mx = {{ higherIsBetter: {json.dumps(hib["latency_ms"])} }}, my = {{ higherIsBetter: {json.dumps(hib["compile_runtime"])} }};
          var out = [1100, 1166, 1200].map(function (W) {{
            var ax = pctAxes(pts, true, W), X = ax.x.domain, Y = ax.y.domain, width = Math.max(W, 300), M = {{ top: 24, right: 24, left: 8, bottom: 30 }};
            var L0 = M.left + 70, R0 = width - M.right, T0 = M.top, B0 = 400 - M.bottom - 30;
            var px = function (x) {{ return L0 + (x - X[0]) / (X[1] - X[0]) * (R0 - L0); }}, py = function (y) {{ return B0 - (y - Y[0]) / (Y[1] - Y[0]) * (B0 - T0); }};
            var boxes = pts.map(function (p) {{ return [px(p.x) - 9, py(p.y) - 9, px(p.x) + 9, py(p.y) + 9]; }}).concat([originBox(px(0), py(0))]);
            var c = bestCorner(mx, my), spot = cornerSpot(c, "Better on both " + c.arrow, boxes, L0, R0, T0, B0);
            var v4 = pts.filter(function (p) {{ return p.label === "v4"; }})[0];
            return {{ W: W, corner: c.x + "-" + c.y, inside: !!(spot && spot.inside), v4: [Math.round(px(v4.x)), Math.round(py(v4.y))], box: spot && spot.box ? spot.box.map(Math.round) : null }};
          }});
          console.log(JSON.stringify(out));"""
        got = self.node(self.corner_js() + call)
        for g in got:
            self.assertEqual(g["corner"], "left-bottom", g)
            self.assertTrue(g["inside"], f"'Better on both' stays in its corner, clear of v4 and the Original: {g}")
            self.assertGreater(g["v4"][0] - 9, g["box"][2], f"v4's marker starts right of the text box: {g}")


@unittest.skipUnless(NODE, "node not installed")
class IntervalTests(unittest.TestCase):
    """A run measured once has no 95% interval anywhere, so the studio leaves out what only intervals give, the forest first."""

    def test_the_forest_draws_only_when_a_version_has_an_interval(self) -> None:
        once = run_snapshot()
        self.assertFalse(any((m.get("vsBaseline") or {}).get("ciLowPct") is not None for v in once["versions"] for m in v["metrics"].values()),
                         "the fixture is measured once")

        def one_interval() -> dict:
            snap = run_snapshot()
            v = next(v for v in snap["versions"] if (v["metrics"].get("latency_ms") or {}).get("vsBaseline"))
            v["metrics"]["latency_ms"]["vsBaseline"].update(ciLowPct=1.0, ciHighPct=9.0)
            return snap
        # (snapshot, whether hasIntervals finds one)
        rows = [("measured once", once, False), ("one version with an interval", one_interval(), True), ("intervals on latency", with_intervals(run_snapshot()), True)]
        node_rows(self, core(), [(f"hasIntervals({json.dumps({'versions': snap['versions']})})", want) for _, snap, want in rows])


@unittest.skipUnless(NODE, "node not installed")
class LinkCoreTests(unittest.TestCase):
    """A link goes only under the run's own Web UI origin, the one the collector built its URLs on."""

    ORIGIN = "https://artemis.acme.example"

    def test_a_link_is_the_runs_own_https_page_or_none(self) -> None:
        o, url = self.ORIGIN, "/projects/p/discover/r"
        # (helper, run fields, the href it gives, or None)
        rows = [
            ("runHref", {"webOrigin": o, "webUrl": o + "/projects/p-1/discover/r-1/", "projectUrl": o + "/projects/p-1"}, o + "/projects/p-1/discover/r-1"),
            ("projectHref", {"webOrigin": o, "webUrl": o + "/projects/p-1/discover/r-1/", "projectUrl": o + "/projects/p-1"}, o + "/projects/p-1"),
            ("runHref", {"webOrigin": o + ":8443", "webUrl": o + ":8443" + url}, o + ":8443" + url),  # any https deployment, port included
            ("runHref", {"webUrl": "https://artemis.turintech.ai" + url}, None),  # no origin: an older snapshot
            ("runHref", {"webOrigin": o, "webUrl": "https://artemis.turintech.ai" + url}, None),
            ("runHref", {"webOrigin": o, "webUrl": o + ".evil.example" + url}, None),
            ("runHref", {"webOrigin": o, "webUrl": o + ":8443" + url}, None),
            ("runHref", {"webOrigin": o, "webUrl": o + url + "/versions"}, None),
            ("runHref", {"webOrigin": o, "webUrl": o + "/projects/p?next=https://evil.example/discover/r"}, None),
            ("runHref", {"webOrigin": "http://artemis.acme.example", "webUrl": "http://artemis.acme.example" + url}, None),
            ("runHref", {"webOrigin": "javascript:alert(1)//", "webUrl": "javascript:alert(1)//" + url}, None),
            ("runHref", {"webOrigin": o + "/x", "webUrl": o + "/x" + url}, None),
            ("projectHref", {"webOrigin": o, "projectUrl": o + url}, None),  # the project link is the project page only
        ]
        node_rows(self, core(), [(f"{fn}({json.dumps(run)})", want) for fn, run, want in rows])


@unittest.skipUnless(NODE, "node not installed")
class TradeOffCoreTests(unittest.TestCase):
    """The trade-off's rules on the template's own functions: what a run is comes from the collector, never from a metric's name."""

    @staticmethod
    def run_js(call: str):
        return node_json(core() + f"console.log(JSON.stringify({call}));")

    SIZE = {"key": "model_size_mb", "unit": "MB", "higherIsBetter": False, "role": "budget", "cap": 1319.830496}
    WER = {"key": "pooled_wer_ratio_vs_q8", "unit": None, "higherIsBetter": False}

    def test_the_trade_off_rules(self) -> None:
        size, wer, fps = json.dumps(self.SIZE), json.dumps(self.WER), json.dumps({"key": "fps", "higherIsBetter": True})
        fronts = json.dumps({"fronts": {"a": {"b": ["v2", "v4"]}}})
        def reads(*n):
            return json.dumps([{"metrics": {"wer": {"vsBaseline": {"readings": k}}}} for k in n])
        rows = [
            # bestCorner: each metric's direction sets its own side.
            (f"bestCorner({size}, {wer})", {"x": "left", "y": "bottom", "arrow": "↙"}),  # two lower-is-better: down and left
            (f"bestCorner({fps}, {wer}).arrow", "↘"),
            (f"bestCorner({size}, {fps}).arrow", "↖"),
            (f"bestCorner({fps}, {fps}).arrow", "↗"),
            # tradeoffViews: every pair opens on values; only the budget metric adds the cap view, on either axis.
            (f"tradeoffViews({size}, {wer})", ["values", "quality", "pct"]),
            (f"tradeoffViews({wer}, {size})", ["values", "quality", "pct"]),
            # frontOf: the collector's front, one entry per pair, either way round; none stored is none.
            (f"frontOf({fronts}, 'a', 'b')", ["v2", "v4"]),
            (f"frontOf({fronts}, 'b', 'a')", ["v2", "v4"]),
            (f"frontOf({fronts}, 'a', 'c')", None),
            ("frontOf({}, 'a', 'b')", None),
            # measuredOnce: one run each is read from the iterations.
            (f"measuredOnce({reads(1, 1)}, {{wer: 1}}, ['wer'])", True),
            (f"measuredOnce({reads(1, 5)}, {{wer: 1}}, ['wer'])", False),  # one version run five times
            (f"measuredOnce({reads(1)}, {{wer: 5}}, ['wer'])", False),  # the original run five times
        ]
        # Pairs a name rule took for model compression: with no budget role there is no within-the-cap view.
        for x, y in [("bytes_per_op", "ns_per_op"), ("payload_size_kb", "time_per_request_ms"), ("rss_mb", "error_rate"), ("model_size_mb", "pooled_wer")]:
            rows.append((f"tradeoffViews({{key: '{x}', unit: 'MB', higherIsBetter: false}}, {{key: '{y}', higherIsBetter: false}})", ["values", "pct"]))
        node_rows(self, core(), rows)

    def test_the_fronts_staircase_turns_at_the_corner_both_neighbours_beat(self) -> None:
        # Two neighbours on a front, sorted by x: one wins on x, the other on y, for every pair of directions.
        for hx, hy, want in [(True, True, {"x": 1, "y": 2}), (False, False, {"x": 3, "y": 5}), (True, False, {"x": 1, "y": 5}), (False, True, {"x": 3, "y": 2})]:
            with self.subTest(hib=(hx, hy)):
                axes = [{"key": "x", "hib": hx}, {"key": "y", "hib": hy}]
                a_wins_y = hx  # the larger x wins on x when higher is better, so the smaller x must win on y
                a, b = ({"x": 1, "y": 5 if hy else 2}, {"x": 3, "y": 2 if hy else 5}) if a_wins_y else ({"x": 1, "y": 2 if hy else 5}, {"x": 3, "y": 5 if hy else 2})
                corner = self.run_js(f"stairCorner({json.dumps(a)}, {json.dumps(b)}, {json.dumps(axes)})")
                self.assertEqual(corner, want)
                for p in (a, b):  # both neighbours are at least as good as the corner on each axis
                    for ax in axes:
                        self.assertTrue(p[ax["key"]] >= corner[ax["key"]] if ax["hib"] else p[ax["key"]] <= corner[ax["key"]], (p, corner, ax))

    def test_a_sourced_reference_is_the_same_size_rival_and_says_it_fails_the_gate(self) -> None:
        refs = [{"label": "stock Q4_K_M", "metrics": {"pooled_wer_ratio_vs_q8": 1.187, "model_size_mb": 1319.83, "eligible": 0}, "gateFailed": True,
                 "failures": ["nonspeech: 23 runaway clips only the candidate has"], "source": {"file": "handy_q4km-dev.json"}},
                {"label": "Q8_0", "metrics": {"pooled_wer_ratio_vs_q8": 1.0, "model_size_mb": 2185.03}, "gateFailed": False, "source": {"file": "q8_0-dev.json"}},
                {"label": "unrelated", "metrics": {"latency_ms": 3}}]
        got = self.run_js(f"tradeoffRefs({json.dumps(refs)}, 'model_size_mb', 'pooled_wer_ratio_vs_q8', {json.dumps(self.SIZE)})")
        self.assertEqual([(r["name"], r["x"], r["y"], r["same"], r["gateFailed"], r["why"], r["file"]) for r in got],
                         [("stock Q4_K_M", 1319.83, 1.187, True, True, "nonspeech", "handy_q4km-dev.json"), ("Q8_0", 2185.03, 1.0, False, False, None, "q8_0-dev.json")])
        self.assertEqual(self.run_js("tradeoffRefs([], 'model_size_mb', 'pooled_wer_ratio_vs_q8', null)"), [])


@unittest.skipUnless(NODE, "node not installed")
class LeaderStepTests(unittest.TestCase):
    """The version chart's new leaders, read from the collector's runningBest on the template's own function."""

    def test_a_new_leader_is_a_version_that_is_its_own_best_so_far(self) -> None:
        fixture = run_snapshot()["runningBest"]["latency_ms"]
        led = [r["version"] for r in fixture if r["mean"] is not None and r["bestVersion"] == r["version"]]
        self.assertTrue(led)
        gaps = [{"version": 1, "mean": None, "bestVersion": None}, {"version": 2, "mean": 5, "bestVersion": 2}, {"version": 3, "mean": 6, "bestVersion": 2},
                {"version": 4, "mean": None, "bestVersion": 2}, {"version": 5, "mean": 4, "bestVersion": 5}]
        # (runningBest series, the numbered new leaders)
        rows = [
            (fixture, [{"version": v, "first": i == 0, "n": i} for i, v in enumerate(led)]),
            (gaps, [{"version": 2, "first": True, "n": 0}, {"version": 5, "first": False, "n": 1}]),  # gaps are not new leaders
            ([], []),  # a metric with no stored direction has an empty runningBest
        ]
        node_rows(self, core(), [(f"leaderSteps({json.dumps(series)})", want) for series, want in rows])


@unittest.skipUnless(NODE, "node not installed")
class PageScriptTests(unittest.TestCase):
    def test_no_function_declares_a_name_twice(self) -> None:
        # App once declared `var bump` twice: the second shadowed the theme counter's setter, so switching to light kept the
        # dark theme's colours. Each function compiles with its vars as lets, which refuses a name declared twice in one scope.
        names = [n for n in re.findall(r"^function (\w+)\(", PAGE, re.M) if "\nfunction " in PAGE[PAGE.index("function " + n + "(") + 1:]]
        self.assertIn("App", names)
        self.assertGreater(len(names), 100)
        js = "\n".join("try { new Function(" + json.dumps(re.sub(r"\bvar\b", "let", studio_function(n))) + ") } catch (e) { console.log("
                       + json.dumps(n) + " + ': ' + e.message) }" for n in names)
        out = subprocess.run([NODE, "-"], input=js, capture_output=True, text=True, timeout=60, check=True).stdout
        self.assertEqual(out.strip(), "", "a function declares a name twice")

    def test_the_table_columns_fit_the_cards_width(self) -> None:
        # The fixed columns leave What changed its room from a 1,000px window with the rail beside the card.
        cols = node_json(studio_vars("TABLE_COLS") + "console.log(JSON.stringify(TABLE_COLS));")
        self.assertLessEqual(sum(int(w.rstrip("px")) for w in cols.values()), 626, cols)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_page_script_parses(self) -> None:
        html = build_studio.build([run_snapshot()])
        script = max(re.findall(r"<script>(.*?)</script>", html, re.S), key=len)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "studio.js"
            path.write_text(script, encoding="utf-8")
            subprocess.run(["node", "--check", str(path)], check=True)


class BuilderDecisionTables(unittest.TestCase):
    """The builder's rules on its input, one row per case: what it refuses, leaves out, rewrites and says."""

    def test_a_snapshot_it_cannot_draw_is_refused_with_its_reason(self) -> None:
        one, pareto = run_snapshot, {"only": "pareto"}
        rows = (  # (case, snapshots, build options, error it must raise[, True when nothing may reach stderr first])
            ("a NaN, named by where it is", [with_nan_std()], {}, r"the snapshot's datasets\[0\]\.snapshot\.versions\[0\]\.metrics\.latency_ms\.std is NaN or Infinity"),
            ("a bad run in a project, by position and id", [edited(lambda: project_snapshot(3), ("runs", 2, "schemaVersion"), 1)], {}, r"snapshot 1, run 3 \(run-2\): schemaVersion is 1"),
            ("--only sessions on sessions sharing only controls", [project_sharing_only_controls()], {"only": "sessions"}, "share no target metric"),
            ("no baseline.readings", [edited(one, ("baseline", "readings"))], {}, "`baseline.readings` is missing"),
            ("a version's metrics as a list", [edited(one, ("versions", 0, "metrics"), [])], {}, "a version's `metrics` is not a JSON object"),
            ("a reading that is not an object", [edited(one, ("versions", 0, "metrics", "quality_score"), 0.5)], {"only": "ai"}, "a version's metric reading is not a JSON object"),
            ("pareto as a list", [edited(one, ("pareto",), [])], pareto, "`pareto` is not"),
            ("pareto axes as strings", [edited(one, ("pareto",), {"axes": ["x", "y"]})], pareto, "`pareto` is not"),
            ("pareto axes with only a key", [edited(one, ("pareto",), {"axes": [{"key": "x"}]})], pareto, "`pareto` is not"),
            ("bestLines as a string", [edited(one, ("bestLines",), "v2 leads")], pareto, "`bestLines` is not {label, lede, notes}"),
            ("bestLines without a lede", [edited(one, ("bestLines", "lede"))], {}, "`bestLines` is not {label, lede, notes}"),
            ("--failed on a snapshot --only leaves out", [one(), one()], {"failed": ["2:1:1"], "only": "ranked"}, "--failed can mark only snapshot 1"),
            ("--failed on a session --only leaves out", [project_snapshot(3)], {"failed": ["1:3:1"], "only": "forest"}, "--failed can mark only session 1"),
            ("--only naming no card", [project_snapshot(2)], {"only": "nope"}, "--only must be one of", True),
        )
        for case, snapshots, options, error, *quiet in rows:
            with self.subTest(case):
                err = io.StringIO()
                with contextlib.redirect_stderr(err), self.assertRaisesRegex(ValueError, error):
                    build_studio.build(snapshots, **options)
                if quiet:
                    self.assertEqual(err.getvalue(), "", "checked before anything is said")
        build_studio.build([one()], failed=["01:1:1"], only="forest")  # a padded snapshot number is still snapshot 1
        self.assertIs(build_studio.SCHEMA_VERSION, collect_discovery.SCHEMA_VERSION)

    def test_a_run_with_nothing_to_compare_is_left_out_and_named(self) -> None:
        for metric, failed in (("quality_score", True), ("compile_runtime", False)):  # only AI scores; only build timings
            with self.subTest(metric):
                data = embedded(build_studio.build([project_where_run_2_has_only(metric, failed)]))["datasets"][0]
                self.assertEqual((len(data["sessions"]), [r["id"] for r in data["leftOut"]]), (2, ["run-1"]))

    def test_a_one_card_page_embeds_only_the_snapshot_it_draws(self) -> None:
        html = build_studio.build([run_snapshot(), edited(run_snapshot, ("run", "id"), "second-run")], only="ranked")
        self.assertEqual(len(embedded(html)["datasets"]), 1)

    def test_no_dashes_rewrites_text_and_keeps_identifiers_and_signs(self) -> None:
        rows = (  # (input, output)
            ("Retry v2–v5 tiling", "Retry v2 to v5 tiling"),
            ("—Fuse kernels", "Fuse kernels"),
            ("Fuse kernels —", "Fuse kernels"),
            ("results: 5 – –3", "results: 5 to −3"),
            (["latency –12%", "–0.5 ms", "x (–2.1%)"], ["latency −12%", "−0.5 ms", "x (−2.1%)"]),
            ({"title": "1–2–3 joins — fast", "key": "a–b", "metrics": {"x–y": {"label": "p–q"}}},
             {"title": "1 to 2 to 3 joins, fast", "key": "a–b", "metrics": {"x–y": {"label": "p, q"}}}),
        )
        for raw, plain in rows:
            with self.subTest(raw=raw):
                self.assertEqual(build_studio.no_dashes(raw), plain)

    def test_what_the_builder_says_on_stderr(self) -> None:
        rows = (  # (snapshots, build options, line it must say)
            ([edited(run_snapshot, ("bestLines", "metric"))], {}, "collected by an older collect_discovery.py (no bestLines.metric)"),
            ([project_snapshot(3)], {"failed": ["1:2:1"]}, "--failed 1:2:1: marks v1 in Discovery session 2 (run run-1)"),
        )
        for snapshots, options, line in rows:
            with self.subTest(line):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    build_studio.build(snapshots, **options)
                self.assertIn(line, err.getvalue())


if __name__ == "__main__":
    unittest.main()
