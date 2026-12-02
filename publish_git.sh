#!/usr/bin/env bash
# Commit regenerated files and push them to main as a fast-forward, safely when another publisher (the build,
# the static-pages workflow, a person) pushed first. Used by publish.sh and the CI workflows.
#
#   ./publish_git.sh "commit message" "commands" [--staged]
#
# "commands" regenerate and stage every published file; they run in a bash -e shell that can use
# stage_pages (generate the static pages, check them, stage them with results/) and restore_results DIR (put
# the new results/ back from a copy). --staged: the files are already regenerated and staged for the first commit.
#
# 1. Leaves a stopped rebase, puts a detached HEAD on the branch, runs the command and commits.
# 2. Rebases the commit onto the latest origin/<branch>. If the rebase conflicts ONLY in generated files
#    (results/, the page and api/ directories, sitemaps, llms*.txt, robots.txt, the manifest, and the generated
#    blocks of the files in GENERATED_BLOCKS), it is aborted and the work is redone from origin/<branch>: reset,
#    run the command again (from the merged state), commit fresh. Any other conflict fails loudly.
# 3. Pushes with an explicit refspec (HEAD:refs/heads/<branch>); a rejected push is retried up to 3 times.
# Writes findability-manifest.prev (the manifest before this commit, for IndexNow) and, on GitHub Actions,
# changed=1|0 to $GITHUB_ENV.
#   PUBLISH_NO_PUSH=1   commit but do not fetch or push (local runs)
set -euo pipefail
cd "$(dirname "$0")"
MSG="$1"; REGEN="$2"; STAGED="${3:-}"
BRANCH="${PUBLISH_BRANCH:-main}"; REMOTE="${PUBLISH_REMOTE:-origin}"
# files outside the generated directories that carry only a generated block (the block is rewritten from the
# upstream version, so nothing else in them is lost)
GENERATED_BLOCKS="${GENERATED_BLOCKS:-index.html}"

git config user.name >/dev/null || git config user.name "github-actions[bot]"
git config user.email >/dev/null || git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
say() { echo "publish: $*"; }
env_out() { [[ -n "${GITHUB_ENV:-}" ]] && echo "$1" >> "$GITHUB_ENV" || true; }

# a stopped rebase or a detached HEAD (a checkout of a SHA) would make the push refspec ambiguous
if [[ -d .git/rebase-merge || -d .git/rebase-apply ]]; then git rebase --abort; fi
git checkout -q -B "$BRANCH"

gen_dirs() {   # top-level directories of the generated pages (from the manifest) plus results/
  { echo results; cut -c67- findability-manifest.txt 2>/dev/null | grep / | cut -d/ -f1; } | sort -u
}
is_generated() {   # $1: a path in conflict
  local f="$1" d
  case "$f" in
    results/*|sitemap*.xml|llms.txt|llms-full.txt|robots.txt|findability-manifest.txt) return 0 ;;
  esac
  for d in $GENERATED_BLOCKS; do [[ "$f" == "$d" ]] && return 0; done
  for d in $(gen_dirs); do [[ "$f" == "$d"/* ]] && return 0; done
  # any other file the generator writes (share image, verification files, IndexNow key), by either side's manifest
  # (read into a variable first: with pipefail, `... | grep -q` can fail when grep stops reading early)
  local listed
  listed="$(cut -c67- findability-manifest.txt 2>/dev/null; git show "$REMOTE/$BRANCH:findability-manifest.txt" 2>/dev/null | cut -c67- || true)"
  grep -qxF -- "$f" <<< "$listed"
}
PY=python3; [[ -x .venv/bin/python ]] && PY=.venv/bin/python
stage_pages() {    # static pages, JSON, sitemaps, robots.txt, llms.txt (deterministic), checked and staged
  "$PY" findability_pages.py
  "$PY" findability.py check .
  git add -A -- results index.html findability-manifest.txt $(gen_dirs)
  cut -c67- findability-manifest.txt | xargs -r git add --
}
restore_results() { rm -rf results && mkdir results && cp -a "$1"/. results/; }
export PY; export -f gen_dirs stage_pages restore_results
commit_fresh() {   # regenerate on the current HEAD and commit; returns 1 when nothing changed
  # a separate shell, so that `set -e` holds (it is ignored inside a function called from `||`)
  bash -euo pipefail -c "$REGEN" || { echo "publish: regenerating the published files failed" >&2; exit 1; }
  git commit -q -m "$MSG"
}

if [[ "$STAGED" == --staged ]]; then git commit -q -m "$MSG"; else commit_fresh; fi || { say "nothing changed"; env_out changed=0; exit 0; }
if [[ "${PUBLISH_NO_PUSH:-0}" == 1 ]]; then say "committed; not pushed (PUBLISH_NO_PUSH=1)"; env_out changed=0; exit 0; fi
for attempt in 1 2 3; do
  git fetch -q "$REMOTE" "$BRANCH"
  git update-ref "refs/remotes/$REMOTE/$BRANCH" FETCH_HEAD
  up="$(git rev-parse FETCH_HEAD)"
  if ! git merge-base --is-ancestor "$up" HEAD; then
    if ! git rebase -q "$up" >/dev/null 2>&1; then
      conflicts="$(git diff --name-only --diff-filter=U)"
      other=""
      for f in $conflicts; do is_generated "$f" || other+=" $f"; done
      git rebase --abort
      if [[ -n "$other" ]]; then
        echo "publish: rebase onto $REMOTE/$BRANCH conflicts in files that are not generated:$other" >&2
        echo "publish: not pushing; resolve by hand." >&2
        exit 1
      fi
      say "rebase conflicts only in generated files ($(echo "$conflicts" | wc -l)); regenerating from $REMOTE/$BRANCH"
      git reset -q --hard "$up"
      git clean -fdq -- $(gen_dirs)
      commit_fresh || { say "nothing to add on top of $REMOTE/$BRANCH"; env_out changed=0; exit 0; }
    fi
  fi
  if [[ "$(git rev-parse HEAD)" == "$up" ]]; then say "already in $REMOTE/$BRANCH"; env_out changed=0; exit 0; fi
  git show HEAD^:findability-manifest.txt > findability-manifest.prev 2>/dev/null || : > findability-manifest.prev
  if git push -q "$REMOTE" "HEAD:refs/heads/$BRANCH"; then
    say "pushed $(git rev-parse --short HEAD) to $BRANCH (attempt $attempt)"; env_out changed=1; exit 0
  fi
  say "push rejected (attempt $attempt); fetching again"
  sleep $((attempt * 5))
done
echo "publish: could not push after 3 attempts" >&2
exit 1
