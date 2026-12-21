# The city list that ships with Lunete

`cities.tsv` is the list Settings › Look › Place offers for Follow the sun: 5,931 cities in 244 countries and
territories, 160 KB. The page fetches it from Lunete's own server when Settings opens and works out sunrise and
sunset from the coordinates (`../sun.js`); nothing is looked up online. A place that isn't on the list is typed as
latitude and longitude.

**Credit:** the list is made from [GeoNames](https://www.geonames.org/) data, licensed under the
[Creative Commons Attribution 4.0 License](https://creativecommons.org/licenses/by/4.0/). GeoNames provides it
"as is", without warranty of accuracy, timeliness or completeness. Lunete names it in three places: the header of
`cities.tsv`, this file, and one line under Place in Settings › Look. This file is not served; it ships in the source
tree and in the wheel beside the list.

**What was changed:** `tools/cities.py` trims GeoNames' files to the cities with more than 100,000 people plus every
capital (Alex, 18 Dec 2026), drops sections of cities and places that no longer exist, keeps the name, the country
code and the coordinates rounded to two decimals, adds the region where one country has two cities of the same
name, and sorts the rows biggest first. Country names come from `countryInfo.txt`.

| File | From | Downloaded | Last-Modified on the server | SHA-256 (first 16) |
|---|---|---|---|---|
| `cities15000.zip` | https://download.geonames.org/export/dump/ | 18 Dec 2026 | 18 Dec 2026 02:51:58 GMT | `06983a085103c092` |
| `admin1CodesASCII.txt` | same | 18 Dec 2026 | | `e70739fd1214e071` |
| `countryInfo.txt` | same | 18 Dec 2026 | | `79f8f59ea01cbb40` |

The licence and the "as is" wording are quoted from GeoNames' `readme.txt` in the same folder, read on 18 Dec 2026.
To refresh the list, download the three files again and run `python3 tools/cities.py FOLDER`; then update this table.
