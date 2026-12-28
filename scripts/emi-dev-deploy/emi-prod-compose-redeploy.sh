#!/usr/bin/env bash
# PRODUCTION (compose) redeploy for /root/ai-stack. Builds the committed EMI-AI code and
# points ONLY the open-webui service at it. The ollama service is not touched.
# Dry run by default; add --yes to deploy. Backs up the data volume and the compose file,
# rolls back automatically if the new container is unhealthy. Never deletes volumes.
set -euo pipefail
REPO=/root/open-webui-enterprise
STACK=/root/ai-stack
COMPOSE=$STACK/docker-compose.yml
SERVICE=open-webui
NEWIMG=emi-ai-open-webui:prod
PORT=3000
BACKUP_DIR=/root/emi-prod-backups
[[ $EUID -eq 0 ]] || { echo "Run with sudo." >&2; exit 2; }
DRY=1; [[ ${1:-} == "--yes" ]] && DRY=0

cd "$STACK"
docker compose config -q                       # validates the compose file (prints nothing)
CUR_IMG=$(docker compose config --format json | python3 -c "import sys,json;print(json.load(sys.stdin)['services']['$SERVICE']['image'])")
CID=$(docker compose ps -q "$SERVICE"); [[ -n $CID ]] || { echo "$SERVICE is not running." >&2; exit 1; }
VOL=$(docker inspect "$CID" --format '{{range .Mounts}}{{if eq .Destination "/app/backend/data"}}{{.Name}}{{end}}{{end}}')
[[ -n $VOL ]] || { echo "Could not find the data volume (/app/backend/data)." >&2; exit 1; }
cd "$REPO"; [[ -z $(git status --porcelain --untracked-files=no) ]] || { echo "Uncommitted tracked changes in $REPO." >&2; exit 1; }
echo "Service: $SERVICE | current image: $CUR_IMG | data volume: $VOL"
echo "Will deploy commit: $(git log -1 --oneline)"
if [[ $DRY == 1 ]]; then echo "Dry run complete. Nothing changed. Re-run with --yes."; exit 0; fi

STAMP=$(date +%Y%m%d-%H%M%S)
healthy() { for _ in $(seq 1 60); do [[ $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$PORT/health || true) == 200 ]] && return 0; sleep 3; done; return 1; }

echo "==> Building $NEWIMG (production keeps serving)"
docker build -t "$NEWIMG" "$REPO"

mkdir -p "$BACKUP_DIR"; chmod 700 "$BACKUP_DIR"
cp -p "$COMPOSE" "$BACKUP_DIR/docker-compose.yml.$STAMP"; chmod 600 "$BACKUP_DIR/docker-compose.yml.$STAMP"   # contains secrets
cd "$STACK"
echo "==> Stopping $SERVICE and backing up volume $VOL"
docker compose stop "$SERVICE"
docker run --rm -v "$VOL":/data:ro -v "$BACKUP_DIR":/backup --entrypoint tar "$NEWIMG" czf "/backup/$VOL-$STAMP.tgz" -C /data .
echo "Backup: $BACKUP_DIR/$VOL-$STAMP.tgz"

# Change only the image line inside the open-webui service block
python3 - "$COMPOSE" "$SERVICE" "$NEWIMG" <<'PY'
import re,sys
p,svc,img=sys.argv[1:]
lines=open(p).read().split('\n'); out=[]; insvc=False; done=False
for l in lines:
    m=re.match(r'^  ([\w.-]+):\s*$',l)
    if m: insvc=(m.group(1)==svc)
    if insvc and not done and re.match(r'^    image:',l):
        l='    image: '+img; done=True
    out.append(l)
assert done,'image line not found'
open(p,'w').write('\n'.join(out))
PY
docker compose config -q
echo "==> Starting $SERVICE on $NEWIMG"
docker compose up -d --no-deps "$SERVICE"
if healthy; then echo "==> Production healthy on port $PORT"
else
  echo "!! Unhealthy; rolling back compose file and image" >&2
  docker compose logs --tail 40 "$SERVICE" >&2 || true
  cp -p "$BACKUP_DIR/docker-compose.yml.$STAMP" "$COMPOSE"
  docker compose up -d --no-deps "$SERVICE"; healthy && echo "Rolled back OK." >&2 || echo "ROLLBACK UNHEALTHY!" >&2; exit 1
fi
echo "HTTP /     : $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$PORT/)"
echo "API name   : $(curl -s http://127.0.0.1:$PORT/api/config | python3 -c 'import sys,json;print(json.load(sys.stdin).get("name"))')"
docker compose ps
