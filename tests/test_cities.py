# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Follow the sun's city list (`lunete/static/places/cities.tsv`, written by tools/cities.py from GeoNames): it
credits GeoNames and its licence, every row reads, the country codes are named, names are told apart within a
country, and it stays small enough to fetch when Settings opens."""
import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

NODE = shutil.which("node")
PLACES = Path(__file__).resolve().parent.parent / "lunete" / "static" / "places"


def read():
    text = (PLACES / "cities.tsv").read_text(encoding="utf-8")
    head = [line for line in text.splitlines() if line.startswith("#")]
    countries = dict(line[1:].split("\t") for line in text.splitlines() if line.startswith("="))
    rows = [line.split("\t") for line in text.splitlines() if line and line[0] not in "#="]
    return text, head, countries, rows


class CityList(unittest.TestCase):
    def test_it_credits_geonames_and_the_licence(self):
        text, head, _, _ = read()
        self.assertIn("GeoNames (https://www.geonames.org/)", " ".join(head))
        self.assertIn("CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)", " ".join(head))
        sources = (PLACES / "SOURCES.md").read_text(encoding="utf-8")
        self.assertIn("Creative Commons Attribution 4.0", sources)
        self.assertIn(f"{len(read()[3]):,} cities", sources, "SOURCES.md's count is out of date")

    def test_every_row_reads(self):
        _, _, countries, rows = read()
        self.assertGreater(len(rows), 5000)
        for row in rows:
            with self.subTest(row=row):
                self.assertEqual(len(row), 5)
                name, region, cc, lat, lon = row
                self.assertTrue(name and name.strip() == name)
                self.assertIn(cc, countries)
                self.assertLessEqual(abs(float(lat)), 90)
                self.assertLessEqual(abs(float(lon)), 180)
                self.assertRegex(lat + lon, r"^-?\d+\.\d\d-?\d+\.\d\d$")

    def test_each_city_is_told_apart_within_its_country(self):
        _, _, _, rows = read()
        keys = [(name, region, cc) for name, region, cc, _, _ in rows]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertIn(("Springfield", "Illinois", "US"), keys)

    def test_the_places_people_here_look_for_are_on_it(self):
        _, _, countries, rows = read()
        names = {(r[0], r[2]) for r in rows}
        for place in (("Belgrade", "RS"), ("Novi Sad", "RS"), ("Moscow", "RU"), ("Saint Petersburg", "RU"), ("Vatican City", "VA")):
            self.assertIn(place, names)
        self.assertEqual(countries["RS"], "Serbia")
        self.assertEqual([r[0] for r in rows if r[0].startswith("Paris")][0], "Paris", "biggest first, so Paris leads its districts")

    def test_it_stays_small(self):
        self.assertLess((PLACES / "cities.tsv").stat().st_size, 200_000)


@unittest.skipIf(not NODE and not os.environ.get("CI"), "Node is not installed here, so the page's search can't run (CI has it)")
class CitySearch(unittest.TestCase):
    """The page's own search (`fold` and `findCities` in app.js), cut out of the file and run in Node."""

    def found(self, *typed: str) -> list[list[str]]:
        app = (PLACES.parent / "app.js").read_text(encoding="utf-8")
        fold = re.search(r"^const PLAIN = .*?^const fold = .*?;$", app, re.M | re.S).group(0)
        find = re.search(r"^function findCities\(.*?^}$", app, re.M | re.S).group(0)
        names = [r[0] for r in read()[3]]
        script = (f"{fold}\n{find}\nconst [names, typed] = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
                  "const list = names.map(n => ({ label: n, key: fold(n) }));"
                  "process.stdout.write(JSON.stringify(typed.map(t => findCities(list, t).map(c => c.label))));")
        out = subprocess.run([NODE, "-e", script], input=json.dumps([names, typed]), capture_output=True, text=True,
                             encoding="utf-8", timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_letters_without_a_plain_form_are_found_by_the_plain_letter(self):
        # Until 22 Dec 2026 only accents that Unicode splits off were dropped, so 98 cities needed their own letters.
        want = {"lodz": "Łódź", "wroclaw": "Wrocław", "diyarbakir": "Diyarbakır", "thu duc": "Thủ Đức",
                "xi'an": "Xi’an", "xian": "Xi’an", "Xi’an": "Xi’an", "Łódź": "Łódź"}
        for (typed, city), got in zip(want.items(), self.found(*want), strict=True):
            with self.subTest(typed=typed):
                self.assertIn(city, got)

    def test_every_city_is_found_with_a_plain_keyboard(self):
        app = (PLACES.parent / "app.js").read_text(encoding="utf-8")
        fold = re.search(r"^const PLAIN = .*?^const fold = .*?;$", app, re.M | re.S).group(0)
        script = f"{fold}\nprocess.stdout.write(JSON.stringify(JSON.parse(require('fs').readFileSync(0, 'utf8')).map(fold)));"
        out = subprocess.run([NODE, "-e", script], input=json.dumps([r[0] for r in read()[3]]), capture_output=True,
                             text=True, encoding="utf-8", timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual([k for k in json.loads(out.stdout) if not k.isascii()], [])


if __name__ == "__main__":
    unittest.main()
