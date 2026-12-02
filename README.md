# USAID Project Master Database

**A free, public database of U.S. foreign aid projects run by USAID from 1947 to 2025.**

👉 **Search it in your browser: https://yobiebenjamin.github.io/usaid-project-master/**
No account, no software, and no cost. Anything you find can be downloaded as a spreadsheet.

---

## Contents

1. [What is this?](#1-what-is-this)
2. [What can I find here?](#2-what-can-i-find-here)
3. [Quick start: using the website](#3-quick-start-using-the-website)
4. [Common tasks, step by step](#4-common-tasks-step-by-step)
5. [What each column means](#5-what-each-column-means)
6. [How to read the numbers (important)](#6-how-to-read-the-numbers-important)
7. [Downloading the whole database](#7-downloading-the-whole-database)
8. [Where the data comes from](#8-where-the-data-comes-from)
9. [Known problems, limitations and risks](#9-known-problems-limitations-and-risks)
10. [Frequently asked questions](#10-frequently-asked-questions)
11. [Glossary](#11-glossary)
12. [How to cite](#12-how-to-cite)
13. [For developers and data specialists](#13-for-developers-and-data-specialists)

---

## 1. What is this?

The **United States Agency for International Development (USAID)** ran American foreign aid programs in more than 170 countries for over sixty years. Those programs covered health, agriculture, education, disaster relief, economic growth, democracy and more.

USAID **never published one complete list of all its projects.** Its information was spread across several government websites and databases. When the agency was shut down in 2025, its main document library, the *Development Experience Clearinghouse* ("DEC"), went offline too.

This project **brings back together everything that survived** in public archives and data releases. It:

- **combines** six separate sources into one table, with one row per project;
- **removes duplicates**, so a project that appears in several sources is listed once;
- **standardizes country names** and adds three-letter country codes;
- **links each project to its documents** (plans, evaluations, reports) and, where one survives, to an archived PDF copy;
- **checks its own work** every time it is rebuilt, and refuses to publish if a check fails.

Everything is open: the data, the code that builds it, and a record of exactly where every figure came from.

---

## 2. What can I find here?

For each **project**, where the information exists:

| You can find… | Example |
|---|---|
| Project name | "Rural Water Supply" |
| Country or region | Bangladesh (BGD) |
| Dollar amount | $25,000,000 |
| Dates and fiscal years | 1979–1987 |
| Who carried it out | CARE, Chemonics, a university, a ministry… |
| Sector | Health, agriculture, education… |
| **Who it was meant to help** | smallholder farmers, women, children… (see the [warning in section 6](#beneficiaries-are-text-mined)) |
| Official project and award numbers | 388-0018, AID-OAA-A-12-00001 |
| Documents and PDFs | project designs, evaluations, final reports |
| Which source each fact came from | ForeignAssistance.gov, USAspending.gov… |

There are also three companion tables:

- **Documents:** every known USAID document, with its title, year, country, type and a PDF link where one exists.
- **Countries:** one row per country, with its number of projects, total funding, number of documents and the years covered.
- **Historical country totals:** how much USAID and its predecessor agencies committed to each country, year by year, mostly from 1949 to 1998. These are country totals, not individual projects.

---

## 3. Quick start: using the website

Open **https://yobiebenjamin.github.io/usaid-project-master/**. The first visit takes a few seconds while the search index downloads into your browser. After that, searches are instant.

The site has five tabs:

| Tab | What it does |
|---|---|
| **Projects** | Search and filter all projects. Click any row to see its full details and documents. |
| **Documents & PDFs** | Search USAID documents directly by title, year, country or type. |
| **Countries** | A table of every country, with project counts, funding and historical totals. Click one to see its projects. |
| **SQL** | For advanced users: write your own database queries (see [section 13](#13-for-developers-and-data-specialists)). |
| **About & download** | Methodology, caveats and links to download everything. |

### Searching

- **Type words** in the search box, for example `malaria` or `girls education Afghanistan`. A project matches only if it contains *all* the words you type. The search looks through titles, descriptions, partner names, countries, sectors and project or award numbers.
- **Filters** narrow the results further:
  - **Country**: one country or region
  - **From / to**: a range of years (a project matches if it was active at any point in that range)
  - **Source**: only projects found in a particular source
  - **Beneficiary group**: for example "women" or "refugees & displaced"
  - **Min $**: only projects of at least this amount
  - **has amount / has documents**: hide projects with no dollar figure or no documents
- **Sort** by largest amount, oldest, newest, title, or number of documents.
- The line above the table shows **how many projects match and their combined dollar total.**

### Seeing one project

Click a row. A panel opens showing everything known about that project: every source's dollar figure, dates, partners, sectors, beneficiaries, official numbers, how it was matched, and a list of its documents. Document titles with links open the PDF. **Copy link** gives you a web address that opens straight to that project, which is handy for sharing or for citing in a footnote.

### Downloading what you found

- **Download results (CSV)** saves every project that matches your current search, not just the 50 shown on screen. The file opens in Excel, Google Sheets or Numbers.
- **All columns** saves the same projects with every field, including full descriptions and each source's dollar figure.
- Your search is saved in the page's web address, so you can bookmark it or send it to someone.

---

## 4. Common tasks, step by step

### "I want every USAID project in Kenya."
1. Go to the **Projects** tab.
2. In **All countries & regions**, choose **Kenya**.
3. Click **Download results (CSV)**.

### "How much did USAID commit in Haiti after the 2010 earthquake?"
1. **Projects** tab → country **Haiti**, **From** `2010`, **to** `2015`.
2. Tick **has amount**.
3. The total appears above the table. Download the CSV to see the breakdown.

> Read [section 6](#6-how-to-read-the-numbers-important) before quoting totals.

### "How much went to Egypt each year in the 1960s and 1970s?"
Open the **SQL** tab and run:
```sql
SELECT fiscal_year, program, obligations_usd
FROM historical WHERE iso3 = 'EGY' AND fiscal_year BETWEEN 1960 AND 1979
ORDER BY fiscal_year;
```
Then click **download CSV**. You can also download `usaid_historical_country_totals.csv` from the **About & download** tab and filter it in a spreadsheet.

### "Show me agriculture projects that helped women farmers."
1. Type `agriculture` in the search box.
2. Set **Beneficiary group** to **women** (and try **smallholder farmers** too).

### "Which countries received the most?"
Open the **Countries** tab. It's sorted by funding. Click any country to drill into its projects.

### "I need the original project documents or evaluations."
1. Open a project and look under **Documents**, or
2. Use the **Documents & PDFs** tab, search by topic or country, and tick **PDF available**.

### "I have an old project number from a report, like 263-0153."
Type it into the Projects search box. Both `263-0153` and `2630153` work. Award numbers such as `AID-OAA-A-12-00001` work too.

### "I want to analyze everything in Excel or R or Python."
See [section 7](#7-downloading-the-whole-database).

---

## 5. What each column means

### Projects table (`usaid_projects`)

| Column | Plain-English meaning |
|---|---|
| `project_uid` | This database's own permanent ID for the project. Use it to cite a row. |
| `project_title` | The project's name, taken from the best available source. |
| `countries` / `country_iso3` | Country or region names, and their standard three-letter codes (e.g. KEN). Regional programs have a name but no code. |
| `n_countries` | How many countries or regions the project is linked to. |
| **`project_amount_usd`** | **The headline dollar figure, safe to add up.** It comes from *one* source, chosen as explained in [section 6](#6-how-to-read-the-numbers-important). |
| `amount_basis` | Which source and which kind of amount the headline figure is (for example "ForeignAssistance.gov obligations"). "Reference only" means the project has only USAspending or IATI figures, which aren't counted in totals. |
| `fa_obligations_usd`, `fa_disbursements_usd` | Money committed and money actually paid out, according to ForeignAssistance.gov. |
| `aiddata31_commitments_usd` | Money committed, according to OECD records compiled by AidData (up to 2000). |
| `usaspending_obligations_usd`, `usaspending_outlays_usd` | *Reference only.* Contract and grant amounts from USAspending.gov. |
| `iati_commitments_usd`, `iati_spend_usd` | *Reference only.* Figures USAID reported to the International Aid Transparency Initiative. |
| `coverage_start` / `coverage_end` | The earliest and latest dates found for the project in any source. |
| `first_fiscal_year` / `last_fiscal_year` | The first and last U.S. government fiscal years with recorded money. |
| `activity_start` / `activity_end` | The official start and end dates, where a source gives them. |
| `dec_doc_years` | The range of years covered by the project's documents. |
| `beneficiary_groups_extracted` | Groups the project mentions helping (see the warning in section 6). |
| `beneficiary_counts_extracted` | Numbers of people mentioned, quoted from the text, e.g. "12,000 households". |
| `implementing_partners` | Organizations that carried out the work or received the money. |
| `sectors` | The kind of work (health, agriculture, governance…). |
| `legacy_project_numbers` | USAID's own project numbers, used mainly before 2000 (format `###-####`). |
| `award_and_activity_numbers` | Contract, grant and activity numbers from all sources. |
| `sources` | Every source in which this project was found. |
| `match_method` | How records from different sources were linked together (see [section 13](#13-for-developers-and-data-specialists)). |
| `n_source_records`, `source_record_ids` | How many raw records were merged into this row, and their IDs in each source. |
| `n_dec_documents`, `n_pdfs_located`, `dec_document_ids` | How many documents are linked, how many have a PDF, and their IDs. |
| `description` | The project description, from the best available source. |

### Documents table (`usaid_documents`)

| Column | Meaning |
|---|---|
| `doc_id` | The document's ID in USAID's library, e.g. `PN-AAD-291` or `PA00ZVP7`. |
| `title`, `title_english` | The title, and an English translation if the original wasn't in English. |
| `year`, `doc_type`, `country` | When it was published, what kind of document it is, and where it's about. |
| `project_uids` | The project(s) in this database it belongs to. |
| `abstract` | A summary of the document, where one exists. |
| `pdf_best_url` | **The link to use to open the PDF.** |
| `pdf_wayback_url`, `pdf_aiddata_url` | The individual archived copies (Internet Archive, AidData). |
| `pdf_official_url` | The old USAID address. It no longer works and is kept only for reference. |

### Countries table (`usaid_by_country`)

| Column | Meaning |
|---|---|
| `n_projects` | Projects linked to the country. |
| `amount_usd_single_country_projects` | Total funding of projects that are in **this country only**. |
| `n_multi_country_projects` | Projects that also cover other countries. Their money isn't included in the total above, because it can't be divided fairly between countries. |
| `first_year`, `last_year` | The years covered. |
| `historical_summary_obligations_usd` | The country's total from the historical table (mostly 1949–1998). **Don't add it to the project total**: the two overlap for the years both cover. |

### Historical country totals (`usaid_historical_country_totals`)

| Column | Meaning |
|---|---|
| `country`, `iso3` | Country |
| `fiscal_year` | U.S. fiscal year |
| `program` | Type of aid as recorded, e.g. "USAID Grants", "USAID Loans", "ESF" (Economic Support Fund), "Title II" (food aid) |
| `obligations_usd`, `disbursements_usd` | Money committed and paid out that year |

---

## 6. How to read the numbers (important)

### Dollar amounts
- **Safe to add up.** The headline amount (`project_amount_usd`) uses **one** source per project, and only the sources designed to be summed:
  1. ForeignAssistance.gov **obligations** (mainly from 2001)
  2. AidData / OECD **commitments** (up to 2000)
  3. ForeignAssistance.gov **disbursements**, when there's no obligation figure
- **USAspending and IATI figures are for reference only.** They're kept in their own columns, but they're never counted in totals. Both repeat money that ForeignAssistance.gov already records, in a form that can't be matched one-to-one.
- **"Obligated" vs. "disbursed":** *obligated* or *committed* money was legally promised. *Disbursed* or *spent* money was actually paid out. They often differ.
- **Nominal dollars:** amounts are in the dollars of their own year and are **not adjusted for inflation.** $1 million in 1975 was worth far more than $1 million in 2020.
- **Missing amounts don't mean zero.** Many older projects are known only from their documents, which carry no dollar figure. For country totals in early years, use the historical table instead.
- **Totals for a country** in the Countries tab count only projects in that one country. Regional and multi-country programs are counted separately.
- **Historical totals and project totals overlap** for 1973–1998. Use one or the other for a given year, never both.

### Beneficiaries are text-mined
No public dataset records who USAID projects helped in a structured way. The beneficiary columns are produced **automatically by scanning project titles, descriptions and document summaries** for phrases such as "smallholder farmers", "refugees" or "12,000 households". So:
- they show what a project *says* it targeted, not verified results;
- some mentions will be missed, and a few will be misread;
- always check the original description or document before relying on a figure.

### Dates
U.S. government **fiscal years** run from October 1 to September 30. Fiscal year 2010 began on October 1, 2009.

---

## 7. Downloading the whole database

| What | Where | Best for |
|---|---|---|
| Spreadsheet files (`.csv.gz`, `.csv`) | [`results/`](results/) folder | Excel, Google Sheets, R, Stata. To unzip a `.gz` file, double-click it on Mac or Windows. |
| Parquet files (`.parquet`) | [`results/`](results/) folder | Python (pandas), R (arrow), DuckDB. Smaller and faster than CSV. |
| Everything in one zip, including a ready-to-query DuckDB database file | [Releases](../../releases) | Researchers who want a fixed, dated version to cite |
| The build report: counts, totals by decade and country, checks | [`results/REPORT.md`](results/REPORT.md) | A quick overview |

**Check that a file hasn't been altered:** every data file in `results/` is listed with its SHA-256 fingerprint in [`results/SHA256SUMS`](results/SHA256SUMS). After downloading, open a terminal in the folder and run `shasum -a 256 -c SHA256SUMS` (Mac) or `sha256sum -c SHA256SUMS` (Linux). Every line should say `OK`.

**Tip for Excel users:** the full projects and documents files have more than 100,000 rows, and very old versions of Excel can't open them. If that happens, filter on the website first and download just what you need, or open the file in Google Sheets.

---

## 8. Where the data comes from

| Source | What it contributes | Years |
|---|---|---|
| **[ForeignAssistance.gov](https://foreignassistance.gov/data)**, the U.S. government's official foreign aid data site (with a [February 2025 public mirror](https://foreignassistance.andrewheiss.com/) as backup) | Activities, dollar amounts, partners, award numbers, and historical country totals | Projects mainly from 2001; country totals from 1949 |
| **[AidData Core Research Release 3.1](https://www.aiddata.org/data/aiddata-core-research-release-level-1-3-1)** (William & Mary), built from OECD reporting | Older projects with titles, descriptions and committed amounts | 1973–2000 (used up to 2000) |
| **[USAspending.gov](https://www.usaspending.gov/)** | USAID contracts and grants, with recipients and place of performance | 2008 onward |
| **USAID's [IATI](https://iatistandard.org/) data**, through [d-portal](http://d-portal.org/) | Activity identifiers, descriptions and budgets | Mostly 2010s |
| **USAID's DEC library metadata**, from a [2014 public extract](https://github.com/USAID/USAID-DEC) | ~70,000 documents with project numbers and contracts | 1947–1989 |
| **[AidData's archive of USAID evaluations](https://usaid-archive.aiddata.org/)** | ~5,000 evaluation reports, with PDFs | 2000–2023 |
| **[Internet Archive Wayback Machine](https://web.archive.org/)** | Archived copies of USAID PDFs | All years |

The underlying records are U.S. government works in the public domain. The AidData datasets are published by AidData for research use. Please credit them as well (see [section 12](#12-how-to-cite)).

---

### Page-load count

Each page, the app and every static page, loads one small image from [hits.sh](https://hits.sh/), an open-source hit
counter ([github.com/silentsoft/hits](https://github.com/silentsoft/hits)), at the very bottom of the page. Each
load of the image adds one to this site's count, and the image shows the site's running total. It counts page loads,
not people, and bots are included; it loads with the page, so every page load is counted. Like any image request, it sends hits.sh the visitor's IP address and browser details; the image is
requested without a referrer. The site sets no cookies and runs no analytics script. The per-day counts are public
at https://hits.sh/yobiebenjamin.github.io/usaid-project-master/. The counter is set in `site.config.json` (`hits`);
an empty value removes the image and `https://hits.sh` from the Content-Security-Policy.

## 9. Known problems, limitations and risks

Read this before publishing anything based on these numbers. Figures quoted below are from the latest
build report ([`results/REPORT.md`](results/REPORT.md)) and change slightly from build to build.

### 9.1 Coverage gaps
- **11% of projects have no dollar amount** (about 14,400 of 135,601). Most are older projects known only from
  their documents. A missing amount is *unknown*, not zero, and these projects are absent from every dollar total.
- **About 46,000 projects carry only reference amounts** (from USAspending or IATI). Those amounts are shown in
  their own columns but are **not** in `project_amount_usd` or in any total, because they repeat money already
  recorded by ForeignAssistance.gov in a form that cannot be matched line by line. Consequence: the headline total
  (about $583 billion) is a **floor**, not a complete sum of everything USAID spent.
- **About 20% of projects have no known year** (about 27,400). They are missing from year and decade filters and
  from the "by decade" table.
- **About 6,500 projects have no country**, and about $43 billion sits in "World" or regional programs that cannot
  be assigned to a single country. Country totals therefore understate what reached each country.
- **Project detail before 1973** survives only as documents (no dollar figures) and as country-by-year totals in
  the historical table.
- **1990s documents**: no public bulk copy survives of the DEC catalog for 1990–1999, or of non-evaluation
  documents after 1999. Projects from those years are covered through ForeignAssistance.gov and AidData, but their
  documents are often not linked. Larger rescue efforts such as [DECfinder](https://decfinder.devme.ai/dec/) hold
  more documents but offer no bulk download.
- **After September 2024 there is no official data release.** ForeignAssistance.gov's last update was
  2024-09-26, so FY2025 activity — including the 2025 terminations — is incomplete or missing, and amounts for
  projects active in 2025 are obligations as last reported, not final figures.
- **USAspending downloads are incomplete**: its download service refuses many automated requests; the latest
  build was missing at least one file. These are reference-only figures, so totals are unaffected, but recipient
  and place-of-performance detail is thinner for later years.
- **Classified or restricted programs** were never published and are absent.

### 9.2 Matching and deduplication risks
- Records from different sources are joined on shared identifiers (legacy project numbers, award numbers,
  activity IDs). About **1,700 links were made by fuzzy matching** of titles and countries; a small share of
  these will be wrong (two different projects joined, or one project's documents attached to another).
- **363 identifiers were deliberately not merged** because they are shared by too many unrelated records (for
  example umbrella contracts used across countries). Projects under such umbrellas may appear as several rows.
- The same real-world project can still appear as **two rows** when its sources share no identifier. Because each
  row takes its amount from one source, and AidData records are used only up to 2000 while ForeignAssistance.gov
  covers 2001 onward, double counting in totals is limited but not impossible.
- Country names are standardized to ISO codes automatically; historical names (e.g. Zaire, Yugoslavia) and
  regional labels are mapped as well as the converter allows, and a few may be wrong.

### 9.3 Interpretation risks
- **Obligations are not spending.** Most amounts are obligations or commitments (money promised), not
  disbursements (money paid). Terminated awards may have been paid far less than obligated.
- **Nominal dollars.** Nothing is adjusted for inflation; comparing decades needs a deflator.
- **Beneficiary fields are text-mined** with pattern matching (about 34,500 projects have them). They record what
  a description *says*, not verified results; some are missed and a few misread.
- **Historical country totals and project amounts overlap for 1973–1998.** Use one or the other for a given year.
- The build's validation checks plausibility (record counts, totals in expected ranges, file integrity). It does
  **not** verify each record against the original.

### 9.4 Reproducibility and maintenance risks
- Counts change between builds when a source is temporarily unavailable (e.g. 131,571 projects in one build,
  135,601 in a later one). For a citable fixed version, use a dated file from [Releases](../../releases).
- Some sources are third-party mirrors (the February 2025 ForeignAssistance.gov mirror, AidData's servers, the
  Internet Archive). If they disappear, a rebuild will lose that material; the published files keep it.
- **PDF links** point to archived copies (Internet Archive, AidData). They can be slow, and a document can be
  listed without a working PDF.
- **The website is heavy**: it loads a ~34 MB database engine plus ~20 MB of data into the browser. On a phone
  or slow connection the first load can take a minute; downloads are the better route for large analyses.
- This is an **independent project, not an official U.S. government product**, provided without warranty. Errors
  are possible; check important figures against the original source linked from each record.

If you find an error or know of another public source, please [open an issue](../../issues).

---

## 10. Frequently asked questions

**Is this official?**
No. It's an independent, open reconstruction from official and academic public data. Every row says which sources it came from, so you can check the original.

**Why do two sources give different amounts for the same project?**
They measure different things (promised money vs. paid money), at different times, under different rules. We keep each figure in its own column and use only one for the headline.

**Why does a project show "reference only" instead of an amount?**
It's known only from USAspending or IATI. Those figures are shown, but they aren't added into totals, to avoid counting the same money twice.

**Why can't I find a project I know existed?**
Try searching for its project or award number, another spelling, or the country alone. Very old projects may only be listed under the title of their main document. Some projects aren't in any surviving source.

**Why does one project row have several countries?**
Regional programs work across several countries, and sources sometimes record them differently.

**Can someone tamper with or delete this archive?**
Only the owner can change this repository. The public can read, download and copy it, but can't change it. The main branch and the release tags are protected so they can't be rewritten or deleted. The website runs entirely from files in this repository, with no outside servers. Independent copies are kept in [Software Heritage](https://archive.softwareheritage.org/browse/origin/?origin_url=https://github.com/YobieBenjamin/usaid-project-master) and the [Internet Archive](https://web.archive.org/web/*/yobiebenjamin.github.io/usaid-project-master*), so the archive survives even if this site doesn't.

**Is my search private?**
Yes. The search runs entirely inside your own browser. Your searches aren't sent to any server. Each page does load one page-load counter image from hits.sh, which receives your IP address like any image request (see “Page-load count” above).

**How often is it updated?**
Whenever the build is re-run. Each run is published as a dated [Release](../../releases), so research can cite a fixed version.

**Can I reuse the data?**
Yes, freely. Please cite it (below) and the original sources.

**I found a mistake.**
Please [open an issue](../../issues) with the `project_uid` and what's wrong.

---

## 11. Glossary

| Term | Meaning |
|---|---|
| **USAID** | U.S. Agency for International Development, the main U.S. foreign aid agency from 1961 until 2025. Earlier figures come from its predecessor agencies. |
| **DEC** | Development Experience Clearinghouse, USAID's online library of project documents, taken offline in 2025. |
| **Obligation / commitment** | Money formally promised to a project. |
| **Disbursement / outlay / spend** | Money actually paid out. |
| **Fiscal year (FY)** | The U.S. government's budget year, October 1 to September 30. It's named after the year it ends in. |
| **ESF** | Economic Support Fund, U.S. economic aid for countries of strategic importance. |
| **Title II** | U.S. food aid under the Food for Peace law (P.L. 480). |
| **Implementing partner** | The organization that carried out the work: an NGO, company, university, UN agency or government. |
| **Award number** | The ID of a contract, grant or cooperative agreement. |
| **Legacy project number** | USAID's older project numbering, `###-####`. The first three digits usually indicate the country or office. |
| **ISO3** | Standard three-letter country code (KEN = Kenya). |
| **OECD CRS** | The Creditor Reporting System, where donor countries report their aid to the OECD. |
| **IATI** | International Aid Transparency Initiative, an international standard for publishing aid data. |
| **Parquet / CSV** | File formats for tables. CSV opens in any spreadsheet program; Parquet is compressed and faster for analysis software. |
| **Nominal dollars** | Dollars as recorded at the time, not adjusted for inflation. |

---

## 12. How to cite

> Benjamin, Y. (2026). *USAID Project Master Database* [Data set and software]. https://github.com/YobieBenjamin/usaid-project-master (Release `data-YYYY-MM-DD-HHMM`).

Please also credit the underlying sources, especially:
- AidData (2017). *AidDataCore_ResearchRelease_Level1_v3.1*. Williamsburg, VA: AidData at William & Mary.
- U.S. Department of State / USAID, *ForeignAssistance.gov*; U.S. Department of the Treasury, *USAspending.gov*.

---

## 13. For developers and data specialists

### Rebuild everything with one command
```bash
git clone https://github.com/YobieBenjamin/usaid-project-master
cd usaid-project-master
./run.sh                 # downloads every source, builds output/, validates (≈ 5–10 GB, 40–120 min)
./run.sh --publish       # same, then pushes results/ and a GitHub Release (needs the gh CLI for the Release)
./run.sh --selftest      # offline check of the matching rules, a few seconds
```
You need Python 3.9+. Pinned releases are tagged (e.g. `v1.0`); check one out with `git checkout v1.0` to reproduce a specific version. `run.sh` creates its own virtual environment. You can also run the build on GitHub's servers: **Actions → Build USAID project master → Run workflow**. Downloads are cached between runs, interrupted downloads resume, and each run's log is written to the `ci-logs` branch.

Options:
```
--fa-file PATH              use a local ForeignAssistance.gov CSV or zip
--skip-fa | --skip-aiddata31 | --skip-usaspending | --skip-iati | --skip-aiddata-dec | --skip-wayback
--aiddata31-until YEAR      AidData/CRS records up to this year (default 2000)
--usaspending-from FY       first USAspending fiscal year (default 2008)
--no-fuzzy                  match on identifiers only
--all-agencies              keep non-USAID ForeignAssistance.gov activities too
--download-pdfs none|linked|all   --max-pdfs N   --workers N
```
Set `USAID_DATA_DIR` and `USAID_OUTPUT_DIR` to put downloads and outputs somewhere else, such as an external drive.

### Static pages for search engines and AI assistants
The explorer is a JavaScript app, which crawlers and AI assistants read poorly, so a static layer is generated
from `results/` ([`findability_pages.py`](findability_pages.py), renderer [`findability.py`](findability.py)); nothing
in it is written by hand. It is regenerated by `publish.sh` and by the workflow **Static pages for search engines
and AI assistants** whenever `results/` or the generator changes (no data rebuild needed).

| pages | URL | JSON |
|---|---|---|
| hub with key figures | `usaid/` | `api/index.json` |
| country or region (5 projects or more) | `usaid/country/<country>/` | `api/country/<country>.json` |
| sector or category as reported by the sources (50 projects or more, with a dollar amount; USAspending product/service categories are labelled as such) | `usaid/sector/<sector>/` | `api/sector/<sector>.json` |
| projects by the fiscal year they start (the country table adds up to the year's total) | `usaid/year/<year>/` | `api/year/<year>.json` |
| implementing partner (25 projects or more and $100M or more; vendor numbers and generic or undisclosed names left out; spellings that differ in case, punctuation, a trailing acronym or a legal suffix such as Inc. or LLC merged; a short alias table in `findability_pages.py` merges a few more, e.g. a division or a full legal name, and cross-links renamed or separately registered names such as Abt Associates and Abt Global) | `usaid/partner/<partner>/` | `api/partner/<partner>.json` |
| methodology | `usaid/methodology/` | `api/methodology.json` |

Each page works without JavaScript and has one H1, a summary sentence from neutral templates (no judgment words),
figures, an inline SVG chart, sources, related pages, the date of the data, a citation line and a deep link into
the explorer; the head has a unique title and description, a canonical URL, Open Graph and Twitter tags with a
generated share image, and JSON-LD (`BreadcrumbList` everywhere, schema.org `Dataset` on the data pages and the
explorer's home, for Google Dataset Search). Crawl files: `sitemap.xml` (sitemap index, `lastmod` = date of the
data), `robots.txt` (every crawler allowed, AI crawlers named), `llms.txt` and `llms-full.txt` (key figures, how to
cite, URL patterns), `CITATION.cff`. `findability-manifest.txt` lists the SHA-256 of every generated file and is
signed with a build-provenance attestation.

- **Base URL**: `base_url` in [`site.config.json`](site.config.json), the one place to change for a custom domain
  (canonical URLs, sitemaps and llms.txt follow and a `CNAME` file is written on the next generation).
- **Google and Bing**: the owner's public verification tokens are in `site.config.json`; the generator writes
  `google4b4aac9a83330270.html` and `BingSiteAuth.xml` at the site root and the meta tags on the home page
  (committed copies serve them before the first generation). Then: Verify in Google Search Console (URL-prefix
  property) and Bing Webmaster Tools, and submit `sitemap.xml` in both.
- **IndexNow**: after each change the workflow sends the changed URLs to `api.indexnow.org` (Bing, and through it
  DuckDuckGo and others); the key is public by design; a failed ping only warns.
- **Host root**: crawlers read `robots.txt` and `llms.txt` at the root of the host; on a GitHub Pages project site
  that root is the owner's `<user>.github.io` repository (everything is allowed there by default).

Country and year figures are project amounts (one basis per project, nominal dollars). The file
`usaid_historical_country_totals` is not used for them: it holds the ForeignAssistance.gov rows that could not be
attributed to a project, a residual rather than a country's total obligations.

Run locally: `python3 findability_pages.py`, `python3 findability.py check .`, `python3 tests/findability_test.py`.

### How records are matched and deduplicated
1. **Documents** are merged across sources on their normalized DEC ID, so `PN-AAD-291` and `PNAAD291` count as the same document.
2. Each source is **combined into one record per activity or award** (ForeignAssistance.gov Activity ID, USAspending award key, AidData donor project ID or title + recipient, IATI identifier).
3. **ForeignAssistance.gov summary rows**, meaning activities with no identifier spread over 15 or more countries (e.g. "USAID Grants 1949–1998"), are moved into `usaid_historical_country_totals`, one row per country, year and program.
   **Names keep their commas.** A country name such as "Korea, Democratic Republic of" or "Palestine, State of" stays whole and maps to its country (`places.py`, then country_converter); a value is split at a comma only when it is not one place and every part is a recognized place ("Kenya, Uganda"). Partner and sector names are never split at commas. The validation fails if a fragment such as "Republic of" or "FYR" appears as a location.
4. **Shared identifiers join records into one project.** That means a legacy project number (`388-0018` = `3880018`) or a normalized award number shared across any of the sources. IATI's `US-GOV-1-` prefix is removed before matching. A DEC document that names exactly one project number also links its contract numbers to that project.
5. **Guards against wrong merges:**
   - An identifier attached to more than 25 differently-titled activities is treated as an umbrella number and never used to merge (these are listed in `hub_identifiers_not_merged.csv`).
   - A contract seen with more than one project number is never used to merge either.
   - A document that cites several projects links to each of them, but doesn't merge them.
   - USAspending task orders join their parent award only when that award is itself a matched, non-umbrella project.
6. **Duplicates within one source** that have no identifier are merged when they share a name, country and start date.
7. **Cautious fuzzy matching.** A project known only from documents can be linked to an activity that has no identifier, but only when they have the same country code, years within ±3 of each other, and a title similarity score of at least 92. These are marked `fuzzy_title_country_years`; turn them off with `--no-fuzzy`.
8. **Beneficiaries** are found by matching phrases against the titles, descriptions and abstracts. The patterns are listed in `BENEFICIARY_GROUPS` in `usaid_pipeline.py`.

### Validation (every run)
- An offline self-test on synthetic data checks every matching rule, the amount rule and the separation of historical summary rows.
- After the build, the pipeline checks that:
  - each `project_uid` is unique, and so is each `doc_id`;
  - every source record lands in exactly one project, and the counts add up;
  - no document points to a project that doesn't exist;
  - the dollar totals add up.
- If any check fails, the run exits with an error and nothing is published.

### Querying with SQL
The website's **SQL** tab runs [DuckDB](https://duckdb.org/) in your browser. It has these tables:

| Table | What it holds |
|---|---|
| `projects` | The search index |
| `projects_full` | Every project column |
| `documents` | The document search index |
| `documents_full` | Every document column, including abstracts and all PDF links |
| `countries` | The country summary |
| `historical` | Historical country totals by year |

Examples:
```sql
-- Funding by decade (headline amounts only)
SELECT first_fiscal_year // 10 * 10 AS decade, count(*) AS projects,
       round(sum(project_amount_usd) / 1e9, 2) AS billions_usd
FROM projects GROUP BY 1 ORDER BY 1;

-- Every project mentioning malaria, largest first
SELECT project_title, countries, project_amount_usd, first_fiscal_year
FROM projects WHERE _q LIKE '%malaria%' ORDER BY project_amount_usd DESC;

-- Projects in a country, by ISO3 code
SELECT * FROM projects_full WHERE list_contains(string_split(country_iso3, '|'), 'ETH');

-- Historical totals for one country by decade
SELECT fiscal_year // 10 * 10 AS decade, round(sum(obligations_usd) / 1e9, 2) AS billions
FROM historical WHERE iso3 = 'IND' GROUP BY 1 ORDER BY 1;
```
The same queries work on your own computer with DuckDB, after replacing the table names:
```sql
SELECT * FROM 'results/usaid_projects.parquet' LIMIT 10;
```
In Python:
```python
import pandas as pd
projects = pd.read_parquet("https://yobiebenjamin.github.io/usaid-project-master/results/usaid_projects.parquet")
```

### Repository layout
```
run.sh                      one-command entry point (venv + dependencies + pipeline)
usaid_pipeline.py           every stage: download → normalize → match → dedupe → validate → export → PDFs
publish.sh                  pushes results/ and creates a GitHub Release
index.html, site/           the search website (static; DuckDB-WASM served from site/duckdb and site/ext, no third-party servers)
site/src/app.js             website source (rebuild with `site/build.sh`, which also cache-busts index.html)
site/test_site.py           end-to-end browser test of the website
.github/workflows/          build (full pipeline on GitHub) and vendor-site-assets workflows
results/                    published data
```

### License
The code is under the MIT License (see [LICENSE](LICENSE)). The data comes from U.S. government works (public domain) and the cited research datasets.
