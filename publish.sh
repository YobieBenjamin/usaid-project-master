#!/usr/bin/env bash
# Publish ./output to GitHub: compact files into results/ (committed), full set as a Release.
set -euo pipefail
cd "$(dirname "$0")"
[[ -f output/REPORT.md ]] || { echo "No output/ yet. Run ./run.sh first."; exit 1; }
grep -q "^PASSED" output/REPORT.md || { echo "Validation did not pass; not publishing."; exit 1; }

TAG="data-$(date +%Y-%m-%d)"
mkdir -p results
rm -f results/*
cp output/REPORT.md output/stats.json output/hub_identifiers_not_merged.csv results/
cp output/usaid_projects.parquet output/usaid_documents.parquet results/ 2>/dev/null || true
gzip -9 -c output/usaid_projects.csv  > results/usaid_projects.csv.gz
gzip -9 -c output/usaid_documents.csv > results/usaid_documents.csv.gz
# GitHub rejects files over 100 MB; those go to the Release only.
find results -type f -size +95M -print -delete | sed 's/^/too large for git, Release only: /'

(cd output && zip -q -9 "../usaid_project_master_${TAG}.zip" usaid_projects.csv usaid_documents.csv \
   usaid_projects.parquet usaid_documents.parquet usaid.duckdb REPORT.md stats.json hub_identifiers_not_merged.csv)

git add results
git commit -q -m "Publish results ${TAG}" || echo "results/ unchanged"
git push -q origin HEAD

if command -v gh >/dev/null 2>&1; then
  gh release create "$TAG" "usaid_project_master_${TAG}.zip" --title "USAID project master list ${TAG}" \
    --notes-file output/REPORT.md 2>/dev/null \
  || gh release upload "$TAG" "usaid_project_master_${TAG}.zip" --clobber
  echo "Release ${TAG} published."
else
  echo "GitHub CLI (gh) not installed: results/ was pushed; to also attach the full zip as a Release:"
  echo "  brew install gh && gh auth login && ./publish.sh"
fi
