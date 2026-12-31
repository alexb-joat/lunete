# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The icon lint: every icon on the page comes from one drawn set, lunete/static/icons.js, and keeps its rules.

The rules are the design board's ICON_RULES: a 24 px grid with a 3 px margin, a 1.5 px stroke with round ends, outline
only. Read from the page's own files, the lint checks six kinds of fault:
  source  the set is defined once: no other file adds to ICONS or draws its own 24 px icon;
  margin  every shape lies inside the margin (the 18 px live area); the board's Activity orbit runs a quarter pixel
          past it, and its bounds are recorded here so any change to that drawing shows;
  stroke  ICON_RULES.stroke is 1.5, icon() draws with it, and no icon markup or icon CSS sets another width;
  fill    icon() draws with fill="none", and no icon markup or icon CSS fills (the board's dots are short round strokes);
  names   every icon() call in lunete/static names an icon in the set, directly or through a map whose every value
          does, and every view has its icon;
  glyphs  no emoji or typographic mark stands in for an icon; the few left are text (a count, a speed, a bullet in
          plain text) and are listed below line by line, and a file-type tag is letters.
`python3 -m tests.test_icons` prints the report and ends "0 failures". `--plant` runs the planted-fault control: one
fault of each kind planted in copies of the files, in memory, which must each be caught. Standard library only.
"""
import math
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = "lunete/static"
BOARD = {"grid": 24, "margin": 3, "stroke": 1.5}
# The page's files. vendor/ is the terminal's third-party code.
GLYPH_FILES = ("icons.js", "app.js", "nodes.js", "dashboard.js", "tour.js", "first-paint.js", "index.html")
NAME_FILES = ("icons.js", "app.js", "nodes.js", "dashboard.js", "tour.js", "first-paint.js")
# Alex's pick from the board, kept exactly: Orbit's ellipse is 18.5 px wide. (left, top, right, bottom)
MARGIN_EXCEPTIONS = {"activity": (2.75, 5.75, 21.25, 18.25)}
# Marks that stay because they are text, not icons: (file, a piece of the one line it is on, the mark).
TEXT_MARKS = (
    ("app.js", 'f.edits > 1 ? `edited ${f.edits}×`', "×"),       # "edited 3×": a count
    ("app.js", '${f.edits > 1 ? `, ${f.edits}×` : ""}', "×"),
    ("app.js", 'risks.map(r => "• " + r.text).join("\\n")', "•"),  # bullets in an alert's plain-text detail
    *[("app.js", 'text: "••• marks text Lunete hid', "•")] * 3,    # the mask itself, named in an approval card's notice
    ("index.html", 'data-s="1" aria-pressed="true">1×<', "×"),     # Replay's speeds
    ("index.html", 'data-s="3" aria-pressed="false">3×<', "×"),
)
# Maps an icon() call may take its name from: (the call's form, the file, where the map is written, its values).
MAPS = (
    (r"VIEW_ICONS\[[^\]]+\]", "app.js", r"const VIEW_ICONS = \{(.*?)\};", r':\s*"([^"]*)"'),
    (r"EVENT_ICONS\[[^\]]+\]", "app.js", r"const EVENT_ICONS = \{(.*?)\};", r':\s*"([^"]*)"'),
    (r"STATE_ICONS\[[^\]]+\]", "nodes.js", r"const STATE_ICONS = \{(.*?)\};", r':\s*"([^"]*)"'),
    (r"MARKS\[[^\]]+\]", "dashboard.js", r"const MARKS = \{(.*?)\};", r':\s*"([^"]*)"'),
    (r"SEV\[[^\]]+\]\.icon", "app.js", r"const SEV = \{(.*?)\};", r'icon:\s*"([^"]*)"'),
    (r"info\.icon", "app.js", r"return \{ kind, glyph, icon: (.*?), title", r'[?:]\s*"([^"]*)"'),
    (r"a\.icon", "app.js", r"const ACTOR = \{(.*?)\n\};", r'icon:\s*"([^"]*)"'),
)
# The planted-fault control: (kind, file, text, the text planted instead). Each must be caught as that kind.
PLANTS = (
    ("source", "nodes.js", "const STATE_ICONS = {", "ICONS.extra = '<path d=\"M6 12h12\"/>';\nconst STATE_ICONS = {"),
    ("margin", "icons.js", "ok: '<path d=\"M4.5 12.75", "ok: '<path d=\"M2.5 12.75"),
    ("margin", "icons.js", 'activity: \'<circle cx="12" cy="12" r="2.5"/><path d="M21.02 10.61A9.25 6.25',
     'activity: \'<circle cx="12" cy="12" r="2.5"/><path d="M21.02 10.61A9.5 6.25'),
    ("stroke", "icons.js", "close: '<path d=", "close: '<path stroke-width=\"2\" d="),
    ("stroke", "icons.js", "stroke: 1.5, corner", "stroke: 2, corner"),
    ("stroke", "index.html", "\n.ic { width: 16px;", "\n.ic { stroke-width: 2; width: 16px;"),
    ("fill", "icons.js", "  play: '<path d=", "  play: '<path fill=\"currentColor\" d="),
    ("fill", "index.html", "\n.ic { width: 16px;", "\n.ic { fill: currentColor; width: 16px;"),
    ("names", "tour.js", 'icon("settings"), "Settings",', 'icon("v-settings"), "Settings",'),
    ("names", "app.js", 'alerts: "review", nodes: "nodes", log: "log", dashboard: "dashboard" };',
     'alerts: "flag", nodes: "nodes", log: "log", dashboard: "dashboard" };'),
    ("glyphs", "nodes.js", 'icon("back"), "Back to Nodes"', '"‹ Back to Nodes"'),
    ("glyphs", "app.js", '".env": ["secret", ""', '".env": ["secret", "🔒"'),
    ("glyphs", "app.js", 'html: ["web", "HTM"', 'html: ["web", "</>"'),
)

NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
ATTR = re.compile(r'([a-zA-Z-]+)="([^"]*)"')


def load(root):
    """The files the lint reads, as {name: text}; index.html, the scripts and the server's list of scripts."""
    static = Path(root) / STATIC
    return {name: (static / name).read_text(encoding="utf-8") for name in sorted(set(GLYPH_FILES + NAME_FILES))}


def parse_icons(src):
    """ICON_RULES and ICONS from icons.js: ({rule: value}, {name: markup})."""
    m = re.search(r"const ICON_RULES = \{([^}]*)\}", src)
    rules = {k: float(v) for k, v in re.findall(r"(\w+):\s*([\d.]+)", m.group(1))} if m else {}
    block = src[src.index("const ICONS = {"):src.index("\n};", src.index("const ICONS = {"))]
    icons = dict(re.findall(r"""^\s+"?([a-z][a-z-]*)"?: '([^']*)',""", block, re.M))
    return rules, icons


def arc_points(x1, y1, rx, ry, phi, large, sweep, x2, y2, steps=720):
    """Points along an SVG arc (the endpoint-to-centre conversion of the SVG spec, appendix B.2.4)."""
    if rx == 0 or ry == 0:
        return [(x2, y2)]
    rx, ry, p = abs(rx), abs(ry), math.radians(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p, y1p = math.cos(p) * dx + math.sin(p) * dy, -math.sin(p) * dx + math.cos(p) * dy
    lam = x1p ** 2 / rx ** 2 + y1p ** 2 / ry ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx ** 2 * ry ** 2 - rx ** 2 * y1p ** 2 - ry ** 2 * x1p ** 2
    co = math.sqrt(max(0.0, num / (rx ** 2 * y1p ** 2 + ry ** 2 * x1p ** 2))) * (-1 if large == sweep else 1)
    cxp, cyp = co * rx * y1p / ry, -co * ry * x1p / rx
    cx = math.cos(p) * cxp - math.sin(p) * cyp + (x1 + x2) / 2
    cy = math.sin(p) * cxp + math.cos(p) * cyp + (y1 + y2) / 2
    ang = lambda ux, uy, vx, vy: math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
    t1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    pts = []
    for i in range(1, steps + 1):
        t = t1 + dt * i / steps
        x, y = rx * math.cos(t), ry * math.sin(t)
        pts.append((cx + math.cos(p) * x - math.sin(p) * y, cy + math.sin(p) * x + math.cos(p) * y))
    return pts


def bezier(pts, steps=64):
    """Points along a quadratic or cubic Bézier given its control points."""
    out = []
    for i in range(1, steps + 1):
        t, q = i / steps, list(pts)
        while len(q) > 1:
            q = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for a, b in zip(q, q[1:], strict=False)]
        out.append(q[0])
    return out


def path_points(d):
    """Every point an SVG path passes through (curves sampled), for its bounds."""
    toks = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|" + NUM.pattern, d)
    pts, x, y, sx, sy, cmd, i, last_c = [], 0.0, 0.0, 0.0, 0.0, None, 0, None
    take = lambda n: [float(t) for t in toks[i:i + n]]
    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                x, y = sx, sy
                pts.append((x, y))
                continue
        if cmd is None:
            raise ValueError("path starts with a number")
        rel, c = cmd.islower(), cmd.upper()
        ox, oy = (x, y) if rel else (0.0, 0.0)
        n = {"M": 2, "L": 2, "T": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "A": 7}[c]
        a = take(n)
        if len(a) < n:
            raise ValueError(f"{cmd} needs {n} numbers")
        i += n
        if c in "MLT":
            x, y = ox + a[0], oy + a[1]
            if c == "M":
                sx, sy = x, y
                cmd = "l" if rel else "L"
            pts.append((x, y))
            last_c = None
        elif c == "H":
            x = ox + a[0] if rel else a[0]
            pts.append((x, y))
            last_c = None
        elif c == "V":
            y = oy + a[0] if rel else a[0]
            pts.append((x, y))
            last_c = None
        elif c in "CSQ":
            if c == "S":
                c1 = (2 * x - last_c[0], 2 * y - last_c[1]) if last_c else (x, y)
                ctrl = [c1, (ox + a[0], oy + a[1])]
                end = (ox + a[2], oy + a[3])
            else:
                ctrl = [(ox + a[k], oy + a[k + 1]) for k in range(0, n - 2, 2)]
                end = (ox + a[n - 2], oy + a[n - 1])
            pts += bezier([(x, y)] + ctrl + [end])
            last_c = ctrl[-1]
            x, y = end
        elif c == "A":
            end = (ox + a[5], oy + a[6])
            pts += arc_points(x, y, a[0], a[1], a[2], int(a[3]), int(a[4]), *end)
            x, y = end
            last_c = None
    return pts


def bounds(markup):
    """(left, top, right, bottom) of an icon's shapes, the stroke's middle line; raises on what it can't measure."""
    pts = []
    for tag, attrs in re.findall(r"<([a-z]+)\b([^>]*)/>", markup):
        a = {k: v for k, v in ATTR.findall(attrs)}
        def f(k, a=a): return float(a.get(k, 0))
        if tag == "path":
            pts += path_points(a["d"])
        elif tag == "circle":
            pts += [(f("cx") - f("r"), f("cy") - f("r")), (f("cx") + f("r"), f("cy") + f("r"))]
        elif tag == "ellipse":
            pts += [(f("cx") - f("rx"), f("cy") - f("ry")), (f("cx") + f("rx"), f("cy") + f("ry"))]
        elif tag == "rect":
            pts += [(f("x"), f("y")), (f("x") + f("width"), f("y") + f("height"))]
        elif tag == "line":
            pts += [(f("x1"), f("y1")), (f("x2"), f("y2"))]
        elif tag in ("polyline", "polygon"):
            nums = [float(v) for v in NUM.findall(a.get("points", ""))]
            pts += list(zip(nums[::2], nums[1::2], strict=False))
        else:
            raise ValueError(f"<{tag}> can't be measured")
    if len(re.findall(r"<[a-z]", markup)) != len(re.findall(r"<([a-z]+)\b([^>]*)/>", markup)):
        raise ValueError("an element that isn't a single self-closed shape")
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def css_rules(html):
    """(selector, declarations) for every innermost rule in the page's <style>, comments removed."""
    css = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", html, re.S))
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [(s.strip(), b) for s, b in re.findall(r"([^{}]+)\{([^{}]*)\}", css)]


def is_icon_glyph(ch):
    """An emoji, or a mark that is drawn to stand for something: arrows, shapes, stars, checks, bullets, ×, © and kin."""
    o = ord(ch)
    return (ch in "©®×•‣‹›«»"
            or 0x2190 <= o <= 0x21FF or 0x2300 <= o <= 0x23FF or 0x2460 <= o <= 0x24FF or 0x25A0 <= o <= 0x27BF
            or 0x2900 <= o <= 0x297F or 0x2B00 <= o <= 0x2BFF or 0x1F000 <= o <= 0x1FAFF or o == 0xFE0F)


def icon_calls(src):
    """The first argument of every icon(...) call in a script, as written (the function's own definition left out)."""
    out = []
    for m in re.finditer(r"(?<![\w.$])icon\(", src):
        if src[max(0, m.start() - 9):m.start()] == "function ":
            continue
        i, depth, quote, arg = m.end(), 0, None, ""
        while i < len(src):
            ch = src[i]
            if quote:
                if ch == "\\":
                    arg += src[i:i + 2]
                    i += 2
                    continue
                if ch == quote:
                    quote = None
            elif ch in "\"'`":
                quote = ch
            elif ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif ch == "," and depth == 0:
                break
            arg += ch
            i += 1
        out.append(arg.strip())
    return out


def name_values(arg, files):
    """The icon names an icon() argument can give: literal names, both sides of ?: and ||, and the maps in MAPS.
    Returns (names, the parts that can't be checked)."""
    arg = arg.strip()
    if re.fullmatch(r'"[^"]*"|\'[^\']*\'', arg):
        return [arg[1:-1]], []
    m = re.fullmatch(r"(.+?)\?(.+?):(.+)", arg)
    if m and "?" not in m.group(2):
        a, b = name_values(m.group(2), files), name_values(m.group(3), files)
        return a[0] + b[0], a[1] + b[1]
    if "||" in arg:
        parts = [name_values(p, files) for p in arg.split("||")]
        return [n for p in parts for n in p[0]], [u for p in parts for u in p[1]]
    for form, fname, where, values in MAPS:
        if re.fullmatch(form, arg):
            block = re.search(where, files[fname], re.S)
            if not block:
                return [], [f"{arg} (its map isn't written as {where!r} in {fname})"]
            return re.findall(values, block.group(1)), []
    return [], [arg]


def lint(files):
    """Every fault as (kind, message), and what was counted."""
    fail = []
    rules, icons = parse_icons(files["icons.js"])

    # source: one set
    for name, src in files.items():
        if name == "icons.js":
            continue
        for m in re.finditer(r"Object\.assign\(ICONS|(?<![\w$])ICONS\s*(?:\[[^\]]*\]|\.\w+)\s*=(?!=)", src):
            fail.append(("source", f"{name}:{src.count(chr(10), 0, m.start()) + 1} adds to ICONS outside icons.js"))
        for m in re.finditer(r"viewBox[=\"', ]+0 0 24 24", src):
            fail.append(("source", f"{name}:{src.count(chr(10), 0, m.start()) + 1} draws its own 24 px icon"))
    if len(icons) < 10:
        fail.append(("source", f"icons.js: ICONS has {len(icons)} icons; the parser lost its shape"))

    # stroke and fill: the rules, icon() and the markup
    for k, v in BOARD.items():
        if rules.get(k) != v:
            fail.append(("stroke" if k == "stroke" else "margin", f"icons.js: ICON_RULES.{k} is {rules.get(k)}, the board's is {v}"))
    body = files["icons.js"][files["icons.js"].find("function icon("):]
    if 'setAttribute("stroke-width", String(ICON_RULES.stroke))' not in body:
        fail.append(("stroke", "icons.js: icon() doesn't draw with ICON_RULES.stroke"))
    if 'setAttribute("fill", "none")' not in body:
        fail.append(("fill", 'icons.js: icon() doesn\'t draw with fill="none"'))
    for name, markup in icons.items():
        for attr, _ in ATTR.findall(markup):
            if attr in ("stroke-width", "stroke", "style", "vector-effect"):
                fail.append(("stroke", f"icon {name}: sets {attr} itself"))
            elif attr in ("fill", "fill-opacity", "fill-rule"):
                fail.append(("fill", f"icon {name}: sets {attr}"))
            elif attr in ("transform", "x1", "x2", "y1", "y2", "points", "cx", "cy", "r", "rx", "ry",
                          "x", "y", "width", "height", "d"):
                if attr == "transform":
                    fail.append(("margin", f"icon {name}: a transform can't be checked against the margin"))
            else:
                fail.append(("stroke", f"icon {name}: unexpected attribute {attr}"))
    for sel, decl in css_rules(files["index.html"]):
        if not re.search(r"\bsvg\b|\.ic(?![\w-])", sel):
            continue
        if re.search(r"(?<![\w-])stroke-width\s*:", decl):
            fail.append(("stroke", f"index.html: `{sel}` sets an icon's stroke-width"))
        if re.search(r"(?<![\w-])fill\s*:", decl):
            fail.append(("fill", f"index.html: `{sel}` fills an icon"))

    # margin
    lo, hi = BOARD["margin"], BOARD["grid"] - BOARD["margin"]
    for name, markup in icons.items():
        try:
            box = bounds(markup)
        except (ValueError, KeyError, IndexError) as e:
            fail.append(("margin", f"icon {name}: {e}"))
            continue
        if name in MARGIN_EXCEPTIONS:
            want = MARGIN_EXCEPTIONS[name]
            if any(abs(a - b) > 0.01 for a, b in zip(box, want, strict=True)):
                fail.append(("margin", f"icon {name}: bounds {tuple(round(v, 2) for v in box)}, recorded {want}"))
        elif min(box) < lo - 1e-6 or max(box) > hi + 1e-6:
            fail.append(("margin", f"icon {name}: bounds {tuple(round(v, 2) for v in box)} leave the {lo}–{hi} live area"))

    # names
    calls = 0
    for fname in NAME_FILES:
        for arg in icon_calls(files[fname]):
            calls += 1
            names, unknown = name_values(arg, files)
            for u in unknown:
                fail.append(("names", f"{fname}: icon({u}) can't be checked; give a name or a map listed in MAPS"))
            for n in names:
                if n not in icons:
                    fail.append(("names", f"{fname}: icon({arg}) can give {n!r}, which isn't in icons.js"))
    vb = re.search(r"const VIEWS = \{(.*?)\n\};", files["app.js"], re.S)
    views = set(re.findall(r"^  (\w+): \{", vb.group(1), re.M)) if vb else set()
    if not views:
        fail.append(("names", "app.js: the VIEWS table wasn't found"))
    for fname in NAME_FILES:
        views |= set(re.findall(r"^VIEWS\.(\w+) = \{", files[fname], re.M))
    vm = re.search(MAPS[0][2], files["app.js"], re.S)
    have = dict(re.findall(r'(\w+):\s*"([^"]*)"', vm.group(1))) if vm else {}
    for v in sorted(views - set(have)):
        fail.append(("names", f"app.js: view {v} has no icon in VIEW_ICONS"))

    # glyphs
    allowed = {}
    for fname, piece, mark in TEXT_MARKS:
        lines = [n for n, line in enumerate(files[fname].splitlines(), 1) if piece in line]
        if len(lines) != 1:
            fail.append(("glyphs", f"{fname}: the text mark {mark} at {piece!r} is on {len(lines)} lines, not 1; update TEXT_MARKS"))
        for n in lines:
            allowed.setdefault((fname, n), []).append(mark)
    for fname in GLYPH_FILES:
        for n, line in enumerate(files[fname].splitlines(), 1):
            left = list(allowed.get((fname, n), []))
            for ch in line:
                if not is_icon_glyph(ch):
                    continue
                if ch in left:
                    left.remove(ch)
                else:
                    fail.append(("glyphs", f"{fname}:{n} has {ch} (U+{ord(ch):04X}) where an icon or a word belongs"))
    app = files["app.js"]
    tables = app[app.find("const NAMES = {"):app.find("function fileInfo(")]
    for key, tag in re.findall(r'^\s*"?([\w.+-]+)"?: \["\w+", "([^"]*)"', tables, re.M):
        if not re.fullmatch(r"[A-Z0-9#+]*", tag):
            fail.append(("glyphs", f"app.js: the file tag for {key} is {tag!r}; a tag is letters, or the file icon"))
    return fail, {"icons": len(icons), "calls": calls}


def report(files, out=sys.stdout):
    fail, n = lint(files)
    for kind, msg in fail:
        print(f"  {kind}: {msg}", file=out)
    print(f"icon lint: {n['icons']} icons, {n['calls']} icon() calls in {len(NAME_FILES)} files, "
          f"{len(GLYPH_FILES)} files read for glyphs: {len(fail)} failures", file=out)
    return fail


def planted(files, plant):
    kind, fname, old, new = plant
    if files[fname].count(old) != 1:
        raise AssertionError(f"plant {kind}: {old!r} is in {fname} {files[fname].count(old)} times, not once")
    return {**files, fname: files[fname].replace(old, new)}


class IconLint(unittest.TestCase):
    def test_the_page_keeps_the_icon_rules(self):
        fail, _ = lint(load(ROOT))
        self.assertEqual(fail, [], "\n" + "\n".join(f"{k}: {m}" for k, m in fail))

    def test_each_planted_fault_is_caught_as_its_kind(self):
        files = load(ROOT)
        self.assertEqual({p[0] for p in PLANTS}, {"source", "margin", "stroke", "fill", "names", "glyphs"})
        for plant in PLANTS:
            with self.subTest(plant=plant[0], text=plant[3][:40]):
                kinds = {k for k, _ in lint(planted(files, plant))[0]}
                self.assertIn(plant[0], kinds)

    def test_the_bounds_measure_arcs_and_curves(self):
        self.assertEqual(tuple(round(v, 3) for v in bounds('<path d="M4 12a8 8 0 0 1 16 0"/>')), (4, 4, 20, 12))
        self.assertEqual(tuple(round(v, 3) for v in bounds('<path d="M4 12C4 4 20 4 20 12"/>')), (4, 6, 20, 12))
        self.assertEqual(tuple(round(v, 3) for v in bounds('<circle cx="12" cy="12" r="8.5"/>')), (3.5, 3.5, 20.5, 20.5))


# Earthshine, the design board's `shine`, kept exactly: the lit crescent and the two cuts that make it three members.
CRESCENT = "M11.96 3.64A13 13 0 1 1 11.96 28.36A12.6 12.6 0 0 0 11.96 3.64Z"
CUTS = ("M20.46 11.99L30.86 2.62", "M20.46 20.01L30.86 29.38")
OLD_MARK = "M9 21l4-10 3 7 2-4 5 7"  # the spark line in a blue square it replaced


class Logo(unittest.TestCase):
    def test_the_logo_is_earthshine_everywhere_it_is_drawn(self):
        for rel in ("lunete/static/index.html", "lunete/static/brand/icon.svg", "lunete/static/brand/mask.svg",
                    "docs/img/banner-light.svg", "docs/img/banner-dark.svg"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            with self.subTest(rel):
                self.assertIn(CRESCENT, text)
                for cut in CUTS:
                    self.assertIn(cut, text)
                self.assertNotIn(OLD_MARK, text)
        self.assertNotIn(OLD_MARK, (ROOT / "lunete/server.py").read_text(encoding="utf-8"))

    def test_the_png_icons_are_their_sizes(self):
        for name, size in (("icon-32.png", 32), ("icon-180.png", 180)):
            data = (ROOT / "lunete/static/brand" / name).read_bytes()
            self.assertEqual((data[:8], int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")), (b"\x89PNG\r\n\x1a\n", size, size), name)


if __name__ == "__main__":
    files = load(Path(sys.argv[sys.argv.index("--root") + 1]) if "--root" in sys.argv else ROOT)
    if "--plant" in sys.argv:
        caught = 0
        for plant in PLANTS:
            print(f"planted {plant[0]} in {plant[1]}: {plant[3][:60]!r}")
            kinds = {k for k, _ in report(planted(files, plant))}
            caught += plant[0] in kinds
            print(f"  -> {'caught' if plant[0] in kinds else 'MISSED'} as {plant[0]}")
        print(f"planted-fault control: {caught} of {len(PLANTS)} plants caught")
        sys.exit(0 if caught == len(PLANTS) else 1)
    sys.exit(1 if report(files) else 0)
