#!/usr/bin/env bash
# Save this run's results back to the repo.
#
#   bash .github/save-results.sh "commit message" REDO-COMMAND...
#
# If you edited the same file on GitHub while the run was going and git can't
# combine the two, your version wins: this starts again from it, runs REDO-COMMAND
# (which rebuilds the results without sending any alert twice), and saves that.
set -u
msg="$1"; shift
branch="$(git rev-parse --abbrev-ref HEAD)"
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

commit_changes() {
  git add -A
  git diff --cached --quiet || git commit -q -m "$msg"
}

commit_changes
for attempt in 1 2 3 4; do
  if [ "$(git rev-list --count "origin/$branch..HEAD")" = "0" ]; then
    echo "Saved (or nothing to save)."
    exit 0
  fi
  if git pull -q --rebase origin "$branch"; then
    git push -q origin "HEAD:$branch" && { echo "Saved."; exit 0; }
  else
    echo "Your copy changed during the run in a way git can't combine. Redoing the run on top of your changes."
    git rebase --abort 2>/dev/null || true
    git fetch -q origin "$branch"
    git reset -q --hard "origin/$branch"
    "$@" || true
    commit_changes
  fi
  sleep $((attempt * 5))
done
echo "Could not save the results after several tries."
exit 1
