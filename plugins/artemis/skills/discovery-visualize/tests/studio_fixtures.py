"""Shared helpers for the studio tests: the synthetic snapshots, and drawing a built page in headless Chrome."""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_report  # noqa: E402
import collect_discovery  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "synthetic"
CHROME = check_report.find_chrome()


# One steer, so the leaders-over-time card draws (the page leaves it out of a run that was never steered); unsteered() takes it away.
STEER = {"points": [{"firstVersion": 2, "firstLabel": "v2", "guidance": "Try a cache."}], "source": "chat", "reason": None}


def run_snapshot() -> dict:
    snap = collect_discovery.build_snapshot(collect_discovery.load_from_dir(str(FIXTURE)), collected_at="2026-01-01T00:00:00Z")
    snap["steering"] = json.loads(json.dumps(STEER))
    return snap


def noted_snapshot() -> dict:
    """The run snapshot where v4, not the overall pick v2, is best on compile_runtime, so chart 1 carries a per-metric
    note: v2's compile_runtime verdict is worse, as its -10% change says, where the shared fixture calls it better."""
    payloads = collect_discovery.load_from_dir(str(FIXTURE))
    for v in payloads["comparison"]["versions"]:
        for m in v["metrics"]:
            if v.get("sha") == "sha-2" and m["name"] == "compile_runtime":
                m["verdict"] = "worse"
    snap = collect_discovery.build_snapshot(payloads, collected_at="2026-01-01T00:00:00Z")
    snap["steering"] = json.loads(json.dumps(STEER))
    return snap


def many_versions(n: int, rename: dict | None = None) -> dict:
    """The run at stress scale, built by the collector: v1's measurements copied to n versions with spread-out values and
    changes, so the trade-off is a dense cloud; rename gives metrics other (say, long) names everywhere."""
    payloads = collect_discovery.load_from_dir(str(FIXTURE))
    one = {"versions": payloads["versions"]["docs"][0], "experiments": payloads["experiments"]["docs"][0],
           "metrics": [m for m in payloads["metrics"] if m["observationGroupId"] == "obs-1"],
           "observations": [o for o in payloads["observations"] if o["observationGroupId"] == "obs-1"],
           "comparison": payloads["comparison"]["versions"][1]}
    for k in range(6, n + 1):
        swap = json.loads(json.dumps(one).replace('"obs-1"', f'"obs-{k}"').replace('"exp-1"', f'"exp-{k}"').replace('"sha-1"', f'"sha-{k}"')
                          .replace('"ver-1"', f'"ver-{k}"').replace('"cs-1"', f'"cs-{k}"'))
        swap["versions"]["versionNumber"] = k
        for row in swap["metrics"] + swap["observations"] + swap["comparison"]["metrics"]:
            spin = k * 37 + len(row["metricId"]) * 11  # each metric its own spread, so the versions make a cloud, not a line
            f, d = 1 + (spin % 21 - 10) / 100, (k * 13 + len(row["metricId"]) * 5) % 17 - 8
            for field in ("mean", "min", "max", "value"):
                if isinstance(row.get(field), (int, float)):
                    row[field] = round(row[field] * f, 4)
            if isinstance(row.get("improvementPct"), (int, float)):
                row["improvementPct"] += d
        payloads["versions"]["docs"].append(swap["versions"])
        payloads["experiments"]["docs"].append(swap["experiments"])
        payloads["metrics"] += swap["metrics"]
        payloads["observations"] += swap["observations"]
        payloads["comparison"]["versions"].append(swap["comparison"])
    payloads["run"].update(versionCount=n, numVersions=n, experimentCount=n)
    text = json.dumps(payloads)
    for old, new in (rename or {}).items():
        text = text.replace(f'"{old}"', f'"{new}"')
    return collect_discovery.build_snapshot(json.loads(text), collected_at="2026-01-01T00:00:00Z")


def unsteered(snap: dict) -> dict:
    snap["steering"] = {"points": [], "source": None, "reason": "no steers"}
    return snap


def redrawable(snap: dict) -> dict:
    """A snapshot whose metrics or gate a test changed after collecting: the trade-off list and fronts the collector would write for it now."""
    defs, usable = {m["key"]: m for m in snap["metrics"]}, [v for v in snap["versions"] if not v.get("gateFailed")]
    snap["tradeoffMetrics"] = collect_discovery.drawable_tradeoff(defs, usable)
    snap["fronts"] = collect_discovery.stored_fronts(usable, defs)
    return snap


def project_snapshot(n: int = 2) -> dict:
    runs = []
    for i in range(n):
        snap = run_snapshot()
        snap["run"]["id"] = f"run-{i}"
        runs.append(snap)
    return {"schemaVersion": collect_discovery.SCHEMA_VERSION, "kind": "project", "projectId": "proj-1", "runs": runs, "skipped": []}


def with_intervals(snap: dict) -> dict:
    """The run snapshot with falcon intervals on latency, so the forest draws: the first version clear of 0, the rest crossing it."""
    for i, v in enumerate(snap["versions"]):
        st = v["metrics"].get("latency_ms")
        if st and st.get("vsBaseline"):
            pct = st["vsBaseline"]["improvementPct"]
            st["vsBaseline"].update(verdict="better" if i == 0 else "noise", ciLowPct=pct - (5 if i == 0 else pct + 5), ciHighPct=pct + 5, readings=5)
    return snap


def failed_run() -> dict:
    snap = run_snapshot()
    snap["run"].update(id="dead-run", status="failed")
    snap.update(versions=[], metrics=[], bestLines=None)
    return snap


def dump(html: str, dataset: str, session: int = 0, after: str = "", width: int = 1280, more: bool = True) -> str:
    """The rendered DOM of one view, at a window width, with every rail view shown when asked."""
    start = json.dumps({"dataset": dataset, "session": session, **({"more": True} if more else {})})
    page = html.replace("<!doctype html>\n", f"<!doctype html>\n<script>window.__STUDIO_START={start}</script>", 1) + after
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "view.html"
        path.write_text(page, encoding="utf-8")
        return subprocess.run([CHROME, "--headless=new", "--force-prefers-reduced-motion", "--disable-gpu", "--no-sandbox", f"--user-data-dir={Path(tmp) / 'profile'}",
                               f"--window-size={width},900", "--virtual-time-budget=8000", "--dump-dom", path.as_uri()],
                              env=check_report.chrome_env(tmp), capture_output=True, text=True, timeout=120, check=False).stdout


def with_data(html: str, change) -> str:
    """The built page with its embedded data changed, escaped as build_studio.py escapes it."""
    match = re.search(r'(<script type="application/json" id="studio-data">)(.*?)(</script>)', html, re.S)
    data = json.loads(match.group(2))
    change(data)
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return html[:match.start(2)] + raw + html[match.end(2):]


# Waits until the page says it drew the view it was asked for (STUDIO_VIEW_DRAWN), as check_report's probe does, then
# waits a fixed settle time. A fixed timer from page load raced React's first draw on a slow CI runner. The wait is
# capped at 4 s so a page that never draws still gets probed inside Chrome's 8 s budget (4 + 2 settle + 1).
WHEN_DRAWN = ("var whenDrawn = function (go, settle) { var t0 = Date.now(); (function poll() {"
              " if (!window.__STUDIO_START || window.STUDIO_VIEW_DRAWN || Date.now() - t0 > 4000) setTimeout(go, settle); else setTimeout(poll, 50); })(); };")


def late(js: str) -> str:
    """A script that runs after the page has drawn and before the checker's probe reads it."""
    return "<script>" + WHEN_DRAWN + "whenDrawn(function () { " + js + " }, 1500);</script>"


def probed(html: str, dataset: str, js: str, act: str = "", phone: bool = False, wait: int = 1000, **kw) -> dict:
    """Run act after the page draws, then js wait ms later (a second by default); js returns a JSON-able value, read back from the DOM.
    phone=True draws the page in a 390px frame, as the checker does, since headless Chrome won't open a window under 500px."""
    target = "(window.parent !== window ? window.parent.document : document).body"
    script = ("<script>" + WHEN_DRAWN + "whenDrawn(function () { setTimeout(function () { var out; try { out = typeof React === 'undefined' ? { __probeError: 'the page\\'s libraries did not load (no network to the CDN?)' } : (function () { " + js
              + " })(); } catch (e) { out = { __probeError: String(e) }; } var p = document.createElement('pre'); p.id = 'probe'; p.textContent = JSON.stringify(out); "
              + target + ".appendChild(p); }, " + str(int(wait)) + "); " + act + " }, 2000);</script>")
    if phone:
        start = json.dumps({"dataset": dataset, "session": kw.pop("session", 0), **({"more": True} if kw.pop("more", True) else {})})
        inner = html.replace("<!doctype html>\n", f"<!doctype html>\n<script>window.__STUDIO_START={start}</script>", 1) + script
        outer = '<!doctype html><body style="margin:0"><iframe id="f" style="width:390px;height:900px;border:0"></iframe><script>document.getElementById("f").srcdoc = ' + json.dumps(inner).replace("</", "<\\/") + ';</script>'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "phone.html"
            path.write_text(outer, encoding="utf-8")
            out = subprocess.run([CHROME, "--headless=new", "--force-prefers-reduced-motion", "--disable-gpu", "--no-sandbox", f"--user-data-dir={Path(tmp) / 'profile'}",
                                  "--window-size=600,900", "--virtual-time-budget=10000", "--dump-dom", path.as_uri()],
                                 env=check_report.chrome_env(tmp), capture_output=True, text=True, timeout=120, check=False).stdout
        found = re.search(r'<pre id="probe">(.*?)</pre>', out, re.S)
        assert found, "the probe did not run"
        return _read_probe(found.group(1))
    found = re.search(r'<pre id="probe">(.*?)</pre>', dump(html, dataset, after=script, **kw), re.S)
    assert found, "the probe did not run"
    return _read_probe(found.group(1))


def _read_probe(raw: str):
    got = json.loads(raw.replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))
    assert not (isinstance(got, dict) and "__probeError" in got), f"the probe threw: {got.get('__probeError') if isinstance(got, dict) else ''}"
    return got


VISIBLE = "var vis = function (t) { return getComputedStyle(t).visibility !== 'hidden' && t.getBoundingClientRect().width > 0; }; var card = function (id) { return document.querySelector('[data-card=\"' + id + '\"]'); }; var texts = function (id) { return [].filter.call(card(id).querySelectorAll('svg text'), vis).map(function (t) { return t.textContent; }); };"


def embedded(html: str) -> dict:
    # Parsed raw, as the browser's JSON.parse sees it.
    match = re.search(r'<script type="application/json" id="studio-data">(.*?)</script>', html, re.S)
    return json.loads(match.group(1))


KEY = "latency_ms"


def ds(html: str) -> str:
    return embedded(html)["datasets"][0]["id"]


def by_label(snap: dict) -> dict:
    return {v["label"]: v for v in snap["versions"]}


def click(card: str, text: str) -> str:
    """Press the button with this text inside one card."""
    return ("[].filter.call(document.querySelector('[data-card=\"" + card + "\"]').querySelectorAll('button'), "
            "function (b) { return b.textContent.trim() === " + json.dumps(text) + "; })[0].click();")


def low_then_high() -> dict:
    """A real run's shape: an unchanged low-importance target listed before the high-importance one that moved."""
    snap = run_snapshot()
    lat = next(m for m in snap["metrics"] if m["key"] == "latency_ms")
    lat["importance"] = "high"
    snap["metrics"].insert(0, dict(copy.deepcopy(lat), key="db_size_mb", label="db size mb", importance="low", metricId="db-size"))
    snap["baseline"]["metrics"]["db_size_mb"] = copy.deepcopy(snap["baseline"]["metrics"]["latency_ms"])
    for v in snap["versions"]:
        st = v["metrics"].get("latency_ms")
        if st:
            flat = copy.deepcopy(st)
            flat.update(mean=snap["baseline"]["metrics"]["latency_ms"]["mean"], pctBetter=0.0, timesBetter=1.0)
            if flat.get("vsBaseline"):
                flat["vsBaseline"].update(verdict="noise", improvementPct=0.0)
            v["metrics"]["db_size_mb"] = flat
    snap["rankings"]["db_size_mb"] = [dict(r, pctBetter=0.0, timesBetter=1.0) for r in snap["rankings"]["latency_ms"]]
    snap["perMetricWinners"]["db_size_mb"] = copy.deepcopy(snap["perMetricWinners"]["latency_ms"])
    for w in snap["perMetricWinners"]["db_size_mb"].values():
        if isinstance(w, dict):
            w.update(pctBetter=0.0, timesBetter=1.0)
    return snap


BENCH = ROOT / "tests" / "fixtures" / "bench" / "speech-shaped.json"


def bench_snapshot() -> dict:
    """A speech-shaped run built by today's collector from tests/fixtures/bench/speech-shaped.json: v1, v4 and v5 of five
    made; v4 the Web UI's Best and v5 the best on rtfx; unitless targets (rtfx, der_long flat); two AI metrics; five
    readings a side with falcon's quartiles and every reading; long title words."""
    inputs = json.loads(BENCH.read_text(encoding="utf-8"))
    inputs.pop("_about", None)
    return collect_discovery.build_snapshot(inputs, collected_at="2026-01-01T00:00:00Z")


def bench_with_runs() -> dict:
    """The bench snapshot with five runs per side wherever falcon's summary has its quartiles, so box plots draw."""
    snap = bench_snapshot()
    for side in snap["versions"] + [snap["baseline"]]:
        for stat in side["metrics"].values():
            if stat.get("count", 0) >= 5 and all(stat.get(k) is not None for k in ("min", "q1", "median", "q3", "max")):
                stat["runs"] = [stat["min"], stat["q1"], stat["median"], stat["q3"], stat["max"]]
    return snap


DROP = object()
DASHED = "Cache keys — skip rehash for 3–5 joins"


def edited(make, path: tuple = (), value=DROP) -> dict:
    """A fresh snapshot from make() with the value at path set, or deleted when value is DROP."""
    snap = make()
    if path:
        node = snap
        for step in path[:-1]:
            node = node[step]
        if value is DROP:
            del node[path[-1]]
        else:
            node[path[-1]] = value
    return snap


def project_where_run_2_has_only(metric: str, failed: bool = False) -> dict:
    project = project_snapshot(3)
    dead = project["runs"][1]
    for v in dead["versions"]:
        v["metrics"] = {k: x for k, x in v["metrics"].items() if k == metric}
        if failed:
            v["executionStatus"] = dead["run"]["status"] = "failed"
    return project


def project_sharing_only_controls() -> dict:
    project = project_snapshot(2)
    for m in (m for run in project["runs"] for m in run["metrics"] if m["kind"] == "target"):
        m["role"] = "reference"
    return project


def with_nan_std() -> dict:
    snap = run_snapshot()
    by_label(snap)["v1"]["metrics"][KEY]["std"] = float("nan")
    return snap


def with_fetch_words() -> dict:
    snap = edited(run_snapshot, ("versions", 0, "experimentTitle"), "Batch the fetch() calls in the loader")
    snap["versions"][1]["experimentConclusion"] = "Replaced XMLHttpRequest polling with a cache"
    return snap
