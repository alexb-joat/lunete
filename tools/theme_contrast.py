# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Lunete's two themes, Dawn (light) and Dusk (dark), written from the design board's OKLCH tokens.

The tokens are the R6 round 2 board's (Alex, 17 Dec 2026: one dawn-dusk pair replaces the six themes, a brightness
slider from 0 to 100% with 50% as standard). This tool is where they live; it writes:

- lunete/static/index.html, between the two marker comments: each theme's colours as #RRGGBB, and the Higher
  contrast lines (Settings > Look puts data-contrast="more" on <html>);
- lunete/static/brightness.js: the tokens the slider moves (background, panels, wells, lines, control borders) at every
  position from 0 to 100, for the page to put on.

Below 50% those four step out along the board's Dimmer direction, above it along Brighter, by OKLCH lightness alone,
as far as every floor allows while panels stay apart from the background (the ends are searched in steps of 0.05 of
the board's step, capped at 2.5 of it). Higher contrast is one pair of values per theme that holds at every position:
muted text moves until it reaches 7:1 and control borders until 4.5:1, by lightness alone.

    python3 tools/theme_contrast.py           write both files (prints each theme's ends and lowest ratios)
    python3 tools/theme_contrast.py --check   write nothing; exit 1 if either file is out of date

tests/test_theme_floors.py fails when either file falls behind this tool, and sweeps all 101 positions of both themes
with Higher contrast off and on. Standard library only. The colour maths: sRGB, WCAG 2 contrast, OKLab/OKLCH with
Björn Ottosson's matrices, and colour-vision simulation by Machado, Oliveira and Fernandes (2009).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "lunete" / "static"
INDEX = STATIC / "index.html"
TABLE = STATIC / "brightness.js"

# ---------- the floors and the higher-contrast targets ----------
TEXT_FLOOR = 4.5            # text, muted text, the accent and each status tone as text; the main button's label
CONTROL_FLOOR = 3.0         # control borders (inputs, switches, outlined buttons)
MOTION_MIN, MOTION_MAX = 80, 250   # micro, standard and large durations, in ms
WIN_MIN, WIN_MAX = 150, 600        # the pop-up's fade out and fade in, in ms
POPUP_STEP = 800                   # hold + fade out + fade in, in ms, with no empty moment between out and in
AI_VIOLET_HUE = 305         # STATUS ai hue: violet means AI, so no accent sits within 30 degrees of it
ACCENT_HUE_GAP = 30
GREY_CHROMA = 0.03          # an accent with less chroma than this is grey and has no hue to confuse
MORE = {"muted": 7.0, "control": 4.5}
APART = {"surface-bg": 0.012, "surface-well": 0.03}   # OKLCH lightness: panels visible on the page, wells on panels

MODES = ("dawn", "dusk")
GROUNDS = ("bg", "surface", "well")
STATUS = ("ok", "info", "ai", "warn", "danger")
SOFTS = ("accent-soft",) + tuple(s + "-soft" for s in STATUS)
OWN = ("docs", "web", "script", "str")   # Lunete's own text colours: file kinds and command strings
CONTROL_GROUNDS = GROUNDS + SOFTS        # the control border on bg, surface, well, accent-soft and each status soft
MUTED_GROUNDS = GROUNDS


def text_pairs() -> list[tuple[str, str]]:
    """(tone, ground) pairs that must clear TEXT_FLOOR."""
    pairs = [(tone, g) for tone in ("muted", "text") for g in GROUNDS]
    pairs += [("accent", g) for g in GROUNDS + ("accent-soft",)]
    pairs += [(s, g) for s in STATUS for g in GROUNDS + (s + "-soft",)]
    pairs += [("on-accent", "accent")]
    pairs += [(o, g) for o in OWN for g in ("bg", "surface")]
    return pairs


# ---------- the board's tokens, OKLCH (L, C, h) ----------
STATUS_HUES = {"ok": (150, 0.13), "info": (238, 0.12), "ai": (305, 0.15), "warn": (68, 0.13), "danger": (27, 0.16)}
ROSE = 352
BOARD = {
    "dawn": {"bg": (.972, .010, 250), "surface": (.995, .004, 250), "well": (.942, .014, 250), "line": (.875, .022, 255),
             "text": (.255, .050, 262), "muted": (.47, .040, 260), "accent": (.52, .11, ROSE), "on-accent": (.99, .004, 350),
             "sky-zenith": (.90, .035, 248), "sky-belt": (.86, .065, 8), "sky-shadow": (.66, .065, 262),
             "sun": (.80, .13, 80), "arc": (.72, .03, 258)},
    "dusk": {"bg": (.205, .042, 264), "surface": (.245, .044, 264), "well": (.180, .038, 264), "line": (.345, .042, 264),
             "text": (.935, .014, 255), "muted": (.76, .030, 258), "accent": (.70, .10, ROSE), "on-accent": (.20, .045, 264),
             "sky-zenith": (.33, .075, 266), "sky-belt": (.56, .105, 356), "sky-shadow": (.26, .055, 262),
             "sun": (.90, .03, 235), "arc": (.45, .035, 262)},
}
# Lunete's own colours keep their earlier hue and chroma; in Dawn they sit at the status tones' lightness, so they read
# as text on the lighter page (the earlier light values fell to 3.3:1); Dusk keeps the earlier dark values.
OWN_HUES = {"docs": (.098, 84), "web": (.193, 6), "script": (.162, 132), "str": (.174, 38)}
OWN_DUSK = {"docs": "#E9C46A", "web": "#FF9FCF", "script": "#9BE36A", "str": "#FFB4A2"}
# The board's Dimmer and Brighter steps: where the four moving tokens' lightness goes at 1x.
STEPS = {
    "dawn": {"Dimmer": {"bg": .935, "surface": .958, "well": .905, "line": .835},
             "Brighter": {"bg": .985, "surface": 1.0, "well": .955, "line": .885}},
    "dusk": {"Dimmer": {"bg": .165, "surface": .200, "well": .140, "line": .300},
             "Brighter": {"bg": .250, "surface": .290, "well": .225, "line": .390}},
}
MOVE = ("bg", "surface", "well", "line")
# The table also carries the control border: at each position the nearest lightness to the theme's own that keeps
# 3:1 on every ground it sits on, so the borders follow the slider instead of setting its ends (Alex, 19 Dec 2026).
TABLE_TOKENS = MOVE + ("control",)
END_STEP, END_CAP = 0.05, 2.5


def board(mode: str) -> dict[str, tuple[float, float, float]]:
    """Every colour token of one theme at 50%, OKLCH: the board's, plus what the board derives from them."""
    t = dict(BOARD[mode])
    dawn = mode == "dawn"
    L, C, h = t["line"]
    # Dusk's borders sit at L .58, not the board's .56: the board checked them on panels only, and on the soft status
    # fills .56 gave 2.85:1.
    t["control"] = (.60, C * 2, h) if dawn else (.58, C * 1.4, h)
    for k, (h, c) in STATUS_HUES.items():
        t[k] = (.475, c, h) if dawn else (.83, c * .8, h)
        t[k + "-soft"] = (.955, .03, h) if dawn else (.30, .05, h)
    t["accent-soft"] = (.955, .03, ROSE) if dawn else (.30, .05, ROSE)
    if dawn:
        t.update({k: (.475, c, h) for k, (c, h) in OWN_HUES.items()})
    return t


# ---------- colour maths ----------


def _lin(c: float) -> float:
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _srgb(v: float) -> float:
    return 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055


def rgb_of(hex_: str) -> tuple[int, int, int]:
    h = hex_.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        raise ValueError(f"not a #rrggbb colour: {hex_!r}")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def hex_of(rgb) -> str:
    return "#" + "".join(f"{int(min(255.0, max(0.0, v)) + 0.5):02X}" for v in rgb)  # rounds half up, as JS Math.round


def luminance(hex_: str) -> float:
    r, g, b = (_lin(c) for c in rgb_of(hex_))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    x, y = sorted((luminance(a), luminance(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def _oklab_lin(r: float, g: float, b: float) -> tuple[float, float, float]:
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m_ = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s_ = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
            1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
            0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_)


def oklab(hex_: str) -> tuple[float, float, float]:
    return _oklab_lin(*(_lin(c) for c in rgb_of(hex_)))  # linear sRGB is never negative, so the cube roots are plain


def oklch(hex_: str) -> tuple[float, float, float]:
    L, a, b = oklab(hex_)
    return L, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360


def _linear_from_oklab(L: float, a: float, b: float) -> tuple[float, float, float]:
    l_ = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
            -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
            -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_)


def hex_from_oklab(L: float, a: float, b: float) -> str | None:
    """The sRGB colour, or None when it lies outside sRGB (nothing is clipped or desaturated quietly)."""
    rgb = _linear_from_oklab(L, a, b)
    if any(v < -1e-4 or v > 1 + 1e-4 for v in rgb):
        return None
    return hex_of(_srgb(min(1.0, max(0.0, v))) * 255 for v in rgb)


def hex_from_oklch(L: float, C: float, h: float) -> str | None:
    return hex_from_oklab(L, C * math.cos(math.radians(h)), C * math.sin(math.radians(h)))


def hue_gap(a: float, b: float) -> float:
    return abs(((a - b + 540) % 360) - 180)


# Machado, Oliveira & Fernandes 2009 at severity 100, on linear sRGB (the values colorspacious 1.1.2 ships, as on the board)
CVD = {
    "protan": ((.152286, 1.052583, -.204868), (.114503, .786281, .099216), (-.003882, -.048116, 1.051998)),
    "deutan": ((.367322, .860646, -.227968), (.280085, .672501, .047413), (-.011820, .042940, .968881)),
    "tritan": ((1.255528, -.076749, -.178779), (-.078411, .930809, .147602), (.004733, .691367, .303900)),
}


def seen_as(hex_: str, kind: str | None) -> tuple[float, float, float]:
    """OKLab of a colour as someone with that colour-vision deficiency sees it (None: typical vision)."""
    x = tuple(_lin(c) for c in rgb_of(hex_))
    if kind:
        x = tuple(min(1.0, max(0.0, sum(m * v for m, v in zip(row, x, strict=True)))) for row in CVD[kind])
    return _oklab_lin(*x)


def delta_e(a: str, b: str, kind: str | None = None) -> float:
    return math.dist(seen_as(a, kind), seen_as(b, kind))


def _rgb_lin(lch: tuple[float, float, float]) -> tuple[float, float, float]:
    L, C, h = lch
    return _linear_from_oklab(L, C * math.cos(math.radians(h)), C * math.sin(math.radians(h)))


def _hex(lch: tuple[float, float, float]) -> str:
    """#RRGGBB of a token, each channel clipped into sRGB as the board draws it (clipped() lists which ones are)."""
    return hex_of(_srgb(min(1.0, max(0.0, v))) * 255 for v in _rgb_lin(lch))


def clipped(mode: str) -> list[str]:
    """The tokens whose OKLCH lies outside sRGB, so the page shows them clipped, as the board did."""
    return [k for k, v in board(mode).items() if any(x < -1e-4 or x > 1 + 1e-4 for x in _rgb_lin(v))]


# ---------- the two themes, at any brightness ----------


def tokens(mode: str) -> dict[str, str]:
    """One theme's colours at 50% as #RRGGBB, in a fixed order."""
    out = {k: _hex(v) for k, v in board(mode).items()}
    out["focus"] = out["accent"]
    if mode == "dusk":
        out.update(OWN_DUSK)
    return out


def at(mode: str, p: int, ends: dict[str, float]) -> dict[str, str]:
    """One theme's colours at brightness p (0-100): the four moving tokens step out by lightness alone, and the control
    border takes the nearest lightness that keeps 3:1 on them."""
    t = tokens(mode)
    if p == 50:
        return t
    side = "Dimmer" if p < 50 else "Brighter"
    f = abs(p - 50) / 50 * ends[side]
    src = board(mode)
    for k in MOVE:
        L, C, h = src[k]
        t[k] = _hex((min(1.0, max(0.0, L + f * (STEPS[mode][side][k] - L))), C, h))
    try:
        t["control"] = lift(t["control"], [t[g] for g in CONTROL_GROUNDS], CONTROL_FLOOR, darker=mode == "dawn")
    except ValueError:
        pass  # no lightness keeps 3:1 here: problems() names it, so the ends stop short of it
    return t


def problems(t: dict[str, str], where: str) -> list[str]:
    """Every floor one set of colours breaks, each named with its tokens and ratio; [] when all hold."""
    out = []
    for tone, g in text_pairs():
        r = contrast(t[tone], t[g])
        if r < TEXT_FLOOR:
            out.append(f"{where}: --{tone} {t[tone]} on --{g} {t[g]} is {r:.2f}:1 ({TEXT_FLOOR}:1 needed)")
    for g in CONTROL_GROUNDS:
        r = contrast(t["control"], t[g])
        if r < CONTROL_FLOOR:
            out.append(f"{where}: --control {t['control']} on --{g} {t[g]} is {r:.2f}:1 ({CONTROL_FLOOR}:1 needed)")
    L = {k: oklch(t[k])[0] for k in GROUNDS}
    if abs(L["surface"] - L["bg"]) < APART["surface-bg"] or abs(L["surface"] - L["well"]) < APART["surface-well"]:
        out.append(f"{where}: panels or wells too close to the background (OKLCH L bg {L['bg']:.3f}, surface {L['surface']:.3f}, well {L['well']:.3f})")
    return out


def ends(mode: str) -> dict[str, float]:
    """How far the slider's ends reach, as multiples of the board's Dimmer and Brighter steps."""
    out = {}
    for side, probe in (("Dimmer", 0), ("Brighter", 100)):
        k = 0
        while (k + 1) * END_STEP <= END_CAP + 1e-9 and not problems(at(mode, probe, {side: round((k + 1) * END_STEP, 2)}), mode):
            k += 1
        out[side] = round(k * END_STEP, 2)
    return out


def table(mode: str, e: dict[str, float]) -> dict[str, list[str]]:
    rows = [at(mode, p, e) for p in range(101)]
    return {k: [r[k] for r in rows] for k in TABLE_TOKENS}


def more(mode: str, e: dict[str, float]) -> dict[str, str]:
    """Higher contrast: one --muted and one --control that clear 7:1 and 4.5:1 at every brightness position."""
    rows = [at(mode, p, e) for p in range(101)]
    darker = mode == "dawn"
    t = tokens(mode)
    return {"muted": lift(t["muted"], [r[g] for r in rows for g in MUTED_GROUNDS], MORE["muted"], darker),
            "control": lift(t["control"], [r[g] for r in rows for g in CONTROL_GROUNDS], MORE["control"], darker)}


def lift(hex_: str, grounds: list[str], floor: float, darker: bool) -> str:
    """The nearest colour to `hex_` by OKLCH lightness alone that clears `floor` on every ground; `hex_` if it already does."""
    grounds = sorted(set(grounds))
    L, C, h = oklch(hex_)
    x, step = hex_, -0.0005 if darker else 0.0005
    while min(contrast(x, g) for g in grounds) < floor:
        L += step
        y = hex_from_oklch(L, C, h) if 0 <= L <= 1 else None
        if y is None:
            raise ValueError(f"{hex_} can't reach {floor}:1 by lightness alone: it leaves sRGB at L {L:.3f}")
        x = y
    return x


# ---------- writing the page's blocks ----------
THEME_SEL = re.compile(r'\[data-theme="(dawn|dusk)"\]')
MORE_SELS = ('[data-contrast="more"][data-theme="{id}"]', '[data-contrast="more"] [data-theme="{id}"]')
RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
DECL = re.compile(r"(--[\w-]+)\s*:\s*([^;]+?)\s*(?:;|$)")
BEGIN = "/* theme colours: begin (written by tools/theme_contrast.py, not by hand) */"
END = "/* theme colours: end */"


def render(all_ends: dict[str, dict[str, float]]) -> str:
    lines = [BEGIN]
    for mode in MODES:
        sel = (':root:not([data-theme]), ' if mode == "dawn" else "") + f'[data-theme="{mode}"]'
        lines.append(f"{sel} {{ " + " ".join(f"--{k}: {v};" for k, v in tokens(mode).items()) + " }")
    for mode in MODES:
        m = more(mode, all_ends[mode])
        lines.append(", ".join(s.format(id=mode) for s in MORE_SELS) + f" {{ --muted: {m['muted']}; --control: {m['control']}; }}")
    lines.append(END)
    return "\n".join(lines)


def render_table(all_ends: dict[str, dict[str, float]]) -> str:
    data = {"ends": {m: {"dimmer": all_ends[m]["Dimmer"], "brighter": all_ends[m]["Brighter"]} for m in MODES}}
    data.update({m: table(m, all_ends[m]) for m in MODES})
    body = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v, separators=(',', ':'))}" for k, v in data.items())
    return ("// SPDX-License-Identifier: FSL-1.1-ALv2\n// SPDX-FileCopyrightText: 2026 Alex Bubnov\n"
            "// Written by tools/theme_contrast.py, not by hand. Settings > Look > Brightness: the background, panels, wells, lines\n"
            "// and control borders of Dawn and Dusk at each position from 0 to 100 (50 is standard; index.html's theme blocks hold it).\n"
            "// \"ends\": how far 0 and 100 reach, as multiples of the design board's Dimmer and Brighter steps.\n"
            f"\"use strict\";\nconst LUNETE_BRIGHTNESS = {{\n{body}\n}};\n")


def _style(html: str) -> str:
    m = re.search(r"<style>(.*?)</style>", html, re.S)
    if not m:
        raise ValueError("index.html has no <style> element")
    return re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S)


def _rules(html: str):
    for m in RULE.finditer(_style(html)):
        sels = [" ".join(s.split()) for s in m.group(1).split(",")]
        yield sels, {k: v for k, v in DECL.findall(m.group(2))}


def themes(html: str) -> dict[str, dict[str, str]]:
    """Each theme's own blocks merged, {"dawn": {"bg": "#F4F6FA", ...}}, in page order (token names without --)."""
    out: dict[str, dict[str, str]] = {}
    for sels, decls in _rules(html):
        for sel in sels:
            m = THEME_SEL.fullmatch(sel)
            if m:
                out.setdefault(m.group(1), {}).update({k[2:]: v for k, v in decls.items()})
    return out


def more_blocks(html: str) -> dict[str, dict[str, str]]:
    """The higher-contrast blocks as the page has them: {"dawn": {"muted": ..., "control": ...}}."""
    out: dict[str, dict[str, str]] = {}
    for sels, decls in _rules(html):
        m = re.fullmatch(r'\[data-contrast="more"\]\[data-theme="(dawn|dusk)"\]', sels[0])
        if m and sels == [s.format(id=m.group(1)) for s in MORE_SELS]:
            out.setdefault(m.group(1), {}).update({k[2:]: v for k, v in decls.items()})
    return out


def page_table(js: str) -> dict:
    """brightness.js as the page has it."""
    m = re.search(r"const LUNETE_BRIGHTNESS = (\{.*\});", js, re.S)
    if not m:
        raise ValueError("brightness.js has no LUNETE_BRIGHTNESS object")
    return json.loads(m.group(1))


def lunete_colours(html: str, theme_id: str, names: tuple[str, ...]) -> dict[str, str]:
    """Colours defined outside the theme blocks (no token on the board) as #RRGGBB in one theme: the rules any
    [data-theme] element in it gets ([data-theme], its own blocks), in page order, with var() and color-mix(in oklab)
    worked out."""
    applies = {"[data-theme]", f'[data-theme="{theme_id}"]'}
    tokens_: dict[str, str] = {}
    for sels, decls in _rules(html):
        if applies & set(sels):
            tokens_.update({k[2:]: v for k, v in decls.items()})
    return {n: resolve(tokens_[n], tokens_) for n in names}


def resolve(value: str, tokens_: dict[str, str], depth: int = 0) -> str:
    """A colour value as #RRGGBB: a hex colour, var(--x), or color-mix(in oklab, A p%, B)."""
    if depth > 10:
        raise ValueError(f"var() loop at {value!r}")
    value = value.strip()
    if value.startswith("#"):
        return hex_of(rgb_of(value))
    m = re.fullmatch(r"var\(--([\w-]+)\)", value)
    if m:
        return resolve(tokens_[m.group(1)], tokens_, depth + 1)
    m = re.fullmatch(r"color-mix\(in oklab,\s*(var\(--[\w-]+\)|#[0-9a-fA-F]{3,6})\s+([\d.]+)%,\s*(var\(--[\w-]+\)|#[0-9a-fA-F]{3,6})\s*\)", value)
    if m:
        a, b, p = oklab(resolve(m.group(1), tokens_, depth + 1)), oklab(resolve(m.group(3), tokens_, depth + 1)), float(m.group(2)) / 100
        mixed = hex_from_oklab(*(x * p + y * (1 - p) for x, y in zip(a, b, strict=True)))
        if mixed is None:
            raise ValueError(f"{value} leaves sRGB")
        return mixed
    raise ValueError(f"can't work out the colour {value!r}")


def ms(value: str) -> float:
    m = re.fullmatch(r"([\d.]+)ms", value.strip())
    if not m:
        raise ValueError(f"not a duration in ms: {value!r}")
    return float(m.group(1))


def bezier(value: str) -> tuple[float, float, float, float]:
    m = re.fullmatch(r"cubic-bezier\(([^)]*)\)", value.strip())
    if not m:
        raise ValueError(f"not a cubic-bezier(): {value!r}")
    x1, y1, x2, y2 = (float(v) for v in m.group(1).split(","))
    return x1, y1, x2, y2


def px(value: str) -> float:
    m = re.fullmatch(r"([\d.]+)px", value.strip())
    if not m:
        raise ValueError(f"not a length in px: {value!r}")
    return float(m.group(1))


def with_blocks(html: str, all_ends: dict[str, dict[str, float]]) -> str:
    """index.html with the lines between the markers written afresh."""
    a, b = html.find(BEGIN), html.find(END)
    if a < 0 or b < a:
        raise ValueError(f"index.html has no {BEGIN!r} ... {END!r} markers")
    return html[:a] + render(all_ends) + html[b + len(END):]


def report(all_ends: dict[str, dict[str, float]]) -> list[str]:
    out = []
    for mode in MODES:
        e, m = all_ends[mode], more(mode, all_ends[mode])
        rows = [at(mode, p, e) for p in range(101)]
        bad = sum(1 for p, r in enumerate(rows) if problems(r, f"{mode} {p}%"))
        bad_more = sum(1 for p, r in enumerate(rows) if problems({**r, **m}, f"{mode} {p}% higher contrast"))
        low = {k: min(contrast(r[k], r[g]) for r in rows for g in MUTED_GROUNDS) for k in ("text", "muted")}
        out.append(f"{mode}: ends {e['Dimmer']}x dimmer, {e['Brighter']}x brighter; background L {oklch(rows[0]['bg'])[0]:.3f} at 0% to "
                   f"{oklch(rows[100]['bg'])[0]:.3f} at 100%; lowest text {low['text']:.2f}:1, muted {low['muted']:.2f}:1; "
                   f"positions below a floor: {bad} of 101, with higher contrast {bad_more} of 101 "
                   f"(--muted {m['muted']}, --control {m['control']}); clipped into sRGB as on the board: {', '.join(clipped(mode)) or 'none'}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Write Lunete's Dawn and Dusk colours into lunete/static/index.html and brightness.js.")
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 if either file is out of date")
    args = ap.parse_args(argv)
    all_ends = {m: ends(m) for m in MODES}
    print("\n".join(report(all_ends)))
    html = INDEX.read_bytes().decode("utf-8")
    new_html, new_js = with_blocks(html, all_ends), render_table(all_ends)
    old_js = TABLE.read_bytes().decode("utf-8") if TABLE.exists() else ""
    stale = [p.name for p, old, new in ((INDEX, html, new_html), (TABLE, old_js, new_js)) if old != new]
    if not stale:
        print("index.html and brightness.js are current")
        return 0
    if args.check:
        print(f"{' and '.join(stale)} out of date; run python3 tools/theme_contrast.py")
        return 1
    INDEX.write_bytes(new_html.encode("utf-8"))
    TABLE.write_bytes(new_js.encode("utf-8"))
    print(f"wrote {' and '.join(stale)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
