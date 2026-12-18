# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Lunete's city list for Follow the sun, written from GeoNames' free dump (CC BY 4.0).

Settings > Look > Place offers these cities by name; the page works out sunrise and sunset from their coordinates
(lunete/static/sun.js), so nothing is looked up online. Anyone whose place isn't here types latitude and longitude.

Which cities: every one in GeoNames' cities15000 with more than 100,000 people, plus every capital whatever its size
(Alex, 18 Dec 2026), leaving out sections of cities and places that are gone. Each row keeps the name, the country
and the coordinates to two decimals (about a kilometre, a few seconds of sunrise); the region is added only where a
country has two cities of that name. Rows go biggest first, so a search lists Paris before Paris 11 Popincourt.

Download the three files into one folder first (about 3.4 MB; this tool itself makes no network call):

    https://download.geonames.org/export/dump/cities15000.zip   (unzip it: cities15000.txt)
    https://download.geonames.org/export/dump/admin1CodesASCII.txt
    https://download.geonames.org/export/dump/countryInfo.txt

    python3 tools/cities.py FOLDER             write lunete/static/places/cities.tsv
    python3 tools/cities.py FOLDER --dry-run   write nothing; print the counts and the size it would write

Then record the download date in lunete/static/places/SOURCES.md. Standard library only.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "lunete" / "static" / "places" / "cities.tsv"
MIN_PEOPLE = 100_000
# GeoNames feature codes left out: a section of a city (Paris's arrondissements, which would crowd out Paris itself),
# a historical, abandoned or destroyed place.
SKIP = {"PPLX", "PPLH", "PPLQ", "PPLW"}
HEADER = ("# Lunete's city list for Follow the sun, biggest first: name, region (only where a country has two of that name), country\n"
          "# code, latitude, longitude. Lines starting with = name the countries.\n"
          "# From GeoNames (https://www.geonames.org/), cities15000, admin1CodesASCII and countryInfo, licensed under\n"
          "# CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). Trimmed by tools/cities.py; see SOURCES.md.\n")


def build(folder: Path) -> tuple[str, dict]:
    countries = {}
    for line in (folder / "countryInfo.txt").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            f = line.split("\t")
            countries[f[0]] = f[4]
    regions = {}
    for line in (folder / "admin1CodesASCII.txt").read_text(encoding="utf-8").splitlines():
        f = line.split("\t")
        regions[f[0]] = f[1]
    rows = []
    for line in (folder / "cities15000.txt").read_text(encoding="utf-8").splitlines():
        f = line.split("\t")
        name, lat, lon, code, cc, admin1, people = f[1], float(f[4]), float(f[5]), f[7], f[8], f[10], int(f[14] or 0)
        if (people > MIN_PEOPLE or code == "PPLC") and code not in SKIP and cc in countries and "\t" not in name:
            rows.append((name, regions.get(f"{cc}.{admin1}", ""), cc, lat, lon, people))
    twice = Counter((r[0], r[2]) for r in rows)
    kept, seen = [], set()
    for name, region, cc, lat, lon, _people in sorted(rows, key=lambda r: -r[5]):
        region = region if twice[(name, cc)] > 1 else ""
        if (name, region, cc) in seen:  # same name in the same region: the bigger one stays
            continue
        seen.add((name, region, cc))
        kept.append((name, region, cc, lat, lon))
    used = sorted({r[2] for r in kept})
    text = HEADER + "".join(f"={cc}\t{countries[cc]}\n" for cc in used) \
        + "".join(f"{n}\t{r}\t{cc}\t{lat:.2f}\t{lon:.2f}\n" for n, r, cc, lat, lon in kept)
    return text, {"cities": len(kept), "countries": len(used), "with region": sum(1 for r in kept if r[1]),
                  "dropped as same name and region": len(rows) - len(kept)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Write Lunete's city list for Follow the sun from GeoNames' dump files.")
    ap.add_argument("folder", type=Path, help="folder holding cities15000.txt, admin1CodesASCII.txt and countryInfo.txt")
    ap.add_argument("--dry-run", action="store_true", help="write nothing; print what would be written")
    a = ap.parse_args(argv)
    missing = [n for n in ("cities15000.txt", "admin1CodesASCII.txt", "countryInfo.txt") if not (a.folder / n).is_file()]
    if missing:
        print(f"cities.py: {a.folder} has no {', '.join(missing)}; download them as this tool's --help shows", file=sys.stderr)
        return 2
    text, counts = build(a.folder)
    size = len(text.encode("utf-8"))
    print(", ".join(f"{v} {k}" for k, v in counts.items()) + f"; {size:,} bytes")
    if not a.dry_run:
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
