#!/usr/bin/env bash
#
# Check the specs under openspec/ in one call.
#
#   scripts/check-specs.sh
#
# 1. OpenSpec's own strict validation: every spec has a Purpose, every
#    requirement says SHALL or MUST in at most 500 characters and has a
#    scenario with a WHEN and a THEN.
# 2. Every capability has a sources.md beside its spec.md, and every path
#    listed under its "## Code" and "## Tests" headings exists. A source that
#    was moved or deleted fails here, which is the cue to re-read the spec.
#
# Uses the `openspec` on PATH, else the pinned version through npx. OpenSpec's
# usage reporting is turned off.
#
# Exits non-zero when either check finds a problem.
set -uo pipefail
cd "$(cd "$(dirname "$0")/.." && pwd)"

version=2.5.0
export OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1

if command -v openspec >/dev/null 2>&1; then
  openspec=(openspec)
else
  openspec=(npx --yes "@fission-ai/openspec@$version")
fi

status=0
"${openspec[@]}" validate --all --strict --no-interactive || status=1

problems=0
while IFS= read -r spec; do
  sources="$(dirname "$spec")/sources.md"
  if [ ! -f "$sources" ]; then
    echo "no sources.md beside $spec" >&2
    problems=$((problems + 1))
    continue
  fi
  while IFS= read -r path; do
    if [ ! -e "$path" ]; then
      echo "$sources lists $path, which is not there" >&2
      problems=$((problems + 1))
    fi
  done < <(awk '
    /^## / { section = $0 }
    (section == "## Code" || section == "## Tests") && /^- `/ {
      path = $0
      sub(/^- `/, "", path)
      sub(/`.*/, "", path)
      print path
    }' "$sources")
done < <(find openspec/specs -name spec.md | sort)

if [ "$problems" -gt 0 ]; then
  echo "specs: $problems problem(s) in sources.md files" >&2
  status=1
fi
[ "$status" -eq 0 ] && echo "specs OK"
exit "$status"
