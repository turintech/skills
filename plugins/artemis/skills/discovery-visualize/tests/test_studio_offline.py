#!/usr/bin/env python3
"""A studio page built self-contained (the default) loads nothing from the network, and one built --no-downloads offers no downloads.

The builder and check_report.py's static checks run without a browser; the last class draws the page in headless Chrome
and is skipped without Chrome or Chromium.
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))

import build_studio  # noqa: E402
import check_report  # noqa: E402
from studio_fixtures import embedded, probed, run_snapshot  # noqa: E402

ORIGIN = "https://artemis.example.com"
LIBRARIES = ["react.production.min.js", "react-dom.production.min.js", "react-is.production.min.js", "Recharts.min.js", "htm.umd.js"]


def linked_snapshot() -> dict:
    """The synthetic run, as collected from an Artemis at ORIGIN, so the page has its run and project links."""
    snap = run_snapshot()
    snap["run"].update(webOrigin=ORIGIN, webUrl=f"{ORIGIN}/projects/p-1/discover/r-1", projectUrl=f"{ORIGIN}/projects/p-1")
    return snap


def with_snippet(html: str, snippet: str) -> str:
    """The page with snippet added just after its <title>, outside the data and the vendored libraries."""
    return html.replace("</title>\n", "</title>\n" + snippet + "\n", 1)


class VendoredLibraryTests(unittest.TestCase):
    def test_each_vendored_file_is_the_script_the_template_pins(self) -> None:
        libs = build_studio.pinned_libraries()
        self.assertEqual([path.name for _, _, path in libs], LIBRARIES, "React first: Recharts needs React and react-is loaded")
        for url, integrity, path in libs:
            with self.subTest(path.name):
                self.assertEqual(build_studio.sri(path.read_bytes()), integrity, f"assets/vendor/{path.name} is not the file at {url}")

    def test_the_vendor_folder_holds_the_pinned_files_and_their_notices_only(self) -> None:
        self.assertEqual(sorted(p.name for p in build_studio.VENDOR.iterdir()), sorted(LIBRARIES + ["THIRD_PARTY_NOTICES.md"]))

    def test_the_notices_give_each_librarys_version_licence_and_source(self) -> None:
        notices = (build_studio.VENDOR / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        for url, _, path in build_studio.pinned_libraries():
            with self.subTest(path.name):
                self.assertIn(f"| {path.name} |", notices)
                self.assertIn(url, notices)
        for heading in ("## React 18.3.1 (MIT)", "## ReactDOM 18.3.1 (MIT)", "## react-is 18.3.1 (MIT)", "## Recharts 3.10.1 (MIT)", "## htm 3.1.1 (Apache-2.0)"):
            self.assertIn(heading, notices)
        self.assertIn("decimal.js-light", notices, "Recharts bundles it, so its licence is named too")


class SelfContainedBuildTests(unittest.TestCase):
    def test_a_self_contained_page_inlines_the_libraries_in_order_and_names_no_server(self) -> None:
        html = build_studio.build([linked_snapshot()], offline=True)
        self.assertTrue('<meta name="studio-build" content="self-contained">' in html)
        order = [html.index(f'data-vendor="{name}"') for name in LIBRARIES]
        self.assertEqual(order, sorted(order))
        self.assertLess(order[-1], html.index("var BUILD = "), "the libraries load before the page's own script")
        notices = check_report.NOTICE_BLOCK.findall(html)
        self.assertEqual(notices, [build_studio.NOTICES.read_text(encoding="utf-8").rstrip("\n")], "the licences travel with the libraries")
        self.assertLess(html.index(build_studio.NOTICES_TAG), order[0])
        code = check_report.NOTICE_BLOCK.sub("", html)  # the notices name each library's source; the page itself names none
        for gone in ("<script src=", "<link ", "fonts.googleapis.com", "fonts.gstatic.com", "cdnjs.cloudflare.com", "unpkg.com", "fetch(", "--sans: Archivo"):
            self.assertFalse(gone in code, gone)
        self.assertIn(build_studio.SYSTEM_SANS, html)
        self.assertTrue('function exportFonts() { return Promise.resolve(""); }' in html)
        self.assertEqual(check_report.studio_static_checks(html), [])

    def test_the_page_carries_each_librarys_licence_text(self) -> None:
        notices = check_report.NOTICE_BLOCK.findall(build_studio.build([linked_snapshot()], offline=True))[0]
        self.assertIn("Apache License", notices)  # htm's file has no licence of its own
        self.assertIn("## Recharts 3.10.1 (MIT)", notices)
        self.assertIn("Permission is hereby granted", notices)

    def test_notices_missing_or_edited_fail_the_check(self) -> None:
        html = build_studio.build([linked_snapshot()], offline=True)
        text = check_report.NOTICE_BLOCK.findall(html)[0]
        want = "VENDORED NOTICES: the page must carry assets/vendor/THIRD_PARTY_NOTICES.md once, word for word, beside the inline libraries; rebuild with build_studio.py"
        self.assertIn(want, check_report.studio_static_checks(check_report.NOTICE_BLOCK.sub("", html)))
        self.assertIn(want, check_report.studio_static_checks(html.replace(text, text.replace("Apache License", "Apache Licence"), 1)))

    def test_a_vendored_file_that_would_close_its_script_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            body = b'var s="</script><b>oops</b>";'
            fake = Path(tmp) / "react.production.min.js"
            fake.write_bytes(body)
            libs = [(url, build_studio.sri(body) if i == 0 else integrity, Path(tmp) / path.name if i == 0 else path)
                    for i, (url, integrity, path) in enumerate(build_studio.pinned_libraries())]
            html = build_studio.TEMPLATE.read_text(encoding="utf-8").replace(libs[0][0] + '" integrity="' + build_studio.pinned_libraries()[0][1],
                                                                              libs[0][0] + '" integrity="' + libs[0][1])
            with mock.patch.object(build_studio, "pinned_libraries", return_value=libs), self.assertRaises(ValueError) as caught:
                build_studio.self_contained(html)
            self.assertIn("contains </script or <!--", str(caught.exception))

    def test_the_default_page_still_loads_its_pinned_scripts_and_fonts(self) -> None:
        html = build_studio.build([linked_snapshot()])
        self.assertFalse('<meta name="studio-build"' in html or "data-vendor=" in html)
        for url, integrity, _ in build_studio.pinned_libraries():
            self.assertTrue(f'<script src="{url}" integrity="{integrity}" crossorigin="anonymous"></script>' in html, url)
        for link in build_studio.FONT_LINKS:
            self.assertTrue(link in html, link)
        self.assertEqual(check_report.studio_static_checks(html), [])

    def test_a_vendored_file_that_is_missing_or_differs_from_its_pin_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vendor = Path(tmp) / "vendor"
            shutil.copytree(build_studio.VENDOR, vendor)
            with mock.patch.object(build_studio, "VENDOR", vendor):
                lib = vendor / "react-is.production.min.js"
                lib.write_bytes(lib.read_bytes().replace(b"react", b"reakt", 1))
                with self.assertRaisesRegex(ValueError, r"assets/vendor/react-is\.production\.min\.js does not match the template's pinned sha384-"):
                    build_studio.build([linked_snapshot()], offline=True)
                lib.unlink()
                with self.assertRaisesRegex(ValueError, r"assets/vendor/react-is\.production\.min\.js is missing"):
                    build_studio.build([linked_snapshot()], offline=True)

    def test_a_template_tag_left_after_inlining_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            template = Path(tmp) / "chart-studio.html"
            text = build_studio.TEMPLATE.read_text(encoding="utf-8")
            url, integrity, _ = build_studio.pinned_libraries(text)[-1]
            tag = f'<script src="{url}" integrity="{integrity}" crossorigin="anonymous"></script>'
            template.write_text(text.replace(tag, f'<script integrity="{integrity}" src="{url}" crossorigin="anonymous"></script>'), encoding="utf-8")
            with mock.patch.object(build_studio, "TEMPLATE", template), \
                    self.assertRaisesRegex(ValueError, "still loads a script or link from the network after inlining"):
                build_studio.build([linked_snapshot()], offline=True)

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_the_page_reads_both_marks(self) -> None:
        text = build_studio.TEMPLATE.read_text(encoding="utf-8")
        start = text.index("var BUILD = ")
        flags = text[start:text.index("\n", text.index("var SELF_CONTAINED", start))]
        for content, want in ((None, [False, True]), ("self-contained", [True, True]), ("no-downloads", [False, False]),
                              ("self-contained no-downloads", [True, False]), ("not-self-contained", [False, True])):
            with self.subTest(content):
                meta = "null" if content is None else json.dumps({"content": content})
                js = f"var document = {{ querySelector: function () {{ return {meta}; }} }};\n{flags}\nconsole.log(JSON.stringify([SELF_CONTAINED, DOWNLOADS]));"
                out = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, check=True).stdout
                self.assertEqual(json.loads(out), want)

    def test_snapshot_text_is_never_taken_for_the_templates_own(self) -> None:
        snap = linked_snapshot()
        snap["versions"][0]["experimentTitle"] = 'var fontFor = {}; function withFonts( <link rel="preconnect" href="https://fonts.googleapis.com">'
        html = build_studio.build([snap], offline=True)
        self.assertIn("var fontFor = {}; function withFonts(", json.dumps(embedded(html), ensure_ascii=False))
        self.assertEqual(check_report.studio_static_checks(html), [], "the data's text is not the page's markup")

    def test_no_downloads_marks_the_page_and_keeps_the_pinned_scripts(self) -> None:
        html = build_studio.build([linked_snapshot()], downloads=False)
        self.assertTrue('<meta name="studio-build" content="no-downloads">' in html)
        self.assertFalse("data-vendor=" in html)
        both = build_studio.build([linked_snapshot()], offline=True, downloads=False)
        self.assertTrue('<meta name="studio-build" content="self-contained no-downloads">' in both)

    def test_the_command_line_builds_self_contained_unless_asked_for_the_cdn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            snap, out = Path(tmp) / "snap.json", Path(tmp) / "studio.html"
            snap.write_text(json.dumps(linked_snapshot()), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = build_studio.main(["--snapshot", str(snap), "--no-downloads", "--output", str(out)])
                cdn = build_studio.main(["--snapshot", str(snap), "--cdn", "--output", str(Path(tmp) / "cdn.html")])
            self.assertEqual((code, cdn), (0, 0))
            self.assertTrue('content="self-contained no-downloads"' in out.read_text(encoding="utf-8"), "self-contained is the default")
            self.assertNotIn('<meta name="studio-build"', (Path(tmp) / "cdn.html").read_text(encoding="utf-8"))


class OfflineCheckTests(unittest.TestCase):
    page = ""

    @classmethod
    def setUpClass(cls) -> None:
        cls.page = build_studio.build([linked_snapshot()], offline=True)

    def test_anything_that_would_load_from_a_server_fails(self) -> None:
        rows = (
            ('<script src="https://cdn.example.com/x.js"></script>', "NETWORK: a <script> src"),
            ('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo">', "NETWORK: a <link> href"),
            ('<link rel="preconnect" href="https://fonts.googleapis.com">', "NETWORK: a <link> href"),
            ('<img src="//x.example.com/p.png" alt="">', "NETWORK: a <img> src"),
            ('<style>body { background: url("https://x.example.com/b.png"); }</style>', "NETWORK: a CSS url()"),
            ('<style>@import "https://x.example.com/a.css";</style>', "NETWORK: a CSS @import"),
            ('<script>var i = new Image(); i.src = "https://x.example.com/p.gif";</script>', "NETWORK: a .src set in script"),
            ('<script>import("https://x.example.com/m.js");</script>', "NETWORK: import("),
            ('<script>new WebSocket("wss://x.example.com/s");</script>', "NETWORK: WebSocket("),
            ('<a href="https://elsewhere.example.com/x">x</a>', "EXTERNAL LINK"),
            ('<a href="https://artemis.example.com.evil.example/projects/p-1">x</a>', "EXTERNAL LINK"),
            ('<a href="other.html">x</a>', "EXTERNAL LINK"),  # relative: resolves against whatever hosts the page
            ('<A HREF="https://elsewhere.example.com/x">x</A>', "EXTERNAL LINK"),
            ('<img src="p.png" alt="">', "NETWORK: a <img> src"),
            ('<IMG SRC="https://x.example.com/p.png">', "NETWORK: a <img> src"),
            ('<img src="&#104;ttps://x.example.com/p.png" alt="">', "NETWORK: a <img> src"),
            ('<img srcset="data:image/png;base64,AA= 1x, https://x.example.com/p.png 2x" alt="">', "NETWORK: a <img> srcset"),
            ('<meta http-equiv="refresh" content="0; url=https://x.example.com/">', "NETWORK: a meta refresh"),
            ('<base href="https://x.example.com/">', "NETWORK: a <base href>"),
            ('<object data="https://x.example.com/o.swf"></object>', "NETWORK: a <object> data"),
            (f'<a href="{ORIGIN}/projects/p-1" ping="https://x.example.com/p">x</a>', "NETWORK: a <a> ping"),
            (f'<svg><image href="{ORIGIN}/a.png"/></svg>', "NETWORK: a <image> href"),  # an image loads, whoever's it is
            ('<style>.x { background-image: image-set("https://x.example.com/a.png" 1x); }</style>', "NETWORK: a CSS image-set()"),
            ('<style>b { background: URL(https://x.example.com/b.png); }</style>', "NETWORK: a CSS url()"),
            ('<script>document.body.setAttribute("src", "https://x.example.com/p.gif");</script>', "NETWORK: a src set in script"),
            ('<script type="module">\nimport x from "https://x.example.com/m.js";\n</script>', "NETWORK: import x from"),
            ('<script>location.assign("https://x.example.com/");</script>', "NETWORK: location.assign("),
            ('<script>window.location = "https://x.example.com/";</script>', "NETWORK: location ="),
            ('<script>window.open("https://x.example.com/");</script>', "NETWORK: window.open("),
            ('<script>var pc = new RTCPeerConnection({});</script>', "NETWORK: RTCPeerConnection("),
            ('<script>var t = new WebTransport(u);</script>', "NETWORK: WebTransport("),
            # The safety net: a URL written anywhere, however the page would use it.
            ('<script>var o = {src: "https://e.example.com/x.js"};</script>', "NETWORK: a URL written in the page, https://e.example.com/x.js"),
            ('<script>var d = html`<div style=${{backgroundImage: "url(https://e.example.com/a.png)"}}></div>`;</script>', "NETWORK: a URL written in the page"),
            ('<script>document.body.style.cssText = "background:url(https://e.example.com/b.png)";</script>', "NETWORK: a URL written in the page"),
            ('<svg><rect fill="url(https://e.example.com/s.svg#g)" width="1" height="1"/></svg>', "NETWORK: an SVG fill url() at https://e.example.com/s.svg#g"),
            ('<script>open("https://e.example.com/");</script>', "NETWORK: a URL written in the page"),
            ('<script>var u = "//e.example.com/x";</script>', "NETWORK: a URL written in the page, //e.example.com/x"),
            ('<iframe srcdoc="&lt;img src=&quot;https://e.example.com/p.png&quot;&gt;"></iframe>', "NETWORK: a <img> src at https://e.example.com/p.png"),
            # A + or ${...} inside a literal leaves it a literal; only a value joined outside its quotes is built at run time.
            ('<img src="https://e.example.com/?q=a+" alt="">', "NETWORK: a <img> src"),
            ('<img src="+https://e.example.com/p.png" alt="">', "NETWORK: a <img> src"),
            ('<img src="https://e.example.com/${x}" alt="">', "NETWORK: a <img> src"),
            # Inline data passes only where the host's policy allows it: images and CSS, not frames, styles, media or objects.
            ('<iframe src="data:text/html,hi"></iframe>', "NETWORK: a <iframe> src"),
            ('<link rel="stylesheet" href="data:text/css,b{}">', "NETWORK: a <link> href"),
            ('<video src="data:video/mp4;base64,AA="></video>', "NETWORK: a <video> src"),
            ('<object data="data:text/html,x"></object>', "NETWORK: a <object> data"),
            ('<video poster="data:image/png;base64,AA="></video>', None),
            ('<a href="data:text/plain,x" download="x.txt">x</a>', None),
            ('<script>var s = \'<img src="\' + u + \'">\';</script>', None),
            ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"></svg>', None),
            ('<script>var u = "https://e.example.com/http://www.w3.org/x";</script>', "NETWORK: a URL written in the page"),
            ('<script>var u = "http://www.w3.org/evil.js";</script>', "NETWORK: a URL written in the page, http://www.w3.org/evil.js"),
            # SVG paint takes a CSS url(): a fragment of the page passes, anything else is a load.
            ('<svg><path fill="url(paint.svg#g)" d="M0 0"/></svg>', "NETWORK: an SVG fill url() at paint.svg#g"),
            ('<svg><g filter="url(data:image/svg+xml,x#f)"></g></svg>', "NETWORK: an SVG filter url() at data:image/svg+xml,x#f"),
            ('<svg><rect fill="url(#grad)" stroke="url(\'#s\')" clip-path="url(#c)" width="1" height="1"/></svg>', None),
            (f'<script>var home = "{ORIGIN}/projects/p-1";</script>', None),
            (f'<a href="{ORIGIN}/projects/p-1/discover/r-1">run</a>', None),
            ('<a href="#top">top</a><svg><use href="#mark"/></svg>', None),
            ('<img src="data:image/png;base64,iVBORw0KGgo=" alt="">', None),
            ('<img src="&#100;ata:image/png;base64,iVBORw0KGgo=" alt="">', None),  # read as the browser reads it
            ('<img srcset="data:image/png;base64,AA= 1x, data:image/png;base64,BB= 2x" alt="">', None),
            ('<script>var u = new URL(document.baseURI); var b = URL.createObjectURL(new Blob([]));</script>', None),
        )
        for snippet, expected in rows:
            with self.subTest(snippet):
                problems = check_report.studio_static_checks(with_snippet(self.page, snippet))
                if expected:
                    self.assertTrue(any(p.startswith(expected) for p in problems), problems)
                else:
                    self.assertEqual(problems, [])

    def test_only_a_bare_https_origin_counts_as_the_runs_artemis(self) -> None:
        for raw, want in (('{"run": {"webOrigin": "https://a.example.com/"}}', {"https://a.example.com"}), ('{"run": {"webOrigin": ""}}', set()),
                          ('{"run": {"webOrigin": "http://a.example.com"}}', set()), ('{"run": {"webOrigin": "https://a.example.com/x"}}', set())):
            with self.subTest(raw):
                self.assertEqual(check_report.web_origins(raw), want)
        snap = linked_snapshot()
        snap["run"]["webOrigin"] = ""  # an empty origin must not let a //host through as "ours"
        page = with_snippet(build_studio.build([snap], offline=True), '<a href="//e.example.com/x">x</a>')
        self.assertTrue(any(p.startswith("EXTERNAL LINK: a <a> href to //e.example.com/x") for p in check_report.studio_static_checks(page)))

    def test_a_vendored_library_must_be_the_pinned_one_and_all_must_be_there(self) -> None:
        start = self.page.index('data-vendor="react-is.production.min.js"')
        at = self.page.index("react", start + 60)
        tampered = self.page[:at] + "reakt" + self.page[at + 5:]
        self.assertIn("VENDORED SCRIPT: react-is.production.min.js is not the template's pinned copy; rebuild with build_studio.py (without --cdn)",
                      check_report.studio_static_checks(tampered))
        end = self.page.index("</script>", start) + len("</script>")
        tag = self.page.rindex("<script", 0, start)
        dropped = self.page[:tag] + self.page[end:]
        self.assertIn("VENDORED SCRIPT: the inline libraries (react.production.min.js, react-dom.production.min.js, Recharts.min.js, htm.umd.js) "
                      "are not the template's 5 pinned ones in order; rebuild with build_studio.py (without --cdn)", check_report.studio_static_checks(dropped))
        first = self.page.index('<script data-vendor="react.production.min.js"')
        swapped = self.page[:first] + self.page[tag:end] + self.page[first:tag] + self.page[end:]  # react-is moved before React
        self.assertTrue(any(p.startswith("VENDORED SCRIPT: the inline libraries (react-is.production.min.js, react.production.min.js,")
                            for p in check_report.studio_static_checks(swapped)))

    def test_a_page_built_for_the_network_is_not_held_to_these_rules(self) -> None:
        html = build_studio.build([linked_snapshot()])
        self.assertEqual(check_report.studio_static_checks(with_snippet(html, '<a href="https://elsewhere.example.com/x">x</a>')), [])


@unittest.skipUnless(check_report.find_chrome(), "no Chrome or Chromium")
class SelfContainedRenderTests(unittest.TestCase):
    def test_the_self_contained_page_draws_every_view_with_no_request(self) -> None:
        html = build_studio.build([linked_snapshot()], offline=True)
        self.assertEqual(check_report.studio_render_checks(html, check_report.find_chrome()), [])

    def test_the_hosts_policy_catches_a_request_built_at_run_time(self) -> None:
        # A URL put together at run time is no literal the static check can read; the host's CSP blocks it, and the check says so.
        # (A literal that starts a URL, as in "https://x." + rest, the static check already fails.)
        html = with_snippet(build_studio.build([linked_snapshot()], offline=True),
                            '<script>setTimeout(function () { new Image().src = ["https:", "", "x.example.com", "a.png"].join("/"); }, 10);</script>')
        self.assertEqual(check_report.studio_static_checks(html), [])
        problems = check_report.studio_render_checks(html, check_report.find_chrome())
        self.assertTrue(any(p.startswith("CSP: the host would block img-src https://x.example.com/a.png") for p in problems), problems)

    def test_no_downloads_leaves_out_every_download_control(self) -> None:
        html = build_studio.build([linked_snapshot()], offline=True, downloads=False)
        got = probed(html, embedded(html)["datasets"][0]["id"], """
          return { cards: document.querySelectorAll('section.card').length,
                   downloads: [].filter.call(document.querySelectorAll('button'), function (b) { return /Download/.test(b.textContent); }).length };""")
        self.assertGreater(got["cards"], 0)
        self.assertEqual(got["downloads"], 0)
        shown = build_studio.build([linked_snapshot()], offline=True)
        got = probed(shown, embedded(shown)["datasets"][0]["id"], """
          return { downloads: [].filter.call(document.querySelectorAll('button'), function (b) { return /Download/.test(b.textContent); }).length };""")
        self.assertGreater(got["downloads"], 1, "the same probe finds the Download menus and Download PDF when they are on")


if __name__ == "__main__":
    unittest.main()
