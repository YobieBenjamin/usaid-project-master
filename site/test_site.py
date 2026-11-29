"""End-to-end test of the explorer: load, search, filter, detail, documents, countries, SQL, CSV."""
import re
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

DIST = Path("/home/claude/wasm/node_modules/@duckdb/duckdb-wasm/dist")
URL = "http://127.0.0.1:8765/index.html"
errors, failures = [], []


def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        failures.append(name)


def cdn(route):
    f = DIST / route.request.url.split("/dist/")[1]
    ctype = "application/wasm" if f.suffix == ".wasm" else "text/javascript"
    route.fulfill(path=str(f), content_type=ctype, headers={"Access-Control-Allow-Origin": "*"})


with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    pg = b.new_page(viewport={"width": 1300, "height": 900}, accept_downloads=True)
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
    outside = []
    pg.on("request", lambda r: not r.url.startswith(("http://127.0.0.1", "blob:", "data:")) and outside.append(r.url))
    data_reqs = []
    pg.on("request", lambda r: "/results/" in r.url and data_reqs.append(r.url))
    pg.goto(URL)
    pg.wait_for_function("!document.querySelector('#app').classList.contains('loading')", timeout=90000)
    pg.wait_for_selector("#p-results table", timeout=30000)
    check(f"startup makes few data requests ({len(data_reqs)})", len(data_reqs) <= 6)
    stats = pg.inner_text("#stats")
    check("stats render projects count", "projects" in stats.lower() and re.search(r"\d", stats) is not None)
    first_summary = pg.inner_text("#p-summary")
    check("initial summary", "projects" in first_summary)
    pg.screenshot(path="shot_projects.png")

    pg.fill('[data-f="p.q"]', "rural water")
    pg.wait_for_timeout(900)
    s2 = pg.inner_text("#p-summary")
    check("keyword search narrows results", s2 != first_summary and "projects" in s2)
    rows = pg.locator("#p-results tbody tr").count()
    check("keyword search shows rows", rows > 0)
    check("results mention water", "water" in pg.inner_text("#p-results").lower())

    pg.select_option("#p-country", "EGY")
    pg.wait_for_timeout(900)
    txt = pg.inner_text("#p-results")
    check("country filter applies (Egypt)", "Egypt" in txt or "No projects" in txt)
    pg.click("#p-reset")
    pg.wait_for_timeout(900)
    pg.select_option("#p-country", "EGY")
    pg.wait_for_timeout(900)
    check("country filter alone gives Egypt rows", "Egypt" in pg.inner_text("#p-results"))
    check("hash reflects filters", "country=EGY" in pg.url)

    pg.locator("#p-results tbody tr").first.click()
    pg.wait_for_selector("#detail[open] h2", timeout=30000)
    pg.wait_for_timeout(500)
    det = pg.inner_text("#detail-body")
    check("detail dialog shows amount + sources", "Sources" in det and "$" in det)
    check("detail lists documents", "Documents (" in det)
    pg.screenshot(path="shot_detail.png")
    pg.click("#detail-close")

    with pg.expect_download() as dl:
        pg.click("#p-csv")
    path = dl.value.path()
    data = Path(path).read_text(encoding="utf-8-sig").splitlines()
    check("CSV export has header + rows", data[0].startswith("project_uid") and len(data) > 10)
    with pg.expect_download(timeout=60000) as dl2:
        pg.click("#p-csv-full")
    full = Path(dl2.value.path()).read_text(encoding="utf-8-sig").splitlines()
    check("full-column CSV export", "beneficiary_counts_extracted" in full[0] and len(full) > 10)

    pg.click('nav button[data-tab="documents"]')
    pg.wait_for_selector("#d-results table", timeout=30000)
    pg.fill('[data-f="d.q"]', "evaluation")
    pg.wait_for_timeout(900)
    check("documents search works", "documents" in pg.inner_text("#d-summary") and pg.locator("#d-results tbody tr").count() > 0)
    pg.screenshot(path="shot_docs.png")

    pg.click('nav button[data-tab="countries"]')
    pg.wait_for_selector("#c-results table", timeout=30000)
    check("countries table", pg.locator("#c-results tbody tr").count() > 50)
    pg.locator("#c-results tbody tr").first.click()
    pg.wait_for_timeout(1200)
    check("country click opens filtered projects", pg.locator('section[data-tab="projects"]').is_visible())

    pg.click('nav button[data-tab="sql"]')
    pg.click("#sql-run")
    pg.wait_for_selector("#sql-out table, #sql-out .error", timeout=30000)
    check("SQL default query runs", pg.locator("#sql-out table").count() == 1)
    pg.locator(".example").first.click()
    pg.wait_for_selector("#sql-out table", timeout=30000)
    check("SQL example runs", "decade" in pg.inner_text("#sql-out"))
    pg.fill("#sql", "SELECT count(*) AS n FROM historical")
    pg.click("#sql-run")
    pg.wait_for_timeout(3000)
    check("SQL over historical table", re.search(r"\d{4,}", pg.inner_text("#sql-out")) is not None)
    pg.fill("#sql", "SELECT count(*) AS n FROM documents_full")
    pg.click("#sql-run")
    pg.wait_for_timeout(3000)
    check("SQL over full remote parquet", re.search(r"\d{4,}", pg.inner_text("#sql-out")) is not None)
    pg.screenshot(path="shot_sql.png")

    pg.goto("about:blank")
    pg.goto(URL + "#tab=projects&q=family+planning&sort=year")
    pg.wait_for_function("!document.querySelector('#app').classList.contains('loading')", timeout=90000)
    pg.wait_for_timeout(1200)
    check("shareable URL restores search", pg.input_value('[data-f="p.q"]') == "family planning")
    b.close()

check(f"no requests leave the site ({len(outside)})", not outside)
for u in outside[:5]:
    print("  outside:", u[:120])
real_errors = [e for e in errors if "favicon" not in e]
check("no console/page errors", not real_errors)
for e in real_errors[:10]:
    print("  error:", e[:300])
print("FAILED:", failures) if failures else print("ALL PASSED")
sys.exit(1 if failures else 0)
