#!/usr/bin/env bash
# publish_git.sh against a local bare repository: two publishers (the build with new results, and the static-pages
# workflow) start from the same commit and both generate pages. Both must succeed, one after the other, with a
# linear, fast-forward history; a conflict outside the generated files must fail loudly; a detached HEAD must work.
# The page generator is a small stand-in (pages, api/*.json, sitemap, llms.txt, a root file listed only in the
# manifest, and the manifest in the real format),
# so the test runs in seconds in any of the three repositories.   bash tests/publish_race_test.sh
set -uo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"; [[ -n "${KEEP:-}" ]] || trap 'rm -rf "$T"' EXIT
fails=0
ok() { if [[ "$2" == 0 ]]; then echo "  [ok] $1"; else echo "  [FAIL] $1"; fails=$((fails + 1)); fi; }
export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.invalid GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.invalid
echo "PUBLISH RACE TESTS (scratch: $T)"

# ---- a repository with results/, an app page with a generated block, and the stand-in generator
mkdir -p "$T/seed/results" "$T/seed/tests"
cp "$HERE/publish_git.sh" "$T/seed/" && chmod +x "$T/seed/publish_git.sh"
cat > "$T/seed/findability_pages.py" <<'PY'
import hashlib, json, os, re
from pathlib import Path
rows = [l.split() for l in Path("results/data.txt").read_text().split("\n") if l.strip()]
files = {}
for name, value in rows:
    files[f"aid/{name}/index.html"] = f"<h1>{name}</h1><p>{value}</p>\n"
    files[f"api/{name}.json"] = json.dumps({"name": name, "value": value}) + "\n"
files["sitemap.xml"] = "".join(f"<url>{n}</url>\n" for n, _ in rows)
files["llms.txt"] = "".join(f"- {n}: {v}\n" for n, v in rows)
files["share.png"] = f"image for {len(rows)} rows\n"   # a root file known only from the manifest
old = [l[66:] for l in Path("findability-manifest.txt").read_text().splitlines()] if Path("findability-manifest.txt").exists() else []
for f in old:
    if f not in files and os.path.exists(f):
        os.remove(f)
for f, t in files.items():
    os.makedirs(os.path.dirname(f) or ".", exist_ok=True)
    Path(f).write_text(t)
Path("findability-manifest.txt").write_text("".join(f"{hashlib.sha256(files[f].encode()).hexdigest()}  {f}\n" for f in sorted(files)))
s = Path("index.html").read_text()
Path("index.html").write_text(re.sub(r"<!-- GEN -->.*<!-- END -->", f"<!-- GEN -->{len(rows)} rows<!-- END -->", s, flags=re.S))
PY
printf 'import sys\nsys.exit(0)\n' > "$T/seed/findability.py"
printf '<html><!-- GEN --><!-- END --><p>app</p></html>\n' > "$T/seed/index.html"
printf 'README\n' > "$T/seed/README.md"
printf 'findability-manifest.prev\n' > "$T/seed/.gitignore"
printf 'kenya 1\nuganda 2\n' > "$T/seed/results/data.txt"
git -C "$T/seed" init -q -b main && git -C "$T/seed" add -A && git -C "$T/seed" commit -qm base
git clone -q --bare "$T/seed" "$T/origin.git"
base="$(git -C "$T/origin.git" rev-parse main)"

clone() { git clone -q "$T/origin.git" "$T/$1"; }
build_pub() {   # the build: new results, then pages ($1 = clone, $2 = results)
  ( cd "$T/$1" && printf "$2" > results/data.txt && SNAP="$(mktemp -d)" && cp -a results/. "$SNAP"/ \
    && ./publish_git.sh "Publish results" "restore_results '$SNAP'; stage_pages" ) > "$T/$1.log" 2>&1
}
pages_pub() {   # the static-pages workflow: pages from the committed results
  ( cd "$T/$1" && ./publish_git.sh "Static pages regenerated from results/" "stage_pages" ) > "$T/$1.log" 2>&1
}
linear() { [[ -z "$(git -C "$T/origin.git" rev-list --merges main)" ]]; }
fresh_ok() {   # the published pages are exactly what the generator makes from the published results
  rm -rf "$T/v"; git clone -q "$T/origin.git" "$T/v" && (cd "$T/v" && python3 findability_pages.py) && [[ -z "$(git -C "$T/v" status --porcelain)" ]]
}

# ---- 1. both start from the same commit; the pages workflow pushes first, the build second (add/add conflicts
#         in api/*.json, sitemap.xml, llms.txt, the manifest and index.html's generated block)
clone a; clone b
git -C "$T/a" checkout -q --detach        # the build's checkout is a detached HEAD
pages_pub b; rb=$?
build_pub a 'kenya 5\nuganda 7\nghana 3\n'; ra=$?
ok "pages workflow pushed first (exit $rb)" "$rb"
ok "build pushed second after regenerating on top (exit $ra): $(grep -o 'rebase conflicts only in generated files ([0-9]*)' "$T/a.log")" \
   "$([[ $ra == 0 ]] && grep -q 'regenerating from' "$T/a.log"; echo $?)"
ok "history: base + 2 commits, linear (fast-forward only)" \
   "$([[ "$(git -C "$T/origin.git" rev-list --count "$base"..main)" == 2 ]] && linear; echo $?)"
ok "published pages match the published results (ghana present, kenya 5)" \
   "$(fresh_ok && grep -q 5 "$T/v/aid/kenya/index.html" && [[ -f "$T/v/api/ghana.json" ]]; echo $?)"
ok "findability-manifest.prev is the manifest before the build's commit" \
   "$(cmp -s "$T/a/findability-manifest.prev" <(git -C "$T/origin.git" show main^:findability-manifest.txt); echo $?)"

# ---- 2. three publishers at the same time (two builds with different results, the pages workflow): each one
#         that pushes after another rebases or regenerates; all succeed, one after the other
clone c; clone d; clone h
build_pub c 'kenya 8\nuganda 9\n' & p1=$!
build_pub d 'kenya 4\ntanzania 6\n' & p2=$!
pages_pub h & p3=$!
wait $p1; rc=$?; wait $p2; rd=$?; wait $p3; rh=$?
ok "concurrent publishers all succeed (builds exit $rc, $rd; pages exit $rh)" "$([[ $rc == 0 && $rd == 0 && $rh == 0 ]]; echo $?)"
ok "history still linear; the pages match the last published results" "$(linear && fresh_ok; echo $?)"
echo "     $(cat "$T/c.log" "$T/d.log" | grep -c 'regenerating from\|push rejected') regenerations or retries"

# ---- 2b. a re-run of an old commit: main already has newer generated pages; the old run still publishes
clone old; git -C "$T/old" checkout -q --detach "$base"
build_pub old 'kenya 2\nmali 1\n'; ro=$?
ok "re-run of the base commit onto a newer main succeeds (exit $ro), linear, pages match" \
   "$([[ $ro == 0 ]] && linear && fresh_ok && [[ -f "$T/v/api/mali.json" ]]; echo $?)"

# ---- 3. a conflict outside the generated files fails loudly and pushes nothing
clone e; clone f
(cd "$T/f" && echo "edited by a person" > README.md && git commit -qam "README" && git push -q origin HEAD:refs/heads/main)
before="$(git -C "$T/origin.git" rev-parse main)"
(cd "$T/e" && echo "edited by the build" > README.md && git add README.md)
build_pub e 'kenya 1\n'; re=$?
ok "conflict in README.md: fails (exit $re), names the file, origin unchanged" \
   "$([[ $re != 0 ]] && grep -q 'not generated: README.md' "$T/e.log" && [[ "$(git -C "$T/origin.git" rev-parse main)" == "$before" ]]; echo $?)"

# ---- 4. nothing to publish: no commit, no push
clone g
(cd "$T/g" && ./publish_git.sh "Static pages regenerated from results/" "stage_pages") > "$T/g.log" 2>&1; rg=$?
ok "unchanged pages: exit 0, nothing pushed" "$([[ $rg == 0 ]] && grep -q 'nothing changed' "$T/g.log" && [[ "$(git -C "$T/origin.git" rev-parse main)" == "$before" ]]; echo $?)"

if (( fails )); then for l in "$T"/*.log; do echo "--- $l"; cat "$l"; done; fi
echo; echo "PUBLISH RACE TESTS $( ((fails)) && echo "FAILED ($fails)" || echo PASSED)"
exit $(( fails > 0 ))
