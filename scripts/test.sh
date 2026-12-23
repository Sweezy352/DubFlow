#!/bin/sh
set -eu

sh scripts/infra.sh up

set -a
. ./.env
set +a

node_bin=$(sh scripts/ensure-node.sh)
PATH="$node_bin:$PATH"
export PATH

(
    cd py-backend
    uv sync --locked --extra dev
    uv run --locked ruff check .
    uv run --locked playwright install chromium
    uv run --locked pytest -m "not slow"
)

(
    cd frontend
    npm ci
    npm test
    npm run lint
    npm run typecheck
    npm run build
)
