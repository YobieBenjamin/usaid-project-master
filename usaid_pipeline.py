#!/usr/bin/env python3
"""
USAID project master database.

Merges every public source of USAID project data that survived the agency's
2025 shutdown into one deduplicated, country-coded table of projects with
names, dollar amounts, dates, partners, beneficiaries (extracted from text) and
document/PDF locations.

One command:  ./run.sh            (venv + deps + all stages, self-validating)
Self-test:    ./run.sh --selftest (offline, synthetic data)

Sources (each cached under $USAID_DATA_DIR or ./data; re-runs skip finished work):
  dec_github   DEC metadata 1947-1989, ~70k documents   github.com/USAID/USAID-DEC
  fa           ForeignAssistance.gov complete dataset   3.7M transactions
  aiddata31    AidData Core Research Release 3.1        USAID (financing agency AID) 1973-2013
  usaspending  USAspending.gov award archive            USAID contracts + assistance, FY2008+
  iati         USAID IATI activities via d-portal       activity descriptions / budgets
  aiddata_dec  AidData archive of DEC evaluations       ~4.5k documents 2000-2023 + PDFs
  wayback      Wayback Machine CDX index of pdf.usaid.gov
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import functools
import hashlib
import html
import io
import json
import os
import re
import shutil
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import places  # noqa: E402  (which location names are real places; shared with the findability pages)

csv.field_size_limit(2**31 - 1)

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("USAID_DATA_DIR") or (ROOT / "data"))
RAW = DATA / "raw"
OUT = Path(os.environ.get("USAID_OUTPUT_DIR") or (ROOT / "output"))
UA = "usaid-project-master/2.0 (+https://github.com/YobieBenjamin/usaid-project-master)"

# --------------------------------------------------------------------------------------
# Source locations
# --------------------------------------------------------------------------------------
DEC_GITHUB_ZIP = "https://codeload.github.com/USAID/USAID-DEC/zip/refs/heads/master"
DEC_GITHUB_GIT = "https://github.com/USAID/USAID-DEC.git"

FA_SOURCES = [
    ("ForeignAssistance.gov official S3",
     "https://s3.amazonaws.com/files.explorer.devtechlab.com/us_foreign_aid_complete.csv", "csv"),
    ("Heiss mirror 2025-02-03 snapshot (Dropbox zip)",
     "https://www.dropbox.com/scl/fi/btzeaaq84wdpahb7c033g/data-raw_2025-02-03.zip"
     "?rlkey=atqpr633ayy4ya9p428vi6lon&dl=1", "zip"),
    ("Heiss Datasette mirror, USAID rows (streamed CSV)",
     "https://foreignassistance-data.andrewheiss.com/2025-02-03_foreign-assistance/"
     "~2E~2Fus_foreign_aid_complete.csv?Managing+Agency+Acronym=USAID&_stream=on&_size=max", "csv"),
]
AIDDATA31_ZIP = ("https://github.com/AidData-WM/public_datasets/releases/download/v3.1/"
                 "AidDataCore_ResearchRelease_Level1_v3.1.zip")
USAS_API = "https://api.usaspending.gov/api/v2"
IATI_DPORTAL = "http://d-portal.org/q.csv?from=act&reporting_ref=US-GOV-1&limit=-1"
IATI_DPORTAL_COUNTRY = "http://d-portal.org/q.csv?from=act,country&reporting_ref=US-GOV-1&limit=-1&select=aid,country_code"
AIDDATA_DEC_ZIP = ("https://docs.aiddata.org/ad4/datasets/"
                   "AidData_2000-2024_Archive_of_USAID_DEC_Evaluation_Reports_Dataset_Version_1_0.zip")
AIDDATA_SITE = "https://usaid-archive.aiddata.org"
AIDDATA_PDF = "https://docs.aiddata.org/ad4/pdfs/usaid-archive/{id}.pdf"
PDF_OFFICIAL = "https://pdf.usaid.gov/pdf_docs/{file}"
PDF_WAYBACK = "https://web.archive.org/web/{ts}id_/https://pdf.usaid.gov/pdf_docs/{file}"
CDX = "https://web.archive.org/cdx/search/cdx"

SOURCE_LABEL = {
    "fa": "ForeignAssistance.gov",
    "aiddata31": "AidData Core 3.1 (OECD CRS-based)",
    "usas": "USAspending.gov",
    "iati": "USAID IATI (d-portal)",
}


def log(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


# --------------------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------------------
def session():
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
    s = requests.Session()
    s.headers["User-Agent"] = UA
    r = Retry(total=5, backoff_factor=2, status_forcelist=(429, 500, 502, 503, 504),
              allowed_methods=None)
    s.mount("https://", HTTPAdapter(max_retries=r, pool_maxsize=16))
    s.mount("http://", HTTPAdapter(max_retries=r, pool_maxsize=16))
    return s


def download(url: str, dest: Path, s=None, min_bytes: int = 1, timeout=60, attempts: int = 6) -> bool:
    """Download with resume (HTTP Range) and back-off; writes .part, renames when complete."""
    s = s or session()
    if dest.exists() and dest.stat().st_size >= min_bytes:
        return True
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, attempts + 1):
        have = part.stat().st_size if part.exists() else 0
        headers = {"Range": f"bytes={have}-"} if have else {}
        try:
            with s.get(url, stream=True, timeout=timeout, allow_redirects=True, headers=headers) as r:
                if r.status_code == 416 and have:      # already complete
                    break
                if r.status_code in (404, 403, 410):
                    log(f"  HTTP {r.status_code} for {url[:110]}")
                    part.unlink(missing_ok=True)
                    return False
                if r.status_code not in (200, 206):
                    raise IOError(f"HTTP {r.status_code}")
                if r.status_code == 200:
                    have = 0
                total = int(r.headers.get("content-length") or 0) + have
                got, last = have, time.time()
                with open(part, "ab" if r.status_code == 206 else "wb") as fh:
                    for chunk in r.iter_content(1 << 20):
                        fh.write(chunk)
                        got += len(chunk)
                        if time.time() - last > 30:
                            pct = f" ({got * 100 // total}%)" if total else ""
                            log(f"  ... {got / 1e6:,.0f} MB{pct}")
                            last = time.time()
                if total and got < total:
                    raise IOError(f"incomplete {got}/{total} bytes")
            break
        except Exception as e:  # noqa: BLE001
            log(f"  attempt {attempt}/{attempts} failed: {type(e).__name__}: {e}"[:220])
            if attempt == attempts:
                part.unlink(missing_ok=True)
                return False
            time.sleep(min(20 * attempt, 120))
    if not part.exists() or part.stat().st_size < min_bytes:
        log(f"  too small: {url[:110]}")
        part.unlink(missing_ok=True)
        return False
    part.rename(dest)
    return True


# --------------------------------------------------------------------------------------
# Normalization helpers
# --------------------------------------------------------------------------------------
JUNK = {"", "0", "NA", "NONE", "NULL", "UNKNOWN", "TBD", "NOTAPPLICABLE", "VARIOUS",
        "MULTIPLE", "OTHER", "NOTAVAILABLE", "N", "X", "NAN"}
LEGACY_PRJ = re.compile(r"^\s*(\d{3})[-\s]?([0-9A-Z]{4})\s*$", re.I)


def norm_alnum(s) -> str:
    return re.sub(r"[^0-9A-Z]", "", str(s or "").upper())


def split_multi(s):
    """Identifier lists (project, award and activity numbers): '|', ';', ',' and newlines separate items."""
    return [p.strip() for p in re.split(r"[|;,\n]", str(s or "")) if p.strip()]


def split_names(s):
    """Partner and sector names: only '|' (how the loaders join distinct values), ';' and newlines separate them.
    Commas are part of names ('Chemonics International, Inc.', 'Policies, Regulations, and Systems')."""
    return [p.strip() for p in re.split(r"[|;\n]", str(s or "")) if p.strip()]


# location names that can only be fragments of a name split at a comma; the validation fails if one appears
LOCATION_FRAGMENTS = {"republic of", "democratic republic of", "democratic republic of the", "fyr", "state of",
                      "fed. sts.", "federated states of", "the", "islamic republic of", "united republic of",
                      "people's republic of", "rep.", "dem. rep.", "north", "south"}


@functools.lru_cache(maxsize=None)        # country_converter's regex search is slow; names repeat a lot
def _one_place(name: str) -> bool:
    """True when the whole string names one country, territory, former country or named region."""
    if places.classify(name):
        return True
    iso = _coco().convert(name, to="ISO3", not_found=None) if _coco() else None
    return isinstance(iso, str) and bool(re.fullmatch(r"[A-Z]{3}", iso))


def split_countries(s):
    """Location names: split like split_names; a comma splits a value only when the whole value is not one place
    ('Korea, Democratic Republic of', 'Palestine, State of' and 'Macedonia, FYR' stay whole) and every part is a
    recognized place on its own ('Kenya, Uganda' -> Kenya, Uganda)."""
    out = []
    for p in split_names(s):
        if "," in p and not _one_place(p):
            parts = [x.strip() for x in p.split(",") if x.strip()]
            if len(parts) > 1 and all(places.classify(x) for x in parts):
                out += parts
                continue
        out.append(p)
    return out


def legacy_project_key(s):
    m = LEGACY_PRJ.match(str(s or ""))
    if not m:
        return None
    code = (m.group(1) + m.group(2)).upper()
    if code[3:] == "0000" or "XXXX" in code:
        return None
    return "PRJ:" + code


def award_key(s):
    n = norm_alnum(s)
    if n in JUNK or len(n) < 6 or not re.search(r"\d", n) or not re.search(r"[A-Z]", n):
        return None
    if re.fullmatch(r"0+", re.sub(r"[A-Z]", "", n)):
        return None
    return "AWD:" + n


def keys_from_identifier(s):
    out = []
    for p in split_multi(s):
        p = re.sub(r"^US-(GOV-1|1)-", "", p.strip(), flags=re.I)  # IATI prefix
        k = legacy_project_key(p) or award_key(p)
        if k:
            out.append(k)
    return out


def norm_title(s) -> str:
    s = str(s or "").lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def year_of(s):
    m = re.search(r"(19[4-9]\d|20[0-3]\d)", str(s or ""))
    return int(m.group(1)) if m else None


def to_date(v):
    if v is None or v == "":
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    s = str(v).strip()
    head = s.split()[0].split("T")[0]
    for f in ("%Y-%m-%d", "%m/%d/%Y", "%Y%m%d", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(head, f).date()
        except ValueError:
            continue
    y = year_of(s)
    return dt.date(y, 1, 1) if y else None


def to_float(v):
    try:
        return float(str(v).replace(",", "").replace("$", "")) if v not in (None, "") else 0.0
    except ValueError:
        return 0.0


def fmt_prj(k: str) -> str:
    c = k.split(":", 1)[1]
    return f"{c[:3]}-{c[3:]}" if len(c) == 7 else c


_COCO = None


def _coco():
    """The country_converter instance (None when it is not installed: names then pass through unchanged)."""
    global _COCO
    if _COCO is None:
        try:
            import logging
            logging.getLogger("country_converter").setLevel(logging.ERROR)
            import country_converter as coco
            _COCO = coco.CountryConverter()
        except Exception:  # noqa: BLE001
            _COCO = False
    return _COCO or None


_CTRY_CACHE: dict[str, tuple[str, str]] = {}


def country_std(name: str) -> tuple[str, str]:
    """-> (standard short name, ISO3 or '') ; regional/unknown names pass through."""
    name = (name or "").strip()
    if not name:
        return "", ""
    if name in _CTRY_CACHE:
        return _CTRY_CACHE[name]
    global _COCO
    res = (name, "")
    known = places.classify(name)       # exact ISO 3166 names and aliases, former countries, named regions
    if known:
        res = (known[1], known[2])
        _CTRY_CACHE[name] = res
        return res
    if not re.search(r"region|regional|world|global|worldwide|unspecified|multi|bilateral, unallocated|"
                     r"administrator|bureau|central|interregional|program", name, re.I):
        try:
            import logging
            logging.getLogger("country_converter").setLevel(logging.ERROR)
            import country_converter as coco
            _COCO = _COCO or coco.CountryConverter()
            iso = _COCO.convert(name, to="ISO3", not_found=None)
            if isinstance(iso, str) and re.fullmatch(r"[A-Z]{3}", iso):
                res = (_COCO.convert(iso, src="ISO3", to="name_short", not_found=None), iso)
        except Exception:  # noqa: BLE001
            pass
    _CTRY_CACHE[name] = res
    return res


# --------------------------------------------------------------------------------------
# Beneficiary extraction (text-mined; labelled as such in the output)
# --------------------------------------------------------------------------------------
BENEFICIARY_GROUPS = {
    "smallholder farmers": r"small[- ]?(holder|scale) farmers?|smallholders?",
    "farmers": r"\bfarmers?\b|farm households|agricultural producers",
    "women": r"\bwomen\b|\bwomen's\b|\bfemale\b|\bmothers?\b|\bgirls?\b",
    "children": r"\bchild(ren)?\b|\binfants?\b|under[- ]fives?|\bnewborns?\b",
    "youth": r"\byouths?\b|young people|adolescents?",
    "students": r"\bstudents?\b|\bpupils?\b|\blearners?\b|schoolchildren",
    "teachers": r"\bteachers?\b",
    "refugees & displaced": r"\brefugees?\b|internally displaced|\bIDPs?\b|displaced persons|returnees",
    "people living with HIV": r"living with HIV|PLHIV|PLWHA|HIV[- ]positive",
    "orphans & vulnerable children": r"orphans?|\bOVC\b|vulnerable children",
    "patients": r"\bpatients?\b",
    "health workers": r"health (care )?workers?|nurses?|midwives|community health",
    "households": r"\bhouseholds?\b|\bfamilies\b",
    "entrepreneurs & businesses": r"entrepreneurs?|small (and medium )?(businesses|enterprises)|\bSMEs?\b|microenterprises?|MSMEs?",
    "rural poor": r"rural poor|poor rural|the poorest|low[- ]income",
    "communities": r"\bcommunit(y|ies)\b|villages?",
    "government institutions": r"\bministr(y|ies)\b|government (officials|institutions|agencies)|civil servants",
    "civil society": r"civil society|\bNGOs?\b|community[- ]based organi[sz]ations",
    "disaster-affected": r"disaster[- ]affected|earthquake|flood|cyclone|hurricane|drought[- ]affected|emergency food",
    "people with disabilities": r"disabilit(y|ies)|disabled",
}
_BG = {k: re.compile(v, re.I) for k, v in BENEFICIARY_GROUPS.items()}
_NUM = r"(\d{1,3}(?:[,\s]\d{3})+|\d+(?:\.\d+)?)\s*(million|thousand|m\b|k\b)?"
_TARGET = (r"(people|persons|individuals|beneficiaries|farmers|households|families|women|men|children|"
           r"girls|boys|students|pupils|youth|teachers|refugees|patients|health workers|nurses|"
           r"communities|villages|entrepreneurs|businesses|enterprises|orphans|mothers|infants|"
           r"smallholders|producers|clients|borrowers|trainees|participants|residents)")
_COUNT = re.compile(_NUM + r"\s+(?:[a-z-]+\s){0,3}?" + _TARGET + r"\b", re.I)


def extract_beneficiaries(texts) -> tuple[str, str]:
    groups, counts = set(), []
    for t in texts:
        if not t:
            continue
        t = str(t)
        for g, rx in _BG.items():
            if rx.search(t):
                groups.add(g)
        for m in _COUNT.finditer(t):
            n = float(m.group(1).replace(",", "").replace(" ", ""))
            mult = (m.group(2) or "").lower()
            n *= 1e6 if mult in ("million", "m") else 1e3 if mult in ("thousand", "k") else 1
            if 10 <= n <= 5e8 and not (1940 <= n <= 2035 and not mult):
                phrase = re.sub(r"\s+", " ", m.group(0)).strip()
                if phrase not in counts:
                    counts.append(phrase)
    return "|".join(sorted(groups)), "|".join(counts[:10])


# --------------------------------------------------------------------------------------
# Stage: DEC metadata from GitHub (1947-1989)
# --------------------------------------------------------------------------------------
def stage_dec_github(s) -> Path:
    d = RAW / "dec_github"
    if (d / "metadata").exists() and len(list((d / "metadata").glob("*.csv"))) >= 40:
        log("dec_github: cached")
        return d
    z = RAW / "dec_github.zip"
    log("dec_github: downloading github.com/USAID/USAID-DEC")
    if download(DEC_GITHUB_ZIP, z, s, min_bytes=10_000_000, timeout=180):
        with zipfile.ZipFile(z) as zf:
            for n in zf.namelist():
                if "/metadata/" in n and n.endswith(".csv"):
                    tgt = d / "metadata" / Path(n).name
                    tgt.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(n) as src, open(tgt, "wb") as dst:
                        shutil.copyfileobj(src, dst)
    else:
        log("dec_github: zip failed, trying git clone")
        repo = d / "repo"
        shutil.rmtree(repo, ignore_errors=True)
        if os.system(f"git clone -q --depth 1 {DEC_GITHUB_GIT} '{repo}'") != 0:
            raise SystemExit("dec_github: download failed")
        (d / "metadata").mkdir(parents=True, exist_ok=True)
        for f in (repo / "metadata").glob("*.csv"):
            shutil.copy(f, d / "metadata" / f.name)
        shutil.rmtree(repo, ignore_errors=True)
    log(f"dec_github: {len(list((d / 'metadata').glob('*.csv')))} yearly files")
    return d


def load_dec_github(d: Path):
    docs = []
    for f in sorted((d / "metadata").glob("*.csv")):
        with open(f, newline="", encoding="utf-8-sig", errors="replace") as fh:
            for r in csv.DictReader(fh):
                did = (r.get("Document ID") or "").strip()
                if not did:
                    continue
                fname = Path((r.get("File") or "").replace("\\", "/")).name
                if not fname.lower().endswith(".pdf"):
                    fname = norm_alnum(did) + ".pdf"
                prj = [legacy_project_key(p) for p in split_multi(r.get("Project Number", ""))]
                docs.append({
                    "doc_id": did, "doc_key": norm_alnum(did),
                    "title": (r.get("Document Title") or "").strip()
                             or (r.get("Document Title Translated") or "").strip(),
                    "title_en": (r.get("Document Title Translated") or "").strip(),
                    "abstract": (r.get("Abstract") or "").strip(),
                    "pub_date": (r.get("Date of Publication Fixed") or "").strip(),
                    "year": year_of(r.get("Date of Publication Fixed") or ""),
                    "doc_type": (r.get("Bibtype Name") or "").strip(),
                    "country": (r.get("USAID Geography Name") or "").strip(),
                    "project_keys": sorted({p for p in prj if p}),
                    "award_keys": sorted({k for c in split_multi(r.get("Contract/Grant Number", ""))
                                          for k in [award_key(c)] if k}),
                    "contract_raw": (r.get("Contract/Grant Number") or "").strip(),
                    "project_raw": (r.get("Project Number") or "").strip(),
                    "institution": (r.get("Institution Name") or "").strip(),
                    "language": (r.get("Language of Text") or "").strip(),
                    "pdf_file": fname,
                    "source": "DEC metadata (GitHub USAID/USAID-DEC, 2014 extract)",
                    "aiddata_pdf": "",
                })
    return docs


# --------------------------------------------------------------------------------------
# DuckDB helpers
# --------------------------------------------------------------------------------------
def duck():
    import duckdb
    con = duckdb.connect()
    con.execute("SET preserve_insertion_order=false")
    tmp = DATA / "duckdb_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory='{tmp}'")
    return con


def csv_columns(con, src_sql: str):
    return [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {src_sql}").fetchall()]


def resolver(cols, label):
    low = {c.lower(): c for c in cols}

    def col(*cands, required=True):
        for c in cands:
            if c.lower() in low:
                return '"' + low[c.lower()] + '"'
        for c in cands:
            for lc, orig in low.items():
                if c.lower() in lc:
                    return '"' + orig + '"'
        if required:
            raise SystemExit(f"{label}: none of {cands} in columns {cols}")
        return "NULL"
    return col


def dsql(x):
    return (f"coalesce(try_cast({x} AS DATE), try_strptime({x}, '%m/%d/%Y')::DATE, "
            f"try_strptime({x}, '%Y-%m-%d %H:%M:%S')::DATE, try_strptime({x}, '%m/%d/%Y %H:%M:%S')::DATE, "
            f"try_strptime(substr({x},1,10), '%Y-%m-%d')::DATE)")


def amt_sql(x):
    return f"try_cast(replace(replace({x}, ',', ''), '$', '') AS DOUBLE)"


def rows_to_dicts(cur):
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


# --------------------------------------------------------------------------------------
# Stage: ForeignAssistance.gov
# --------------------------------------------------------------------------------------
def stage_fa(s, fa_file):
    d = RAW / "fa"
    d.mkdir(parents=True, exist_ok=True)
    if fa_file:
        p = Path(fa_file).expanduser()
        return (extract_fa_zip(p, d) if p.suffix == ".zip" else p), f"local file {p.name}"
    final, done = d / "us_foreign_aid_complete.csv", d / "SOURCE.txt"
    if final.exists() and done.exists():
        log("fa: cached")
        return final, done.read_text().strip()
    for label, url, kind in FA_SOURCES:
        log(f"fa: trying {label}")
        tmp = d / ("download.zip" if kind == "zip" else "download.csv")
        tmp.unlink(missing_ok=True)
        if not download(url, tmp, s, min_bytes=5_000_000, timeout=180):
            continue
        try:
            if kind == "zip":
                p = extract_fa_zip(tmp, d)
                if p != final:
                    p.rename(final)
                tmp.unlink(missing_ok=True)
            else:
                with open(tmp, encoding="utf-8", errors="replace") as fh:
                    if "Activity" not in fh.readline():
                        log("  not a ForeignAssistance.gov CSV")
                        continue
                tmp.rename(final)
        except Exception as e:  # noqa: BLE001
            log(f"  unusable: {e}")
            continue
        done.write_text(label)
        log(f"fa: {final.stat().st_size / 1e9:.2f} GB from {label}")
        return final, label
    log("fa: WARNING every ForeignAssistance.gov source failed; continuing without it")
    return None, "unavailable"


def extract_fa_zip(z: Path, d: Path) -> Path:
    with zipfile.ZipFile(z) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith("us_foreign_aid_complete.csv")]
        if not names:
            raise ValueError(f"no us_foreign_aid_complete.csv in {z} ({zf.namelist()[:10]})")
        tgt = d / "us_foreign_aid_complete.csv"
        log(f"fa: extracting {names[0]}")
        with zf.open(names[0]) as src, open(tgt, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 22)
        for extra in ("us_foreign_aid_country.csv",):
            m = [n for n in zf.namelist() if n.lower().endswith(extra)]
            if m:
                with zf.open(m[0]) as src, open(d / extra, "wb") as dst:
                    shutil.copyfileobj(src, dst)
    return tgt


def load_fa(path: Path, all_agencies=False):
    con = duck()
    src = f"read_csv('{path}', all_varchar=true, header=true, ignore_errors=true, parallel=true, sample_size=20000)"
    cols = csv_columns(con, src)
    log(f"fa: columns = {cols}")
    c = resolver(cols, "fa")
    k = dict(aid=c("Activity ID"), name=c("Activity Name"), desc=c("Activity Description", required=False),
             pnum=c("Activity Project Number"), start=c("Activity Start Date"), end=c("Activity End Date"),
             fy=c("Fiscal Year"), amt=c("Current Dollar Amount", "Current Amount"),
             ttype=c("Transaction Type Name"), country=c("Country Name"),
             acr=c("Managing Agency Acronym"), agency=c("Managing Agency Name"),
             partner=c("Implementing Partner Name", required=False),
             sector=c("US Sector Name", "USG Sector Name", required=False),
             bureau=c("Managing Sub-agency or Bureau Name", required=False))
    where = "TRUE" if all_agencies else (
        f"(upper({k['acr']})='USAID' OR {k['agency']} ILIKE '%Agency for International Development%')")
    fyn = f"try_cast(substr({k['fy']}, 1, 4) AS INTEGER)"
    a = amt_sql(k["amt"])
    q = f"""
    SELECT {k['aid']} AS rid,
      any_value({k['name']}) FILTER (WHERE coalesce({k['name']},'')<>'') AS title,
      any_value({k['desc']}) FILTER (WHERE coalesce({k['desc']},'')<>'') AS descr,
      string_agg(DISTINCT {k['pnum']}, '|') AS ids,
      string_agg(DISTINCT {k['country']}, '|') AS countries,
      string_agg(DISTINCT {k['partner']}, '|') AS partners,
      string_agg(DISTINCT {k['sector']}, '|') AS sectors,
      min({dsql(k['start'])}) AS start_date, max({dsql(k['end'])}) AS end_date,
      min({fyn}) AS fy_first, max({fyn}) AS fy_last,
      sum({a}) FILTER (WHERE {k['ttype']} ILIKE '%obligation%') AS obligations,
      sum({a}) FILTER (WHERE {k['ttype']} ILIKE '%disburse%') AS disbursements,
      count(*) AS n_rows
    FROM {src} WHERE {where} AND {k['aid']} IS NOT NULL GROUP BY 1"""
    log("fa: aggregating transactions to activities")
    acts = rows_to_dicts(con.execute(q))
    by_year = con.execute(f"SELECT {fyn} y, count(*), count(DISTINCT {k['aid']}) FROM {src} WHERE {where} "
                          f"GROUP BY 1 ORDER BY 1").fetchall()
    total = sum(r[1] for r in by_year)
    log(f"fa: {total:,} USAID transaction rows -> {len(acts):,} activities")
    log("fa: activities by fiscal year: " + ", ".join(f"{y}:{n:,}" for y, _, n in by_year if y))
    # Historical summary rows (e.g. "USAID Grants", "ESF", "Title II ..." 1949-1998) are recorded as one
    # "activity" spanning dozens of countries with no project/award number. They are country-year
    # totals, not projects: move them to usaid_historical_country_totals.
    agg_ids = [r["rid"] for r in acts
               if not keys_from_identifier(r["ids"] or "") and len(split_countries(r["countries"])) >= 15]
    hist = []
    if agg_ids:
        con.execute("CREATE TEMP TABLE agg_ids(i VARCHAR)")
        con.executemany("INSERT INTO agg_ids VALUES (?)", [[str(i)] for i in agg_ids])
        hist = rows_to_dicts(con.execute(f"""
            SELECT {k['name']} AS program, {k['country']} AS country, {fyn} AS fiscal_year,
              sum({a}) FILTER (WHERE {k['ttype']} ILIKE '%obligation%') AS obligations_usd,
              sum({a}) FILTER (WHERE {k['ttype']} ILIKE '%disburse%') AS disbursements_usd
            FROM {src} WHERE {where} AND {k['aid']} IN (SELECT i FROM agg_ids)
            GROUP BY ALL ORDER BY country, fiscal_year, program"""))
        log(f"fa: {len(agg_ids)} historical summary activities -> {len(hist):,} country-year rows "
            f"(kept out of the project list)")
    aggset = set(map(str, agg_ids))
    out = []
    for r in acts:
        if str(r["rid"]) in aggset:
            continue
        out.append(activity("fa", r["rid"], r["title"], r["descr"], r["ids"], r["countries"],
                            r["start_date"], r["end_date"], r["fy_first"], r["fy_last"],
                            {"fa_obligations": r["obligations"] or 0.0,
                             "fa_disbursements": r["disbursements"] or 0.0},
                            r["partners"], r["sectors"]))
    return out, total, hist


def activity(src, rid, title, descr, ids, countries, start, end, fy0, fy1, amounts, partners, sectors):
    return {"uid": f"{src}:{rid}", "src": src, "rid": str(rid), "title": (title or "").strip(),
            "descr": (descr or "").strip(), "ids": ids or "",
            "keys": sorted(set(keys_from_identifier(ids or ""))),
            "countries": split_countries(countries) if countries else [],
            "start": to_date(start), "end": to_date(end),
            "fy0": fy0, "fy1": fy1, "amounts": amounts,
            "partners": partners or "", "sectors": sectors or ""}


# --------------------------------------------------------------------------------------
# Stage: AidData Core Research Release 3.1 (CRS-based project records, 1973-2013)
# --------------------------------------------------------------------------------------
def stage_aiddata31(s):
    d = RAW / "aiddata31"
    f = d / "aiddata31_full.csv"
    if f.exists():
        log("aiddata31: cached")
        return f
    z = d / "aiddata31.zip"
    log("aiddata31: downloading AidData Core Research Release 3.1 (~270 MB)")
    if not download(AIDDATA31_ZIP, z, s, min_bytes=100_000_000, timeout=300):
        log("aiddata31: WARNING download failed; continuing without it")
        return None
    with zipfile.ZipFile(z) as zf:
        n = [x for x in zf.namelist() if "CoreFull" in x][0]
        with zf.open(n) as src, open(f, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 22)
    z.unlink(missing_ok=True)
    return f


def load_aiddata31(path: Path, until_year: int):
    con = duck()
    src = f"read_csv('{path}', all_varchar=true, header=true, ignore_errors=true, sample_size=-1)"
    # USAID = financing agency "AID" (US records), only for years where ForeignAssistance.gov is thin.
    base = (f"FROM {src} WHERE donor='United States' AND financing_agency='AID' "
            f"AND try_cast(year AS INTEGER) <= {until_year}")
    q = f"""
    SELECT coalesce(nullif(trim(donor_project_id),''),
                    'T:' || lower(coalesce(title, short_description, '')) || '|' || coalesce(recipient,'')) AS rid,
      any_value(title) FILTER (WHERE coalesce(title,'')<>'') AS title,
      any_value(coalesce(long_description, short_description)) AS descr,
      string_agg(DISTINCT donor_project_id, '|') AS ids,
      string_agg(DISTINCT recipient, '|') AS countries,
      string_agg(DISTINCT implementing_agency, '|') AS partners,
      string_agg(DISTINCT coalesced_purpose_name, '|') AS sectors,
      min({dsql('start_date')}) AS start_date, max({dsql('end_date')}) AS end_date,
      min(try_cast(year AS INTEGER)) AS y0, max(try_cast(year AS INTEGER)) AS y1,
      sum({amt_sql('commitment_amount_usd_current')}) AS commit_cur,
      sum({amt_sql('commitment_amount_usd_constant')}) AS commit_const
    {base} GROUP BY 1"""
    rows = rows_to_dicts(con.execute(q))
    log(f"aiddata31: {len(rows):,} USAID project records (years <= {until_year})")
    out = []
    for r in rows:
        rid = r["rid"] if not str(r["rid"]).startswith("T:") else "T" + hashlib.sha1(r["rid"].encode()).hexdigest()[:12]
        a = activity("aiddata31", rid, r["title"] or (r["descr"] or "")[:200], r["descr"], r["ids"],
                     r["countries"], r["start_date"], r["end_date"], r["y0"], r["y1"],
                     {"aiddata31_commitments": r["commit_cur"] or 0.0}, r["partners"], r["sectors"])
        out.append(a)
    return out


# --------------------------------------------------------------------------------------
# Stage: USAspending.gov award data archive (USAID, FY2008+)
# --------------------------------------------------------------------------------------
def stage_usaspending(s, fy_from: int):
    d = RAW / "usaspending"
    d.mkdir(parents=True, exist_ok=True)
    done = d / "DONE"
    miss_f = d / "MISSING.txt"
    if done.exists() and miss_f.exists() and not miss_f.read_text().strip():
        log("usaspending: cached")
        return d
    try:
        r = s.post(f"{USAS_API}/bulk_download/list_agencies/", json={"type": "award_agencies"}, timeout=60)
        r.raise_for_status()
        js = r.json().get("agencies", {})
        allag = (js.get("cfo_agencies") or []) + (js.get("other_agencies") or [])
        ag = next(a for a in allag if "international development" in a.get("name", "").lower())
        agency_id = ag.get("toptier_agency_id") or ag.get("id")
        log(f"usaspending: USAID agency id {agency_id} ({ag.get('name')})")
    except Exception as e:  # noqa: BLE001
        log(f"usaspending: WARNING could not resolve agency ({e}); skipping")
        return None
    this_fy = dt.date.today().year + (1 if dt.date.today().month >= 10 else 0)
    ok, missing, streak = 0, [], 0
    for fy in range(fy_from, this_fy + 1):
        for typ in ("contracts", "assistance"):
            if streak >= 3:  # server refusing: stop for this run, resume next time
                missing.append(f"FY{fy} {typ}")
                continue
            try:
                r = s.post(f"{USAS_API}/bulk_download/list_monthly_files/",
                           json={"agency": agency_id, "fiscal_year": fy, "type": typ}, timeout=60)
                r.raise_for_status()
                files = [f for f in r.json().get("monthly_files", []) if "_Full_" in f.get("file_name", "")]
            except Exception as e:  # noqa: BLE001
                log(f"usaspending: FY{fy} {typ}: list failed ({e})"[:200])
                missing.append(f"FY{fy} {typ}")
                streak += 1
                continue
            if not files:
                continue
            f = sorted(files, key=lambda x: x.get("updated_date", ""))[-1]
            z = d / f["file_name"]
            if download(f["url"], z, s, min_bytes=1000, timeout=900, attempts=4):
                ok += 1
                streak = 0
                log(f"usaspending: FY{fy} {typ} {z.stat().st_size / 1e6:,.0f} MB")
            else:
                missing.append(f"FY{fy} {typ}")
                streak += 1
                if streak == 3:
                    log("usaspending: 3 files in a row failed; skipping the rest this run (re-run resumes)")
            time.sleep(5)  # be gentle with files.usaspending.gov
    (d / "MISSING.txt").write_text("\n".join(missing))
    if ok and not missing:
        done.write_text(str(ok))
    if missing:
        log(f"usaspending: WARNING {len(missing)} files not downloaded ({', '.join(missing[:6])}…); re-run to resume")
    return d if ok else None


def load_usaspending(d: Path):
    con = duck()
    out = []
    for kind in ("Contracts", "Assistance"):
        zips = sorted(d.glob(f"*_{kind}_Full_*.zip"))
        if not zips:
            continue
        x = d / f"x_{kind.lower()}"
        if not x.exists():
            x.mkdir()
            for z in zips:
                with zipfile.ZipFile(z) as zf:
                    for n in zf.namelist():
                        if n.lower().endswith(".csv"):
                            tgt = x / (z.stem + "__" + Path(n).name)
                            with zf.open(n) as src, open(tgt, "wb") as dst:
                                shutil.copyfileobj(src, dst, 1 << 22)
        src = (f"read_csv('{x}/*.csv', all_varchar=true, header=true, ignore_errors=true, "
               f"union_by_name=true, sample_size=20000)")
        cols = csv_columns(con, src)
        c = resolver(cols, f"usaspending {kind}")
        key = c("contract_award_unique_key", "assistance_award_unique_key", "award_unique_key")
        q = f"""
        SELECT {key} AS rid,
          any_value({c('award_id_piid', 'award_id_fain', 'award_id')}) AS award_id,
          any_value({c('parent_award_id_piid', 'uri', required=False)}) AS parent_id,
          any_value({c('prime_award_base_transaction_description', 'transaction_description')}) AS descr,
          string_agg(DISTINCT {c('primary_place_of_performance_country_name', 'recipient_country_name')}, '|') AS countries,
          string_agg(DISTINCT {c('recipient_name')}, '|') AS partners,
          string_agg(DISTINCT {c('product_or_service_code_description', 'cfda_title', 'assistance_listing_title', required=False)}, '|') AS sectors,
          min({dsql(c('period_of_performance_start_date'))}) AS start_date,
          max({dsql(c('period_of_performance_current_end_date'))}) AS end_date,
          min(try_cast({c('action_date_fiscal_year')} AS INTEGER)) AS fy0,
          max(try_cast({c('action_date_fiscal_year')} AS INTEGER)) AS fy1,
          sum({amt_sql(c('federal_action_obligation'))}) AS obligated,
          max({amt_sql(c('total_outlayed_amount_for_overall_award', required=False))}) AS outlayed
        FROM {src}
        WHERE {c('awarding_agency_name')} ILIKE '%International Development%'
           OR {c('funding_agency_name')} ILIKE '%International Development%'
        GROUP BY 1"""
        rows = rows_to_dicts(con.execute(q))
        log(f"usaspending: {len(rows):,} USAID {kind.lower()} awards")
        for r in rows:
            ids = "|".join(x for x in (r["award_id"], r["parent_id"] if kind == "Contracts" else None) if x)
            out.append(activity("usas", r["rid"], (r["descr"] or "")[:200], r["descr"], r["award_id"] or "",
                                r["countries"], r["start_date"], r["end_date"], r["fy0"], r["fy1"],
                                {"usaspending_obligations": r["obligated"] or 0.0,
                                 "usaspending_outlays": r["outlayed"] or 0.0},
                                r["partners"], r["sectors"]))
            out[-1]["parent_award"] = r["parent_id"] or ""
    return out


# --------------------------------------------------------------------------------------
# Stage: IATI (USAID = reporting org US-GOV-1) via d-portal
# --------------------------------------------------------------------------------------
def stage_iati(s):
    f = RAW / "iati" / "usaid_iati.csv"
    if f.exists() and f.stat().st_size > 100_000:
        log("iati: cached")
    else:
        log("iati: downloading USAID activities from d-portal")
        if not download(IATI_DPORTAL, f, s, min_bytes=100_000, timeout=900):
            return None
    if download(IATI_DPORTAL_COUNTRY, f.with_name("usaid_iati_country.csv"), s, min_bytes=1000, timeout=900):
        log("iati: recipient-country list downloaded")
    return f


def load_iati(path: Path):
    con = duck()
    src = f"read_csv('{path}', all_varchar=true, header=true, ignore_errors=true, sample_size=-1)"
    cols = csv_columns(con, src)
    log(f"iati: columns = {cols}")
    c = resolver(cols, "iati")
    idc = c("aid", "iati-identifier", "iati_identifier", "identifier")
    q = f"""
    SELECT {idc} AS rid,
      any_value({c('title')}) AS title, any_value({c('description', required=False)}) AS descr,
      string_agg(DISTINCT {c('country_code', 'country', 'recipient', required=False)}, '|') AS countries,
      string_agg(DISTINCT {c('participating', 'funder_ref', 'implementing', required=False)}, '|') AS partners,
      string_agg(DISTINCT {c('sector', required=False)}, '|') AS sectors,
      min({dsql(c('day_start', 'start', required=False))}) AS start_date,
      max({dsql(c('day_end', 'end', required=False))}) AS end_date,
      sum({amt_sql(c('commitment', required=False))}) AS commitment,
      sum({amt_sql(c('spend', 'disbursement', required=False))}) AS spend
    FROM {src} WHERE {idc} IS NOT NULL GROUP BY 1"""
    rows = rows_to_dicts(con.execute(q))
    log(f"iati: {len(rows):,} activities")
    cf = path.with_name("usaid_iati_country.csv")
    if cf.exists():
        try:
            csrc = f"read_csv('{cf}', all_varchar=true, header=true, ignore_errors=true)"
            ccols = csv_columns(con, csrc)
            cc = resolver(ccols, "iati country")
            m = dict(con.execute(f"SELECT {cc('aid')}, string_agg(DISTINCT {cc('country_code')}, '|') "
                                 f"FROM {csrc} GROUP BY 1").fetchall())
            for r in rows:
                if not r["countries"] and m.get(r["rid"]):
                    r["countries"] = m[r["rid"]]
            log(f"iati: countries attached to {sum(1 for r in rows if r['countries']):,} activities")
        except SystemExit as e:
            log(f"iati: country file unusable ({e})")
    out = []
    for r in rows:
        cs = "|".join(country_iso2_to_name(x) for x in split_multi(r["countries"]))
        out.append(activity("iati", r["rid"], r["title"], r["descr"], r["rid"], cs, r["start_date"],
                            r["end_date"], (r["start_date"].year + (1 if r["start_date"].month >= 10 else 0)) if r["start_date"] else None,
                            None, {"iati_commitments": r["commitment"] or 0.0, "iati_spend": r["spend"] or 0.0},
                            r["partners"], r["sectors"]))
    return out


def country_iso2_to_name(x):
    x = (x or "").strip()
    if re.fullmatch(r"[A-Z]{2}", x):
        try:
            import country_converter as coco
            n = coco.convert(x, src="ISO2", to="name_short", not_found=None)
            return n if isinstance(n, str) else x
        except Exception:  # noqa: BLE001
            return x
    return x


# --------------------------------------------------------------------------------------
# Stage: AidData DEC evaluation archive (documents + PDFs)
# --------------------------------------------------------------------------------------
class Lines(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lines, self.cur, self.meta, self.skip = [], [], {}, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        if tag == "meta" and (a.get("property") or a.get("name")):
            self.meta[a.get("property") or a.get("name")] = a.get("content", "")
        if tag in ("p", "div", "li", "dt", "dd", "tr", "td", "th", "br", "h1", "h2", "h3", "h4",
                   "span", "section", "header"):
            self.flush()

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip -= 1
        self.flush()

    def handle_data(self, data):
        if not self.skip:
            self.cur.append(data)

    def flush(self):
        t = re.sub(r"\s+", " ", "".join(self.cur)).strip()
        if t:
            self.lines.append(html.unescape(t))
        self.cur = []


AID_LABELS = ["Authors", "Year", "Location", "Language", "Institution", "Sector", "Keywords",
              "Contract", "Program title", "Project number", "Abstract"]


def parse_aiddata_record(doc_id, text):
    p = Lines()
    p.feed(text)
    p.flush()
    rec = {"doc_id": doc_id,
           "title": re.sub(r"\s*\|\s*USAID Development Experience Clearinghouse\s*$", "",
                           p.meta.get("og:title", ""))}
    for i, ln in enumerate(p.lines):
        for lab in AID_LABELS:
            key = lab.lower()
            if key in rec:
                continue
            if ln in (lab, lab + ":") and i + 1 < len(p.lines):
                rec[key] = p.lines[i + 1]
            elif ln.startswith(lab + ":"):
                rec[key] = ln.split(":", 1)[1].strip()
    return rec


DOCID_RE = re.compile(r"^(P[A-Z][A-Z0-9]{6}|P[A-Z]-[A-Z]{3}-\d{3})$")


def map_generic(r):
    low = {str(k).strip().lower(): ("" if v is None else str(v).strip()) for k, v in r.items()}

    def pick(*names):
        for n in names:
            for k, v in low.items():
                if v and (k == n or n in k):
                    return v
        return ""
    did = pick("document id", "doc_id", "docid", "dec id", "dec_id")
    if not did or not DOCID_RE.match(did.upper()):
        did = next((v for v in low.values() if DOCID_RE.match(v.upper())), "")
    if not did:
        return None
    return {"doc_id": did.upper(), "title": pick("document title", "title"),
            "year": pick("year", "publication date", "date"), "location": pick("location", "geography", "country"),
            "contract": pick("contract", "grant", "award"), "project number": pick("project number", "project"),
            "institution": pick("institution", "organization"), "language": pick("language"),
            "abstract": pick("abstract", "summary", "description"), "doc_type": pick("bibtype", "document type")}


def stage_aiddata_dec(s, workers, skip):
    d = RAW / "aiddata_dec"
    d.mkdir(parents=True, exist_ok=True)
    out = d / "records.json"
    if out.exists():
        log("aiddata_dec: cached")
        return json.loads(out.read_text())
    if skip:
        return []
    recs = {}
    z = d / "archive.zip"
    log("aiddata_dec: downloading archive zip")
    if download(AIDDATA_DEC_ZIP, z, s, min_bytes=100_000, timeout=900):
        try:
            with zipfile.ZipFile(z) as zf:
                names = zf.namelist()
                log(f"aiddata_dec: zip has {len(names):,} entries; e.g. {names[:5]}")
                for n in names:
                    low = n.lower()
                    if low.endswith((".csv", ".tsv")):
                        with zf.open(n) as fh:
                            txt = io.TextIOWrapper(fh, encoding="utf-8-sig", errors="replace")
                            for r in csv.DictReader(txt, delimiter="\t" if low.endswith(".tsv") else ","):
                                m = map_generic(r)
                                if m:
                                    recs[m["doc_id"]] = {**recs.get(m["doc_id"], {}), **m}
                    elif low.endswith(".json"):
                        try:
                            data = json.loads(zf.read(n).decode("utf-8", "replace"))
                            items = data if isinstance(data, list) else data.get("records") or data.get("data") or []
                            for r in items:
                                if isinstance(r, dict):
                                    m = map_generic(r)
                                    if m:
                                        recs[m["doc_id"]] = {**recs.get(m["doc_id"], {}), **m}
                        except Exception:  # noqa: BLE001
                            pass
            log(f"aiddata_dec: {len(recs):,} metadata rows in zip")
        except Exception as e:  # noqa: BLE001
            log(f"aiddata_dec: zip unreadable ({e})")
    pages = d / "pages"
    pages.mkdir(exist_ok=True)
    ids, page, empty = [], 1, 0
    while page < 2000 and empty < 2:
        f = pages / f"list_{page:04d}.html"
        if not f.exists():
            try:
                r = s.get(f"{AIDDATA_SITE}/?q=&scope=all&sort=year-desc&page={page}", timeout=60)
                if r.status_code != 200:
                    break
                f.write_text(r.text)
            except Exception as e:  # noqa: BLE001
                log(f"aiddata_dec: listing stopped at page {page}: {e}")
                break
        new = [x for x in dict.fromkeys(re.findall(r"/evaluations/([A-Za-z0-9]+)", f.read_text())) if x not in ids]
        empty = empty + 1 if not new else 0
        ids += new
        page += 1
    log(f"aiddata_dec: {len(ids):,} record IDs in listing")

    def fetch(doc_id):
        f = pages / f"rec_{doc_id}.html"
        if not f.exists():
            r = s.get(f"{AIDDATA_SITE}/evaluations/{doc_id}", timeout=60)
            if r.status_code != 200:
                return doc_id, None
            f.write_text(r.text)
        return doc_id, parse_aiddata_record(doc_id, f.read_text())

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(fetch, i) for i in ids]
        for n, fu in enumerate(as_completed(futs), 1):
            try:
                doc_id, rec = fu.result()
            except Exception:  # noqa: BLE001
                continue
            if rec:
                base = recs.get(doc_id, {})
                base.update({k: v for k, v in rec.items() if v and not base.get(k)})
                recs[doc_id] = base
            if n % 1000 == 0:
                log(f"aiddata_dec: {n:,}/{len(ids):,} record pages")
    result = list(recs.values())
    if result:
        out.write_text(json.dumps(result))
    log(f"aiddata_dec: {len(result):,} records")
    return result


def load_aiddata_dec(recs):
    docs = []
    for r in recs:
        did = r.get("doc_id", "").upper()
        if not did:
            continue
        docs.append({
            "doc_id": did, "doc_key": norm_alnum(did), "title": r.get("title", ""), "title_en": "",
            "abstract": r.get("abstract", "") or r.get("program title", ""),
            "pub_date": str(r.get("year", "")), "year": year_of(r.get("year", "")),
            "doc_type": r.get("doc_type") or "Evaluation", "country": r.get("location", ""),
            "project_keys": sorted({k for p in split_multi(r.get("project number", ""))
                                    for k in [legacy_project_key(p)] if k}),
            "award_keys": sorted({k for c in split_multi(r.get("contract", "")) for k in [award_key(c)] if k}),
            "contract_raw": r.get("contract", ""), "project_raw": r.get("project number", ""),
            "institution": r.get("institution", ""), "language": r.get("language", ""),
            "pdf_file": norm_alnum(did) + ".pdf", "source": "AidData DEC evaluation archive (2026)",
            "aiddata_pdf": AIDDATA_PDF.format(id=did)})
    return docs


# --------------------------------------------------------------------------------------
# Stage: Wayback CDX index of pdf.usaid.gov
# --------------------------------------------------------------------------------------
def stage_wayback(s, skip):
    """Index every archived pdf.usaid.gov/pdf_docs/ file using the CDX *paged* API (resumable)."""
    d = RAW / "wayback"
    d.mkdir(parents=True, exist_ok=True)
    done = d / "DONE"
    if not done.exists() and not skip:
        base = {"url": "pdf.usaid.gov/pdf_docs/", "matchType": "prefix"}
        try:
            r = s.get(CDX, params={**base, "showNumPages": "true"}, timeout=120)
            pages = int(r.text.strip())
        except Exception as e:  # noqa: BLE001
            log(f"wayback: could not get page count ({e}); skipping")
            pages = 0
        log(f"wayback: {pages} CDX pages to fetch")
        fails = 0
        for pg in range(pages):
            f = d / f"page_{pg:05d}.tsv"
            if f.exists():
                continue
            for attempt in range(1, 5):
                try:
                    r = s.get(CDX, params={**base, "page": pg, "fl": "original,timestamp,statuscode",
                                           "filter": "statuscode:200"}, timeout=300)
                    r.raise_for_status()
                    lines = [ln.split(" ") for ln in r.text.splitlines() if ln.strip()]
                    f.write_text("".join(f"{x[0]}\t{x[1]}\n" for x in lines if len(x) >= 2))
                    break
                except Exception as e:  # noqa: BLE001
                    if attempt == 4:
                        log(f"wayback: page {pg} failed ({e})")
                        fails += 1
                    time.sleep(10 * attempt)
            if pg % 25 == 0:
                log(f"wayback: page {pg + 1}/{pages}")
            time.sleep(0.5)
        if pages and not fails:
            done.write_text("ok")
    idx = {}
    for f in sorted(d.glob("page_*.tsv")):
        for line in open(f):
            url, _, ts = line.rstrip("\n").partition("\t")
            name = url.rsplit("/", 1)[-1].split("?")[0]
            if name.lower().endswith(".pdf"):
                k = norm_alnum(name[:-4])
                if k not in idx or ts > idx[k][1]:
                    idx[k] = (name, ts)
    log(f"wayback: {len(idx):,} archived DEC PDFs indexed")
    return idx


# --------------------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------------------
class DSU:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            if ra > rb:
                ra, rb = rb, ra
            self.p[rb] = ra


def merge_docs(*doc_lists):
    out = {}
    for docs in doc_lists:
        for d in docs:
            k = d["doc_key"]
            if k not in out:
                out[k] = dict(d)
                out[k]["sources"] = {d["source"]}
                continue
            o = out[k]
            o["sources"].add(d["source"])
            for f in ("title", "abstract", "pub_date", "year", "doc_type", "country", "institution",
                      "language", "contract_raw", "project_raw", "aiddata_pdf"):
                if not o.get(f) and d.get(f):
                    o[f] = d[f]
            o["project_keys"] = sorted(set(o["project_keys"]) | set(d["project_keys"]))
            o["award_keys"] = sorted(set(o["award_keys"]) | set(d["award_keys"]))
    return out


# Headline amount: first non-zero wins. Only sources built to be summed across projects are used:
# ForeignAssistance.gov (activity-level, 2001+) and AidData/OECD CRS (USAID records up to 2000).
# USAspending and IATI figures overlap ForeignAssistance.gov's own budget lines in ways that cannot
# be matched record-by-record, so they are kept in their own columns but never counted in totals.
AMOUNT_PRIORITY = [
    ("fa_obligations", "ForeignAssistance.gov obligations"),
    ("aiddata31_commitments", "AidData/OECD CRS commitments"),
    ("fa_disbursements", "ForeignAssistance.gov disbursements"),
]
AMOUNT_COLS = ["fa_obligations", "fa_disbursements", "usaspending_obligations", "usaspending_outlays",
               "aiddata31_commitments", "iati_commitments", "iati_spend"]


def build(acts, docs, wayback, meta, hub_limit=25, fuzzy=True):
    dsu = DSU()
    reasons = collections.defaultdict(set)
    key_acts = collections.defaultdict(set)
    key_docs = collections.defaultdict(set)
    A = {a["uid"]: a for a in acts}
    for a in acts:
        dsu.find(a["uid"])
        for k in a["keys"]:
            key_acts[k].add(a["uid"])
    for dk, d in docs.items():
        for k in d["project_keys"] + d["award_keys"]:
            key_docs[k].add(dk)

    # Hubs: identifiers shared by many differently-titled activities (umbrella IDVs, budget lines)
    hubs = set()
    for k, ids in key_acts.items():
        if len({norm_title(A[i]["title"]) for i in ids}) > hub_limit:
            hubs.add(k)
    prj_per_award = collections.defaultdict(set)
    for d in docs.values():
        if len(d["project_keys"]) == 1:
            for aw in d["award_keys"]:
                prj_per_award[aw].add(d["project_keys"][0])
    hubs |= {aw for aw, p in prj_per_award.items() if len(p) > 1}

    # 1) activities sharing an identifier (across all sources) = same project
    for k, ids in key_acts.items():
        if k in hubs:
            continue
        for u in ids:
            dsu.union(u, k)
        if len({A[u]["src"] for u in ids}) > 1:
            for u in ids:
                reasons[u].add("cross_source_identifier")

    # 2) USAspending task orders roll up to their parent award only when the parent is a
    #    known non-hub project identifier (keeps IDV umbrellas from merging everything)
    for a in acts:
        if a["src"] == "usas" and a.get("parent_award"):
            pk = award_key(a["parent_award"])
            if pk and pk not in hubs and pk in key_acts and len(key_acts[pk]) <= hub_limit:
                dsu.union(a["uid"], pk)
                reasons[a["uid"]].add("usas_parent_award")

    # 3) DEC: a document naming exactly one project number ties its contracts to it
    for d in docs.values():
        prj = d["project_keys"]
        for k in prj:
            dsu.find(k)
        if len(prj) == 1 and 0 < len(d["award_keys"]) <= 2:
            for aw in d["award_keys"]:
                if aw not in hubs:
                    dsu.union(prj[0], aw)
        if not prj and len(d["award_keys"]) == 1 and d["award_keys"][0] not in hubs:
            dsu.find(d["award_keys"][0])

    # 4) same-source duplicates with no identifier: same name + country + start
    sig = collections.defaultdict(list)
    for a in acts:
        if not a["keys"] and a["title"]:
            sig[(a["src"], norm_title(a["title"]), "|".join(a["countries"]).lower(), str(a["start"] or a["fy0"]))].append(a["uid"])
    for (_, t, _, _), ids in sig.items():
        if len(t) >= 8 and len(ids) > 1:
            for x in ids[1:]:
                dsu.union(ids[0], x)
                reasons[x].add("same_name_country_start")

    def component_keys():
        size = collections.Counter(dsu.find(x) for x in list(dsu.p))
        ck = collections.defaultdict(set)
        for k in set(key_acts) | set(key_docs):
            if k in hubs:
                continue
            r = dsu.find(k)
            if (k.startswith("PRJ:") or k in key_acts or size[r] > 1
                    or any(len(docs[dk]["project_keys"]) == 0 for dk in key_docs.get(k, ()))):
                ck[r].add(k)
        return ck

    # 5) conservative fuzzy link: DEC-only legacy project <-> identifier-less activity,
    #    same ISO country, overlapping years (+-3), token_set_ratio >= 92
    fuzzy_links = 0
    if fuzzy:
        try:
            from rapidfuzz import fuzz, process
        except ImportError:
            fuzz = None
        if fuzz:
            comp_keys = component_keys()
            free = collections.defaultdict(list)
            for a in acts:
                if not a["keys"] and a["title"]:
                    for c in a["countries"]:
                        iso = country_std(c)[1] or c.lower()
                        free[iso].append((norm_title(a["title"]), a["uid"], a["fy0"], a["fy1"] or a["fy0"]))
            for root, ks in list(comp_keys.items()):
                if not any(k.startswith("PRJ:") for k in ks) or any(key_acts.get(k) for k in ks):
                    continue
                ds = [docs[x] for k in ks for x in key_docs.get(k, ())]
                ctry = collections.Counter(d["country"] for d in ds if d["country"]).most_common(1)
                years = [d["year"] for d in ds if d["year"]]
                if not ctry or not years:
                    continue
                iso = country_std(ctry[0][0])[1] or ctry[0][0].lower()
                y0, y1 = min(years) - 3, max(years) + 3
                cands = [c for c in free.get(iso, []) if (c[2] or 0) <= y1 and (c[3] or 9999) >= y0]
                if not cands:
                    continue
                for t in list({norm_title(d.get("title_en") or d["title"]) for d in ds if d["title"]})[:20]:
                    if len(t) < 15:
                        continue
                    best = process.extractOne(t, [c[0] for c in cands], scorer=fuzz.token_set_ratio, score_cutoff=92)
                    if best:
                        u = cands[best[2]][1]
                        dsu.union(root, u)
                        reasons[u].add("fuzzy_title_country_years")
                        fuzzy_links += 1
                        break

    comp_keys = component_keys()
    comp_acts = collections.defaultdict(list)
    for a in acts:
        comp_acts[dsu.find(a["uid"])].append(a)

    projects, doc_links = [], collections.defaultdict(set)
    country_rows = collections.defaultdict(lambda: {"projects": 0, "amount": 0.0, "multi_projects": 0,
                                                    "y0": None, "y1": None, "docs": 0})
    for root in sorted(set(comp_keys) | set(comp_acts)):
        ks = comp_keys.get(root, set())
        ars = comp_acts.get(root, [])
        dks = {dk for k in ks for dk in key_docs.get(k, ())}
        members = sorted(ks) + sorted(a["uid"] for a in ars)
        uid = "USAID-" + hashlib.sha1("|".join(members).encode()).hexdigest()[:12].upper()
        for dk in dks:
            doc_links[dk].add(uid)
        dds = [docs[x] for x in dks]

        def first(vals):
            c = collections.Counter(v for v in vals if v)
            return c.most_common(1)[0][0] if c else ""

        # title: FA > IATI > AidData > USAspending > DEC design doc > any DEC title
        title = ""
        for src in ("fa", "iati", "aiddata31", "usas"):
            title = first(a["title"] for a in ars if a["src"] == src)
            if title:
                break
        design = [d for d in dds if re.search(r"design|project paper|planning|agreement", d["doc_type"], re.I)]
        title = title or first((d.get("title_en") or d["title"]) for d in sorted(design, key=lambda x: x["year"] or 9999)) \
            or first((d.get("title_en") or d["title"]) for d in dds)

        raw_c = {c for a in ars for c in a["countries"]} | {d["country"] for d in dds if d["country"]}
        std = sorted({country_std(c) for c in raw_c if c})
        names = sorted({n for n, _ in std if n})
        isos = sorted({i for _, i in std if i})

        amounts = {c: 0.0 for c in AMOUNT_COLS}
        for a in ars:
            for c, v in a["amounts"].items():
                amounts[c] += v or 0.0
        best, basis = 0.0, ("reference only: USAspending/IATI (not counted in totals)"
                            if (amounts["usaspending_obligations"] or amounts["iati_commitments"]) else "")
        for c, label in AMOUNT_PRIORITY:
            if amounts[c] and amounts[c] > 0:
                best, basis = amounts[c], label
                break

        starts = [a["start"] for a in ars if a["start"]]
        ends = [a["end"] for a in ars if a["end"]]
        fys = [a["fy0"] for a in ars if a["fy0"]] + [a["fy1"] for a in ars if a["fy1"]]
        dy = [d["year"] for d in dds if d["year"]]
        cov0 = [x for x in [min(starts) if starts else None,
                            dt.date(min(fys) - 1, 10, 1) if fys else None,
                            dt.date(min(dy), 1, 1) if dy else None] if x]
        cov1 = [x for x in [max(ends) if ends else None,
                            dt.date(max(fys), 9, 30) if fys else None,
                            dt.date(max(dy), 12, 31) if dy else None] if x]

        srcs = {SOURCE_LABEL[a["src"]] for a in ars}
        for d in dds:
            srcs |= d["sources"]
        methods = set()
        for a in ars:
            methods |= reasons.get(a["uid"], set())
        if ars and dds and "fuzzy_title_country_years" not in methods:
            methods.add("activity_document_identifier")
        if not ars:
            methods.add("documents_only")
        elif not dds:
            methods.add("activities_only")
        if len({a["src"] for a in ars}) == 1 and ars and not dds:
            methods.add(f"single_source_{ars[0]['src']}")

        descr = first(a["descr"] for a in ars if a["src"] in ("fa", "iati")) or first(a["descr"] for a in ars)
        texts = [title, descr] + [a["descr"] for a in ars][:20] + [d.get("abstract", "") for d in dds][:20]
        groups, counts = extract_beneficiaries(texts)
        partners = sorted({p for a in ars for p in split_names(a["partners"])} | {d["institution"] for d in dds if d["institution"]})
        sectors = sorted({p for a in ars for p in split_names(a["sectors"])})
        pdfs = [d["doc_id"] for d in sorted(dds, key=lambda x: x["year"] or 0) if d["doc_key"] in wayback or d.get("aiddata_pdf")]

        p = {
            "project_uid": uid,
            "project_title": (title or "").strip()[:500],
            "countries": "|".join(names),
            "country_iso3": "|".join(isos),
            "n_countries": len(names),
            "project_amount_usd": round(best, 2),
            "amount_basis": basis,
            **{f"{c}_usd": round(amounts[c], 2) for c in AMOUNT_COLS},
            "coverage_start": min(cov0).isoformat() if cov0 else "",
            "coverage_end": max(cov1).isoformat() if cov1 else "",
            "first_fiscal_year": min(fys) if fys else "",
            "last_fiscal_year": max(fys) if fys else "",
            "activity_start": min(starts).isoformat() if starts else "",
            "activity_end": max(ends).isoformat() if ends else "",
            "dec_doc_years": f"{min(dy)}-{max(dy)}" if dy else "",
            "beneficiary_groups_extracted": groups,
            "beneficiary_counts_extracted": counts,
            "implementing_partners": "|".join(partners)[:1500],
            "sectors": "|".join(sectors)[:800],
            "legacy_project_numbers": "|".join(fmt_prj(k) for k in sorted(ks) if k.startswith("PRJ:")),
            "award_and_activity_numbers": "|".join(sorted({x for a in ars for x in split_multi(a["ids"])} |
                                                          {k[4:] for k in ks if k.startswith("AWD:")}))[:2000],
            "sources": "|".join(sorted(srcs)),
            "match_method": "|".join(sorted(methods)),
            "n_source_records": len(ars),
            "source_record_ids": "|".join(sorted(a["uid"] for a in ars))[:3000],
            "n_dec_documents": len(dds),
            "n_pdfs_located": len(pdfs),
            "dec_document_ids": "|".join(d["doc_id"] for d in sorted(dds, key=lambda x: x["year"] or 0))[:3000],
            "description": (descr or "")[:2000],
        }
        projects.append(p)
        y0 = p["first_fiscal_year"] or (min(dy) if dy else None)
        y1 = p["last_fiscal_year"] or (max(dy) if dy else None)
        for n, i in std:
            if not n:
                continue
            cr = country_rows[(n, i)]
            cr["projects"] += 1
            cr["docs"] += len(dds)
            if len(std) == 1:
                cr["amount"] += best
            else:
                cr["multi_projects"] += 1
            cr["y0"] = min(x for x in (cr["y0"], y0) if x) if (cr["y0"] or y0) else None
            cr["y1"] = max(x for x in (cr["y1"], y1) if x) if (cr["y1"] or y1) else None

    documents = []
    for dk, d in docs.items():
        wb = wayback.get(dk)
        documents.append({
            "doc_id": d["doc_id"], "title": d["title"], "title_english": d.get("title_en", ""),
            "year": d["year"] or "", "doc_type": d["doc_type"], "country": d["country"],
            "country_iso3": country_std(d["country"])[1],
            "legacy_project_numbers": "|".join(fmt_prj(k) for k in d["project_keys"]),
            "contract_grant_numbers": d.get("contract_raw", ""),
            "project_uids": "|".join(sorted(doc_links.get(dk, ()))),
            "institution": d["institution"], "language": d["language"],
            "abstract": (d.get("abstract") or "")[:3000],
            "sources": "|".join(sorted(d["sources"])),
            "pdf_official_url": PDF_OFFICIAL.format(file=d["pdf_file"]),
            "pdf_archived": "yes" if (wb or d.get("aiddata_pdf")) else "unknown",
            "pdf_wayback_url": PDF_WAYBACK.format(ts=wb[1], file=wb[0]) if wb else "",
            "pdf_aiddata_url": d.get("aiddata_pdf", ""),
            "pdf_best_url": d.get("aiddata_pdf") or (PDF_WAYBACK.format(ts=wb[1], file=wb[0]) if wb else ""),
        })

    countries = [{"country": n, "iso3": i, "n_projects": v["projects"],
                  "amount_usd_single_country_projects": round(v["amount"], 2),
                  "n_multi_country_projects": v["multi_projects"], "n_dec_documents": v["docs"],
                  "first_year": v["y0"] or "", "last_year": v["y1"] or ""}
                 for (n, i), v in sorted(country_rows.items(), key=lambda x: -x[1]["amount"])]

    stats = dict(meta)
    stats.update({
        "source_records_total": len(acts),
        **{f"source_records_{s}": sum(1 for a in acts if a["src"] == s) for s in SOURCE_LABEL},
        "dec_documents": len(docs), "projects": len(projects),
        "projects_with_amount": sum(1 for p in projects if p["project_amount_usd"]),
        "total_project_amount_usd": round(sum(p["project_amount_usd"] for p in projects), 2),
        "projects_with_country": sum(1 for p in projects if p["countries"]),
        "projects_with_beneficiary_info": sum(1 for p in projects if p["beneficiary_groups_extracted"]),
        "hub_identifiers_not_merged": len(hubs), "fuzzy_links": fuzzy_links,
        "wayback_pdfs_indexed": len(wayback),
        "docs_linked_to_projects": sum(1 for d in documents if d["project_uids"]),
        "docs_with_pdf_located": sum(1 for d in documents if d["pdf_best_url"]),
    })
    return projects, documents, countries, stats, hubs


# --------------------------------------------------------------------------------------
# Output, validation, report
# --------------------------------------------------------------------------------------
def write_csv(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("")
        return
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def validate(projects, documents, acts, stats):
    errs = []
    uids = [p["project_uid"] for p in projects]
    if len(uids) != len(set(uids)):
        errs.append("duplicate project_uid values")
    if sum(p["n_source_records"] for p in projects) != len(acts):
        errs.append("source records do not reconcile: each must land in exactly one project")
    uidset = set(uids)
    for d in documents:
        if any(u and u not in uidset for u in d["project_uids"].split("|")):
            errs.append(f"doc {d['doc_id']} points at a missing project")
            break
    ids = [d["doc_id"] for d in documents]
    if len(ids) != len(set(ids)):
        errs.append("duplicate doc_id values")
    tot = sum(p["project_amount_usd"] for p in projects)
    if abs(tot - stats.get("total_project_amount_usd", tot)) > 1:
        errs.append("amount total mismatch")
    frag = collections.Counter(c for p in projects for c in p["countries"].split("|") if c.strip().lower() in LOCATION_FRAGMENTS)
    if frag:
        errs.append("location name fragments (a name split at a comma): " + ", ".join(f"{k!r} x{v}" for k, v in frag.most_common(5)))
    for p in projects:
        if p["coverage_start"] and p["coverage_end"] and p["coverage_start"] > p["coverage_end"]:
            p["match_method"] += "|flag_inverted_dates"
        if not p["sources"]:
            errs.append(f"{p['project_uid']} has no source")
            break
    return errs


def report(projects, countries, stats, errs, path: Path):
    def dec(p):
        y = p["first_fiscal_year"] or (p["coverage_start"][:4] if p["coverage_start"] else "")
        return f"{str(y)[:3]}0s" if y else "unknown"
    by_dec = collections.defaultdict(lambda: [0, 0.0])
    for p in projects:
        by_dec[dec(p)][0] += 1
        by_dec[dec(p)][1] += p["project_amount_usd"] or 0
    by_src = collections.Counter(p["sources"] for p in projects)
    basis = collections.Counter(p["amount_basis"] or "(no amount)" for p in projects)
    L = ["# USAID project master database — build report", f"Generated {dt.datetime.now():%Y-%m-%d %H:%M} UTC", "",
         "## Totals", "| metric | value |", "|---|---|"]
    for k, v in stats.items():
        L.append(f"| {k.replace('_', ' ')} | {v:,.0f} |" if isinstance(v, (int, float)) else f"| {k.replace('_', ' ')} | {v} |")
    L += ["", "## Projects and dollars by decade (first fiscal year, else first document year)",
          "| decade | projects | amount (USD, nominal) |", "|---|---:|---:|"]
    L += [f"| {k} | {v[0]:,} | {v[1]:,.0f} |" for k, v in sorted(by_dec.items())]
    L += ["", "## Top 25 countries by amount (single-country projects)", "| country | ISO3 | projects | amount USD | years |",
          "|---|---|---:|---:|---|"]
    L += [f"| {c['country']} | {c['iso3']} | {c['n_projects']:,} | {c['amount_usd_single_country_projects']:,.0f} | "
          f"{c['first_year']}–{c['last_year']} |" for c in countries[:25]]
    L += ["", "## Amount basis", "| basis | projects |", "|---|---:|"] + [f"| {k} | {v:,} |" for k, v in basis.most_common()]
    L += ["", "## Source combinations", "| sources | projects |", "|---|---:|"] + [f"| {k} | {v:,} |" for k, v in by_src.most_common(20)]
    L += ["", "## Caveats",
          "- `project_amount_usd` takes ONE source per project: ForeignAssistance.gov obligations → AidData/OECD CRS "
          "commitments → ForeignAssistance.gov disbursements. USAspending and IATI amounts are kept in their own columns "
          "for reference but never counted in totals, because they overlap ForeignAssistance.gov budget lines. "
          "All amounts are nominal USD.",
          "- ForeignAssistance.gov's historical summary rows (1949–1998 country totals such as 'USAID Grants', 'ESF', "
          "'Title II') are in `usaid_historical_country_totals`, not in the project list.",
          "- Beneficiary fields are **text-mined** from titles, descriptions and DEC abstracts (regular expressions). They are "
          "pointers for research, not official beneficiary statistics.",
          "- AidData/CRS records are used only up to the cutoff year (default 2000), after which ForeignAssistance.gov is the "
          "authoritative activity-level source; this avoids counting the same budget lines twice.",
          "- 1990s documents and post-1999 non-evaluation DEC documents have no surviving bulk metadata source; see README.",
          "", "## Validation", "PASSED" if not errs else "FAILED:\n" + "\n".join(f"- {e}" for e in errs)]
    path.write_text("\n".join(L) + "\n")


# --------------------------------------------------------------------------------------
# PDFs
# --------------------------------------------------------------------------------------
def stage_pdfs(s, documents, mode, limit, workers):
    if mode == "none":
        return
    todo = [d for d in documents if d["pdf_best_url"] and (mode == "all" or d["project_uids"])]
    todo = todo[:limit] if limit else todo
    log(f"pdfs: downloading {len(todo):,} PDFs ({mode})")

    def one(d):
        dest = DATA / "pdfs" / str(d["year"] or "undated") / (norm_alnum(d["doc_id"]) + ".pdf")
        if dest.exists():
            return True
        for url in (d["pdf_aiddata_url"], d["pdf_wayback_url"]):
            if url and download(url, dest, s, min_bytes=500, timeout=180):
                return True
            time.sleep(0.5)
        return False
    ok = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for n, r in enumerate(ex.map(one, todo), 1):
            ok += bool(r)
            if n % 500 == 0:
                log(f"pdfs: {n:,}/{len(todo):,} ({ok:,} ok)")
    log(f"pdfs: {ok:,}/{len(todo):,} downloaded to {DATA / 'pdfs'}")


# --------------------------------------------------------------------------------------
# Self-test
# --------------------------------------------------------------------------------------
def selftest_fa_csv() -> bool:
    """load_fa on a tiny ForeignAssistance.gov-format CSV: a 16-country summary row must be split out."""
    import tempfile
    hdr = ["Country Name", "Managing Agency Acronym", "Managing Agency Name", "Implementing Partner Name",
           "US Sector Name", "Activity ID", "Activity Name", "Activity Description", "Activity Project Number",
           "Activity Start Date", "Activity End Date", "Transaction Type Name", "Fiscal Year", "Current Dollar Amount"]
    rows = [["Kenya", "USAID", "U.S. Agency for International Development", "CARE", "Health", "10", "Malaria Control",
             "", "AID-615-A-10-00001", "2010-01-01", "2014-12-31", "Obligations", "2010", "1000000"]]
    for i, c in enumerate(["Peru", "Chile", "Egypt", "India", "Nepal", "Ghana", "Mali", "Chad", "Togo", "Benin",
                           "Niger", "Kenya", "Haiti", "Laos", "Iraq", "Iran"]):
        rows.append([c, "USAID", "U.S. Agency for International Development", "", "", "99", "USAID Grants", "", "",
                     "", "", "Obligations", str(1960 + i), "500"])
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "fa.csv"
        with open(f, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(hdr)
            w.writerows(rows)
        global DATA
        old, DATA = DATA, Path(td)
        try:
            acts, total, hist = load_fa(f)
        finally:
            DATA = old
    return (len(acts) == 1 and acts[0]["title"] == "Malaria Control" and len(hist) == 16
            and abs(sum(h["obligations_usd"] for h in hist) - 8000) < 1)


def selftest() -> int:
    log("selftest: synthetic data")
    D = dt.date
    acts = [
        activity("fa", "1", "Rural Water Supply", "Provides wells to 12,000 households and 3 million people.", "388-0018",
                 "Bangladesh", D(1978, 1, 1), D(1984, 12, 31), 1978, 1984, {"fa_obligations": 1e6, "fa_disbursements": 9e5}, "CARE", "Water"),
        activity("fa", "2", "Rural Water Supply Phase II", "", "3880018", "Bangladesh", D(1985, 1, 1), D(1988, 1, 1),
                 1985, 1988, {"fa_obligations": 5e5}, "CARE", "Water"),
        activity("fa", "3", "Health Systems Strengthening", "Support for health workers and mothers.", "AID-388-A-12-00001",
                 "Bangladesh", D(2012, 1, 1), D(2017, 1, 1), 2012, 2017, {"fa_obligations": 2e6}, "X", "Health"),
        activity("usas", "ASST_NON_AID388A1200001_7200", "HEALTH SYSTEMS", "", "AID388A1200001", "BANGLADESH",
                 D(2012, 1, 1), D(2018, 1, 1), 2012, 2018, {"usaspending_obligations": 2.5e6}, "X INC", ""),
        activity("fa", "5", "Agricultural Credit Program for Smallholders", "", "", "Peru", D(1980, 1, 1), D(1986, 1, 1),
                 1980, 1986, {"fa_obligations": 1}, "", "Ag"),
        activity("fa", "6", "Agricultural Credit Program for Smallholders", "", "", "Peru", D(1980, 1, 1), D(1986, 1, 1),
                 1981, 1986, {"fa_obligations": 1}, "", "Ag"),
        activity("fa", "7", "Unrelated Activity", "", "0", "Kenya", None, None, 2001, 2001, {"fa_obligations": 1}, "", ""),
        activity("aiddata31", "T1", "Fertilizer Distribution", "", "", "Kenya", None, None, 1982, 1983,
                 {"aiddata31_commitments": 7e5}, "", ""),
        activity("iati", "US-GOV-1-AID-388-A-12-00001", "HSS", "", "US-GOV-1-AID-388-A-12-00001", "Bangladesh",
                 D(2012, 1, 1), None, 2012, None, {"iati_commitments": 9e6}, "", ""),
    ]

    def mk(did, prj, con, yr, ctry, title, src="t", abstract=""):
        return {"doc_id": did, "doc_key": norm_alnum(did), "title": title, "title_en": "", "abstract": abstract,
                "pub_date": str(yr), "year": yr, "doc_type": "Project Paper", "country": ctry,
                "project_keys": sorted({k for p in split_multi(prj) for k in [legacy_project_key(p)] if k}),
                "award_keys": sorted({k for c in split_multi(con) for k in [award_key(c)] if k}),
                "contract_raw": con, "project_raw": prj, "institution": "", "language": "English",
                "pdf_file": norm_alnum(did) + ".pdf", "source": src, "aiddata_pdf": ""}
    g = [mk("PN-AAA-001", "3880018", "AID/ASIA-C-1234", 1979, "Bangladesh", "Rural water design"),
         mk("PN-AAA-002", "3880018", "", 1983, "Bangladesh", "Rural water evaluation", abstract="Reached 400 villages; women and children."),
         mk("PN-AAA-003", "5270155|5270156", "", 1982, "Peru", "Regional review"),
         mk("PN-AAA-004", "5270999", "", 1984, "Peru", "Agricultural credit program for smallholders evaluation"),
         mk("PA00XYZ1", "", "AID-388-A-12-00001", 2016, "Bangladesh", "HSS midterm evaluation")]
    a = [mk("PNAAA002", "", "", 1983, "Bangladesh", "Rural water evaluation", "aiddata")]
    docs = merge_docs(g, a)
    wayback = {"PNAAA001": ("PNAAA001.pdf", "20200101000000")}
    acts.append(activity("usas", "CONT_AWD_AIDOAAM0700002", "E-TRAVEL HELP DESK", "", "AIDOAAM0700002", "UNITED STATES",
                         D(2008, 1, 1), D(2010, 1, 1), 2008, 2010, {"usaspending_obligations": 2e6}, "MIL CORP", ""))
    projects, documents, countries, stats, hubs = build(acts, docs, wayback, {"selftest": True})
    errs = validate(projects, documents, acts, stats)
    by = {}
    for p in projects:
        for x in p["source_record_ids"].split("|"):
            if x:
                by[x] = p
    hss = by["fa:3"]
    fa_hist_ok = selftest_fa_csv()
    checks = {
        "doc dedupe across sources (5 docs)": len(documents) == 5,
        "PN-AAA-002 has 2 sources": next(d for d in documents if d["doc_id"] == "PN-AAA-002")["sources"].count("|") == 1,
        "FA 1+2 merged on 388-0018": by["fa:1"]["project_uid"] == by["fa:2"]["project_uid"],
        "FA 1 linked to DEC docs": by["fa:1"]["n_dec_documents"] == 2,
        "contract folded into 388-0018": "AIDASIAC1234" in by["fa:1"]["award_and_activity_numbers"],
        "FA + USAspending + IATI merged on award": hss["project_uid"] == by["usas:ASST_NON_AID388A1200001_7200"]["project_uid"]
                                                  == by["iati:US-GOV-1-AID-388-A-12-00001"]["project_uid"],
        "amount uses FA obligations, not a sum": hss["project_amount_usd"] == 2e6 and hss["amount_basis"].startswith("ForeignAssistance"),
        "other source amounts kept": hss["usaspending_obligations_usd"] == 2.5e6 and hss["iati_commitments_usd"] == 9e6,
        "award links 2016 evaluation": hss["n_dec_documents"] == 1,
        "FA 5+6 deduped by name/country/start": by["fa:5"]["project_uid"] == by["fa:6"]["project_uid"],
        "multi-project doc does not merge 527-0155/0156": len([p for p in projects if p["legacy_project_numbers"] in ("527-0155", "527-0156")]) == 2,
        "fuzzy title links 527-0999 to FA 5": "527-0999" in by["fa:5"]["legacy_project_numbers"],
        "junk project number ignored": by["fa:7"]["legacy_project_numbers"] == "" and by["fa:7"]["award_and_activity_numbers"] == "0",
        "AidData-only record uses CRS commitments": by["aiddata31:T1"]["amount_basis"].startswith("AidData"),
        "country standardized to ISO3": by["fa:1"]["country_iso3"] == "BGD" and hss["n_countries"] == 1,
        "coverage spans FY1978..1988": by["fa:1"]["coverage_start"] == "1977-10-01" and by["fa:1"]["coverage_end"].startswith("1988"),
        "beneficiary counts extracted": "12,000 households" in by["fa:1"]["beneficiary_counts_extracted"]
                                        and "3 million people" in by["fa:1"]["beneficiary_counts_extracted"],
        "beneficiary groups extracted": {"households", "women", "children"} <= set(by["fa:1"]["beneficiary_groups_extracted"].split("|")),
        "USAspending-only amount is reference only (not in totals)":
            by["usas:CONT_AWD_AIDOAAM0700002"]["project_amount_usd"] == 0
            and by["usas:CONT_AWD_AIDOAAM0700002"]["usaspending_obligations_usd"] == 2e6
            and by["usas:CONT_AWD_AIDOAAM0700002"]["amount_basis"].startswith("reference only"),
        "FA historical summary rows split out": fa_hist_ok,
        "wayback PDF located": next(d for d in documents if d["doc_id"] == "PN-AAA-001")["pdf_wayback_url"].startswith("https://web.archive.org/web/20200101000000id_/"),
        "country summary built": any(c["iso3"] == "BGD" for c in countries),
        "validation passes": not errs,
        # names with commas stay whole and map to the right country; true lists are split (split_countries)
        **{f"location {raw!r} -> {want}": [country_std(c) for c in split_countries(raw)] == want for raw, want in [
            ("Korea, Democratic Republic of", [("North Korea", "PRK")]),
            ("Korea, Republic of", [("South Korea", "KOR")]),
            ("Macedonia, FYR", [("North Macedonia", "MKD")]),
            ("Palestine, State of", [("Palestine", "PSE")]),
            ("Micronesia, Fed. Sts.", [("Micronesia, Fed. Sts.", "FSM")]),
            ("Congo, Democratic Republic of the", [("DR Congo", "COD")]),
            ("Congo, Republic of", [("Congo Republic", "COG")]),
            ("Central African Republic", [("Central African Republic", "CAF")]),
            ("Kenya, Uganda", [("Kenya", "KEN"), ("Uganda", "UGA")]),
            ("Kenya|Korea, Democratic Republic of", [("Kenya", "KEN"), ("North Korea", "PRK")]),
            ("Africa, Regional", [("Africa, Regional", "")]),
        ]},
        "partner and sector names keep their commas": split_names("Chemonics International, Inc.|Policies, Regulations, and Systems")
                                                      == ["Chemonics International, Inc.", "Policies, Regulations, and Systems"],
        "validation fails on a location fragment": any("fragments" in e for e in validate(
            [dict(projects[0], countries="Republic of|South Korea")] + projects[1:], documents, acts, stats)),
    }
    for k, v in checks.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    if errs:
        print("  errors:", errs)
    bad = [k for k, v in checks.items() if not v]
    log("selftest: " + ("ALL PASSED" if not bad else f"{len(bad)} FAILED"))
    return 1 if bad else 0


# --------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--fa-file", help="local us_foreign_aid_complete.csv or zip")
    for s in ("fa", "aiddata31", "usaspending", "iati", "aiddata-dec", "wayback"):
        ap.add_argument(f"--skip-{s}", action="store_true")
    ap.add_argument("--aiddata31-until", type=int, default=2000,
                    help="use AidData/CRS records up to this year (later years come from ForeignAssistance.gov)")
    ap.add_argument("--usaspending-from", type=int, default=2008)
    ap.add_argument("--no-fuzzy", action="store_true")
    ap.add_argument("--all-agencies", action="store_true")
    ap.add_argument("--download-pdfs", choices=["none", "linked", "all"], default="none")
    ap.add_argument("--max-pdfs", type=int, default=0)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    if args.selftest:
        sys.exit(selftest())

    t0 = time.time()
    if selftest():
        raise SystemExit("selftest failed; not running the build")
    s = session()
    RAW.mkdir(parents=True, exist_ok=True)
    meta, acts, failed, hist = {}, [], [], []

    dec_docs = load_dec_github(stage_dec_github(s))
    log(f"dec_github: {len(dec_docs):,} documents")

    if not args.skip_fa:
        p, label = stage_fa(s, args.fa_file)
        meta["fa_source"] = label
        if p:
            a, rows, hist = load_fa(p, args.all_agencies)
            acts += a
            meta["fa_transaction_rows"] = rows
        else:
            failed.append("ForeignAssistance.gov")
    if not args.skip_aiddata31:
        p = stage_aiddata31(s)
        if p:
            acts += load_aiddata31(p, args.aiddata31_until)
        else:
            failed.append("AidData 3.1")
    if not args.skip_usaspending:
        d = stage_usaspending(s, args.usaspending_from)
        if d:
            acts += load_usaspending(d)
            miss = (d / "MISSING.txt").read_text().strip() if (d / "MISSING.txt").exists() else ""
            if miss:
                failed.append(f"USAspending partial (missing {len(miss.splitlines())} files)")
        else:
            failed.append("USAspending")
    if not args.skip_iati:
        p = stage_iati(s)
        if p:
            try:
                acts += load_iati(p)
            except SystemExit as e:
                log(f"iati: WARNING unusable ({e})")
                failed.append("IATI")
        else:
            failed.append("IATI")
    aid_docs = load_aiddata_dec(stage_aiddata_dec(s, args.workers, args.skip_aiddata_dec))
    log(f"aiddata_dec: {len(aid_docs):,} documents")
    wayback = stage_wayback(s, args.skip_wayback)

    docs = merge_docs(dec_docs, aid_docs)
    log(f"build: {len(acts):,} source records, {len(docs):,} unique DEC documents")
    meta["sources_unavailable_this_run"] = ", ".join(failed) or "none"
    projects, documents, countries, stats, hubs = build(acts, docs, wayback, meta, fuzzy=not args.no_fuzzy)
    errs = validate(projects, documents, acts, stats)

    OUT.mkdir(parents=True, exist_ok=True)
    projects.sort(key=lambda p: (p["coverage_start"] or "9999", p["project_title"]))
    write_csv(OUT / "usaid_projects.csv", projects)
    write_csv(OUT / "usaid_documents.csv", documents)
    # Historical country totals (ForeignAssistance.gov summary rows) + per-country sums
    for h in hist:
        h["country"], h["iso3"] = (lambda t: (t[0] or h["country"], t[1]))(country_std(h["country"] or ""))
    write_csv(OUT / "usaid_historical_country_totals.csv",
              [{"country": h["country"], "iso3": h["iso3"], "fiscal_year": h["fiscal_year"], "program": h["program"],
                "obligations_usd": round(h["obligations_usd"] or 0, 2),
                "disbursements_usd": round(h["disbursements_usd"] or 0, 2)} for h in hist]
              or [{"country": "", "iso3": "", "fiscal_year": "", "program": "", "obligations_usd": "", "disbursements_usd": ""}])
    htot = collections.defaultdict(float)
    for h in hist:
        htot[(h["country"], h["iso3"])] += h["obligations_usd"] or 0
    for c in countries:
        c["historical_summary_obligations_usd"] = round(htot.pop((c["country"], c["iso3"]), 0.0), 2)
    for (n, i), v in htot.items():
        countries.append({"country": n, "iso3": i, "n_projects": 0, "amount_usd_single_country_projects": 0.0,
                          "n_multi_country_projects": 0, "n_dec_documents": 0, "first_year": "", "last_year": "",
                          "historical_summary_obligations_usd": round(v, 2)})
    stats["historical_summary_rows"] = len(hist)
    write_csv(OUT / "usaid_by_country.csv", countries)
    write_csv(OUT / "hub_identifiers_not_merged.csv", [{"identifier": h} for h in sorted(hubs)] or [{"identifier": ""}])
    try:
        con = duck()
        con.execute(f"ATTACH '{OUT / 'usaid.duckdb'}' AS db")
        for t in ("usaid_projects", "usaid_documents", "usaid_by_country", "usaid_historical_country_totals"):
            con.execute(f"CREATE OR REPLACE TABLE db.{t} AS SELECT * FROM read_csv('{OUT / (t + '.csv')}', header=true, sample_size=-1)")
            con.execute(f"COPY db.{t} TO '{OUT / (t + '.parquet')}' (FORMAT parquet, COMPRESSION zstd)")
        # Slim tables the public search site loads into the browser (full rows are fetched on demand)
        con.execute(f"""COPY (SELECT project_uid, project_title, countries, country_iso3, first_fiscal_year,
              last_fiscal_year, coverage_start, coverage_end, project_amount_usd, amount_basis, sources,
              n_dec_documents, n_pdfs_located, beneficiary_groups_extracted,
              left(implementing_partners, 300) AS implementing_partners, left(sectors, 200) AS sectors,
              legacy_project_numbers, left(award_and_activity_numbers, 300) AS award_and_activity_numbers,
              left(description, 400) AS description
            FROM db.usaid_projects) TO '{OUT / 'usaid_projects_search.parquet'}'
            (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 100000)""")
        con.execute(f"""COPY (SELECT doc_id, title, year, doc_type, country, country_iso3, project_uids,
              institution, legacy_project_numbers, contract_grant_numbers, pdf_best_url
            FROM db.usaid_documents) TO '{OUT / 'usaid_documents_search.parquet'}'
            (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 100000)""")
        con.close()
    except Exception as e:  # noqa: BLE001
        log(f"duckdb/parquet export skipped: {e}")
    report(projects, countries, stats, errs, OUT / "REPORT.md")
    (OUT / "stats.json").write_text(json.dumps(stats, indent=2, default=str))
    stage_pdfs(s, documents, args.download_pdfs, args.max_pdfs, args.workers)

    log(f"done in {(time.time() - t0) / 60:.1f} min -> {OUT}")
    for k, v in stats.items():
        log(f"  {k}: {v:,}" if isinstance(v, (int, float)) else f"  {k}: {v}")
    if errs:
        log("VALIDATION FAILED: " + "; ".join(errs[:5]))
        sys.exit(2)
    log("validation passed")


if __name__ == "__main__":
    main()
