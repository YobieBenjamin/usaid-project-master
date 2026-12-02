# Security and data integrity

This is an open project: anyone can read, download and copy the code and the data. **Only the owner
(Yobie Benjamin, [github.com/YobieBenjamin](https://github.com/YobieBenjamin)) can change this repository
or the published website.** Copies made by others are separate and are not endorsed.

## The only official locations

- Website: **https://yobiebenjamin.github.io/usaid-project-master/**
- Code and data: **https://github.com/YobieBenjamin/usaid-project-master**

A copy of the site on any other address (including other github.io sites) may have been altered.
The USAID Project Explorer always loads its data from its own `results/` folder; it has no option to display data from anywhere else.

## How to check that data is genuine

1. **Signed build attestations.** Every published data file in `results/` is attested by GitHub at build time,
   recording that it was produced by this repository's build workflow from a specific commit. With the GitHub CLI:

   ```bash
   gh attestation verify results/<file> -R YobieBenjamin/usaid-project-master
   ```

   A file that was altered after the build, or built elsewhere, fails this check.
2. **Checksums.** `results/SHA256SUMS` lists the SHA-256 fingerprint of each data file:
   `shasum -a 256 -c SHA256SUMS` (Mac) or `sha256sum -c SHA256SUMS` (Linux); every line should say OK.
3. **History.** Every change to the code and data is a public, timestamped commit. The main branch is protected
   against deletion and history rewriting, so past versions cannot be silently replaced.
4. **The original sources.** Every record links to the official government source it came from. For anything
   important, check the number there.

## Protections in place

- Repository changes only by the owner; outside suggestions (pull requests) cannot run code or change files
  without the owner's review and approval.
- Main branch and release tags protected against force-push and deletion.
- Automated builds may only use GitHub's own actions; their write access is limited to publishing results.
- The website sends no search data anywhere and loads nothing from other sites except the open-source database engine's
  extension fallback and one page-load counter image per page from `https://hits.sh` (open source; it receives the
  visitor's IP address and browser details, as any image request does, and no referrer; see README, “Page-load
  count”); a Content-Security-Policy blocks injected scripts and outside data.
- Downloaded source spreadsheets are parsed with protection against malicious XML.

## Generated pages for search engines

The static pages under `usaid/`, the JSON under `api/`, the sitemaps, `robots.txt` and `llms.txt` are generated
from `results/` by a workflow. `findability-manifest.txt` lists the SHA-256 of every generated file and carries a
build-provenance attestation (`gh attestation verify findability-manifest.txt --repo YobieBenjamin/usaid-project-master`,
then `sha256sum -c findability-manifest.txt`). The pages contain no script and a strict Content-Security-Policy (images from the site itself and `https://hits.sh` only).
The IndexNow key and the Google and Bing verification tokens in `site.config.json` are public by design.

## Reporting a problem

To report a security issue or a suspected manipulated copy, use GitHub's private vulnerability reporting
(**Security → Report a vulnerability** on this repository) rather than a public issue. For data errors, open an issue.
