#!/usr/bin/env bash
# Rebuild the EMI-AI DEV image and recreate ONLY the emi-ai-dev container.
# Install as root:  install -o root -g root -m 755 emi-dev-redeploy.sh /usr/local/bin/
# Takes no arguments. Never touches production (port 3000), never deletes volumes.
set -euo pipefail

REPO=/root/open-webui-enterprise
NAME=emi-ai-dev
IMAGE=emi-ai-open-webui:dev
PREV=emi-ai-open-webui:dev-prev
NETWORK=ai-stack_ai-network
HOST_PORT=3001

[[ $# -eq 0 ]] || { echo "This script takes no arguments." >&2; exit 2; }
[[ $EUID -eq 0 ]] || { echo "Run via sudo." >&2; exit 2; }

# --- safety guards -----------------------------------------------------------
docker inspect "$NAME" >/dev/null 2>&1 || { echo "Container $NAME not found; refusing." >&2; exit 1; }
bound=$(docker inspect "$NAME" --format '{{range $p,$b := .NetworkSettings.Ports}}{{range $b}}{{.HostPort}} {{end}}{{end}}')
[[ " $bound" == *" $HOST_PORT "* ]] || { echo "$NAME is not on host port $HOST_PORT (found: $bound); refusing." >&2; exit 1; }
[[ -f "$REPO/Dockerfile" ]] || { echo "Dockerfile not found in $REPO" >&2; exit 1; }

# --- capture existing config (secrets stay in a 0600 temp file, never printed) ---
tmp=$(mktemp -d); chmod 700 "$tmp"; trap 'rm -rf "$tmp"' EXIT
docker inspect "$NAME" --format '{{range .Config.Env}}{{println .}}{{end}}' | sort -u > "$tmp/old.env"
docker image inspect "$IMAGE" --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null | sort -u > "$tmp/img.env" || true
comm -23 "$tmp/old.env" "$tmp/img.env" | grep -v '^$' > "$tmp/run.env" || true   # only user-supplied vars
chmod 600 "$tmp/run.env"
mapfile -t MOUNTS < <(docker inspect "$NAME" --format '{{range .Mounts}}{{if or (eq .Type "volume") (eq .Type "bind")}}{{if eq .Type "volume"}}{{.Name}}{{else}}{{.Source}}{{end}}:{{.Destination}}{{if not .RW}}:ro{{end}}{{println}}{{end}}{{end}}')
RESTART=$(docker inspect "$NAME" --format '{{.HostConfig.RestartPolicy.Name}}'); RESTART=${RESTART:-unless-stopped}; [[ $RESTART == no ]] && RESTART=unless-stopped
ARGS=(); for m in "${MOUNTS[@]}"; do [[ -n $m ]] && ARGS+=(-v "$m"); done
grep -q '^WEBUI_NAME=' "$tmp/run.env" || echo 'WEBUI_NAME=EMI-AI' >> "$tmp/run.env"

run_container() { # $1 = image
  docker run -d --name "$NAME" --network "$NETWORK" -p "$HOST_PORT:8080" \
    --env-file "$tmp/run.env" "${ARGS[@]}" --restart "$RESTART" "$1" >/dev/null
}
healthy() { for _ in $(seq 1 60); do
  [[ $(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$HOST_PORT/health" || true) == 200 ]] && return 0; sleep 3; done; return 1; }

# --- build (old container keeps running until the build succeeds) -------------
docker tag "$IMAGE" "$PREV" 2>/dev/null || true
echo "==> Building $IMAGE"
docker build -t "$IMAGE" "$REPO"

# --- swap ---------------------------------------------------------------------
echo "==> Recreating $NAME (volumes preserved)"
docker stop "$NAME" >/dev/null; docker rm "$NAME" >/dev/null
run_container "$IMAGE"
if healthy; then
  echo "==> Healthy on port $HOST_PORT"
else
  echo "!! New container failed health check; rolling back to $PREV" >&2
  docker logs --tail 40 "$NAME" >&2 || true
  docker rm -f "$NAME" >/dev/null
  run_container "$PREV"; healthy && echo "Rolled back OK." >&2 || echo "Rollback also unhealthy!" >&2
  exit 1
fi

# --- verify -------------------------------------------------------------------
echo "HTTP /            : $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$HOST_PORT/)"
echo "HTTP custom.css   : $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$HOST_PORT/static/custom.css)"
echo "API name          : $(curl -s http://127.0.0.1:$HOST_PORT/api/config | python3 -c 'import sys,json;print(json.load(sys.stdin).get("name"))')"
