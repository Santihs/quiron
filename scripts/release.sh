#!/usr/bin/env bash
# Release quiron from main: bump version from conventional commits, update
# CHANGELOG.md + both pyproject.toml + uv.lock, commit, tag vX.Y.Z, push.
# The pushed tag triggers .github/workflows/release.yml (GitHub Release + wheel).
#
#   scripts/release.sh            # increment from commits (feat -> minor, fix -> patch)
#   scripts/release.sh patch      # force patch|minor|major
#   scripts/release.sh --dry-run  # show next version + changelog, change nothing
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

arg="${1:-}"
cz=(uvx --from commitizen cz)

branch="$(git branch --show-current)"
[[ "$branch" == "main" ]] || { echo "release only from main (on '$branch')" >&2; exit 1; }
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || { echo "working tree not clean" >&2; exit 1; }
git fetch -q origin main --tags
[[ "$(git rev-parse HEAD)" == "$(git rev-parse origin/main)" ]] || { echo "main differs from origin/main; pull/push first" >&2; exit 1; }

case "$arg" in
  --dry-run) "${cz[@]}" bump --dry-run --yes; exit 0 ;;
  patch|minor|major) "${cz[@]}" bump --yes --increment "${arg^^}" ;;
  "") "${cz[@]}" bump --yes ;;
  *) echo "usage: $0 [patch|minor|major|--dry-run]" >&2; exit 2 ;;
esac

tag="v$("${cz[@]}" version --project)"
git push origin main
git push origin "$tag"
echo "released $tag"
