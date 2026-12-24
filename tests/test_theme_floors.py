# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Dawn and Dusk's floors, read from what the page has: the theme blocks in lunete/static/index.html and the
brightness table in lunete/static/brightness.js.

Text, muted text, the accent, each status tone and Lunete's own text colours at 4.5:1 or better on the backgrounds
they sit on, the main button's label on the accent at 4.5:1, control borders at 3:1, panels and wells apart from the
background, at every brightness position from 0 to 100 with Higher contrast off and on (muted 7:1 and control borders
4.5:1 when on). Also: no accent within 30 degrees of hue of the AI violet; the rose accent further from the danger red
than the warning is, under typical vision and protan, deutan and tritan simulation; motion between 80 and 250 ms and
rising with no overshoot; a pop-up step of 800 ms with no empty moment; and both files are what
tools/theme_contrast.py writes now. Standard library only. A failure names the theme, position, token, background and
ratio.
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("theme_contrast", ROOT / "tools" / "theme_contrast.py")
tc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tc)

SEV = ("sev-critical", "sev-high", "sev-medium", "sev-info", "asset")   # drawn as text; worked out from the tones


class ThemeFloors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = tc.INDEX.read_bytes().decode("utf-8")
        cls.themes = tc.themes(cls.html)
        cls.more = tc.more_blocks(cls.html)
        cls.table = tc.page_table(tc.TABLE.read_bytes().decode("utf-8")) if tc.TABLE.exists() else {}

    def check(self, problems: list, what: str = "below the floor") -> None:
        problems = [p for p in problems if p]
        if problems:
            self.fail(f"{len(problems)} {what}:\n" + "\n".join(problems[:40]))

    def position(self, mode: str, p: int) -> dict[str, str]:
        """The page's colours in one theme at brightness p: its block, with every token the table moves."""
        return {**self.themes[mode], **{k: v[p] for k, v in self.table[mode].items()}}

    def test_one_pair_dawn_and_dusk(self):
        self.assertEqual(sorted(self.themes), ["dawn", "dusk"])
        self.assertEqual(sorted(self.more), ["dawn", "dusk"])

    def test_the_page_has_what_the_tool_writes(self):
        all_ends = {m: tc.ends(m) for m in tc.MODES}
        page = self.html[self.html.index(tc.BEGIN):self.html.index(tc.END) + len(tc.END)]
        self.maxDiff = None
        self.assertEqual(page, tc.render(all_ends), "index.html's theme colours are out of date or edited by hand: run python3 tools/theme_contrast.py")
        self.assertEqual(tc.TABLE.read_bytes().decode("utf-8"), tc.render_table(all_ends),
                         "brightness.js is out of date or edited by hand: run python3 tools/theme_contrast.py")

    def test_every_brightness_position_keeps_the_floors(self):
        problems, failing = [], {}
        for mode in tc.MODES:
            self.assertEqual({len(v) for k, v in self.table[mode].items()}, {101}, f"{mode}: the table needs 101 positions per token")
            for more in (False, True):
                bad = 0
                for p in range(101):
                    t = self.position(mode, p)
                    floors = dict(tc.MORE) if more else {}
                    if more:
                        t.update(self.more[mode])
                    found = tc.problems(t, f"{mode} {p}%{' higher contrast' if more else ''}")
                    found += [f"{mode} {p}% higher contrast: --muted on --{g} is {tc.contrast(t['muted'], t[g]):.2f}:1 (7:1 needed)"
                              for g in tc.MUTED_GROUNDS if more and tc.contrast(t["muted"], t[g]) < floors["muted"]]
                    found += [f"{mode} {p}% higher contrast: --control on --{g} is {tc.contrast(t['control'], t[g]):.2f}:1 (4.5:1 needed)"
                              for g in tc.CONTROL_GROUNDS if more and tc.contrast(t["control"], t[g]) < floors["control"]]
                    bad += bool(found)
                    problems += found
                failing[(mode, more)] = bad
        self.check(problems, f"below a floor (failing positions of 101: {failing})")

    def test_standard_is_50_and_the_ends_move_away_from_it(self):
        for mode in tc.MODES:
            self.assertEqual({k: self.table[mode][k][50] for k in tc.MOVE}, {k: self.themes[mode][k] for k in tc.MOVE})
            L = [tc.oklch(self.table[mode]["bg"][p])[0] for p in range(101)]
            self.assertTrue(all(a <= b for a, b in zip(L, L[1:], strict=False)), f"{mode}: the background should brighten steadily from 0 to 100")
            self.assertLess(L[0], L[50], f"{mode}: 0% should be dimmer than standard")
            self.assertLess(L[50], L[100], f"{mode}: 100% should be brighter than standard")

    def test_control_borders_move_with_brightness_only_as_far_as_3_to_1_needs(self):
        # Alex, 19 Dec 2026 ("Lift edges"): the borders of controls follow the slider, so they no longer set Dusk's top.
        for mode in tc.MODES:
            col = self.table[mode].get("control")
            self.assertIsNotNone(col, f"{mode}: brightness.js should carry --control")
            self.assertEqual(col[50], self.themes[mode]["control"], f"{mode}: at 50% the border is the theme's own")
            base_L = tc.oklch(self.themes[mode]["control"])[0]
            for p in range(101):
                t = self.position(mode, p)
                L, C, h = tc.oklch(t["control"])
                if t["control"] == self.themes[mode]["control"]:
                    continue
                nearer = tc.hex_from_oklch(L + (0.004 if base_L > L else -0.004), C, h)
                self.assertLess(min(tc.contrast(nearer, t[g]) for g in tc.CONTROL_GROUNDS), tc.CONTROL_FLOOR,
                                f"{mode} {p}%: --control {t['control']} moved further from {self.themes[mode]['control']} than 3:1 needs")

    def test_the_slider_ends_are_not_set_by_control_borders(self):
        for mode in tc.MODES:
            e = tc.ends(mode)
            for side, probe in (("Dimmer", 0), ("Brighter", 100)):
                if e[side] >= tc.END_CAP:
                    continue
                past = tc.problems(tc.at(mode, probe, {side: round(e[side] + tc.END_STEP, 2)}), mode)
                self.assertFalse([x for x in past if "--control" in x], f"{mode} {side.lower()} end {e[side]}x is set by the borders: {past[:2]}")

    def test_rose_stays_apart_from_the_danger_red_for_every_kind_of_vision(self):
        # Yardstick: how far apart danger and warning are, two tones nobody mixes up today.
        problems = []
        for mode in tc.MODES:
            t = self.themes[mode]
            for kind in (None, "protan", "deutan", "tritan"):
                rose, yard = tc.delta_e(t["accent"], t["danger"], kind), tc.delta_e(t["danger"], t["warn"], kind)
                if rose < yard:
                    problems.append(f"{mode}, {kind or 'typical'} vision: the accent is ΔE {rose:.3f} from danger, under danger-warning's {yard:.3f}")
        self.check(problems, "too close to the danger red")

    def test_no_accent_near_the_ai_violet(self):
        problems = []
        for i, t in self.themes.items():
            _, chroma, hue = tc.oklch(t["accent"])
            gap = tc.hue_gap(hue, tc.AI_VIOLET_HUE)
            if chroma >= tc.GREY_CHROMA and gap < tc.ACCENT_HUE_GAP:  # a grey accent has no hue to confuse
                problems.append(f"{i}: --accent {t['accent']} sits {gap:.0f} degrees of hue from the AI violet ({tc.ACCENT_HUE_GAP} needed)")
        self.check(problems, "too near the AI violet")

    def test_severities_and_assets_read_as_text(self):
        problems = []
        for mode in tc.MODES:
            own = tc.lunete_colours(self.html, mode, SEV)
            for p in (0, 50, 100):
                t = self.position(mode, p)
                for name in SEV:
                    for g in ("bg", "surface"):
                        r = tc.contrast(own[name], t[g])
                        if r < tc.TEXT_FLOOR:
                            problems.append(f"{mode} {p}%: --{name} {own[name]} on --{g} {t[g]} is {r:.2f}:1")
        self.check(problems)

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

    def test_the_spring_arrives_early_and_overshoots_only_a_little(self):
        # --spring (tab changes and panels): the one curve that may pass its end. It is most of the way there in the first
        # quarter, so a control is about where it will be when a hand reaches it, and it never swings far.
        problems = []
        for i, t in self.themes.items():
            stops = [p.split() for p in t["spring"].removeprefix("linear(").removesuffix(")").split(",")]
            y = [float(p[0]) for p in stops]
            if (y[0], y[-1]) != (0, 1) or not 1 < max(y) <= 1.08 or min(y) < 0:
                problems.append(f"{i}: --spring {t['spring']} doesn't go from 0 to 1 with at most 8% over")
            if not any(float(p[1].rstrip("%")) <= 25 and float(p[0]) >= 0.9 for p in stops[1:-1]):
                problems.append(f"{i}: --spring {t['spring']} is not 90% there in the first quarter")
        self.check(problems, "spring problems")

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

    def test_higher_contrast_moves_lightness_alone(self):
        # Chroma and hue stay, up to the rounding to #RRGGBB (a step of 1 in 255 turns the hue of a near-grey by a few degrees).
        problems = []
        for i, t in self.themes.items():
            self.assertEqual(sorted(self.more[i]), ["control", "muted"], f"{i}: higher contrast should change --muted and --control only")
            for k in ("muted", "control"):
                (l0, c0, h0), (l1, c1, h1) = tc.oklch(t[k]), tc.oklch(self.more[i][k])
                darker = i == "dawn"
                if (l1 > l0) if darker else (l1 < l0):
                    problems.append(f"{i}: higher-contrast --{k} {self.more[i][k]} went {'lighter' if darker else 'darker'} than {t[k]}")
                if abs(c1 - c0) > 0.002 or (c0 > 0.01 and tc.hue_gap(h0, h1) > 4):
                    problems.append(f"{i}: higher-contrast --{k} {self.more[i][k]} changed chroma ({c0:.3f} to {c1:.3f}) "
                                    f"or hue ({h0:.0f} to {h1:.0f}) of {t[k]}")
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

    def test_colour_vision_simulation(self):
        # Greys stay grey (each Machado row sums to about 1), and red and green collapse for deutan but not for typical vision.
        for kind in tc.CVD:
            self.assertLess(tc.delta_e("#808080", "#808080", kind), 1e-9)
            for row in tc.CVD[kind]:
                self.assertAlmostEqual(sum(row), 1.0, places=2)
        self.assertLess(tc.delta_e("#D04040", "#6A8A00", "deutan"), tc.delta_e("#D04040", "#6A8A00") / 2)


if __name__ == "__main__":
    unittest.main()
