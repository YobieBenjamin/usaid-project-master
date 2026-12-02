"""Which location values get a page of their own (shared by the USAID and State findability generators).

A value gets a page only when it is
  - a country or territory of ISO 3166-1 (the ISO3 code and names that country_converter ships), matched by its
    ISO3 code or by its exact short or official name (any letter case),
  - a former country named in HISTORICAL, or
  - a named region in REGIONS (regions and regional programs as USAID, ForeignAssistance.gov and USAspending name them).
Everything else (numeric codes, office and program names, fragments such as "Republic of" or "STATE OF" left by
names that were split at a comma, lists of several countries in one value) is unassigned or unrecognized: it is
counted on the methodology page and gets no page. Needs country_converter (in requirements.txt)."""
from __future__ import annotations

import re

HISTORICAL = {
    "yugoslavia": "Yugoslavia",
    "serbia and montenegro (former)": "Serbia and Montenegro (former)",
    "serbia and montenegro": "Serbia and Montenegro (former)",
    "vietnam (south), republic of": "Vietnam (South), Republic of",
    "congo pr [formerly congo]": "Congo PR [formerly Congo]",
    "soviet union": "Soviet Union",
    "czechoslovakia": "Czechoslovakia",
    "netherlands antilles": "Netherlands Antilles",
}
ALIASES = {   # names the sources use that country_converter does not list exactly
    "china, republic of (taiwan)": "TWN",
    "congo, democratic republic of the": "COD", "congo (kinshasa)": "COD", "congo (brazzaville)": "COG",
    "korea, democratic republic of": "PRK", "korea, republic of": "KOR", "burma": "MMR",
    "west bank and gaza": "PSE", "macedonia, fyr": "MKD",
}
REGIONS = {r.lower(): r for r in [
    "World", "Africa", "Asia", "Latin America", "Middle East", "Oceania", "South America", "West Indies",
    "North & Central America", "South & Central Asia", "Far East Asia",
    "Africa Regional", "Asia Regional", "Asia Region", "Caribbean Region", "Caribbean Regional",
    "Central America Region", "Central America Regional", "Central America and Caribbean Region",
    "Central and Eastern Europe Region", "Eastern Africa Region", "Eastern Asia Region", "Eastern Europe Region",
    "Eurasia Region", "Europe Region", "Europe and Eurasia Region", "Latin America and Caribbean Region",
    "Latin American Regional", "Middle East Region", "Middle East and North Africa Region", "Near East Regional",
    "Oceania Region", "Sahel Regional", "South America Region", "South East Asia Region", "South Pacific Regional",
    "Southern Africa Region", "Southern Africa Regional", "Southern Asia Region", "Sub-Saharan Africa Region",
    "West Africa Region", "West Africa Regional", "Andean Regional", "East Africa (Regional Dev Office)", "REDSO/ESA",
    "Western Hemisphere Region", "South and Central Asia Region", "East Asia and Pacific Region",
    "Africa, Regional", "Asia, Regional", "Europe, Regional", "Western Hemisphere, Regional", "Middle East, Regional",
    "Global", "Worldwide",
]}

_ISO = None


def _iso():
    """{ISO3: short name}, {lowercase short or official name: ISO3} from country_converter."""
    global _ISO
    if _ISO is None:
        import logging
        logging.getLogger("country_converter").setLevel(logging.ERROR)
        import country_converter as coco
        d = coco.CountryConverter().data
        codes = {r.ISO3: r.name_short for r in d.itertuples() if isinstance(r.ISO3, str) and re.fullmatch(r"[A-Z]{3}", r.ISO3)}
        names = {}
        for r in d.itertuples():
            if r.ISO3 in codes:
                for n in (r.name_short, r.name_official):
                    if isinstance(n, str):
                        names.setdefault(n.strip().lower(), r.ISO3)
        _ISO = codes, names
    return _ISO


def classify(name, iso3=None):
    """-> (kind, canonical name, ISO3 or '') with kind 'country', 'former country' or 'region'; None when unrecognized."""
    n = (name or "").strip()
    if not n or re.fullmatch(r"[\d\s.\-]+", n):
        return None
    codes, names = _iso()
    key = n.lower()
    if key in HISTORICAL:
        return "former country", HISTORICAL[key], ""
    if key in REGIONS:
        return "region", REGIONS[key], ""
    if key in ALIASES:
        return "country", codes[ALIASES[key]], ALIASES[key]
    if key in names:
        code = names[key]
        return "country", codes[code], code
    if iso3 in codes and len(n) > 3 and n.lower() == codes[iso3].lower():
        return "country", codes[iso3], iso3
    return None
