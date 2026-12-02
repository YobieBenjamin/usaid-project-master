/* The page-load counter image (hits.sh) in a browser, with hits.sh stubbed: on the app home and on static pages it
   sits at the bottom of the footer with a fixed size, loads once per page view, causes no policy violations, adds no
   script to the static pages and fits a 390px screen.
   node tests/hits.test.js [ROOT]   ROOT: a folder with index.html and generated pages (default: this repository);
                                     needs the playwright package (skipped with a note when it is missing) */
"use strict";
const path = require("path"), fs = require("fs"), http = require("http");
const ROOT = path.resolve(process.argv[2] || path.join(__dirname, ".."));
const cfg = JSON.parse(fs.readFileSync(path.join(ROOT, "site.config.json"), "utf8"));
let fails = 0;
const ok = (name, cond, extra) => { if (!cond) fails++; console.log(`  [${cond ? "ok" : "FAIL"}] ${name}${!cond && extra ? " — " + extra : ""}`); };
const SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="45" height="20" role="img" aria-label="12,345"><rect width="45" height="20" fill="#767676"/>'
  + '<text x="22" y="14" fill="#fff" font-size="11" text-anchor="middle">12,345</text></svg>';

(async () => {
  console.log("HITS TESTS");
  let pw;
  try { pw = require("playwright"); } catch (e) { console.log("  [skip] playwright is not installed"); process.exit(0); }
  if (!cfg.hits) { console.log("  [skip] hits is off in site.config.json"); process.exit(0); }
  const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml",
    ".png": "image/png", ".wasm": "application/wasm" };
  const srv = http.createServer((q, r) => {
    const f = path.join(ROOT, decodeURIComponent(q.url.split("?")[0]).replace(/\/$/, "/index.html"));
    if (!f.startsWith(ROOT) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) { r.writeHead(404); return r.end(); }
    r.writeHead(200, { "content-type": types[path.extname(f)] || "application/octet-stream" }); fs.createReadStream(f).pipe(r);
  }).listen(0);
  const base = `http://localhost:${srv.address().port}/`;
  const man = fs.readFileSync(path.join(ROOT, "findability-manifest.txt"), "utf8").split("\n").map((l) => l.slice(66)).filter((f) => f.endsWith("/index.html"));
  const sample = ["index.html"].concat([man[0], man[Math.floor(man.length / 2)], man[man.length - 1]].filter(Boolean));
  const b = await pw.chromium.launch();
  for (const width of [1280, 390]) {
    for (const f of sample) {
      const ctx = await b.newContext({ viewport: { width, height: 800 } });
      await ctx.addInitScript(() => { window.__csp = []; document.addEventListener("securitypolicyviolation", (e) => window.__csp.push(e.violatedDirective + " " + e.blockedURI)); });
      const p = await ctx.newPage();
      const hits = [];
      await p.route("https://hits.sh/**", (rt) => { hits.push(rt.request().url()); rt.fulfill({ contentType: "image/svg+xml", body: SVG }); });
      await p.route(/^https:\/\/(?!hits\.sh)/, (rt) => rt.abort());          // nothing else leaves the test machine
      await p.goto(base + (f === "index.html" ? "" : f.replace(/index\.html$/, "")), { waitUntil: "load" });
      const before = await p.$eval("img.hits", (e) => { const r = e.getBoundingClientRect(); return [r.width, r.height]; });
      // loading="eager": the image loads with the page, without scrolling to it
      await p.waitForFunction(() => { const i = document.querySelector("img.hits"); return i && i.complete && i.naturalWidth > 0; }, null, { timeout: 10000 }).catch(() => {});
      await p.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
      const r = await p.evaluate(() => {
        const i = document.querySelector("img.hits"), rc = i.getBoundingClientRect(), foot = i.closest("footer");
        return { src: i.getAttribute("src"), alt: i.getAttribute("alt"), w: i.getAttribute("width"), h: i.getAttribute("height"), size: [rc.width, rc.height],
          loaded: i.naturalWidth > 0, inFooter: !!foot, last: i.parentElement.lastElementChild === i && (i.parentElement === foot || foot.lastElementChild === i.parentElement),
          scripts: [...document.querySelectorAll("script")].filter((s) => s.type !== "application/ld+json").length,
          csp: window.__csp, scroll: document.documentElement.scrollWidth <= innerWidth };
      });
      const tag = `${width}px ${f}`;
      ok(`${tag}: image ${cfg.hits}.svg at the bottom of the footer, alt=""`, r.src.startsWith(`https://hits.sh/${cfg.hits}.svg?`) && r.alt === "" && r.inFooter && r.last, JSON.stringify(r));
      ok(`${tag}: fixed 80×14 box before and after loading (no layout shift)`, r.w === "80" && r.h === "14" && before[0] === 80 && before[1] === 14 && r.size[0] === 80 && r.size[1] === 14, JSON.stringify([before, r.size]));
      ok(`${tag}: loaded once per view, no policy violations, no horizontal scroll`, r.loaded && hits.length === 1 && r.csp.length === 0 && r.scroll, JSON.stringify({ hits, csp: r.csp }));
      if (f !== "index.html") ok(`${tag}: static page still has no script`, r.scripts === 0);
      await ctx.close();
    }
  }
  await b.close(); srv.close();
  console.log(`\nHITS TESTS ${fails ? "FAILED (" + fails + ")" : "PASSED"}`);
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
