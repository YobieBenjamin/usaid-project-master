# USAID Project Master Database

**Search it online: https://yobiebenjamin.github.io/usaid-project-master/**. It's free, needs no sign-up, runs in your browser, and lets you download any result as CSV.

An open, merged and deduplicated database of **USAID projects from 1947 to 2025**. For each project it gives the country, project name, dollar amounts, dates, implementing partners, sectors and beneficiary groups (text-mined), plus every linked document and archived PDF. It also records which sources each fact came from.

USAID never published a complete list of its projects. Its document archive, the Development Experience Clearinghouse (DEC), went offline in early 2025 when the agency was shut down. This repository rebuilds the closest thing to a complete list from every public source that survived. It does that with **one reproducible command**, and that command checks its own results.

```bash
git clone https://github.com/YobieBenjamin/usaid-project-master
cd usaid-project-master
./run.sh                 # full build → output/   (one command, self-validating)
./run.sh --publish       # full build, then push results/ + a GitHub Release
```

Requirements: Python 3.9+ and an internet connection. `run.sh` creates its own virtual environment and installs its dependencies. A full build downloads about 4–8 GB and takes roughly 30–90 minutes, depending on your connection.

## Results

| File | What it is |
|---|---|
| `results/usaid_projects.csv.gz` / `.parquet` | **One row per project** (deduplicated) |
| `results/usaid_by_country.csv` / `.parquet` | Projects, funding, document counts and years for each country |
| `results/*_search.parquet` | Slimmed-down copies that the search site loads into the browser |
| `results/usaid_documents.csv.gz` / `.parquet` | One row per DEC document, with the project(s) it belongs to and its PDF links |
| `results/REPORT.md` | Counts, coverage by decade, how projects were matched, and whether validation passed |
| `results/hub_identifiers_not_merged.csv` | Shared or umbrella contract numbers that were deliberately **not** used to merge projects |
| [Releases](../../releases) | The full build as one zip: CSVs, Parquet files and a queryable DuckDB database |

> Results are rebuilt by the **Build USAID project master** workflow (Actions tab). Each build also publishes a dated [Release](../../releases) with the full database.

### `usaid_projects` columns
`project_uid` (stable ID) · `project_title` · `countries` · `country_iso3` · `n_countries` · **`project_amount_usd`** with its `amount_basis` · each source's own amount: `fa_obligations_usd`, `fa_disbursements_usd`, `usaspending_obligations_usd`, `usaspending_outlays_usd`, `aiddata31_commitments_usd`, `iati_commitments_usd`, `iati_spend_usd` · `coverage_start` / `coverage_end` (the widest date range found across all sources) · `first_fiscal_year` / `last_fiscal_year` · `activity_start` / `activity_end` · `dec_doc_years` · **`beneficiary_groups_extracted`** · **`beneficiary_counts_extracted`** · `implementing_partners` · `sectors` · `legacy_project_numbers` (USAID's 7-character project numbers, e.g. `388-0018`) · `award_and_activity_numbers` · `sources` · `match_method` · `n_source_records` · `source_record_ids` · `n_dec_documents` · `n_pdfs_located` · `dec_document_ids` · `description`

**Amounts:** `project_amount_usd` takes its figure from one source per project, in this order: ForeignAssistance.gov obligations, then USAspending obligations, then AidData/OECD CRS commitments, then IATI commitments, then disbursements. Figures from different sources are never added together, so the same dollars aren't counted twice. Every source's figure is still kept in its own column. All amounts are nominal US dollars.

**Beneficiaries:** no public dataset records USAID beneficiaries in a structured way. These two fields are pulled out of titles, descriptions and DEC abstracts by text matching. They name the beneficiary groups (for example smallholder farmers, women, children, refugees) and counts as written (for example "12,000 households"). Treat them as leads to check, not official statistics.

### `usaid_documents` columns
`doc_id` (DEC ID, e.g. `PN-AAD-291` or `PA00ZVP7`) · `title` · `title_english` · `year` · `doc_type` · `country` · `legacy_project_numbers` · `contract_grant_numbers` · `project_uids` · `institution` · `language` · `sources` · `pdf_official_url` (the dead pdf.usaid.gov address, kept for reference) · `pdf_archived` · `pdf_wayback_url` · `pdf_aiddata_url` · `pdf_best_url`

## Sources

| Source | Coverage | Used for |
|---|---|---|
| [ForeignAssistance.gov](https://foreignassistance.gov/data) complete dataset (last official update 2024-09; [Heiss mirror](https://foreignassistance.andrewheiss.com/) 2025-02-03 snapshot as a fallback) | 3.7M transactions; activity-level detail mostly from the 2000s on | Activities, award numbers, dates, money |
| [AidData Core Research Release 3.1](https://www.aiddata.org/data/aiddata-core-research-release-level-1-3-1) (USAID = financing agency "AID") | OECD CRS-based project records, 1973–2013; used up to 2000 by default (`--aiddata31-until`) | Pre-2001 projects, titles, descriptions, commitments |
| [USAspending.gov](https://www.usaspending.gov/download_center/award_data_archive) award data archive | USAID contracts and assistance, FY2008 on | Award amounts, recipients, place of performance |
| USAID [IATI](https://iatistandard.org/) activities via [d-portal](http://d-portal.org/) (reporting org `US-GOV-1`) | Activities with IATI identifiers | Descriptions, budgets, award matching |
| [USAID/USAID-DEC](https://github.com/USAID/USAID-DEC) (DEC metadata extract made at the 2014 PDF Liberation Hackathon) | ~70k documents, 1947–1989 | Legacy project numbers, contracts, document metadata |
| [AidData archive of USAID DEC evaluations](https://usaid-archive.aiddata.org/) (2026) | ~4.5k evaluations, 2000–2023, with PDFs | Recent evaluations, contract numbers, PDFs |
| Wayback Machine [CDX index](https://web.archive.org/) of `pdf.usaid.gov/pdf_docs/` | Every DEC PDF the Internet Archive saved | Finding PDFs for any DEC document ID |

## How matching and deduplication work

1. **Documents** from different sources are merged on their normalized DEC document ID, so `PN-AAD-291` and `PNAAD291` count as the same document.
2. **ForeignAssistance.gov transactions** are combined into one row per Activity ID, keeping dates, fiscal years, obligations and disbursements.
3. **Identifier matching.** Activities and documents that share a legacy project number (`388-0018` = `3880018`) or a normalized award number are joined into one project. A document that names exactly one project number links its contract numbers to that project.
4. **Guards against wrong merges.** A contract number seen with two or more different project numbers is treated as shared and never used to merge. The same goes for an identifier attached to many unrelated activity titles. A document that cites several projects links to all of them, but doesn't merge them into one.
5. **Same-name duplicates.** ForeignAssistance.gov activities with no identifier are merged when they have the same name, country and start date.
6. **Cautious fuzzy matching.** A DEC-only project can be linked to an activity that has no identifier, but only when they share a country, their years overlap within ±3 years, and the title similarity scores at least 92. These links are marked `fuzzy_title_country_years` (turn this off with `--no-fuzzy`).
7. **Coverage dates** are the earliest and latest dates found in activity start/end dates, fiscal years (October 1 to September 30) and document publication years.

## Validation

Every run starts with an offline self-test on synthetic data that checks the matching rules (`./run.sh --selftest`). After the build, the pipeline checks that:
- every project ID is unique,
- every document ID is unique,
- every ForeignAssistance.gov activity lands in exactly one project, and the activity counts add up,
- no document points to a project that doesn't exist.

If any of these checks fails, the run exits with an error and `publish.sh` refuses to publish.

## PDFs

The PDF links for every document are in `usaid_documents`. To download the PDFs themselves:

```bash
./run.sh --download-pdfs linked   # PDFs of documents tied to a project
./run.sh --download-pdfs all      # every PDF that can be found (large, and slow from the Wayback Machine)
```

The PDFs are saved in `data/pdfs/<year>/<DOCID>.pdf`. Each one comes from AidData if it has a copy, and from the Wayback Machine otherwise.

## Search site

`index.html` and `site/` make up a static site served by GitHub Pages. It loads [DuckDB-WASM](https://duckdb.org/docs/api/wasm/overview) and queries the Parquet files in `results/` over HTTP, so there's no server to run and nothing to pay for. It offers:
- keyword search, with filters for country, year range, minimum amount, source, beneficiary group and whether a project has documents
- a detail view for each project, with every linked document and PDF
- browsable documents and countries views
- a SQL console with read access to every table
- CSV export of any result, and shareable URLs

The DuckDB Parquet extension is served from `site/ext/`, so the site doesn't rely on extensions.duckdb.org (`.github/workflows/vendor-site-assets.yml` refreshes it). To rebuild the JavaScript bundle: `cd site && npm install && npm run build`. To run the end-to-end browser test: `python3 site/test_site.py`.

## Options

```
--fa-file PATH        use a local us_foreign_aid_complete.csv or zip instead of downloading
--skip-fa / --skip-aiddata31 / --skip-usaspending / --skip-iati / --skip-aiddata-dec / --skip-wayback
--aiddata31-until YEAR   use AidData/CRS records up to YEAR (default 2000)
--usaspending-from FY    first USAspending fiscal year (default 2008)
--no-fuzzy            match on identifiers only
--all-agencies        keep non-USAID ForeignAssistance.gov activities too
--download-pdfs none|linked|all   --max-pdfs N   --workers N
```

## Known gaps

- **1990–1999, and DEC documents other than evaluations after 1999:** no bulk metadata source survives. Those years depend on ForeignAssistance.gov and the Wayback PDF index. [DECfinder](https://decfinder.devme.ai/dec/) (I4DI, ~110k documents) and the USAID Knowledge Rescue effort hold more of the DEC, but neither offers a bulk export yet.
- ForeignAssistance.gov has little activity-level detail before the 2000s, and its data stops at its last update.
- "Project" means a distinct USAID project number, award, or ForeignAssistance.gov activity. Before 1990 that's the 7-character project number; from the 2000s on it's mostly the award or activity.

## Repository layout

```
run.sh               one-command entry point (venv + deps + pipeline)
usaid_pipeline.py    all stages: download → normalize → match → dedupe → validate → export → PDFs
publish.sh           pushes results/ and creates a GitHub Release (needs the gh CLI for the Release)
.github/workflows/   optional manual workflow to run the build on a GitHub runner
results/             published outputs
```
