#!/bin/bash
# =============================================================================
# PrivateForm - Run the test suite
# =============================================================================
# Usage: bash scripts/run-tests.sh [pytest arguments]
#   e.g. bash scripts/run-tests.sh -k reset -x
# Needs only Docker. Starts an ephemeral PostgreSQL, runs pytest in a container
# and always removes both afterwards. Exits with pytest's exit code.
# =============================================================================

set -u
cd "$(dirname "$0")/.."

COMPOSE=(docker compose -f docker-compose.test.yml)
trap '"${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1' EXIT

"${COMPOSE[@]}" build --quiet tests || exit 1
"${COMPOSE[@]}" run --rm tests pytest -c tests/pytest.ini "$@"
