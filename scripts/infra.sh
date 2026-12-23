#!/bin/sh
set -eu

python3 scripts/bootstrap_env.py

set -a
. ./.env
set +a

python3 scripts/render_garage_config.py

podman_compose() {
    if ! systemctl --user is-active --quiet podman.socket; then
        if ! systemctl --user start podman.socket; then
            printf '%s\n' "Unable to start the rootless Podman socket." >&2
            exit 1
        fi
    fi
    podman compose "$@"
}

case "${1:-up}" in
    up)
        if docker info >/dev/null 2>&1; then
            docker compose up -d --wait
        elif podman info >/dev/null 2>&1; then
            podman_compose up -d --wait
        else
            printf '%s\n' "Neither Docker nor Podman is available." >&2
            exit 1
        fi
        ;;
    down)
        if docker info >/dev/null 2>&1; then
            docker compose down
        elif podman info >/dev/null 2>&1; then
            podman_compose down
        else
            printf '%s\n' "Neither Docker nor Podman is available." >&2
            exit 1
        fi
        ;;
    *)
        printf '%s\n' "Usage: $0 [up|down]" >&2
        exit 2
        ;;
esac
