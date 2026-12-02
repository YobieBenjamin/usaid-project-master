#!/usr/bin/env bash
# Publish output/ to GitHub: compact files into results/ (committed) + full zip as a Release.
set -euo pipefail
cd "$(dirname "$0")"
OUT="${USAID_OUTPUT_DIR:-output}"
[[ -f "$OUT/REPORT.md" ]] || { echo "No $OUT/ yet. Run ./run.sh first."; exit 1; }
grep -q "^PASSED" "$OUT/REPORT.md" || { echo "Validation did not pass; not publishing."; exit 1; }

TAG="data-$(date -u +%Y-%m-%d-%H%M)"
mkdir -p results && rm -f results/*
cp "$OUT"/REPORT.md "$OUT"/stats.json "$OUT"/hub_identifiers_not_merged.csv "$OUT"/usaid_by_country.csv \
   "$OUT"/usaid_historical_country_totals.csv results/
cp "$OUT"/*.parquet results/ 2>/dev/null || true
gzip -9 -c "$OUT/usaid_projects.csv"  > results/usaid_projects.csv.gz
gzip -9 -c "$OUT/usaid_documents.csv" > results/usaid_documents.csv.gz
find results -type f -size +95M -print -delete | sed 's/^/over 100 MB, Release only: /'
# Integrity: anyone can verify the files with `sha256sum -c SHA256SUMS` (Mac: `shasum -a 256 -c SHA256SUMS`)
(cd results && rm -f SHA256SUMS && sha256sum -- * > SHA256SUMS)

ZIP="usaid_project_master_${TAG}.zip"
(cd "$OUT" && zip -q -9 "$OLDPWD/$ZIP" usaid_projects.csv usaid_documents.csv usaid_by_country.csv usaid_historical_country_totals.csv \
   *.parquet usaid.duckdb REPORT.md stats.json hub_identifiers_not_merged.csv)

git config user.name >/dev/null || git config user.name "github-actions[bot]"
git config user.email >/dev/null || git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
# static pages, JSON, sitemaps, robots.txt, llms.txt for search engines and AI assistants (deterministic)
PY=python3; [[ -x .venv/bin/python ]] && PY=.venv/bin/python
cp findability-manifest.txt findability-manifest.prev 2>/dev/null || : > findability-manifest.prev
"$PY" findability_pages.py
"$PY" findability.py check .

git add results index.html findability-manifest.txt
cut -c67- findability-manifest.txt | xargs -r git add --
git add -u -- usaid api 2>/dev/null || true
git commit -q -m "Publish results ${TAG}" || echo "results/ unchanged"
git pull -q --rebase origin "$(git rev-parse --abbrev-ref HEAD)" || true
git push -q origin HEAD

if command -v gh >/dev/null 2>&1; then
  gh release create "$TAG" "$ZIP" --title "USAID project master database ${TAG}" --notes-file "$OUT/REPORT.md"
  echo "Release ${TAG} published."
else
  echo "gh CLI not installed: results/ pushed. For the full zip as a Release: brew install gh && gh auth login && ./publish.sh"
fi
