#!/usr/bin/env bash
# Harbor verifier (spec 3.3): export the agent's working directory, nothing else.
# No build and no tests here: those run in evaluators outside the agent's container.
set -euo pipefail

WORKDIR="${WORKDIR:-/app}"
VERIFIER_DIR="${VERIFIER_DIR:-/logs/verifier}"
EXPORT_DIR="${VERIFIER_DIR}/workspace"
REWARD_FILE="${VERIFIER_DIR}/reward.txt"

mkdir -p "${VERIFIER_DIR}"
echo 0 > "${REWARD_FILE}"   # overwritten with 1 only after a successful export

rm -rf "${EXPORT_DIR}"
mkdir -p "${EXPORT_DIR}"

# Build output and dependency caches are excluded; everything else (including harness files
# such as AGENTS.md) is kept.
tar -C "${WORKDIR}" \
    --exclude='./target' --exclude='*/target' \
    --exclude='./node_modules' --exclude='*/node_modules' \
    --exclude='./.venv' --exclude='*/.venv' \
    --exclude='__pycache__' \
    --exclude='./.gradle' --exclude='./.m2' \
    --exclude='./dist' --exclude='./build' \
    -cf - . | tar -C "${EXPORT_DIR}" -xf -

echo 1 > "${REWARD_FILE}"
