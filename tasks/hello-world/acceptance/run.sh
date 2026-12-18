#!/bin/sh
# Language-independent black-box acceptance runner for the smoke tasks.
# For every fixtures/<case>.args runs "$APP_CMD <args>" from the workspace root and compares
# stdout (trimmed) with fixtures/<case>.expected. Writes {"passed": n, "total": m} to $1.
set -u
OUT="${1:-acceptance-result.json}"
DIR="$(dirname "$0")/fixtures"
passed=0
total=0
for args_file in "$DIR"/*.args; do
    case_name="$(basename "$args_file" .args)"
    total=$((total + 1))
    expected="$(cat "$DIR/$case_name.expected")"
    # shellcheck disable=SC2046  # word splitting of APP_CMD and args is intended
    actual="$($APP_CMD $(cat "$args_file") 2>/dev/null)"
    if [ "$actual" = "$expected" ]; then
        passed=$((passed + 1))
        echo "PASS $case_name"
    else
        echo "FAIL $case_name: expected '$expected', got '$actual'"
    fi
done
printf '{"passed": %d, "total": %d}\n' "$passed" "$total" > "$OUT"
