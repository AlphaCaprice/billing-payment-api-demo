#!/bin/sh
set -eu

export POSTGRES_PORT=0
export RABBITMQ_PORT=0
export RABBITMQ_MANAGEMENT_PORT=0
export COMPOSE_PROJECT_NAME="billing-tests-$$"

compose() {
    if docker compose version >/dev/null 2>&1; then
        docker compose "$@"
    elif command -v docker-compose >/dev/null 2>&1; then
        docker-compose "$@"
    else
        echo "Docker Compose is required." >&2
        return 1
    fi
}

trap 'compose down -v' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

compose run --build --rm -T tests "$@"
