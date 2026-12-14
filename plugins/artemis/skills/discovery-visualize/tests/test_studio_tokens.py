#!/usr/bin/env python3
"""The chart studio's colours name artemis-ui's semantic tokens wherever they are the same colour, in light and dark.

Read from the template's four token blocks (light, dark by preference, dark by toggle, print); no browser needed.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

import build_studio  # noqa: E402

# artemis-ui develop e0ba8a5cd, src/styles.css: --color-base-<name>, light then dark. A change there is a change here.
TOKENS = {
    "foreground": ("#020617", "#f8fafc"),
    "border": ("#e2e8f0", "#e2e8f026"),
    "primary": ("#6350dc", "#7b66ff"),
    "destructive": ("#fb4a38", "#fb6151"),
    "warning": ("#d97706", "#fbbf24"),
    "popover": ("#ffffff", "#1e293b"),
    "muted": ("#f1f5f9", "#1e293b"),
    "muted-foreground": ("#64748b", "#94a3b8"),
}
# The studio's colours that differ from the token for the same role, on purpose (the template says why): the UI's values.
DIFFERS = {"--bg": ("#ffffff", "#020617"), "--card": ("#ffffff", "#0f172a"), "--text-2": ("#64748b", "#94a3b8"), "--better": ("#14b8a6", "#5eead4")}


def blocks() -> dict[str, dict[str, str]]:
    html = build_studio.TEMPLATE.read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", html[html.index("<style>"):html.index("</style>")], flags=re.S)

    def body(selector: str) -> dict[str, str]:
        i = css.index(selector) + len(selector)
        j, depth = i, 1
        while depth:
            j += 1
            depth += {"{": 1, "}": -1}.get(css[j], 0)
        return {m.group(1): m.group(2).strip() for m in re.finditer(r"(--[\w-]+):\s*([^;]+);", css[i:j])}

    return {"light": body(":root {"), "media": body(':root:not([data-theme="light"]) {'), "dark": body(':root[data-theme="dark"] {'),
            "print": body(':root, :root[data-theme="dark"] {')}


def resolved(var: str, *layers: dict[str, str]) -> str | None:
    """A variable's value as the browser computes it: the last layer that sets it, var() followed."""
    for layer in reversed(layers):
        if var in layer:
            ref = re.fullmatch(r"var\((--[\w-]+)\)", layer[var])
            return resolved(ref.group(1), *layers) if ref else layer[var]
    return None


class TokenLayerTests(unittest.TestCase):
    def test_the_layer_holds_artemis_uis_tokens_in_every_block(self) -> None:
        b = blocks()
        for name, (light, dark) in TOKENS.items():
            with self.subTest(name):
                self.assertEqual((b["light"]["--ar-" + name], b["print"]["--ar-" + name]), (light, light))
                self.assertEqual((b["media"]["--ar-" + name], b["dark"]["--ar-" + name]), (dark, dark))
        self.assertEqual({k for k in b["light"] if k.startswith("--ar-")}, {"--ar-" + n for n in TOKENS})

    def test_a_studio_colour_equal_to_a_token_in_both_themes_names_it(self) -> None:
        b, pairs = blocks(), {v: n for n, v in TOKENS.items()}
        names = [k for k in b["light"] if not k.startswith("--ar-") and re.fullmatch(r"#[0-9a-f]{6,8}", resolved(k, b["light"]) or "")]
        named = 0
        for var in names:
            token = pairs.get((resolved(var, b["light"]) or "", resolved(var, b["light"], b["dark"]) or ""))
            if token:
                with self.subTest(var):
                    self.assertEqual(b["light"][var], f"var(--ar-{token})")
                    self.assertEqual(b["print"][var], f"var(--ar-{token})")
                    self.assertNotIn(var, b["dark"], "the dark blocks set the token, not the name")
                    self.assertNotIn(var, b["media"])
                    named += 1
        self.assertEqual(named, 11, "fg, line, grid, accent, worse, down, noise, eq, popover, subtle and neutral")

    def test_dark_by_preference_and_by_toggle_are_the_same_colours(self) -> None:
        b = blocks()
        self.assertEqual(b["media"], b["dark"])

    def test_the_colours_that_differ_from_artemis_ui_are_the_four_on_purpose(self) -> None:
        b = blocks()
        for var, ui in DIFFERS.items():
            with self.subTest(var):
                studio = (resolved(var, b["light"]), resolved(var, b["light"], b["dark"]))
                self.assertNotEqual(studio, ui, f"{var} now matches artemis-ui: point it at the token and drop it from DIFFERS")
                self.assertTrue(re.fullmatch(r"#[0-9a-f]{6}", b["light"][var]), "kept as its own value, not a token")


if __name__ == "__main__":
    unittest.main()
