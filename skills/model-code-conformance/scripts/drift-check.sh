#!/bin/sh
# drift-check.sh [RECORD]  -- has the code a model describes changed since the model last matched it?
# RECORD (default: conformance.txt) is plain text:
#   sync: <commit where model and code were last confirmed to match>
#   files:            (one path per line after this; model files too)
#     src/player.ts
#     model/Player.tla
# Exit 0 = in sync, 1 = mapped files changed or vanished (re-check needed), 2 = usage error.
rec=${1:-conformance.txt}
[ -f "$rec" ] || { echo "no record file: $rec" >&2; exit 2; }
sync=$(sed -n 's/^sync:[[:space:]]*//p' "$rec" | head -n 1)
files=$(sed -n '/^files:/,$p' "$rec" | sed '1d; s/^[[:space:]]*//; s/[[:space:]]*$//; /^$/d; /^#/d')
[ -n "$sync" ] && [ -n "$files" ] || { echo "record needs 'sync:' and 'files:'" >&2; exit 2; }
git rev-parse --verify --quiet "$sync^{commit}" >/dev/null || { echo "unknown sync commit: $sync" >&2; exit 2; }
status=0
for f in $files; do
  [ -e "$f" ] || { echo "MISSING  $f (renamed or deleted? find where its code went)"; status=1; }
done
changed=$(git diff --name-only "$sync" -- $files)
if [ -n "$changed" ]; then
  echo "CHANGED since $sync:"; git diff --stat "$sync" -- $files
  echo "Commits:"; git log --oneline "$sync..HEAD" -- $files
  status=1
fi
[ "$status" -eq 0 ] && echo "IN SYNC at $sync ($(echo "$files" | wc -l | tr -d ' ') files)"
exit $status
