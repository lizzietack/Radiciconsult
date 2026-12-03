#!/usr/bin/env bash
# Verify native Ollama from the host and from inside the Docker network.
set -uo pipefail
cd "$(dirname "$0")/.."
URL="${OLLAMA_HOST_URL:-http://localhost:11434}"
if curl -fsS "$URL/api/version" >/dev/null; then
  echo "Host: Ollama reachable at $URL ($(curl -fsS "$URL/api/version"))"
  curl -fsS "$URL/api/tags" | python3 -c 'import json,sys; [print("  model:", m["name"]) for m in json.load(sys.stdin)["models"]]'
else
  echo "Host: Ollama NOT reachable at $URL. Start it with: ollama serve"; exit 1
fi
if docker compose ps backend --status running -q >/dev/null 2>&1 && [[ -n "$(docker compose ps backend -q)" ]]; then
  docker compose exec -T backend python -m app.healthprobe http://host.docker.internal:11434/api/version \
    && echo "  <- reachable from containers via host.docker.internal" \
    || { echo "Containers cannot reach host.docker.internal:11434"; exit 1; }
fi
