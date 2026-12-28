#!/usr/bin/env bash
# PRODUCTION redeploy: build the committed EMI-AI code and recreate the container that
# publishes host port 3000. Run as root, after reading this file and taking a snapshot.
# Safety: aborts on anything it cannot reproduce exactly; backs up data first;
# rolls back to the previous image if the new container is unhealthy. Never deletes volumes.
set -euo pipefail
REPO=/root/open-webui-enterprise
PORT=3000
NEWIMG=emi-ai-open-webui:prod
BACKUP_DIR=/root/emi-prod-backups
[[ $EUID -eq 0 ]] || { echo "Run with sudo." >&2; exit 2; }
[[ ${1:-} == "--yes" ]] || { echo "Dry run. Re-run with --yes to deploy." >&2; DRY=1; }
DRY=${DRY:-0}

# --- find the production container (must be exactly one, never the dev one) --------
mapfile -t C < <(docker ps --filter "publish=$PORT" --format '{{.Names}}')
[[ ${#C[@]} -eq 1 ]] || { echo "Expected exactly 1 container on port $PORT, found: ${C[*]:-none}" >&2; exit 1; }
NAME=${C[0]}
[[ $NAME != emi-ai-dev ]] || { echo "Refusing: that is the dev container." >&2; exit 1; }
ins() { docker inspect "$NAME" --format "$1"; }
echo "Production container: $NAME  (image: $(ins '{{.Config.Image}}'))"

# --- refuse settings this script cannot reproduce ------------------------------------
bad=()
[[ -n $(ins '{{index .Config.Labels "com.docker.compose.project"}}') ]] && bad+=("managed by docker compose (redeploy with compose instead)")
[[ $(ins '{{.HostConfig.Privileged}}') == true ]] && bad+=("privileged")
[[ $(ins '{{len .HostConfig.Devices}}') != 0 || $(ins '{{len .HostConfig.DeviceRequests}}') != 0 ]] && bad+=("devices/GPU")
[[ $(ins '{{len .NetworkSettings.Networks}}') != 1 ]] && bad+=("multiple networks")
[[ $(ins '{{len .HostConfig.CapAdd}}') != 0 ]] && bad+=("extra capabilities")
[[ $(ins '{{.HostConfig.NetworkMode}}') == host ]] && bad+=("host networking")
((${#bad[@]})) && { printf 'Cannot safely recreate; found: %s\n' "${bad[@]}" >&2; exit 1; }
cd "$REPO"
[[ -z $(git status --porcelain --untracked-files=no) ]] || { echo "Uncommitted tracked changes in $REPO; commit first." >&2; exit 1; }
echo "Deploying commit: $(git log -1 --oneline)"

# --- capture config (secrets stay in a 0600 temp dir, never printed) -----------------
tmp=$(mktemp -d); chmod 700 "$tmp"; trap 'rm -rf "$tmp"' EXIT
ins '{{range .Config.Env}}{{println .}}{{end}}' | sort -u > "$tmp/old.env"
docker image inspect "$NEWIMG" --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null | sort -u > "$tmp/img.env" || true
OLDIMG_ID=$(ins '{{.Image}}')
docker image inspect "$OLDIMG_ID" --format '{{range .Config.Env}}{{println .}}{{end}}' | sort -u >> "$tmp/img.env"
sort -u "$tmp/img.env" -o "$tmp/img.env"
comm -23 "$tmp/old.env" "$tmp/img.env" | grep -v '^$' > "$tmp/run.env" || true; chmod 600 "$tmp/run.env"
mapfile -t MOUNTS < <(ins '{{range .Mounts}}{{if or (eq .Type "volume") (eq .Type "bind")}}{{if eq .Type "volume"}}{{.Name}}{{else}}{{.Source}}{{end}}:{{.Destination}}{{if not .RW}}:ro{{end}}{{println}}{{end}}{{end}}')
mapfile -t HOSTS < <(ins '{{range .HostConfig.ExtraHosts}}{{println .}}{{end}}')
NET=$(ins '{{range $k,$v := .NetworkSettings.Networks}}{{$k}}{{end}}')
RESTART=$(ins '{{.HostConfig.RestartPolicy.Name}}'); [[ -z $RESTART || $RESTART == no ]] && RESTART=unless-stopped
ARGS=(); for m in "${MOUNTS[@]}"; do [[ -n $m ]] && ARGS+=(-v "$m"); done
for h in "${HOSTS[@]}"; do [[ -n $h ]] && ARGS+=(--add-host "$h"); done
NETARG=(); [[ $NET != bridge ]] && NETARG=(--network "$NET")
echo "Mounts: ${MOUNTS[*]:-none} | network: $NET | restart: $RESTART | extra hosts: ${HOSTS[*]:-none}"
[[ $DRY == 1 ]] && { echo "Dry run complete. Nothing changed."; exit 0; }

run_container() { docker run -d --name "$NAME" "${NETARG[@]}" -p "$PORT:8080" --env-file "$tmp/run.env" "${ARGS[@]}" --restart "$RESTART" "$1" >/dev/null; }
healthy() { for _ in $(seq 1 60); do [[ $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$PORT/health || true) == 200 ]] && return 0; sleep 3; done; return 1; }

# --- build first (production keeps serving) ------------------------------------------
STAMP=$(date +%Y%m%d-%H%M%S)
PREV="emi-ai-open-webui:prod-prev-$STAMP"; docker tag "$OLDIMG_ID" "$PREV"; echo "Rollback image: $PREV"
docker build -t "$NEWIMG" "$REPO"

# --- backup data (container stopped so the database is consistent) -------------------
mkdir -p "$BACKUP_DIR"; chmod 700 "$BACKUP_DIR"
docker stop "$NAME" >/dev/null
for m in "${MOUNTS[@]}"; do
  src=${m%%:*}; [[ $src == /* ]] && continue      # named volumes only; bind mounts: back up yourself
  docker run --rm -v "$src":/data:ro -v "$BACKUP_DIR":/backup --entrypoint tar "$NEWIMG" czf "/backup/${src}-$STAMP.tgz" -C /data . 
  echo "Backed up volume $src -> $BACKUP_DIR/${src}-$STAMP.tgz"
done

# --- swap ----------------------------------------------------------------------------
docker rm "$NAME" >/dev/null
run_container "$NEWIMG"
if healthy; then echo "==> Production healthy on port $PORT"
else
  echo "!! Unhealthy; rolling back to $PREV" >&2; docker logs --tail 40 "$NAME" >&2 || true
  docker rm -f "$NAME" >/dev/null; run_container "$PREV"; healthy && echo "Rolled back OK." >&2 || echo "ROLLBACK UNHEALTHY!" >&2; exit 1
fi
echo "HTTP /          : $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$PORT/)"
echo "API name        : $(curl -s http://127.0.0.1:$PORT/api/config | python3 -c 'import sys,json;print(json.load(sys.stdin).get("name"))')"
