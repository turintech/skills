#!/usr/bin/env python3
"""The checker's --studio mode on built chart studio pages: its static checks, its render checks, and the
problems each one must catch (one test per rule, each failing when the rule is taken out)."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import build_studio  # noqa: E402
import check_report  # noqa: E402
from studio_fixtures import (  # noqa: E402
    DASHED, edited, with_fetch_words, CHROME, WHEN_DRAWN, bench_snapshot, dump, embedded, late, noted_snapshot, project_snapshot, run_snapshot, with_data,
)


class StaticCheckTests(unittest.TestCase):
    def test_built_page_passes(self) -> None:
        self.assertEqual(check_report.studio_static_checks(build_studio.build([run_snapshot()])), [])

    def test_unbuilt_template_fails(self) -> None:
        template = build_studio.TEMPLATE.read_text(encoding="utf-8")
        self.assertTrue(any(p.startswith("NOT BUILT") for p in check_report.studio_static_checks(template)))

    def test_a_data_fetch_fails_but_the_font_fetch_passes(self) -> None:
        html = build_studio.build([run_snapshot()])
        self.assertIn('fetch("https://fonts.googleapis.com/', html)
        bad = html.replace("var fontFor = {};", 'var fontFor = {}; fetch("https://example.com/snap.json");')
        self.assertTrue(any(p.startswith("LIVE FETCH") for p in check_report.studio_static_checks(bad)))
        bad = html.replace("var fontFor = {};", "var fontFor = {}; fetch(url);")
        self.assertTrue(any(p.startswith("LIVE FETCH") for p in check_report.studio_static_checks(bad)))

    def test_a_spaced_fetch_fails(self) -> None:
        html = build_studio.build([run_snapshot()]).replace("var fontFor = {};", 'var fontFor = {}; fetch ("https://example.com/x");', 1)
        self.assertTrue(any(p.startswith("LIVE FETCH") for p in check_report.studio_static_checks(html)))

    def test_no_datasets_is_no_data(self) -> None:
        html = with_data(build_studio.build([run_snapshot()]), lambda d: d.update(datasets=[]))
        self.assertIn("NO DATA: the page holds no snapshot to draw", check_report.studio_static_checks(html))

    def test_an_xhr_fails(self) -> None:
        html = build_studio.build([run_snapshot()]).replace("var fontFor = {};", "var fontFor = {}; new XMLHttpRequest();", 1)
        self.assertTrue(any(p.startswith("LIVE FETCH") for p in check_report.studio_static_checks(html)))

    def test_unreadable_data_says_why(self) -> None:
        html = build_studio.build([run_snapshot()])
        broken = html.replace('id="studio-data">{', 'id="studio-data">{,', 1)
        self.assertTrue(any(p.startswith("NO DATA: studio-data does not parse") for p in check_report.studio_static_checks(broken)))
        no_id = re.sub(r'"id":"r-[^"]*"', '"id":""', html, count=1)
        self.assertIn("NO DATA: dataset 1 in studio-data has no id", check_report.studio_static_checks(no_id))

    def test_a_dash_fails(self) -> None:
        html = build_studio.build([run_snapshot()]).replace(">Reset<", ">Reset \u2014 now<")
        self.assertTrue(any(p.startswith("DASH") for p in check_report.studio_static_checks(html)))

    def test_every_dataset_and_session_is_a_view(self) -> None:
        html = build_studio.build([run_snapshot(), project_snapshot(2)])
        self.assertEqual([s for _, s in check_report.studio_views(html)], [0, 0, 1])

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_the_checkers_own_probe_parses(self) -> None:
        # A syntax slip in the probe makes every page fail as "did not finish rendering", with no cause.
        script = re.search(r"<script>(.*)</script>", check_report.studio_probe(), re.S).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.js"
            path.write_text(script, encoding="utf-8")
            subprocess.run(["node", "--check", str(path)], check=True, capture_output=True)

    def test_the_static_checks_on_a_built_page(self) -> None:
        rows = (  # (case, snapshot, page title, text the page carries, html edit, problem the checker says or None)
            ("a dashed version title", edited(run_snapshot, ("versions", 0, "experimentTitle"), DASHED), None, "Cache keys, skip rehash for 3 to 5 joins", None, None),
            ("a dashed page title", run_snapshot(), "NeMo – speech", "<title>NeMo, speech</title>", None, None),
            ("text about fetch in the data", with_fetch_words(), None, "", None, None),
            ("a dash put back into the data", edited(run_snapshot, ("versions", 0, "experimentTitle"), DASHED), None, "",
             ("Cache keys, skip", "Cache keys — skip"), "DASH IN DATA"),
            ("a NaN put into the data", run_snapshot(), None, "", ('"mean":', '"nan":NaN,"mean":'), "NO DATA: studio-data does not parse: NaN is not JSON"),
        )
        for case, snap, title, text, html_edit, problem in rows:
            with self.subTest(case):
                before = json.dumps(snap, sort_keys=True)
                html = build_studio.build([snap], **({"title": title} if title else {}))
                self.assertEqual(json.dumps(snap, sort_keys=True), before, "the caller's snapshot is untouched")
                self.assertIn(text, html)
                problems = check_report.studio_static_checks(html.replace(*html_edit, 1) if html_edit else html)
                if problem is None:
                    self.assertEqual(problems, [])
                else:
                    self.assertTrue(any(problem in p for p in problems), problems)


class ShotsTests(unittest.TestCase):
    """check_report.py --studio --shots DIR: the desktop and phone pictures for the look before hand-over."""

    @unittest.skipUnless(CHROME, "no Chrome or Chromium")
    def test_shots_write_a_desktop_and_a_phone_picture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            got, problems = check_report.screenshots(build_studio.build([run_snapshot()]), CHROME, Path(tmp) / "shots")
            self.assertEqual(problems, [])
            self.assertEqual(sorted(p.name for p in got), ["studio-desktop.png", "studio-phone.png"])
            for png in got:
                self.assertEqual(png.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
                self.assertGreater(png.stat().st_size, 20000, f"{png.name} looks blank")


    @staticmethod
    def fake_chrome(tmp: str, script: str) -> str:
        """A stand-in for Chrome: a shell script, so these run with no browser."""
        fake = Path(tmp) / "chrome"
        fake.write_text("#!/bin/sh\n" + script, encoding="utf-8")
        fake.chmod(0o755)
        return str(fake)

    def test_a_shot_chrome_did_not_write_fails_and_an_old_one_is_not_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "shots"
            out.mkdir()
            (out / "studio-desktop.png").write_bytes(b"old picture")  # left by an earlier run
            got, problems = check_report.screenshots(build_studio.build([run_snapshot()]), self.fake_chrome(tmp, "exit 3\n"), out)
            self.assertEqual(got, [])
            self.assertEqual(problems, ["SHOT: studio-desktop.png not written (Chrome exit 3)", "SHOT: studio-phone.png not written (Chrome exit 3)"])
            self.assertFalse((out / "studio-desktop.png").exists())

    def test_a_shot_that_times_out_is_a_fail_line_not_a_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(check_report, "run_chrome", side_effect=subprocess.TimeoutExpired("chrome", 120)):
            got, problems = check_report.screenshots(build_studio.build([run_snapshot()]), "chrome", Path(tmp) / "shots")
        self.assertEqual(got, [])
        self.assertEqual(problems[0], "SHOT: studio-desktop.png not written (Chrome timed out after 120 s)")

    def test_a_timeout_kills_chromes_helpers_too(self) -> None:
        # Chrome leaves renderers behind when only the browser is killed; the whole group goes.
        with tempfile.TemporaryDirectory() as tmp:
            pidfile = Path(tmp) / "child.pid"
            fake = self.fake_chrome(tmp, f"sleep 60 >/dev/null 2>&1 & echo $! > {pidfile}\nwait\n")
            with self.assertRaises(subprocess.TimeoutExpired):
                check_report.run_chrome([fake], {}, 1)
            child = int(pidfile.read_text().strip())

            def running() -> bool:  # a killed helper may linger as a zombie until it is reaped: that is gone too
                try:
                    return Path(f"/proc/{child}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
                except (OSError, IndexError):
                    return subprocess.run(["kill", "-0", str(child)], capture_output=True).returncode == 0
            deadline = time.monotonic() + 2
            while running() and time.monotonic() < deadline:
                time.sleep(0.05)
            alive = running()
            if alive:
                subprocess.run(["kill", "-9", str(child)], capture_output=True)  # this test's own helper, never anything else
            self.assertFalse(alive, "the helper outlived the timeout")

    def test_a_timeout_with_a_drawn_error_still_says_how_far_the_walk_got(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dom = '<p class="err">This chart failed to draw: x</p><pre id="__ar_walk" style="display:none">step 7 of 40: Ranked</pre>'
            got = check_report.probe_page("<p>page</p>", self.fake_chrome(tmp, f"echo '{dom}'\n"), 1000, "in headless Chrome")
        self.assertEqual(len(got), 1)
        self.assertIn("the page says 'This chart failed to draw: x', walk at step 7 of 40: Ranked", got[0])

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_the_socket_trap_logs_and_keeps_the_arguments_and_constants(self) -> None:
        trap = check_report.NETWORK_TRAP.replace("<script>", "").replace("</script>", "")
        js = ("var window = {__AR_ERRORS: []}; var navigator = {}; function XMLHttpRequest() {} XMLHttpRequest.prototype.open = function () {};"
              "function WebSocket(u, p) { this.u = u; this.p = p; } WebSocket.OPEN = 1; window.WebSocket = WebSocket; window.EventSource = null;"
              + trap + "; var s = new window.WebSocket('wss://x.test/a', ['v1']);"
              "console.log(JSON.stringify([s.u, s.p, window.WebSocket.OPEN, s instanceof WebSocket, window.__AR_ERRORS]));")
        got = json.loads(subprocess.run([shutil.which("node"), "-e", js], capture_output=True, text=True, timeout=60, check=True).stdout)
        self.assertEqual(got, ["wss://x.test/a", ["v1"], 1, True, ["LIVE FETCH: WebSocket wss://x.test/a"]])

    def test_help_prints_every_studio_check_and_the_shots_flag(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(check_report.main(["--help"]), 0)
        for name in ("LABEL NEARER ANOTHER POINT", "WRONG BETTER CORNER", "BROKEN VALUE", "LIVE FETCH", "MISSING CARD", "--shots DIR"):
            self.assertIn(name, out.getvalue())

@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class RenderTests(unittest.TestCase):
    def test_every_view_renders_clean_with_no_label_overlapping_or_cut(self) -> None:
        # The checker measures every label in every chart, view and control state, at 1000px and 390px.
        html = build_studio.build([run_snapshot(), project_snapshot(3)], failed=["2:2:1"])
        self.assertEqual(check_report.studio_render_checks(html, CHROME), [])

    def test_a_page_that_never_says_how_best_was_chosen_fails(self) -> None:
        html = build_studio.build([run_snapshot()])
        self.assertIn('"Best = highest Composite score across all metrics."', html)
        problems = check_report.studio_render_checks(html.replace('"Best = highest Composite score across all metrics."', '""'), CHROME)
        self.assertTrue(any(p.startswith("MISSING BEST RULE") for p in problems), problems)

    def test_many_sessions_fit_a_phone(self) -> None:
        html = build_studio.build([project_snapshot(6)])
        self.assertEqual(check_report.studio_render_checks(html, CHROME), [])
        # Buttons for every session are wider than a phone; the checker sees it at 390px.
        wide = html.replace("ds.sessions.length > 4 ?", "ds.sessions.length > 40 ?").replace("String(i + 1), false,", "\"Discovery session \" + (i + 1), false,")
        self.assertNotEqual(wide, html)
        problems = check_report.studio_render_checks(wide, CHROME)
        self.assertTrue(any("WIDER THAN THE WINDOW" in p and "390px" in p for p in problems), problems)

    def test_a_view_behind_a_control_is_drawn_too(self) -> None:
        a = 'useCard(props.scope, "time", { mode: "mean" }), c = cs[0], hd = c.hidden || {};'
        html = build_studio.build([run_snapshot()])
        self.assertEqual(html.count(a), 1)
        problems = check_report.studio_render_checks(html.replace(a, a + ' if (c.mode === "fit") throw new Error("score view broke");'), CHROME)
        self.assertTrue(any(p.startswith("SCRIPT ERROR: score view broke (after ") for p in problems), problems)
        # The page opens dark, so the checker's walk switches to Light: a fault only that theme shows is caught there.
        light = html.replace("function App() {", 'function App() { if (document.documentElement.getAttribute("data-theme") === "light") throw new Error("light broke");', 1)
        self.assertNotEqual(light, html)
        lit = check_report.studio_render_checks(light, CHROME)
        self.assertTrue(any(p.startswith("SCRIPT ERROR: light broke (after Theme > Light)") for p in lit), lit)

    def test_a_walk_over_the_cap_says_so(self) -> None:
        with mock.patch.object(check_report, "STUDIO_PROBE", check_report.STUDIO_PROBE.replace("MAX = 1000", "MAX = 2")):
            problems = check_report.studio_render_checks(build_studio.build([run_snapshot()]), CHROME)
        self.assertTrue(any(p.startswith("WALK CUT SHORT: ") and "only the first 2 were drawn" in p for p in problems), problems)

    def test_a_phone_sees_the_whole_table_or_a_cue(self) -> None:
        snap = run_snapshot()
        snap["versions"][0]["experimentTitle"] = "Use bucket_time_keys_before_probing_hash_join_partitions in query_planner.optimize"
        html = build_studio.build([snap])
        self.assertEqual(check_report.studio_render_checks(html, CHROME), [])
        css = "table.sum .wide { display: none; }"
        self.assertEqual(html.count(css), 1)
        phone = "table.sum { min-width: 0; font-size: 13px; table-layout: auto; } table.sum col { width: auto !important; }"  # the narrow-table rule (below 1,000px) since the table's columns got fixed widths
        hidden = html.replace(css, "", 1).replace(phone, "", 1)
        self.assertNotEqual(hidden.count(phone), html.count(phone), "the fault must land, or the test checks nothing")
        problems = check_report.studio_render_checks(hidden, CHROME)
        self.assertTrue(any(p.startswith("HIDDEN BEHIND A SIDEWAYS SCROLL, NO CUE: Every version on") and "390px" in p for p in problems), problems)

    def test_every_change_axis_shows_zero(self) -> None:
        # One version far worse than the rest: the axis runs further left than right, and 0 must still be labelled.
        snap = run_snapshot()
        key = next(m["key"] for m in snap["metrics"] if m["kind"] == "target")
        for r in snap["rankings"][key][-1:]:
            r["pctBetter"] = -440.0
        html = build_studio.build([snap])
        probe = '<script>' + WHEN_DRAWN + 'whenDrawn(function () { var out = [].map.call(document.querySelectorAll(".card"), function (c) { var h = c.querySelector("h2"), xs = [].map.call(c.querySelectorAll("svg text"), function (t) { return t.textContent; }); return (h ? h.textContent : "") + "=" + xs.join("|"); }); var d = document.createElement("pre"); d.id = "ax"; d.textContent = JSON.stringify(out); document.body.appendChild(d); }, 2500);</script>'
        found = re.search(r'<pre id="ax">(.*?)</pre>', dump(html, embedded(html)["datasets"][0]["id"], 0, probe))
        cards = json.loads(found.group(1).replace("&quot;", '"'))
        ranked = [c for c in cards if c.startswith("Which versions moved")]
        self.assertTrue(ranked and "|0%|" in "|" + ranked[0].split("=", 1)[1] + "|", cards)

    def test_without_the_layout_pass_labels_overlap_and_the_checker_says_where(self) -> None:
        html = build_studio.build([run_snapshot(), project_snapshot(3)])
        raw = html.replace("function scheduleDeclutter() { clearTimeout(declutterT); declutterT = setTimeout(declutter, 30); }", "function scheduleDeclutter() {}")
        self.assertNotEqual(raw, html)
        # A label run past the version chart's right edge, as a long leader label would be on a phone with nothing to move it.
        past = late("var s = document.querySelector('[data-card=time] svg.recharts-surface'), t = document.createElementNS('http://www.w3.org/2000/svg', 'text');"
                    " t.setAttribute('x', s.getBoundingClientRect().width - 20); t.setAttribute('y', 60); t.setAttribute('font-size', 13); t.textContent = 'Top v2: a label past the edge'; s.appendChild(t);")
        problems = check_report.studio_render_checks(raw + past, CHROME)
        self.assertTrue(any(p.startswith('LABEL CUT OFF: "Top v2: a label past the edge"') and "390px" in p for p in problems), problems)
        self.assertTrue(any(p.startswith("LABELS OVERLAP:") for p in problems), problems)

    def test_a_request_of_any_kind_fails_at_run_time(self) -> None:
        html = build_studio.build([run_snapshot()])
        calls = {
            "LIVE FETCH: fetch https://example.com/x.json": 'window["fe" + "tch"]("https://example.com/x.json").catch(function () {});',
            "LIVE FETCH: WebSocket wss://example.com": 'try { new WebSocket("wss://example.com"); } catch (e) {}',
            "LIVE FETCH: sendBeacon https://example.com/b": 'navigator.sendBeacon("https://example.com/b", "x");',
            "LIVE FETCH: EventSource https://example.com/e": 'try { new EventSource("https://example.com/e"); } catch (e) {}',
            "LIVE FETCH: loaded https://example.com/pixel.gif": 'new Image().src = "https://example.com/pixel.gif";',
        }
        # One page makes every request; the checker must name each.
        page = html.replace("var fontFor = {};", "var fontFor = {}; " + " ".join(calls.values()), 1)
        problems = check_report.render_checks(page, CHROME, "", check_report.studio_probe(), check_report.STUDIO_BUDGET)
        for expected in calls:
            with self.subTest(expected=expected):
                self.assertTrue(any(p.startswith(expected) for p in problems), problems)

    def test_only_the_pinned_libraries_load(self) -> None:
        html = build_studio.build([run_snapshot()])
        for url in check_report.STUDIO_SCRIPTS:
            self.assertIn(f'<script src="{url}"', html)
        other = html.replace("var fontFor = {};", 'var fontFor = {}; var s = document.createElement("script"); s.src = "https://unpkg.com/htm@3.1.0/dist/htm.umd.js"; document.head.appendChild(s);', 1)
        problems = check_report.studio_render_checks(other, CHROME)
        self.assertTrue(any(p.startswith("LIVE FETCH: loaded https://unpkg.com/htm@3.1.0") for p in problems), problems)

    def test_a_drawing_error_says_why_instead_of_a_blank_page(self) -> None:
        html = build_studio.build([run_snapshot()]).replace('"perMetricWinners":', '"perMetricWinnersGone":', 1)
        problems = check_report.studio_render_checks(html, CHROME)
        self.assertTrue(any(p.startswith("SCRIPT ERROR") for p in problems), problems)
        self.assertIn('<div class="err">The studio failed to draw this snapshot', dump(html, embedded(html)["datasets"][0]["id"]))

    def test_unreadable_data_shows_the_parse_error(self) -> None:
        html = build_studio.build([run_snapshot()]).replace('id="studio-data">{', 'id="studio-data">{,', 1)
        self.assertRegex(dump(html, "x"), r"This snapshot did not load: [^<.]+")

    def test_every_session_is_opened_not_just_the_first(self) -> None:
        html = with_data(build_studio.build([project_snapshot(2)]), lambda d: d["datasets"][0]["sessions"][1].pop("perMetricWinners"))
        problems = check_report.studio_render_checks(html, CHROME)
        self.assertTrue(any("SCRIPT ERROR" in p and "[p-proj-1, session 2]" in p for p in problems), problems)
        self.assertFalse([p for p in problems if "session 1" in p], problems)

    def test_the_probe_catches_a_blank_title_hidden_charts_and_missing_libraries(self) -> None:
        html = build_studio.build([run_snapshot()])
        probe = check_report.studio_probe()
        blank = check_report.render_checks(html + late('document.querySelector(".headline").textContent = "";'), CHROME, "", probe, check_report.STUDIO_BUDGET)
        self.assertIn("EMPTY HEADLINE", blank)
        self.assertNotIn("EMPTY TITLE", blank, "the run title is still there")
        untitled = check_report.render_checks(html + late('document.querySelector("h1").textContent = "";'), CHROME, "", probe, check_report.STUDIO_BUDGET)
        self.assertIn("EMPTY TITLE", untitled)
        hidden = check_report.render_checks(html + late('[].forEach.call(document.querySelectorAll(".recharts-surface, table.sum, .plot .sparse, .plot .missing"), function (s) { s.remove(); });'), CHROME, "", probe, check_report.STUDIO_BUDGET)
        self.assertIn("NO CHART RENDERED", hidden)
        no_lib = re.sub(r'<script src="[^"]*Recharts\.min\.js"[^>]*></script>', "", html)
        self.assertNotEqual(no_lib, html)
        self.assertTrue(any(p.startswith("RENDER: the chart libraries did not load") for p in check_report.render_checks(no_lib, CHROME, "", probe, check_report.STUDIO_BUDGET)))

    def test_a_view_left_hidden_fails(self) -> None:
        # One view at a time: the checker must say when a view stayed hidden. showAll is rail state since the rail walk.
        built = build_studio.build([project_snapshot(2)])
        html = built.replace("sa = useState(!!(START && START.more))", "sa = useState(false)", 1)
        self.assertNotEqual(html, built, "the edit must land, or the test checks nothing")
        problems = check_report.studio_render_checks(html, CHROME)
        self.assertTrue(any(p.startswith("HIDDEN VIEW, NOT CHECKED: ") for p in problems), problems)

    def test_main_runs_the_studio_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "studio.html"
            page.write_text(build_studio.build([copy.deepcopy(run_snapshot())]), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as said:
                self.assertEqual(check_report.main(["--studio", str(page)]), 0)
            self.assertEqual(said.getvalue().strip(), "OK")


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class CheckerRuleTests(unittest.TestCase):
    """Each check, proved on a page broken the one way it guards against. A row: the snapshots, the change to the built page
    (old, new) or a script run once it has drawn, whether the full studio pass (desktop, phone, every control) runs or one
    probe pass, and the line the checker must print. A change that does not land fails the row, so no row checks nothing."""

    CHECK = "latency_ms is set as higher-is-better on this project; check Settings > Metrics."
    NEAR = ('var svg = document.querySelector("[data-card=tradeoff] svg.recharts-surface, [data-card=pareto] svg.recharts-surface"), b = svg.getBoundingClientRect();'
            ' var t = [].filter.call(svg.querySelectorAll("text"), function (x) { return /^v\\d/.test(x.textContent) && !x.closest(".recharts-cartesian-axis-tick-labels"); })[0];'
            ' var o = [].filter.call(svg.querySelectorAll("g[data-v]"), function (g) { return g.dataset.v !== t.textContent.split(" ")[0]; })[0].getBoundingClientRect();'
            ' t.setAttribute("x", o.left - b.left + o.width / 2); t.setAttribute("y", o.top - b.top + o.height / 2 + 4);')

    def rows(self):
        warned = run_snapshot()
        warned["bestLines"]["checks"] = warned["directionChecks"] = [self.CHECK]
        skipped = project_snapshot(2)
        skipped["skipped"] = [{"id": "gone-run-1", "status": "cancelled", "reason": "no comparison"}]
        skipped["runs"][0]["nonFinite"] = ["v2 latency_ms improvementPct"]
        run, two = [run_snapshot()], [run_snapshot(), project_snapshot(2)]
        squeeze = "if (r.width > lim.right - lim.left && leaf(x)) {"
        return [  # (snapshots, build options, (old, new) or a late script, full studio pass, the line, clean before the change)
            (run, {}, ("var fontFor = {};", 'var fontFor = {}; Promise.reject(new Error("lost save"));'), False, "UNHANDLED REJECTION: lost save", False),
            (run, {}, 'document.querySelector("[data-card=ranked] .plot").innerHTML = "";', False, "EMPTY CARD: Which versions moved", False),
            (run, {}, '[].forEach.call(document.querySelectorAll("[data-card=ranked] .recharts-label-list text"), function (t) { t.style.visibility = "hidden"; });', False, "LABEL HIDDEN: ", False),
            (run, {}, 'document.querySelector("[data-card=ranked] .recharts-yAxis-tick-labels text").style.visibility = "hidden";', False, "NAME HIDDEN: ", False),
            (run, {}, (squeeze, "if (x.closest('.recharts-label-list')) lim = { left: lim.left, top: lim.top, bottom: lim.bottom, right: lim.left + 30 }; " + squeeze), False, "LABEL SHORTENED: ", False),
            (run, {}, self.NEAR, True, "LABEL NEARER ANOTHER POINT: ", False),
            (run, {}, 'var d = document.createElement("details"); d.innerHTML = "<summary>and 1 more</summary><p>v9 on db\u2013size</p>"; document.querySelector("[data-card=best]").appendChild(d);', False, "DASH ON PAGE: ", False),
            ([project_snapshot(2)], {}, ("function SessionsCard(props) {", "function SessionsCard(props) { return null;"), True, "NO SESSIONS CARD", False),
            ([noted_snapshot()], {}, ('return /^(\\S+) is best on /.exec(D.best.notes[k])[1] + " on " + mlabel(D.byKey[k]);',
                                      'return "v1 on " + mlabel(D.byKey[k]) + " (not " + /^(\\S+) is best on /.exec(D.best.notes[k])[1] + ")";'), False, "MISSING BEST NOTE", True),
            ([noted_snapshot()], {}, "window.STUDIO_LABELS = { compile_runtime: 1, latency_ms: 1 };", False, "PROBE ERROR: ", False),
            (run, {}, 'document.addEventListener("click", function () { [].forEach.call(document.querySelectorAll("[data-card=time] .seg"), function (s) { s.className = "gone"; }); }, true);', True, "WALK: the control for ", False),
            (run, {}, ('"bestLines":', '"bestLinesGone":'), False, "NO BEST LINES: the snapshot has no bestLines key, so the Best checks did not run", False),
            (two, {}, ("var d = START ? START.dataset :", "var d = START ? FIRST :"), True, "WRONG VIEW: asked p-proj-1 s2", False),
            (two, {}, ("window.STUDIO_VIEW_DRAWN = { dataset: dataset, session: si };", ""), True, "WRONG VIEW: the page did not report", False),
            (run, {}, 'document.addEventListener("click", function (e) { if (e.target.textContent === "Overall score") setTimeout(function () { document.querySelector("[data-card=time] .plot").innerHTML = ""; }, 50); }, true);', True, "EMPTY CARD: How did the search go", False),
            (run, {}, ("function App() {", 'function App() { throw new Error("start broke");'), False, "RENDER: The studio failed to draw this snapshot: start broke", False),
            (run, {}, 'document.addEventListener("click", function (e) { if (e.target.textContent === "Mean") new Image().src = "https://example.com/mean.gif"; }, true);', True, "LIVE FETCH: loaded https://example.com/mean.gif (after ", False),
            (run, {}, ("function RankedCard(props) {", "function RankedCard(props) { return null;"), True, "MISSING CARD: ranked", False),
            (run, {}, ('nFail ? nFail + " failed to run"', 'nFail ? nFail.n + " failed to run"'), False, "BROKEN VALUE: ", False),
            (run, {}, 'document.querySelector(".headline").textContent += ", undefined";', False, "BROKEN VALUE: ", False),
            (run, {"failed": ["1:1:2"]}, (": RUN_FAILED[dataset] || null;", ": null;"), True, "MISSING CORRECTNESS MARK: v2", True),
            ([skipped], {}, ('<div class="page-notes">${leftOut}${nonFinite}', '<div class="page-notes">'), True, "MISSING LEFT-OUT RUN: run gone-run", True),
            ([skipped], {}, ('<div class="page-notes">${leftOut}${nonFinite}', '<div class="page-notes">'), True, "MISSING NON-FINITE NOTE: v2 latency_ms improvementPct", False),
            (run, {}, 'document.body.style.minWidth = "700px";', True, "PAGE WIDER THAN THE WINDOW", False),
            ([warned], {}, ('${checks.map(function (c, i) { return html`<p key=${"dc" + i} class="warn">${c}</p>`; })}', ""), True, "MISSING DIRECTION CHECK", True),
        ]

    @staticmethod
    def problems(html: str, full: bool) -> list[str]:
        return check_report.studio_render_checks(html, CHROME) if full else check_report.render_checks(html, CHROME, "", check_report.studio_probe(), check_report.STUDIO_BUDGET)

    def test_each_check_catches_the_page_it_guards_against(self) -> None:
        for snaps, options, change, full, line, clean in self.rows():
            with self.subTest(line=line):
                html = build_studio.build(snaps, **options)
                if clean:
                    self.assertFalse([p for p in self.problems(html, full) if p.startswith(line)])
                broken = html.replace(change[0], change[1], 1) if isinstance(change, tuple) else html + late(change)
                self.assertNotEqual(broken, html, "the change must land")
                problems = self.problems(broken, full)
                self.assertTrue(any(p.startswith(line) for p in problems), problems)

    def test_a_page_that_draws_late_is_checked_once_it_has_drawn(self) -> None:
        # React draws after its scheduler runs, which under load came after the probe's fixed wait; a 3 s late first draw passes.
        html = build_studio.build([run_snapshot()], only="ranked")
        root = 'try { ReactDOM.createRoot(document.getElementById("root")).render(h(Guard, null, h(App))); }'
        late_page = html.replace(root, "setTimeout(function () { " + root + " catch (e) {} }, 3000); if (0) try {}", 1)
        self.assertNotEqual(late_page, html)
        self.assertEqual(check_report.studio_render_checks(late_page, CHROME), [])


class NoChromeTests(unittest.TestCase):
    def test_a_missing_page_is_refused_cleanly(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(check_report.main(["--studio", "/nonexistent/studio.html"]), 2)
        self.assertIn("No such file", err.getvalue())
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "latin1.html"
            page.write_bytes("<title>caf\u00e9</title>".encode("latin-1"))
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(check_report.main(["--studio", str(page)]), 2)
            self.assertIn("codec can't decode", err.getvalue())

    def test_studio_without_chrome_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "studio.html"
            page.write_text(build_studio.build([run_snapshot()]), encoding="utf-8")
            out = io.StringIO()
            with mock.patch.object(check_report, "find_chrome", return_value=None), contextlib.redirect_stdout(out):
                self.assertEqual(check_report.main(["--studio", str(page)]), 1)
            self.assertIn("NOT RENDERED", out.getvalue())
            self.assertNotIn("\nOK", "\n" + out.getvalue())

    def test_chrome_keeps_its_temp_files_in_the_runs_own_folder(self) -> None:
        # Each headless launch copies its built-in extensions into TMPDIR; in /tmp they pile up by the gigabyte.
        seen = {}
        def fake(cmd, env, timeout, text=False):
            seen.update(env=env or {}, profile=next(a for a in cmd if a.startswith("--user-data-dir=")))
            return subprocess.CompletedProcess(cmd, 0, stdout='<pre id="__ar_probe">OK</pre>', stderr="")
        with mock.patch.object(check_report, "run_chrome", side_effect=fake):
            check_report.render_checks("<title>t</title>", "chrome")
        self.assertTrue(seen["env"].get("TMPDIR"))
        self.assertEqual(str(Path(seen["profile"].split("=", 1)[1]).parent), seen["env"]["TMPDIR"])

    def test_a_chrome_timeout_or_crash_is_a_render_line(self) -> None:
        with mock.patch.object(check_report, "run_chrome", side_effect=subprocess.TimeoutExpired("chrome", 120)):
            self.assertEqual(check_report.render_checks("<title>t</title>", "chrome"), ["RENDER: the page timed out after 300 s in headless Chrome"])
        crashed = subprocess.CompletedProcess([], 1, stdout="", stderr="boom")
        with mock.patch.object(check_report, "run_chrome", return_value=crashed):
            self.assertIn("Chrome exit 1: boom", check_report.render_checks("<title>t</title>", "chrome")[0])
        # A page whose script merely holds an error text (the studio's "did not load" line) and never lets the probe finish
        # ran out of time; it is not that error. Only a message the page drew counts.
        script_only = '<div id="root"></div><script>if (x) root.innerHTML = \'<div class="err">The chart libraries did not load</div>\';</script>'
        for stderr, want in (("", "it timed out before the probe finished"),
                             ("FATAL process_singleton_posix.cc Socket path too long", "it timed out before the probe finished (Chrome said: FATAL process_singleton_posix.cc Socket path too long)")):
            with self.subTest(stderr=stderr), mock.patch.object(check_report, "run_chrome", return_value=subprocess.CompletedProcess([], 0, stdout=script_only, stderr=stderr)):
                self.assertEqual(check_report.render_checks("<title>t</title>", "chrome"), ["RENDER: the page did not finish rendering in headless Chrome: " + want])
        walked = subprocess.CompletedProcess([], 0, stdout='<pre id="__ar_walk" style="display: none;">step 412 of 980 (Theme &gt; Light)</pre>', stderr="")
        with mock.patch.object(check_report, "run_chrome", return_value=walked):
            self.assertEqual(check_report.render_checks("<title>t</title>", "chrome"), ["RENDER: the page did not finish rendering in headless Chrome: it timed out before the probe finished, walk at step 412 of 980 (Theme > Light)"])
        drawn = subprocess.CompletedProcess([], 0, stdout='<div id="root"><div class="err">The chart libraries did not load</div></div>', stderr="")
        with mock.patch.object(check_report, "run_chrome", return_value=drawn):
            self.assertIn("the page says 'The chart libraries did not load'", check_report.render_checks("<title>t</title>", "chrome")[0])


class ChromeStartTests(unittest.TestCase):
    def test_a_chrome_that_cannot_start_is_a_render_line(self) -> None:
        with mock.patch.object(check_report, "run_chrome", side_effect=OSError("No space left on device")):
            self.assertEqual(check_report.render_checks("<title>t</title>", "chrome"), ["RENDER: could not run Chrome in headless Chrome: No space left on device"])


class ProbeLineTests(unittest.TestCase):
    def test_a_probe_line_is_decoded_once(self) -> None:
        done = subprocess.CompletedProcess([], 0, stdout='<pre id="__ar_probe">LABEL HIDDEN: "a &amp;lt;b&amp;gt;"</pre>', stderr="")
        with mock.patch.object(check_report, "run_chrome", return_value=done):
            self.assertEqual(check_report.render_checks("<title>t</title>", "chrome"), ['LABEL HIDDEN: "a &lt;b&gt;"'])


class ChromeTempTests(unittest.TestCase):
    def test_a_long_tmpdir_still_gives_chrome_a_short_profile_path(self) -> None:
        # Claude Code's TMPDIR is long enough that Chrome's profile socket path passes the Unix limit ("Socket path too long").
        long_dir = "/tmp/" + "x" * 90
        with mock.patch.object(check_report.tempfile, "gettempdir", return_value=long_dir), mock.patch.object(check_report.tempfile, "TemporaryDirectory") as made:
            check_report.chrome_tmp()
        self.assertEqual(made.call_args.kwargs.get("dir"), "/tmp")


@unittest.skipUnless(CHROME, "no Chrome or Chromium")
class RealRunTests(unittest.TestCase):
    """A speech-shaped run, not just the synthetic fixture: tests/fixtures/bench/speech-shaped.json, built by today's
    collector. v1, v4 and v5 of five made; v4 the Web UI's Best and v5 the best on rtfx; unitless targets (rtfx, der_long
    flat); two AI metrics; five readings a side with falcon's quartiles and every reading; long title words."""

    @staticmethod
    def snapshot() -> dict:
        return bench_snapshot()

    def test_a_real_run_passes_every_check(self) -> None:
        # Long experiment-title words once pushed the summary table past a 390px phone.
        self.assertEqual(check_report.studio_render_checks(build_studio.build([self.snapshot()]), CHROME), [])


if __name__ == "__main__":
    unittest.main()
