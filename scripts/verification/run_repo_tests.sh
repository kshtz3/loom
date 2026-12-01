#!/bin/sh
# Runs the repository property tests inside the loom-api container against the loom_test database.
# Usage: docker exec loom-api sh /tmp/run_repo_tests.sh <test files relative to /tmp/repo-tests>
set -e
LOOM_DATABASE_URL="$(echo "$LOOM_DATABASE_URL" | sed 's#/loom$#/loom_test#')"
export LOOM_DATABASE_URL
case "$LOOM_DATABASE_URL" in
  */loom_test) ;;
  *) echo "refusing: test database url does not end in loom_test"; exit 2 ;;
esac
cd /tmp/repo-tests
PYTHONPATH=/app/src python -m pytest "$@" -q -p no:cacheprovider
