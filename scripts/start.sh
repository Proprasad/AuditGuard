#!/usr/bin/env bash
# Start AuditGuard and wait until it is healthy.
#
#   scripts/start.sh                 full Docker Compose stack (project "auditguard-v3"), builds images
#   scripts/start.sh --no-build      same, reusing existing images
#   scripts/start.sh --local         API + workbench only, from the local venv (SQLite, in-process MCP)
#   scripts/start.sh --timeout 300   seconds to wait for health (default 240)
#
# Local mode honours PORT (default 8000) and HOST (default 127.0.0.1), writes its PID to runs/local/api.pid and
# its log to runs/local/api.log. Stop with scripts/stop.sh (add --local for local mode).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MODE="compose"
BUILD="--build"
TIMEOUT=240
while [[ $# -gt 0 ]]; do
  case "$1" in
    --local) MODE="local" ;;
    --no-build) BUILD="" ;;
    --timeout) TIMEOUT="${2:?--timeout needs a value}"; shift ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown option: $1 (see --help)" >&2; exit 2 ;;
  esac
  shift
done

if [[ ! -f .env ]]; then
  echo "No .env found. Create one first:  cp .env.example .env && python scripts/init_env.py" >&2
  exit 1
fi

# A port is busy if something accepts connections on it. Connecting works even when the listener belongs to another
# user (lsof cannot see those, e.g. a system PostgreSQL install running as `postgres`).
port_busy() {  # port
  (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null
}

wait_for_url() {  # url, seconds
  local url="$1" deadline=$((SECONDS + $2))
  until curl -fs -o /dev/null --max-time 3 "$url"; do
    if (( SECONDS >= deadline )); then return 1; fi
    sleep 2
  done
}

start_local() {
  local host="${HOST:-127.0.0.1}" port="${PORT:-8000}" pid_dir="runs/local"
  local pid_file="$pid_dir/api.pid" log_file="$pid_dir/api.log"
  local py=".venv/bin/python"
  [[ -x "$py" ]] || py="$(command -v python3 || true)"
  if [[ -z "$py" ]] || ! "$py" -c 'import uvicorn, fastapi' 2>/dev/null; then
    echo "No Python with AuditGuard's dependencies found (tried .venv/bin/python, then python3: ${py:-none})." >&2
    echo "Create the venv first:  python3.11 -m venv .venv && .venv/bin/python -m pip install -e \".[ui,dev]\"" >&2
    exit 1
  fi
  mkdir -p "$pid_dir"
  if [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null; then
    echo "AuditGuard (local) already running: PID $(cat "$pid_file"), http://$host:$port/"
    return 0
  fi
  if port_busy "$port"; then
    echo "Port $port is already in use by another process; set PORT=<free port> or stop that process." >&2
    exit 1
  fi
  nohup "$py" -m uvicorn src.api.main:app --host "$host" --port "$port" >"$log_file" 2>&1 &
  echo $! >"$pid_file"
  if ! wait_for_url "http://$host:$port/health" "$TIMEOUT"; then
    echo "API did not become healthy within ${TIMEOUT}s; last log lines:" >&2
    tail -n 30 "$log_file" >&2
    exit 1
  fi
  echo "AuditGuard (local) is up: PID $(cat "$pid_file")"
  echo "  Workbench:  http://$host:$port/"
  echo "  API docs:   http://$host:$port/api/docs"
  echo "  Log:        $log_file"
}

COMPOSE_HOST_PORTS=(8000 8001 8010 8011 8012 8013 3100 9090 3001)

# Host ports already published by this project's own containers (a re-run or a half-started stack).
# No containers yet is the normal first-run case: grep then exits 1, which pipefail + set -e would turn into a
# silent exit, so it must not fail the pipeline.
own_ports() {
  docker ps --filter "label=com.docker.compose.project=auditguard-v3" --format '{{.Ports}}' \
    | { grep -oE '127\.0\.0\.1:[0-9]+' || true; } | cut -d: -f2 | sort -u
}

foreign_busy() {  # port, own-ports list
  port_busy "$1" && ! grep -qx "$1" <<<"$2"
}

# Fail early with a clear message instead of a half-started stack. If host port 5432 is taken (often a local
# PostgreSQL install) and no POSTGRES_HOST_PORT is set, pick a free port and save it to .env so every later
# `make start`, `make stop` and plain `docker compose` call agrees on it.
preflight_ports() {
  local own env_pg pg new busy=()
  own="$(own_ports)"
  env_pg="$(grep -E '^POSTGRES_HOST_PORT=' .env | tail -n 1 | cut -d= -f2- || true)"
  pg="${POSTGRES_HOST_PORT:-${env_pg:-5432}}"
  if foreign_busy "$pg" "$own"; then
    if [[ -n "${POSTGRES_HOST_PORT:-}${env_pg}" ]]; then
      echo "POSTGRES_HOST_PORT=$pg is already in use by another process; choose a free port." >&2
      exit 1
    fi
    new=55432
    while foreign_busy "$new" "$own"; do new=$((new + 1)); done
    echo "Host port 5432 is already in use (often a local PostgreSQL install)."
    echo "Publishing the stack's Postgres on 127.0.0.1:$new instead, and saving POSTGRES_HOST_PORT=$new to .env."
    printf '\n# Host port for the Compose Postgres; 5432 was taken (written by scripts/start.sh)\nPOSTGRES_HOST_PORT=%s\n' \
      "$new" >>.env
    export POSTGRES_HOST_PORT="$new"
  fi
  for p in "${COMPOSE_HOST_PORTS[@]}"; do
    if foreign_busy "$p" "$own"; then busy+=("$p"); fi
  done
  if (( ${#busy[@]} )); then
    echo "These host ports are already in use by other processes: ${busy[*]}" >&2
    echo "Stop whatever listens there (a local API from 'make start-local': scripts/stop.sh --local), then retry." >&2
    exit 1
  fi
}

start_compose() {
  if ! docker compose version >/dev/null 2>&1; then
    echo "Docker Compose v2 is required (docker compose ...). Use --local to run without Docker." >&2
    exit 1
  fi
  preflight_ports
  # shellcheck disable=SC2086  # BUILD is intentionally empty or a single flag
  docker compose up -d $BUILD
  local deadline=$((SECONDS + TIMEOUT)) health=""
  until [[ "$health" == "healthy" ]]; do
    health="$(docker compose ps api --format '{{.Health}}' 2>/dev/null | head -n 1)"
    if (( SECONDS >= deadline )); then
      echo "API container not healthy within ${TIMEOUT}s (state: ${health:-unknown})." >&2
      docker compose ps >&2
      echo "Inspect with: docker compose logs api" >&2
      exit 1
    fi
    [[ "$health" == "healthy" ]] || sleep 3
  done
  docker compose ps
  echo "AuditGuard (compose project auditguard-v3) is up (Postgres on 127.0.0.1:${POSTGRES_HOST_PORT:-5432}):"
  echo "  Workbench:  http://127.0.0.1:8000/      API docs: http://127.0.0.1:8000/api/docs"
  echo "  Chainlit:   http://127.0.0.1:8001/      Grafana:  http://127.0.0.1:3001/   Prometheus: http://127.0.0.1:9090/"
}

if [[ "$MODE" == "local" ]]; then start_local; else start_compose; fi
