#!/usr/bin/env python3
"""
USAID project master list: merge ForeignAssistance.gov activity data with the
rebuilt DEC (Development Experience Clearinghouse) metadata, deduplicate, and
locate the PDFs.

One command:  ./run.sh            (creates a venv, installs deps, runs all stages)
Self-test:    ./run.sh --selftest (offline, synthetic data, checks matching logic)

Stages (each cached under data/; re-runs skip finished downloads):
  1. dec_github   DEC metadata 1947-1989 (~70k docs) from github.com/USAID/USAID-DEC
  2. fa           ForeignAssistance.gov complete dataset (3.7M rows, ~3.2 GB CSV)
  3. aiddata      AidData DEC evaluation archive 2000-2023 (~4.5k docs + PDFs)
  4. wayback      Wayback Machine index of every archived pdf.usaid.gov/pdf_docs/ file
  5. build        normalize, match, dedupe -> output/
  6. validate     integrity checks; non-zero exit on failure
  7. pdfs         optional: --download-pdfs linked|all
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import glob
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

csv.field_size_limit(2**31 - 1)

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
RAW = DATA / "raw"
OUT = ROOT / "output"
UA = "usaid-project-merge/1.0 (research; contact: local user)"

# --------------------------------------------------------------------------------------
# Sources
# --------------------------------------------------------------------------------------
DEC_GITHUB_ZIP = "https://codeload.github.com/USAID/USAID-DEC/zip/refs/heads/master"

FA_SOURCES = [
    # (label, url, kind)
    ("ForeignAssistance.gov official S3",
     "https://s3.amazonaws.com/files.explorer.devtechlab.com/us_foreign_aid_complete.csv", "csv"),
    ("Heiss mirror, 2025-02-03 snapshot (Dropbox zip)",
     "https://www.dropbox.com/scl/fi/btzeaaq84wdpahb7c033g/data-raw_2025-02-03.zip"
     "?rlkey=atqpr633ayy4ya9p428vi6lon&dl=1", "zip"),
    ("Heiss Datasette mirror, USAID rows only (streamed CSV)",
     "https://foreignassistance-data.andrewheiss.com/2025-02-03_foreign-assistance/"
     "~2E~2Fus_foreign_aid_complete.csv?Managing+Agency+Acronym=USAID&_stream=on&_size=max",
     "csv"),
]

AIDDATA_ZIP = ("https://docs.aiddata.org/ad4/datasets/"
               "AidData_2000-2024_Archive_of_USAID_DEC_Evaluation_Reports_Dataset_Version_1_0.zip")
AIDDATA_SITE = "https://usaid-archive.aiddata.org"
AIDDATA_PDF = "https://docs.aiddata.org/ad4/pdfs/usaid-archive/{id}.pdf"

PDF_OFFICIAL = "https://pdf.usaid.gov/pdf_docs/{file}"
PDF_WAYBACK = "https://web.archive.org/web/{ts}id_/https://pdf.usaid.gov/pdf_docs/{file}"
CDX = "https://web.archive.org/cdx/search/cdx"


def log(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


# --------------------------------------------------------------------------------------
# HTTP helpers
# --------------------------------------------------------------------------------------
def session():
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
    s = requests.Session()
    s.headers["User-Agent"] = UA
    r = Retry(total=5, backoff_factor=2, status_forcelist=(429, 500, 502, 503, 504))
    s.mount("https://", HTTPAdapter(max_retries=r, pool_maxsize=16))
    s.mount("http://", HTTPAdapter(max_retries=r, pool_maxsize=16))
    return s


def download(url: str, dest: Path, s=None, min_bytes: int = 1, timeout=60) -> bool:
    """Resumable-ish download to dest (writes .part then renames). Returns success."""
    s = s or session()
    if dest.exists() and dest.stat().st_size >= min_bytes:
        return True
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    try:
        with s.get(url, stream=True, timeout=timeout, allow_redirects=True) as r:
            if r.status_code != 200:
                log(f"  HTTP {r.status_code} for {url[:100]}")
                return False
            total = int(r.headers.get("content-length") or 0)
            got, last = 0, time.time()
            with open(part, "wb") as fh:
                for chunk in r.iter_content(1 << 20):
                    fh.write(chunk)
                    got += len(chunk)
                    if time.time() - last > 15:
                        pct = f" ({got * 100 // total}%)" if total else ""
                        log(f"  ... {got / 1e6:,.0f} MB{pct}")
                        last = time.time()
        if part.stat().st_size < min_bytes:
            log(f"  too small ({part.stat().st_size} bytes): {url[:100]}")
            part.unlink(missing_ok=True)
            return False
        part.rename(dest)
        return True
    except Exception as e:  # noqa: BLE001
        log(f"  failed: {type(e).__name__}: {e}"[:200])
        return False


# --------------------------------------------------------------------------------------
# Normalization
# --------------------------------------------------------------------------------------
JUNK = {"", "0", "NA", "NONE", "NULL", "UNKNOWN", "TBD", "NOTAPPLICABLE", "VARIOUS",
        "MULTIPLE", "OTHER", "NOTAVAILABLE", "N", "X"}
LEGACY_PRJ = re.compile(r"^\s*(\d{3})[-\s]?([0-9A-Z]{4})\s*$", re.I)


def norm_alnum(s: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", (s or "").upper())


def split_multi(s: str):
    return [p.strip() for p in re.split(r"[|;,\n]", s or "") if p.strip()]


def legacy_project_key(s: str):
    """USAID legacy 7-character project number, e.g. 388-0018, 5190063, 519L010."""
    m = LEGACY_PRJ.match(s or "")
    if not m:
        return None
    code = (m.group(1) + m.group(2)).upper()
    if code[3:] == "0000" or "XXXX" in code:
        return None
    return "PRJ:" + code


def award_key(s: str):
    n = norm_alnum(s)
    if n in JUNK or len(n) < 6 or not re.search(r"\d", n) or not re.search(r"[A-Z]", n):
        return None
    if re.fullmatch(r"0+", re.sub(r"[A-Z]", "", n)):
        return None
    return "AWD:" + n


def keys_from_identifier(s: str):
    out = []
    for p in split_multi(s):
        k = legacy_project_key(p) or award_key(p)
        if k:
            out.append(k)
    return out


def norm_title(s: str) -> str:
    s = (s or "").lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def year_of(s: str):
    m = re.search(r"(19[4-9]\d|20[0-3]\d)", s or "")
    return int(m.group(1)) if m else None


def fmt_prj(k: str) -> str:
    c = k.split(":", 1)[1]
    return f"{c[:3]}-{c[3:]}" if len(c) == 7 else c


# --------------------------------------------------------------------------------------
# Stage 1: DEC metadata from GitHub (1947-1989)
# --------------------------------------------------------------------------------------
def stage_dec_github(s) -> Path:
    d = RAW / "dec_github"
    if (d / "metadata").exists() and len(list((d / "metadata").glob("*.csv"))) >= 40:
        log("dec_github: cached")
        return d
    z = RAW / "dec_github.zip"
    log("dec_github: downloading github.com/USAID/USAID-DEC (~70 MB zipped)")
    if not download(DEC_GITHUB_ZIP, z, s, min_bytes=10_000_000, timeout=120):
        log("dec_github: zip download failed, trying git clone")
        repo = d / "repo"
        shutil.rmtree(repo, ignore_errors=True)
        rc = os.system(f"git clone -q --depth 1 https://github.com/USAID/USAID-DEC.git '{repo}'")
        if rc != 0:
            raise SystemExit("dec_github: download failed")
        (d / "metadata").mkdir(parents=True, exist_ok=True)
        for f in (repo / "metadata").glob("*.csv"):
            shutil.copy(f, d / "metadata" / f.name)
        shutil.rmtree(repo, ignore_errors=True)
        log(f"dec_github: {len(list((d / 'metadata').glob('*.csv')))} yearly files")
        return d
    with zipfile.ZipFile(z) as zf:
        for n in zf.namelist():
            if "/metadata/" in n and n.endswith(".csv"):
                tgt = d / "metadata" / Path(n).name
                tgt.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(n) as src, open(tgt, "wb") as dst:
                    shutil.copyfileobj(src, dst)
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
                    "doc_id": did,
                    "doc_key": norm_alnum(did),
                    "title": (r.get("Document Title") or "").strip()
                             or (r.get("Document Title Translated") or "").strip(),
                    "title_en": (r.get("Document Title Translated") or "").strip(),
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
# Stage 2: ForeignAssistance.gov
# --------------------------------------------------------------------------------------
def stage_fa(s, fa_file: str | None) -> tuple[Path, str]:
    d = RAW / "fa"
    d.mkdir(parents=True, exist_ok=True)
    if fa_file:
        p = Path(fa_file).expanduser()
        if p.suffix == ".zip":
            return extract_fa_zip(p, d), f"local file {p}"
        return p, f"local file {p}"
    done = d / "SOURCE.txt"
    final = d / "us_foreign_aid_complete.csv"
    if final.exists() and done.exists():
        log("fa: cached")
        return final, done.read_text().strip()
    for label, url, kind in FA_SOURCES:
        log(f"fa: trying {label}")
        tmp = d / ("download.zip" if kind == "zip" else "download.csv")
        tmp.unlink(missing_ok=True)
        if not download(url, tmp, s, min_bytes=5_000_000, timeout=120):
            continue
        try:
            if kind == "zip":
                p = extract_fa_zip(tmp, d)
                if p != final:
                    p.rename(final)
                tmp.unlink(missing_ok=True)
            else:
                with open(tmp, encoding="utf-8", errors="replace") as fh:
                    head = fh.readline()
                if "Activity" not in head:
                    log("  not a FA CSV, skipping")
                    continue
                tmp.rename(final)
        except Exception as e:  # noqa: BLE001
            log(f"  unusable: {e}")
            continue
        done.write_text(f"{label} | {url}\n")
        log(f"fa: got {final.stat().st_size / 1e9:.2f} GB from {label}")
        return final, label
    raise SystemExit(
        "fa: every ForeignAssistance.gov source failed. Download us_foreign_aid_complete.csv "
        "(or the zip) manually and re-run with --fa-file /path/to/file")


def extract_fa_zip(z: Path, d: Path) -> Path:
    with zipfile.ZipFile(z) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith("us_foreign_aid_complete.csv")]
        if not names:
            raise ValueError(f"no us_foreign_aid_complete.csv in {z}")
        tgt = d / "us_foreign_aid_complete.csv"
        log(f"fa: extracting {names[0]}")
        with zf.open(names[0]) as src, open(tgt, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 22)
    return tgt


def load_fa(path: Path, all_agencies: bool = False):
    """Aggregate transaction rows to one row per Activity ID with DuckDB."""
    import duckdb
    con = duckdb.connect()
    con.execute("SET preserve_insertion_order=false")
    cols = [r[0] for r in con.execute(
        f"DESCRIBE SELECT * FROM read_csv('{path}', all_varchar=true, header=true, "
        f"sample_size=20000, ignore_errors=true)").fetchall()]
    low = {c.lower(): c for c in cols}

    def col(*cands, required=True):
        for c in cands:
            if c.lower() in low:
                return '"' + low[c.lower()] + '"'
        for c in cands:  # substring match
            for lc, orig in low.items():
                if c.lower() in lc:
                    return '"' + orig + '"'
        if required:
            raise SystemExit(f"fa: column not found among {cands}; columns are {cols}")
        return "NULL"

    c = dict(
        aid=col("Activity ID"), name=col("Activity Name"),
        desc=col("Activity Description", required=False),
        pnum=col("Activity Project Number"), start=col("Activity Start Date"),
        end=col("Activity End Date"), fy=col("Fiscal Year"),
        amt=col("Current Dollar Amount", "Current Amount"),
        ttype=col("Transaction Type Name"), country=col("Country Name"),
        agency_acr=col("Managing Agency Acronym"), agency=col("Managing Agency Name"),
        partner=col("Implementing Partner Name", required=False),
        sector=col("US Sector Name", "USG Sector Name", required=False),
        bureau=col("Managing Sub-agency or Bureau Name", required=False),
    )
    where = "TRUE" if all_agencies else (
        f"(upper({c['agency_acr']})='USAID' OR {c['agency']} ILIKE '%Agency for International Development%')")

    def d(x):
        return (f"coalesce(try_cast({x} AS DATE), try_strptime({x}, '%m/%d/%Y')::DATE, "
                f"try_strptime({x}, '%Y-%m-%d %H:%M:%S')::DATE, try_strptime({x}, '%m/%d/%Y %H:%M:%S')::DATE)")

    amt = f"try_cast(replace(replace({c['amt']}, ',', ''), '$', '') AS DOUBLE)"
    fyn = f"try_cast(substr({c['fy']}, 1, 4) AS INTEGER)"
    q = f"""
    SELECT {c['aid']} AS activity_id,
      any_value({c['name']}) FILTER (WHERE {c['name']} IS NOT NULL AND {c['name']} <> '') AS name,
      any_value({c['desc']}) FILTER (WHERE {c['desc']} IS NOT NULL AND {c['desc']} <> '') AS descr,
      string_agg(DISTINCT {c['pnum']}, '|') AS project_numbers,
      string_agg(DISTINCT {c['country']}, '|') AS countries,
      string_agg(DISTINCT {c['partner']}, '|') AS partners,
      string_agg(DISTINCT {c['sector']}, '|') AS sectors,
      string_agg(DISTINCT {c['bureau']}, '|') AS bureaus,
      string_agg(DISTINCT {c['agency_acr']}, '|') AS agencies,
      min({d(c['start'])}) AS start_date, max({d(c['end'])}) AS end_date,
      min({fyn}) AS fy_first, max({fyn}) AS fy_last,
      sum({amt}) FILTER (WHERE {c['ttype']} ILIKE '%obligation%') AS obligations,
      sum({amt}) FILTER (WHERE {c['ttype']} ILIKE '%disburse%') AS disbursements,
      count(*) AS n_rows
    FROM read_csv('{path}', all_varchar=true, header=true, ignore_errors=true, parallel=true)
    WHERE {where} AND {c['aid']} IS NOT NULL
    GROUP BY 1
    """
    log("fa: aggregating transactions to activities (DuckDB)")
    rows = con.execute(q).fetchall()
    names = ["activity_id", "name", "descr", "project_numbers", "countries", "partners",
             "sectors", "bureaus", "agencies", "start_date", "end_date", "fy_first",
             "fy_last", "obligations", "disbursements", "n_rows"]
    acts = [dict(zip(names, r)) for r in rows]
    total = con.execute(f"SELECT count(*) FROM read_csv('{path}', all_varchar=true, header=true, "
                        f"ignore_errors=true) WHERE {where}").fetchone()[0]
    log(f"fa: {total:,} USAID transaction rows -> {len(acts):,} activities")
    return acts, total


# --------------------------------------------------------------------------------------
# Stage 3: AidData DEC evaluation archive
# --------------------------------------------------------------------------------------
class Lines(HTMLParser):
    """Flatten HTML to text lines and collect hrefs/meta."""

    def __init__(self):
        super().__init__()
        self.lines, self.cur, self.hrefs, self.meta, self.skip = [], [], [], {}, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        if tag == "a" and a.get("href"):
            self.hrefs.append(a["href"])
        if tag == "meta" and (a.get("property") or a.get("name")):
            self.meta[a.get("property") or a.get("name")] = a.get("content", "")
        if tag in ("p", "div", "li", "dt", "dd", "tr", "td", "th", "br", "h1", "h2", "h3",
                   "h4", "span", "section", "header"):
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


def parse_html(text: str) -> Lines:
    p = Lines()
    p.feed(text)
    p.flush()
    return p


AID_LABELS = ["Authors", "Year", "Location", "Language", "Institution", "Sector", "Keywords",
              "Contract", "File size", "Program title", "Project", "Project number"]


def parse_aiddata_record(doc_id: str, text: str) -> dict:
    p = parse_html(text)
    rec = {"doc_id": doc_id}
    title = p.meta.get("og:title", "")
    rec["title"] = re.sub(r"\s*\|\s*USAID Development Experience Clearinghouse\s*$", "", title)
    lines = p.lines
    for i, ln in enumerate(lines):
        for lab in AID_LABELS:
            if ln == lab or ln == lab + ":":
                if i + 1 < len(lines) and lab.lower() not in rec:
                    rec[lab.lower()] = lines[i + 1]
            elif ln.startswith(lab + ":") and lab.lower() not in rec:
                rec[lab.lower()] = ln.split(":", 1)[1].strip()
    return rec


def stage_aiddata(s, workers: int, skip: bool):
    d = RAW / "aiddata"
    d.mkdir(parents=True, exist_ok=True)
    out = d / "aiddata_records.json"
    if out.exists():
        log("aiddata: cached")
        return json.loads(out.read_text())
    if skip:
        return []
    recs: dict[str, dict] = {}

    # 3a. Bulk zip (metadata table and/or PDFs)
    z = d / "aiddata_dec_archive.zip"
    log("aiddata: downloading archive zip (may be several GB)")
    if download(AIDDATA_ZIP, z, s, min_bytes=100_000, timeout=300):
        try:
            recs.update(read_aiddata_zip(z, d))
        except Exception as e:  # noqa: BLE001
            log(f"aiddata: zip unreadable ({e})")

    # 3b. Website: listing pages -> record pages (fills contract numbers / gaps)
    pages = d / "pages"
    pages.mkdir(exist_ok=True)
    ids: list[str] = []
    page, empty = 1, 0
    log("aiddata: walking the archive listing")
    while page < 2000 and empty < 2:
        f = pages / f"list_{page:04d}.html"
        url = f"{AIDDATA_SITE}/?q=&scope=all&sort=year-desc&page={page}"
        if not f.exists():
            try:
                r = s.get(url, timeout=60)
                if r.status_code != 200:
                    break
                f.write_text(r.text)
                time.sleep(0.2)
            except Exception as e:  # noqa: BLE001
                log(f"aiddata: listing failed at page {page}: {e}")
                break
        found = re.findall(r"/evaluations/([A-Za-z0-9]+)", f.read_text())
        new = [x for x in dict.fromkeys(found) if x not in ids]
        empty = empty + 1 if not new else 0
        ids += new
        page += 1
    log(f"aiddata: {len(ids):,} record IDs in listing")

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
            if n % 500 == 0:
                log(f"aiddata: {n:,}/{len(ids):,} record pages")
    result = list(recs.values())
    if result:
        out.write_text(json.dumps(result))
    log(f"aiddata: {len(result):,} records")
    return result


def read_aiddata_zip(z: Path, d: Path) -> dict:
    recs = {}
    pdf_dir = DATA / "pdfs" / "aiddata"
    with zipfile.ZipFile(z) as zf:
        names = zf.namelist()
        log(f"aiddata: zip has {len(names):,} entries")
        for n in names:
            low = n.lower()
            if low.endswith(".pdf"):
                tgt = pdf_dir / Path(n).name
                if not tgt.exists():
                    tgt.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(n) as src, open(tgt, "wb") as dst:
                        shutil.copyfileobj(src, dst)
            elif low.endswith((".csv", ".tsv")):
                with zf.open(n) as fh:
                    txt = io.TextIOWrapper(fh, encoding="utf-8-sig", errors="replace")
                    delim = "\t" if low.endswith(".tsv") else ","
                    for r in csv.DictReader(txt, delimiter=delim):
                        rec = map_generic(r)
                        if rec:
                            recs[rec["doc_id"]] = {**recs.get(rec["doc_id"], {}), **rec}
            elif low.endswith((".json", ".jsonl")):
                with zf.open(n) as fh:
                    raw = fh.read().decode("utf-8", "replace")
                try:
                    data = json.loads(raw)
                    items = data if isinstance(data, list) else data.get("records") or data.get("data") or []
                except json.JSONDecodeError:
                    items = [json.loads(x) for x in raw.splitlines() if x.strip().startswith("{")]
                for r in items:
                    if isinstance(r, dict):
                        rec = map_generic(r)
                        if rec:
                            recs[rec["doc_id"]] = {**recs.get(rec["doc_id"], {}), **rec}
            elif low.endswith(".xlsx"):
                try:
                    import openpyxl
                    tmp = d / Path(n).name
                    with zf.open(n) as src, open(tmp, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    wb = openpyxl.load_workbook(tmp, read_only=True)
                    for ws in wb.worksheets:
                        it = ws.iter_rows(values_only=True)
                        hdr = [str(h or "") for h in next(it, [])]
                        for row in it:
                            rec = map_generic(dict(zip(hdr, ["" if v is None else str(v) for v in row])))
                            if rec:
                                recs[rec["doc_id"]] = {**recs.get(rec["doc_id"], {}), **rec}
                except Exception as e:  # noqa: BLE001
                    log(f"aiddata: xlsx {n} unreadable: {e}")
    if recs:
        log(f"aiddata: {len(recs):,} metadata rows from zip")
    return recs


DOCID_RE = re.compile(r"^(P[A-Z][A-Z0-9]{6}|P[A-Z]-[A-Z]{3}-\d{3})$")


def map_generic(r: dict) -> dict | None:
    """Map an arbitrary metadata row to our fields by fuzzy column names."""
    low = {str(k).strip().lower(): ("" if v is None else str(v).strip()) for k, v in r.items()}

    def pick(*names):
        for n in names:
            for k, v in low.items():
                if v and (k == n or n in k):
                    return v
        return ""

    did = pick("document id", "doc_id", "docid", "dec id", "dec_id", "id")
    if not DOCID_RE.match(norm_alnum(did) if "-" not in did else did.upper()):
        # try any value that looks like a DEC id
        did = next((v for v in low.values() if DOCID_RE.match(v.upper())), "")
    if not did:
        return None
    return {
        "doc_id": did.upper(), "title": pick("document title", "title"),
        "year": pick("year", "publication date", "date"),
        "location": pick("location", "geography", "country"),
        "contract": pick("contract", "grant", "award"),
        "project": pick("project number", "project"),
        "authors": pick("author"), "institution": pick("institution", "organization"),
        "sector": pick("sector", "subject"), "language": pick("language"),
        "doc_type": pick("bibtype", "document type", "type"),
    }


def load_aiddata(recs):
    docs = []
    for r in recs:
        did = r.get("doc_id", "").upper()
        if not did:
            continue
        docs.append({
            "doc_id": did, "doc_key": norm_alnum(did), "title": r.get("title", ""), "title_en": "",
            "pub_date": str(r.get("year", "")), "year": year_of(str(r.get("year", ""))),
            "doc_type": r.get("doc_type") or "Evaluation",
            "country": r.get("location", ""),
            "project_keys": sorted({k for p in split_multi(r.get("project", ""))
                                    for k in [legacy_project_key(p)] if k}),
            "award_keys": sorted({k for c in split_multi(r.get("contract", ""))
                                  for k in [award_key(c)] if k}),
            "contract_raw": r.get("contract", ""), "project_raw": r.get("project", ""),
            "institution": r.get("institution", ""), "language": r.get("language", ""),
            "pdf_file": norm_alnum(did) + ".pdf",
            "source": "AidData DEC evaluation archive (2026)",
            "aiddata_pdf": AIDDATA_PDF.format(id=did),
        })
    return docs


# --------------------------------------------------------------------------------------
# Stage 4: Wayback index of pdf.usaid.gov
# --------------------------------------------------------------------------------------
def stage_wayback(s, skip: bool) -> dict:
    f = RAW / "wayback_pdf_index.tsv"
    if f.exists() and (RAW / "wayback_pdf_index.done").exists():
        log("wayback: cached")
    elif skip:
        return {}
    else:
        log("wayback: listing every archived pdf.usaid.gov/pdf_docs/ file (CDX API)")
        resume = (RAW / "wayback_resume.txt").read_text().strip() if (RAW / "wayback_resume.txt").exists() else None
        mode = "a" if resume else "w"
        n = 0
        with open(f, mode) as out:
            while True:
                params = {"url": "pdf.usaid.gov/pdf_docs/", "matchType": "prefix",
                          "fl": "original,timestamp", "filter": "statuscode:200",
                          "collapse": "urlkey", "limit": "50000", "showResumeKey": "true",
                          "output": "json"}
                if resume:
                    params["resumeKey"] = resume
                try:
                    r = s.get(CDX, params=params, timeout=300)
                    r.raise_for_status()
                    rows = r.json() if r.text.strip() else []
                except Exception as e:  # noqa: BLE001
                    log(f"wayback: CDX error ({e}); keeping {n:,} rows so far, re-run to resume")
                    return read_wayback(f)
                if rows and rows[0] == ["original", "timestamp"]:
                    rows = rows[1:]
                resume = None
                if len(rows) >= 2 and rows[-2] == []:
                    resume = rows[-1][0]
                    rows = rows[:-2]
                for row in rows:
                    if len(row) == 2:
                        out.write(f"{row[0]}\t{row[1]}\n")
                        n += 1
                out.flush()
                log(f"wayback: +{len(rows):,} (total this run {n:,})")
                if not resume:
                    break
                (RAW / "wayback_resume.txt").write_text(resume)
                time.sleep(1)
        (RAW / "wayback_pdf_index.done").write_text("ok")
        (RAW / "wayback_resume.txt").unlink(missing_ok=True)
    return read_wayback(f)


def read_wayback(f: Path) -> dict:
    idx = {}
    if not f.exists():
        return idx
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
# Stage 5: build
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
    """Dedupe documents across sources by normalized DEC document ID."""
    out: dict[str, dict] = {}
    for docs in doc_lists:
        for d in docs:
            k = d["doc_key"]
            if k not in out:
                out[k] = dict(d)
                out[k]["sources"] = {d["source"]}
                continue
            o = out[k]
            o["sources"].add(d["source"])
            for f in ("title", "pub_date", "year", "doc_type", "country", "institution",
                      "language", "contract_raw", "project_raw", "aiddata_pdf"):
                if not o.get(f) and d.get(f):
                    o[f] = d[f]
            o["project_keys"] = sorted(set(o["project_keys"]) | set(d["project_keys"]))
            o["award_keys"] = sorted(set(o["award_keys"]) | set(d["award_keys"]))
    return out


def fy_bounds(fy_first, fy_last):
    a = dt.date(fy_first - 1, 10, 1) if fy_first else None
    b = dt.date(fy_last, 9, 30) if fy_last else None
    return a, b


def build(fa_acts, docs: dict, wayback: dict, fa_source: str, hub_limit=25, fuzzy=True):
    dsu = DSU()
    reasons = collections.defaultdict(set)   # node -> match methods
    key_fa = collections.defaultdict(set)    # key -> FA activity ids
    key_docs = collections.defaultdict(set)  # key -> doc keys

    # FA activities -> keys
    fa_by_id = {}
    for a in fa_acts:
        aid = "FA:" + str(a["activity_id"])
        fa_by_id[aid] = a
        dsu.find(aid)
        a["_keys"] = sorted(set(keys_from_identifier(a.get("project_numbers") or "")))
        for k in a["_keys"]:
            key_fa[k].add(aid)

    # DEC docs -> keys
    for dk, d in docs.items():
        for k in d["project_keys"] + d["award_keys"]:
            key_docs[k].add(dk)

    # Hub guard: identifiers attached to too many distinct titles are generic (IQCs,
    # umbrella mechanisms); they still annotate rows but never merge projects.
    hubs = set()
    for k, ids in key_fa.items():
        titles = {norm_title(fa_by_id[i].get("name") or "") for i in ids}
        if len(titles) > hub_limit:
            hubs.add(k)
    prj_per_award = collections.defaultdict(set)
    for dk, d in docs.items():
        if len(d["project_keys"]) == 1:
            for a in d["award_keys"]:
                prj_per_award[a].add(d["project_keys"][0])
    # A contract seen with 2+ different project numbers is shared: never merge through it.
    hubs |= {a for a, p in prj_per_award.items() if len(p) > 1}

    # 1) FA activity <-> identifier key (same award / project number => same project)
    for k, ids in key_fa.items():
        if k in hubs:
            continue
        for aid in ids:
            dsu.union(aid, k)
            reasons[aid].add("fa_same_identifier" if len(ids) > 1 else "fa")

    # 2) DEC: a document naming exactly one project number ties its contracts to it
    for dk, d in docs.items():
        prj = d["project_keys"]
        for k in prj:
            dsu.find(k)
        if len(prj) == 1 and 0 < len(d["award_keys"]) <= 2:
            for a in d["award_keys"]:
                if a not in hubs:
                    dsu.union(prj[0], a)
        if not prj and len(d["award_keys"]) == 1 and d["award_keys"][0] not in hubs:
            dsu.find(d["award_keys"][0])

    # 3) FA duplicates with no identifier: same normalized name + country + start date
    sig = collections.defaultdict(list)
    for aid, a in fa_by_id.items():
        if not a["_keys"] and a.get("name"):
            sig[(norm_title(a["name"]), (a.get("countries") or "").lower(),
                 str(a.get("start_date")))].append(aid)
    for (t, _, _), ids in sig.items():
        if len(t) >= 8 and len(ids) > 1:
            for x in ids[1:]:
                dsu.union(ids[0], x)
                reasons[x].add("fa_same_name_country_start")

    def component_keys():
        """Identifier keys that define or belong to a project component."""
        size = collections.Counter(dsu.find(x) for x in list(dsu.p))
        ck = collections.defaultdict(set)
        for k in set(key_fa) | set(key_docs):
            if k in hubs:
                continue
            r = dsu.find(k)
            if (k.startswith("PRJ:") or k in key_fa or size[r] > 1
                    or any(len(docs[dk]["project_keys"]) == 0 for dk in key_docs.get(k, ()))):
                ck[r].add(k)
        return ck

    comp_keys = component_keys()

    # 4) Conservative fuzzy title match for DEC-only project numbers vs FA activities
    #    with no shared identifier: same country, overlapping years, title score >= 92.
    fuzzy_links = 0
    if fuzzy:
        try:
            from rapidfuzz import fuzz, process
        except ImportError:
            fuzz = None
        if fuzz:
            comp_has_fa = collections.Counter(dsu.find(a) for a in fa_by_id)
            fa_free = collections.defaultdict(list)  # country -> [(title, aid, y0, y1)]
            for aid, a in fa_by_id.items():
                if comp_has_fa[dsu.find(aid)] and not a["_keys"] and a.get("name"):
                    for ctry in (a.get("countries") or "").split("|"):
                        fa_free[ctry.strip().lower()].append(
                            (norm_title(a["name"]), aid, a.get("fy_first"), a.get("fy_last")))
            for root, ks in list(comp_keys.items()):
                if not any(k.startswith("PRJ:") for k in ks) or any(
                        dsu.find(a) == root for k in ks for a in key_fa.get(k, ())):
                    continue
                dks = {dk for k in ks for dk in key_docs.get(k, ())}
                ds = [docs[x] for x in dks]
                ctry = collections.Counter(d["country"].lower() for d in ds if d["country"]).most_common(1)
                years = [d["year"] for d in ds if d["year"]]
                if not ctry or not years:
                    continue
                cands = fa_free.get(ctry[0][0], [])
                if not cands:
                    continue
                y0, y1 = min(years) - 3, max(years) + 3
                cands = [c for c in cands if (c[2] or 0) <= y1 and (c[3] or 9999) >= y0]
                titles = list({norm_title(d.get("title_en") or d["title"]) for d in ds if d["title"]})[:20]
                for t in titles:
                    if len(t) < 15 or not cands:
                        continue
                    best = process.extractOne(t, [c[0] for c in cands], scorer=fuzz.token_set_ratio,
                                              score_cutoff=92)
                    if best:
                        aid = cands[best[2]][1]
                        dsu.union(root, aid)
                        reasons[aid].add("fuzzy_title_country_years")
                        fuzzy_links += 1
                        break

    # Recompute components after fuzzy pass
    comp_keys = component_keys()
    comp_fa = collections.defaultdict(list)
    for aid in fa_by_id:
        comp_fa[dsu.find(aid)].append(aid)

    roots = set(comp_keys) | set(comp_fa)
    projects, doc_links = [], collections.defaultdict(set)
    for root in sorted(roots):
        ks = comp_keys.get(root, set())
        fas = comp_fa.get(root, [])
        dks = {dk for k in ks for dk in key_docs.get(k, ())}
        members = sorted(ks) + sorted(fas)
        uid = "USAID-" + hashlib.sha1("|".join(members).encode()).hexdigest()[:12].upper()
        for dk in dks:
            doc_links[dk].add(uid)
        fa_rows = [fa_by_id[a] for a in fas]
        dds = [docs[x] for x in dks]

        def first(vals):
            c = collections.Counter(v for v in vals if v)
            return c.most_common(1)[0][0] if c else ""

        design = [d for d in dds if re.search(r"design|project paper|program planning|agreement",
                                              d["doc_type"], re.I)]
        title = first(a.get("name") for a in fa_rows) or first(
            (d.get("title_en") or d["title"]) for d in sorted(design, key=lambda x: x["year"] or 9999)
        ) or first((d.get("title_en") or d["title"]) for d in dds)
        countries = sorted({c.strip() for a in fa_rows for c in (a.get("countries") or "").split("|")
                            if c.strip()} | {d["country"] for d in dds if d["country"]})

        fa_start = min((a["start_date"] for a in fa_rows if a.get("start_date")), default=None)
        fa_end = max((a["end_date"] for a in fa_rows if a.get("end_date")), default=None)
        fy0 = min((a["fy_first"] for a in fa_rows if a.get("fy_first")), default=None)
        fy1 = max((a["fy_last"] for a in fa_rows if a.get("fy_last")), default=None)
        fyb0, fyb1 = fy_bounds(fy0, fy1)
        dy = [d["year"] for d in dds if d["year"]]
        dec0, dec1 = (min(dy), max(dy)) if dy else (None, None)
        starts = [x for x in (fa_start, fyb0, dt.date(dec0, 1, 1) if dec0 else None) if x]
        ends = [x for x in (fa_end, fyb1, dt.date(dec1, 12, 31) if dec1 else None) if x]
        srcs = set()
        if fa_rows:
            srcs.add("ForeignAssistance.gov")
        for d in dds:
            srcs |= d["sources"]
        methods = set()
        for a in fas:
            methods |= reasons.get(a, set())
        if fa_rows and dds:
            methods.add("fa_dec_identifier" if "fuzzy_title_country_years" not in methods else "")
        if not fa_rows:
            methods.add("dec_only")
        elif not dds:
            methods.add("fa_only")
        methods.discard("")
        pdfs = []
        for d in sorted(dds, key=lambda x: (x["year"] or 0)):
            if d["doc_key"] in wayback or d.get("aiddata_pdf"):
                pdfs.append(d["doc_id"])
        projects.append({
            "project_uid": uid,
            "project_title": (title or "").strip(),
            "legacy_project_numbers": "|".join(fmt_prj(k) for k in sorted(ks) if k.startswith("PRJ:")),
            "award_numbers": "|".join(sorted({p for a in fa_rows for p in split_multi(a.get("project_numbers") or "")
                                              if award_key(p)} | {k[4:] for k in ks if k.startswith("AWD:")})),
            "countries": "|".join(countries),
            "sources": "|".join(sorted(srcs)),
            "match_method": "|".join(sorted(methods)),
            "coverage_start": min(starts).isoformat() if starts else "",
            "coverage_end": max(ends).isoformat() if ends else "",
            "fa_activity_start": fa_start.isoformat() if fa_start else "",
            "fa_activity_end": fa_end.isoformat() if fa_end else "",
            "fa_fiscal_years": f"{fy0}-{fy1}" if fy0 else "",
            "dec_doc_years": f"{dec0}-{dec1}" if dec0 else "",
            "fa_obligations_usd": round(sum(a.get("obligations") or 0 for a in fa_rows), 2) if fa_rows else "",
            "fa_disbursements_usd": round(sum(a.get("disbursements") or 0 for a in fa_rows), 2) if fa_rows else "",
            "implementing_partners": "|".join(sorted(
                {p for a in fa_rows for p in (a.get("partners") or "").split("|") if p}
                | {d["institution"] for d in dds if d["institution"]}))[:1000],
            "sectors": "|".join(sorted({p for a in fa_rows for p in (a.get("sectors") or "").split("|") if p}))[:500],
            "n_fa_activities": len(fa_rows),
            "fa_activity_ids": "|".join(a[3:] for a in sorted(fas))[:2000],
            "n_dec_documents": len(dds),
            "n_pdfs_located": len(pdfs),
            "dec_document_ids": "|".join(d["doc_id"] for d in sorted(dds, key=lambda x: x["year"] or 0))[:3000],
            "description": ((first(a.get("descr") for a in fa_rows) or "")[:1000]),
        })

    # Documents table
    documents = []
    for dk, d in docs.items():
        wb = wayback.get(dk)
        documents.append({
            "doc_id": d["doc_id"], "title": d["title"], "title_english": d.get("title_en", ""),
            "year": d["year"] or "", "doc_type": d["doc_type"], "country": d["country"],
            "legacy_project_numbers": "|".join(fmt_prj(k) for k in d["project_keys"]),
            "contract_grant_numbers": d.get("contract_raw", ""),
            "project_uids": "|".join(sorted(doc_links.get(dk, ()))),
            "institution": d["institution"], "language": d["language"],
            "sources": "|".join(sorted(d["sources"])),
            "pdf_official_url": PDF_OFFICIAL.format(file=d["pdf_file"]),
            "pdf_archived": "yes" if (wb or d.get("aiddata_pdf")) else "unknown",
            "pdf_wayback_url": PDF_WAYBACK.format(ts=wb[1], file=wb[0]) if wb else "",
            "pdf_aiddata_url": d.get("aiddata_pdf", ""),
            "pdf_best_url": d.get("aiddata_pdf") or (PDF_WAYBACK.format(ts=wb[1], file=wb[0]) if wb else ""),
        })

    stats = {
        "fa_source": fa_source, "fa_activities": len(fa_by_id), "dec_documents": len(docs),
        "projects": len(projects), "hub_identifiers_not_merged": len(hubs),
        "fuzzy_links": fuzzy_links, "wayback_pdfs_indexed": len(wayback),
        "docs_linked_to_projects": sum(1 for d in documents if d["project_uids"]),
        "docs_with_pdf_located": sum(1 for d in documents if d["pdf_best_url"]),
    }
    return projects, documents, stats, hubs


# --------------------------------------------------------------------------------------
# Output + validation
# --------------------------------------------------------------------------------------
def write_csv(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("")
        return
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def validate(projects, documents, fa_acts, stats) -> list[str]:
    errs = []
    uids = [p["project_uid"] for p in projects]
    if len(uids) != len(set(uids)):
        errs.append("duplicate project_uid values")
    uidset = set(uids)
    seen = collections.Counter()
    for p in projects:
        for a in p["fa_activity_ids"].split("|"):
            if a:
                seen[a] += 1
        if p["coverage_start"] and p["coverage_end"] and p["coverage_start"] > p["coverage_end"]:
            # Data-quality flag only: source dates can be inverted
            p["match_method"] += "|flag_inverted_dates"
        if not p["sources"]:
            errs.append(f"{p['project_uid']} has no source")
    dup_fa = [a for a, n in seen.items() if n > 1]
    if dup_fa:
        errs.append(f"{len(dup_fa)} FA activities appear in more than one project")
    truncated = sum(1 for p in projects if len(p["fa_activity_ids"]) >= 2000)
    if len(seen) + truncated == 0 and fa_acts:
        errs.append("no FA activities placed in projects")
    for d in documents:
        for u in d["project_uids"].split("|"):
            if u and u not in uidset:
                errs.append(f"doc {d['doc_id']} points at missing project {u}")
                break
    ids = [d["doc_id"] for d in documents]
    if len(ids) != len(set(ids)):
        errs.append("duplicate doc_id values")
    if stats["fa_activities"] and sum(p["n_fa_activities"] for p in projects) != stats["fa_activities"]:
        errs.append("FA activity count does not reconcile with projects")
    return errs


def report(projects, documents, stats, errs, path: Path):
    def decade(s):
        return (s[:3] + "0s") if s else "unknown"
    by_dec = collections.Counter()
    by_src = collections.Counter()
    for p in projects:
        by_dec[decade(p["coverage_start"])] += 1
        by_src[p["sources"]] += 1
    m = collections.Counter()
    for p in projects:
        for x in p["match_method"].split("|"):
            m[x] += 1
    lines = [f"# USAID project master list — run report",
             f"Generated {dt.datetime.now():%Y-%m-%d %H:%M}", "",
             "## Totals"] + [f"- {k.replace('_', ' ')}: {v:,}" if isinstance(v, int) else f"- {k.replace('_', ' ')}: {v}"
                             for k, v in stats.items()]
    lines += ["", "## Projects by decade of first coverage"] + [
        f"| {k} | {v:,} |" for k, v in sorted(by_dec.items())]
    lines += ["", "## Projects by source combination"] + [f"| {k} | {v:,} |" for k, v in by_src.most_common()]
    lines += ["", "## Match methods"] + [f"| {k} | {v:,} |" for k, v in m.most_common()]
    lines += ["", "## Known gaps",
              "- DEC metadata for 1990–1999 and for non-evaluation documents after 1999 is not in any "
              "bulk public source; those years rely on ForeignAssistance.gov and the Wayback PDF index.",
              "- ForeignAssistance.gov's activity detail is thin before the 2000s and stops at its "
              "final update (late 2024 / Feb 2025 snapshot).",
              "- 'hub identifiers' (umbrella contracts naming many projects) annotate rows but never merge them.",
              "", "## Validation", "PASSED" if not errs else "FAILED:\n" + "\n".join(f"- {e}" for e in errs)]
    path.write_text("\n".join(lines) + "\n")


# --------------------------------------------------------------------------------------
# Stage 7: PDFs
# --------------------------------------------------------------------------------------
def stage_pdfs(s, documents, mode: str, limit: int, workers: int):
    if mode == "none":
        return
    todo = [d for d in documents if d["pdf_best_url"] and (mode == "all" or d["project_uids"])]
    if limit:
        todo = todo[:limit]
    log(f"pdfs: downloading {len(todo):,} PDFs ({mode}) to data/pdfs/")

    def one(d):
        dest = DATA / "pdfs" / (str(d["year"] or "undated")) / (norm_alnum(d["doc_id"]) + ".pdf")
        if dest.exists():
            return True
        for url in (d["pdf_aiddata_url"], d["pdf_wayback_url"]):
            if url and download(url, dest, s, min_bytes=500, timeout=120):
                return True
            time.sleep(0.5)
        return False

    ok = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for n, r in enumerate(ex.map(one, todo), 1):
            ok += bool(r)
            if n % 250 == 0:
                log(f"pdfs: {n:,}/{len(todo):,} ({ok:,} ok)")
    log(f"pdfs: {ok:,}/{len(todo):,} downloaded")


# --------------------------------------------------------------------------------------
# Self-test (offline)
# --------------------------------------------------------------------------------------
def selftest() -> int:
    log("selftest: synthetic data")
    fa = [
        dict(activity_id="1", name="Rural Water Supply", descr="", project_numbers="388-0018",
             countries="Bangladesh", partners="CARE", sectors="Water", bureaus="", agencies="USAID",
             start_date=dt.date(1978, 1, 1), end_date=dt.date(1984, 12, 31), fy_first=1978, fy_last=1984,
             obligations=1e6, disbursements=9e5, n_rows=10),
        dict(activity_id="2", name="Rural Water Supply Phase II", descr="", project_numbers="3880018",
             countries="Bangladesh", partners="CARE", sectors="Water", bureaus="", agencies="USAID",
             start_date=dt.date(1985, 1, 1), end_date=dt.date(1988, 1, 1), fy_first=1985, fy_last=1988,
             obligations=5e5, disbursements=5e5, n_rows=5),
        dict(activity_id="3", name="Health Systems Strengthening", descr="", project_numbers="AID-388-A-12-00001",
             countries="Bangladesh", partners="X", sectors="Health", bureaus="", agencies="USAID",
             start_date=dt.date(2012, 1, 1), end_date=dt.date(2017, 1, 1), fy_first=2012, fy_last=2017,
             obligations=2e6, disbursements=2e6, n_rows=7),
        dict(activity_id="4", name="Health Systems Strengthening", descr="", project_numbers="AID388A1200001",
             countries="Bangladesh", partners="X", sectors="Health", bureaus="", agencies="USAID",
             start_date=dt.date(2012, 1, 1), end_date=dt.date(2018, 1, 1), fy_first=2013, fy_last=2018,
             obligations=1e6, disbursements=1e6, n_rows=3),
        dict(activity_id="5", name="Agricultural Credit Program for Smallholders", descr="", project_numbers="",
             countries="Peru", partners="", sectors="Ag", bureaus="", agencies="USAID",
             start_date=dt.date(1980, 1, 1), end_date=dt.date(1986, 1, 1), fy_first=1980, fy_last=1986,
             obligations=1, disbursements=1, n_rows=1),
        dict(activity_id="6", name="Agricultural Credit Program for Smallholders", descr="", project_numbers="",
             countries="Peru", partners="", sectors="Ag", bureaus="", agencies="USAID",
             start_date=dt.date(1980, 1, 1), end_date=dt.date(1986, 1, 1), fy_first=1981, fy_last=1986,
             obligations=1, disbursements=1, n_rows=1),
        dict(activity_id="7", name="Unrelated Activity", descr="", project_numbers="0",
             countries="Kenya", partners="", sectors="", bureaus="", agencies="USAID",
             start_date=None, end_date=None, fy_first=2001, fy_last=2001,
             obligations=1, disbursements=0, n_rows=1),
    ]
    mk = lambda did, prj, con, yr, ctry, title, src="t": {  # noqa: E731
        "doc_id": did, "doc_key": norm_alnum(did), "title": title, "title_en": "", "pub_date": str(yr),
        "year": yr, "doc_type": "Project Paper", "country": ctry,
        "project_keys": sorted({k for p in split_multi(prj) for k in [legacy_project_key(p)] if k}),
        "award_keys": sorted({k for c in split_multi(con) for k in [award_key(c)] if k}),
        "contract_raw": con, "project_raw": prj, "institution": "", "language": "English",
        "pdf_file": norm_alnum(did) + ".pdf", "source": src, "aiddata_pdf": ""}
    g = [mk("PN-AAA-001", "3880018", "AID/ASIA-C-1234", 1979, "Bangladesh", "Rural water design"),
         mk("PN-AAA-002", "3880018", "", 1983, "Bangladesh", "Rural water evaluation"),
         mk("PN-AAA-003", "5270155|5270156", "", 1982, "Peru", "Regional review"),
         mk("PN-AAA-004", "5270999", "", 1984, "Peru", "Agricultural credit program for smallholders evaluation"),
         mk("PA00XYZ1", "", "AID-388-A-12-00001", 2016, "Bangladesh", "HSS midterm evaluation")]
    a = [mk("PNAAA002", "", "", 1983, "Bangladesh", "Rural water evaluation", "aiddata")]
    docs = merge_docs(g, a)
    wayback = {"PNAAA001": ("PNAAA001.pdf", "20200101000000")}
    projects, documents, stats, hubs = build(fa, docs, wayback, "selftest")
    errs = validate(projects, documents, fa, stats)
    by_fa = {}
    for p in projects:
        for x in p["fa_activity_ids"].split("|"):
            if x:
                by_fa[x] = p
    checks = {
        "doc dedupe across sources (5 docs)": len(documents) == 5,
        "PN-AAA-002 has 2 sources": next(d for d in documents if d["doc_id"] == "PN-AAA-002")["sources"].count("|") == 1,
        "FA 1+2 merged on 388-0018": by_fa["1"]["project_uid"] == by_fa["2"]["project_uid"],
        "FA 1 linked to DEC docs": by_fa["1"]["n_dec_documents"] == 2,
        "contract AID/ASIA-C-1234 folded into 388-0018": "AIDASIAC1234" in by_fa["1"]["award_numbers"],
        "FA 3+4 merged on award": by_fa["3"]["project_uid"] == by_fa["4"]["project_uid"],
        "award links 2012 evaluation": by_fa["3"]["n_dec_documents"] == 1,
        "FA 5+6 deduped by name/country/start": by_fa["5"]["project_uid"] == by_fa["6"]["project_uid"],
        "multi-project doc does not merge 527-0155 and 527-0156": len(
            [p for p in projects if p["legacy_project_numbers"] in ("527-0155", "527-0156")]) == 2,
        "fuzzy title links 527-0999 to FA 5": "527-0999" in by_fa["5"]["legacy_project_numbers"],
        "junk project number '0' ignored": by_fa["7"]["legacy_project_numbers"] == "" and by_fa["7"]["award_numbers"] == "",
        "coverage spans 1977-10-01..1988": by_fa["1"]["coverage_start"] == "1977-10-01" and by_fa["1"]["coverage_end"].startswith("1988"),
        "wayback PDF located": next(d for d in documents if d["doc_id"] == "PN-AAA-001")["pdf_wayback_url"].startswith("https://web.archive.org/web/20200101000000id_/"),
        "validation passes": not errs,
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
    ap.add_argument("--selftest", action="store_true", help="offline logic test, then exit")
    ap.add_argument("--fa-file", help="use a local us_foreign_aid_complete.csv or zip")
    ap.add_argument("--skip-fa", action="store_true", help="build from DEC sources only")
    ap.add_argument("--skip-aiddata", action="store_true")
    ap.add_argument("--skip-wayback", action="store_true")
    ap.add_argument("--no-fuzzy", action="store_true", help="identifier matches only")
    ap.add_argument("--all-agencies", action="store_true", help="keep non-USAID FA activities too")
    ap.add_argument("--download-pdfs", choices=["none", "linked", "all"], default="none",
                    help="linked = PDFs of documents tied to a project; all = every located PDF")
    ap.add_argument("--max-pdfs", type=int, default=0, help="cap on PDFs to download (0 = no cap)")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()

    if args.selftest:
        sys.exit(selftest())

    t0 = time.time()
    if selftest():
        raise SystemExit("selftest failed; not running the full build")
    s = session()
    RAW.mkdir(parents=True, exist_ok=True)

    dec_dir = stage_dec_github(s)
    dec_docs = load_dec_github(dec_dir)
    log(f"dec_github: {len(dec_docs):,} documents")

    fa_acts, fa_rows, fa_src = [], 0, "skipped"
    if not args.skip_fa:
        fa_path, fa_src = stage_fa(s, args.fa_file)
        fa_acts, fa_rows = load_fa(fa_path, args.all_agencies)

    aid_docs = load_aiddata(stage_aiddata(s, args.workers, args.skip_aiddata))
    log(f"aiddata: {len(aid_docs):,} documents")

    wayback = stage_wayback(s, args.skip_wayback)

    docs = merge_docs(dec_docs, aid_docs)
    log(f"build: {len(docs):,} unique DEC documents after dedupe "
        f"({len(dec_docs) + len(aid_docs) - len(docs):,} duplicates removed)")
    projects, documents, stats, hubs = build(fa_acts, docs, wayback, fa_src, fuzzy=not args.no_fuzzy)
    stats["fa_transaction_rows"] = fa_rows

    errs = validate(projects, documents, fa_acts, stats)
    OUT.mkdir(exist_ok=True)
    projects.sort(key=lambda p: (p["coverage_start"] or "9999", p["project_title"]))
    write_csv(OUT / "usaid_projects.csv", projects)
    write_csv(OUT / "usaid_documents.csv", documents)
    write_csv(OUT / "hub_identifiers_not_merged.csv",
              [{"identifier": h} for h in sorted(hubs)] or [{"identifier": ""}])
    try:
        import duckdb
        con = duckdb.connect(str(OUT / "usaid.duckdb"))
        for t in ("usaid_projects", "usaid_documents"):
            con.execute(f"CREATE OR REPLACE TABLE {t} AS SELECT * FROM read_csv('{OUT / (t + '.csv')}', all_varchar=true, header=true)")
            con.execute(f"COPY {t} TO '{OUT / (t + '.parquet')}' (FORMAT parquet)")
        con.close()
    except Exception as e:  # noqa: BLE001
        log(f"duckdb/parquet export skipped: {e}")
    report(projects, documents, stats, errs, OUT / "REPORT.md")
    (OUT / "stats.json").write_text(json.dumps(stats, indent=2, default=str))

    stage_pdfs(s, documents, args.download_pdfs, args.max_pdfs, args.workers)

    log(f"done in {(time.time() - t0) / 60:.1f} min -> {OUT}")
    for k, v in stats.items():
        log(f"  {k}: {v:,}" if isinstance(v, int) else f"  {k}: {v}")
    if errs:
        log("VALIDATION FAILED: " + "; ".join(errs[:5]))
        sys.exit(2)
    log("validation passed")


if __name__ == "__main__":
    main()
