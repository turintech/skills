#!/usr/bin/env python3
"""Check a built report before sharing it.

Static checks always run. With Chrome or Chromium installed, the page is also rendered headlessly and checked
for script errors and unhandled rejections, any request other than Google Fonts, labels drawn outside their
chart, a chart narrower than its card that is not centred in it, empty titles or findings, and the snapshot's
best lines (`bestLines.lede` and each of `bestLines.notes`) missing from the page. Exit status is non-zero
when anything fails.

    python3 check_report.py report.html
    python3 check_report.py --studio studio.html

With --studio it checks a chart studio page from build_studio.py instead, opening every dataset and Discovery
session in turn (a one-card page: only the first, the one it draws) with every section open, then every view
behind a control (each card's segmented buttons, menus and legend entries, and the theme, one at a time; the
Versions, Metrics and Download pop-ups are not walked), at desktop width and again at 390px. It fails on:
- static: NOT BUILT (a template, not a built page), RESERVED NAME, DASH IN DATA, MONOSPACE; NOT RENDERED when no
  Chrome or Chromium is found;
- page: SCRIPT ERROR, UNHANDLED REJECTION, PROBE ERROR, RENDER (did not finish), WALK CUT SHORT, WRONG VIEW, HIDDEN
  VIEW, CLOSED SECTION, PAGE WIDER THAN THE WINDOW, HIDDEN BEHIND A SIDEWAYS SCROLL or NO CUE, DASH ON PAGE;
- cards: MISSING CARD, EMPTY CARD, EMPTY TITLE, EMPTY HEADLINE, NO CHART RENDERED, NO SESSIONS CARD, NO DATA,
  BROKEN VALUE (NaN, Infinity or undefined shown);
- labels: LABEL HIDDEN, LABEL SHORTENED, LABEL CUT OFF, LABELS OVERLAP, LABEL NEARER ANOTHER POINT, NAME HIDDEN;
- axes: WRONG BETTER CORNER, WRONG AXIS DIRECTION, AXIS WITHOUT A TITLE;
- wording: MISSING BEST RULE ("Best = ..."), MISSING BEST NOTE (a metric whose own best is not named with its
  version), MISSING DIRECTION CHECK, NO BEST LINES, EMPTY BULLET, MISSING CORRECTNESS MARK, MISSING LEFT-OUT RUN, MISSING NON-FINITE NOTE;
- requests: LIVE FETCH, see below.
The studio uses tabular figures, no monospace: the system's sans, or Archivo (the Artemis UI's face) when built with --cdn.

    python3 check_report.py --studio --shots DIR studio.html

--shots DIR also saves studio-desktop.png and studio-phone.png there; a shot Chrome does not write fails (SHOT).

A studio page, built self-contained by default, may fetch nothing at all: its inlined libraries must be the pinned files
byte for byte, with assets/vendor/THIRD_PARTY_NOTICES.md beside them word for word (VENDORED NOTICES), its links may go
only to the snapshot's own Artemis (`webOrigin`), no URL written in it may name a server but that Artemis (the exact SVG,
XHTML, XLink and XMLNS namespace names aside), what it loads may only be inline data where a host allows it (images, CSS), and it uses no
network call or navigation. In Chrome it is drawn under a host's Content-Security-Policy (HOST_CSP) and fails on anything
the policy blocks. A page built with --cdn may fetch only the chart libraries' pinned script URLs and, for PNG and SVG
downloads, Google Fonts.
"""

from __future__ import annotations

import html as html_lib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from build_studio import IDENTIFIERS, NOTICES, NOTICES_TAG, pinned_libraries, sri  # IDENTIFIERS: names the page matches on keep their dashes

# Browser globals that a top-level `const`/`let` cannot redeclare; doing so stops the whole script.
RESERVED = ("top", "name", "parent", "status", "length", "origin", "self", "frames", "history", "location")

PROBE = """
<script>
// As in the studio probe: measure once the web fonts are in, never in the fallback font's wider widths.
(document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve()).then(function () { setTimeout(function () {
  var out = (window.__AR_ERRORS || []).slice();
  document.querySelectorAll('svg').forEach(function (svg) {
    var vb = svg.viewBox && svg.viewBox.baseVal;
    if (!vb || !vb.width) return;
    svg.querySelectorAll('text').forEach(function (t) {
      if (t.getAttribute('transform')) return;
      var b = t.getBBox();
      if (b.x < -1 || b.x + b.width > vb.width + 1 || b.y < -1 || b.y + b.height > vb.height + 1)
        out.push('OUTSIDE CHART: ' + t.textContent.slice(0, 60));
    });
  });
  (performance.getEntriesByType('resource') || []).forEach(function (r) {
    if (!/^(data:|blob:|https:\\/\\/(fonts\\.googleapis\\.com|fonts\\.gstatic\\.com)\\/)/.test(r.name)) out.push('LIVE FETCH: loaded ' + r.name.slice(0, 80));
  });
  var h1 = document.querySelector('h1');
  if (!h1 || !h1.textContent.trim()) out.push('EMPTY TITLE');
  document.querySelectorAll('section h2').forEach(function (h2) {
    var f = h2.parentElement.querySelector('.ar-finding, .finding');
    if (f && !f.textContent.trim()) out.push('EMPTY FINDING under: ' + h2.textContent.slice(0, 60));
  });
  if (!document.querySelector('svg')) out.push('NO CHART RENDERED');
  // The collector's best lines must reach the page word for word, whatever page script drew it.
  var bl = typeof SNAPSHOT !== 'undefined' && SNAPSHOT && SNAPSHOT.bestLines;
  if (bl) {
    // What a reader can see: the live page's innerText, which leaves out scripts, styles and hidden text.
    var squash = function (x) { return String(x).replace(/\\s+/g, ' ').trim(); };
    var text = squash(document.body.innerText);
    var shown = function (line) {
      // A whole match: "v3 is best on fps" is not satisfied by "v3 is best on fps_p99".
      for (var i = text.indexOf(line); i >= 0; i = text.indexOf(line, i + 1)) if (!/[A-Za-z0-9_]/.test(text.charAt(i + line.length))) return true;
      return false;
    };
    [bl.lede].concat(Object.keys(bl.notes || {}).map(function (k) { return bl.notes[k]; })).forEach(function (line) {
      if (!shown(squash(line))) out.push('MISSING BEST LINE (keep it verbatim): ' + squash(line).slice(0, 90));
    });
  }
  // The collector's stored-direction warnings, word for word, with or without a Best.
  var dc = typeof SNAPSHOT !== 'undefined' && SNAPSHOT && Array.isArray(SNAPSHOT.directionChecks) ? SNAPSHOT.directionChecks : [];
  if (dc.length) {
    var whole = String(document.body.innerText).replace(/\\s+/g, ' ');
    dc.forEach(function (line) { var l = String(line).replace(/\\s+/g, ' ').trim(); if (whole.indexOf(l) < 0) out.push('MISSING DIRECTION CHECK (keep it verbatim): ' + l.slice(0, 90)); });
  }
  // A chart narrower than its card sits in the middle of it, not pinned to the left.
  document.querySelectorAll('.ar-chart svg').forEach(function (svg) {
    var box = svg.parentElement.getBoundingClientRect(), r = svg.getBoundingClientRect();
    if (r.width < box.width - 2 && Math.abs((r.left + r.width / 2) - (box.left + box.width / 2)) > 3)
      out.push('OFF-CENTRE CHART: ' + (svg.getAttribute('aria-label') || '').slice(0, 60));
  });
  var d = document.createElement('pre'); d.id = '__ar_probe'; d.textContent = out.join('\\n') || 'OK';
  document.body.appendChild(d);
}, 1200); });
</script>
"""
STUDIO_PROBE = """
<script>
// Measure only once the web fonts are in: labels laid out in the fallback font are wider, and the page lays them out
// again when the fonts arrive (document.fonts.ready), so measuring before that reported overlaps that never show.
// React draws after its scheduler runs, which under load can come after any fixed wait: wait for the page to report the view it
// drew (STUDIO_VIEW_DRAWN), then let layout settle. A page that never reports still gets checked, after 15 s, and says so.
var whenDrawn = function (go) { var t0 = Date.now(); (function poll() { if (!window.__STUDIO_START || window.STUDIO_VIEW_DRAWN || Date.now() - t0 > 15000) setTimeout(go, 2500); else setTimeout(poll, 50); })(); };
(document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve()).then(function () { whenDrawn(function () {
  var out = [], view = (window.__STUDIO_VIEW || '') + (window.innerWidth < 500 ? ', ' + window.innerWidth + 'px' : '');
  var say = function (m) { out.push(m + (view ? ' [' + view + ']' : '')); };
  // A throw in this probe still reports, with its cause, and never passes for a clean page.
  var bail = function (e) { say('PROBE ERROR: ' + e.message + ' ' + String(e.stack || '').split('\\n').slice(1, 2).join('').trim()); var d = document.createElement('pre'); d.id = '__ar_probe'; d.textContent = out.join('\\n'); document.body.appendChild(d); };
  try {
  (window.__AR_ERRORS || []).forEach(say);
  // The page must draw the view the checker asked for, or that view was never checked.
  var asked = window.__STUDIO_START, drew = window.STUDIO_VIEW_DRAWN;
  if (asked && !drew) say('WRONG VIEW: the page did not report the view it drew');
  if (asked && drew && (asked.dataset !== drew.dataset || (asked.session || 0) !== drew.session)) say('WRONG VIEW: asked ' + asked.dataset + ' s' + ((asked.session || 0) + 1) + ', drew ' + drew.dataset + ' s' + (drew.session + 1));
  // Every resource the page loaded, however it asked. A self-contained page (the default build) loads nothing at all, and links only to the Artemis it came from (each snapshot's webOrigin).
  var offline = !!document.querySelector('meta[name="studio-build"][content~="self-contained"]');
  var pinned = offline ? [] : __STUDIO_SCRIPTS__, allowed = offline ? /^(data:|blob:)/ : /^(data:|blob:|https:\\/\\/(fonts\\.googleapis\\.com|fonts\\.gstatic\\.com)\\/)/;
  var origins = [];
  try { (function walk(v) { if (Array.isArray(v)) v.forEach(walk); else if (v && typeof v === 'object') Object.keys(v).forEach(function (k) { if (k === 'webOrigin' && typeof v[k] === 'string') origins.push(v[k].replace(/\\/$/, '')); else walk(v[k]); }); })(JSON.parse(document.getElementById('studio-data').textContent)); } catch (e) {}
  var loaded = {}, resources = function (when) {  // every resource the page has loaded so far, each named once
    var tail = when ? ' (after ' + when + ')' : '';
    (performance.getEntriesByType('resource') || []).forEach(function (r) {
      if (loaded[r.name]) return; loaded[r.name] = 1;
      if (pinned.indexOf(r.name) < 0 && !allowed.test(r.name)) say('LIVE FETCH: loaded ' + r.name.slice(0, 80) + tail);
    });
    (window.__AR_CSP || []).forEach(function (m) { if (loaded[m]) return; loaded[m] = 1; say(m + tail); });  // what the host's CSP blocked
    if (offline) [].forEach.call(document.querySelectorAll('a[href]'), function (a) {
      var u = a.href; if (loaded['a ' + u]) return; loaded['a ' + u] = 1;
      if (!origins.some(function (o) { return u === o || u.indexOf(o + '/') === 0; })) say('EXTERNAL LINK: ' + u.slice(0, 80) + tail);
    });
  };
  resources('');
  var root = document.getElementById('root');
  if (root && /chart libraries did not load/.test(root.textContent)) say('RENDER: the chart libraries did not load; check the network and run again');
  // The page's own failure messages (it did not load, failed to start, has no such chart) say the cause; pass it on.
  else if (root) [].forEach.call(root.querySelectorAll(':scope > .err, .page > .err'), function (e) { say('RENDER: ' + e.textContent.trim().slice(0, 120)); });
  // A one-card page (build_studio.py --only) has no h1: its card's heading is the title.
  var h1 = document.querySelector('h1') || (window.STUDIO_ONLY ? document.querySelector('section.card h2') : null);
  if (!h1 || !h1.textContent.trim()) say('EMPTY TITLE');
  // The studio's h1 is the run title; its headline (Best's change, under chart 1) is .headline, and must say something too.
  var headline = document.querySelector('.headline');
  if (!window.STUDIO_ONLY && (!headline || !headline.textContent.trim())) say('EMPTY HEADLINE');
  // Nothing drawn anywhere, and no card saying why (a one-card forest with no intervals yet says so, and passes).
  var explained = [].some.call(document.querySelectorAll('.plot .sparse, .plot .missing'), function (e) { return e.textContent.trim(); });
  if (!document.querySelector('.recharts-surface, table.sum') && !explained) say('NO CHART RENDERED');  // the summary card is a table
  if (window.STUDIO_MULTI && !window.STUDIO_ONLY && !document.querySelector('[data-card="sessions"]')) say('NO SESSIONS CARD: a project view must draw its sessions card');
  // Every card the page meant to draw is on the page (a card that renders nothing at all is gone without an error).
  (window.STUDIO_CARDS || []).forEach(function (id) { if (!document.querySelector('[data-card="' + id + '"]')) say('MISSING CARD: ' + id); });
  // The checks each card must pass in every view: something drawn, and no part hidden behind a sideways scroll.
  var cardSeen = {}, cardChecks = function (when) {
    var tail = when ? ' (after ' + when + ')' : '', once = function (msg) { if (cardSeen[msg]) return; cardSeen[msg] = 1; say(msg + tail); };  // each problem once, at the first view it shows in
    // Every card draws something: a chart, its table, or a sentence saying why it has nothing (one empty card fails on its own).
    [].forEach.call(document.querySelectorAll('section.card'), function (card) {
      var plot = card.querySelector('.plot');
      var said = [].some.call(plot ? plot.querySelectorAll('.sparse, .missing, .err') : [], function (e) { return e.textContent.trim(); });
      if (plot && !plot.querySelector('.recharts-surface, table') && !said) { var t = card.querySelector('h2'); once('EMPTY CARD: ' + (t ? t.textContent.trim().slice(0, 60) : 'a card')); }
    });
    // A Conclusion bullet that says nothing.
    [].forEach.call(document.querySelectorAll('.means li'), function (l) { if (!l.textContent.trim()) { var c = l.closest('.card'), t = c && c.querySelector('h2'); once('EMPTY BULLET: ' + (t ? t.textContent.trim().slice(0, 60) : 'a card')); } });
    // The trade-off follows each metric's stored direction (metrics[].higherIsBetter): "Better on both" points at the corner both
    // directions give, and each axis title says "higher is better" or "lower is better", the right one for its metric.
    var tc = document.querySelector('[data-card="tradeoff"]'), sn = window.SNAPSHOT || {}, sel = tc ? tc.querySelectorAll('select') : [];
    if (tc && sn.metrics && sel.length >= 2) {
      var dir = {}, names = window.STUDIO_LABELS || {}; sn.metrics.forEach(function (m) { dir[m.key] = m.higherIsBetter; });
      var kx = sel[0].value, ky = sel[1].value, hx = dir[kx], hy = dir[ky];
      if (hx != null && hy != null) {
        var want = hy === false ? (hx === false ? '↙' : '↘') : (hx === false ? '↖' : '↗');
        [].forEach.call(tc.querySelectorAll('text.both'), function (t) { var s = t.textContent.trim(); if (s.slice(-1) !== want) once('WRONG BETTER CORNER: "' + s + '", but the directions of the two metrics point ' + want); });
        // Recharts draws every label in one layer, so an axis title is found by its metric's name ("Name: % change, ..." or
        // "Name, lower is better"); a phone drops the name ("% change, ..."), and then the rotated one is the y axis.
        var view = [].filter.call(tc.querySelectorAll('.seg button'), function (b) { return b.getAttribute('aria-pressed') === 'true'; }).map(function (b) { return b.textContent; })[0] || '';
        var budget = sn.metrics.filter(function (m) { return m.role === 'budget'; }).map(function (m) { return m.key; });
        var need = view === 'Within the cap' ? [kx, ky].filter(function (k) { return budget.indexOf(k) < 0; }) : [kx, ky];
        var titles = [].map.call(tc.querySelectorAll('.recharts-label'), function (l) { return { s: (l.dataset.full || l.textContent).trim(), up: /rotate/.test(l.getAttribute('transform') || '') }; });
        if (tc.querySelector('.recharts-surface')) need.forEach(function (k) {
          var nm = names[k] || k, t = titles.filter(function (x) { return x.s.indexOf(nm + ':') === 0 || x.s.indexOf(nm + ',') === 0; })[0]
            || titles.filter(function (x) { return /^% (change|better)/.test(x.s) && x.up === (k === ky && need.length > 1); })[0];
          var tag = dir[k] === false ? 'lower is better' : 'higher is better';
          if (!t) once('AXIS WITHOUT A TITLE: ' + nm + ' in the ' + (view || 'trade-off') + ' view');
          else if (t.s.indexOf(tag) < 0) once('WRONG AXIS DIRECTION: "' + t.s.slice(0, 70) + '", but ' + nm + ' is ' + tag);
        });
      }
    }
    // A value the page could not format: "undefined", "NaN" or "null" where the page writes its own words and numbers
    // (the headline, panel lines, numbers, chart labels), never in collected text such as an experiment title.
    // An en or em dash a reader can see (a metric key drawn as its name, say): the page uses commas, colons and "to".
    if (/[\u2013\u2014]/.test(document.body.innerText)) { var dm = /.{0,30}[\u2013\u2014].{0,30}/.exec(document.body.innerText); once('DASH ON PAGE: "' + (dm ? dm[0] : '') + '"'); }
    var own = function (e) { var c = e.cloneNode(true); [].forEach.call(c.querySelectorAll('.data'), function (d) { d.remove(); }); return c.textContent; };  // collected text (titles, steers) is marked .data
    [].forEach.call(document.querySelectorAll('h1, .headline, .psub, .val, .num, td.n, svg text, .means li, .means p, p.missing, p.warn, p.lede'), function (e) {
      var s = own(e), b = /(^|[^A-Za-z])(undefined|NaN|null)([^A-Za-z]|$)/.exec(s);
      if (b && getComputedStyle(e).visibility !== 'hidden') once('BROKEN VALUE: "' + s.trim().slice(0, 70) + '"');
    });
    // A chart or table wider than its card hides part of itself; it must say so ("Swipe ...") or fit.
    [].forEach.call(document.querySelectorAll('.plot'), function (p) {
      if (p.scrollWidth > p.clientWidth + 1 && !p.querySelector('.hint')) { var c = p.closest('.card'), t = c && c.querySelector('h2'); once('HIDDEN BEHIND A SIDEWAYS SCROLL, NO CUE: ' + (t ? t.textContent.trim().slice(0, 60) : 'a chart') + ' (' + p.scrollWidth + 'px in ' + p.clientWidth + 'px)'); }
    });
  };
  // Every closed section ("and 2 more", a folded table) is opened and checked with the rest.
  [].forEach.call(document.querySelectorAll('details:not([open])'), function (d) { d.open = true; });
  cardChecks('');
  // A section that stays closed was never drawn, so nothing in it was checked; the studio opens each one for the checker.
  [].forEach.call(document.querySelectorAll('details:not([open])'), function (d) { say('CLOSED SECTION, NOT CHECKED: ' + (d.querySelector('summary') || d).textContent.trim().slice(0, 60)); });
  // The same for a rail view left hidden: the studio shows every view to the checker.
  [].forEach.call(document.querySelectorAll('.view-off'), function (v) { say('HIDDEN VIEW, NOT CHECKED: ' + (v.getAttribute('aria-label') || v.id)); });
  if (document.documentElement.scrollWidth > window.innerWidth + 1) say('PAGE WIDER THAN THE WINDOW: ' + document.documentElement.scrollWidth + 'px');
  // Every label drawn inside a chart: none may overlap another or be cut by the chart's edge or its clip area.
  var said = {};
  var labels = function (when) {
    [].forEach.call(document.querySelectorAll('svg.recharts-surface'), function (svg) {
      var box = svg.getBoundingClientRect(), card = svg.closest('.card'), h = card && card.querySelector('h2');
      var name = (h ? h.textContent.trim() : 'a chart').slice(0, 50);
      var texts = [].filter.call(svg.querySelectorAll('text'), function (t) { var r = t.getBoundingClientRect(); return r.width > 1 && r.height > 1 && t.textContent.trim() && getComputedStyle(t).visibility !== 'hidden'; });
      var rects = texts.map(function (t) { return t.getBoundingClientRect(); });
      var clipOf = function (el) {
        for (var e = el; e && e !== svg; e = e.parentNode) {
          var c = e.getAttribute && e.getAttribute('clip-path'), m = c && /url\\(#([^)]+)\\)/.exec(c), cp = m && document.getElementById(m[1]), r = cp && cp.querySelector('rect');
          if (r) { var x = +r.getAttribute('x'), y = +r.getAttribute('y'); return { left: box.left + x, top: box.top + y, right: box.left + x + +r.getAttribute('width'), bottom: box.top + y + +r.getAttribute('height') }; }
        }
        return null;
      };
      var report = function (msg) { var k = msg + ' in ' + name; if (said[k]) return; said[k] = 1; say(k + (when ? ' (after ' + when + ')' : '')); };
      // A value or name label the layout pass hid is lost on screen and in the PNG and SVG; only axis ticks may give way.
      // A label the layout pass cut short has lost its value; only an axis title may be shortened (the Metric menu has it whole).
      [].forEach.call(svg.querySelectorAll('text[data-short]'), function (t) { if (!t.getAttribute('transform') && !(t.classList.contains('recharts-label') && !t.closest('.recharts-label-list')) && t.dataset.short === t.textContent) report('LABEL SHORTENED: "' + (t.dataset.full || '').slice(0, 30) + '" shows as "' + t.textContent.slice(0, 30) + '"'); });
      // A name on a bar chart's category axis is data too: a number tick may give way, a version or session name may not.
      [].forEach.call(svg.querySelectorAll('text'), function (t) {
        var s = t.textContent.trim(); if (!s || getComputedStyle(t).visibility !== 'hidden') return;
        if (!t.closest('.recharts-cartesian-axis-tick-labels')) report('LABEL HIDDEN: "' + s.slice(0, 30) + '"');
        else if (!/^[+\\u2212-]?[\\d.,]+\\s*(%|\\u00d7|[a-z\\u00b5]{1,3})?$/i.test(s) && !(t.closest('.recharts-xAxis-tick-labels') && /^v\\d+$/.test(s)) && s !== 'original') report('NAME HIDDEN: "' + s.slice(0, 30) + '"');  // a number, or a vN tick on an x axis of versions in order, may give way
      });
      texts.forEach(function (t, i) {
        var r = rects[i], lim = clipOf(t) || box, label = t.textContent.trim().slice(0, 30);
        if (r.left < lim.left - 1 || r.right > lim.right + 1 || r.top < lim.top - 1 || r.bottom > lim.bottom + 1) report('LABEL CUT OFF: "' + label + '"');
        for (var j = i + 1; j < texts.length; j++) {
          var q = rects[j];
          if (texts[j].contains(t) || t.contains(texts[j])) continue;
          var ox = Math.min(r.right, q.right) - Math.max(r.left, q.left), oy = Math.min(r.bottom, q.bottom) - Math.max(r.top, q.top);
          if (ox > 2 && oy > 2) report('LABELS OVERLAP: "' + label + '" and "' + texts[j].textContent.trim().slice(0, 30) + '"');
        }
      });
      // A point's name must sit nearer its own mark than any other version's, or a dense cloud reads it as a neighbour's.
      var mid = function (r) { return [(r.left + r.right) / 2, (r.top + r.bottom) / 2]; }, d2 = function (a, b) { return (a[0] - b[0]) * (a[0] - b[0]) + (a[1] - b[1]) * (a[1] - b[1]); };
      var vm = [].map.call(svg.querySelectorAll('g[data-v]'), function (g) { return { v: g.dataset.v, c: mid(g.getBoundingClientRect()) }; });
      texts.forEach(function (t, i) {
        var own = vm.filter(function (m) { return m.v === t.textContent.trim().split(' ')[0]; })[0];
        if (!own || t.dataset.leader || t.closest('.recharts-cartesian-axis-tick-labels, g[data-v]')) return;  // a leader line joins it to its point
        var c = mid(rects[i]), near = vm.filter(function (m) { return m.v !== own.v && Math.sqrt(d2(m.c, c)) + 3 < Math.sqrt(d2(own.c, c)); })[0];
        if (near) report('LABEL NEARER ANOTHER POINT: "' + own.v + '" sits nearer ' + near.v);
      });
    });
  };
  labels('');
  var bl = window.SNAPSHOT && window.SNAPSHOT.bestLines;
  if (window.SNAPSHOT && !('bestLines' in window.SNAPSHOT)) say('NO BEST LINES: the snapshot has no bestLines key, so the Best checks did not run; collect it again');
  if (bl) {
    var squash = function (x) { return String(x).replace(/\\s+/g, ' ').trim(); };
    var text = squash(document.body.innerText);
    var shown = function (line) {
      for (var i = text.indexOf(line); i >= 0; i = text.indexOf(line, i + 1)) if (!/[A-Za-z0-9_]/.test(text.charAt(i + line.length))) return true;
      return false;
    };
    // The studio says how Best was chosen in one line ("Best = ..."), and names each metric whose own best is another
    // version: the version and the metric (its key or the name the page shows) in one line. Other notes verbatim.
    if (!/Best = /.test(text)) say('MISSING BEST RULE: say in one line how Best was chosen ("Best = ...")');
    var lines = [].map.call(document.querySelectorAll('h1, .headline, li, p'), function (e) { return squash(e.textContent); }), names = window.STUDIO_LABELS || {};
    var swapDash = function (x) { return String(x).replace(/^\\s*[\u2013\u2014]\\s*|\\s*[\u2013\u2014]\\s*$/g, '').replace(/(\\w*\\d)\\s*\u2013\\s*(?=[\u2013\u2212-]?\\w*\\d)/g, '$1 to ').replace(/\\s*[\u2013\u2014]\\s*/g, ', '); };
    var esc = function (x) { return x.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&'); };
    Object.keys(bl.notes || {}).forEach(function (k) {
      var kk = swapDash(k);  // the builder swaps a dash in the note's text, never in the key
      var note = squash(bl.notes[k]), m = /^(\\S+) is best on (.+)$/.exec(note), v = m && new RegExp('(^|[^A-Za-z0-9_])' + esc(m[1]) + '([^A-Za-z0-9_]|$)');
      var pair = m && new RegExp('(^|[^A-Za-z0-9_])' + esc(m[1]) + ' (?:on|does best on|is fastest on) (' + esc(k) + '|' + esc(kk) + (names[k] ? '|' + esc(names[k]) : '') + ')(?=$|[,.;:)]| alone)');
      var ok = m && (m[2] === k || m[2] === kk) ? lines.some(function (l) { return pair.test(l); }) : shown(note);
      if (!ok) say('MISSING BEST NOTE: ' + note.slice(0, 90));
    });
  }
  // The collector's stored-direction warnings ("x is set as higher-is-better on this project; check Settings > Metrics"),
  // whatever the Best state: the snapshot's own list, else bestLines.checks, else the lede's sentences (an older snapshot).
  var snap = window.SNAPSHOT || {}, bl2 = snap.bestLines || null;
  var checks = Array.isArray(snap.directionChecks) ? snap.directionChecks : bl2 ? (bl2.checks || (String(bl2.lede || '').match(/[^.]*? is set as (?:higher|lower)-is-better on this project; check Settings > Metrics\\./g) || [])) : [];
  if (checks.length) {
    var whole = document.body.innerText.replace(/\\s+/g, ' ');
    checks.forEach(function (line) { var l = String(line).replace(/\\s+/g, ' ').trim(); if (whole.indexOf(l) < 0) say('MISSING DIRECTION CHECK (keep it verbatim): ' + l.slice(0, 90)); });
  }
  // What the user and the collector said about this view reaches the page: each correctness mark (with the word), each
  // run left out, and the values Artemis sent as NaN.
  var seen2 = String(document.body.innerText);
  (window.STUDIO_FAILED || []).forEach(function (n) {
    var said = seen2.split('\\n').some(function (l) { return /correctness check/.test(l) && new RegExp('(^|[^A-Za-z0-9])v' + n + '([^0-9]|$)').test(l); });
    if (!said) say('MISSING CORRECTNESS MARK: v' + n + ' failed the user check, and the page does not say so');
  });
  (window.STUDIO_LEFT_OUT || []).forEach(function (r) { var name = r.id ? 'run ' + String(r.id).slice(0, 8) : 'a run with no id'; if (seen2.indexOf(name + ' (' + r.reason) < 0) say('MISSING LEFT-OUT RUN: ' + name); });
  ((window.SNAPSHOT || {}).nonFinite || []).slice(0, 3).forEach(function (n) { if (seen2.indexOf(n) < 0) say('MISSING NON-FINITE NOTE: ' + n); });
  // Then every view behind a control: each card's buttons, menus and legend entries, and the theme, one at a time
  // from the default and back, so a mode that only breaks when chosen is drawn too. Bounded, never recursive.
  var seen = (window.__AR_ERRORS || []).length, steps = [], MAX = 1000;
  var cards = function () { return document.querySelectorAll('.card'); };
  var nameOf = function (card, ci) { var t = card.querySelector('h2'); return (t ? t.textContent : 'card ' + (ci + 1)).trim().slice(0, 50); };
  var pressedIn = function (group) { return [].map.call(group.querySelectorAll('button'), function (b) { return b.getAttribute('aria-pressed') === 'true'; }).indexOf(true); };
  var segSteps = function (group0, find, label, owner) {
    var orig = pressedIn(group0);
    if (orig < 0) { say('WALK: no button is pressed in ' + label + ', so its views were not walked from a default'); return; }
    [].forEach.call(group0.querySelectorAll('button'), function (b, bi) {
      if (b.disabled || bi === orig) return;
      steps.push({ desc: label + ' > ' + b.textContent.trim(), card: owner, go: function () {
        var g = find(), x = g && g.querySelectorAll('button')[bi];
        if (!x) return null;  // the card already failed and shows its message; that error is reported
        x.click();
        return function () { var g = find(); if (g && orig >= 0 && g.querySelectorAll('button')[orig]) g.querySelectorAll('button')[orig].click(); };
      } });
    });
  };
  // The page-wide controls first, the theme and then the rail, so a long per-card walk can never crowd them out; the walk's
  // order changes nothing about what is checked.
  var theme = document.querySelector('.bar .seg[aria-label="Theme"]');
  if (theme) segSteps(theme, function () { return document.querySelector('.bar .seg[aria-label="Theme"]'); }, 'Theme');
  // The rail, as a reader uses it: each click shows that one view alone, so a chart is also checked as it is laid out when
  // revealed. Its undo puts the page back on every view (STUDIO_SHOW_ALL), so the per-card steps after it see every card.
  var railAt = function () { return document.querySelectorAll('nav.rail button.rail-item'); };
  var railOn = [].map.call(railAt(), function (b) { return b.getAttribute('aria-current') === 'true'; }).indexOf(true);
  [].forEach.call(railAt(), function (b, bi) {
    steps.push({ desc: 'Rail > ' + b.textContent.trim(), go: function () {
      var x = railAt()[bi];
      if (!x) return null;
      x.click();
      return function () { var o = railAt()[railOn < 0 ? 0 : railOn]; if (o) o.click(); if (window.STUDIO_SHOW_ALL) window.STUDIO_SHOW_ALL(); };
    } });
  });
  [].forEach.call(cards(), function (card, ci) {
    var name = nameOf(card, ci), at = function () { return cards()[ci]; };
    [].forEach.call(card.querySelectorAll('.seg'), function (seg, gi) { segSteps(seg, function () { return at() && at().querySelectorAll('.seg')[gi]; }, name, at); });
    [].forEach.call(card.querySelectorAll('select'), function (sel, si) {
      var orig = sel.value;
      [].forEach.call(sel.options, function (o) {
        if (o.value === orig) return;
        steps.push({ desc: name + ' > ' + o.textContent.trim(), card: at, go: function () {
          var set = function (v) { var s = at() && at().querySelectorAll('select')[si]; if (s) { s.value = v; s.dispatchEvent(new Event('change', { bubbles: true })); } return !!s; };
          if (!set(o.value)) return null;
          return function () { set(orig); };
        } });
      });
    });
    [].forEach.call(card.querySelectorAll('.legend button'), function (b, li) {
      steps.push({ desc: name + ' > legend ' + b.textContent.trim(), card: at, go: function () {
        var click = function () { var x = at() && at().querySelectorAll('.legend button')[li]; if (x) x.click(); return !!x; };
        if (!click()) return null;
        return click;
      } });
    });
  });
  if (steps.length > MAX) say('WALK CUT SHORT: ' + steps.length + ' views behind controls, only the first ' + MAX + ' were drawn');
  steps = steps.slice(0, MAX);
  var i = 0, wideSaid = 0;
  var finish = function () {
    var d = document.createElement('pre'); d.id = '__ar_probe'; d.textContent = out.join('\\n') || 'OK';
    document.body.appendChild(d);
  };
  var walk = document.createElement('pre'); walk.id = '__ar_walk'; walk.style.display = 'none'; document.body.appendChild(walk);
  var prev = null;  // the step before this one: an error that lands after its settle belongs to it
  var late = function () { var errs = window.__AR_ERRORS || []; for (; seen < errs.length; seen++) say(errs[seen] + ' (after ' + (prev || 'opening the page') + ')'); };
  var next = function () {
    late();  // before this step acts, so its own errors are never mixed with the last one's
    if (i >= steps.length) return finish();
    var st = steps[i++], undo = null;
    walk.textContent = 'step ' + i + ' of ' + steps.length + ' (' + st.desc.slice(0, 60) + ')';
    // A card that already failed shows its own message, which is reported once; its other views are not walked again.
    var owner = st.card && st.card();
    if (owner && owner.querySelector('.err')) return setTimeout(next, 0);
    var before = (window.__AR_ERRORS || []).length;
    try { prev = st.desc; undo = st.go(); if (undo === null && (window.__AR_ERRORS || []).length === before) say('WALK: the control for ' + st.desc + ' was gone, so that view was not drawn'); } catch (e) { say('WALK: could not open ' + st.desc + ': ' + e.message); }
    setTimeout(function () {
      var errs = window.__AR_ERRORS || [];
      for (; seen < errs.length; seen++) say(errs[seen] + ' (after ' + st.desc + ')');
      if (document.documentElement.scrollWidth > window.innerWidth + 1 && !wideSaid) { wideSaid = 1; say('PAGE WIDER THAN THE WINDOW after ' + st.desc + ': ' + document.documentElement.scrollWidth + 'px'); }  // once
      try { labels(st.desc); cardChecks(st.desc); resources(st.desc); } catch (e) { return bail(e); }
      try { if (undo) undo(); } catch (e) { say('WALK: could not undo ' + st.desc + ': ' + e.message); }
      setTimeout(next, 150);
    }, 250);
  };
  next();
  } catch (e) { bail(e); }
}); });
</script>
"""
CATCHER = ('<script>window.__AR_ERRORS=[];window.addEventListener("error",function(e){window.__AR_ERRORS.push("SCRIPT ERROR: "+e.message+" (line "+e.lineno+")")});'
           'window.addEventListener("unhandledrejection",function(e){var r=e.reason;window.__AR_ERRORS.push("UNHANDLED REJECTION: "+(r&&r.message?r.message:String(r)))});</script>')
# Any request the page makes at run time, however it is spelled, other than the fonts it may embed.
NETWORK_TRAP = """<script>(function () {
  var ok = /^(data:|blob:|https:\\/\\/fonts\\.(googleapis|gstatic)\\.com\\/)/;
  var log = function (how, url) { url = String(url && url.url || url); if (!ok.test(url)) window.__AR_ERRORS.push('LIVE FETCH: ' + how + ' ' + url.slice(0, 80)); };
  var f = window.fetch; if (f) window.fetch = function (u) { log('fetch', u); return f.apply(this, arguments); };
  var o = XMLHttpRequest.prototype.open; XMLHttpRequest.prototype.open = function (m, u) { log('XMLHttpRequest', u); return o.apply(this, arguments); };
  if (navigator.sendBeacon) { var b = navigator.sendBeacon.bind(navigator); navigator.sendBeacon = function (u) { log('sendBeacon', u); return b.apply(null, arguments); }; }
  // Logged, then passed through with every argument and the class's own constants (WebSocket.OPEN), so the page behaves as it would.
  ['WebSocket', 'EventSource'].forEach(function (k) { var C = window[k]; if (!C) return; var W = function (u) { log(k, u); return new (Function.prototype.bind.apply(C, [null].concat([].slice.call(arguments))))(); };
    W.prototype = C.prototype; Object.getOwnPropertyNames(C).forEach(function (n) { if (!(n in W)) try { W[n] = C[n]; } catch (e) {} }); window[k] = W; });
})();</script>"""


def static_checks(html: str) -> list[str]:
    problems = []
    if re.search(r"[–—]|&(ndash|mdash|#8211|#8212);", html):
        problems.append("DASH: an en or em dash is in the page; use a comma, colon or 'to'")
    for name in RESERVED:
        if re.search(rf"^\s*(const|let)\s+{name}\s*=", html, re.M):
            problems.append(f"RESERVED NAME: a top-level `{name}` clashes with a browser global and stops the script")
    if re.search(r"monospace|\bPlex Mono\b", html, re.I):
        problems.append("MONOSPACE: the report uses one sans family with tabular figures, no monospace")
    if re.search(r"\bfetch\s*\(|XMLHttpRequest", html):
        problems.append("LIVE FETCH: the page must embed its data, not fetch it")
    if "<title>" not in html[:8192]:
        problems.append("NO <title> in the first 8KB")
    return problems


# The chart libraries the studio template pins, exactly; a new one is a change to review here too.
STUDIO_SCRIPTS = (
    "https://cdnjs.cloudflare.com/ajax/libs/react/18.3.1/umd/react.production.min.js",
    "https://cdnjs.cloudflare.com/ajax/libs/react-dom/18.3.1/umd/react-dom.production.min.js",
    "https://cdnjs.cloudflare.com/ajax/libs/react-is/18.3.1/umd/react-is.production.min.js",
    "https://cdnjs.cloudflare.com/ajax/libs/recharts/3.10.1/Recharts.min.js",
    "https://unpkg.com/htm@3.1.1/dist/htm.umd.js",
)


# A self-contained page (build_studio.py without --cdn): it must load nothing, and link only to its own Artemis.
SELF_CONTAINED = re.compile(r'<meta name="studio-build" content="[^"]*\bself-contained\b')
VENDORED = re.compile(r'<script data-vendor="([^"]+)" data-integrity="([^"]+)">\n(.*?)\n</script>', re.S)
# What a self-contained page may name: its own inline data, a blob it made, or a fragment of itself. A link may also go to the
# snapshot's own Artemis. Anything else (absolute, protocol-relative or relative, which resolves against whatever hosts the
# page) would load from a server. Only literal values are read here; one built at run time is the Chrome check's (the host's CSP).
_SELF = re.compile(r"\s*(?:#|$)")  # a fragment of the page itself
_INLINE = re.compile(r"\s*(?:data:|blob:|#|$)", re.I)  # also inline data: only where HOST_CSP allows it (images, fonts)
# What a page loads as an image: HOST_CSP's img-src lets data: and blob: through; a data: frame, script, link or video it blocks.
IMAGE_ATTRS = {("img", "src"), ("img", "srcset"), ("img", "lowsrc"), ("source", "srcset"), ("input", "src"), ("image", "href"),
               ("image", "xlink:href"), ("feimage", "href"), ("feimage", "xlink:href"), ("video", "poster"), ("body", "background"),
               ("table", "background"), ("td", "background"), ("th", "background")}
# The safety net: any absolute or protocol-relative URL written anywhere in the page (outside the vendored libraries and
# the data). Only the exact SVG, XHTML, XLink and XMLNS namespace names, which load nothing, and the run's own Artemis pass.
ABSOLUTE_URL = re.compile(r"""\b(?:https?|wss?|ftp):\/\/[^\s"'`<>)\\]+""", re.I)
RELATIVE_HOST = re.compile(r"""["'`(=]\s*(//[a-z0-9-]+(?:\.[a-z0-9-]+)+[^\s"'`<>)\\]*)""", re.I)
NAMESPACES = {"http://www.w3.org/2000/svg", "http://www.w3.org/1999/xhtml", "http://www.w3.org/1999/xlink", "http://www.w3.org/2000/xmlns/"}
# SVG attributes that take a CSS url(), as fill="url(#gradient)": only a fragment of the page itself may be named there.
SVG_PAINT = re.compile(r"""(?<![\w-])(fill|stroke|filter|mask|clip-path|marker|marker-start|marker-mid|marker-end)\s*=\s*("[^"]*"|'[^']*')""", re.I)
_TAGS = ("a|area|link|base|meta|script|img|iframe|frame|embed|object|source|track|video|audio|input|form|button|body|table|td|th|"
         "image|use|feimage|svg|picture|portal")
TAG = re.compile(r"<(" + _TAGS + r")(?=[\s/>])((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>", re.I)
ATTR = re.compile(r"""([\w:-]+)\s*=\s*("[^"]*"|'[^']*'|[^\s"'>]+)""")
LOADS = {"src", "srcset", "imagesrcset", "poster", "data", "action", "formaction", "background", "ping", "xlink:href", "manifest", "lowsrc"}
_Q = r"""(?P<q>["'`])(?P<v>.*?)(?<!\\)(?P=q)"""  # a quoted literal, named so it nests in any pattern
PROPERTY = re.compile(r"\.\s*(src|srcset|href|data|action|poster|background|ping)\s*=(?!=)\s*" + _Q, re.I)
SET_ATTRIBUTE = re.compile(r"""setAttribute(?:NS)?\s*\(\s*(?:[^,()]+,\s*)?["']([\w:-]+)["']\s*,\s*""" + _Q, re.I)
NETWORK_API = re.compile(r"\b(?:fetch|importScripts|sendBeacon)\s*\(|\b(?:XMLHttpRequest|WebSocket|WebTransport|EventSource|SharedWorker|Worker|"
                         r"RTCPeerConnection|webkitRTCPeerConnection)\s*\(|\bimport\s*\(|^\s*import\b[^;\n]*?\bfrom\s*[\"']|^\s*import\s*[\"']", re.I | re.M)
NAVIGATION = re.compile(r"\blocation\s*(?:\.\s*(?:href\s*=(?!=)|assign\s*\(|replace\s*\()|=(?!=))|\b(?:window|self|top|parent)\s*\.\s*open\s*\(", re.I)
STYLE = re.compile(r"""<style\b[^>]*>(.*?)</style>|\sstyle\s*=\s*("[^"]*"|'[^']*')""", re.I | re.S)
CSS_URL = re.compile(r"""url\(\s*(["']?)(.*?)\1\s*\)""", re.I)
IMAGE_SET = re.compile(r"image-set\(([^)]*)\)", re.I)
CSS_IMPORT = re.compile(r"@import\b", re.I)


def _built(raw: str) -> bool:
    """A value the page fills in when it runs: a whole htm ${...}, or a string that a + joins inside its quotes, as in
    '<img src="' + u + '">'. A literal with a + or a ${...} in it ("?q=a+", "https://e.com/${x}") is still read."""
    quoted = raw[:1] in "\"'`" and raw[-1:] == raw[:1] and len(raw) > 1
    inner = raw[1:-1] if quoted else raw
    return (not quoted and inner.lstrip().startswith("${")) or bool(re.search(r"""["'`]\s*\+|\+\s*["'`]""", inner))


def _value(raw: str) -> str:
    """An attribute or string value as the browser reads it: quotes off, character references decoded."""
    return html_lib.unescape(raw.strip("\"'`")).strip()


def _srcset_urls(value: str) -> list[str]:
    """Every candidate's URL in a srcset (each candidate's descriptor, such as 2x or 480w, left out)."""
    return [t.rstrip(",") for t in value.split() if not re.fullmatch(r"\d+(?:\.\d+)?[wxh],?", t)]


def offline_checks(page: str, origins: set[str]) -> list[str]:
    """What in a self-contained page, outside its vendored libraries and data, would load from a server or leave the run's Artemis."""
    problems: list[str] = []
    ours = lambda url: any(url == o or url.startswith(o + "/") for o in origins)  # noqa: E731
    def loads(url: str, what: str, image: bool = False) -> None:
        if not (_INLINE if image else _SELF).match(url):
            problems.append(f"NETWORK: {what} at {url[:80]}; a self-contained page loads nothing"
                            + ("" if image or not _INLINE.match(url) else " (the host's policy allows inline data for images only)"))
    def links(url: str, what: str) -> None:  # a click, not a load: inline data (a download) and the run's own Artemis pass
        if not _INLINE.match(url) and not ours(url):
            problems.append(f"EXTERNAL LINK: {what} to {url[:80]}; a self-contained page links only to its own Artemis")
    for tag in TAG.finditer(page):
        name, attrs = tag.group(1).lower(), {a.group(1).lower(): _value(a.group(2)) for a in ATTR.finditer(tag.group(2)) if not _built(a.group(2))}
        if name == "meta" and attrs.get("http-equiv", "").lower() == "refresh":
            problems.append("NETWORK: a meta refresh; a self-contained page never moves itself")
        if name == "base" and "href" in attrs:
            problems.append(f"NETWORK: a <base href> at {attrs['href'][:80]}; a self-contained page sets no base")
        for attr, url in attrs.items():
            image = (name, attr) in IMAGE_ATTRS
            if attr == "srcdoc":  # a page inside the page, held to the same rules
                problems += [f"{p} (inside a <{name}> srcdoc)" for p in offline_checks(url, origins)]
            elif attr in ("srcset", "imagesrcset"):
                for u in _srcset_urls(url):
                    loads(u, f"a <{name}> {attr}", image)
            elif attr in LOADS or (attr in ("href", "xlink:href") and name not in ("a", "area")):
                loads(url, f"a <{name}> {attr}", image)
            elif attr == "href":
                links(url, f"a <{name}> href")
    for m in PROPERTY.finditer(page):  # the element is unknown here: inline data passes, as for an image
        if not _built(m.group("q") + m.group("v") + m.group("q")):
            url = _value(m.group("v"))
            (links if m.group(1).lower() == "href" else lambda u, w: loads(u, w, True))(url, f"a .{m.group(1)} set in script")
    for m in SET_ATTRIBUTE.finditer(page):
        attr, url = m.group(1).lower(), _value(m.group("v"))
        if not _built(m.group("q") + m.group("v") + m.group("q")) and (attr in LOADS or attr == "href"):
            (links if attr == "href" else lambda u, w: loads(u, w, True))(url, f"a {attr} set in script")
    problems += [f"NETWORK: {m.group(0).strip()[:40]}; a self-contained page uses no network call" for m in NETWORK_API.finditer(page)]
    problems += [f"NETWORK: {m.group(0).strip()[:40]}; a self-contained page never navigates" for m in NAVIGATION.finditer(page)]
    for css in (html_lib.unescape(m.group(1) or m.group(2) or "") for m in STYLE.finditer(page)):  # CSS only where CSS is read
        for m in CSS_URL.finditer(css):
            loads(_value(m.group(2)), "a CSS url()", True)
        for m in IMAGE_SET.finditer(css):
            for q in re.finditer(r"""(["'])(.*?)\1""", m.group(1)):
                loads(_value(q.group(2)), "a CSS image-set()", True)
        problems += ["NETWORK: a CSS @import; a self-contained page loads nothing" for _ in CSS_IMPORT.finditer(css)]
    for m in SVG_PAINT.finditer(page):
        if not _built(m.group(2)):
            for u in CSS_URL.finditer(html_lib.unescape(m.group(2)[1:-1])):
                loads(_value(u.group(2)), f"an SVG {m.group(1).lower()} url()")
    text = html_lib.unescape(page)  # the safety net, over the page as written and as its character references read
    named = " ".join(problems)
    for url in [m.group(0) for m in ABSOLUTE_URL.finditer(text)] + [m.group(1) for m in RELATIVE_HOST.finditer(text)]:
        if url not in NAMESPACES and not ours(url) and url[:80] not in named:
            problems.append(f"NETWORK: a URL written in the page, {url[:80]}; a self-contained page names no server but its own Artemis")
            named += " " + url[:80]
    return problems


NOTICE_BLOCK = re.compile(re.escape(NOTICES_TAG) + r"\n(.*?)\n</script>\n?", re.S)


def without_vendored(page: str) -> tuple[str, list[str]]:
    """The page without its inlined libraries and their licence notices, and a problem for each library that is not byte
    for byte a pinned one, or notices that are missing or not the vendored file's text."""
    pinned = [integrity for _, integrity, _ in pinned_libraries()]
    found = VENDORED.findall(page)
    problems = [f"VENDORED SCRIPT: {name} is not the template's pinned copy; rebuild with build_studio.py (without --cdn)"
                for name, integrity, body in found if integrity not in pinned or sri(body.encode("utf-8")) != integrity]
    if [integrity for _, integrity, _ in found] != pinned:  # all of them, once each, in the template's order (React before Recharts)
        problems.append(f"VENDORED SCRIPT: the inline libraries ({', '.join(n for n, _, _ in found) or 'none'}) are not the template's "
                        f"{len(pinned)} pinned ones in order; rebuild with build_studio.py (without --cdn)")
    notices = NOTICE_BLOCK.findall(page)
    if notices != [NOTICES.read_text(encoding="utf-8").rstrip("\n")]:
        problems.append("VENDORED NOTICES: the page must carry assets/vendor/THIRD_PARTY_NOTICES.md once, word for word, beside the "
                        "inline libraries; rebuild with build_studio.py")
    return NOTICE_BLOCK.sub("", VENDORED.sub("", page)), problems


def web_origins(raw: str) -> set[str]:
    """Every snapshot's webOrigin in the embedded data: the Artemis a self-contained page may link to."""
    try:
        data = json.loads(raw)
    except ValueError:
        return set()  # NO DATA says why
    found: set[str] = set()
    def walk(value):
        items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else []
        for k, v in items:
            if k == "webOrigin" and isinstance(v, str):
                if re.fullmatch(r"https://[^/\s]+", v.rstrip("/")):  # a bare https origin, as the collector stores it; anything else names nothing
                    found.add(v.rstrip("/"))
            else:
                walk(v)
    walk(data)
    return found



# The policy a host frames an agent's page with: inline script and style, data: and blob: images, data: fonts, and nothing
# else. A self-contained page is drawn under it, and anything it blocks, however the page asked, fails the check.
HOST_CSP = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:"
CSP_TRAP = (f'<meta http-equiv="Content-Security-Policy" content="{HOST_CSP}">'
            '<script>window.__AR_CSP=[];document.addEventListener("securitypolicyviolation",function(e){'
            'window.__AR_CSP.push("CSP: the host would block "+e.effectiveDirective+" "+String(e.blockedURI).slice(0,80))});</script>')


def studio_probe() -> str:
    return STUDIO_PROBE.replace("__STUDIO_SCRIPTS__", json.dumps(list(STUDIO_SCRIPTS)))


def studio_static_checks(html: str) -> list[str]:
    # A dash in the collected data (an AI-written experiment title, say) is named by its field; the builder swaps them.
    data = re.search(r'(<script type="application/json" id="studio-data">)(.*?)(</script>)', html, re.S)
    page = html[:data.start(2)] + html[data.end(2):] if data else html
    problems = []
    if SELF_CONTAINED.search(html):
        page, vendored = without_vendored(page)  # checked by their pinned hash, not by what they contain
        problems += vendored + offline_checks(page, web_origins(data.group(2) if data else ""))
    problems += [p for p in static_checks(page) if not p.startswith("LIVE FETCH")]
    if data and dashed_text(data.group(2)):
        problems.append(f"DASH IN DATA: an en or em dash in {dashed_text(data.group(2))}; rebuild with build_studio.py, which swaps them")
    if "XMLHttpRequest" in page:  # the template, not the collected data: a run about fetch() is not a fetch
        problems.append("LIVE FETCH: the page must embed its data, not fetch it")
    start, end = page.find("function exportFonts()"), page.find("function withFonts(")
    if start < 0 or end <= start:
        problems.append("LIVE FETCH: the font loader is not where the check expects (exportFonts before withFonts)")
    for match in re.finditer(r"\bfetch\s*\(\s*", page):
        arg = page[match.end():match.end() + 40]
        fonts = arg.startswith('"https://fonts.googleapis.com/') or (arg.startswith("url)") and 0 <= start < match.start() < end)
        if not fonts:
            problems.append("LIVE FETCH: only the SVG download's Google Fonts may be fetched; embed the data")
    if "__STUDIO_DATA__" in html or "__TITLE__" in html or "__STUDIO_CORE__" in html:
        problems.append("NOT BUILT: run build_studio.py; the template's placeholders are still in the page")
    else:
        try:
            if not studio_views(html):
                problems.append("NO DATA: the page holds no snapshot to draw")
        except ValueError as error:
            problems.append(f"NO DATA: {error}")
    return problems


def dashed_text(raw: str) -> str | None:
    """The first text field of the embedded data with an en or em dash in it, by name; None if there is none."""
    try:
        data = json.loads(raw)
    except ValueError:
        return None  # NO DATA says why
    def walk(value, field):
        if isinstance(value, str):
            return field if not IDENTIFIERS.search(field) and re.search("[\u2013\u2014]", value) else None
        items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else []
        return next((hit for k, v in items if (hit := walk(v, k if isinstance(k, str) else field))), None)
    return walk(data, "")


def _not_json(name: str) -> None:
    raise ValueError(f"{name} is not JSON, so the browser cannot read it")


def studio_views(html: str) -> list[tuple[str, int]]:
    """Every (dataset id, session index) the studio can show; ValueError says why the data is unreadable."""
    match = re.search(r'<script type="application/json" id="studio-data">(.*?)</script>', html, re.S)
    if not match:
        raise ValueError("no studio-data block in the page")
    try:
        # Parsed as the browser's JSON.parse sees it: build_studio.py writes "<" as \u003c, which is valid JSON.
        data = json.loads(match.group(1), parse_constant=_not_json)
    except ValueError as error:
        raise ValueError(f"studio-data does not parse: {error}") from None
    views = []
    for n, ds in enumerate(data.get("datasets") or [] if isinstance(data, dict) else [], 1):
        if not isinstance(ds, dict) or not ds.get("id"):
            raise ValueError(f"dataset {n} in studio-data has no id")
        views += [(ds["id"], i) for i in range(len(ds.get("sessions") or [None]))]
    # A one-card page (build_studio.py --only) draws only the first snapshot's first session, so that is all it shows.
    return views[:1] if isinstance(data, dict) and data.get("only") else views


def find_chrome() -> str | None:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        path = shutil.which(name)
        if path:
            return path
    mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    return mac if os.path.exists(mac) else None


def chrome_env(tmp: str | Path) -> dict[str, str]:
    """Chrome's environment with TMPDIR inside a run's own temporary folder: each launch leaves copies of its built-in
    extensions in TMPDIR, so they go when the folder does, never piling up in /tmp."""
    return {**os.environ, "TMPDIR": str(tmp)}


def chrome_tmp() -> tempfile.TemporaryDirectory:
    """A temporary folder for one Chrome launch, short enough for Chrome's profile socket (a Unix socket path is at most
    about 107 bytes). A long TMPDIR, as Claude Code sets one, makes Chrome fail with "Socket path too long", so then /tmp."""
    base = tempfile.gettempdir()
    short = "/tmp" if len(base) > 40 and os.path.isdir("/tmp") and os.access("/tmp", os.W_OK) else None
    return tempfile.TemporaryDirectory(prefix="ar-", dir=short)


#: Virtual time for one studio render: the studio probe walks every control on every view (all are mounted), so it needs far
#: more than a plain page. Tests that run the studio probe use this too.
STUDIO_BUDGET = 450000


def run_chrome(cmd: list[str], env: dict[str, str], timeout: int, text: bool = False) -> subprocess.CompletedProcess:
    """Run Chrome in its own process group, so a timeout kills its renderers and helpers too, not only the browser."""
    kw = {"text": True, "encoding": "utf-8", "errors": "replace"} if text else {}
    with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, **kw) as proc:
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def probe_page(page_html: str, chrome: str, budget: int, where: str) -> list[str]:
    """Render one page headlessly and return its probe's lines; a crash or timeout is a RENDER line with the detail."""
    with chrome_tmp() as tmp:
        page = Path(tmp) / "probe.html"
        try:
            page.write_text(page_html, encoding="utf-8")
            result = run_chrome(
                [chrome, "--headless=new", "--disable-gpu", "--no-sandbox", f"--user-data-dir={Path(tmp) / 'profile'}",
                 "--window-size=1000,900", f"--virtual-time-budget={budget}", "--dump-dom", page.as_uri()],
                chrome_env(tmp), 300, text=True,
            )
        except subprocess.TimeoutExpired:
            return [f"RENDER: the page timed out after 300 s {where}"]
        except OSError as error:  # a full disk, or a Chrome that will not start
            return [f"RENDER: could not run Chrome {where}: {error}"]
    match = re.search(r'<pre id="__ar_probe">(.*?)</pre>', result.stdout, re.S)
    if not match:
        # The cause, when there is one: the page's own failure message as drawn, never a message its scripts merely contain
        # (the studio's script holds its "did not load" text), else Chrome's last words, else the probe ran out of time.
        drawn = re.sub(r"<script\b[^>]*>[\s\S]*?</script>|<style\b[^>]*>[\s\S]*?</style>", "", result.stdout, flags=re.I)
        said = re.search(r'class="err">([^<]{1,160})<', drawn)
        tail = result.stderr.strip()[-200:]
        walked = re.search(r'<pre id="__ar_walk"[^>]*>([^<]{1,120})</pre>', result.stdout)  # how far the studio walk got
        at = f", walk at {html_lib.unescape(walked.group(1))}" if walked else ""
        detail = (f": the page says {said.group(1).strip()!r}{at}" if said else f" (Chrome exit {result.returncode}: {tail})" if result.returncode
                  else ": it timed out before the probe finished" + at
                  + (f" (Chrome said: {tail})" if tail else ""))  # e.g. "Socket path too long"
        return [f"RENDER: the page did not finish rendering {where}{detail}"]
    text = html_lib.unescape(match.group(1)).strip()  # once, so a probe line about "&lt;b&gt;" keeps its text
    return [] if text == "OK" else text.splitlines()


def with_probe(html: str, before: str, probe: str) -> str:
    """The catcher and traps go first, after any doctype, so the page stays in standards mode."""
    doctype = re.match(r"\s*<!doctype html>\s*", html, re.I)
    head = doctype.group(0) if doctype else ""
    return head + CATCHER + NETWORK_TRAP + before + html[len(head):] + probe


def render_checks(html: str, chrome: str, before: str = "", probe: str = PROBE, budget: int = 4000) -> list[str]:
    return probe_page(with_probe(html, before, probe), chrome, budget, "in headless Chrome")


def studio_render_checks(html: str, chrome: str) -> list[str]:
    problems = []
    try:
        views = studio_views(html)
    except ValueError:
        return []  # the static checks already say why
    for dataset, session in views:
        # "<" escaped so an id can never close the script element it sits in.
        # "more": draw every rail view at once, so every card is checked.
        start = json.dumps({"dataset": dataset, "session": session, "more": True}).replace("<", "\\u003c")
        view = json.dumps(f"{dataset}, session {session + 1}").replace("<", "\\u003c")
        before = (CSP_TRAP if SELF_CONTAINED.search(html) else "") + f"<script>window.__STUDIO_START={start};window.__STUDIO_VIEW={view};</script>"
        problems += render_checks(html, chrome, before, studio_probe(), STUDIO_BUDGET)
        problems += phone_checks(html, chrome, before)
    return problems


PHONE = """<!doctype html><body style="margin:0"><iframe id="f" style="width:390px;height:900px;border:0"></iframe>
<script>
var f = document.getElementById('f');
f.srcdoc = __PAGE__;
var tries = 0, wait = setInterval(function () {
  var p = f.contentDocument && f.contentDocument.getElementById('__ar_probe');
  if (!p && ++tries < 4400) return;  // 440 s: inside the 450 s budget, so this frame says how far the walk got
  clearInterval(wait);
  var w = f.contentDocument && f.contentDocument.getElementById('__ar_walk');
  var d = document.createElement('pre'); d.id = '__ar_probe';
  d.textContent = p ? p.textContent : 'RENDER: the page did not finish rendering at 390px' + (w && w.textContent ? ', walk at ' + w.textContent : '');
  document.body.appendChild(d);
}, 100);
</script>"""


def phone_checks(html: str, chrome: str, before: str) -> list[str]:
    """The same probe in a 390px frame, as on a phone; headless Chrome will not open a window under 500px."""
    # "<" as \u003c keeps the page's own </script> and <!-- from ending this script.
    outer = PHONE.replace("__PAGE__", json.dumps(with_probe(html, before, studio_probe())).replace("<", "\\u003c"))
    return probe_page(outer, chrome, STUDIO_BUDGET, "at 390px")


def screenshots(html: str, chrome: str, out: Path) -> tuple[list[Path], list[str]]:
    """The page as a reader sees it, for the look before hand-over: desktop (1280px) and phone (390px, in a frame), every rail view
    shown. Returns the shots written this run and a FAIL SHOT line for each one Chrome did not write."""
    start = "<script>window.__STUDIO_START=" + json.dumps({"more": True}) + ";</script>"
    page = with_probe(html, start, "")
    phone = '<!doctype html><body style="margin:0"><iframe style="width:390px;height:6000px;border:0" srcdoc="' + html_lib.escape(page, quote=True) + '"></iframe>'
    out.mkdir(parents=True, exist_ok=True)
    written, problems = [], []
    for name, doc, width in (("studio-desktop.png", page, 1280), ("studio-phone.png", phone, 600)):
        png = out / name
        png.unlink(missing_ok=True)  # a shot left from an earlier run is never reported as this one
        with chrome_tmp() as tmp:
            src = Path(tmp) / "shot.html"
            src.write_text(doc, encoding="utf-8")
            try:
                result = run_chrome([chrome, "--headless=new", "--force-prefers-reduced-motion", "--disable-gpu", "--no-sandbox", f"--user-data-dir={Path(tmp) / 'profile'}",
                                     f"--window-size={width},6000", "--virtual-time-budget=10000", f"--screenshot={png}", src.as_uri()],
                                    chrome_env(tmp), 120)
                why = None if png.exists() else f"Chrome exit {result.returncode}"
            except subprocess.TimeoutExpired:
                why = "Chrome timed out after 120 s"
            except OSError as error:
                why = f"could not run Chrome: {error}"
        if why:
            problems.append(f"SHOT: {name} not written ({why})")
        else:
            written.append(png)
    return written, problems


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    if "-h" in args or "--help" in args:
        print(__doc__)
        return 0
    studio = "--studio" in args
    if studio:
        args.remove("--studio")
    shots = None
    if "--shots" in args:
        i = args.index("--shots")
        if i + 1 >= len(args):
            print("check_report.py: --shots needs a folder", file=sys.stderr)
            return 2
        shots = Path(args.pop(i + 1))
        args.pop(i)
    if len(args) != 1 or (shots and not studio):
        print("usage: check_report.py [--studio [--shots DIR]] page.html", file=sys.stderr)
        return 2
    try:
        html = Path(args[0]).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        print(f"check_report.py: {error}", file=sys.stderr)
        return 2
    problems = studio_static_checks(html) if studio else static_checks(html)
    chrome = find_chrome()
    if chrome:
        problems += studio_render_checks(html, chrome) if studio else render_checks(html, chrome)
    elif studio:
        # The studio's checks are mostly rendered ones, so a static pass alone is not a pass.
        problems.append("NOT RENDERED: no Chrome or Chromium found, so only the static checks ran; install one and run again")
    else:
        print("note: no Chrome or Chromium found, so only static checks ran; open the page and look at it")
    if shots and chrome:
        written, missing = screenshots(html, chrome, shots)
        problems += missing
    for p in problems:
        print("FAIL", p)
    if shots and chrome:
        for png in written:
            print("shot", png)
    print("OK" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
