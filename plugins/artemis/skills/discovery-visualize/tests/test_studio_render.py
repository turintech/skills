#!/usr/bin/env python3
"""The chart studio page drawn in headless Chrome: what each card shows and saves, on desktop and phone.
Skipped without Chrome or Chromium; the builder's own rules are in test_build_studio.py."""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import build_studio  # noqa: E402
import check_report  # noqa: E402
import collect_discovery  # noqa: E402
from studio_fixtures import (  # noqa: E402
    CHROME, KEY, VISIBLE, by_label, click, ds, embedded, late, low_then_high, many_versions, noted_snapshot, probed,
    project_snapshot, redrawable, run_snapshot, with_intervals,
)
from test_build_studio import two_targets  # noqa: E402


def no_pct(snap: dict, label: str) -> None:
    """Falcon kept its verdict but gave no % for this version on the lead metric (an original of 0, say)."""
    st = by_label(snap)[label]["metrics"][KEY]
    st["pctBetter"] = None
    st["vsBaseline"]["improvementPct"] = None


def without_web_font(html: str, family: str | None) -> str:
    """The page as a viewer sees it when Google Fonts is out of reach: the system's own sans, or the named one."""
    html = re.sub(r'<link rel="stylesheet" href="https://fonts\.googleapis\.com/[^"]*">', "", html)
    return html.replace("Archivo", family) if family else html


def installed(family: str) -> bool:
    try:
        out = subprocess.run(["fc-match", "-f", "%{family}", family], capture_output=True, text=True, timeout=30, check=False).stdout
    except OSError:
        return False
    return family in out.split(",")  # fc-match names a substitute when the family is missing



class PhoneAndDesktopLayoutTests(unittest.TestCase):
    """What a phone and a desktop show: zero, Best and verdicts in view, the chosen session marked, CSV under each top."""

    @classmethod
    def setUpClass(cls) -> None:
        if not CHROME:
            raise unittest.SkipTest("no Chrome")

    def test_a_phone_keeps_zero_best_and_verdicts_visible_and_fits_five_groups(self) -> None:
        project = project_snapshot(5)
        titles = ["Use bucket_time_keys_before_probing_hash_join_partitions in query_planner.optimize",
                  "Use BucketTimeKeysBeforeProbingHashJoinPartitionsInQueryPlannerOptimize now",
                  "Pin a3f9c2e81b7d4f06a5e3c9b2d1f8e7a6c5b4d3e2f1a0b9c8 as the seed"]
        for v, title in zip(project["runs"][0]["versions"], titles):
            v["experimentTitle"] = title
        html = build_studio.build([project])
        got = probed(html, "p-proj-1", VISIBLE + """
          return { ranked: texts('ranked'), wide: document.documentElement.scrollWidth, table: card('table').querySelector('table').getBoundingClientRect().width,
                   card: card('table').getBoundingClientRect().width, inner: innerWidth, tableText: card('table').textContent };""", phone=True, more=True)
        boxes = build_studio.build([project], only="box")
        swipe = probed(boxes, "p-proj-1", VISIBLE + "return !!card('box').querySelector('.hint');", phone=True)
        self.assertIn("0%", got["ranked"])
        self.assertFalse(any("Best" in t for t in got["ranked"]), "Best is the Composite pick; one metric's chart never marks it")
        run = build_studio.build([with_intervals(run_snapshot())], only="forest")
        forest = probed(run, embedded(run)["datasets"][0]["id"], VISIBLE + "return texts('forest');", phone=True)
        # A phone shows each verdict as its mark beside the change; every version keeps one.
        self.assertTrue(any(t.endswith("▲") for t in forest) and any(t.endswith("≈") for t in forest), forest)
        self.assertFalse(swipe, "five box groups should fit a phone with no Swipe hint")
        self.assertEqual(got["inner"], 390)
        self.assertLessEqual(got["wide"], 390)
        self.assertLessEqual(got["table"], got["card"], "a long code name in a title pushed the table off the screen")
        self.assertIn("query_\u200bplanner.\u200boptimize", got["tableText"], "a code name should break at its _ and . first")


class LeadMetricAndTypeTests(unittest.TestCase):
    """The lead metric, no style editing, the Own layout, text of 15px or more, and Conclusion boxes."""

    @classmethod
    def setUpClass(cls) -> None:
        if not CHROME:
            raise unittest.SkipTest("no Chrome")

    def test_the_page_leads_with_the_most_important_metric(self) -> None:
        js = ("return { h1: document.querySelector('.headline').textContent, best: document.querySelector('[data-card=best] .means').textContent,"
              " panels: [].map.call(document.querySelectorAll('[data-card=best] .ptitle'), function (t) { return t.textContent; }),"
              " reset: [].map.call(document.querySelectorAll('button'), function (b) { return b.textContent; }).filter(function (t) { return /Reset/.test(t); }) };")
        # Without the collector's bestLines.metric (an older snapshot), the page ranks by importance itself.
        for told in (True, False):
            with self.subTest(bestLines_metric=told):
                snap = low_then_high()
                if not told:
                    snap["bestLines"].pop("metric")
                    snap["bestLines"].pop("order")  # an older snapshot carries neither
                html = build_studio.build([snap])
                got = probed(html, embedded(html)["datasets"][0]["id"], js)
                self.assertIn("Latency", got["h1"], "the headline led on a low-importance metric that did not move")
                self.assertNotIn("db size", got["h1"].lower())
                self.assertIn("Latency", got["best"])
                self.assertTrue(got["panels"] and got["panels"][0].startswith("Latency"), f"the Best card should show the most important metric first: {got['panels']}")
                self.assertEqual(got["reset"], ["Reset"])

    def test_conclusions_are_called_conclusion_and_no_text_is_under_12px(self) -> None:
        html = build_studio.build([run_snapshot()])
        got = probed(html, embedded(html)["datasets"][0]["id"], """
          var small = []; var walk = document.createTreeWalker(document.getElementById('root'), NodeFilter.SHOW_TEXT);
          for (var n = walk.nextNode(); n; n = walk.nextNode()) { var el = n.parentElement; if (!n.data.trim() || !el || el.closest('[hidden]')) continue;
            var cs = getComputedStyle(el); if (cs.visibility === 'hidden' || cs.display === 'none') continue;
            if (parseFloat(cs.fontSize) < 12) small.push(n.data.trim().slice(0, 30) + ' ' + cs.fontSize); }
          var heads = [].map.call(document.querySelectorAll('.means h3'), function (h) { return h.textContent; });
          var mono = [].filter.call(document.querySelectorAll('svg text, svg tspan, table.sum td.n'), function (t) { return /Mono|monospace/.test(getComputedStyle(t).fontFamily); }).length;
          return { small: small.slice(0, 5), heads: heads, mono: mono, old: document.getElementById('root').textContent.indexOf('What this means') };""")
        self.assertEqual(got["small"], [])
        self.assertTrue(got["heads"] and all(h == "Conclusion" for h in got["heads"]), got["heads"])
        self.assertEqual(got["old"], -1)
        self.assertEqual(got["mono"], 0, "numbers should be in the text face")


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class BestCardTests(unittest.TestCase):
    def test_chart_one_draws_no_line_for_the_best_on_one_metric_alone(self) -> None:
        snap = noted_snapshot()
        self.assertIn("compile_runtime", snap["bestLines"]["notes"])
        html = build_studio.build([snap])
        text = probed(html, ds(html), "return document.querySelector('[data-card=\"best\"]').textContent;")
        self.assertNotIn("Best on this metric alone", text, "no line under chart 1's panels")
        self.assertRegex(probed(html, ds(html), "return document.body.textContent;"), r"Also best on one metric: v4 on ", "the header still names it")

    def test_panels_follow_the_headline_not_snapshot_order(self) -> None:
        # Staging run 470b9ac1: the headline led on p95 but the card's first panel was still answers, listed first.
        snap = low_then_high()  # db_size_mb listed first; latency_ms in a higher importance tier, so the collector leads on it
        self.assertEqual(snap["bestLines"]["metric"], KEY)
        html = build_studio.build([snap])
        text = probed(html, ds(html), "return document.querySelector('[data-card=\"best\"]').textContent;")
        self.assertLess(text.index("Latency (ms)"), text.index("Db size MB"), text[:300])


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class TimeCardTests(unittest.TestCase):
    def test_the_composite_view_rings_the_web_uis_best(self) -> None:
        snap = run_snapshot()
        by = by_label(snap)
        for label, fitness in (("v2", 0.9), ("v4", 0.7)):
            by[label].update(fitness=fitness, displayStatus="scored")
        snap["webUiBest"] = {"version": 2, "label": "v2", "fitness": 0.9}
        snap["bestLines"].update(version=4, label="v4", byComposite=False)
        html = build_studio.build([snap])
        got = probed(html, ds(html), VISIBLE + "return texts('time').filter(function (t) { return /Best /.test(t); });", act=click("time", "Overall score"))
        self.assertEqual(got, ["Web UI Best v2: 0.900"])  # the page's Best is v4 here, so the ring says whose Best it is


class SessionNamingAndOnlyTests(unittest.TestCase):
    """Discovery sessions are never called runs, --only draws one card, and the forest shades both sides."""

    @classmethod
    def setUpClass(cls) -> None:
        if not CHROME:
            raise unittest.SkipTest("no Chrome")

    def test_only_draws_one_card_with_no_switchers(self) -> None:
        html = build_studio.build([run_snapshot()], only="forest")
        got = probed(html, embedded(html)["datasets"][0]["id"], "return { cards: [].map.call(document.querySelectorAll('section.card'), function (c) { return c.dataset.card; }), switches: [].map.call(document.querySelectorAll('.bar .ctl > span:first-child'), function (s) { return s.textContent; }), h1: document.querySelectorAll('h1').length };")
        self.assertEqual(got, {"cards": ["forest"], "switches": ["Theme"], "h1": 0})
        with self.assertRaisesRegex(ValueError, "--only must be one of"):
            build_studio.build([run_snapshot()], only="pie")


class ValueAxisAndVerdictTests(unittest.TestCase):
    """Bar charts get a value axis from zero, every Conclusion looks the same, and every verdict is said."""

    @classmethod
    def setUpClass(cls) -> None:
        if not CHROME:
            raise unittest.SkipTest("no Chrome")

    def test_every_verdict_reaches_the_conclusion_when_the_composite_best_is_not_significant_and_the_rest_regressed(self) -> None:
        # A real run's shape: Best at 1.4% less with an interval across 0, every other version significantly regressed.
        snap = with_intervals(run_snapshot())
        moved = [v for v in snap["versions"] if (v["metrics"].get("latency_ms") or {}).get("vsBaseline")]
        self.assertGreaterEqual(len(moved), 2)
        for best in (snap["webUiBest"], snap["bestLines"]):
            best.update(version=moved[0]["version"], label=moved[0]["label"])
        changes = [(1.4, -2.0, 4.0, "noise")] + [(-70.0 - 50 * i, -90.0 - 50 * i, -50.0 - 50 * i, "worse") for i in range(len(moved) - 1)]
        for v, (pct, lo, hi, verdict) in zip(moved, changes):
            v["metrics"]["latency_ms"]["pctBetter"] = pct
            v["metrics"]["latency_ms"]["vsBaseline"].update(improvementPct=pct, ciLowPct=lo, ciHighPct=hi, verdict=verdict)
            for r in snap["rankings"].get("latency_ms", []):
                if r["version"] == v["version"]:
                    r["pctBetter"] = pct
        lines = """var lines = function (id) { var c = document.querySelector('[data-card="' + id + '"]'); return c ? [].map.call(c.querySelectorAll('.means li'), function (l) { return l.textContent; }) : null; };"""
        html, forest = build_studio.build([snap]), build_studio.build([snap], only="forest")
        got = {"table": probed(html, embedded(html)["datasets"][0]["id"], lines + "return lines('table');", more=True),
               "forest": probed(forest, embedded(forest)["datasets"][0]["id"], lines + "return lines('forest');")}
        worst = moved[-1]["label"]
        for card in ("forest", "table"):
            text = " | ".join(got[card] or [])
            self.assertNotIn("No interval clears", text)
            self.assertRegex(text, rf"{len(moved) - 1} of \d+ significantly regressed: {worst} ", card)
        self.assertRegex(" | ".join(got["forest"]), rf"1 of {len(moved)} no significant difference: {moved[0]['label']} 1.4% less")
        self.assertNotIn("Best", " | ".join(got["forest"] + got["table"]), "one metric's Conclusion never names the Composite Best")


class BuilderRefusalAndTooltipTests(unittest.TestCase):
    """--only refuses a chart the data lacks, the pp line is falcon's, and a box needs falcon's quartiles."""

    @unittest.skipUnless(CHROME, "no Chrome")
    def test_the_builder_refuses_exactly_the_charts_the_page_leaves_out(self) -> None:
        # drawable() restates the page's pareto() and hasAIScores(); this holds the two together. One page per snapshot.
        full = run_snapshot()
        bare = copy.deepcopy(full)
        bare["metrics"] = [m for m in bare["metrics"] if m["kind"] != "quality"]
        for v in bare["versions"]:
            v["metrics"].pop("quality_score", None)
        unscored = copy.deepcopy(full)
        for v in unscored["versions"]:
            if v["metrics"].get("quality_score"):
                v["metrics"]["quality_score"]["mean"] = None
        axes = copy.deepcopy(full)
        defs = {m["key"]: m for m in axes["metrics"]}
        keys = ["latency_ms", "compile_runtime"]
        axes["pareto"] = {"axes": [{"key": k, "higherIsBetter": defs[k]["higherIsBetter"], "kind": defs[k]["kind"]} for k in keys],
                          "points": collect_discovery.pareto_front(axes["versions"], keys, defs)}
        no_points = copy.deepcopy(axes)
        del no_points["pareto"]["points"]
        for name, snap in (("full", full), ("bare", bare), ("unscored", unscored), ("axes", axes), ("no points", no_points)):
            html = build_studio.build([snap])
            data = embedded(html)["datasets"][0]
            got = probed(html, data["id"], "return { cards: [].map.call(document.querySelectorAll('section.card'), function (c) { return c.dataset.card; }),"
                                           " errors: document.querySelectorAll('.err').length };", more=True)
            for card in ("tradeoff", "pareto", "ai"):
                with self.subTest(snapshot=name, card=card):
                    self.assertEqual(card in got["cards"], build_studio.drawable(card, data) is None, got)
            self.assertFalse("tradeoff" in got["cards"] and "pareto" in got["cards"], f"one trade-off card at most: {got}")
            self.assertEqual(got["errors"], 0, name)


class BestOnlyOverallTests(unittest.TestCase):
    @unittest.skipUnless(CHROME, "no Chrome")
    def test_best_is_marked_only_where_the_chart_is_about_the_overall_pick(self) -> None:
        html = build_studio.build([with_intervals(run_snapshot())])
        got = probed(html, embedded(html)["datasets"][0]["id"], VISIBLE + r"""
          // the trade-off and Pareto cards mark Best as a solid triangle, the box plots as a solid box and the All versions table with a
          // badge in its Version column, so none is in this per-metric list; the table's one badge is checked below
          var cards = ['ranked', 'forest', 'time', 'ai'].filter(card);
          var badges = [].map.call(card('table').querySelectorAll('.badge-best'), function (b) { return [b.textContent, b.closest('td').querySelector('button.vname').textContent]; });
          return { marked: cards.filter(function (id) { return /\bBest\b/.test(card(id).innerText); }),
                   best: /\bBest\b/.test(card('best').innerText), cards: cards, badges: badges };""", more=True)
        for drawn in ("ranked", "time"):
            self.assertIn(drawn, got["cards"], got)
        best = run_snapshot()["webUiBest"]["label"]
        self.assertEqual(got["badges"], [["Best", best]], "exactly one Best badge in the table, on Artemis's Best")
        self.assertEqual(got["marked"], [], "a per-metric chart marks the Composite Best")
        forest = build_studio.build([with_intervals(run_snapshot())], only="forest")
        self.assertNotRegex(probed(forest, embedded(forest)["datasets"][0]["id"], "return document.querySelector('[data-card=\"forest\"]').innerText;"), r"\bBest\b", "the forest marks the Composite Best")
        self.assertTrue(got["best"], "the Is-it-better card still names Best")
        from studio_fixtures import bench_with_runs
        snap = bench_with_runs()
        boxes = build_studio.build([snap], only="box")
        marks = probed(boxes, embedded(boxes)["datasets"][0]["id"], """var c = document.querySelector('[data-card="box"]');
          // The Best label is drawn inside its own box's group (data-group, the group's name), so read the group it sits in.
          return [].map.call(c.querySelectorAll('text.box-best'), function (t) { var g = t.closest('[data-group]'); return [t.textContent, g ? g.getAttribute('data-group') : null]; });""")
        self.assertEqual(marks, [["Best", snap["webUiBest"]["label"]]], "one Best label on the box card, over Artemis's Best and no other version")
        project = build_studio.build([project_snapshot(2)])
        sessions = probed(project, embedded(project)["datasets"][0]["id"], "return document.querySelector('[data-card=\"sessions\"]').innerText;")
        self.assertNotRegex(sessions, r"\bBest\b", "the sessions chart marks a Composite Best")


class OutlierAndAxisTests(unittest.TestCase):
    """The outlier rule, no impossible axis values, even ticks, phone labels clear of marks, plain words."""

    @classmethod
    def setUpClass(cls) -> None:
        if not CHROME:
            raise unittest.SkipTest("no Chrome")

    @staticmethod
    def shop_shape() -> dict:
        # A real run's shape: three ~98-99.9% gains on a lower-is-better time, and v4 at 517.6% more, interval 11x the rest.
        snap = with_intervals(run_snapshot())
        moved = [v for v in snap["versions"] if (v["metrics"].get("latency_ms") or {}).get("vsBaseline")]
        for v, (pct, lo, hi, verdict) in zip(moved, [(99.9, 99.8, 99.95, "better"), (98.3, 98.1, 98.6, "better"), (-517.6, -1100.0, -60.0, "worse")]):
            v["metrics"]["latency_ms"]["pctBetter"] = pct
            v["metrics"]["latency_ms"]["vsBaseline"].update(improvementPct=pct, ciLowPct=lo, ciHighPct=hi, verdict=verdict)
            for r in snap["rankings"]["latency_ms"]:
                if r["version"] == v["version"]:
                    r["pctBetter"] = pct
        sides = [snap["baseline"]["metrics"]["latency_ms"]] + [v["metrics"]["latency_ms"] for v in moved]
        for st, runs in zip(sides, ([9641.3, 9358.7, 9266.0, 9379.5, 9400.0], [9.0, 9.5, 10.0, 10.5, 11.0], [150.0, 160.0, 170.0, 165.0, 155.0], [57000.0, 70000.0, 81000.0, 90000.0, 99053.0])):
            st.update(runs=runs, min=min(runs), max=max(runs), mean=sum(runs) / len(runs), count=len(runs), q1=sorted(runs)[1], median=sorted(runs)[2], q3=sorted(runs)[3])
        return snap

    TICKS = r"""
      var axisText = function (id, axis) { return [].map.call(document.querySelectorAll('[data-card="' + id + '"] .recharts-' + axis + '-tick-labels text'), function (t) { return t.textContent.trim(); }).filter(function (t) { return /^[\u2212+-]?[\d,.]+%?$/.test(t); }); };
      var ticks = function (id) { return axisText(id, 'xAxis'); }, yticks = function (id) { return axisText(id, 'yAxis'); };
      var arrows = function (id) { return document.querySelectorAll('[data-card="' + id + '"] .clip-arrow').length; };
      var txt = function (id) { return document.querySelector('[data-card="' + id + '"]').innerText; };"""

    @staticmethod
    def pct(t: str) -> float:
        return float(t.replace("−", "-").replace("+", "").replace("%", ""))

    def test_a_far_outlier_is_clipped_at_the_edge_with_its_value_and_the_axis_fits_the_rest(self) -> None:
        html, fp = build_studio.build([self.shop_shape()]), build_studio.build([self.shop_shape()], only="forest")
        got = probed(html, embedded(html)["datasets"][0]["id"], self.TICKS + """
          return { ranked: ticks('ranked'), box: yticks('box'), arrows: [0, arrows('ranked'), arrows('box')],
                   boxText: txt('box'), h1: document.querySelector('.headline').textContent };""", more=True)
        f = probed(fp, embedded(fp)["datasets"][0]["id"], self.TICKS + "return { ticks: ticks('forest'), arrows: arrows('forest'), text: txt('forest') };")
        got.update(forest=f["ticks"], forestText=f["text"])
        got["arrows"][0] = f["arrows"]
        forest = [self.pct(t) for t in got["forest"]]
        self.assertEqual(got["arrows"][0], 1, "the forest clips v4 at its edge")
        self.assertGreaterEqual(min(forest), -200, f"the forest axis fits the rest, not v4: {forest}")
        self.assertIn("517.6% more", got["forestText"], "a clipped row keeps its value")
        self.assertEqual(got["arrows"][1], 1, "the ranked bars clip v4's 517.6% too (5.2x the rest)")
        self.assertLess(min(self.pct(t) for t in got["ranked"]), 0, "a clipped regression keeps room on the worse side")
        self.assertLessEqual(-min(self.pct(t) for t in got["ranked"]), 100, got["ranked"])
        self.assertEqual(got["arrows"][2], 1, "the box card clips v4's 99,053 ms group")
        box = [float(t.replace(",", "")) for t in got["box"]]
        self.assertGreaterEqual(min(box), 0, f"ms can't go below 0: {box}")
        self.assertLess(max(box), 20000, f"the box axis fits the rest: {box}")
        self.assertIn("to 99,053", got["boxText"].replace("\\n", " "))

    def test_an_outlier_whose_whole_interval_is_past_the_edge_leaves_the_axis_on_the_rest(self) -> None:
        # A real SQL run's shape: gains of 11% and 25%, and one 2294% regression whose interval (-2328% to -2261%) is
        # nowhere on the axis. Its error bar must not stretch the axis back out to it (which squashed every other row onto 0),
        # and it shows one arrow, not two, with its value.
        snap = self.shop_shape()
        moved = [v for v in snap["versions"] if (v["metrics"].get("latency_ms") or {}).get("vsBaseline")]
        real = [(24.5, 22.6, 26.4, "better"), (11.2, 10.0, 12.3, "better"), (-2294.4, -2328.2, -2260.6, "worse")]
        for v, (pct, lo, hi, verdict) in zip(moved, real):
            v["metrics"]["latency_ms"]["pctBetter"] = pct
            v["metrics"]["latency_ms"]["vsBaseline"].update(improvementPct=pct, ciLowPct=lo, ciHighPct=hi, verdict=verdict)
            for r in snap["rankings"]["latency_ms"]:
                if r["version"] == v["version"]:
                    r["pctBetter"] = pct
        html = build_studio.build([snap], only="forest")
        got = probed(html, embedded(html)["datasets"][0]["id"], self.TICKS + """
          var c = document.querySelector('[data-card="forest"]');
          var zero = +c.querySelector('.recharts-reference-line line').getAttribute('x1');
          var dots = [].map.call(c.querySelectorAll('svg.recharts-surface circle'), function (e) { return +e.getAttribute('cx'); });
          return { ticks: ticks('forest'), arrows: arrows('forest'), open: c.querySelectorAll('.ci-open').length, text: txt('forest'),
                   room: Math.max.apply(null, dots) - zero };""")
        ticks = [self.pct(t) for t in got["ticks"]]
        # Ticks alone can't show the squash: Recharts still draws the given ticks inside a stretched axis. Positions can.
        self.assertGreater(got["room"], 100, f"the 25% gain sits well clear of the 0 line, not squashed onto it ({got['room']:.0f}px)")
        self.assertGreaterEqual(min(ticks), -100, f"the axis fits the rest, not the outlier: {ticks}")
        self.assertGreaterEqual(max(ticks), 20, f"the 11% and 25% gains keep their room: {ticks}")
        self.assertEqual((got["arrows"], got["open"]), (1, 0), "one clip arrow for the outlier, no second arrow on the same edge")
        self.assertIn("2294.4% more", got["text"], "the clipped row keeps its value")
        self.assertNotIn("Very large changes", got["text"], "no pointer to a log scale")


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class MissingValueTests(unittest.TestCase):
    def test_no_percent_is_said_never_printed_as_zero(self) -> None:
        snap = run_snapshot()
        no_pct(snap, "v2")
        html = build_studio.build([snap])
        got = probed(html, ds(html), "return { h1: document.querySelector('.headline').textContent, best: document.querySelector('[data-card=\"best\"] .psub').textContent };")
        self.assertIn("v2 has no % change from Artemis on Latency (ms)", got["h1"])
        self.assertNotIn("0.0%", got["h1"] + got["best"])
        self.assertIn("no % change from Artemis", got["best"])


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class ChangeColourTests(unittest.TestCase):
    """A change label is coloured by good or bad, never by up or down, wherever it is printed."""

    SAME = """var norm = function (c) { var e = document.createElement('i'); e.style.color = c; return e.style.color; };
      var tok = function (n) { return norm(getComputedStyle(document.documentElement).getPropertyValue(n).trim()); };
      var name = function (c) { c = norm(c); return ['--gain-text', '--gain-soft', '--loss-text', '--loss-soft'].filter(function (n) { return tok(n) === c; })[0] || (c === norm(getComputedStyle(document.body).color) ? 'fg' : c); };"""

    def test_bars_take_falcons_verdict_colour_and_the_table_colours_by_direction_beside_falcons_sign(self) -> None:
        snap = with_intervals(run_snapshot())  # the first version significantly improved, the rest no significant difference
        worst = [v for v in snap["versions"] if (v["metrics"].get(KEY) or {}).get("vsBaseline")][-1]
        vb = worst["metrics"][KEY]["vsBaseline"]
        vb.update(verdict="worse", improvementPct=-abs(vb["improvementPct"] or 5), ciLowPct=-40, ciHighPct=-2)
        worst["metrics"][KEY]["pctBetter"] = vb["improvementPct"]
        html = build_studio.build([snap])
        got = probed(html, ds(html), self.SAME + """
          var bars = [].map.call(document.querySelectorAll('[data-card=ranked] svg text'), function (t) { var s = t.querySelectorAll('tspan'); return s.length > 1 ? [s[1].textContent, name(s[0].getAttribute('fill'))] : null; }).filter(Boolean);
          var table = [].map.call(document.querySelectorAll('[data-card=table] tbody tr'), function (r) { var c = r.querySelector('td.n .num'), i = r.querySelector('.vicon'), w = r.querySelector('.vword'); return c && i ? [i.getAttribute('aria-label'), c.className, w ? w.textContent : null] : null; }).filter(Boolean);
          var best = [].map.call(document.querySelectorAll('[data-card=best] .psub .val'), function (v) { return name(v.style.color); });
          return { bars: bars, table: table, best: best };""", more=True)
        want = {"Significantly improved": "--gain-text", "Significantly regressed": "--loss-text", "No significant difference": "fg"}
        # The All versions table colours a change by its direction (chgSpan), like every written line, with the verdict's sign beside it:
        # the sign alone, its word in its label and hover, never a word beside it.
        self.assertTrue(got["table"] and all(row[1] in ("num v-better", "num v-worse", "num") and row[0] and row[2] is None for row in got["table"]), got["table"])
        self.assertTrue(any(row[0] == "Significantly regressed" and row[1] == "num v-worse" for row in got["table"]), got["table"])
        for where in ("bars",):
            pairs = [(w.replace("\u25b2 ", "").replace("\u25bc ", "").replace("\u2248 ", ""), c) for w, c in got[where]]
            seen = {w for w, _ in pairs}
            with self.subTest(where=where):
                self.assertTrue({"Significantly improved", "Significantly regressed", "No significant difference"} <= seen, pairs)
                for w, c in pairs:
                    if w in want:
                        self.assertEqual(c, want[w], (where, w))
        self.assertTrue(got["best"] and all(c in ("--gain-text", "--loss-text", "fg") for c in got["best"]), got["best"])

    def test_one_run_against_one_takes_no_colour_of_its_own(self) -> None:
        html = build_studio.build([run_snapshot()])
        got = probed(html, ds(html), self.SAME + """
          return [].map.call(document.querySelectorAll('[data-card=ranked] svg text'), function (t) { var s = t.querySelector('tspan[font-weight="600"]'); return s && /% (less|more)/.test(s.textContent) ? [s.textContent, name(s.getAttribute('fill'))] : null; }).filter(Boolean);""")
        self.assertTrue(got, "the ranked bars print their changes")
        for text, colour in got:
            with self.subTest(label=text):
                self.assertEqual(colour, "fg", "falcon says pending, so the change stays neutral whichever way the estimate points")


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class SimpleFirstTests(unittest.TestCase):
    """Chart 1 is the Best against the original, a plain better-or-worse bar; chart 2 is the per-version verdict bar."""

    BANNED = re.compile(r"(?i)significan|needs more runs|\bruns?\b|rerun|interval|can't be told")

    def cards(self, snap):
        html = build_studio.build([snap])
        return probed(html, ds(html), """
          var cs = [].map.call(document.querySelectorAll('main .card, .card'), function (c) { return c.getAttribute('data-card'); });
          var one = document.querySelector('[data-card=best]');
          var tips = [].map.call(one.querySelectorAll('[title]'), function (t) { return t.getAttribute('title'); }).join(' | ');
          var hero = document.querySelector('.hero');
          var fill = [].map.call(one.querySelectorAll('.recharts-bar-rectangle path, .recharts-rectangle'), function (r) { return r.getAttribute('fill'); });
          return { order: cs.filter(function (x, i) { return cs.indexOf(x) === i; }), text: one.textContent, tips: tips, hero: hero ? hero.textContent : '', fill: fill,
                   better: getComputedStyle(document.documentElement).getPropertyValue('--better').trim() };""")

    def test_the_best_bar_is_artemis_purple_when_falcon_says_better(self) -> None:
        snap = with_intervals(run_snapshot())
        got = self.cards(snap)
        self.assertIn("better", got["text"])
        accent = probed(build_studio.build([snap]), ds(build_studio.build([snap])), "return getComputedStyle(document.documentElement).getPropertyValue('--accent').trim();")
        self.assertTrue(any(f and f.lower() == accent.lower() for f in got["fill"]), (got["fill"], accent))
        self.assertFalse(any(f and f.lower() == got["better"].lower() for f in got["fill"]), "verdict green is for chart 2 on")
        self.assertRegex(got["hero"], r"\d%", "the headline number is a % change")
        self.assertNotIn("\u00d7", got["hero"], "never a times-better ratio")


class TidierStudioTests(unittest.TestCase):
    """A tidier studio: one change card, box plots only when they earn it, a tidy table, one trend chart, a PDF."""

    @unittest.skipUnless(CHROME, "no Chrome")
    def test_the_table_shows_verdict_signs_with_a_key_and_the_interval_on_the_changes_hover(self) -> None:
        html = build_studio.build([with_intervals(run_snapshot())])
        got = probed(html, embedded(html)["datasets"][0]["id"], """
          var c = document.querySelector('[data-card="table"]');
          return { heads: [].map.call(c.querySelectorAll('th'), function (t) { return t.textContent; }), signs: [].map.call(c.querySelectorAll('td .vicon'), function (i) { return i.getAttribute('aria-label'); }),
                   key: c.querySelector('.ikey').textContent, ci: c.querySelectorAll('td.n .ci').length,
                   hovers: [].map.call(c.querySelectorAll('td.n[title]'), function (t) { return t.getAttribute('title'); }) };""")
        self.assertIn("Δ% vs original", got["heads"])
        self.assertFalse(any("95% interval" in h for h in got["heads"]), got["heads"])
        self.assertTrue(got["signs"] and all(got["signs"]), "every sign carries its verdict in words for a screen reader")
        for word in ("Significantly improved", "Needs more runs", "No significant difference", "Significantly regressed"):
            self.assertIn(word, got["key"])
        self.assertEqual(got["ci"], 0, "the interval is not printed in the cell")
        self.assertTrue(got["hovers"] and all(h.startswith("95% interval: ") for h in got["hovers"]), got["hovers"])
        self.assertIn("Hover a Δ% for its 95% interval", got["key"])


class FailedRowsAndTradeOffTests(unittest.TestCase):
    PCT = "[].filter.call(document.querySelectorAll('[data-card=tradeoff] .seg button'), function (b) { return b.textContent === '% change'; })[0].click();"  # the % change view, one click from Values
    """The table hides failed versions behind a counted toggle; the trade-off card reads Artemis's changes on two metrics."""

    @unittest.skipUnless(CHROME, "no Chrome")
    def test_failed_versions_are_hidden_counted_and_shown_as_a_cross(self) -> None:
        html = build_studio.build([run_snapshot()])
        ds = embedded(html)["datasets"][0]["id"]
        read = """var c = document.querySelector('[data-card="table"]'), b = [].filter.call(c.querySelectorAll('.tools button'), function (x) { return /failed versions/.test(x.textContent); })[0];
          return { rows: [].map.call(c.querySelectorAll('tbody tr td:first-child button.vname'), function (n) { return n.textContent.replace(/^✕ /, '').trim(); }), button: b ? b.textContent : null,
                   cross: [].map.call(c.querySelectorAll('td .vicon'), function (i) { return i.getAttribute('aria-label'); }).filter(function (l) { return /^Failed/.test(l); }), key: c.querySelector('.ikey').textContent };"""
        before = probed(html, ds, read)
        self.assertFalse({"v3", "v5"} & set(before["rows"]), before["rows"])  # v3 failed to generate, v5 to run
        self.assertEqual(before["button"], "Show failed versions (2)")
        self.assertIn("Failed to run (2, hidden)", before["key"])
        after = probed(html, ds, read, act="[].filter.call(document.querySelectorAll('[data-card=\"table\"] .tools button'), function (x) { return /failed versions/.test(x.textContent); })[0].click();")
        self.assertTrue({"v3", "v5"} <= set(after["rows"]), after["rows"])
        self.assertEqual(sorted(after["cross"]), ["Failed: execution failed", "Failed: generation failed"])

    @unittest.skipUnless(CHROME, "no Chrome")
    def test_the_trade_off_joins_the_stored_front_and_fades_the_rest(self) -> None:
        read = """var c = document.querySelector('[data-card="tradeoff"]'); if (!c) return null;
          return { means: [].map.call(c.querySelectorAll('.means li'), function (l) { return l.textContent; }).join(' | '),
                   faded: [].filter.call(c.querySelectorAll('g[opacity]'), function (g) { return g.getAttribute('opacity') === '0.75'; }).length, h2: c.querySelector('h2').textContent,
                   labels: [].map.call(c.querySelectorAll('svg text'), function (t) { return t.textContent; }) };"""
        sure = build_studio.build([two_targets()])
        got = probed(sure, embedded(sure)["datasets"][0]["id"], read, act=self.PCT)
        self.assertIn("On the Pareto front: v2, v4", got["means"])  # in order across, left to right: lower latency sits left
        self.assertIn("Pareto front", got["h2"])
        self.assertEqual(got["faded"], 1, "v1 is behind the collector's front: v4 is at least as good on both means")
        self.assertTrue({"v2 · Best", "v4"} <= set(got["labels"]), "every front version is labelled, Best as 'v2 · Best'")
        self.assertIn("Original", got["labels"])
        near = build_studio.build([two_targets(close=True)])
        got = probed(near, embedded(near)["datasets"][0]["id"], read, act=self.PCT)
        self.assertIn("On the Pareto front: v2, v4", got["means"], "overlapping intervals change nothing: the front makes no significance claim")
        self.assertNotIn("within noise", got["means"])
        self.assertEqual(got["faded"], 1)
        one = build_studio.build([run_snapshot()])
        self.assertIsNone(probed(one, embedded(one)["datasets"][0]["id"], read), "one measured metric: no trade-off card")

    @staticmethod
    def budgeted() -> dict:
        """latency_ms against a model size the collector marked as the budget (a stated 120 MB cap), with a sourced same-size rival."""
        snap = run_snapshot()
        snap["metrics"].append({"key": "model_size_mb", "label": "model size mb", "kind": "target", "higherIsBetter": False, "importance": "none",
                                "unit": "MB", "role": "budget", "cap": 120.0})
        snap["baseline"]["metrics"]["model_size_mb"] = {"mean": 100.0, "count": 1}
        for i, v in enumerate(snap["versions"]):
            if v["metrics"].get("latency_ms"):
                size = 104.0 + 4 * i
                v["metrics"]["model_size_mb"] = {"mean": size, "count": 1, "pctBetter": 100 - size, "vsBaseline": {"improvementPct": 100 - size, "verdict": "pending", "readings": 1}}
        snap["externalReferences"] = [{"label": "stock rival", "metrics": {"latency_ms": 7.0, "model_size_mb": 120.0}, "gateFailed": True,
                                       "failures": ["nonspeech: too many runaway clips"], "source": {"file": "rival.json", "sha256": "0" * 64, "note": None}}]
        return redrawable(snap)

    @staticmethod
    def in_bytes() -> dict:
        """The budget pair with the model size in bytes: ticks like 1,200,000,000 and a cap line across the plot."""
        snap = FailedRowsAndTradeOffTests.budgeted()
        k = 10_000_000
        m = next(m for m in snap["metrics"] if m["key"] == "model_size_mb")
        m.update(cap=m["cap"] * k, unit="bytes")
        snap["baseline"]["metrics"]["model_size_mb"]["mean"] *= k
        for v in snap["versions"]:
            st = v["metrics"].get("model_size_mb")
            if st:
                st["mean"] *= k
        snap["externalReferences"][0]["metrics"]["model_size_mb"] *= k
        return snap

    @unittest.skipUnless(CHROME, "no Chrome")
    def test_the_checker_catches_a_corner_or_axis_title_against_the_metrics_direction(self) -> None:
        html = build_studio.build([self.budgeted()], tradeoff="latency_ms,model_size_mb")
        def direction(ps):
            return [p for p in ps if p.startswith(("WRONG BETTER CORNER", "WRONG AXIS DIRECTION"))]
        self.assertEqual(direction(check_report.studio_render_checks(html, CHROME)), [])
        # A long metric name: the layout pass shortens the axis title with an ellipsis, and the checker reads its whole text.
        snap = self.budgeted()
        next(m for m in snap["metrics"] if m["key"] == "model_size_mb")["label"] = "nonspeech words per minute of the parent model size"
        self.assertEqual(direction(check_report.studio_render_checks(build_studio.build([snap], tradeoff="latency_ms,model_size_mb"), CHROME)), [])
        # A bug this guards: a fixed up-and-right corner and "% better" axis titles on two lower-is-better metrics.
        corner, title = 'bothText = "Better on both " + pc.arrow', '"% change, " + (sy > 0 ? "higher is better" : "lower is better")'
        self.assertEqual((html.count(corner), html.count(title)), (1, 1))
        found = direction(check_report.studio_render_checks(html.replace(corner, 'bothText = "Better on both \u2197"').replace(title, '"% better \u2192"'), CHROME))
        self.assertTrue(any(p.startswith('WRONG BETTER CORNER: "Better on both \u2197"') for p in found), found)
        self.assertTrue(any(p.startswith("WRONG AXIS DIRECTION:") and "model size" in p.lower() for p in found), found)

    @unittest.skipUnless(CHROME, "no Chrome")
    def test_the_checker_catches_an_empty_conclusion_bullet(self) -> None:
        html = build_studio.build([run_snapshot()]) + late("var ul = document.querySelector('[data-card=time] .means ul'); var li = document.createElement('li'); ul.appendChild(li);")
        self.assertTrue(any(p.startswith("EMPTY BULLET:") for p in check_report.studio_render_checks(html, CHROME)))


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class ExportTests(unittest.TestCase):
    CAPTURE = ("URL.createObjectURL = function (b) { b.text().then(function (t) { window.__saved = t; }); return 'about:blank'; };"
               "HTMLAnchorElement.prototype.click = function () {};")

    def test_the_svg_legend_draws_what_the_bars_draw(self) -> None:
        snap = with_intervals(run_snapshot())  # v1 improved, the rest no difference
        by_label(snap)["v4"]["metrics"][KEY]["vsBaseline"]["verdict"] = "pending"  # and one with no verdict, drawn by its direction
        html = build_studio.build([snap])
        act = self.CAPTURE + click("ranked", "Download") + " setTimeout(function () { " + click("ranked", "SVG") + " }, 200);"
        svg = probed(html, ds(html), "return window.__saved || '';", act=act)
        noise = probed(html, ds(html), "return getComputedStyle(document.documentElement).getPropertyValue('--noise').trim();")
        self.assertNotIn("Needs more runs", svg)
        amber = svg[:svg.index("No significant difference")]
        self.assertIn('fill="' + noise + '"', amber[amber.rfind("<rect"):], "no significant difference keeps its amber key")
        self.assertRegex(svg, r"(Better|Worse) than the original, no verdict", "a bar with no verdict has a direction key")
        self.assertNotIn('stroke-dasharray="3 2"', svg, "no dashed key: no bar is dashed")

    def test_a_plain_browser_save_never_claims_it_saved(self) -> None:
        html = build_studio.build([run_snapshot()])
        act = self.CAPTURE + click("ranked", "Download") + " setTimeout(function () { " + click("ranked", "CSV of the plotted data") + " }, 200);"
        toast = probed(html, ds(html), "var t = document.querySelector('.toast'); return t ? t.textContent : null;", act=act)
        self.assertIsNotNone(toast)
        self.assertFalse(toast.startswith("Saved"), toast)
        self.assertIn(".csv", toast)


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class ExportNotesTests(unittest.TestCase):
    def test_a_save_that_throws_says_so_for_png_and_csv(self) -> None:
        html = build_studio.build([run_snapshot()])
        for item, words in (("PNG, 2x", "PNG export failed"), ("CSV of the plotted data", "CSV export failed")):
            with self.subTest(item=item):
                # The export fetches its font first, so the toast comes when that settles: the first toast is kept, read up to 3s later.
                keep = ("window.__toast = null; new MutationObserver(function () { var t = document.querySelector('.toast'); if (t && !window.__toast) window.__toast = t.textContent; })"
                        ".observe(document.body, { subtree: true, childList: true, characterData: true });")
                act = keep + "URL.createObjectURL = function () { throw new Error('no url'); };" + click("ranked", "Download") + " setTimeout(function () { " + click("ranked", item) + " }, 200);"
                toast = probed(html, ds(html), "return window.__toast;", act=act, wait=3000)
                self.assertTrue(toast and toast.startswith(words), toast)


class SvgExportTests(unittest.TestCase):
    @unittest.skipUnless(CHROME, "no Chrome or Chromium")
    def test_an_svg_export_that_fails_says_so(self) -> None:
        html = build_studio.build([run_snapshot()])
        act = "window.Blob = function () { throw new Error('no blob'); };" + click("ranked", "Download") + " setTimeout(function () { " + click("ranked", "SVG") + " }, 200);"
        toast = probed(html, ds(html), "var t = document.querySelector('.toast'); return t ? t.textContent : null;", act=act)
        self.assertEqual(toast, "SVG export failed (no blob)")


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class CsvTests(unittest.TestCase):
    def csv(self, html: str, card: str, act: str = "") -> str:
        act = ExportTests.CAPTURE + act + " setTimeout(function () { " + click(card, "Download") + " setTimeout(function () { " + click(card, "CSV of the plotted data") + " }, 200); }, 300);"
        return probed(html, ds(html), "return window.__saved || '';", act=act)

    def test_a_tab_or_carriage_return_cell_is_kept_as_text(self) -> None:
        snap = run_snapshot()
        by_label(snap)["v1"]["experimentTitle"] = "\tcmd"
        by_label(snap)["v2"]["experimentTitle"] = "line\rbreak"
        html = build_studio.build([snap])
        act = ExportTests.CAPTURE + click("table", "Download") + " setTimeout(function () { " + click("table", "CSV of the data") + " }, 200);"
        csv = probed(html, ds(html), "return window.__saved || '';", act=act)
        self.assertIn("'\tcmd", csv)
        self.assertIn('"line\rbreak"', csv)


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class RealRunAndEdgeCaseTests(unittest.TestCase):
    def test_a_csv_cell_never_runs_as_a_formula(self) -> None:
        snap = run_snapshot()
        by_label(snap)["v1"]["experimentTitle"] = "=HYPERLINK(\"x\")"
        html = build_studio.build([snap])
        act = ExportTests.CAPTURE + click("table", "Download") + " setTimeout(function () { " + click("table", "CSV of the data") + " }, 200);"
        csv = probed(html, ds(html), "return window.__saved || '';", act=act)
        self.assertIn("'=HYPERLINK", csv)


class FinalRoundTests(unittest.TestCase):
    @unittest.skipUnless(CHROME, "no Chrome or Chromium")
    def test_every_csv_says_which_rows_failed_the_users_check(self) -> None:
        html = build_studio.build([run_snapshot()], failed=["1:1:2"])
        act = ExportTests.CAPTURE + click("time", "Download") + " setTimeout(function () { " + click("time", "CSV of the plotted data") + " }, 200);"
        csv = probed(html, ds(html), "return window.__saved || '';", act=act)
        self.assertIn("failed_correctness_check", csv.split("\n")[0])
        self.assertTrue(any(line.startswith("v2,") and line.endswith(",true") for line in csv.split("\n")), csv)


@unittest.skipUnless(CHROME, "no Chrome")
class EveryCsvTests(unittest.TestCase):
    """Every card's Download > CSV gives a file: a column built from a field that was gone threw a TypeError, with no file and no toast."""

    def test_every_cards_csv_downloads(self) -> None:
        html = build_studio.build([two_targets()])
        def press(card, sel):
            return "var c = document.querySelector('[data-card=\"" + card + "\"]'); var b = c && [].filter.call(c.querySelectorAll('button'), " + sel + ")[0]; if (b) b.click(); else window.__errs.push('no button in ' + '" + card + "');"
        capture = ("window.__errs = []; window.addEventListener('error', function (e) { window.__errs.push(e.message); });"
                   "URL.createObjectURL = function (b) { b.text().then(function (t) { window.__last = t; }); return 'about:blank'; };"
                   "HTMLAnchorElement.prototype.click = function () {};")
        for view, card in ((None, "ranked"), (None, "time"), (None, "table"), ("% change", "tradeoff"), ("Values", "tradeoff")):
            with self.subTest(card=card, view=view):
                pick = press(card, "function (b) { return b.textContent.trim() === " + json.dumps(view) + "; }") if view else ""
                act = (capture + pick + " setTimeout(function () { " + press(card, "function (b) { return b.textContent.trim() === 'Download'; }")
                       + " setTimeout(function () { " + press(card, "function (b) { return b.getAttribute('data-dl') === 'csv'; }") + " }, 200); }, 300);")
                got = probed(html, embedded(html)["datasets"][0]["id"], "return { errs: window.__errs, csv: window.__last || '' };", act=act, wait=1500, more=True)
                self.assertEqual(got["errs"], [], card)
                self.assertGreater(len(got["csv"].strip().splitlines()), 1, card)


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class ProjectTests(unittest.TestCase):
    def test_a_run_left_out_is_named_on_the_page(self) -> None:
        project = project_snapshot(2)
        failed = run_snapshot()
        failed["run"].update(id="dead-run-9", status="failed")
        failed.update(versions=[], bestLines=None)
        project["runs"].insert(0, failed)
        project["skipped"] = [{"id": "gone-run-1", "status": "cancelled", "reason": "no comparison"}]
        html = build_studio.build([project])
        text = probed(html, ds(html), "return document.querySelector('.page-notes').textContent;")
        self.assertIn("Not shown: run gone-run (cancelled, no comparison); run dead-run (failed, no measured version).", text)


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class OneCardPageAndHeadlineTests(unittest.TestCase):
    def test_long_group_names_wrap_in_full_never_hidden(self) -> None:
        snap = run_snapshot()
        names = ["gpu-runner-a100-eu-west-0%d" % i for i in range(1, 9)]
        snap["baseline"]["metrics"][KEY]["runs"] = [{"value": 10.0 + i / 10, "runner": n} for i, n in enumerate(names)]
        html = build_studio.build([snap], only="box")
        problems = check_report.studio_render_checks(html, CHROME)
        self.assertEqual(problems, [])
        got = probed(html, ds(html), "return [].map.call(document.querySelectorAll('[data-card=box] svg text'), function (t) { return t.textContent; }).join('|');")
        self.assertNotIn("…", got, "names are wrapped in full, never cut")
        hidden = html.replace("function wrapName(s, slot) {", "function wrapName(s, slot) { return [String(s)];", 1)
        self.assertNotEqual(hidden, html)
        self.assertTrue(any(p.startswith("NAME HIDDEN: ") for p in check_report.studio_render_checks(hidden, CHROME)))


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class FallbackFontTests(unittest.TestCase):
    def test_no_label_overlaps_in_a_fallback_font(self) -> None:
        # A viewer who cannot reach Google Fonts sees the system's sans: DejaVu Sans is wider than Archivo and
        # Noto Sans taller, so text sized by counting characters ran into its neighbour.
        html = build_studio.build([project_snapshot(3)])
        for family in (None, "DejaVu Sans", "Noto Sans"):
            if family and not installed(family):
                continue  # the system default above still ran
            with self.subTest(family=family or "system default"):
                self.assertEqual(check_report.studio_render_checks(without_web_font(html, family), CHROME), [])


@unittest.skipUnless(CHROME, "no Chrome")
class NoArtemisBestTests(unittest.TestCase):
    """A run with no Best from Artemis (no bestVersionId): the page never calls its own pick Best, and says why."""

    def test_a_page_with_no_best_from_artemis(self) -> None:
        import collect_discovery
        from studio_fixtures import FIXTURE
        payloads = collect_discovery.load_from_dir(str(FIXTURE))
        payloads["run"]["bestVersionId"] = None
        snap = collect_discovery.build_snapshot(payloads, collected_at="2026-01-01T00:00:00Z")
        self.assertIsNone(snap["webUiBest"])
        html = build_studio.build([snap])
        got = probed(html, embedded(html)["datasets"][0]["id"], """return { top: (document.querySelector('.lede-after') || document.body).textContent,
          best: document.querySelector('[data-card="best"]').textContent, info: (document.querySelector('[data-card="best"] .info') || { getAttribute: function () { return ''; } }).getAttribute('aria-label') };""")
        self.assertIn("Artemis names no Best for this run", got["top"])
        self.assertIn("leads with the Top on", got["top"])
        self.assertNotIn("(Best)", got["best"])
        self.assertIn("(Top on ", got["best"])
        self.assertNotIn("computed here", got["top"] + got["best"], "no label: the ⓘ says where the pick comes from")
        self.assertIn("picked on this page", got["info"])


@unittest.skipUnless(CHROME, "no Chrome")
class StressShapeTests(unittest.TestCase):
    """Runs at scale: 40 versions in one trade-off cloud, and metric names long enough to push a phone sideways."""

    LONG = {k: k + "_with_a_very_long_descriptive_suffix_that_keeps_going" for k in ("latency_ms", "compile_runtime")}

    def test_forty_versions_pass_every_check_with_each_label_by_its_own_point(self) -> None:
        self.assertEqual(check_report.studio_render_checks(build_studio.build([many_versions(40)]), CHROME), [])

    def test_long_metric_names_fit_a_phone(self) -> None:
        html = build_studio.build([many_versions(8, self.LONG)])
        self.assertEqual(check_report.studio_render_checks(html, CHROME), [])
        wider = probed(html, ds(html), "return document.documentElement.scrollWidth - document.documentElement.clientWidth;", phone=True)
        self.assertLessEqual(wider, 1, "the page scrolls sideways on a phone")



if __name__ == "__main__":
    unittest.main()
