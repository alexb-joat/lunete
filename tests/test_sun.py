# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Follow the sun's maths (`lunete/static/sun.js`): sunrise and sunset within a minute of the Astral library (two
above 60 degrees of latitude, where the sun meets the horizon at a shallow angle and the almanac method drifts:
Reykjavik in December comes out 76 s early), the half
the page wears at a given moment, the next switch, and the far north and south, where the sun can stay down or up all day.

The page's own file runs in Node, so these tests check the code the browser runs, not a copy of it. The expected times
were computed on 18 Dec 2026 with Astral 3.2 (`astral.sun.sunrise` / `sunset`, observer at sea level, times in UTC) for
the same coordinates; they are written out here so the test needs nothing but Node. GitHub's runners ship Node, so in CI
a missing Node fails; on a computer without it the tests are skipped and say so.
"""
import json
import math
import os
import shutil
import subprocess
import unittest
from datetime import datetime, timezone
from pathlib import Path

SUN_JS = Path(__file__).resolve().parent.parent / "lunete" / "static" / "sun.js"
NODE = shutil.which("node")

# place, lat, lon, Astral's sunrise and sunset for that UTC date
ASTRAL = [
    ("Belgrade, 17 Dec", 44.80401, 20.46513, "2026-12-17T06:10:22Z", "2026-12-17T14:57:59Z"),
    ("Belgrade, 21 Jun", 44.80401, 20.46513, "2026-06-21T02:52:27Z", "2026-06-21T18:27:26Z"),
    ("Auckland, 17 Dec", -36.84853, 174.76349, "2026-12-17T16:57:00Z", "2026-12-17T07:37:03Z"),
    ("Honolulu, 17 Dec", 21.30694, -157.85834, "2026-12-17T17:02:42Z", "2026-12-17T03:52:20Z"),
    ("Reykjavik, 17 Dec", 64.13548, -21.89541, "2026-12-17T11:19:25Z", "2026-12-17T15:27:54Z"),
    ("Quito, 20 Mar", -0.22985, -78.52495, "2026-03-20T11:18:23Z", "2026-03-20T23:24:32Z"),
]
TROMSO = (69.6489, 18.95508)  # polar night from late November to mid January, midnight sun from late May to late July


def ms(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def run(expr):
    """The value of a JavaScript expression, evaluated after sun.js in a fresh context."""
    script = ("const vm = require('vm'), fs = require('fs');"
              "const ctx = vm.createContext({});"
              "vm.runInContext(fs.readFileSync(process.argv[1], 'utf8') + '\\n;globalThis.__out = JSON.stringify(' + process.argv[2] + ');', ctx);"
              "process.stdout.write(ctx.__out);")
    out = subprocess.run([NODE, "-e", script, str(SUN_JS), expr], capture_output=True, text=True, timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def altitude(at_ms, lat, lon):
    """The sun's top edge above the horizon in degrees, by the Astronomical Almanac's low-precision position (about
    0.01 degrees): a different method from sun.js's, so the two can disagree."""
    n = at_ms / 86400000 + 2440587.5 - 2451545.0
    g = math.radians(357.528 + 0.9856003 * n)
    lam = math.radians(280.460 + 0.9856474 * n + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    tilt = math.radians(23.439 - 4e-7 * n)
    ra, dec = math.atan2(math.cos(tilt) * math.sin(lam), math.cos(lam)), math.asin(math.sin(tilt) * math.sin(lam))
    hour = math.radians((18.697374558 + 24.06570982441908 * n) % 24 * 15 + lon) - ra
    la = math.radians(lat)
    return math.degrees(math.asin(math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(hour))) + 0.833


@unittest.skipIf(not NODE and not os.environ.get("CI"), "Node is not installed here, so sun.js can't run (CI has it)")
class SunTimes(unittest.TestCase):
    def test_sunrise_and_sunset_are_within_a_minute_of_astral(self):  # two minutes above 60 degrees
        for name, lat, lon, rise, sset in ASTRAL:
            day = ms(rise[:10] + "T00:00:00Z")
            got = run(f"LuneteSun.events({day - 86400000}, {day + 2 * 86400000}, {lat}, {lon})")
            for want, half in ((ms(rise), "dawn"), (ms(sset), "dusk")):
                with self.subTest(place=name, half=half):
                    near = [e for e in got if e["half"] == half and abs(e["at"] - want) < 3 * 3600000]
                    self.assertEqual(len(near), 1, got)
                    off = (near[0]["at"] - want) / 1000
                    self.assertLessEqual(abs(off), 60 if abs(lat) < 60 else 120, f"{name}: {half} off by {off:.0f} s")

    def test_events_alternate_and_come_in_time_order(self):
        for name, lat, lon, rise, _ in ASTRAL:
            day = ms(rise[:10] + "T00:00:00Z")
            with self.subTest(place=name):
                got = run(f"LuneteSun.events({day - 5 * 86400000}, {day + 5 * 86400000}, {lat}, {lon})")
                self.assertEqual(len(got), 20, got)
                self.assertEqual([e["at"] for e in got], sorted(e["at"] for e in got))
                self.assertTrue(all(a["half"] != b["half"] for a, b in zip(got, got[1:], strict=False)), got)

    def test_belgrade_17_dec_is_dawn_by_day_and_dusk_after_sunset(self):
        lat, lon = 44.80401, 20.46513
        morning = run(f"LuneteSun.state({ms('2026-12-17T09:40:00Z')}, {lat}, {lon})")  # 10:40 in Belgrade
        self.assertEqual(morning["half"], "dawn")
        self.assertLessEqual(abs(morning["next"] - ms("2026-12-17T14:57:59Z")), 60000)
        evening = run(f"LuneteSun.state({ms('2026-12-17T16:40:00Z')}, {lat}, {lon})")  # 17:40, after sunset
        self.assertEqual(evening["half"], "dusk")
        self.assertLessEqual(abs(evening["next"] - ms("2026-12-18T06:10:30Z")), 120000)  # the next morning's sunrise
        night = run(f"LuneteSun.state({ms('2026-12-17T03:00:00Z')}, {lat}, {lon})")  # 04:00, before sunrise
        self.assertEqual(night["half"], "dusk")

    def test_the_far_north_stays_in_the_half_that_fits(self):
        lat, lon = TROMSO
        winter = run(f"LuneteSun.state({ms('2026-12-17T11:00:00Z')}, {lat}, {lon})")
        self.assertEqual(winter, {"half": "dusk", "next": None, "polar": "night"})
        summer = run(f"LuneteSun.state({ms('2026-06-21T23:00:00Z')}, {lat}, {lon})")
        self.assertEqual(summer, {"half": "dawn", "next": None, "polar": "day"})
        self.assertEqual(run(f"LuneteSun.events({ms('2026-12-16T00:00:00Z')}, {ms('2026-12-19T00:00:00Z')}, {lat}, {lon})"), [])

    def test_the_far_south_is_the_other_way_round(self):
        lat, lon = -69.0, 39.6  # near Syowa Station, Antarctica
        self.assertEqual(run(f"LuneteSun.state({ms('2026-12-17T11:00:00Z')}, {lat}, {lon})")["half"], "dawn")
        self.assertEqual(run(f"LuneteSun.state({ms('2026-06-21T11:00:00Z')}, {lat}, {lon})")["half"], "dusk")

    def test_bad_coordinates_give_no_state(self):
        for lat, lon in (("null", "20"), ("44", "null"), ("91", "20"), ("44", "181"), ("NaN", "0")):
            with self.subTest(lat=lat, lon=lon):
                self.assertIsNone(run(f"LuneteSun.state({ms('2026-12-17T11:00:00Z')}, {lat}, {lon})"))

    def test_the_half_is_right_all_year_in_the_far_north_and_south(self):
        # Until 22 Dec 2026 the days when polar night or midnight sun begins or ends could wear the wrong half for 48
        # hours: that day has a sunrise but no sunset (or the other way round), and the lone one was believed.
        start, step, count = ms("2026-01-01T00:00:00Z"), 3 * 3600000, 365 * 8
        for lat, lon in [(66.6, 19), (68, 19), (68, -150), TROMSO, (72, -150), (78, -150), (86, 19), (-67, 19), (-78, 19)]:
            got = run(f"Array.from({{length: {count}}}, (_, i) => LuneteSun.state({start} + i * {step}, {lat}, {lon}).half)")
            wrong = []
            for i, half in enumerate(got):
                up = altitude(start + i * step, lat, lon)
                if abs(up) > 0.3 and half != ("dawn" if up > 0 else "dusk"):  # 0.3: closer than that, either is fair
                    wrong.append(datetime.fromtimestamp((start + i * step) / 1000, timezone.utc).strftime("%d %b %H:%M"))
            with self.subTest(lat=lat, lon=lon):
                self.assertEqual(wrong, [])


if __name__ == "__main__":
    unittest.main()
