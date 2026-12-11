# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""Every picture the README and the guide point at is there, is a real image, is small, and says what it shows.

Covers `<img src>`, `<source srcset>` (the dark half of a light/dark pair) and `![alt](path)` in README.md and docs/*.md.
Pictures on other sites (badges) are not checked: only paths inside the repo. The README names its pictures by their
raw.githubusercontent.com address on main, so PyPI can show them too; those are checked as the repo file they name.
Standard library only."""
import os
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
MAX_BYTES = 600 * 1024
PNG = b"\x89PNG\r\n\x1a\n"
RAW = "https://raw.githubusercontent.com/alexb-joat/lunete/main/"  # the README's pictures, for PyPI's page


def _local(path):
    return bool(path) and not re.match(r"^[a-z][a-z0-9+.-]*:", path, re.I) and not path.startswith("//") and not path.startswith("#")


class _Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []  # (kind, path, alt, line)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "img":
            self.found.append(("img", a.get("src") or "", a.get("alt"), self.getpos()[0]))
        elif tag == "source" and a.get("srcset"):
            for part in a["srcset"].split(","):
                self.found.append(("source", part.split()[0], None, self.getpos()[0]))


def references():
    """(doc, kind, path, alt, line) for every local picture the docs use."""
    out = []
    for doc in DOCS:
        text = doc.read_text(encoding="utf-8")
        tags = _Tags()
        tags.feed(text)
        for kind, path, alt, line in tags.found:
            out.append((doc, kind, path, alt, line))
        for m in re.finditer(r"!\[([^\]]*)\]\(([^)\s]+)", text):
            out.append((doc, "markdown", m.group(2), m.group(1), text.count("\n", 0, m.start()) + 1))
    out = [(d, k, os.path.relpath(ROOT / p[len(RAW):], d.parent) if p.startswith(RAW) else p, a, n) for d, k, p, a, n in out]
    return [r for r in out if _local(r[2])]


def _where(doc, line):
    return f"{doc.relative_to(ROOT).as_posix()}:{line}"


class DocsImagesTest(unittest.TestCase):
    def test_the_docs_use_pictures(self):
        # If the parsing ever stops finding them, the checks below would pass on nothing.
        paths = {Path(p).name for _, _, p, _, _ in references()}
        for name in ("live-light.png", "live-dark.png", "details-dark.png", "alerts-dark.png"):
            self.assertIn(name, paths)

    def test_every_picture_exists_and_is_an_image(self):
        for doc, _kind, path, _alt, line in references():
            with self.subTest(picture=path, where=_where(doc, line)):
                f = (doc.parent / path).resolve()
                self.assertTrue(f.is_file(), f"{_where(doc, line)}: {path} does not exist")
                self.assertTrue(f.is_relative_to(ROOT), f"{_where(doc, line)}: {path} points outside the repo")
                head = f.read_bytes()[:512]
                if f.suffix.lower() == ".png":
                    self.assertTrue(head.startswith(PNG), f"{path} is not a PNG file")
                elif f.suffix.lower() == ".svg":
                    self.assertRegex(head.decode("utf-8", "replace").lstrip("﻿ \t\r\n"), r"^<(\?xml|svg|!--)", f"{path} is not an SVG file")
                    self.assertIn(b"<svg", f.read_bytes(), f"{path} has no <svg> element")
                else:
                    self.fail(f"{path}: a picture should be PNG or SVG")

    def test_every_picture_is_small(self):
        for doc, _kind, path, _alt, line in references():
            f = (doc.parent / path).resolve()
            if f.is_file():
                with self.subTest(picture=path):
                    self.assertLess(f.stat().st_size, MAX_BYTES, f"{_where(doc, line)}: {path} is {f.stat().st_size // 1024} KB; keep each under 600 KB")

    def test_every_picture_has_alt_text(self):
        for doc, kind, path, alt, line in references():
            if kind in ("img", "markdown"):  # a <source> takes its alt text from the <img> beside it
                with self.subTest(picture=path, where=_where(doc, line)):
                    self.assertTrue((alt or "").strip(), f"{_where(doc, line)}: {path} has no alt text")

    def test_every_picture_pair_has_an_img(self):
        # A <source> without an <img> in the same <picture> shows nothing at all.
        for doc in DOCS:
            text = doc.read_text(encoding="utf-8")
            for m in re.finditer(r"<picture>(.*?)</picture>", text, re.S):
                with self.subTest(doc=doc.name, picture=m.group(1).strip()[:60]):
                    self.assertRegex(m.group(1), r"<img\b", f"{doc.name}: a <picture> with no <img>")


if __name__ == "__main__":
    unittest.main()
