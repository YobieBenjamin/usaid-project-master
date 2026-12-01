// USAID Project Explorer — runs DuckDB (WASM) in the browser over the published Parquet files.
import * as duckdb from "@duckdb/duckdb-wasm";

const DUCKDB_VERSION = "1.32.0";
// The engine is served from this site (site/duckdb), not a third-party CDN, so nothing outside
// this repository can change what runs in visitors' browsers.
const CDN = new URL("site/duckdb/", location.href).href;
const params = new URLSearchParams(location.search);
// Data always comes from this site's own results/ folder. (An earlier "?data=" link option was
// removed: it let anyone craft a link on this domain that displayed someone else's files.)
const DATA = new URL("./results/", location.href).href;
const PAGE = 50;

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (v) => (typeof v === "bigint" ? Number(v) : v);
const usd = (v) => {
  v = num(v);
  if (!v) return "—";
  if (Math.abs(v) >= 1e9) return "$" + (v / 1e9).toFixed(2) + "B";
  if (Math.abs(v) >= 1e6) return "$" + (v / 1e6).toFixed(1) + "M";
  if (Math.abs(v) >= 1e3) return "$" + Math.round(v / 1e3) + "K";
  return "$" + Math.round(v);
};
const split = (s) => String(s || "").split("|").filter(Boolean);
// DATE columns arrive from Arrow as epoch milliseconds (or Date objects); show them as YYYY-MM-DD.
const day = (v) => {
  if (v === null || v === undefined || v === "") return "";
  if (v instanceof Date) return v.toISOString().slice(0, 10);
  if (typeof v === "number" || typeof v === "bigint") return new Date(Number(v)).toISOString().slice(0, 10);
  return String(v).slice(0, 10);
};

let db, conn;
const state = { tab: "projects", p: {}, d: {}, ppage: 0, dpage: 0 };

// ------------------------------------------------------------------ boot
async function boot() {
  setStatus("Loading the database engine…");
  const bundles = {
    mvp: { mainModule: CDN + "duckdb-mvp.wasm", mainWorker: CDN + "duckdb-browser-mvp.worker.js" },
    eh: { mainModule: CDN + "duckdb-eh.wasm", mainWorker: CDN + "duckdb-browser-eh.worker.js" },
  };
  const bundle = await duckdb.selectBundle(bundles);
  const workerUrl = URL.createObjectURL(new Blob([`importScripts("${bundle.mainWorker}");`], { type: "text/javascript" }));
  db = new duckdb.AsyncDuckDB(new duckdb.ConsoleLogger(duckdb.LogLevel.WARNING), new Worker(workerUrl));
  await db.instantiate(bundle.mainModule, bundle.pthreadWorker);
  URL.revokeObjectURL(workerUrl);
  conn = await db.connect();
  // Prefer the extension copies served with this site; fall back to extensions.duckdb.org.
  try {
    const [{ v }] = (await conn.query("SELECT version() AS v")).toArray().map((r) => r.toJSON());
    const plat = bundle.mainModule.includes("-eh") ? "wasm_eh" : "wasm_mvp";
    const ext = new URL("site/ext", location.href).href;
    const head = await fetch(`${ext}/${v}/${plat}/parquet.duckdb_extension.wasm`, { method: "HEAD" });
    if (head.ok) await conn.query(`SET custom_extension_repository = '${ext}'`);
  } catch { /* use the default repository */ }

  // One request per file (many small range reads are slow over the internet).
  setStatus("Downloading the search index…");
  const progress = {};
  const tick = () => {
    const got = Object.values(progress).reduce((a, p) => a + p.got, 0);
    const tot = Object.values(progress).reduce((a, p) => a + (p.total || 0), 0);
    setStatus(`Downloading the search index… ${(got / 1e6).toFixed(1)}${tot ? " of " + (tot / 1e6).toFixed(1) : ""} MB`);
  };
  await Promise.all(["usaid_projects_search", "usaid_documents_search", "usaid_by_country"]
    .map((f) => loadFile(f, progress, tick)));
  await conn.query(`CREATE TABLE projects AS SELECT *,
      lower(concat_ws(' ', project_uid, project_title, description, countries, country_iso3, implementing_partners,
                      sectors, legacy_project_numbers, award_and_activity_numbers, beneficiary_groups_extracted)) AS _q
    FROM read_parquet('usaid_projects_search.parquet')`);
  await conn.query(`CREATE TABLE documents AS SELECT *,
      lower(concat_ws(' ', doc_id, title, country, institution, doc_type, legacy_project_numbers, contract_grant_numbers)) AS _q
    FROM read_parquet('usaid_documents_search.parquet')`);
  await conn.query(`CREATE TABLE countries AS SELECT * FROM read_parquet('usaid_by_country.parquet')`);

  await fillFilters();
  await loadStats();
  readHash();
  setStatus("");
  $("#app").classList.remove("loading");
  show(state.tab);
}

async function loadFile(name, progress = {}, tick = () => {}) {
  const r = await fetch(DATA + name + ".parquet");
  if (!r.ok) throw new Error(`${name}.parquet: HTTP ${r.status}`);
  const total = +r.headers.get("content-length") || 0;
  progress[name] = { got: 0, total };
  const reader = r.body.getReader(), parts = [];
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    parts.push(value);
    progress[name].got += value.length;
    tick();
  }
  const buf = new Uint8Array(progress[name].got);
  let o = 0;
  for (const p of parts) { buf.set(p, o); o += p.length; }
  await db.registerFileBuffer(name + ".parquet", buf);
}

// Full tables are fetched the first time they are needed (detail view, full CSV, SQL).
const FULL = {
  projects_full: "usaid_projects", documents_full: "usaid_documents", historical: "usaid_historical_country_totals",
};
const loaded = {};
async function ensure(view) {
  if (!loaded[view]) {
    loaded[view] = (async () => {
      const prev = $("#status").textContent;
      const progress = {};
      await loadFile(FULL[view], progress, () =>
        setStatus(`Loading ${view.replace("_", " ")}… ${(progress[FULL[view]].got / 1e6).toFixed(1)} MB`));
      await conn.query(`CREATE OR REPLACE VIEW ${view} AS SELECT * FROM read_parquet('${FULL[view]}.parquet')`);
      setStatus(prev && !$("#app").classList.contains("loading") ? "" : prev);
    })().catch((e) => { delete loaded[view]; throw e; });
  }
  return loaded[view];
}

function setStatus(msg, err = false) {
  const el = $("#status");
  el.textContent = msg;
  el.className = err ? "status error" : "status";
  el.hidden = !msg;
}

async function q(sql, args = []) {
  if (!args.length) return (await conn.query(sql)).toArray().map((r) => r.toJSON());
  const st = await conn.prepare(sql);
  try {
    return (await st.query(...args)).toArray().map((r) => r.toJSON());
  } finally {
    await st.close();
  }
}

async function loadStats() {
  const [p] = await q(`SELECT count(*) n, sum(project_amount_usd) amt, min(first_fiscal_year) y0, max(last_fiscal_year) y1,
                          count(*) FILTER (WHERE countries <> '') nc FROM projects`);
  const [d] = await q(`SELECT count(*) n, count(*) FILTER (WHERE pdf_best_url <> '') pdf FROM documents`);
  const [c] = await q(`SELECT count(*) FILTER (WHERE iso3 <> '') n FROM countries`);
  $("#stats").innerHTML = `
    <div><b>${num(p.n).toLocaleString()}</b><span>projects</span></div>
    <div><b>${usd(p.amt)}</b><span>tracked funding (nominal)</span></div>
    <div><b>${num(c.n).toLocaleString()}</b><span>countries</span></div>
    <div><b>${num(d.n).toLocaleString()}</b><span>documents</span></div>
    <div><b>${num(d.pdf).toLocaleString()}</b><span>PDFs located</span></div>`;
  try {
    const s = await (await fetch(DATA + "stats.json")).json();
    $("#built").textContent = s.generated || "";
  } catch { /* optional */ }
}

async function fillFilters() {
  const cs = await q(`SELECT country, iso3, n_projects FROM countries WHERE country <> '' ORDER BY country`);
  for (const sel of ["#p-country", "#d-country"]) {
    $(sel).innerHTML = `<option value="">All countries &amp; regions</option>` +
      cs.map((c) => `<option value="${esc(c.iso3 || c.country)}">${esc(c.country)} (${num(c.n_projects).toLocaleString()})</option>`).join("");
  }
  const srcs = await q(`SELECT DISTINCT unnest(string_split(sources, '|')) s FROM projects WHERE sources <> '' ORDER BY 1`);
  $("#p-source").innerHTML = `<option value="">Any source</option>` + srcs.map((r) => `<option>${esc(r.s)}</option>`).join("");
  const bg = await q(`SELECT g, count(*) n FROM (SELECT unnest(string_split(beneficiary_groups_extracted, '|')) g FROM projects)
                      WHERE g <> '' GROUP BY 1 ORDER BY 2 DESC`);
  $("#p-benef").innerHTML = `<option value="">Any beneficiary group</option>` +
    bg.map((r) => `<option value="${esc(r.g)}">${esc(r.g)} (${num(r.n).toLocaleString()})</option>`).join("");
  const dt = await q(`SELECT doc_type, count(*) n FROM documents WHERE doc_type <> '' GROUP BY 1 ORDER BY 2 DESC LIMIT 60`);
  $("#d-type").innerHTML = `<option value="">Any document type</option>` +
    dt.map((r) => `<option>${esc(r.doc_type)}</option>`).join("");
}

// ------------------------------------------------------------------ projects
function projectWhere() {
  const f = state.p, w = [], a = [];
  for (const t of (f.q || "").toLowerCase().split(/\s+/).filter(Boolean)) { w.push("_q LIKE ?"); a.push("%" + t + "%"); }
  if (f.country) {
    w.push(f.country.length === 3 && /^[A-Z]{3}$/.test(f.country)
      ? "list_contains(string_split(country_iso3, '|'), ?)" : "list_contains(string_split(countries, '|'), ?)");
    a.push(f.country);
  }
  if (f.y0) { w.push("coalesce(last_fiscal_year, try_cast(left(coverage_end, 4) AS INT)) >= ?"); a.push(+f.y0); }
  if (f.y1) { w.push("coalesce(first_fiscal_year, try_cast(left(coverage_start, 4) AS INT)) <= ?"); a.push(+f.y1); }
  if (f.min) { w.push("project_amount_usd >= ?"); a.push(+f.min); }
  if (f.source) { w.push("list_contains(string_split(sources, '|'), ?)"); a.push(f.source); }
  if (f.benef) { w.push("list_contains(string_split(beneficiary_groups_extracted, '|'), ?)"); a.push(f.benef); }
  if (f.docs) w.push("n_dec_documents > 0");
  if (f.money) w.push("project_amount_usd > 0");
  return { where: w.length ? "WHERE " + w.join(" AND ") : "", args: a };
}
const ORDERS = {
  amount: "project_amount_usd DESC NULLS LAST", year: "coalesce(first_fiscal_year, 9999), project_title",
  recent: "coalesce(last_fiscal_year, 0) DESC, project_title", title: "project_title", docs: "n_dec_documents DESC",
};

async function runProjects() {
  readForm("p");
  writeHash();
  const { where, args } = projectWhere();
  const order = ORDERS[state.p.sort] || ORDERS.amount;
  const [tot] = await q(`SELECT count(*) n, sum(project_amount_usd) amt,
      count(*) FILTER (WHERE countries LIKE '%|%') multi,
      sum(project_amount_usd) FILTER (WHERE countries NOT LIKE '%|%') single_amt FROM projects ${where}`, args);
  const rows = await q(`SELECT project_uid, project_title, countries, first_fiscal_year, last_fiscal_year, coverage_start,
      coverage_end, project_amount_usd, amount_basis, sources, n_dec_documents, n_pdfs_located, implementing_partners,
      beneficiary_groups_extracted FROM projects ${where} ORDER BY ${order} LIMIT ${PAGE} OFFSET ${state.ppage * PAGE}`, args);
  const n = num(tot.n);
  const multi = num(tot.multi);
  $("#p-summary").innerHTML = `${n.toLocaleString()} projects · ${usd(tot.amt)} total` +
    (state.p.country && multi ? ` <span class="muted small" title="Projects that span several countries are counted at their full value">` +
      `(${usd(tot.single_amt)} in single-country projects; ${multi.toLocaleString()} multi-country projects counted at full value)</span>` : "");
  $("#p-results").innerHTML = rows.length ? `
    <table><thead><tr><th>Project</th><th>Country</th><th>Years</th><th class="r">Amount</th><th class="r">Docs</th></tr></thead>
    <tbody>${rows.map((r) => `
      <tr data-uid="${esc(r.project_uid)}" tabindex="0">
        <td><div class="t">${esc(r.project_title || "(untitled)")}</div>
            <div class="sub">${esc(split(r.implementing_partners).slice(0, 2).join(" · "))}</div>
            <div class="chips">${split(r.beneficiary_groups_extracted).slice(0, 4).map((g) => `<span class="chip">${esc(g)}</span>`).join("")}</div></td>
        <td>${esc(split(r.countries).slice(0, 3).join(", "))}${split(r.countries).length > 3 ? "…" : ""}</td>
        <td class="nw">${esc(years(r))}</td>
        <td class="r nw" title="${esc(r.amount_basis)}">${usd(r.project_amount_usd)}</td>
        <td class="r">${num(r.n_dec_documents) || ""}${num(r.n_pdfs_located) ? ` <span class="pdf">PDF</span>` : ""}</td>
      </tr>`).join("")}</tbody></table>` : `<p class="empty">No projects match. Try fewer words or wider filters.</p>`;
  pager("#p-pager", n, state.ppage, (p) => { state.ppage = p; runProjects(); });
  $$("#p-results tr[data-uid]").forEach((tr) => {
    tr.onclick = () => openProject(tr.dataset.uid);
    tr.onkeydown = (e) => e.key === "Enter" && openProject(tr.dataset.uid);
  });
}

function years(r) {
  const a = num(r.first_fiscal_year) || day(r.coverage_start).slice(0, 4);
  const b = num(r.last_fiscal_year) || day(r.coverage_end).slice(0, 4);
  return a && b && a !== b ? `${a}–${b}` : a || b || "—";
}

async function openProject(uid) {
  const dlg = $("#detail");
  $("#detail-body").innerHTML = `<p class="muted">Loading project details…</p>`;
  dlg.showModal();
  await ensure("projects_full");
  setStatus("");
  const [p] = await q(`SELECT * FROM projects_full WHERE project_uid = ?`, [uid]);
  const docs = await q(`SELECT doc_id, title, year, doc_type, pdf_best_url FROM documents
                        WHERE list_contains(string_split(project_uids, '|'), ?) ORDER BY year NULLS LAST, doc_id`, [uid]);
  if (!p) { $("#detail-body").innerHTML = `<p>Not found.</p>`; return; }
  const amounts = Object.keys(p).filter((k) => k.endsWith("_usd") && k !== "project_amount_usd" && num(p[k]))
    .map((k) => `<tr><td>${esc(k.replace(/_usd$/, "").replace(/_/g, " "))}</td><td class="r">${usd(p[k])}</td></tr>`).join("");
  const field = (label, v) => (v || v === 0) && String(v) !== "" ? `<dt>${label}</dt><dd>${v}</dd>` : "";
  $("#detail-body").innerHTML = `
    <h2>${esc(p.project_title || "(untitled)")}</h2>
    <p class="muted">${esc(p.project_uid)} · <a href="#" id="d-link">copy link</a></p>
    <div class="big">${usd(p.project_amount_usd)} <span class="muted small">${esc(p.amount_basis)}</span></div>
    ${amounts ? `<table class="mini">${amounts}</table>` : ""}
    <dl>
      ${field("Countries", esc(split(p.countries).join(", ")))}
      ${field("Coverage", esc([day(p.coverage_start), day(p.coverage_end)].filter(Boolean).join(" → ")))}
      ${field("Activity dates", esc([day(p.activity_start), day(p.activity_end)].filter(Boolean).join(" → ")))}
      ${field("Fiscal years", esc([p.first_fiscal_year, p.last_fiscal_year].filter(Boolean).join("–")))}
      ${field("Beneficiary groups*", esc(split(p.beneficiary_groups_extracted).join(", ")))}
      ${field("Beneficiary counts*", esc(split(p.beneficiary_counts_extracted).join("; ")))}
      ${field("Partners", esc(split(p.implementing_partners).join("; ")))}
      ${field("Sectors", esc(split(p.sectors).join("; ")))}
      ${field("Legacy project no.", esc(p.legacy_project_numbers))}
      ${field("Award / activity IDs", esc(split(p.award_and_activity_numbers).join(", ")))}
      ${field("Sources", esc(split(p.sources).join("; ")))}
      ${field("Matched by", esc(split(p.match_method).join(", ")))}
      ${field("Description", esc(p.description))}
    </dl>
    <p class="note">* Beneficiary fields are text-mined from descriptions and document abstracts, not official statistics.</p>
    <h3>Documents (${docs.length})</h3>
    ${docs.length ? `<ul class="docs">${docs.map((d) => `<li><span class="muted">${esc(num(d.year) || "")}</span>
        ${d.pdf_best_url ? `<a href="${esc(d.pdf_best_url)}" target="_blank" rel="noopener">${esc(d.title || d.doc_id)}</a>` : esc(d.title || d.doc_id)}
        <span class="muted small">${esc(d.doc_id)} · ${esc(d.doc_type)}</span></li>`).join("")}</ul>` : `<p class="muted">No DEC documents linked.</p>`}`;
  $("#d-link").onclick = (e) => {
    e.preventDefault();
    navigator.clipboard?.writeText(location.href.split("#")[0] + "#project=" + encodeURIComponent(uid));
    e.target.textContent = "copied";
  };
}

// ------------------------------------------------------------------ documents
function docWhere() {
  const f = state.d, w = [], a = [];
  for (const t of (f.q || "").toLowerCase().split(/\s+/).filter(Boolean)) { w.push("_q LIKE ?"); a.push("%" + t + "%"); }
  if (f.country) { w.push(/^[A-Z]{3}$/.test(f.country) ? "country_iso3 = ?" : "country = ?"); a.push(f.country); }
  if (f.y0) { w.push("year >= ?"); a.push(+f.y0); }
  if (f.y1) { w.push("year <= ?"); a.push(+f.y1); }
  if (f.type) { w.push("doc_type = ?"); a.push(f.type); }
  if (f.pdf) w.push("pdf_best_url <> ''");
  return { where: w.length ? "WHERE " + w.join(" AND ") : "", args: a };
}

async function runDocs() {
  readForm("d");
  writeHash();
  const { where, args } = docWhere();
  const [tot] = await q(`SELECT count(*) n FROM documents ${where}`, args);
  const rows = await q(`SELECT doc_id, title, year, doc_type, country, project_uids, pdf_best_url, institution
                        FROM documents ${where} ORDER BY year NULLS LAST, doc_id LIMIT ${PAGE} OFFSET ${state.dpage * PAGE}`, args);
  const n = num(tot.n);
  $("#d-summary").textContent = `${n.toLocaleString()} documents`;
  $("#d-results").innerHTML = rows.length ? `
    <table><thead><tr><th>Year</th><th>Document</th><th>Country</th><th>Type</th><th></th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${esc(num(r.year) || "")}</td>
      <td><div class="t">${esc(r.title || r.doc_id)}</div><div class="sub">${esc(r.doc_id)} · ${esc(r.institution)}</div></td>
      <td>${esc(r.country)}</td><td class="small">${esc(r.doc_type)}</td>
      <td class="nw">${r.pdf_best_url ? `<a class="pdf" href="${esc(r.pdf_best_url)}" target="_blank" rel="noopener">PDF</a>` : ""}
        ${split(r.project_uids).slice(0, 1).map((u) => `<a href="#" data-uid="${esc(u)}" class="proj">project</a>`).join("")}</td></tr>`).join("")}
    </tbody></table>` : `<p class="empty">No documents match.</p>`;
  pager("#d-pager", n, state.dpage, (p) => { state.dpage = p; runDocs(); });
  $$("#d-results a.proj").forEach((a) => (a.onclick = (e) => { e.preventDefault(); openProject(a.dataset.uid); }));
}

// ------------------------------------------------------------------ countries
async function runCountries() {
  const rows = await q(`SELECT * FROM countries ORDER BY amount_usd_single_country_projects DESC NULLS LAST`);
  $("#c-results").innerHTML = `<table><thead><tr><th>Country / region</th><th>ISO3</th><th class="r">Projects</th>
    <th class="r">Funding (single-country projects)</th><th class="r">Multi-country</th><th class="r">Documents</th><th>Years</th>
    <th class="r" title="ForeignAssistance.gov historical summary rows, mostly 1949–1998; not included in project totals">Historical totals*</th></tr></thead><tbody>
    ${rows.map((r) => `<tr data-c="${esc(r.iso3 || r.country)}" tabindex="0"><td class="t">${esc(r.country)}</td><td>${esc(r.iso3)}</td>
      <td class="r">${num(r.n_projects).toLocaleString()}</td><td class="r">${usd(r.amount_usd_single_country_projects)}</td>
      <td class="r">${num(r.n_multi_country_projects).toLocaleString()}</td><td class="r">${num(r.n_dec_documents).toLocaleString()}</td>
      <td class="nw">${esc(num(r.first_year) || "")}–${esc(num(r.last_year) || "")}</td>
      <td class="r">${usd(r.historical_summary_obligations_usd)}</td></tr>`).join("")}</tbody></table>
    <p class="note">* Historical totals: country-level obligations from ForeignAssistance.gov's summary rows ("USAID Grants", "USAID Loans",
    "ESF", "Title II…"), mostly 1949–1998. They overlap the project amounts for those years, so they are shown separately and never added to them.
    Year-by-year detail is in the <code>historical</code> table (SQL tab) and <code>usaid_historical_country_totals.csv</code>.</p>`;
  $$("#c-results tr[data-c]").forEach((tr) => (tr.onclick = () => {
    $("#p-country").value = tr.dataset.c;
    state.ppage = 0;
    show("projects");
  }));
}

// ------------------------------------------------------------------ SQL
async function runSQL() {
  const sql = $("#sql").value.trim();
  if (!sql) return;
  $("#sql-out").innerHTML = `<p class="muted">Running…</p>`;
  try {
    for (const v of Object.keys(FULL)) if (new RegExp(`\\b${v}\\b`, "i").test(sql)) await ensure(v);
    setStatus("");
    const t0 = performance.now();
    const rows = await q(sql);
    state.sqlRows = rows;
    const cols = rows.length ? Object.keys(rows[0]) : [];
    $("#sql-out").innerHTML = `<p class="muted">${rows.length.toLocaleString()} rows · ${Math.round(performance.now() - t0)} ms
      ${rows.length ? `· <a href="#" id="sql-csv">download CSV</a>` : ""}</p>
      <div class="scroll"><table><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>
      ${rows.slice(0, 500).map((r) => `<tr>${cols.map((c) => `<td>${esc(DATE_COLS.test(c) && typeof r[c] === "number" ? day(r[c]) : fmtCell(r[c]))}</td>`).join("")}</tr>`).join("")}
      </tbody></table></div>${rows.length > 500 ? `<p class="muted">Showing the first 500 rows; the CSV has all of them.</p>` : ""}`;
    $("#sql-csv")?.addEventListener("click", (e) => { e.preventDefault(); saveCSV(rows, "usaid_query.csv"); });
  } catch (e) {
    $("#sql-out").innerHTML = `<p class="error">${esc(e.message)}</p>`;
  }
}
const fmtCell = (v) => (typeof v === "bigint" ? v.toString() : v instanceof Date ? v.toISOString().slice(0, 10) : v);
const DATE_COLS = /(_start|_end|_date)$/;

// ------------------------------------------------------------------ CSV export
function saveCSV(rows, name) {
  const cols = rows.length ? Object.keys(rows[0]).filter((c) => c !== "_q") : [];
  const cell = (v, c) => {
    v = DATE_COLS.test(c) && typeof v === "number" ? day(v) : fmtCell(v);
    if (v === null || v === undefined) return "";
    v = String(v);
    return /[",\n\r]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
  };
  const csv = [cols.join(","), ...rows.map((r) => cols.map((c) => cell(r[c], c)).join(","))].join("\r\n");
  const a = Object.assign(document.createElement("a"), {
    href: URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv" })), download: name,
  });
  document.body.appendChild(a);
  a.click();
  a.remove();
}

async function exportProjects(full) {
  const { where, args } = projectWhere();
  const btn = full ? $("#p-csv-full") : $("#p-csv");
  const label = btn.textContent;
  btn.textContent = "Preparing…";
  try {
    if (full) await ensure("projects_full");
    const rows = full
      ? await q(`SELECT f.* FROM projects_full f SEMI JOIN (SELECT project_uid FROM projects ${where}) s USING (project_uid)
                 ORDER BY f.project_amount_usd DESC NULLS LAST`, args)
      : await q(`SELECT * EXCLUDE (_q) FROM projects ${where} ORDER BY ${ORDERS[state.p.sort] || ORDERS.amount}`, args);
    saveCSV(rows, full ? "usaid_projects_full.csv" : "usaid_projects.csv");
  } finally {
    btn.textContent = label;
  }
}

async function exportDocs() {
  const { where, args } = docWhere();
  saveCSV(await q(`SELECT * EXCLUDE (_q) FROM documents ${where} ORDER BY year NULLS LAST, doc_id`, args), "usaid_documents.csv");
}

// ------------------------------------------------------------------ UI plumbing
function pager(sel, n, page, go) {
  const pages = Math.ceil(n / PAGE);
  $(sel).innerHTML = pages > 1 ? `<button ${page ? "" : "disabled"} data-p="${page - 1}">← Prev</button>
    <span>Page ${(page + 1).toLocaleString()} of ${pages.toLocaleString()}</span>
    <button ${page + 1 < pages ? "" : "disabled"} data-p="${page + 1}">Next →</button>` : "";
  $$(`${sel} button`).forEach((b) => (b.onclick = () => { go(+b.dataset.p); window.scrollTo({ top: 0, behavior: "smooth" }); }));
}

function readForm(prefix) {
  const f = {};
  $$(`[data-f^="${prefix}."]`).forEach((el) => {
    const k = el.dataset.f.split(".")[1];
    f[k] = el.type === "checkbox" ? (el.checked ? "1" : "") : el.value.trim();
  });
  state[prefix] = f;
}

function writeHash() {
  const h = new URLSearchParams({ tab: state.tab });
  const f = state.tab === "documents" ? state.d : state.p;
  for (const [k, v] of Object.entries(f)) if (v) h.set(k, v);
  history.replaceState(null, "", "#" + h.toString());
}

function readHash() {
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get("project")) setTimeout(() => openProject(h.get("project")), 0);
  state.tab = h.get("tab") || "projects";
  const prefix = state.tab === "documents" ? "d" : "p";
  for (const [k, v] of h) {
    const el = $(`[data-f="${prefix}.${k}"]`);
    if (el) el.type === "checkbox" ? (el.checked = !!v) : (el.value = v);
  }
}

function show(tab) {
  state.tab = tab;
  $$("nav button").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === tab));
  $$("section[data-tab]").forEach((s) => (s.hidden = s.dataset.tab !== tab));
  if (tab === "projects") runProjects();
  if (tab === "documents") runDocs();
  if (tab === "countries") runCountries();
  if (tab !== "projects" && tab !== "documents") history.replaceState(null, "", "#tab=" + tab);
}

function debounce(fn, ms = 250) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

function wire() {
  $$("nav button").forEach((b) => (b.onclick = () => show(b.dataset.tab)));
  const rp = debounce(() => { state.ppage = 0; runProjects(); });
  const rd = debounce(() => { state.dpage = 0; runDocs(); });
  $$('[data-f^="p."]').forEach((el) => el.addEventListener(el.tagName === "INPUT" && el.type !== "checkbox" ? "input" : "change", rp));
  $$('[data-f^="d."]').forEach((el) => el.addEventListener(el.tagName === "INPUT" && el.type !== "checkbox" ? "input" : "change", rd));
  $("#p-reset").onclick = () => { $$('[data-f^="p."]').forEach((el) => (el.type === "checkbox" ? (el.checked = false) : (el.value = el.dataset.default || ""))); rp(); };
  $("#p-csv").onclick = () => exportProjects(false);
  $("#p-csv-full").onclick = () => exportProjects(true);
  $("#d-csv").onclick = exportDocs;
  $("#sql-run").onclick = runSQL;
  $("#sql").addEventListener("keydown", (e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") runSQL(); });
  $$(".example").forEach((a) => (a.onclick = (e) => { e.preventDefault(); $("#sql").value = a.dataset.sql; runSQL(); }));
  $("#detail-close").onclick = () => $("#detail").close();
  $("#detail").addEventListener("click", (e) => { if (e.target.id === "detail") $("#detail").close(); });
  $$(".dl").forEach((a) => (a.href = DATA + a.dataset.file));
}

wire();
boot().catch((e) => {
  console.error(e);
  setStatus("Could not load the database: " + e.message, true);
});
