# USAID Project Master List

A merged and deduplicated list of **USAID projects from 1947 to 2025**. Each project shows which sources it came from, the dates it covers, and where its documents and PDFs can be found.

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
| `results/usaid_documents.csv.gz` / `.parquet` | One row per DEC document, with the project(s) it belongs to and its PDF links |
| `results/REPORT.md` | Counts, coverage by decade, how projects were matched, and whether validation passed |
| `results/hub_identifiers_not_merged.csv` | Shared or umbrella contract numbers that were deliberately **not** used to merge projects |
| [Releases](../../releases) | The full build as one zip: CSVs, Parquet files and a queryable DuckDB database |

> **Current status:** the files now in `results/` are the **DEC layer for 1947–1989**: 69,886 documents grouped into 7,701 projects. The next full build adds ForeignAssistance.gov activities, the AidData evaluation archive and the Wayback Machine PDF index, and replaces these files.

### `usaid_projects` columns
`project_uid` (stable ID) · `project_title` · `legacy_project_numbers` (USAID's 7-character project numbers, e.g. `388-0018`) · `award_numbers` (contract, grant or agreement numbers) · `countries` · `sources` · `match_method` · `coverage_start` / `coverage_end` (the widest date range found across all sources) · `fa_activity_start` / `fa_activity_end` · `fa_fiscal_years` · `dec_doc_years` · `fa_obligations_usd` · `fa_disbursements_usd` · `implementing_partners` · `sectors` · `n_fa_activities` · `fa_activity_ids` · `n_dec_documents` · `n_pdfs_located` · `dec_document_ids` · `description`

### `usaid_documents` columns
`doc_id` (DEC ID, e.g. `PN-AAD-291` or `PA00ZVP7`) · `title` · `title_english` · `year` · `doc_type` · `country` · `legacy_project_numbers` · `contract_grant_numbers` · `project_uids` · `institution` · `language` · `sources` · `pdf_official_url` (the dead pdf.usaid.gov address, kept for reference) · `pdf_archived` · `pdf_wayback_url` · `pdf_aiddata_url` · `pdf_best_url`

## Sources

| Source | Coverage | Used for |
|---|---|---|
| [ForeignAssistance.gov](https://foreignassistance.gov/data) complete dataset (last official update 2024-09; [Heiss mirror](https://foreignassistance.andrewheiss.com/) 2025-02-03 snapshot as a fallback) | 3.7M transactions; activity-level detail mostly from the 2000s on | Activities, award numbers, dates, money |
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

## Options

```
--fa-file PATH        use a local us_foreign_aid_complete.csv or zip instead of downloading
--skip-fa / --skip-aiddata / --skip-wayback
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
