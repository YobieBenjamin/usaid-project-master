#!/usr/bin/env python3
"""Static pages for search engines and AI assistants, generated from the published, validated results.

  python3 findability_pages.py [--root DIR]     DIR holds results/ and index.html (default: this repository)

Pages (under usaid/): the hub, one per country or region (5 projects or more, a recognized location, see places.py, and
a total above $0), sector (50 projects or more),
fiscal year, top implementing partner (25 projects or more and $100M or more, generic and undisclosed names
left out), and the methodology. Each page has a JSON twin under api/. Every sentence comes from the TEMPLATES
below (the lint rejects judgment words). See findability.py for the shared renderer, sitemaps, robots.txt,
llms.txt and IndexNow. Needs duckdb (in requirements.txt) to read the parquet files."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import findability as F  # noqa: E402
import places  # noqa: E402

DEFAULTS = {
    "base_url": "https://yobiebenjamin.github.io/usaid-project-master/",
    "name": "USAID Project Explorer",
    "repo_url": "https://github.com/YobieBenjamin/usaid-project-master",
    "byline": "Yobie Benjamin | yobie AT ieee DOT org | linkedin.com/in/yobie",
    "disclaimer": "An independent research database, not an official source: check figures against the linked records.",
    "license": "https://opensource.org/licenses/MIT",
    "google_site_verification": "", "bing_msvalidate": "", "indexnow_key": "",
}
MIN_COUNTRY, MIN_SECTOR, MIN_PARTNER, MIN_PARTNER_USD, MAX_PARTNERS = 5, 50, 25, 100e6, 500
NOISE = re.compile(r"^(US-GOV|U\.S\. Government|Inc\.?$|Ltd\.?$|LLC$|Co\.?$|Corp\.?$|MISCELLANEOUS|FOREIGN AWARDEES|"
                   r"REDACTED|UNDISCLOSED|N/?A$|Unknown|Not applicable|Other$|None$|TBD$|Various$|Multiple$|Unspecified)"
                   # placeholders such as "Enterprise - United States Redacted" or "NGO - Non United States Other",
                   # names that are only a number, anything marked redacted
                   r"|^[^-]+ - .*\b(Other|Redacted)$|redacted|^\W*\d[\d\s./-]*$", re.I)
# sector names that contain commas reach the database split into parts (the parts always occur together);
# the parts are joined again under the source's name. Groups not listed here are joined in the order of the data.
COMMA_SECTORS = ["Policies, Regulations, and Systems", "Protection, Assistance and Solutions"]
TEMPLATES = {
    "hub": "The {name} lists {projects} USAID project records from {first} to {last} from public sources, {with_amount} of them with a dollar amount, and {docs} archived documents, merged from ForeignAssistance.gov, AidData, USAspending.gov, IATI and the Development Experience Clearinghouse.",
    "country": "The database lists {n} USAID project {n?record:records} in {name} from {first} to {last}; projects in {name} alone add to {amount} (nominal dollars, one amount basis per project).",
    "sector": "{n} USAID project {n?record is:records are} classified under {name} ({kind}); those with a dollar amount add to {amount}. They span {first} to {last}.",
    "year": "{n} USAID project {n?record:records} in the database {n?starts:start} in fiscal year {year}; those with a dollar amount add to {amount} (nominal dollars, the full amount of each project, counted in its first year).",
    "partner": "{name} is listed as implementing partner on {n} USAID {n?project:projects} from {first} to {last}; those with a dollar amount add to {amount}.",
    "method": "How the database is built: {sources} source records from {k} public sources are merged into {projects} projects, then checked before publishing.",
    "loc_skip": "Location values without a page: {u} unrecognized or unassigned {u?value:values} ({ur} project {ur?record:records}; for example {ex}) are counted here and not on any country page; {v} other {v?spelling:spellings} of a country that has a page; {z} {z?location:locations} whose projects in that location alone have no dollar amount.",
    "country_index": "{n} {n?country or region:countries and regions} with five or more USAID projects in the database.",
    "sector_index": "{n} {n?sector or category:sectors and categories}, as reported by the sources, with fifty or more USAID project records and a dollar amount.",
    "year_index": "USAID project records by the fiscal year they start, FY{h0} to FY{h1}, with their amounts.",
    "partner_alias": "See also {other} ({rel}); the sources keep the two names apart, so their projects are counted on separate pages.",
    "partner_merged": "Projects listed under {others} are counted here as the same organization.",
    "partner_index": "{n} implementing {n?partner:partners} with twenty-five or more projects and at least {usd} in project amounts.",
}


SUFFIX = {"inc", "incorporated", "llc", "l l c", "ltd", "limited", "corp", "corporation", "co", "plc", "pllc", "lp", "llp", "sa", "s a", "gmbh"}

# Partner aliases (a small, documented table; keys are partner_key() values).
# MERGE: other spellings of the same organization (a division, the full legal name, a spelling) -> one page.
PARTNER_MERGE = {
    "catholic relief services united states conference of catholic bishops": "catholic relief services",  # CRS's full legal name
    "save the children": "save the children federation",            # Save the Children (U.S.) is Save the Children Federation, Inc.
    "chemonics international consulting div": "chemonics international",  # a division of Chemonics International
    "fhi360": "fhi 360",                                             # spelling
}
# LINK: names the sources list separately (a renamed organization, a separately registered entity): pages cross-linked,
# not merged. (key, other key, how the other name relates to this one)
PARTNER_LINKS = [
    ("abt global", "abt associates", "its former name; Abt Associates renamed itself Abt Global in 2024"),
    ("abt associates", "abt global", "its name since 2024"),
    ("fhi 360", "family health international", "its former name; Family Health International became FHI 360 in 2011"),
    ("family health international", "fhi 360", "its name since 2011"),
    ("fhi 360", "fhi development 360", "a separately registered organization; both carry the FHI 360 name"),
    ("fhi development 360", "fhi 360", "a separately registered organization; both carry the FHI 360 name"),
]


def partner_key(name):
    """partner_key_raw() with the merge aliases applied."""
    k = partner_key_raw(name)
    return PARTNER_MERGE.get(k, k)


def partner_key_raw(name):
    """Normalised partner name: 'Abt Associates, Inc.' and 'ABT ASSOCIATES' give the same key."""
    k = name.lower().replace("&", " and ")
    k = re.sub(r"\([^)]*\)\s*$", " ", k)              # trailing acronym, e.g. (IBTCI)
    k = re.sub(r"[^a-z0-9]+", " ", k).strip()
    k = re.sub(r"^the ", "", k)
    words = k.split()
    while words and (words[-1] in SUFFIX or " ".join(words[-2:]) in SUFFIX):
        words = words[:-2] if " ".join(words[-2:]) in SUFFIX else words[:-1]
    return " ".join(words)


def T(key, **kw):
    return F.tfmt(TEMPLATES[key], **kw)


def build(root: Path):
    import duckdb
    site = F.load_config(root, DEFAULTS)
    res = root / "results"
    rep = (res / "REPORT.md").read_text() if (res / "REPORT.md").exists() else ""
    m = re.search(r"Generated (\d{4}-\d{2}-\d{2})", rep)
    updated = m.group(1) if m else "1970-01-01"
    st = json.loads((res / "stats.json").read_text())
    c = duckdb.connect()
    P = f"read_parquet('{res / 'usaid_projects.parquet'}')"
    C = f"read_parquet('{res / 'usaid_by_country.parquet'}')"
    q = lambda s, *a: c.execute(s, list(a)).fetchall()  # noqa: E731
    # one row per project and country / sector / partner (no lambdas: works on every duckdb version in requirements)
    c.execute(f"""CREATE TEMP TABLE p AS SELECT project_uid, project_title, countries, n_countries, project_amount_usd, amount_basis,
                  first_fiscal_year, last_fiscal_year, sectors, implementing_partners FROM {P}""")
    c.execute("CREATE TEMP TABLE pc AS SELECT project_uid, trim(unnest(string_split(countries, '|'))) AS k FROM p WHERE countries <> ''")
    c.execute("CREATE TEMP TABLE ps AS SELECT DISTINCT project_uid, lower(trim(unnest(string_split(sectors, '|')))) AS k FROM p WHERE sectors <> ''")
    names = dict(q("SELECT lower(trim(s)), min(trim(s)) FROM (SELECT unnest(string_split(sectors, '|')) s FROM p WHERE sectors <> '') GROUP BY 1"))
    # parts of a name split at its commas occur in exactly the same projects: join them again (COMMA_SECTORS); a part
    # left on its own that starts with a lower-case letter ("purpose", "and Systems") is a fragment and gets no page
    sig = q("SELECT k, count(*), md5(string_agg(project_uid, ',' ORDER BY project_uid)) FROM ps GROUP BY 1")
    groups = {}
    for k, n_, h_ in sig:
        groups.setdefault((n_, h_), []).append(k)
    known = {frozenset(x.strip().lower() for x in re.split(r",\s*", nm)): nm for nm in COMMA_SECTORS}
    merge = {}
    for ks in groups.values():
        nm = known.get(frozenset(ks))
        if len(ks) > 1 and (nm or any(names[k][:1].islower() for k in ks)):
            nm = nm or ", ".join(sorted((names[k] for k in ks), key=lambda x: (x[:1].islower(), x)))
            for k in ks:
                merge[k] = nm.lower()
            names[nm.lower()] = nm
    if merge:
        c.execute("CREATE TEMP TABLE sm (k VARCHAR, mk VARCHAR)")
        c.executemany("INSERT INTO sm VALUES (?, ?)", list(merge.items()))
        c.execute("CREATE TEMP TABLE ps2 AS SELECT DISTINCT project_uid, coalesce(sm.mk, ps.k) AS k FROM ps LEFT JOIN sm USING (k)")
        c.execute("DROP TABLE ps")
        c.execute("ALTER TABLE ps2 RENAME TO ps")
    # partner names sometimes carry a vendor number ("008414 - ME&A", or the number alone): the number is dropped
    c.execute("""CREATE TEMP TABLE pp0 AS SELECT project_uid, n FROM (SELECT project_uid,
                 trim(regexp_replace(trim(unnest(string_split(implementing_partners, '|'))), '^[0-9]{4,}\\s*(-\\s*)?', '')) AS n
                 FROM p WHERE implementing_partners <> '') WHERE n <> ''""")
    # one partner per normalised name (case, punctuation, a trailing acronym in parentheses and legal suffixes such as
    # Inc., LLC, Corp. or Ltd. ignored, plus PARTNER_MERGE); the page shows the most frequent spelling
    spell = q("SELECT n, count(*) FROM pp0 GROUP BY 1")
    c.execute("CREATE TEMP TABLE pk (n VARCHAR, k VARCHAR)")
    c.executemany("INSERT INTO pk VALUES (?, ?)", [(n, partner_key(n)) for n, _ in spell])
    c.execute("CREATE TEMP TABLE pp AS SELECT DISTINCT p0.project_uid, pk.k FROM pp0 p0 JOIN pk USING (n) WHERE pk.k <> ''")
    best, merged_from = {}, {}
    for n, cnt in sorted(spell, key=lambda x: (-x[1], x[0])):
        best.setdefault(partner_key(n), n)
    for n, cnt in sorted(spell, key=lambda x: (-x[1], x[0])):
        r = partner_key_raw(n)
        if r in PARTNER_MERGE:
            merged_from.setdefault(PARTNER_MERGE[r], []).append(n)
    pname = best
    print(f"partners: {len(spell)} spellings merged into {len(best)} names ({len(spell) - len(best)} merged)")
    P = "p"
    TOP = """SELECT p.project_title, p.first_fiscal_year, p.last_fiscal_year, p.project_amount_usd, p.amount_basis FROM p JOIN {t} x USING (project_uid)
             WHERE x.k = ? AND p.project_amount_usd IS NOT NULL {extra} ORDER BY p.project_amount_usd DESC, p.project_title, p.project_uid LIMIT 10"""
    CNT = """SELECT y.k, count(*) FROM {t} x JOIN {u} y USING (project_uid) WHERE x.k = ? GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {n}"""
    site.update({
        "css": "findability.css", "share_image": "share.png",
        "share_lines": [("USAID Project Explorer", 10), ("USAID project records since 1947", 4), ("Countries, amounts, partners, documents", 4)],
        "nav": [("USAID data", "usaid/"), ("Countries", "usaid/country/"), ("Sectors", "usaid/sector/"), ("Years", "usaid/year/"),
                ("Partners", "usaid/partner/"), ("Methodology", "usaid/methodology/"), ("Search app", "index.html")],
        "creator": {"@type": "Person", "name": "Yobie Benjamin", "url": "https://www.linkedin.com/in/yobie"},
        "based_on": [{"@type": "Dataset", "name": "ForeignAssistance.gov", "url": "https://foreignassistance.gov/"},
                     {"@type": "Dataset", "name": "AidData Core Research Release 3.1", "url": "https://www.aiddata.org/data"},
                     {"@type": "Dataset", "name": "USAspending.gov", "url": "https://www.usaspending.gov/"},
                     {"@type": "Dataset", "name": "USAID IATI data", "url": "https://iatistandard.org/"},
                     {"@type": "Dataset", "name": "USAID Development Experience Clearinghouse (archived)", "url": "https://web.archive.org/web/2025/https://dec.usaid.gov/"}],
        "distributions": [("text/csv", "results/usaid_projects.csv.gz"), ("application/vnd.apache.parquet", "results/usaid_projects.parquet"),
                          ("text/csv", "results/usaid_by_country.csv")],
        "downloads": [("all projects (CSV)", "results/usaid_projects.csv.gz"), ("by country (CSV)", "results/usaid_by_country.csv"),
                      ("historical country totals (CSV)", "results/usaid_historical_country_totals.csv")],
    })
    src = [("ForeignAssistance.gov", "https://foreignassistance.gov/"), ("AidData", "https://www.aiddata.org/data"),
           ("USAspending.gov", "https://www.usaspending.gov/"), ("Build report (REPORT.md)", site["base_url"] + "results/REPORT.md")]

    def cite(h1, path):
        return (f"Yobie Benjamin, USAID Project Explorer, “{h1}” (data of {updated}), {site['base_url']}{path}. "
                "Built from ForeignAssistance.gov, AidData, USAspending.gov, USAID IATI data and the Development Experience Clearinghouse.")

    def ds(temporal, place=None, var=("Project amount (USD, nominal)", "Obligations (USD, nominal)")):
        d = {"temporalCoverage": temporal, "variableMeasured": list(var), "keywords": ["USAID", "foreign aid", "development assistance"]}
        if place:
            d["spatialCoverage"] = {"@type": "Place", "name": place}
        return d

    def proj_table(rows, title):
        return {"title": title, "columns": ["Project", "Years", "Amount (USD)", "Basis"], "numeric": False,
                "rows": [[r[0][:140], f"{r[1] or '?'}–{r[2] or '?'}", F.money(r[3]), r[4] or ""] for r in rows]}

    pages = []
    # ---------------------------------------------------------------- partners (computed first: country pages link to them)
    prt = q("""SELECT x.k, count(*), round(coalesce(sum(p.project_amount_usd), 0), 2) s, min(p.first_fiscal_year), max(p.last_fiscal_year)
               FROM pp x JOIN p USING (project_uid) GROUP BY 1
               HAVING count(*) >= ? AND round(coalesce(sum(p.project_amount_usd), 0), 2) >= ? ORDER BY s DESC, 1""", MIN_PARTNER, MIN_PARTNER_USD)
    prt = [(pname[r[0]],) + tuple(r[1:]) + (r[0],) for r in prt]
    prt = [r for r in prt if not NOISE.search(r[0]) and len(r[0]) > 4][:MAX_PARTNERS]
    partner_path, used = {}, set()
    for r in prt:
        s = F.slug(r[0])
        while s in used:
            s += "-x"
        used.add(s)
        partner_path[r[5]] = f"usaid/partner/{s}/"
    # ---------------------------------------------------------------- countries
    ctr_all = q(f"SELECT country, iso3, n_projects, amount_usd_single_country_projects, n_multi_country_projects, n_dec_documents, first_year, last_year, historical_summary_obligations_usd FROM {C} ORDER BY country")
    # pages only for real countries and territories, former countries and named regions (places.py) where at least one
    # page total (single-country or single-region projects) is above $0; other values (numeric codes, office names, name fragments) are counted, not paged
    cls = {r[0]: places.classify(r[0], r[1]) for r in ctr_all}
    first = {}
    for r in sorted(ctr_all, key=lambda r: (cls[r[0]] is None, cls[r[0]] and r[0] != cls[r[0]][1], -r[2])):
        if cls[r[0]]:
            first.setdefault(cls[r[0]][1], r[0])
    skip = {"unrecognized": [r for r in ctr_all if not cls[r[0]]],
            "variant": [r for r in ctr_all if cls[r[0]] and first[cls[r[0]][1]] != r[0]],
            "no_amount": [r for r in ctr_all if cls[r[0]] and first[cls[r[0]][1]] == r[0] and not (r[3] or 0) > 0]}
    ctr = [r for r in ctr_all if r[2] >= MIN_COUNTRY and cls[r[0]] and first[cls[r[0]][1]] == r[0] and (r[3] or 0) > 0]
    loc_note = T("loc_skip", u=F.count(len(skip["unrecognized"])), ur=F.count(sum(r[2] for r in skip["unrecognized"])),
                 ex=", ".join(f"“{r[0]}”" for r in sorted(skip["unrecognized"], key=lambda r: -r[2])[:5]) or "none",
                 v=F.count(len(skip["variant"])), z=F.count(len(skip["no_amount"])))
    loc_stats = {k: {"values": len(v), "project_records": sum(r[2] for r in v), "examples": [r[0] for r in sorted(v, key=lambda r: -r[2])[:10]]}
                 for k, v in skip.items()}
    country_path, used = {}, set()
    for r in ctr:
        s = F.slug(r[0])
        while s in used:
            s += "-x"
        used.add(s)
        country_path[r[0]] = f"usaid/country/{s}/"
    for name, iso, n, amt, multi, docs, y0, y1, hsum in ctr:
        path = country_path[name]
        # single-country project amounts by first fiscal year: these add up to the page's own amount
        h = q("""SELECT coalesce(p.first_fiscal_year, -1), round(coalesce(sum(p.project_amount_usd), 0), 2) FROM p JOIN pc x USING (project_uid)
                 WHERE x.k = ? AND p.n_countries = 1 GROUP BY 1 ORDER BY 1""", name)
        top = q(TOP.format(t="pc", extra="AND p.n_countries = 1"), name)
        secs = q(CNT.format(t="pc", u="ps", n=10), name)
        prts = q(CNT.format(t="pc", u="pp", n=30), name)
        summ = T("country", n=F.count(n), name=name, first=y0, last=y1, amount=F.money(amt))
        tables = [{"title": "Summary", "columns": ["Measure", "Value"], "numeric": False, "rows": [
            ["Projects in the database", F.count(n)], ["of which also in other countries", F.count(multi or 0)],
            ["Amount, projects in this country only (USD, nominal)", F.money(amt)], ["Documents (DEC)", F.count(docs or 0)],
            ["Years covered", f"{y0}–{y1}"]]}]
        if h:
            tables.append({"title": "Single-country project amounts by first fiscal year", "columns": ["First fiscal year", "Amount (USD)"],
                           "rows": [[f"FY{y}" if y >= 0 else "year not known", F.money(v)] for y, v in reversed(h) if v],
                           "caption": "Each project's full amount in the fiscal year it starts; these rows add up to the amount in the summary."})
        if top:
            tables.append(proj_table(top, "Largest single-country projects"))
        pages.append({
            "path": path, "title": f"USAID projects in {name}: amounts, years, partners", "h1": f"USAID in {name}",
            "description": f"USAID in {name}: {F.count(n)} projects {y0}–{y1}, {F.money(amt)} in single-country projects, obligations by year, largest projects, partners and documents.",
            "summary": summ, "updated": updated, "breadcrumbs": [("USAID data", "usaid/"), ("Countries", "usaid/country/")],
            "tables": tables, "chart": F.svg_chart([{"label": "Amount", "points": [(y, v) for y, v in h if y >= 0]}], f"USAID in {name}: single-country project amounts by first fiscal year")
            if sum(1 for y, _ in h if y >= 0) > 1 else "", "chart_caption": "Project amounts by the fiscal year each project starts, nominal dollars.",
            "lists": [{"title": "Most frequent implementing partners with a page", "items": [(pname[p], partner_path[p], F.tfmt("{k} {k?project:projects} here", k=k)) for p, k in prts if p in partner_path][:10]}],
            "_sectors": secs, "sources": src, "related": [("All countries", "usaid/country/")], "citation": cite(f"USAID in {name}", path),
            "app": "index.html#tab=projects&country=" + name.replace(" ", "%20"),
            "api": f"api/country/{path.split('/')[2]}.json",
            "api_data": {"country": name, "iso3": iso, "projects": n, "multi_country_projects": multi, "amount_single_country_usd": amt,
                         "documents": docs, "first_year": y0, "last_year": y1,
                         "single_country_amount_by_first_fy_usd": {("unknown" if y < 0 else str(y)): v for y, v in h},
                         "largest_projects": [{"title": t, "first_fy": a_, "last_fy": b_, "amount_usd": v, "basis": bs} for t, a_, b_, v, bs in top],
                         "page": site["base_url"] + path, "data_date": updated},
            "dataset": ds(f"{y0}/{y1}", name),
        })
    # ---------------------------------------------------------------- sectors
    sec = [(k, names[k], n, a, f, l_) for k, n, a, f, l_ in q("""SELECT x.k, count(*), round(coalesce(sum(p.project_amount_usd), 0), 2), min(p.first_fiscal_year), max(p.last_fiscal_year)
               FROM ps x JOIN p USING (project_uid) GROUP BY 1 HAVING count(*) >= ? ORDER BY 1""", MIN_SECTOR)]
    sec = [r for r in sec if r[3] and r[3] > 0 and not r[1][:1].islower()]   # no dollar amount, or a name fragment: no page
    # which sources classify each term: ForeignAssistance.gov/IATI/AidData sectors, or USAspending product/service
    # codes and assistance listings (the same field holds both)
    kind_of = {}
    for k, us, other in q("""SELECT x.k, count(*) FILTER (WHERE p.src LIKE '%USAspending%'), count(*) FILTER (WHERE regexp_matches(p.src, 'ForeignAssistance|AidData|IATI'))
                             FROM ps x JOIN (SELECT project_uid, sources AS src FROM read_parquet('""" + str(res / "usaid_projects.parquet") + """')) p USING (project_uid) GROUP BY 1"""):
        kind_of[k] = "product/service category or assistance listing, USAspending" if us and (not other or us >= 0.8 * (us + other)) else \
            "sector as reported by ForeignAssistance.gov, IATI or AidData" if other and not us else "sector or category as reported by the sources"
    sector_path, used, sector_name = {}, set(), {}
    for key, name, *_ in sec:
        sector_name[key] = name
        s = F.slug(name)
        while s in used:
            s += "-x"
        used.add(s)
        sector_path[key] = f"usaid/sector/{s}/"
    for p in pages:      # sectors on country pages, now that sector pages are known
        items = [(sector_name[s], sector_path[s], F.tfmt("{k} {k?project:projects}", k=k)) for s, k in p.pop("_sectors") if s in sector_path]
        if items:
            p["lists"].insert(0, {"title": "Most frequent sectors", "items": items})
    for key, name, n, amt, y0, y1 in sec:
        path = sector_path[key]
        top = q(TOP.format(t="ps", extra=""), key)
        byc = q(CNT.format(t="ps", u="pc", n=15), key)
        byy = q("SELECT p.first_fiscal_year, count(*) FROM p JOIN ps x USING (project_uid) WHERE x.k = ? AND p.first_fiscal_year IS NOT NULL GROUP BY 1 ORDER BY 1", key)
        pages.append({
            "path": path, "title": f"USAID {name} projects ({'USAspending category' if kind_of[key].startswith('product') else 'sector'}): countries, amounts, years",
            "h1": f"USAID projects: {name}" + (" (USAspending product/service category)" if kind_of[key].startswith("product") else ""),
            "description": f"{F.count(n)} USAID project records under {name} ({kind_of[key]}), {y0 or '?'}–{y1 or '?'}: largest projects, countries and projects by year.",
            "summary": T("sector", n=F.count(n), name=name, kind=kind_of[key], amount=F.money(amt), first=y0 or "?", last=y1 or "?"),
            "updated": updated, "breadcrumbs": [("USAID data", "usaid/"), ("Sectors", "usaid/sector/")],
            "tables": [proj_table(top, "Largest projects")] if top else [],
            "chart": F.svg_chart([{"label": "Projects", "points": byy}], f"USAID {name}: projects by first fiscal year", unit="n") if len(byy) > 1 else "",
            "chart_caption": "Number of projects by the fiscal year they start.",
            "lists": [{"title": "Countries with the most projects in this sector", "items": [(cc, country_path[cc], F.tfmt("{k} {k?project:projects}", k=k)) for cc, k in byc if cc in country_path]}],
            "sources": src, "related": [("All sectors", "usaid/sector/")], "citation": cite(f"USAID projects: {name}", path),
            "app": "index.html#tab=projects&q=" + name.replace(" ", "%20")[:80], "api": f"api/sector/{path.split('/')[2]}.json",
            "api_data": {"sector": name, "projects": n, "amount_usd": amt, "first_fy": y0, "last_fy": y1,
                         "projects_by_first_fy": {str(y): k for y, k in byy}, "countries": {cc: k for cc, k in byc},
                         "largest_projects": [{"title": t, "first_fy": a_, "last_fy": b_, "amount_usd": v, "basis": bs} for t, a_, b_, v, bs in top],
                         "page": site["base_url"] + path, "data_date": updated},
            "dataset": ds(f"{y0}/{y1}" if y0 and y1 else "1947/2025"),
        })
    # ---------------------------------------------------------------- partners
    for name, n, amt, y0, y1, key in prt:
        path = partner_path[key]
        top = q(TOP.format(t="pp", extra=""), key)
        byc = q(CNT.format(t="pp", u="pc", n=15), key)
        byy = q("SELECT p.first_fiscal_year, round(coalesce(sum(p.project_amount_usd), 0), 2) FROM p JOIN pp x USING (project_uid) WHERE x.k = ? AND p.first_fiscal_year IS NOT NULL GROUP BY 1 ORDER BY 1", key)
        alias = [(o, rel) for k_, o, rel in PARTNER_LINKS if k_ == key]
        paras = [T("partner_merged", others=", ".join(merged_from[key][:3]))] if key in merged_from else []
        paras += [T("partner_alias", other=pname.get(o, o), rel=rel) for o, rel in alias]
        pages.append({
            "path": path, "title": f"{name}: USAID projects and amounts", "paragraphs": paras, "h1": f"{name} (USAID implementing partner)",
            "description": f"{name} as a USAID implementing partner: {F.count(n)} projects, {F.money(amt)} in project amounts, {y0 or '?'}–{y1 or '?'}, by country and year.",
            "summary": T("partner", name=name, n=F.count(n), first=y0 or "?", last=y1 or "?", amount=F.money(amt)),
            "updated": updated, "breadcrumbs": [("USAID data", "usaid/"), ("Partners", "usaid/partner/")],
            "tables": [proj_table(top, "Largest projects")] if top else [],
            "chart": F.svg_chart([{"label": "Amount", "points": byy}], f"{name}: project amounts by first fiscal year") if len(byy) > 1 else "",
            "chart_caption": "Project amounts by the fiscal year the project starts, nominal dollars.",
            "lists": [{"title": "Countries", "items": [(cc, country_path[cc], F.tfmt("{k} {k?project:projects}", k=k)) for cc, k in byc if cc in country_path]}],
            "sources": src, "related": [(pname.get(o, o) + " (see also)", partner_path[o]) for o, _ in alias if o in partner_path]
                                     + [("All partners with a page", "usaid/partner/")], "citation": cite(name, path),
            "app": "index.html#tab=projects&q=" + name.replace(" ", "%20")[:80], "api": f"api/partner/{path.split('/')[2]}.json",
            "api_data": {"partner": name, "projects": n, "amount_usd": amt, "first_fy": y0, "last_fy": y1,
                         "amount_by_first_fy": {str(y): v for y, v in byy}, "countries": {cc: k for cc, k in byc},
                         "see_also": [{"partner": pname.get(o, o), "relation": rel, "page": site["base_url"] + partner_path[o] if o in partner_path else None} for o, rel in alias],
                         "merged_spellings": merged_from.get(key, []),
                         "page": site["base_url"] + path, "data_date": updated},
            "dataset": ds(f"{y0}/{y1}" if y0 and y1 else "1947/2025"),
        })
    # ---------------------------------------------------------------- years
    # projects by the fiscal year they start; the country table splits the same total (single-country projects by
    # country, projects in several countries, projects with no country), so the rows add up to the total
    yrows = q("""SELECT first_fiscal_year, count(*), round(coalesce(sum(project_amount_usd), 0), 2) FROM p
                 WHERE first_fiscal_year IS NOT NULL GROUP BY 1 ORDER BY 1""")
    starts = {y: n for y, n, _ in yrows}
    tot = {y: v for y, _, v in yrows}
    years = sorted(starts)
    hser = [(y, tot[y]) for y in years]
    for y in years:
        path = f"usaid/year/{y}/"
        byc = q("""SELECT x.k, round(coalesce(sum(p.project_amount_usd), 0), 2) s FROM p JOIN pc x USING (project_uid)
                   WHERE p.first_fiscal_year = ? AND p.n_countries = 1 GROUP BY 1 ORDER BY s DESC, 1""", y)
        known = lambda cc: cls.get(cc) if cc in cls else places.classify(cc)  # noqa: E731
        unrec = round(sum(v for cc, v in byc if not known(cc)), 2)
        byc = [(cc, v) for cc, v in byc if known(cc)]
        multi = q("SELECT round(coalesce(sum(project_amount_usd), 0), 2) FROM p WHERE first_fiscal_year = ? AND n_countries > 1", y)[0][0]
        nocty = q("SELECT round(coalesce(sum(project_amount_usd), 0), 2) FROM p WHERE first_fiscal_year = ? AND coalesce(n_countries, 0) = 0", y)[0][0]
        topc, rest = byc[:15], round(sum(v for _, v in byc[15:]), 2)
        topp = q(f"""SELECT project_title, first_fiscal_year, last_fiscal_year, project_amount_usd, amount_basis FROM {P}
                     WHERE first_fiscal_year = ? AND project_amount_usd IS NOT NULL ORDER BY project_amount_usd DESC, project_title, project_uid LIMIT 10""", y)
        summ = T("year", n=F.count(starts[y]), year=y, amount=F.money(tot[y]))
        tables = [{"title": f"Amounts of projects starting in FY{y}, by country", "columns": ["Country", "Amount (USD)"],
                   "rows": [[(cc, country_path[cc]) if cc in country_path else cc, F.money(v)] for cc, v in topc]
                   + ([[f"Other countries ({len(byc) - 15})", F.money(rest)]] if byc[15:] else [])
                   + ([["Unassigned or unrecognized location", F.money(unrec)]] if unrec else [])
                   + ([["Projects in several countries", F.money(multi)]] if multi else [])
                   + ([["Projects with no country", F.money(nocty)]] if nocty else [])
                   + [["Total", F.money(tot[y])]],
                   "caption": "The rows above the total add up to it (within rounding)."}]
        if topp:
            tables.append(proj_table(topp, f"Largest projects starting in FY{y}"))
        nav = [(f"FY{x}", f"usaid/year/{x}/") for x in years if abs(x - y) == 1]
        pages.append({
            "path": path, "title": f"USAID projects starting in fiscal year {y}: amounts, countries", "h1": f"USAID projects starting in fiscal year {y}",
            "description": f"USAID projects starting in FY{y}: {F.count(starts[y])} project records, {F.money(tot[y])} in project amounts, by country, with the largest projects.",
            "summary": summ, "updated": updated, "breadcrumbs": [("USAID data", "usaid/"), ("Years", "usaid/year/")],
            "tables": tables, "chart": F.svg_chart([{"label": "Amount", "points": hser}], f"USAID project amounts by first fiscal year, FY{hser[0][0]}-FY{hser[-1][0]}") if len(hser) > 1 else "",
            "chart_caption": f"All years for context; FY{y} is in the table above.", "sources": src,
            "related": nav + [("All years", "usaid/year/")], "citation": cite(f"USAID projects starting in fiscal year {y}", path),
            "app": f"index.html#tab=projects&y0={y}&y1={y}", "api": f"api/year/{y}.json",
            "api_data": {"fiscal_year": y, "projects_starting": starts[y], "amount_usd": tot[y],
                         "amount_by_country_usd": {cc: v for cc, v in byc}, "amount_multi_country_usd": multi, "amount_no_country_usd": nocty,
                         "amount_unrecognized_location_usd": unrec,
                         "page": site["base_url"] + path, "data_date": updated},
            "dataset": ds(f"{y}/{y}"),
        })
    # ---------------------------------------------------------------- methodology, indexes, hub
    nsrc = sum(1 for k in st if k.startswith("source_records_") and k != "source_records_total")
    pages.append({
        "path": "usaid/methodology/", "title": "How the USAID project database is built: sources, merging, checks", "h1": "Methodology",
        "description": "Sources, record matching, amounts, documents and validation of the USAID Project Explorer database, with the figures of the current build.",
        "summary": T("method", sources=F.count(st.get("source_records_total", 0)), k=nsrc, projects=F.count(st.get("projects", 0))),
        "paragraphs": ["Projects are merged across sources by award and activity numbers, legacy project numbers and, where those are missing, by title, country and years; each project lists its sources and match method.",
                       "Amounts are nominal U.S. dollars. A project's amount comes from one basis (shown with it): ForeignAssistance.gov obligations, USAspending.gov obligations, AidData commitments or IATI figures, in that order.",
                       "Projects in several countries are counted at their full value in each; country pages show single-country amounts separately.",
                       "Documents come from the Development Experience Clearinghouse metadata, with archived PDF locations from the Internet Archive.",
                       "The file usaid_historical_country_totals holds ForeignAssistance.gov rows that could not be attributed to a project (activities with no identifier spread over many countries, such as the 1949-1998 grant and loan summaries, plus redacted and administrative rows). It is a residual, not a country's total obligations, so the pages do not report it as one.",
                       loc_note,
                       "Every build is checked before publishing; REPORT.md lists the checks and the sources that were unavailable."],
        "updated": updated, "breadcrumbs": [("USAID data", "usaid/")],
        "tables": [{"title": "Current build", "columns": ["Measure", "Value"], "numeric": False,
                    "rows": [[k.replace("_", " "), F.count(v) if isinstance(v, (int, float)) and not k.endswith("_usd") else F.money(v) if k.endswith("_usd") else v] for k, v in st.items()]}],
        "sources": src, "citation": cite("Methodology", "usaid/methodology/"), "app": "index.html#tab=about",
        "api": "api/methodology.json", "api_data": {"stats": st, "locations_without_a_page": loc_stats, "page": site["base_url"] + "usaid/methodology/", "data_date": updated},
    })
    pages.append({"path": "usaid/country/", "title": "USAID projects by country and region", "h1": "Countries and regions",
                  "description": "Every country and region with five or more USAID projects: projects, amounts and years, each with its own page.",
                  "summary": T("country_index", n=len(ctr)), "updated": updated, "breadcrumbs": [("USAID data", "usaid/")],
                  "tables": [{"title": "Countries and regions", "columns": ["Country or region", "Projects", "Single-country amount (USD)", "Years"],
                              "rows": [[(r[0], country_path[r[0]]), F.count(r[2]), F.money(r[3]), f"{r[6]}–{r[7]}"] for r in ctr]}],
                  "citation": cite("Countries and regions", "usaid/country/"), "app": "index.html#tab=countries"})
    pages.append({"path": "usaid/sector/", "title": "USAID projects by sector or category", "h1": "Sectors and categories",
                  "description": "Every sector or category, as reported by the sources (ForeignAssistance.gov sectors, USAspending product/service categories), with fifty or more USAID project records.",
                  "summary": T("sector_index", n=len(sec)), "updated": updated, "breadcrumbs": [("USAID data", "usaid/")],
                  "tables": [{"title": "Sectors", "columns": ["Sector", "Projects", "Amount (USD)"],
                              "rows": [[(name, sector_path[key]), F.count(n), F.money(a)] for key, name, n, a, *_ in sorted(sec, key=lambda r: -r[2])]}],
                  "citation": cite("Sectors", "usaid/sector/"), "app": "index.html"})
    pages.append({"path": "usaid/year/", "title": "USAID projects by the fiscal year they start", "h1": "Fiscal years",
                  "description": "USAID project records by the fiscal year they start, with the number of projects and their amounts.",
                  "summary": T("year_index", h0=hser[0][0] if hser else "?", h1=hser[-1][0] if hser else "?"), "updated": updated, "breadcrumbs": [("USAID data", "usaid/")],
                  "tables": [{"title": "Fiscal years", "columns": ["First fiscal year", "Project records", "Amount (USD)"],
                              "rows": [[(f"FY{y}", f"usaid/year/{y}/"), F.count(starts.get(y, 0)), F.money(tot.get(y))] for y in reversed(years)]}],
                  "chart": F.svg_chart([{"label": "Amount", "points": hser}], "USAID project amounts by first fiscal year") if len(hser) > 1 else "",
                  "citation": cite("Fiscal years", "usaid/year/"), "app": "index.html"})
    pages.append({"path": "usaid/partner/", "title": "USAID implementing partners with the most projects", "h1": "Implementing partners",
                  "description": "Implementing partners with twenty-five or more USAID projects and at least $100M in project amounts.",
                  "summary": T("partner_index", n=len(prt), usd=F.money(MIN_PARTNER_USD)), "updated": updated, "breadcrumbs": [("USAID data", "usaid/")],
                  "tables": [{"title": "Partners", "columns": ["Partner", "Projects", "Amount (USD)", "Years"],
                              "rows": [[(r[0], partner_path[r[5]]), F.count(r[1]), F.money(r[2]), f"{r[3] or '?'}–{r[4] or '?'}"] for r in prt]}],
                  "citation": cite("Implementing partners", "usaid/partner/"), "app": "index.html"})
    yr = q(f"SELECT min(first_fiscal_year), max(last_fiscal_year) FROM {P}")[0]
    top_c = sorted([r for r in ctr if r[1]], key=lambda r: -(r[3] or 0))[:12]
    pages.append({
        "path": "usaid/", "title": f"USAID project database: {F.count(st.get('projects', 0))} USAID project records since 1947 from public sources",
        "h1": "USAID projects, country by country",
        "description": f"Free, open database of {F.count(st.get('projects', 0))} USAID project records from public sources: countries, amounts, partners, sectors, years and archived documents, with sources.",
        "summary": T("hub", name=site["name"], projects=F.count(st.get("projects", 0)), first=1947, last=yr[1],
                     with_amount=F.count(st.get("projects_with_amount", 0)), docs=F.count(st.get("dec_documents", 0))),
        "updated": updated, "breadcrumbs": [],
        "tables": [{"title": "Key figures", "columns": ["Figure", "Value"], "numeric": False, "rows": [
            ["Projects", F.count(st.get("projects", 0))], ["Projects with a dollar amount", F.count(st.get("projects_with_amount", 0))],
            ["Sum of project amounts (USD, nominal)", F.money(st.get("total_project_amount_usd"))], ["Documents (DEC)", F.count(st.get("dec_documents", 0))]]},
            {"title": "Countries with the largest single-country project amounts", "columns": ["Country", "Amount (USD)", "Projects"],
             "rows": [[(r[0], country_path[r[0]]), F.money(r[3]), F.count(r[2])] for r in top_c]}],
        "lists": [{"title": "Browse", "items": [("Countries and regions", "usaid/country/", f"{len(ctr)}"), ("Sectors", "usaid/sector/", f"{len(sec)}"),
                                                ("Fiscal years", "usaid/year/", f"{len(years)}"), ("Implementing partners", "usaid/partner/", f"{len(prt)}"),
                                                ("Methodology", "usaid/methodology/", "")]}],
        "sources": src, "citation": cite("USAID project database", "usaid/"), "app": "index.html",
        "api": "api/index.json", "api_data": {"data_date": updated, "base_url": site["base_url"], "patterns": API_PATTERNS, "stats": st},
        "dataset": ds(f"1947/{yr[1]}"),
    })
    return site, pages, st, updated, (len(ctr), len(sec), len(years), len(prt))


API_PATTERNS = {
    "country": "usaid/country/<country>/  ·  api/country/<country>.json",
    "sector": "usaid/sector/<sector>/  ·  api/sector/<sector>.json",
    "year": "usaid/year/<fiscal-year>/  ·  api/year/<fiscal-year>.json",
    "partner": "usaid/partner/<partner>/  ·  api/partner/<partner>.json",
    "methodology": "usaid/methodology/  ·  api/methodology.json",
}


def llms_texts(site, st, updated, counts, pages):
    base = site["base_url"]
    head = f"""# {site['name']}

> Free, open database of United States Agency for International Development (USAID) projects since 1947, merged
> and deduplicated from ForeignAssistance.gov, AidData, USAspending.gov, USAID IATI data and the Development
> Experience Clearinghouse, with archived document locations. Data of {updated}.

## Key figures (generated from the data)

- Projects: {F.count(st.get('projects', 0))}; with a dollar amount: {F.count(st.get('projects_with_amount', 0))}
- Sum of project amounts (nominal U.S. dollars): {F.money(st.get('total_project_amount_usd'))}
- Projects with a country: {F.count(st.get('projects_with_country', 0))}; documents: {F.count(st.get('dec_documents', 0))}
- Pages: {counts[0]} countries and regions, {counts[1]} sectors, {counts[2]} fiscal years, {counts[3]} implementing partners

## How to cite

Yobie Benjamin, USAID Project Explorer (data of {updated}), {base}. Each page carries its own citation line.
Cite the underlying sources as well (see {base}usaid/methodology/).

## Read before quoting a number

- Amounts are nominal U.S. dollars from one basis per project (obligations or commitments, shown with it).
- Projects in several countries are counted at their full value in each country; do not add country totals.
- The historical country summary (obligations by fiscal year) and project amounts are different measures.
- Page-load count: each page loads one image from hits.sh (open source) that counts page loads (not people;
  bots included) and shows the site total; the image request sends hits.sh the visitor's IP address. The site sets
  no cookies. Per-day counts: https://hits.sh/yobiebenjamin.github.io/usaid-project-master/

## Pages and JSON (static, no JavaScript needed)

- Hub: {base}usaid/   ·  machine index: {base}api/index.json
""" + "".join(f"- {k}: {base}{v.split('  ·  ')[0]}  ·  {base}{v.split('  ·  ')[1]}\n" for k, v in API_PATTERNS.items()) + f"""- Full data: {base}results/usaid_projects.csv.gz, {base}results/usaid_projects.parquet, {base}results/usaid_by_country.csv
- Sitemap: {base}sitemap.xml
- Interactive app (search, filters, SQL): {base}
"""
    full = head + "\n## All pages\n\n" + "".join(f"- {p['h1']}: {base}{p['path']}\n" for p in sorted(pages, key=lambda x: x["path"]))
    return head, full


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT))
    root = Path(ap.parse_args().root)
    for k, t in TEMPLATES.items():
        bad = F.lint(re.sub(r"\{\w+\}", " ", t))
        bad += [w for _, _, rel in PARTNER_LINKS for w in F.lint(rel)] if k == "partner_alias" else []
        if bad:
            raise SystemExit(f"template {k}: judgment word(s) {bad}")
    site, pages, st, updated, counts = build(root)
    head, full = llms_texts(site, st, updated, counts, pages)
    hub = next(p for p in pages if p["path"] == "usaid/")
    F.update_marked(root / "index.html", "<!-- GENERATED: head (findability_pages.py) -->", "<!-- END GENERATED: head -->",
                    F.home_head(site, f"USAID Project Explorer: {F.count(st.get('projects', 0))} USAID project records since 1947 from public sources, searchable and free",
                                "Free, open, searchable database of USAID projects since 1947: countries, project names, dollar amounts, partners, "
                                "beneficiaries and archived documents. Download any result as CSV.", {**hub, "path": ""}))
    F.update_hits(root / "index.html", site)     # the page-load counter image at the bottom of the footer
    sums = F.write_site(root, site, pages, head, full)
    kinds = {}
    for p in pages:
        parts = p["path"].split("/")
        k = parts[1] if len(parts) > 2 and parts[1] else "hub"
        kinds[k] = kinds.get(k, 0) + 1
    print(f"findability: {len(pages)} pages, {len(sums)} files; by type: {json.dumps(kinds, sort_keys=True)}")


if __name__ == "__main__":
    main()
