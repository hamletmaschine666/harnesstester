#!/usr/bin/env bash
# PreToolUse guard: refuse git commits that skip the pre-commit quality gate.
# Reads the hook payload (JSON) on stdin; exit 2 blocks the Bash call.
set -euo pipefail
cmd=$(jq -r '.tool_input.command // ""')
segment='git([[:space:]]+-[^[:space:]]+)*[[:space:]]+commit[^|;&]*'
if grep -Eq "${segment}(--no-verify|[[:space:]]-[a-mo-zA-Z]*n[a-zA-Z]*([[:space:]]|$))" <<<"$cmd" \
  || grep -Eq '(^|[[:space:];&|])SKIP=[^[:space:]]+[[:space:]]+git[[:space:]]' <<<"$cmd" \
  || grep -Eq 'git[^|;&]*core\.hooksPath' <<<"$cmd"; then
  echo "Blocked: the pre-commit quality gate must not be skipped (no --no-verify/-n, SKIP= or core.hooksPath). Fix the findings instead." >&2
  exit 2
fi
exit 0
