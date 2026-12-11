# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""The six themes' floors, read from the page's own theme blocks in lunete/static/index.html.

A port of the token checks in the design board's check/theme-check.mjs: text, muted text, the accent and each status
tone at 4.5:1 or better on the backgrounds they sit on, control borders at 3:1, no accent within 30 degrees of hue of
the AI violet, motion between 80 and 250 ms and rising with no overshoot, a pop-up step of 800 ms with no empty moment.
Higher contrast is computed by tools/theme_contrast.py; these tests check its floors (muted 7:1, control borders 4.5:1)
on what the page has, that it moved lightness alone, and that the page's blocks are what the tool writes now.
Standard library only, like the rest of the suite. A failure names the theme, the token, the background and the ratio.
"""
import importlib.util
import unittest
from pathlib import Path

from lunete.settings import THEMES

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("theme_contrast", ROOT / "tools" / "theme_contrast.py")
tc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tc)

# Lunete's own colours (the board has no token for them). All are drawn as text: file kinds and command strings,
# asset files, the alert severities.
OWN = ("docs", "web", "script", "str", "asset", "sev-critical", "sev-high", "sev-medium", "sev-info")
# Those that fall short on a background today: (theme, token, background). They are Lunete's earlier values, kept
# as they are until Alex picks new ones, so the gap stays visible here instead of being changed quietly. The test
# fails on any other shortfall, and also when one of these clears the floor (take it off the list then).
#   light --script #5C940D: 3.38 on graphite bg #F4F5F7, 3.69 on #FFFFFF, 3.27 / 3.53 on ledger bg / surface, 3.36 on tide bg
#   light --docs #8A6A1F: 4.47 on ledger bg #F3F1EC
KNOWN_SHORT = {
    ("graphite-light", "script", "bg"), ("graphite-light", "script", "surface"),
    ("ledger-light", "script", "bg"), ("ledger-light", "script", "surface"), ("ledger-light", "docs", "bg"),
    ("tide-light", "script", "bg"), ("tide-light", "script", "surface"),
}


def _pair(theme_id: str, tone: str, tone_hex: str, ground: str, ground_hex: str, floor: float) -> str | None:
    r = tc.contrast(tone_hex, ground_hex)
    return None if r >= floor else f"{theme_id}: --{tone} {tone_hex} on --{ground} {ground_hex} is {r:.2f}:1 ({floor}:1 needed)"


class ThemeFloors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = tc.INDEX.read_bytes().decode("utf-8")
        cls.themes = tc.themes(cls.html)

    def check(self, problems: list, what: str = "below the floor") -> None:
        problems = [p for p in problems if p]
        if problems:
            self.fail(f"{len(problems)} {what}:\n" + "\n".join(problems))

    def test_six_themes_three_families_light_and_dark(self):
        self.assertEqual(sorted(self.themes), sorted(f"{f}-{m}" for f in THEMES for m in ("light", "dark")))

    def test_text_tones_clear_4_5_on_their_backgrounds(self):
        self.check([_pair(i, tone, t[tone], g, t[g], tc.TEXT_FLOOR) for i, t in self.themes.items() for tone, g in tc.text_pairs(t)])

    def test_control_borders_clear_3_on_every_background(self):
        self.check([_pair(i, "control", t["control"], g, t[g], tc.CONTROL_FLOOR) for i, t in self.themes.items() for g in tc.CONTROL_GROUNDS])

    def test_no_accent_near_the_ai_violet(self):
        problems = []
        for i, t in self.themes.items():
            _, chroma, hue = tc.oklch(t["accent"])
            gap = tc.hue_gap(hue, tc.AI_VIOLET_HUE)
            if chroma >= tc.GREY_CHROMA and gap < tc.ACCENT_HUE_GAP:  # a grey accent has no hue to confuse
                problems.append(f"{i}: --accent {t['accent']} sits {gap:.0f} degrees of hue from the AI violet ({tc.ACCENT_HUE_GAP} needed)")
        self.check(problems, "too near the AI violet")

    def test_motion_within_80_to_250_ms_rising_without_overshoot(self):
        problems = []
        for i, t in self.themes.items():
            d = [tc.ms(t[k]) for k in ("t-micro", "t-std", "t-large")]
            if any(v < tc.MOTION_MIN or v > tc.MOTION_MAX for v in d):
                problems.append(f"{i}: a duration is outside {tc.MOTION_MIN}-{tc.MOTION_MAX} ms: {d}")
            if not d[0] < d[1] < d[2]:
                problems.append(f"{i}: micro, standard and large are not rising: {d}")
            _, y1, _, y2 = tc.bezier(t["ease"])
            if not (0 <= y1 <= 1 and 0 <= y2 <= 1):
                problems.append(f"{i}: --ease {t['ease']} overshoots (y control points outside 0-1)")
        self.check(problems, "motion problems")

    def test_a_popup_step_is_800_ms_with_no_empty_moment(self):
        problems = []
        for i, t in self.themes.items():
            hold, out, in_, std = (tc.ms(t[k]) for k in ("t-hold", "t-win-out", "t-win", "t-std"))
            if hold + out + in_ != tc.POPUP_STEP:
                problems.append(f"{i}: hold {hold} + out {out} + in {in_} is {hold + out + in_} ms ({tc.POPUP_STEP} needed)")
            if not (out >= tc.WIN_MIN and in_ <= tc.WIN_MAX and out < in_ and in_ > std and hold <= tc.MOTION_MAX):
                problems.append(f"{i}: the pop-up should fade out ({out} ms, at least {tc.WIN_MIN}) then in ({in_} ms, at most {tc.WIN_MAX}, "
                                f"longer than out and than the controls' {std} ms), holding at most {tc.MOTION_MAX} ms ({hold})")
            gaps = sorted(k for k in t if "gap" in k)
            if gaps:
                problems.append(f"{i}: an empty moment between fade out and fade in: --{', --'.join(gaps)}")
            if not tc.px(t["radius-win"]) > tc.px(t["radius"]):
                problems.append(f"{i}: pop-up corners ({t['radius-win']}) should be rounder than cards ({t['radius']})")
        self.check(problems, "pop-up problems")

    def test_lunete_own_colours_as_text(self):
        short, problems = set(), []
        for i, t in self.themes.items():
            own = tc.lunete_colours(self.html, i, OWN)
            for name in OWN:
                for g in ("bg", "surface"):
                    p = _pair(i, name, own[name], g, t[g], tc.TEXT_FLOOR)
                    if p:
                        short.add((i, name, g))
                        if (i, name, g) not in KNOWN_SHORT:
                            problems.append(p)
        problems += [f"{i}: --{name} on --{g} now clears {tc.TEXT_FLOOR}:1; take it off KNOWN_SHORT" for i, name, g in sorted(KNOWN_SHORT - short)]
        self.check(problems, "below the floor or off the KNOWN_SHORT list")

    # ------------------------------------------------------------- higher contrast

    def test_higher_contrast_blocks_are_what_the_tool_writes(self):
        page = self.html[self.html.index(tc.BEGIN):self.html.index(tc.END) + len(tc.END)]
        self.maxDiff = None
        self.assertEqual(page, tc.render(self.themes),
                         "the higher-contrast blocks in index.html are out of date or edited by hand: run python3 tools/theme_contrast.py")

    def test_higher_contrast_reaches_7_for_muted_and_4_5_for_control_borders(self):
        more = tc.more_blocks(self.html)
        self.assertEqual(sorted(more), sorted(self.themes))
        problems = []
        for i, t in self.themes.items():
            self.assertEqual(sorted(more[i]), ["control", "muted"], f"{i}: higher contrast should change --muted and --control only")
            problems += [_pair(f"{i} (higher contrast)", "muted", more[i]["muted"], g, t[g], tc.MORE["muted"]) for g in tc.MUTED_GROUNDS]
            problems += [_pair(f"{i} (higher contrast)", "control", more[i]["control"], g, t[g], tc.MORE["control"]) for g in tc.CONTROL_GROUNDS]
        self.check(problems)

    def test_higher_contrast_moves_lightness_alone(self):
        # Chroma and hue stay, up to the rounding to #RRGGBB (a step of 1 in 255 turns the hue of a near-grey by a few degrees).
        more, problems = tc.more_blocks(self.html), []
        for i, t in self.themes.items():
            for k in ("muted", "control"):
                (l0, c0, h0), (l1, c1, h1) = tc.oklch(t[k]), tc.oklch(more[i][k])
                darker = i.endswith("-light")
                if (l1 > l0) if darker else (l1 < l0):
                    problems.append(f"{i}: higher-contrast --{k} {more[i][k]} went {'lighter' if darker else 'darker'} than {t[k]}")
                if abs(c1 - c0) > 0.002 or (c0 > 0.01 and tc.hue_gap(h0, h1) > 4):
                    problems.append(f"{i}: higher-contrast --{k} {more[i][k]} changed chroma ({c0:.3f} to {c1:.3f}) or hue ({h0:.0f} to {h1:.0f}) of {t[k]}")
        self.check(problems, "moved more than lightness")


class ColourMaths(unittest.TestCase):
    """The maths against known values, so a slip in a matrix can't make every floor pass."""

    def test_wcag_contrast(self):
        self.assertAlmostEqual(tc.contrast("#000000", "#FFFFFF"), 21.0, places=6)
        self.assertAlmostEqual(tc.contrast("#777777", "#FFFFFF"), 4.48, places=2)
        self.assertEqual(tc.contrast("#5B6370", "#ECEEF2"), tc.contrast("#ECEEF2", "#5B6370"))

    def test_oklab_reference_values(self):
        # Björn Ottosson's published values: white is L 1 with no chroma; sRGB red is L 0.628, C 0.258, h 29.2.
        L, C, _ = tc.oklch("#FFFFFF")
        self.assertAlmostEqual(L, 1.0, places=3)
        self.assertLess(C, 1e-3)
        L, C, h = tc.oklch("#FF0000")
        self.assertAlmostEqual(L, 0.628, places=3)
        self.assertAlmostEqual(C, 0.2577, places=3)
        self.assertAlmostEqual(h, 29.23, places=1)

    def test_oklch_round_trip_and_gamut(self):
        for hex_ in ("#5B6370", "#2B55C9", "#E36358", "#0C1416"):
            self.assertEqual(tc.hex_from_oklch(*tc.oklch(hex_)), hex_)
        self.assertIsNone(tc.hex_from_oklch(0.9, 0.3, 140))  # far outside sRGB: refused, not clipped

    def test_color_mix_in_oklab(self):
        self.assertEqual(tc.resolve("color-mix(in oklab, var(--a) 50%, var(--a))", {"a": "#985D00"}), "#985D00")
        self.assertEqual(tc.resolve("color-mix(in oklab, #000000 50%, #FFFFFF)", {}), tc.hex_from_oklab(0.5, 0, 0))


if __name__ == "__main__":
    unittest.main()
