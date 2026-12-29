#!/usr/bin/env bash
set -euo pipefail
BASE="${1:-origin/main}"
ALLOW='^(README\.md|CHANGELOG\.md|docs/adr/[^/]+\.md|\.agents/skills/.+/SKILL\.md)$'
added=$(git diff --name-only --diff-filter=A "$BASE"...HEAD -- '*.md' '*.mdx' | grep -Ev "$ALLOW" || true)
if [ -n "$added" ]; then
  echo "New Markdown files are not allowed unless requested:" >&2
  echo "$added" | sed 's/^/  /' >&2
  echo "Put the knowledge in code, a type, a lint message or a test. If a human asked for this doc, add its path to ALLOW in this script." >&2
  exit 1
fi
