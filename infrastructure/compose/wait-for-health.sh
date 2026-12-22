#!/usr/bin/env bash
# Waits until Docker reports a container's health as STATUS, for at most
# TIMEOUT seconds, polling once per second. Exits 0 as soon as it does.
#
#   wait-for-health.sh CONTAINER STATUS TIMEOUT
#
# STATUS is one of Docker's health states: starting, healthy or unhealthy.
# CONTAINER is a container id or name, for example the Redis container of the
# production stack, from infrastructure/compose:
#
#   ./wait-for-health.sh "$(docker compose -f docker-compose.prod.yml ps -q redis)" healthy 60
#
# This reads Docker's own health status (the container's healthcheck), not the
# backend's /ready: the backend can report the cache as ok while Docker still
# has Redis marked unhealthy, until the next healthcheck passes. `docker compose
# up --wait` goes by Docker's status, and fails at once on a container marked
# unhealthy.
#
# On timeout it prints the status, the failing streak and the last
# healthcheck probes (time, exit code, output) to stderr, and exits 1. It never
# prints the container's configuration or environment. docs/deployment.md uses
# it during a restore; prod-smoke-test.sh runs it in CI.
set -euo pipefail

if [ "$#" -ne 3 ]; then
  echo "usage: $0 CONTAINER STATUS TIMEOUT" >&2
  exit 2
fi
container=$1 want=$2 timeout=$3
case "$want" in
  starting | healthy | unhealthy) ;;
  *)
    echo "STATUS must be starting, healthy or unhealthy, not '$want'" >&2
    exit 2
    ;;
esac
case "$timeout" in
  '' | *[!0-9]*)
    echo "TIMEOUT must be a whole number of seconds, not '$timeout'" >&2
    exit 2
    ;;
esac
if [ -z "$container" ]; then
  echo "no container given: is the service running? (docker compose ps)" >&2
  exit 2
fi

deadline=$((SECONDS + timeout))
while :; do
  got=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}no healthcheck{{end}}' "$container" 2>&1) || true
  if [ "$got" = "$want" ]; then
    echo "ok: $container is $want"
    exit 0
  fi
  [ "$SECONDS" -lt "$deadline" ] || break
  sleep 1
done

echo "$container is still '$got' after ${timeout}s, expected $want." >&2
echo "Health status and the last healthcheck probes, oldest first:" >&2
docker inspect -f '{{if .State.Health}}{{.State.Health.Status}} (failing streak {{.State.Health.FailingStreak}}){{range .State.Health.Log}}{{"\n"}}  {{.Start}} exit {{.ExitCode}}: {{.Output}}{{end}}{{else}}no healthcheck{{end}}' \
  "$container" >&2 || true
exit 1
