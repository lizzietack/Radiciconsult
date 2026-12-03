#!/usr/bin/env bash
# Create .env with generated secrets on first run, then build and start the stack.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ ! -f .env ]]; then
  cp .env.example .env
  sed -i.bak "s/^API_KEY=.*/API_KEY=$(openssl rand -hex 32)/; s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 24)/" .env
  rm -f .env.bak
  echo "Created .env with generated API_KEY and POSTGRES_PASSWORD."
fi

./scripts/check_ollama.sh || echo "WARNING: Ollama not reachable on the host; AI features will report unavailable."

docker compose up --build -d
echo "Waiting for services to become healthy..."
for _ in $(seq 1 60); do
  unhealthy=$(docker compose ps --format '{{.Service}} {{.Health}}' | awk '$2!="healthy"' | wc -l | tr -d ' ')
  [[ "$unhealthy" == "0" ]] && break
  sleep 5
done
docker compose ps
echo "Dashboard: http://localhost:${FRONTEND_PORT:-3000}   API: http://localhost:${BACKEND_PORT:-8000}/docs"
