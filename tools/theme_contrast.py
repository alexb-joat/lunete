# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""Higher contrast for Lunete's six themes, computed from the theme blocks in lunete/static/index.html.

Settings > Look > Higher contrast puts data-contrast="more" on <html>. What it changes is computed here, not
picked: in each theme, muted text moves until it reaches 7:1 and control borders until they reach 4.5:1, on the
same backgrounds the ordinary floors use, by OKLCH lightness alone (chroma and hue stay; light themes go darker,
dark themes lighter). The result is written into index.html between the two marker comments, and
tests/test_theme_floors.py fails when those lines fall behind the theme blocks, so nobody edits them by hand.

    python3 tools/theme_contrast.py           write the blocks (prints each theme's numbers)
    python3 tools/theme_contrast.py --check   write nothing; exit 1 if the blocks are out of date

Standard library only. The colour maths (sRGB, WCAG 2 contrast, OKLab/OKLCH with Björn Ottosson's matrices) and
the floors are the design board's (docs/design/themes/themes.mjs and check/theme-check.mjs on the design branch);
tests/test_theme_floors.py checks the floors with them.
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

INDEX = Path(__file__).resolve().parent.parent / "lunete" / "static" / "index.html"

# ---------- the floors (theme-check.mjs FLOORS) and the higher-contrast targets ----------
TEXT_FLOOR = 4.5            # text, muted text, the accent and each status tone as text
CONTROL_FLOOR = 3.0         # control borders (inputs, switches, outlined buttons)
MOTION_MIN, MOTION_MAX = 80, 250   # micro, standard and large durations, in ms
WIN_MIN, WIN_MAX = 150, 600        # the pop-up's fade out and fade in, in ms
POPUP_STEP = 800                   # hold + fade out + fade in, in ms, with no empty moment between out and in
AI_VIOLET_HUE = 305         # themes.mjs STATUS.ai.hue: violet means AI, so no accent sits within 30 degrees of it
ACCENT_HUE_GAP = 30
GREY_CHROMA = 0.03          # an accent with less chroma than this is grey and has no hue to confuse
MORE = {"muted": 7.0, "control": 4.5}

GROUNDS = ("bg", "surface", "well")
STATUS = ("ok", "info", "ai", "warn", "danger")
SOFTS = ("accent-soft",) + tuple(s + "-soft" for s in STATUS)


def text_pairs(t: dict) -> list[tuple[str, str]]:
    """(tone, ground) pairs that must clear TEXT_FLOOR: themes.mjs weakestText()."""
    pairs = [(tone, g) for tone in ("muted", "text") for g in GROUNDS]
    pairs += [("accent", g) for g in GROUNDS + ("accent-soft",)]
    pairs += [(s, g) for s in STATUS for g in GROUNDS + (s + "-soft",)]
    return pairs


CONTROL_GROUNDS = GROUNDS + SOFTS   # theme-check.mjs: the control border on bg, surface, well, accent-soft and each status soft
MUTED_GROUNDS = GROUNDS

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


def oklab(hex_: str) -> tuple[float, float, float]:
    r, g, b = (_lin(c) for c in rgb_of(hex_))  # linear sRGB is never negative, so the cube roots are plain
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m_ = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s_ = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
            1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
            0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_)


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


# ---------- the page's theme blocks ----------
THEME_SEL = re.compile(r'\[data-theme="([a-z]+-(?:light|dark))"\]')
MORE_SELS = ('[data-contrast="more"][data-theme="{id}"]', '[data-contrast="more"] [data-theme="{id}"]')
RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
DECL = re.compile(r"(--[\w-]+)\s*:\s*([^;]+?)\s*(?:;|$)")
BEGIN = "/* higher contrast: begin (written by tools/theme_contrast.py, not by hand) */"
END = "/* higher contrast: end */"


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
    """Each theme's own block, {"graphite-light": {"bg": "#F4F5F7", ...}}, in page order (token names without --)."""
    out: dict[str, dict[str, str]] = {}
    for sels, decls in _rules(html):
        for sel in sels:
            m = THEME_SEL.fullmatch(sel)
            if m:
                out.setdefault(m.group(1), {}).update({k[2:]: v for k, v in decls.items()})
    return out


def more_blocks(html: str) -> dict[str, dict[str, str]]:
    """The higher-contrast blocks as the page has them: {"graphite-light": {"muted": ..., "control": ...}}."""
    out: dict[str, dict[str, str]] = {}
    for sels, decls in _rules(html):
        m = re.fullmatch(r'\[data-contrast="more"\]\[data-theme="([a-z]+-(?:light|dark))"\]', sels[0])
        if m and sels == [s.format(id=m.group(1)) for s in MORE_SELS]:
            out.setdefault(m.group(1), {}).update({k[2:]: v for k, v in decls.items()})
    return out


def lunete_colours(html: str, theme_id: str, names: tuple[str, ...]) -> dict[str, str]:
    """Lunete's own colours (no token on the board) as #RRGGBB in one theme: the rules any [data-theme] element in it
    gets ([data-theme], [data-theme$="-<mode>"], its own block), in page order, with var() and color-mix(in oklab)
    worked out."""
    mode = theme_id.rsplit("-", 1)[1]
    applies = {"[data-theme]", f'[data-theme$="-{mode}"]', f'[data-theme="{theme_id}"]'}
    tokens: dict[str, str] = {}
    for sels, decls in _rules(html):
        if applies & set(sels):
            tokens.update({k[2:]: v for k, v in decls.items()})
    return {n: resolve(tokens[n], tokens) for n in names}


def resolve(value: str, tokens: dict[str, str], depth: int = 0) -> str:
    """A colour value as #RRGGBB: a hex colour, var(--x), or color-mix(in oklab, A p%, B)."""
    if depth > 10:
        raise ValueError(f"var() loop at {value!r}")
    value = value.strip()
    if value.startswith("#"):
        return hex_of(rgb_of(value))
    m = re.fullmatch(r"var\(--([\w-]+)\)", value)
    if m:
        return resolve(tokens[m.group(1)], tokens, depth + 1)
    m = re.fullmatch(r"color-mix\(in oklab,\s*(var\(--[\w-]+\)|#[0-9a-fA-F]{3,6})\s+([\d.]+)%,\s*(var\(--[\w-]+\)|#[0-9a-fA-F]{3,6})\s*\)", value)
    if m:
        a, b, p = oklab(resolve(m.group(1), tokens, depth + 1)), oklab(resolve(m.group(3), tokens, depth + 1)), float(m.group(2)) / 100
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


# ---------- higher contrast ----------


def lift(hex_: str, grounds: list[str], floor: float, darker: bool) -> str:
    """The nearest colour to `hex_` by OKLCH lightness alone that clears `floor` on every ground; `hex_` if it already does."""
    L, C, h = oklch(hex_)
    x, step = hex_, -0.0005 if darker else 0.0005
    while min(contrast(x, g) for g in grounds) < floor:
        L += step
        y = hex_from_oklch(L, C, h) if 0 <= L <= 1 else None
        if y is None:
            raise ValueError(f"{hex_} can't reach {floor}:1 by lightness alone: it leaves sRGB at L {L:.3f}")
        x = y
    return x


def more_tokens(theme_id: str, t: dict[str, str]) -> dict[str, str]:
    darker = theme_id.endswith("-light")
    return {"muted": lift(t["muted"], [t[g] for g in MUTED_GROUNDS], MORE["muted"], darker),
            "control": lift(t["control"], [t[g] for g in CONTROL_GROUNDS], MORE["control"], darker)}


def render(all_themes: dict[str, dict[str, str]]) -> str:
    lines = [BEGIN]
    for theme_id, t in all_themes.items():
        m = more_tokens(theme_id, t)
        sels = ", ".join(s.format(id=theme_id) for s in MORE_SELS)
        lines.append(f"{sels} {{ --muted: {m['muted']}; --control: {m['control']}; }}")
    lines.append(END)
    return "\n".join(lines)


def with_blocks(html: str) -> str:
    """index.html with the lines between the markers written afresh from its theme blocks."""
    a, b = html.find(BEGIN), html.find(END)
    if a < 0 or b < a:
        raise ValueError(f"index.html has no {BEGIN!r} ... {END!r} markers")
    return html[:a] + render(themes(html)) + html[b + len(END):]


def report(html: str) -> list[str]:
    out = []
    for theme_id, t in themes(html).items():
        m = more_tokens(theme_id, t)
        mu = min(contrast(m["muted"], t[g]) for g in MUTED_GROUNDS)
        co = min(contrast(m["control"], t[g]) for g in CONTROL_GROUNDS)
        out.append(f"{theme_id}: --muted {t['muted']} -> {m['muted']} (lowest {mu:.2f}:1), --control {t['control']} -> {m['control']} (lowest {co:.2f}:1)")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Write Lunete's higher-contrast theme blocks into lunete/static/index.html.")
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 if the blocks are out of date")
    args = ap.parse_args(argv)
    html = INDEX.read_bytes().decode("utf-8")
    new = with_blocks(html)
    print("\n".join(report(html)))
    if new == html:
        print("index.html: the higher-contrast blocks are current")
        return 0
    if args.check:
        print("index.html: the higher-contrast blocks are out of date; run python3 tools/theme_contrast.py")
        return 1
    INDEX.write_bytes(new.encode("utf-8"))
    print(f"index.html: wrote {len(themes(html))} higher-contrast blocks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
