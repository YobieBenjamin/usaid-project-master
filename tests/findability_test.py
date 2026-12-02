#!/usr/bin/env python3
"""Findability layer tests (blocking): generate the static pages from the published results into a scratch copy,
then check them (findability.py check_site: one H1, canonical, parsable JSON-LD with breadcrumbs, no executable
script, no style attribute, no broken links, no orphan pages, no duplicate titles or descriptions, every page in a
sitemap and every sitemap URL a page, robots.txt allows every listed crawler), that the sentence templates carry no
judgment words, that a second run is byte-identical, and that a stale page is removed.

  python3 tests/findability_test.py [--keep DIR]"""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import findability as F  # noqa: E402
import findability_pages as FP  # noqa: E402

# what this site's generator must produce
EXPECT_TYPES = ("country", "sector", "year", "partner", "methodology")
SAMPLE_JSON = "api/country/kenya.json"
SAMPLE_OK = lambda d: d.get("projects", 0) > 0 and d.get("single_country_amount_by_first_fy_usd")  # noqa: E731
LLMS_PATTERN = "api/country/<country>.json"
FIXTURE = None

fails = 0


def ok(name, cond, extra=""):
    global fails
    fails += 0 if cond else 1
    print(f"  [{'ok' if cond else 'FAIL'}] {name}{'' if cond or not extra else ' — ' + str(extra)[:400]}")


keep = sys.argv[sys.argv.index("--keep") + 1] if "--keep" in sys.argv else None
tmp = Path(keep) if keep else Path(tempfile.mkdtemp(prefix="findability_"))
if tmp.exists():
    shutil.rmtree(tmp)
tmp.mkdir(parents=True)
for f in ("index.html", "site.config.json"):
    shutil.copy(ROOT / f, tmp / f)
if FIXTURE:
    FIXTURE(tmp / "results")       # synthetic results in the real layout (no data published yet)
else:
    shutil.copytree(ROOT / "results", tmp / "results")
print(f"FINDABILITY TESTS (scratch: {tmp})")
gen = [sys.executable, str(ROOT / "findability_pages.py"), "--root", str(tmp)]
r = subprocess.run(gen, capture_output=True, text=True)
ok("pages generated", r.returncode == 0, r.stderr[-800:])
print("  " + r.stdout.strip())
base = json.loads((tmp / "site.config.json").read_text())["base_url"]
probs = F.check_site(tmp, base)
ok(f"structural checks ({len(probs)} problems)", not probs, "; ".join(probs[:8]))
ok("sentence templates carry no judgment words", not any(F.lint(re.sub(r"\{\w+\}", " ", t)) for t in FP.TEMPLATES.values()))
man1 = (tmp / F.MANIFEST).read_text()
idx1 = (tmp / "index.html").read_text()
r = subprocess.run(gen, capture_output=True, text=True)
ok("a second run is byte-identical (deterministic)", r.returncode == 0 and (tmp / F.MANIFEST).read_text() == man1 and (tmp / "index.html").read_text() == idx1)
man = F.read_manifest(tmp)
stale = "budget/account/zzz-stale/index.html"
(tmp / stale).parent.mkdir(parents=True)
(tmp / stale).write_text("stale")
(tmp / F.MANIFEST).write_text(man1 + f"{hashlib.sha256(b'stale').hexdigest()}  {stale}\n")
subprocess.run(gen, capture_output=True, text=True)
ok("a page no longer produced is removed", not (tmp / stale).exists() and not (tmp / stale).parent.exists())
pages = [f for f in man if f.endswith("index.html")]
kinds = {}
for f in pages:
    k = f.split("/")[1] if f.count("/") > 1 else "hub"
    kinds[k] = kinds.get(k, 0) + 1
ok("every page type present", all(kinds.get(k) for k in EXPECT_TYPES), kinds)
api = [f for f in man if f.startswith("api/")]
ok("a JSON file for every data page (section index pages excepted)", len(api) >= len(pages) - 20, f"{len(api)} JSON, {len(pages)} pages")
sample = json.loads((tmp / SAMPLE_JSON).read_text()) if (tmp / SAMPLE_JSON).exists() else {}
ok(f"sample JSON ({SAMPLE_JSON}) carries figures", SAMPLE_OK(sample), str(sample)[:200])
sm = (tmp / "sitemap.xml").read_text()
ok("sitemap index and llms files present", "<sitemapindex" in sm and (tmp / "llms.txt").exists() and (tmp / "llms-full.txt").exists())
llms = (tmp / "llms.txt").read_text()
ok("llms.txt has key figures, citation and URL patterns", "## Key figures" in llms and "## How to cite" in llms and LLMS_PATTERN in llms)
robots = (tmp / "robots.txt").read_text()
ok("robots.txt allows the AI crawlers", all(f"User-agent: {a}\nAllow: /" in robots for a in F.AI_CRAWLERS))
key = json.loads((tmp / "site.config.json").read_text())["indexnow_key"]
ok("IndexNow key file served", re.fullmatch(r"[0-9a-f]{32}", key) and (tmp / f"{key}.txt").read_text().strip() == key)
cfg = json.loads((tmp / "site.config.json").read_text())
gf = cfg.get("google_verification_file")
ok("Google verification file at the site root, exact content",
   not gf or (tmp / gf).read_bytes() == f"google-site-verification: {gf}".encode() and gf in man)
bk = cfg.get("bing_msvalidate")
ok("BingSiteAuth.xml at the site root, exact content",
   not bk or (tmp / "BingSiteAuth.xml").read_bytes() == f'<?xml version="1.0"?>\n<users>\n\t<user>{bk}</user>\n</users>'.encode())
ok("verification meta tags on the home page",
   (not cfg.get("google_site_verification") or f'<meta name="google-site-verification" content="{cfg["google_site_verification"]}">' in idx1)
   and (not bk or f'<meta name="msvalidate.01" content="{bk}">' in idx1))
ok("verification files match the committed copies (served before the first generated publish)",
   all((ROOT / f).read_bytes() == (tmp / f).read_bytes() for f in ([gf] if gf else []) + (["BingSiteAuth.xml"] if bk else [])))
png = (tmp / "share.png").read_bytes()
ok("share image is a 1200x630 PNG", png[:8] == b"\x89PNG\r\n\x1a\n" and png[16:24] == (1200).to_bytes(4, "big") + (630).to_bytes(4, "big"))
head = idx1[idx1.index("<!-- GENERATED: head"):idx1.index("<!-- END GENERATED: head -->")]
ok("app home: canonical, Open Graph, Dataset JSON-LD", '<link rel="canonical"' in head and 'og:image' in head and '"@type":"Dataset"' in head)
old = man1
new = old.replace(old.splitlines()[5][:64], "0" * 64)
ok("IndexNow: changed pages are listed", len(F.changed_urls(old, new, base)) <= 1 and F.changed_urls(old, old, base) == [])
# figures on a page add up: a year's total is the sum of its table, a country's amount the sum of its yearly rows
bad = []
for f in sorted((tmp / "api" / "year").glob("*.json")):
    y = json.loads(f.read_text())
    parts = sum(y["amount_by_country_usd"].values()) + (y["amount_multi_country_usd"] or 0) + (y["amount_no_country_usd"] or 0) + (y.get("amount_unrecognized_location_usd") or 0)
    if abs(parts - y["amount_usd"]) > 1:
        bad.append(f"{f.name}: total {y['amount_usd']} vs table {parts}")
ok(f"year pages: total = sum of the country table ({len(list((tmp / 'api' / 'year').glob('*.json')))} years)", not bad, bad[:5])
bad = []
for f in sorted((tmp / "api" / "country").glob("*.json")):
    cdat = json.loads(f.read_text())
    parts = sum(cdat["single_country_amount_by_first_fy_usd"].values())
    if abs(parts - (cdat["amount_single_country_usd"] or 0)) > 1:
        bad.append(f"{f.name}: amount {cdat['amount_single_country_usd']} vs yearly rows {parts}")
ok(f"country pages: amount = sum of its yearly rows ({len(list((tmp / 'api' / 'country').glob('*.json')))} countries)", not bad, bad[:5])
ok("no page quotes the historical-summary residual as a country or year total",
   not any("historical country summary records" in (tmp / f).read_text() for f in man if f.endswith("index.html")))
size = sum((tmp / f).stat().st_size for f in man)
print(f"  generated: {len(pages)} pages, {len(api)} JSON files, {len(man)} files, {size / 1e6:.1f} MB")
ok("generated files well under GitHub Pages' 1 GB", size < 300e6)
# partner aliases: merged spellings give one key; renamed or separately registered names are cross-linked both ways
MERGED = [("Catholic Relief Services", "CATHOLIC RELIEF SERVICES - UNITED STATES CONFERENCE OF CATHOLIC BISHOPS"),
          ("Save the Children (U.S.)", "Save the Children Federation, Inc."), ("FHI360", "FHI 360"),
          ("Chemonics International, Inc.", "Chemonics International Consulting Div.")]
bad = [f"{a} / {b}" for a, b in MERGED if FP.partner_key(a) != FP.partner_key(b)]
LINKED = [("ABT GLOBAL LLC", "Abt Associates, Inc."), ("FHI 360", "FAMILY HEALTH INTERNATIONAL"), ("FHI 360", "FHI DEVELOPMENT 360 LLC")]
pjs = {}
for f in (tmp / "api" / "partner").glob("*.json"):
    j = json.loads(f.read_text())
    pjs[FP.partner_key(j["partner"])] = j
for a, b in LINKED:
    ka, kb = FP.partner_key(a), FP.partner_key(b)
    if ka == kb:
        bad.append(f"{a} / {b} merged, expected cross-links")
        continue
    for x, y in ((ka, kb), (kb, ka)):
        if x in pjs:     # a partner with a page names the other, and links to it when it has a page
            sa = [s_ for s_ in pjs[x]["see_also"] if FP.partner_key(s_["partner"]) == y]
            if not sa or (y in pjs and sa[0]["page"] != pjs[y]["page"]):
                bad.append(f"{x} -> {y} not cross-linked")
seen = sum(1 for a, b in LINKED if FP.partner_key(a) in pjs and FP.partner_key(b) in pjs)
ok(f"partner aliases: {len(MERGED)} merged pairs, {len(LINKED)} cross-linked pairs ({seen} with both pages)", not bad, bad)
# number agreement in generated sentences ("1 year", "1 is currently funded")
ok("number agreement helper", F.tfmt("{n} {n?year:years}; {m} {m?is:are}", n="1", m="3") == "1 year; 3 are")
import random
smp = pages
txt = " ".join(re.sub(r"<[^>]+>", " ", (tmp / f).read_text()) for f in smp)
plur = sorted(set(re.findall(r"(?<![\d.,$\u2212-])\b1 (?:are|years|components|editions|records|projects|accounts|lines|agencies|partners)\b(?! \()", txt)))
ok(f"number agreement on {len(smp)} pages: no '1 are' / '1 years'", not plur, plur)
# cache-busting: index.html loads site/app.js and site/style.css with the hash site/build.sh stamps (sha1, 10 hex)
idx_now = (ROOT / "index.html").read_text()
stale = [f for f in ("site/app.js", "site/style.css")
         if f'{f}?v={hashlib.sha1((ROOT / f).read_bytes()).hexdigest()[:10]}"' not in idx_now]
ok("index.html carries the current hash of site/app.js and site/style.css (run site/build.sh)", not stale, stale)

# location, partner and sector pages: no junk (numeric codes, fragments, placeholders), no $0 pages without amounts
import places  # noqa: E402
cj = [json.loads(f.read_text()) for f in sorted((tmp / "api" / "country").glob("*.json"))]
bad = [j["country"] for j in cj if not places.classify(j["country"], j.get("iso3"))]
ok(f"country pages only for countries, former countries and named regions ({len(cj)} pages)", cj and not bad, bad[:10])
bad = [j["country"] for j in cj if not (j["amount_single_country_usd"] or 0) > 0]
ok("no country page whose own total is $0", not bad, bad[:10])
meth = json.loads((tmp / "api" / "methodology.json").read_text())["locations_without_a_page"]
mhtml = (tmp / "usaid" / "methodology" / "index.html").read_text()
ok("unrecognized location values are counted on the methodology page",
   "unrecognized or unassigned" in mhtml and all(not places.classify(x) for x in meth["unrecognized"]["examples"]), meth["unrecognized"])
pj = [json.loads(f.read_text())["partner"] for f in (tmp / "api" / "partner").glob("*.json")]
ok("no placeholder partner pages (numbers, N/A, unknown, redacted, '<category> - Other')", not [x for x in pj if FP.NOISE.search(x)],
   [x for x in pj if FP.NOISE.search(x)][:10])
sj = [json.loads(f.read_text())["sector"] for f in (tmp / "api" / "sector").glob("*.json")]
ok("no sector page for a name fragment (lower-case start, e.g. 'and Systems', 'purpose')", not [x for x in sj if x[:1].islower()],
   [x for x in sj if x[:1].islower()][:10])
ok("a sector name split at its commas is one page again", not ({"policies", "regulations"} & {x.lower() for x in sj}))
for name, want in [("1000", None), ("STATE OF", None), ("Republic of", None), ("Fed. Sts.", None), ("N/A", None),
                   ("Kenya", "Kenya"), ("CENTRAL AFRICAN REPUBLIC", "Central African Republic"), ("Burma", "Myanmar"),
                   ("World", "World"), ("Yugoslavia", "Yugoslavia")]:
    got = places.classify(name)
    ok(f"places.classify({name!r}) -> {want}", (got and got[1]) == want if want else got is None, got)

# the page-load counter image (hits.sh): on the app home and every static page, image origin only, no script added
site_cfg = F.load_config(tmp, FP.DEFAULTS)
hp = F.hits_problems(tmp, site_cfg, pages)
ok(f"hits image on the app home and all {len(pages)} static pages; policy img-src https://hits.sh only", F.hits_key(site_cfg) and not hp, hp[:5])
off = dict(site_cfg, hits="")
ok("hits off: no image, the static policy without hits.sh", F.hits_img(off) == "" and "hits.sh" not in F.page_csp(off))
ok("hits image: fixed size (no layout shift), eager, no referrer, no label text",
   all(x in F.hits_img(site_cfg) for x in ('width="80"', 'height="14"', 'loading="eager"', 'decoding="async"', 'referrerpolicy="no-referrer"', "label=%20")))

if not keep:
    shutil.rmtree(tmp)
print(f"\nFINDABILITY TESTS {'FAILED (' + str(fails) + ')' if fails else 'PASSED'}")
sys.exit(1 if fails else 0)
