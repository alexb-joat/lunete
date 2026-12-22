// SPDX-License-Identifier: FSL-1.1-ALv2
// SPDX-FileCopyrightText: 2026 Alex Bubnov
"use strict";
/* Follow the sun: Dawn from sunrise, Dusk from sunset, worked out on this computer from the place in Settings > Look.
   Nothing is looked up online. Sunrise and sunset are the moments the sun's top edge crosses the horizon (the sun's
   centre 0.833 degrees below it, refraction included), by the U.S. Naval Observatory's "Almanac for Computers" method;
   tests/test_sun.py holds it within a minute of the Astral library (two above 60 degrees of latitude). Where the sun doesn't rise or set that day, as in
   the far north in winter, the page stays in the half that fits: Dusk if it never rises, Dawn if it never sets.
   Loaded before first-paint.js, so the first frame already wears the right half; app.js schedules the switches. */
const LuneteSun = (() => {
  const HOUR = 3600000, DAY = 24 * HOUR, RAD = Math.PI / 180;
  /* The sunrise (rising) or sunset on the UTC date that starts at dayStart, at lat/lon in degrees (east and north
     positive): a time in ms, or "up" where the sun stays up that day, "down" where it stays down. */
  function crossing(dayStart, lat, lon, rising) {
    const date = new Date(dayStart), y = date.getUTCFullYear(), mo = date.getUTCMonth() + 1, d = date.getUTCDate();
    const N = Math.floor(275 * mo / 9) - Math.floor((mo + 9) / 12) * (1 + Math.floor((y - 4 * Math.floor(y / 4) + 2) / 3)) + d - 30;
    const lh = lon / 15, local = rising ? 6 : 18, t = N + (local - lh) / 24, M = 0.9856 * t - 3.289;
    const L = (M + 1.916 * Math.sin(M * RAD) + 0.020 * Math.sin(2 * M * RAD) + 282.634 + 720) % 360;
    let RA = (Math.atan(0.91764 * Math.tan(L * RAD)) / RAD + 360) % 360;
    RA = (RA + Math.floor(L / 90) * 90 - Math.floor(RA / 90) * 90) / 15;
    const sinD = 0.39782 * Math.sin(L * RAD), cosD = Math.cos(Math.asin(sinD));
    const cosH = (Math.cos(90.833 * RAD) - sinD * Math.sin(lat * RAD)) / (cosD * Math.cos(lat * RAD));
    if (cosH > 1) return "down";
    if (cosH < -1) return "up";
    const H = (rising ? 360 - Math.acos(cosH) / RAD : Math.acos(cosH) / RAD) / 15;
    const ut = ((H + RA - 0.06571 * t - 6.622 - lh) % 24 + 24) % 24;
    // The method gives an hour of the UT day; the event is the one nearest its local-time guess, which may fall on
    // the UT day before or after (Auckland's sunrise, Honolulu's sunset).
    const guess = dayStart + (local - lh) * HOUR, at = dayStart + ut * HOUR;
    return at + Math.round((guess - at) / DAY) * DAY;
  }
  const valid = (lat, lon) => typeof lat === "number" && typeof lon === "number" && Number.isFinite(lat) && Number.isFinite(lon)
    && Math.abs(lat) <= 90 && Math.abs(lon) <= 180;
  /* Every sunrise and sunset from `from` up to `to` (ms), in time order: [{at, half}], half "dawn" at sunrise and
     "dusk" at sunset. */
  function events(from, to, lat, lon) {
    if (!valid(lat, lon)) return [];
    const out = [], add = (at, half) => { if (at >= from && at < to) out.push({ at, half }); };
    for (let day = Math.floor(from / DAY) * DAY - DAY; day <= to + DAY; day += DAY) {
      // On the days polar night or midnight sun begins or ends, the method can give one crossing without its partner
      // (a sunrise, then "down" for that evening). The sun then only grazes the horizon, so the lone one isn't an
      // event: believed, it would hold the wrong half until the next, days or weeks on.
      const rise = crossing(day, lat, lon, true), set = crossing(day, lat, lon, false);
      if (typeof rise === "number" && set !== "down" && crossing(day - DAY, lat, lon, false) !== "up") add(rise, "dawn");
      if (typeof set === "number" && rise !== "down" && crossing(day + DAY, lat, lon, true) !== "up") add(set, "dusk");
    }
    return out.sort((a, b) => a.at - b.at);
  }
  /* The half to wear at `now` and when the next switch comes: {half, next, polar}. next is null where the sun stays
     up or down for the next two days (look again later); polar is "night" or "day" there, else null. Null for a
     place that isn't one. */
  function state(now, lat, lon) {
    if (!valid(lat, lon)) return null;
    const near = events(now - 2 * DAY, now + 2 * DAY, lat, lon);
    const before = near.filter(e => e.at <= now).pop(), after = near.find(e => e.at > now);
    if (before || after) return { half: before ? before.half : after.half === "dawn" ? "dusk" : "dawn", next: after ? after.at : null, polar: null };
    const day = Math.floor(now / DAY) * DAY, down = [true, false].some(rising => crossing(day, lat, lon, rising) === "down");
    return down ? { half: "dusk", next: null, polar: "night" } : { half: "dawn", next: null, polar: "day" };
  }
  return { events, state };
})();
